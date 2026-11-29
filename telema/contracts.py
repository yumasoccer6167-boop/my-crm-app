"""契約情報（商材・契約日・営業担当）。1施設に複数件（商材ごと）持てる。履歴と同じく削除せず無効化する。"""
import re

from flask import jsonify, request

from .calls import PAYMENT_TERMS
from .common import ASSOCIATION, CONTRACT_SELECT, audit, can_edit_company, company_visibility
from .companies import load_visible_company
from .context import ApiError, body, current_user, db, forbidden, not_found
from .normalize import escape_like
from .routes import bp
from .validate import Bool, Enum, Int, IsoDate, Str, StrList, parse, parse_id

CONTRACT_BODY = {
    'product_name': Str(min=1, max=100),
    'contract_date': IsoDate(),
    'delivery_date': IsoDate(nullable=True, optional=True),     # 納品日（契約日とは別。未納品は空）
    'assigned_user_id': Int(nullable=True, optional=True),
    'units_user_id': Int(nullable=True, optional=True),       # 台数担当（台数を持つ人。マイページの「自己ユーザー」に入る）
    # 商材の案内ページなどへのリンク。画面でそのままリンクにするので http(s) だけ受け付ける
    'product_url': Str(max=1000, pattern=r'https?://\S+', pattern_msg='リンクは http:// または https:// から始まるURLで入力してください', nullable=True, optional=True),
    'appointment_user_name': Str(max=100, nullable=True, optional=True),
    # 課題（集客・採用・クチコミ対策など。選択肢は画面側 src/telema/shared/constants.ts の CONTRACT_ISSUES。増やしても保存済みのデータは壊れないよう、ここでは文字列として受ける）
    # 受注金額・粗利（円）・台数。数値分析の元（未入力は null）
    'amount': Int(min=0, nullable=True, optional=True),
    'gross_profit': Int(nullable=True, optional=True),   # 粗利（円）。マイナスも入れられる（値引き・返品など）
    'units': Int(min=0, nullable=True, optional=True),
    # 支払い内容。商品・サーバーの月額（円）と回数（現金一括・自社回収・12〜84回）、CB（キャッシュバック料金・円）
    'product_monthly': Int(min=0, nullable=True, optional=True),
    'product_term': Enum(PAYMENT_TERMS, nullable=True, optional=True),
    'server_monthly': Int(min=0, nullable=True, optional=True),
    'server_term': Enum(PAYMENT_TERMS, nullable=True, optional=True),
    'cashback': Int(min=0, nullable=True, optional=True),
    'issues': StrList(max_len=20, item_max=50, optional=True),
    'memo': Str(max=2000, nullable=True, optional=True),
}


def _check_assignee(d, user, assigned_user_id, field='assigned_user_id', label='営業担当'):
    """営業担当・台数担当は CRM の実在するメンバーなら誰でも選べる（sales も他の営業担当を選べる。契約を取った人を記録するため、施設の担当営業の変更とは別）"""
    if assigned_user_id is None:
        return
    if not d.first('SELECT 1 FROM users WHERE id = %s', (assigned_user_id,)):
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{field}: {label}が見つかりません）')


@bp.post('/companies/<id>/contracts')
def create_contract(id):
    id = parse_id(id)
    b = parse(CONTRACT_BODY, body())
    user = current_user()
    company = load_visible_company(id)
    if not can_edit_company(user, company['assigned_user_id']):
        raise forbidden()
    d = db()
    _check_assignee(d, user, b.get('assigned_user_id'))
    _check_assignee(d, user, b.get('units_user_id'), 'units_user_id', '台数担当')
    new_id = d.value(
        '''INSERT INTO telema_contracts (company_id, product_name, contract_date, delivery_date, assigned_user_id, units_user_id, product_url, appointment_user_name, issues, memo, amount, gross_profit, units,
                                          product_monthly, product_term, server_monthly, server_term, cashback, created_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id''',
        (id, b['product_name'], b['contract_date'], b.get('delivery_date') or None, b.get('assigned_user_id'), b.get('units_user_id'), b.get('product_url') or None,
         b.get('appointment_user_name') or None, b.get('issues') or [], b.get('memo') or None, b.get('amount'), b.get('gross_profit'), b.get('units'),
         b.get('product_monthly'), b.get('product_term'), b.get('server_monthly'), b.get('server_term'), b.get('cashback'), user['id']),
    )
    row = d.first(f'{CONTRACT_SELECT} WHERE ct.id = %s', (new_id,))
    audit(d, user['id'], 'create', 'contract', new_id, None, row)
    return jsonify(row), 201


@bp.patch('/contracts/<id>')
def update_contract(id):
    id = parse_id(id)
    b = parse({**CONTRACT_BODY, 'is_active': Bool()}, body(), partial=True)
    user = current_user()
    d = db()
    before = d.first(f'{CONTRACT_SELECT} WHERE ct.id = %s AND ct.is_active = 1', (id,))
    if not before:
        raise not_found('契約情報')
    company = load_visible_company(before['company_id'])
    if not can_edit_company(user, company['assigned_user_id']):
        raise forbidden()
    if 'assigned_user_id' in b and b['assigned_user_id'] != before['assigned_user_id']:
        _check_assignee(d, user, b['assigned_user_id'])
    if 'units_user_id' in b and b['units_user_id'] != before['units_user_id']:
        _check_assignee(d, user, b['units_user_id'], 'units_user_id', '台数担当')
    values = dict(b)
    for key in ('product_url', 'appointment_user_name', 'delivery_date', 'memo'):
        if key in values and not values[key]:
            values[key] = None
    if 'is_active' in values:
        values['is_active'] = int(values['is_active'])
    if not values:
        return jsonify(before)
    d.run(
        f'UPDATE telema_contracts SET {", ".join(f"{k} = %s" for k in values)}, updated_at = telema_now() WHERE id = %s',
        [*values.values(), id],
    )
    row = d.first(f'{CONTRACT_SELECT} WHERE ct.id = %s', (id,))
    audit(d, user['id'], 'deactivate' if b.get('is_active') is False else 'update', 'contract', id, before, row)
    return jsonify(row)


# ---------- 契約リスト（全施設の契約情報を一覧にしたページ用） ----------
# 契約情報はカルテで登録されたものをそのまま使う（別に登録しない）。見える範囲の施設の分だけ。商材・契約日・営業担当・アポ担当者名で絞り込める
_DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def _arg_int(name, lo=1, hi=None):
    raw = request.args.get(name)
    if raw in (None, ''):
        return None
    if not raw.isdigit() or int(raw) < lo or (hi is not None and int(raw) > hi):
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{name}: 数値で指定してください）')
    return int(raw)


def _arg_date(name):
    raw = request.args.get(name)
    if raw in (None, ''):
        return None
    if not _DATE.match(raw):
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{name}: YYYY-MM-DD で指定してください）')
    return raw


_CONTRACT_FROM = '''FROM telema_contracts ct
  JOIN telema_companies c ON c.id = ct.company_id
  LEFT JOIN telema_organizations o ON o.id = c.organization_id
  LEFT JOIN users u ON u.id = ct.assigned_user_id'''


@bp.get('/contracts')
def list_contracts():
    user = current_user()
    vis_sql, vis_params = company_visibility(user)
    where = ['ct.is_active = 1', 'c.is_active = 1', vis_sql]
    params = list(vis_params)

    q = (request.args.get('q') or '').strip()[:100]
    if q:
        like = f'%{escape_like(q)}%'
        where.append('(c.search_text ILIKE %s OR ct.product_name ILIKE %s OR ct.appointment_user_name ILIKE %s)')
        params += [like, like, like]
    product = (request.args.get('product') or '')[:100]
    if product:
        where.append('ct.product_name = %s')
        params.append(product)
    assigned = request.args.get('assigned')
    if assigned == 'none':
        where.append('ct.assigned_user_id IS NULL')
    elif assigned:
        where.append('ct.assigned_user_id = %s')
        params.append(_arg_int('assigned'))
    association = request.args.get('association')
    if association == 'none':      # 加盟協会が1つも付いていない施設の契約
        where.append(f'NOT EXISTS (SELECT 1 FROM {ASSOCIATION.link} l WHERE l.company_id = c.id)')
    elif association:
        where.append(f'EXISTS (SELECT 1 FROM {ASSOCIATION.link} l WHERE l.company_id = c.id AND l.{ASSOCIATION.fk} = %s)')
        params.append(_arg_int('association'))
    appointment = (request.args.get('appointment') or '')[:100]
    if appointment == '__none__':
        where.append("COALESCE(ct.appointment_user_name, '') = ''")
    elif appointment:
        where.append('ct.appointment_user_name = %s')
        params.append(appointment)
    date_from, date_to = _arg_date('date_from'), _arg_date('date_to')
    if date_from:
        where.append('ct.contract_date >= %s')
        params.append(date_from)
    if date_to:
        where.append('ct.contract_date <= %s')
        params.append(date_to)
    order = 'ASC' if request.args.get('order') == 'asc' else 'DESC'
    page = _arg_int('page') or 1
    per_page = _arg_int('per_page', hi=200) or 50

    d = db()
    clause = ' AND '.join(where)
    total = d.value(f'SELECT COUNT(*) {_CONTRACT_FROM} WHERE {clause}', params)
    items = d.all(
        f'''SELECT ct.id, ct.company_id, c.company_name, o.name AS organization_name, c.prefecture, c.city, c.is_user,
                  ct.product_name, ct.product_url, ct.contract_date, ct.delivery_date, ct.assigned_user_id, u.display_name AS assigned_user_name,
                  ct.appointment_user_name, {ASSOCIATION.names_column}
             {_CONTRACT_FROM} WHERE {clause}
             ORDER BY ct.contract_date {order}, ct.id {order} LIMIT %s OFFSET %s''',
        [*params, per_page, (page - 1) * per_page])
    return jsonify({'total': total, 'page': page, 'per_page': per_page, 'items': items})


@bp.get('/contracts/facets')
def contract_facets():
    """絞り込みの選択肢（商材・営業担当・アポ担当者名と、それぞれの件数）。見える範囲の契約だけ"""
    user = current_user()
    vis_sql, vis_params = company_visibility(user)
    base = f'{_CONTRACT_FROM} WHERE ct.is_active = 1 AND c.is_active = 1 AND {vis_sql}'
    d = db()
    return jsonify({
        'products': d.all(f'SELECT ct.product_name AS value, COUNT(*) AS n {base} GROUP BY 1 ORDER BY n DESC, 1', vis_params),
        'assignees': d.all(
            f'SELECT ct.assigned_user_id AS id, u.display_name AS name, COUNT(*) AS n {base} AND ct.assigned_user_id IS NOT NULL GROUP BY 1, 2 ORDER BY n DESC, 2', vis_params),
        # 加盟協会ごとの契約件数（施設に付いている協会ごと。複数の協会に入っている施設の契約は、それぞれに数える）
        'associations': d.all(
            f'''SELECT m.id, m.name, COUNT(*) AS n
                  FROM {ASSOCIATION.master} m
                  JOIN {ASSOCIATION.link} l ON l.{ASSOCIATION.fk} = m.id
                  JOIN telema_contracts ct ON ct.company_id = l.company_id AND ct.is_active = 1
                  JOIN telema_companies c ON c.id = ct.company_id AND c.is_active = 1
                 WHERE m.is_active = 1 AND {vis_sql}
                 GROUP BY m.id, m.name, m.sort_order ORDER BY m.sort_order, m.id''', vis_params),
        'appointments': d.all(
            f"SELECT ct.appointment_user_name AS value, COUNT(*) AS n {base} AND COALESCE(ct.appointment_user_name, '') <> '' GROUP BY 1 ORDER BY n DESC, 1", vis_params),
    })
