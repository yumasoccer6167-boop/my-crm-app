"""競合企業分析。
- 競合企業のカルテ：代表者名・HP・商材（サービス）・賛助会員に入っている協会。導入している施設も一覧で出す。
- 賛助会員：協会の「賛助会員制度の有無」と、有りのときの企業。協会カルテと競合カルテは同じ表を使うので、どちらから登録しても両方に出る。
  競合に登録していない企業は名前だけで残し、同じ名前の競合カルテを作ると自動で結びつく。
- 制作企業：施設に今入っている競合企業とサービス（顧客カルテの営業情報）。入力した企業名・サービス名が未登録なら、競合カルテと商材に追加する。

権限：競合カルテと施設の制作企業は誰でも入力できる（制作企業は、施設を編集できる人）。賛助会員は協会カルテの項目なので管理者・マネージャー。
競合カルテの削除（無効化）は管理者・マネージャー。"""
from flask import jsonify

from .common import ASSOCIATION, audit, can_edit_company, company_visibility
from .companies import load_visible_company
from .context import ApiError, body, current_user, db, forbidden, not_found, require_role
from .normalize import normalize_company_name, to_half_width
from .routes import bp
from .validate import Field, Invalid, Str, parse, parse_id

MAX_SERVICES = 50
MAX_SUPPORTERS = 300
MAX_MEMBERSHIPS = 300
FACILITY_LIMIT = 500


def _invalid(message):
    return ApiError(400, 'validation_error', f'入力内容に誤りがあります（{message}）')


class _Services(Field):
    """商材の配列。[{id?, name}]。id があれば名前の変更、なければ追加。送られなかった商材は外す"""

    def check(self, v):
        if not isinstance(v, list):
            raise Invalid('配列で入力してください')
        if len(v) > MAX_SERVICES:
            raise Invalid(f'{MAX_SERVICES}件以内で指定してください')
        out, seen = [], set()
        for x in v:
            if not isinstance(x, dict) or not isinstance(x.get('name'), str):
                raise Invalid('商材の形式が正しくありません')
            name = x['name'].strip()
            sid = x.get('id')
            if sid is not None and (isinstance(sid, bool) or not isinstance(sid, int)):
                raise Invalid('商材の形式が正しくありません')
            if not name:
                continue
            if len(name) > 200:
                raise Invalid('商材は200文字以内で入力してください')
            if _service_key(name) in seen:
                raise Invalid(f'同じ商材が2回入っています：{name}')
            seen.add(_service_key(name))
            out.append({'id': sid, 'name': name})
        return out


class _Ids(Field):
    def check(self, v):
        if not isinstance(v, list) or len(v) > MAX_MEMBERSHIPS or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in v):
            raise Invalid('協会の指定が正しくありません')
        return list(dict.fromkeys(v))


COMPETITOR_BODY = {
    'name': Str(min=1, max=200),
    'representative_name': Str(max=200, nullable=True),
    'website_url': Str(max=500, pattern=r'https?://\S+', pattern_msg='http:// か https:// で始まるURLを入力してください', nullable=True),
    'services': _Services(),
    'association_ids': _Ids(),
}
VENDOR_BODY = {
    'competitor_name': Str(min=1, max=200),
    'service_name': Str(max=200, nullable=True),
    'memo': Str(max=1000, nullable=True),
}


def _body(schema, partial):
    # 空にした項目（空の文字）は「消す」。必須の名前は、空のままにして検証でエラーにする
    raw = {k: (None if isinstance(v, str) and not v.strip() and k not in ('name', 'competitor_name') else v) for k, v in body().items()}
    return parse(schema, raw, partial=partial)


def _service_key(name):
    return to_half_width(name).replace(' ', '').upper()


# ---------- 競合企業 ----------
def _find(d, name):
    key = normalize_company_name(name)
    return d.first('SELECT * FROM telema_competitors WHERE name_normalized = %s AND is_active = 1', (key,)) if key else None


def _active(d, id):
    row = d.first('SELECT * FROM telema_competitors WHERE id = %s AND is_active = 1', (id,))
    if not row:
        raise not_found('競合企業')
    return row


def _check_name(d, name, exclude_id=None):
    key = normalize_company_name(name)
    if not key:
        raise _invalid('name: 企業名を入力してください')
    other = d.first('SELECT id, name FROM telema_competitors WHERE name_normalized = %s AND is_active = 1', (key,))
    if other and other['id'] != exclude_id:
        raise ApiError(409, 'duplicate', f'同じ企業が登録されています：{other["name"]}')
    return key


def _link_free_supporters(d, competitor_id, key):
    """名前だけで登録されていた賛助会員を、同じ名前の競合カルテに結びつける（同じ協会にすでに結びついていれば、名前だけの方は外す）"""
    d.run('''UPDATE telema_association_supporters s SET is_active = 0
              WHERE s.is_active = 1 AND s.competitor_id IS NULL AND s.name_normalized = %s
                AND EXISTS (SELECT 1 FROM telema_association_supporters x WHERE x.association_id = s.association_id AND x.competitor_id = %s AND x.is_active = 1)''',
          (key, competitor_id))
    d.run('''UPDATE telema_association_supporters SET competitor_id = %s, company_name = NULL, name_normalized = NULL
              WHERE is_active = 1 AND competitor_id IS NULL AND name_normalized = %s''', (competitor_id, key))


def _create(d, user, name, representative_name=None, website_url=None):
    key = _check_name(d, name)
    row = d.first('''INSERT INTO telema_competitors (name, name_normalized, representative_name, website_url, created_by)
                     VALUES (%s, %s, %s, %s, %s) RETURNING *''', (name, key, representative_name, website_url, user['id']))
    audit(d, user['id'], 'create', 'competitor', row['id'], None, row)
    _link_free_supporters(d, row['id'], key)
    return row


def _set_services(d, competitor_id, items):
    current = {r['id']: r for r in d.all('SELECT id, name FROM telema_competitor_services WHERE competitor_id = %s AND is_active = 1', (competitor_id,))}
    by_key = {_service_key(r['name']): r['id'] for r in current.values()}
    keep = set()
    for it in items:
        sid = it['id'] if it['id'] is not None else by_key.get(_service_key(it['name']))
        if sid is None:
            keep.add(d.value('INSERT INTO telema_competitor_services (competitor_id, name) VALUES (%s, %s) RETURNING id', (competitor_id, it['name'])))
            continue
        if sid not in current:
            raise _invalid('services: この競合企業の商材ではありません')
        if current[sid]['name'] != it['name']:
            d.run('UPDATE telema_competitor_services SET name = %s WHERE id = %s', (it['name'], sid))
        keep.add(sid)
    gone = [i for i in current if i not in keep]
    if gone:    # 導入施設に登録済みの商材は、施設の側には名前が残る（選択肢からは外れる）
        d.run('UPDATE telema_competitor_services SET is_active = 0 WHERE id = ANY(%s)', (gone,))


def _service_id(d, competitor_id, name):
    """商材名から商材を探し、なければ競合カルテの商材に追加する"""
    if not name:
        return None
    for r in d.all('SELECT id, name FROM telema_competitor_services WHERE competitor_id = %s AND is_active = 1 ORDER BY id', (competitor_id,)):
        if _service_key(r['name']) == _service_key(name):
            return r['id']
    return d.value('INSERT INTO telema_competitor_services (competitor_id, name) VALUES (%s, %s) RETURNING id', (competitor_id, name))


# ---------- 賛助会員 ----------
def supporters_of(d, association_id):
    """協会の賛助会員の企業。competitor_id があるものは競合カルテに登録した企業"""
    return d.all(
        '''SELECT s.id, s.competitor_id, COALESCE(k.name, s.company_name) AS name
             FROM telema_association_supporters s LEFT JOIN telema_competitors k ON k.id = s.competitor_id
            WHERE s.association_id = %s AND s.is_active = 1 ORDER BY s.id''', (association_id,))


def set_supporters(d, user, association_id, system, names):
    """協会カルテから、賛助会員制度の有無と企業（名前の一覧）を保存する"""
    if system != 'yes' and names:
        raise _invalid('companies: 賛助会員の企業は、賛助会員制度が「有り」のときに登録します')
    if len(names) > MAX_SUPPORTERS:
        raise _invalid(f'companies: {MAX_SUPPORTERS}社以内で指定してください')
    before = {'supporter_system': d.value(f'SELECT supporter_system FROM {ASSOCIATION.master} WHERE id = %s', (association_id,)),
              'companies': [r['name'] for r in supporters_of(d, association_id)]}
    existing = {('c', r['competitor_id']) if r['competitor_id'] else ('n', r['name_normalized']): r['id']
                for r in d.all('SELECT id, competitor_id, name_normalized FROM telema_association_supporters WHERE association_id = %s AND is_active = 1', (association_id,))}
    keep = set()
    for name in names:
        comp = _find(d, name)
        norm = normalize_company_name(name)
        if not comp and not norm:
            raise _invalid(f'companies: 企業名を確認してください（{name}）')
        key = ('c', comp['id']) if comp else ('n', norm)
        if key in keep:
            continue
        keep.add(key)
        if key not in existing:
            d.run('INSERT INTO telema_association_supporters (association_id, competitor_id, company_name, name_normalized) VALUES (%s, %s, %s, %s)',
                  (association_id, comp['id'] if comp else None, None if comp else name, None if comp else norm))
    gone = [sid for key, sid in existing.items() if key not in keep]
    if gone:
        d.run('UPDATE telema_association_supporters SET is_active = 0 WHERE id = ANY(%s)', (gone,))
    d.run(f'UPDATE {ASSOCIATION.master} SET supporter_system = %s, updated_at = telema_now() WHERE id = %s', (system, association_id))
    audit(d, user['id'], 'update', 'association_supporters', association_id, before,
          {'supporter_system': system, 'companies': [r['name'] for r in supporters_of(d, association_id)]})


def _memberships(d, competitor_id):
    return d.all(
        f'''SELECT DISTINCT a.id, a.name, a.prefecture, a.sort_order FROM telema_association_supporters s JOIN {ASSOCIATION.master} a ON a.id = s.association_id
             WHERE s.competitor_id = %s AND s.is_active = 1 ORDER BY a.sort_order, a.id''', (competitor_id,))


def _set_memberships(d, user, competitor_id, ids):
    """競合カルテから、賛助会員に入っている協会を保存する。足した協会は、賛助会員制度が「有り」になる。協会カルテの項目なので管理者・マネージャー"""
    current = [a['id'] for a in _memberships(d, competitor_id)]
    if set(current) == set(ids):
        return
    require_role('admin', 'manager')
    added = [i for i in ids if i not in current]
    if added:
        found = {r['id'] for r in d.all(f'SELECT id FROM {ASSOCIATION.master} WHERE id = ANY(%s)', (added,))}
        if len(found) != len(added):
            raise _invalid('association_ids: 協会が見つかりません')
        for aid in added:
            d.run('INSERT INTO telema_association_supporters (association_id, competitor_id) VALUES (%s, %s)', (aid, competitor_id))
        d.run(f"UPDATE {ASSOCIATION.master} SET supporter_system = 'yes', updated_at = telema_now() WHERE id = ANY(%s)", (added,))
    removed = [i for i in current if i not in ids]
    if removed:
        d.run('UPDATE telema_association_supporters SET is_active = 0 WHERE competitor_id = %s AND association_id = ANY(%s) AND is_active = 1', (competitor_id, removed))
    audit(d, user['id'], 'update', 'competitor_memberships', competitor_id, {'association_ids': current}, {'association_ids': ids})


# ---------- 一覧・カルテ ----------
@bp.get('/competitors')
def list_competitors():
    """競合企業の一覧。導入施設数（自分が見られる施設のうち、今その企業が入っている施設）の多い順"""
    d = db()
    vis, vis_params = company_visibility(current_user(), 'c')
    rows = d.all(
        f'''SELECT k.id, k.name, k.representative_name, k.website_url,
                   COALESCE(f.facility_count, 0) AS facility_count, COALESCE(f.user_facility_count, 0) AS user_facility_count
              FROM telema_competitors k
              LEFT JOIN (SELECT v.competitor_id, COUNT(DISTINCT c.id)::int AS facility_count,
                                COUNT(DISTINCT c.id) FILTER (WHERE c.is_user = 1)::int AS user_facility_count
                           FROM telema_company_vendors v JOIN telema_companies c ON c.id = v.company_id AND c.is_active = 1
                          WHERE v.is_active = 1 AND {vis} GROUP BY v.competitor_id) f ON f.competitor_id = k.id
             WHERE k.is_active = 1
             ORDER BY facility_count DESC, k.name, k.id''', vis_params)
    services, members = {}, {}
    for s in d.all('SELECT id, competitor_id, name FROM telema_competitor_services WHERE is_active = 1 ORDER BY id'):
        services.setdefault(s['competitor_id'], []).append({'id': s['id'], 'name': s['name']})
    for m in d.all(
            f'''SELECT DISTINCT s.competitor_id, a.id, a.name, a.sort_order FROM telema_association_supporters s JOIN {ASSOCIATION.master} a ON a.id = s.association_id
                 WHERE s.is_active = 1 AND s.competitor_id IS NOT NULL ORDER BY a.sort_order, a.id'''):
        members.setdefault(m['competitor_id'], []).append({'id': m['id'], 'name': m['name']})
    facility_total = d.value(
        f'''SELECT COUNT(DISTINCT c.id)::int FROM telema_company_vendors v JOIN telema_companies c ON c.id = v.company_id AND c.is_active = 1
             WHERE v.is_active = 1 AND {vis}''', vis_params)
    return jsonify({
        'facility_total': facility_total,
        'items': [{**r, 'services': services.get(r['id'], []), 'associations': members.get(r['id'], [])} for r in rows],
    })


def _karte(d, user, id):
    k = _active(d, id)
    vis, vis_params = company_visibility(user, 'c')
    facilities = d.all(
        f'''SELECT v.id AS vendor_id, c.id AS company_id, c.company_name, o.name AS organization_name, c.prefecture, c.city, c.is_user,
                   s.name AS service_name, v.memo, v.updated_at
              FROM telema_company_vendors v
              JOIN telema_companies c ON c.id = v.company_id AND c.is_active = 1
              LEFT JOIN telema_organizations o ON o.id = c.organization_id
              LEFT JOIN telema_competitor_services s ON s.id = v.service_id
             WHERE v.competitor_id = %s AND v.is_active = 1 AND {vis}
             ORDER BY c.company_name, c.id, v.id''', [id, *vis_params])
    services = d.all('SELECT id, name FROM telema_competitor_services WHERE competitor_id = %s AND is_active = 1 ORDER BY id', (id,))
    by_service = {}
    for f in facilities:
        by_service.setdefault(f['service_name'], set()).add(f['company_id'])
    names = [s['name'] for s in services]
    # 商材ごとの導入施設数。外した商材が施設に残っていれば、その名前も数える。商材を入れていない分は name が null
    usage = [{'name': n, 'facility_count': len(by_service.get(n, ()))} for n in names]
    usage += [{'name': n, 'facility_count': len(ids)} for n, ids in sorted(by_service.items(), key=lambda kv: (kv[0] is None, kv[0] or ''))
              if n not in names]
    return {
        'competitor': {key: k[key] for key in ('id', 'name', 'representative_name', 'website_url', 'updated_at')},
        'services': services,
        'associations': [{'id': a['id'], 'name': a['name'], 'prefecture': a['prefecture']} for a in _memberships(d, id)],
        'service_usage': usage,
        'metrics': {'facility_count': len({f['company_id'] for f in facilities}),
                    'user_facility_count': len({f['company_id'] for f in facilities if f['is_user'] == 1})},
        'facilities': facilities[:FACILITY_LIMIT],
        'truncated': len(facilities) > FACILITY_LIMIT,
    }


@bp.get('/competitors/<id>')
def competitor_karte(id):
    return jsonify(_karte(db(), current_user(), parse_id(id)))


@bp.post('/competitors')
def create_competitor():
    b = _body(COMPETITOR_BODY, True)
    if not b.get('name'):
        raise _invalid('name: 企業名を入力してください')
    user, d = current_user(), db()
    row = _create(d, user, b['name'], b.get('representative_name'), b.get('website_url'))
    _set_services(d, row['id'], b.get('services') or [])
    if b.get('association_ids'):
        _set_memberships(d, user, row['id'], b['association_ids'])
    return jsonify(_karte(d, user, row['id'])), 201


@bp.patch('/competitors/<id>')
def update_competitor(id):
    id = parse_id(id)
    b = _body(COMPETITOR_BODY, True)
    if not b:
        raise _invalid('変更する項目を指定してください')
    user, d = current_user(), db()
    before = _active(d, id)
    values = {k: b[k] for k in ('name', 'representative_name', 'website_url') if k in b}
    if 'name' in values:
        values['name_normalized'] = _check_name(d, values['name'], exclude_id=id)
    if values:
        d.run(f'UPDATE telema_competitors SET {", ".join(f"{k} = %s" for k in values)} WHERE id = %s', [*values.values(), id])
        audit(d, user['id'], 'update', 'competitor', id, {k: before[k] for k in values}, values)
        if 'name_normalized' in values:
            _link_free_supporters(d, id, values['name_normalized'])
    if 'services' in b:
        _set_services(d, id, b['services'])
    if 'association_ids' in b:
        _set_memberships(d, user, id, b['association_ids'])
    d.run('UPDATE telema_competitors SET updated_at = telema_now() WHERE id = %s', (id,))
    return jsonify(_karte(d, user, id))


@bp.post('/competitors/<id>/deactivate')
def deactivate_competitor(id):
    """競合カルテの削除（無効化）。施設の制作企業に登録されている間は削除できない。協会の賛助会員には、名前だけが残る"""
    require_role('admin', 'manager')
    id = parse_id(id)
    user, d = current_user(), db()
    row = _active(d, id)
    used = d.value('''SELECT COUNT(DISTINCT c.id)::int FROM telema_company_vendors v JOIN telema_companies c ON c.id = v.company_id AND c.is_active = 1
                       WHERE v.competitor_id = %s AND v.is_active = 1''', (id,))
    if used:
        raise ApiError(409, 'in_use', f'{used}施設の制作企業に登録されているため削除できません。先に顧客カルテの営業情報から外してください')
    d.run('''UPDATE telema_association_supporters SET competitor_id = NULL, company_name = %s, name_normalized = %s
              WHERE competitor_id = %s AND is_active = 1''', (row['name'], row['name_normalized'], id))
    d.run('UPDATE telema_competitors SET is_active = 0, updated_at = telema_now() WHERE id = %s', (id,))
    audit(d, user['id'], 'deactivate', 'competitor', id, row, None)
    return jsonify({'ok': True})


# ---------- 施設の制作企業（顧客カルテの営業情報） ----------
def vendors_of(d, company_id):
    return d.all(
        '''SELECT v.id, v.competitor_id, k.name AS competitor_name, v.service_id, s.name AS service_name, v.memo, v.updated_at
             FROM telema_company_vendors v
             JOIN telema_competitors k ON k.id = v.competitor_id
             LEFT JOIN telema_competitor_services s ON s.id = v.service_id
            WHERE v.company_id = %s AND v.is_active = 1 ORDER BY v.id''', (company_id,))


def _editable_company(user, company_id):
    company = load_visible_company(company_id)
    if not can_edit_company(user, company['assigned_user_id']):
        raise forbidden()
    return company


def _check_duplicate(d, company_id, competitor_id, service_id, exclude_id=0):
    if d.first('''SELECT 1 FROM telema_company_vendors WHERE company_id = %s AND competitor_id = %s AND service_id IS NOT DISTINCT FROM %s
                    AND is_active = 1 AND id <> %s''', (company_id, competitor_id, service_id, exclude_id)):
        raise ApiError(409, 'duplicate', '同じ制作企業・サービスが、すでに登録されています')


@bp.post('/companies/<id>/vendors')
def create_vendor(id):
    id = parse_id(id)
    b = _body(VENDOR_BODY, True)
    if not b.get('competitor_name'):
        raise _invalid('competitor_name: 制作企業を入力してください')
    user = current_user()
    _editable_company(user, id)
    d = db()
    comp = _find(d, b['competitor_name']) or _create(d, user, b['competitor_name'])
    service_id = _service_id(d, comp['id'], b.get('service_name'))
    _check_duplicate(d, id, comp['id'], service_id)
    vid = d.value('''INSERT INTO telema_company_vendors (company_id, competitor_id, service_id, memo, created_by)
                     VALUES (%s, %s, %s, %s, %s) RETURNING id''', (id, comp['id'], service_id, b.get('memo'), user['id']))
    row = next(v for v in vendors_of(d, id) if v['id'] == vid)
    audit(d, user['id'], 'create', 'company_vendor', vid, None, {'company_id': id, **row})
    return jsonify(row), 201


def _vendor(d, user, id):
    row = d.first('SELECT * FROM telema_company_vendors WHERE id = %s AND is_active = 1', (id,))
    if not row:
        raise not_found('制作企業')
    _editable_company(user, row['company_id'])
    return row


@bp.patch('/vendors/<id>')
def update_vendor(id):
    id = parse_id(id)
    b = _body(VENDOR_BODY, True)
    if not b:
        raise _invalid('変更する項目を指定してください')
    user, d = current_user(), db()
    before = _vendor(d, user, id)
    old = next(v for v in vendors_of(d, before['company_id']) if v['id'] == id)
    competitor_id, service_id = before['competitor_id'], before['service_id']
    if 'competitor_name' in b:
        comp = _find(d, b['competitor_name']) or _create(d, user, b['competitor_name'])
        if comp['id'] != competitor_id:
            competitor_id, service_id = comp['id'], None
    if 'service_name' in b:
        # 名前を変えていなければ、外した商材のままでも、そのままにする
        if not (competitor_id == before['competitor_id'] and b['service_name'] == old['service_name']):
            service_id = _service_id(d, competitor_id, b['service_name'])
    _check_duplicate(d, before['company_id'], competitor_id, service_id, exclude_id=id)
    d.run('UPDATE telema_company_vendors SET competitor_id = %s, service_id = %s, memo = %s, updated_at = telema_now() WHERE id = %s',
          (competitor_id, service_id, b.get('memo', before['memo']), id))
    row = next(v for v in vendors_of(d, before['company_id']) if v['id'] == id)
    audit(d, user['id'], 'update', 'company_vendor', id, old, row)
    return jsonify(row)


@bp.post('/vendors/<id>/deactivate')
def deactivate_vendor(id):
    id = parse_id(id)
    user, d = current_user(), db()
    before = _vendor(d, user, id)
    d.run('UPDATE telema_company_vendors SET is_active = 0, updated_at = telema_now() WHERE id = %s', (id,))
    audit(d, user['id'], 'deactivate', 'company_vendor', id, before, None)
    return jsonify({'ok': True})
