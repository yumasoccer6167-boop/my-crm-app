"""施設一覧・会社カルテ・先方担当者。"""
import json
from datetime import datetime, timedelta
from urllib.parse import quote

from flask import Response, jsonify, request

from .agenda import check_recall_slot
from .common import JST, ASSOCIATION, ASSOCIATION_CHAIR_COLUMN, ASSOCIATION_CHAIR_EXISTS, ASSOCIATION_OFFICER_EXISTS, ASSOCIATION_OFFICER_COLUMN, CONTRACT_COUNT_COLUMN, CONTRACT_SELECT, NO_CONTRACT_COND, LATEST_VISIT_PURPOSE_ID, TAG_KINDS, VISIT_STATUS_COLUMN, audit, can_edit_company, company_visibility, jst_day_range, record_list_assign
from .context import ApiError, body, current_user, db, forbidden, not_found, require_role
from .normalize import (display_phone, extract_domain, normalize_address, normalize_company_name,
                        normalize_phone, normalize_postal_code, split_prefecture_city, escape_like)
from .routes import bp
from .xlsx import build_xlsx
from .validate import Bool, Email, Enum, Int, IntList, IsoDatetime, Num, Str, iso_utc, parse, parse_id

TEMPERATURES = ['unrated', 'low', 'mid', 'high']

# Webサイト以外のリンク（Instagram・YouTube・採用サイトなど）。画面でそのままリンクにするので http(s) だけ受け付ける
LINK_FIELDS = ['instagram_url', 'youtube_url', 'recruit_url', 'facebook_url', 'x_url', 'tiktok_url', 'line_url']

# 会社カルテの項目（src/telema/shared/fields.ts の COMPANY_FIELDS と同じ）。情報源（company_field_sources）を記録する対象
COMPANY_FIELDS = [
    'company_name', 'name_kana', 'facility_code', 'corporate_number', 'phone', 'phone_alt', 'website', 'postal_code',
    'address', 'industry', 'employee_count', 'google_rating', 'google_review_count', 'map_url', 'notes',
    'interest', 'pain_point', 'decision_timing', 'budget', 'current_service', 'competitor', 'ng_reason', 'next_action', 'current_note',
    *LINK_FIELDS,
]

# ---------- 一覧 ----------
SORTS = {
    'next_call_at': ['c.next_call_at IS NULL', 'c.next_call_at'],
    'last_called_at': ['c.last_called_at IS NULL', 'c.last_called_at'],
    'company_name': ['c.company_name_normalized'],
    'temperature': ["CASE c.temperature WHEN 'high' THEN 3 WHEN 'mid' THEN 2 WHEN 'low' THEN 1 ELSE 0 END"],
    'updated_at': ['c.updated_at'],
    'google_rating': ['c.google_rating IS NULL', 'c.google_rating'],
    'google_review_count': ['c.google_review_count IS NULL', 'c.google_review_count'],
}


# 最終架電の絞り込みの選択肢。WITHIN は「今日を含めて N 日以内に架電した」、OVER は「最後の架電が N 日以上前」
LAST_CALL_WITHIN = {'today': 1, 'within7': 7, 'within30': 30}
LAST_CALL_OVER = {'over7': 7, 'over30': 30, 'over90': 90}


def _filter_date(value):
    """日付の入力欄の値（YYYY-MM-DD）。入力の途中（年が 0002 など）や読めない値は、指定なしとして扱う"""
    try:
        d = datetime.strptime(value or '', '%Y-%m-%d')
    except ValueError:
        return None
    return value if 1900 <= d.year <= 2999 else None


def _jst_midnight(value, days=0):
    """YYYY-MM-DD の日の0時（JST）を、比べるためのUTCの文字列にする。days で翌日以降にずらせる"""
    return iso_utc(datetime.strptime(value, '%Y-%m-%d').replace(tzinfo=JST) + timedelta(days=days))


def _list_query():
    a = request.args
    q = {}

    def get(name):
        v = a.get(name)
        return None if v is None or v == '' else v

    def num(name, integer=False, lo=None, hi=None):
        v = get(name)
        if v is None:
            return None
        try:
            n = int(v) if integer else float(v)
        except ValueError:
            raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{name}: 数値で指定してください）')
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{name}: 範囲外の値です）')
        return n

    q['q'] = (get('q') or '').strip()[:100] or None
    q['status_id'] = num('status_id', True)
    q['category'] = (get('category') or '')[:20] or None
    # 訪問ステータス（一番新しい訪問記録の訪問の内容）の id、または 'none'（訪問の内容が付いた訪問記録が無い施設）
    visit_purpose = get('visit_purpose')
    q['visit_purpose'] = visit_purpose if visit_purpose in (None, 'none') else num('visit_purpose', True, lo=1)
    q['user'] = get('user')
    if q['user'] not in (None, '1', '0'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（user: 1 か 0 で指定してください）')
    for k, mx in (('prefecture', 10), ('city', 50)):
        q[k] = (get(k) or '')[:mx] or None
    # 業種・施設類型は、フラグをいくつでも選べる（'|' で並べる。どれかに当てはまる施設）。'__none__' は未設定の施設
    q['industry'] = [v.strip()[:100] for v in (get('industry') or '').split('|') if v.strip()][:50]
    assigned = get('assigned')
    q['assigned'] = assigned if assigned in (None, 'me', 'none') else num('assigned', True)
    for kind in TAG_KINDS:  # 加盟協会・リスト種類の id、または 'none'（1つも付いていない施設）
        tag = get(kind.key)
        q[kind.key] = tag if tag in (None, 'none') else num(kind.key, True, lo=1)
    # 現状の制作企業（競合企業）の id、または 'none'（制作企業を登録していない施設）
    vendor = get('vendor')
    q['vendor'] = vendor if vendor in (None, 'none') else num('vendor', True, lo=1)
    # 協会の役職で絞り込む：chair＝協会会長のいる施設／officer＝協会役員のいる施設／any＝どちらか
    q['association_role'] = get('association_role')
    if q['association_role'] not in (None, 'chair', 'officer', 'any'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（association_role: 選択肢にない値です）')
    # 姉妹園（同じ会社の施設）は、会社ごとに1施設だけ表示する（本部があれば本部、なければ先に登録された施設）
    q['hide_siblings'] = get('hide_siblings') == '1'
    # 一覧の目印で絞り込む：リスト重複（1＝電話番号が同じ施設がほかにある／0＝ない）、契約情報未登録（1＝ユーザーなのに契約情報がない）
    q['phone_duplicate'] = get('phone_duplicate')
    if q['phone_duplicate'] not in (None, '1', '0'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（phone_duplicate: 1 か 0 で指定してください）')
    q['has_siblings'] = get('has_siblings')      # 1＝同じ法人にほかの施設がある（姉妹園あり）／0＝ない
    if q['has_siblings'] not in (None, '1', '0'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（has_siblings: 1 か 0 で指定してください）')
    q['no_contract'] = get('no_contract')
    if q['no_contract'] not in (None, '1'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（no_contract: 1 で指定してください）')
    # 受注商材（契約情報の商材名）。その商材の契約がある施設だけ
    q['contract_product'] = (get('contract_product') or '')[:200] or None
    q['temperature'] = get('temperature')
    if q['temperature'] is not None and q['temperature'] not in TEMPERATURES:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（temperature: 選択肢にない値です）')
    q['source_id'] = num('source_id', True)
    q['next_call'] = get('next_call')
    if q['next_call'] not in (None, 'today', 'overdue', 'week', 'none'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（next_call: 選択肢にない値です）')
    # 最終架電（最後に架電した日。日本時間の日付で比べる）。'range' のときは last_from〜last_to（どちらも含む。片方だけでもよい）
    q['last_call'] = get('last_call')
    if q['last_call'] not in (None, 'never', 'range', *LAST_CALL_WITHIN, *LAST_CALL_OVER):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（last_call: 選択肢にない値です）')
    for k in ('last_from', 'last_to'):
        q[k] = _filter_date(get(k)) if q['last_call'] == 'range' else None
    q['rating_min'] = num('rating_min', lo=0, hi=5)
    q['rating_max'] = num('rating_max', lo=0, hi=5)       # 口コミ評価は 下限〜上限 の幅で絞れる（どちらもその値を含む）
    q['reviews_min'] = num('reviews_min', True, lo=0)
    q['sort'] = get('sort') or 'next_call_at'
    if q['sort'] not in SORTS:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（sort: 選択肢にない値です）')
    q['order'] = 'DESC' if get('order') == 'desc' else 'ASC'
    q['page'] = num('page', True, lo=1) or 1
    q['per_page'] = num('per_page', True, lo=1, hi=100) or 50
    # 件数は全件を数えるので、ページ送り等で件数が変わらない場合はクライアントが skip_count=1 で省略する
    q['skip_count'] = get('skip_count') == '1'
    return q


NO_INDUSTRY_PARAM = '__none__'
# 電話番号が同じ施設がほかにある（一覧の「リスト重複」の目印）。統合はせず、施設（カルテ）は別々のまま
PHONE_DUPLICATE_EXISTS = '''EXISTS (SELECT 1 FROM telema_companies dup WHERE dup.phone_normalized = c.phone_normalized AND dup.id <> c.id AND dup.is_active = 1)'''
PHONE_DUPLICATE_COND = f"COALESCE(c.phone_normalized IS NOT NULL AND c.phone_normalized <> '' AND {PHONE_DUPLICATE_EXISTS}, FALSE)"
PHONE_DUPLICATE_COLUMN = f'{PHONE_DUPLICATE_COND} AS phone_duplicate'
# 同じ法人（会社）に、ほかの施設がある（一覧の「姉妹園あり」の目印）
HAS_SIBLINGS_COND = '(c.organization_id IS NOT NULL AND EXISTS (SELECT 1 FROM telema_companies sib WHERE sib.organization_id = c.organization_id AND sib.id <> c.id AND sib.is_active = 1))'
HAS_SIBLINGS_COLUMN = f'{HAS_SIBLINGS_COND} AS has_siblings'


def _filtered_companies(q, user):
    """一覧と Excel 出力で共通の絞り込み。(FROM 以降の SQL, パラメータ, ORDER BY) を返す"""
    vis_sql, vis_params = company_visibility(user)
    where = ['c.is_active = 1', vis_sql]
    params = list(vis_params)

    if q['q']:
        # search_text（施設名・カナ・住所・電話・法人名・担当者名）の部分一致。電話番号は区切りを除いた数字でも探す
        digits = ''.join(ch for ch in q['q'] if ch.isdigit())
        if len(digits) >= 3 and digits != q['q']:
            where.append('(c.search_text ILIKE %s OR c.search_text ILIKE %s)')
            params += [f'%{escape_like(q["q"])}%', f'%{digits}%']
        else:
            where.append('c.search_text ILIKE %s')
            params.append(f'%{escape_like(q["q"])}%')
    if q['status_id'] is not None:
        where.append('c.status_id = %s')
        params.append(q['status_id'])
    if q['category'] == 'not_started':
        where.append("(c.status_id IS NULL OR s.category = 'not_started')")
    elif q['category']:
        where.append('s.category = %s')
        params.append(q['category'])
    if q['visit_purpose'] == 'none':
        where.append(f'{LATEST_VISIT_PURPOSE_ID} IS NULL')
    elif q['visit_purpose'] is not None:
        where.append(f'{LATEST_VISIT_PURPOSE_ID} = %s')
        params.append(q['visit_purpose'])
    if q['user'] is not None:
        where.append('c.is_user = %s')
        params.append(int(q['user']))
    if q['industry']:
        names = [v for v in q['industry'] if v != NO_INDUSTRY_PARAM]
        conds = []
        if names:
            conds.append('c.industry = ANY(%s)')
            params.append(names)
        if NO_INDUSTRY_PARAM in q['industry']:
            conds.append("COALESCE(btrim(c.industry), '') = ''")
        where.append(f"({' OR '.join(conds)})")
    for col in ('prefecture', 'city', 'temperature'):
        if q[col]:
            where.append(f'c.{col} = %s')
            params.append(q[col])
    if q['assigned'] == 'me':
        where.append('c.assigned_user_id = %s')
        params.append(user['id'])
    elif q['assigned'] == 'none':
        where.append('c.assigned_user_id IS NULL')
    elif q['assigned'] is not None:
        where.append('c.assigned_user_id = %s')
        params.append(q['assigned'])
    for kind in TAG_KINDS:
        if q[kind.key] == 'none':
            where.append(f'NOT EXISTS (SELECT 1 FROM {kind.link} l WHERE l.company_id = c.id)')
        elif q[kind.key] is not None:
            where.append(f'EXISTS (SELECT 1 FROM {kind.link} l WHERE l.company_id = c.id AND l.{kind.fk} = %s)')
            params.append(q[kind.key])
    vendor_exists = 'EXISTS (SELECT 1 FROM telema_company_vendors v WHERE v.company_id = c.id AND v.is_active = 1'
    if q['vendor'] == 'none':
        where.append(f'NOT {vendor_exists})')
    elif q['vendor'] is not None:
        where.append(f'{vendor_exists} AND v.competitor_id = %s)')
        params.append(q['vendor'])
    if q['rating_min'] is not None:
        where.append('c.google_rating >= %s')
        params.append(q['rating_min'])
    if q['rating_max'] is not None:
        where.append('c.google_rating <= %s')
        params.append(q['rating_max'])
    if q['reviews_min'] is not None:
        where.append('c.google_review_count >= %s')
        params.append(q['reviews_min'])
    if q['source_id'] is not None:
        where.append('c.id IN (SELECT cs.company_id FROM telema_company_sources cs WHERE cs.source_id = %s)')
        params.append(q['source_id'])
    if q['next_call']:
        today_start, today_end = jst_day_range(0)
        if q['next_call'] == 'today':
            where.append('c.next_call_at < %s')
            params.append(today_end)
        elif q['next_call'] == 'overdue':
            where.append('c.next_call_at < %s')
            params.append(today_start)
        elif q['next_call'] == 'week':
            where.append('c.next_call_at < %s')
            params.append(jst_day_range(7)[1])
        else:
            where.append('c.next_call_at IS NULL')

    if q['last_call'] in LAST_CALL_WITHIN:
        where.append('c.last_called_at >= %s')
        params.append(jst_day_range(1 - LAST_CALL_WITHIN[q['last_call']])[0])
    elif q['last_call'] in LAST_CALL_OVER:
        where.append('c.last_called_at < %s')
        params.append(jst_day_range(1 - LAST_CALL_OVER[q['last_call']])[0])
    elif q['last_call'] == 'never':
        where.append('c.last_called_at IS NULL')
    elif q['last_call'] == 'range':
        if q['last_from']:
            where.append('c.last_called_at >= %s')
            params.append(_jst_midnight(q['last_from']))
        if q['last_to']:
            where.append('c.last_called_at < %s')
            params.append(_jst_midnight(q['last_to'], 1))

    if q['phone_duplicate'] is not None:
        where.append(PHONE_DUPLICATE_COND if q['phone_duplicate'] == '1' else f'NOT {PHONE_DUPLICATE_COND}')
    if q['has_siblings'] is not None:
        where.append(HAS_SIBLINGS_COND if q['has_siblings'] == '1' else f'NOT {HAS_SIBLINGS_COND}')
    if q['no_contract']:
        where.append(NO_CONTRACT_COND)
    if q['contract_product']:
        where.append('EXISTS (SELECT 1 FROM telema_contracts ct WHERE ct.company_id = c.id AND ct.is_active = 1 AND ct.product_name = %s)')
        params.append(q['contract_product'])

    if q['association_role'] == 'chair':
        where.append(ASSOCIATION_CHAIR_EXISTS)
    elif q['association_role'] == 'officer':
        where.append(ASSOCIATION_OFFICER_EXISTS)
    elif q['association_role'] == 'any':
        where.append(f'({ASSOCIATION_CHAIR_EXISTS} OR {ASSOCIATION_OFFICER_EXISTS})')

    def from_clause(conds):
        return f'''FROM telema_companies c
      LEFT JOIN telema_call_statuses s ON s.id = c.status_id
      LEFT JOIN telema_organizations o ON o.id = c.organization_id
      LEFT JOIN users u ON u.id = c.assigned_user_id
      WHERE {' AND '.join(conds)}'''

    if q['hide_siblings']:
        # ほかの絞り込みに合う施設の中から、会社ごとに1施設（本部を優先）だけ残す。会社に属していない施設は、そのまま全部出す
        keep = f'SELECT DISTINCT ON (COALESCE(c.organization_id, -c.id)) c.id {from_clause(where)} ORDER BY COALESCE(c.organization_id, -c.id), c.is_headquarters DESC, c.id'
        where = [*where, f'c.id IN ({keep})']
        params = [*params, *params]
    frm = from_clause(where)
    order = ', '.join(p if p.endswith('IS NULL') else f'{p} {q["order"]}' for p in SORTS[q['sort']]) + ', c.id'

    return frm, params, order


@bp.get('/companies')
def list_companies():
    q = _list_query()
    frm, params, order = _filtered_companies(q, current_user())
    d = db()
    rows = d.all(
        f'''SELECT c.id, c.company_name, o.name AS organization_name, c.phone, c.city, c.industry,
              c.google_rating, c.google_review_count, c.status_id, s.label AS status_label, s.category AS status_category, c.is_user, c.temperature,
              (SELECT ct.name FROM telema_contacts ct WHERE ct.company_id = c.id AND ct.is_active = 1 AND ct.name IS NOT NULL
                 ORDER BY ct.is_decision_maker DESC, ct.updated_at DESC LIMIT 1) AS contact_name,
              c.last_called_at, c.next_call_at, c.call_count, c.assigned_user_id, u.display_name AS assigned_user_name, c.updated_at,
              {CONTRACT_COUNT_COLUMN}, {ASSOCIATION_CHAIR_COLUMN}, {ASSOCIATION_OFFICER_COLUMN}, {VISIT_STATUS_COLUMN}, {PHONE_DUPLICATE_COLUMN}, {HAS_SIBLINGS_COLUMN}, {', '.join(k.names_column for k in TAG_KINDS)}
            {frm} ORDER BY {order} LIMIT %s OFFSET %s''',
        [*params, q['per_page'], (q['page'] - 1) * q['per_page']],
    )
    total = None if q['skip_count'] else d.value(f'SELECT COUNT(*) {frm}', params)
    return jsonify({'total': total, 'page': q['page'], 'per_page': q['per_page'], 'items': rows})


EXPORT_MAX = 20000
EXPORT_HEADER = ['法人名', '園名', '決裁者名', '住所', '電話番号']


@bp.get('/companies/export')
def export_companies():
    """今の絞り込み（一覧と同じ条件・同じ並び順。ページは無視して全件）を Excel（.xlsx）にして返す。
    列は 法人名・園名・決裁者名・住所・電話番号。決裁者名は、決裁者に印を付けた担当者（施設の担当者と、法人に登録した担当者。複数いれば「、」でつなぐ）。
    見える施設は一覧と同じ（担当外の施設は出ない）。出力のたびに操作ログを残す"""
    q = _list_query()
    user = current_user()
    frm, params, order = _filtered_companies(q, user)
    d = db()
    rows = d.all(
        f'''SELECT o.name AS organization_name, c.company_name, c.address, c.phone,
              (SELECT string_agg(DISTINCT ct.name, '、') FROM telema_contacts ct
                WHERE ct.is_active = 1 AND ct.is_decision_maker = 1 AND ct.name IS NOT NULL AND btrim(ct.name) <> ''
                  AND (ct.company_id = c.id OR (ct.company_id IS NULL AND c.organization_id IS NOT NULL AND ct.organization_id = c.organization_id))) AS decision_makers
            {frm} ORDER BY {order} LIMIT %s''',
        [*params, EXPORT_MAX + 1])
    if len(rows) > EXPORT_MAX:
        raise ApiError(400, 'too_many', f'該当が{EXPORT_MAX:,}件を超えています。絞り込みを増やしてから出力してください')
    data = build_xlsx('リスト', EXPORT_HEADER, [[r['organization_name'], r['company_name'], r['decision_makers'], r['address'], r['phone']] for r in rows])
    shown = {k: v for k, v in q.items() if v not in (None, False) and k not in ('page', 'per_page', 'skip_count', 'sort', 'order')}
    audit(d, user['id'], 'export', 'company_list', None, None, {'count': len(rows), 'filters': shown})
    name = f'リスト_{datetime.now(JST).strftime("%Y%m%d_%H%M")}.xlsx'
    return Response(data, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={
        'Content-Disposition': f"attachment; filename=list.xlsx; filename*=UTF-8''{quote(name)}",
        'X-Export-Count': str(len(rows)), 'Cache-Control': 'no-store'})


@bp.get('/companies/facets')
def company_facets():
    """絞り込み候補（業種・都道府県・市区町村・受注商材）。prefecture を指定すると市区町村をその県に絞る"""
    vis_sql, vis_params = company_visibility(current_user())
    prefecture = (request.args.get('prefecture') or '')[:10] or None
    d = db()
    industries = d.all(
        f'''SELECT c.industry AS value, COUNT(*) AS n FROM telema_companies c WHERE c.is_active = 1 AND c.industry IS NOT NULL AND {vis_sql}
            GROUP BY c.industry ORDER BY n DESC LIMIT 100''', vis_params)
    prefectures = d.all(
        f'''SELECT c.prefecture AS value, COUNT(*) AS n FROM telema_companies c WHERE c.is_active = 1 AND c.prefecture IS NOT NULL AND {vis_sql}
            GROUP BY c.prefecture''', vis_params)
    cities = d.all(
        f'''SELECT c.city AS value, COUNT(*) AS n FROM telema_companies c WHERE c.is_active = 1 AND c.city IS NOT NULL AND {vis_sql}
              AND (%s::text IS NULL OR c.prefecture = %s)
            GROUP BY c.city ORDER BY n DESC LIMIT 200''', [*vis_params, prefecture, prefecture])
    # 受注商材：契約情報の商材名ごとの、契約がある施設の数（一覧の「受注商材」の絞り込み候補）
    products = d.all(
        f'''SELECT ct.product_name AS value, COUNT(DISTINCT ct.company_id) AS n FROM telema_contracts ct
              JOIN telema_companies c ON c.id = ct.company_id AND c.is_active = 1
             WHERE ct.is_active = 1 AND ct.product_name <> '' AND {vis_sql}
            GROUP BY ct.product_name ORDER BY n DESC, ct.product_name LIMIT 100''', vis_params)
    return jsonify({'industries': industries, 'prefectures': prefectures, 'cities': cities, 'products': products})


@bp.get('/companies/associations')
def companies_associations():
    """施設ごとの加盟協会（事例管理の協会での絞り込み用）。ids はカンマ区切りの施設ID（500件まで）。見えない施設は結果に含めない"""
    ids = []
    for x in (request.args.get('ids') or '').split(',')[:500]:
        if x.strip():
            ids.append(parse_id(x.strip()))
    if not ids:
        return jsonify({'items': []})
    vis_sql, vis_params = company_visibility(current_user())
    rows = db().all(
        f'''SELECT c.id AS company_id,
                  COALESCE((SELECT json_agg(json_build_object('id', m.id, 'name', m.name) ORDER BY m.sort_order, m.id)
                              FROM {ASSOCIATION.link} l JOIN {ASSOCIATION.master} m ON m.id = l.{ASSOCIATION.fk} WHERE l.company_id = c.id), '[]'::json) AS associations
             FROM telema_companies c WHERE c.id = ANY(%s) AND c.is_active = 1 AND {vis_sql}''', [ids, *vis_params])
    return jsonify({'items': rows})


# ---------- 編集 ----------
def _text(mx):
    return Str(max=mx, nullable=True)


COMPANY_PATCH = {
    'company_name': Str(min=1, max=200),
    'name_kana': _text(200),
    'facility_code': _text(50),
    'corporate_number': Str(pattern=r'\d{13}', pattern_msg='法人番号は13桁の数字です', nullable=True),
    'phone': _text(30),
    'phone_alt': _text(30),
    'website': _text(500),
    'postal_code': _text(10),
    'address': _text(300),
    'industry': _text(100),
    'employee_count': Int(min=0, nullable=True),
    'google_rating': Num(min=0, max=5, nullable=True),
    'google_review_count': Int(min=0, nullable=True),
    'map_url': _text(1000),
    **{f: Str(max=500, pattern=r'https?://\S+', pattern_msg='リンクは http:// または https:// から始まるURLで入力してください', nullable=True) for f in LINK_FIELDS},
    'notes': _text(2000),
    'interest': _text(500),
    'pain_point': _text(500),
    'decision_timing': _text(100),
    'budget': _text(100),
    'current_service': _text(200),
    'competitor': _text(200),
    'ng_reason': _text(500),
    'next_action': _text(500),
    'current_note': _text(2000),
    # カルテ項目以外の営業状態（利用者が明示的に設定するもの）
    'status_id': Int(nullable=True),
    'temperature': Enum(TEMPERATURES),
    'next_call_at': IsoDatetime(nullable=True),
    'assigned_user_id': Int(nullable=True),
    'visited_at': IsoDatetime(nullable=True),  # 初回訪問した日時。入っている施設は訪問ルートから外す
    'is_user': Bool(),  # ユーザー（導入済み）。営業ステータスとは別に持つ
}


def derived_columns(v):
    """入力値から正規化列を作る"""
    d = {}
    if 'company_name' in v:
        d['company_name_normalized'] = normalize_company_name(v['company_name'])
    if 'phone' in v:
        d['phone'] = display_phone(v['phone'])
        d['phone_normalized'] = normalize_phone(v['phone'])
    if 'website' in v:
        d['website_domain'] = extract_domain(v['website'])
    if 'postal_code' in v:
        d['postal_code'] = normalize_postal_code(v['postal_code'])
    if 'address' in v:
        a = v['address'] or ''
        d['address_normalized'] = normalize_address(a) or None
        d['prefecture'], d['city'] = split_prefecture_city(a)
    return d


def load_visible_company(company_id):
    vis_sql, vis_params = company_visibility(current_user())
    company = db().first(f'SELECT c.* FROM telema_companies c WHERE c.id = %s AND c.is_active = 1 AND {vis_sql}', [company_id, *vis_params])
    if not company:
        raise not_found('会社')
    company.pop('search_text', None)
    return company


@bp.get('/companies/<id>')
def get_company(id):
    id = parse_id(id)
    company = load_visible_company(id)
    d = db()
    org_id = company['organization_id']
    company.update(d.first(f'SELECT {VISIT_STATUS_COLUMN} FROM telema_companies c WHERE c.id = %s', (id,)))      # 訪問ステータス（架電のステータスとは別）
    return jsonify({
        'company': company,
        'organization': d.first('SELECT * FROM telema_organizations WHERE id = %s', (org_id,)) if org_id else None,
        'contacts': d.all(
            '''SELECT * FROM telema_contacts WHERE is_active = 1 AND (company_id = %s OR (company_id IS NULL AND organization_id = %s))
               ORDER BY is_decision_maker DESC, updated_at DESC''', (id, org_id)),
        'sources': d.all(
            '''SELECT cs.id, cs.source_id, cs.source_row, cs.created_at, ls.name, ls.source_type, ij.file_name
               FROM telema_company_sources cs LEFT JOIN telema_list_sources ls ON ls.id = cs.source_id
               LEFT JOIN telema_import_jobs ij ON ij.id = cs.import_job_id
               WHERE cs.company_id = %s ORDER BY cs.created_at''', (id,)),
        'field_sources': d.all('SELECT field, source, source_ref, confidence, updated_at FROM telema_company_field_sources WHERE company_id = %s', (id,)),
        'siblings': d.all(
            '''SELECT c.id, c.company_name, c.is_user, c.is_headquarters, s.label AS status_label FROM telema_companies c LEFT JOIN telema_call_statuses s ON s.id = c.status_id
               WHERE c.organization_id = %s AND c.id <> %s AND c.is_active = 1 ORDER BY c.is_headquarters DESC, c.company_name LIMIT 50''', (org_id, id)) if org_id else [],
        # 電話番号が同じ施設（リスト重複）。姉妹園と同じように、カルテ上部のボタンで切り替えられる。統合はせず、施設は別々のまま
        'same_phone': d.all(
            '''SELECT c.id, c.company_name, c.is_user, c.is_headquarters, s.label AS status_label FROM telema_companies c LEFT JOIN telema_call_statuses s ON s.id = c.status_id
               WHERE c.phone_normalized = %s AND c.id <> %s AND c.is_active = 1 ORDER BY c.company_name, c.id LIMIT 50''', (company['phone_normalized'], id)) if company['phone_normalized'] else [],
        # タイムラインに出す「リスト割り振り」（担当者に割り振った日時と、割り振られた担当者）
        'assignments': d.all(
            '''SELECT a.id, a.created_at AS at, u.display_name AS assignee_name FROM telema_audit_logs a
               LEFT JOIN users u ON u.id = (a.after_json::json->>'assigned_user_id')::int
               WHERE a.action = 'list_assign' AND a.entity_type = 'company' AND a.entity_id = %s ORDER BY a.created_at DESC, a.id DESC LIMIT 50''', (id,)),
        'pending_suggestions': d.value("SELECT COUNT(*) FROM telema_ai_suggestions WHERE company_id = %s AND status = 'pending'", (id,)),
        'summary_suggestion': _summary_draft(d, id),
        'contracts': _shared_contracts(d, current_user(), id, org_id),
        'vendors': _vendors(d, id),                  # 今入っている制作企業（競合企業とサービス）
        **{kind.field: d.all(kind.of_company, (id,)) for kind in TAG_KINDS},
    })


def _shared_contracts(d, user, company_id, org_id):
    """契約情報。同じ法人の施設（姉妹園）の契約も共有して返す（この施設の契約には company_id が自分、姉妹園の契約には company_name が付く）。
    can_edit は、その契約の施設を編集できるか（一般は担当の施設だけ）"""
    rows = d.all(
        f"""SELECT ct.*, u.display_name AS assigned_user_name, c2.company_name, c2.assigned_user_id AS company_assigned_user_id
              FROM telema_contracts ct LEFT JOIN users u ON u.id = ct.assigned_user_id
              JOIN telema_companies c2 ON c2.id = ct.company_id AND c2.is_active = 1
             WHERE ct.is_active = 1 AND (ct.company_id = %s OR (%s::int IS NOT NULL AND c2.organization_id = %s))
             ORDER BY ct.contract_date DESC, ct.id DESC""", (company_id, org_id, org_id))
    for r in rows:
        r['can_edit'] = can_edit_company(user, r.pop('company_assigned_user_id'))
    return rows


def _vendors(d, company_id):
    from .competitors import vendors_of      # competitors はこのモジュールを使うので、ここで読み込む
    return vendors_of(d, company_id)


def _summary_draft(d, company_id):
    """未決定のAIサマリー案（最新の1件）"""
    row = d.first(
        '''SELECT id, payload_json, model, created_at FROM telema_ai_suggestions
           WHERE company_id = %s AND suggestion_type = 'summary' AND status = 'pending' ORDER BY id DESC LIMIT 1''', (company_id,))
    if not row:
        return None
    p = json.loads(row['payload_json']) if isinstance(row['payload_json'], str) else row['payload_json']
    return {'id': row['id'], 'summary': p['after']['summary'], 'next_action': p['after'].get('next_action'), 'calls': p.get('calls', 0),
            'model': row['model'], 'created_at': row['created_at']}


def _company_out(row):
    row.pop('search_text', None)
    return row


def organization_id_for_name(d, name):
    """会社名（法人名）から法人を探す。同じ名前の法人があればそれを、なければ作る。同じ会社名の施設どうしは姉妹園になる"""
    norm = normalize_company_name(name)
    found = d.first('SELECT id FROM telema_organizations WHERE name_normalized = %s LIMIT 1', (norm,)) if norm else None
    return found['id'] if found else d.value('INSERT INTO telema_organizations (name, name_normalized) VALUES (%s, %s) RETURNING id', (name, norm))


def change_company_organization(d, user, company, name):
    """基本情報の「会社名」の変更。同じ名前の会社があればその姉妹園になり、なければ新しい会社名になる。空にするとどの会社にも属さない。
    この施設だけが属している会社は、名前をその場で直す（姉妹園が1件もない会社が残らないように）。ほかの施設もいる会社の名前は変えず、この施設だけが移る"""
    name = (name or '').strip()
    current = company['organization_id']
    if not name:
        new = None
    else:
        norm = normalize_company_name(name)
        found = d.first('SELECT id FROM telema_organizations WHERE name_normalized = %s LIMIT 1', (norm,))
        if found:
            new = found['id']
        elif current is not None and d.value('SELECT COUNT(*) FROM telema_companies WHERE organization_id = %s AND is_active = 1', (current,)) <= 1:
            before = d.first('SELECT name FROM telema_organizations WHERE id = %s', (current,))
            d.run('UPDATE telema_organizations SET name = %s, name_normalized = %s, updated_at = telema_now() WHERE id = %s', (name, norm, current))
            audit(d, user['id'], 'update', 'organization', current, {'name': before['name']}, {'name': name})
            return
        else:
            new = organization_id_for_name(d, name)
    if new != current:
        d.run('UPDATE telema_companies SET organization_id = %s, is_headquarters = 0, updated_at = telema_now() WHERE id = %s', (new, company['id']))
        audit(d, user['id'], 'update', 'company_organization', company['id'], {'organization_id': current}, {'organization_id': new})


@bp.post('/companies')
def create_company():
    raw = body()
    b = parse({**COMPANY_PATCH, 'organization_name': Str(max=200, optional=True)}, raw, partial=True)
    if 'company_name' not in b:
        parse({'company_name': COMPANY_PATCH['company_name']}, raw)
    organization_name = b.pop('organization_name', None)
    if 'is_user' in b:
        b['is_user'] = int(b['is_user'])
    user = current_user()
    d = db()
    organization_id = organization_id_for_name(d, organization_name) if organization_name else None
    values = {
        **b,
        **derived_columns(b),
        'organization_id': organization_id,
        'assigned_user_id': b.get('assigned_user_id') if b.get('assigned_user_id') is not None else (user['id'] if user['role'] == 'sales' else None),
    }
    cols = list(values)
    row = d.first(
        f'INSERT INTO telema_companies ({", ".join(cols)}) VALUES ({", ".join(["%s"] * len(cols))}) RETURNING *',
        [values[k] for k in cols],
    )
    for f in (k for k in b if k in COMPANY_FIELDS and b[k] is not None):
        d.run("INSERT INTO telema_company_field_sources (company_id, field, source, updated_by) VALUES (%s, %s, 'manual', %s)", (row['id'], f, user['id']))
    row = _company_out(row)
    audit(d, user['id'], 'create', 'company', row['id'], None, row)
    return jsonify(row), 201


@bp.get('/companies/duplicates')
def find_duplicates():
    """手入力で登録する前の重複確認。電話番号の一致・施設名＋住所の一致・施設名の一致（同じ都道府県）を返す。
    担当外の施設も含めて探す（二重登録を防ぐため。返すのは名前と住所だけ）"""
    a = request.args
    v = derived_columns({k: (a.get(k) or '').strip()[:300] for k in ('company_name', 'phone', 'address')})
    name, phone, addr, pref = v.get('company_name_normalized'), v.get('phone_normalized'), v.get('address_normalized'), v.get('prefecture')
    if not (name or phone):
        return jsonify([])
    rows = db().all(
        '''SELECT id, company_name, address, phone, is_user,
              CASE WHEN %s::text IS NOT NULL AND phone_normalized = %s THEN 'phone'
                   WHEN %s::text IS NOT NULL AND company_name_normalized = %s AND address_normalized = %s THEN 'name_address'
                   ELSE 'name' END AS match
           FROM telema_companies
           WHERE is_active = 1 AND (
             (%s::text IS NOT NULL AND phone_normalized = %s)
             OR (%s <> '' AND company_name_normalized = %s AND (%s::text IS NULL OR prefecture = %s)))
           ORDER BY CASE WHEN %s::text IS NOT NULL AND phone_normalized = %s THEN 0 ELSE 1 END, id
           LIMIT 10''',
        (phone, phone, addr, name, addr, phone, phone, name or '', name or '', pref, pref, phone, phone),
    )
    return jsonify(rows)


@bp.post('/companies/bulk-assign')
def bulk_assign():
    """営業担当の一括割当（manager/admin のみ）。assigned_user_id = null で割当を外す"""
    require_role('manager', 'admin')
    b = parse({'company_ids': IntList(min_len=1, max_len=500), 'assigned_user_id': Int(min=1, nullable=True)}, body())
    user = current_user()
    d = db()
    target_user = b['assigned_user_id']
    if target_user is not None and not d.first('SELECT id FROM users WHERE id = %s', (target_user,)):
        raise not_found('営業担当')
    ids = list(dict.fromkeys(b['company_ids']))
    before = d.all('SELECT id, assigned_user_id FROM telema_companies WHERE is_active = 1 AND id = ANY(%s)', (ids,))
    changed = [r for r in before if r['assigned_user_id'] != target_user]
    for r in changed:
        d.run('UPDATE telema_companies SET assigned_user_id = %s, updated_at = telema_now() WHERE id = %s', (target_user, r['id']))
        audit(d, user['id'], 'assign', 'company', r['id'], {'assigned_user_id': r['assigned_user_id']}, {'assigned_user_id': target_user})
        record_list_assign(d, user, r['id'], r['assigned_user_id'], target_user)      # 担当者に割り振ったら、ステータスを「未アプローチ」にして、タイムラインに残す
    return jsonify({'updated': len(changed), 'unchanged': len(before) - len(changed), 'not_found': len(ids) - len(before)})


@bp.post('/companies/bulk-status')
def bulk_status():
    """ステータスの一括変更（manager/admin のみ。担当者への割り振りの前に、リストのステータスをそろえるのに使う）。status_id = null で未設定に戻す"""
    require_role('manager', 'admin')
    b = parse({'company_ids': IntList(min_len=1, max_len=500), 'status_id': Int(min=1, nullable=True)}, body())
    user = current_user()
    d = db()
    status_id = b['status_id']
    if status_id is not None and not d.first('SELECT id FROM telema_call_statuses WHERE id = %s', (status_id,)):
        raise not_found('ステータス')
    ids = list(dict.fromkeys(b['company_ids']))
    before = d.all('SELECT id, status_id FROM telema_companies WHERE is_active = 1 AND id = ANY(%s)', (ids,))
    changed = [r for r in before if r['status_id'] != status_id]
    for r in changed:
        d.run('UPDATE telema_companies SET status_id = %s, updated_at = telema_now() WHERE id = %s', (status_id, r['id']))
        audit(d, user['id'], 'update', 'company', r['id'], {'status_id': r['status_id']}, {'status_id': status_id})
    return jsonify({'updated': len(changed), 'unchanged': len(before) - len(changed), 'not_found': len(ids) - len(before)})


@bp.post('/companies/bulk-delete')
def bulk_delete():
    """施設をリストから削除する（履歴は残すため is_active = 0）。sales は自分の担当と未割当のみ"""
    b = parse({'company_ids': IntList(min_len=1, max_len=500)}, body())
    user = current_user()
    vis_sql, vis_params = company_visibility(user)
    d = db()
    ids = list(dict.fromkeys(b['company_ids']))
    targets = d.all(f'SELECT id, assigned_user_id FROM telema_companies c WHERE c.is_active = 1 AND {vis_sql} AND c.id = ANY(%s)', [*vis_params, ids])
    deletable = [r for r in targets if can_edit_company(user, r['assigned_user_id'])]
    for r in deletable:
        d.run('UPDATE telema_companies SET is_active = 0, updated_at = telema_now() WHERE id = %s', (r['id'],))
        audit(d, user['id'], 'deactivate', 'company', r['id'], {'is_active': 1}, {'is_active': 0})
    return jsonify({'deleted': len(deletable), 'not_found': len(ids) - len(deletable)})


@bp.patch('/companies/<id>')
def update_company(id):
    id = parse_id(id)
    b = parse({**COMPANY_PATCH, 'organization_name': Str(max=200, nullable=True)}, body(), partial=True)
    if 'is_user' in b:
        b['is_user'] = int(b['is_user'])
    user = current_user()
    before = load_visible_company(id)
    if not can_edit_company(user, before['assigned_user_id']):
        raise forbidden()
    if 'assigned_user_id' in b and user['role'] == 'sales' and b['assigned_user_id'] not in (user['id'], None):
        raise ApiError(403, 'forbidden', '担当営業の変更は自分自身への割当のみ可能です')
    d = db()
    if b.get('next_call_at') and b['next_call_at'] != before['next_call_at']:
        check_recall_slot(d, (b['assigned_user_id'] if 'assigned_user_id' in b else before['assigned_user_id']) or user['id'], b['next_call_at'])
    if 'organization_name' in b:
        change_company_organization(d, user, before, b.pop('organization_name'))      # 会社名（法人名）。同じ会社名の施設どうしが姉妹園になる
    values = {**b, **derived_columns(b)}
    cols = list(values)
    if not cols:
        return jsonify(_company_out(d.first('SELECT * FROM telema_companies WHERE id = %s', (id,))))
    changed_fields = [k for k in b if k in COMPANY_FIELDS and before.get(k) != values[k]]
    row = d.first(
        f'UPDATE telema_companies SET {", ".join(f"{k} = %s" for k in cols)}, updated_at = telema_now() WHERE id = %s RETURNING *',
        [*[values[k] for k in cols], id],
    )
    if 'assigned_user_id' in b:
        record_list_assign(d, user, id, before['assigned_user_id'], b['assigned_user_id'], set_status='status_id' not in b)
        row = d.first('SELECT * FROM telema_companies WHERE id = %s', (id,))
    for f in changed_fields:
        d.run(
            '''INSERT INTO telema_company_field_sources (company_id, field, source, source_ref, confidence, updated_by, updated_at)
               VALUES (%s, %s, 'manual', NULL, NULL, %s, telema_now())
               ON CONFLICT (company_id, field) DO UPDATE SET source = 'manual', source_ref = NULL, confidence = NULL,
                 updated_by = excluded.updated_by, updated_at = excluded.updated_at''',
            (id, f, user['id']),
        )
    audit(d, user['id'], 'update', 'company', id, {k: before.get(k) for k in cols}, values)
    return jsonify(_company_out(row))


# ---------- 先方担当者 ----------
CONTACT_BODY = {
    'name': _text(100),
    'department': _text(100),
    'role': _text(100),
    'phone': _text(30),
    'email': Email(nullable=True),
    'is_decision_maker': Bool(),
    'is_association_chair': Bool(),     # 協会会長（決裁者とは別。一覧で王冠マークの目印になる）
    'is_association_officer': Bool(),   # 協会役員（協会会長とは別。一覧で銀の王冠の目印になる）
    'notes': _text(1000),
}


@bp.post('/companies/<id>/contacts')
def create_contact(id):
    id = parse_id(id)
    b = parse(CONTACT_BODY, body(), partial=True)
    user = current_user()
    company = load_visible_company(id)
    if not can_edit_company(user, company['assigned_user_id']):
        raise forbidden()
    d = db()
    row = d.first(
        '''INSERT INTO telema_contacts (company_id, organization_id, name, department, role, phone, email, is_decision_maker, is_association_chair, is_association_officer, notes, source)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'manual') RETURNING *''',
        (id, company['organization_id'], b.get('name'), b.get('department'), b.get('role'), b.get('phone'), b.get('email'),
         int(bool(b.get('is_decision_maker'))), int(bool(b.get('is_association_chair'))), int(bool(b.get('is_association_officer'))), b.get('notes')),
    )
    audit(d, user['id'], 'create', 'contact', row['id'], None, row)
    return jsonify(row), 201


@bp.patch('/contacts/<id>')
def update_contact(id):
    id = parse_id(id)
    b = parse({**CONTACT_BODY, 'is_active': Bool()}, body(), partial=True)
    user = current_user()
    d = db()
    before = d.first('SELECT * FROM telema_contacts WHERE id = %s', (id,))
    if not before:
        raise not_found('担当者')
    if before['company_id']:
        company = load_visible_company(before['company_id'])
        if not can_edit_company(user, company['assigned_user_id']):
            raise forbidden()
    elif user['role'] == 'sales':
        raise forbidden()
    values = dict(b)
    for flag in ('is_decision_maker', 'is_association_chair', 'is_association_officer'):
        if flag in b:
            values[flag] = int(b[flag])
    if 'is_active' in b:
        values['is_active'] = int(b['is_active'])
    cols = list(values)
    if not cols:
        return jsonify(before)
    # 手で直した担当者は手入力扱いにする
    row = d.first(
        f'''UPDATE telema_contacts SET {", ".join(f"{k} = %s" for k in cols)}, source = 'manual', confidence = NULL,
              updated_at = telema_now() WHERE id = %s RETURNING *''',
        [*[values[k] for k in cols], id],
    )
    audit(d, user['id'], 'deactivate' if b.get('is_active') is False else 'update', 'contact', id, before, row)
    return jsonify(row)
