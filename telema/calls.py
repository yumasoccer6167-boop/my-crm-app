"""架電履歴。原文(raw_note)を最優先で保存し、AI解析はこの保存とは独立して後から実行する（AI障害で履歴が失われない）。"""
from datetime import datetime

from flask import jsonify

from .agenda import check_recall_slot
from .analytics import SCHEDULING_STATUS
from .common import JST, audit, can_edit_company
from .companies import load_visible_company
from .context import ApiError, body, current_user, db, forbidden, not_found
from .routes import bp
from .validate import Enum, Field, Int, Invalid, IsoDatetime, Str, now_iso, parse, parse_id

# 訪問の内容が「営業」のときだけ残せる項目（名前で判定する）
SALES_PURPOSE_NAME = '営業'
# 支払い内容（商品の月額・回数、サーバーの月額・回数、CB＝キャッシュバック料金）。営業の訪問記録には結果によらず残せる。返事待ち対応は、結果が「受注」のときだけ
_PAYMENT_LABELS = {'sales_product_monthly': '商品の月額', 'sales_product_term': '商品の回数', 'sales_server_monthly': 'サーバーの月額',
                   'sales_server_term': 'サーバーの回数', 'sales_cashback': 'CB'}
# 支払いの回数（商品・サーバー）。現金一括（cash）・自社回収（inhouse）・12〜84回
PAYMENT_TERMS = ['cash', 'inhouse', '12', '24', '36', '48', '60', '72', '84']
# 営業の結果。即決受注（won）・返事待ち（waiting）・NG（ng）・再営業（resales）。返事待ち／再営業は次回日時を付けられ、即決受注は受注金額・粗利・台数を残せる
SALES_RESULTS = ['won', 'waiting', 'ng', 'resales']
_SALES_FIELDS = {'sales_product': '商材', 'sales_result': '結果', 'sales_followup_at': '次回日時',
                 'sales_amount': '受注金額', 'sales_gross_profit': '粗利', 'sales_units': '台数', **_PAYMENT_LABELS}
_FOLLOWUP_RESULTS = ('waiting', 'resales')
# 初回訪問の結果。営業時間設定（scheduled：営業の日時を決めた）・見込みなし（no_prospect）。訪問の内容が「初回訪問」の訪問記録だけ。営業時間設定は営業の日時を付けられる
FIRST_PURPOSE_NAME = '初回訪問'
FIRST_RESULTS = ['scheduled', 'no_prospect']
_FIRST_FIELDS = {'first_result': '結果', 'first_followup_at': '営業の日時'}
# 返事待ち対応（record_type = reply）。営業で「返事待ち」にした訪問への、その後の対応。結果は 受注（won）・NG（ng）・再営業（resales）の3つで、営業の訪問記録と同じ列（sales_*）に持つ。
# 受注は商材・受注金額・粗利・台数、再営業は次回日時を付けられる。どの返事待ちへの対応かは reply_to_id（省略すると、その施設で対応していない一番新しい返事待ち）
REPLY_RESULTS = ('won', 'ng', 'resales')
_WON_FIELDS = {'sales_amount': '受注金額', 'sales_gross_profit': '粗利', 'sales_units': '台数'}
# 事前対応（record_type = pre）。訪問の前後の対応を、フラグで残す。フラグは 訪問前連絡（precheck）・リスケ（reschedule）・詰め直しNG（retake_ng）・リスケ未定（reschedule_tbd）から1つ（必須）。
# メモ・日時・話した相手・部署は他の記録と同じ。施設のステータス・次回架電・架電件数・各集計（架電・訪問・営業）には影響しない
PRE_RESULTS = {'precheck': '訪問前連絡', 'reschedule': 'リスケ', 'retake_ng': '詰め直しNG', 'reschedule_tbd': 'リスケ未定'}

# 商材は複数登録できる（sales_items）。商材ごとに 商材・支払い内容、受注なら受注金額・粗利・台数 を持つ。
# 記録側の sales_*（商材・支払い内容）は先頭の商材、受注金額・粗利・台数は全商材の合計にそろえる（集計・一覧は今までどおりそれを使う）
MAX_ITEMS = 10
_ITEM_PAY = ('product_monthly', 'product_term', 'server_monthly', 'server_term', 'cashback')
_ITEM_SUM = ('amount', 'gross_profit', 'units')
_ITEM_COLS = ('product', *_ITEM_PAY, *_ITEM_SUM)
ITEM_BODY = {
    'product': Str(max=200, nullable=True, optional=True),
    'product_monthly': Int(min=0, nullable=True, optional=True),
    'product_term': Enum(PAYMENT_TERMS, nullable=True, optional=True),
    'server_monthly': Int(min=0, nullable=True, optional=True),
    'server_term': Enum(PAYMENT_TERMS, nullable=True, optional=True),
    'cashback': Int(min=0, nullable=True, optional=True),
    'amount': Int(min=0, nullable=True, optional=True),
    'gross_profit': Int(nullable=True, optional=True),   # マイナスも可
    'units': Int(min=0, nullable=True, optional=True),
}
# 一覧・タイムラインに付ける、商材の行（sales_items）
ITEMS_SELECT = ("(SELECT COALESCE(json_agg(json_build_object('product', i.product, 'product_monthly', i.product_monthly, 'product_term', i.product_term, "
                "'server_monthly', i.server_monthly, 'server_term', i.server_term, 'cashback', i.cashback, 'amount', i.amount, "
                "'gross_profit', i.gross_profit, 'units', i.units) ORDER BY i.pos), '[]'::json) FROM telema_call_items i WHERE i.call_id = cl.id) AS sales_items")


class _Items(Field):
    """商材の行の配列。何も入っていない行は除く（null は「商材なし」）"""

    def check(self, v):
        if not isinstance(v, list):
            raise Invalid('配列で入力してください')
        if len(v) > MAX_ITEMS:
            raise Invalid(f'{MAX_ITEMS}件以内で指定してください')
        out = []
        for x in v:
            if not isinstance(x, dict):
                raise Invalid('商材の形式が正しくありません')
            parsed = parse(ITEM_BODY, x)
            item = {k: parsed.get(k) for k in _ITEM_COLS}
            item['product'] = item['product'] or None
            if any(val is not None for val in item.values()):
                out.append(item)
        return out


CALL_BODY = {
    'raw_note': Str(max=5000, trim=False, default=''),
    'called_at': IsoDatetime(optional=True),
    'result_status_id': Int(nullable=True, optional=True),
    'contact_id': Int(nullable=True, optional=True),
    'phone_number': Str(max=30, nullable=True, optional=True),
    # 利用者が画面で明示的に決めた次回予定（AI提案の自動反映ではない）
    'next_call_at': IsoDatetime(nullable=True, optional=True),
    'next_action': Str(max=500, nullable=True, optional=True),
    # どの部署の記録か（営業部・制作部・CS など。ユーザーの施設でタイムラインを部署別に見るため）。省略・null は未分類
    'section_id': Int(nullable=True, optional=True),
    # 訪問の内容（ユーザー訪問・初回訪問・営業）。訪問の記録だけに付けられる。省略・null は未設定
    'visit_purpose_id': Int(nullable=True, optional=True),
    # 訪問の内容が「営業」のときの商材。それ以外の記録には付けられない
    'sales_product': Str(max=200, nullable=True, optional=True),
    # 商材の行（複数）。送ると、sales_product・支払い内容・受注金額・粗利・台数はこの行から決まる
    'sales_items': _Items(nullable=True, optional=True),
    # 営業の結果（即決受注・返事待ち・NG・再営業）。返事待ち／再営業の次回日時。即決受注の受注金額（円）・粗利（円）・台数
    'sales_result': Enum(SALES_RESULTS, nullable=True, optional=True),
    'sales_followup_at': IsoDatetime(nullable=True, optional=True),
    'sales_amount': Int(min=0, nullable=True, optional=True),
    'sales_gross_profit': Int(nullable=True, optional=True),
    'sales_units': Int(min=0, nullable=True, optional=True),
    # 支払い内容。商品・サーバーの月額（円）と回数、CB（キャッシュバック料金・円）。営業の訪問記録は結果によらず、返事待ち対応は受注のときだけ
    'sales_product_monthly': Int(min=0, nullable=True, optional=True),
    'sales_product_term': Enum(PAYMENT_TERMS, nullable=True, optional=True),
    'sales_server_monthly': Int(min=0, nullable=True, optional=True),
    'sales_server_term': Enum(PAYMENT_TERMS, nullable=True, optional=True),
    'sales_cashback': Int(min=0, nullable=True, optional=True),
    # 初回訪問の結果（営業時間設定・見込みなし）と、営業時間設定のときの営業の日時
    'first_result': Enum(FIRST_RESULTS, nullable=True, optional=True),
    'first_followup_at': IsoDatetime(nullable=True, optional=True),
    # 記録の種類。省略は架電。訪問（visit）のときは方法（visit＝訪問／zoom）が必須
    'record_type': Enum(['call', 'visit', 'reply', 'pre'], default='call'),
    # 事前対応のフラグ（事前対応の記録では必須。それ以外の記録には付けられない）
    'pre_result': Enum(list(PRE_RESULTS), nullable=True, optional=True),
    # 返事待ち対応のときの、対応する返事待ちの訪問記録
    'reply_to_id': Int(nullable=True, optional=True),
    'visit_method': Enum(['visit', 'zoom'], nullable=True, optional=True),
    # 「時間設定」の結果のときの、訪問する日時と事前確認の日時（任意）
    'visit_at': IsoDatetime(nullable=True, optional=True),
    'precheck_at': IsoDatetime(nullable=True, optional=True),
    # 営業予定（架電の訪問日時／初回訪問の「営業の日時」）の方法：訪問か zoom。日報の翌アポに出る。日時がなければ付かない
    'appointment_method': Enum(['visit', 'zoom'], nullable=True, optional=True),
}

_APPOINTMENT_ONLY = {'visit_at': '訪問日時', 'precheck_at': '事前確認日時'}

# 訪問の記録に付けられない項目（架電の結果・次回架電・電話番号は架電のためのもの）
_CALL_ONLY = {'result_status_id': '結果', 'next_call_at': '次回架電', 'next_action': '次回アクション', 'phone_number': '電話番号', **{k: v for k, v in _APPOINTMENT_ONLY.items()}}

CALL_SELECT = '''SELECT cl.*, ct.name AS contact_name, u.display_name AS user_name, s.label AS result_label, s.category AS result_category,
    sec.name AS section_name, vp.name AS visit_purpose_name,
    ''' + ITEMS_SELECT + ''',
    (SELECT r.sales_result FROM telema_call_logs r WHERE r.reply_to_id = cl.id AND r.is_active = 1 ORDER BY r.id DESC LIMIT 1) AS replied_result
  FROM telema_call_logs cl
  LEFT JOIN telema_contacts ct ON ct.id = cl.contact_id
  LEFT JOIN users u ON u.id = cl.user_id
  LEFT JOIN telema_call_statuses s ON s.id = cl.result_status_id
  LEFT JOIN telema_sections sec ON sec.id = cl.section_id
  LEFT JOIN telema_visit_purposes vp ON vp.id = cl.visit_purpose_id'''


def _is_appointment(d, status_id):
    """結果が「時間設定」（ステータス区分 appointment）か、「初回訪問時間設定」か。この結果のときだけ、訪問日時・事前確認日時を付けられる"""
    return bool(status_id) and bool(d.first("SELECT 1 FROM telema_call_statuses WHERE id = %s AND (category = 'appointment' OR label = %s)", (status_id, SCHEDULING_STATUS)))


RELEASE_STATUS = 'リリース'    # この結果を登録したら、前から入っていた再コールの予定を消す


def _released_recall(d, status_id, company, entered):
    """結果が「リリース」のときに消す再コールの項目と、消す前の値（再コール一覧の「対応済み」と同じく、次回架電と次回アクション）。今回入力した項目は残す"""
    if not status_id or not d.first('SELECT 1 FROM telema_call_statuses WHERE id = %s AND label = %s', (status_id, RELEASE_STATUS)):
        return {}
    return {k: company[k] for k in ('next_call_at', 'next_action') if company[k] is not None and not entered.get(k)}


def _check_visit_purpose(d, purpose_id, current_purpose_id=None):
    """訪問の内容は実在するものだけ。無効にしたものを新しく付けることはできない（その記録にすでに付いているものなら、そのまま残せる）"""
    if purpose_id is None or purpose_id == current_purpose_id:
        return
    vp = d.first('SELECT is_active FROM telema_visit_purposes WHERE id = %s', (purpose_id,))
    if not vp:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_purpose_id: 訪問の内容が見つかりません）')
    if not vp['is_active']:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_purpose_id: 無効な訪問の内容は選べません）')


def _is_sales_purpose(d, purpose_id):
    """訪問の内容が「営業」か"""
    return purpose_id is not None and d.value('SELECT name FROM telema_visit_purposes WHERE id = %s', (purpose_id,)) == SALES_PURPOSE_NAME


def _check_sales_result(get, reply=False):
    """営業の結果と、結果ごとに付けられる項目の組み合わせを確かめる。get(キー) はその項目の最終的な値。reply は返事待ち対応か"""
    result = get('sales_result')
    pay = [label for k, label in _PAYMENT_LABELS.items() if get(k) is not None]
    if reply and pay and result != 'won':
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{"・".join(pay)}は、結果が「受注」のときだけ設定できます）')
    if get('sales_followup_at') is not None and result not in _FOLLOWUP_RESULTS:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（次回日時は、結果が「返事待ち」「再営業」のときだけ設定できます）')
    sent = [label for k, label in _WON_FIELDS.items() if get(k) is not None]
    if sent and result != 'won':
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{"・".join(sent)}は、結果が「即決受注」のときだけ設定できます）')
    if result == 'won' and not get('sales_product'):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（即決受注にするときは、商材を選んでください）')


def _appointment_method(record_type, method, visit_at, first_followup_at):
    """営業予定の方法（訪問／zoom）は、予定の日時があるときだけ持てる（架電の訪問日時、または初回訪問の営業の日時）。なければ None"""
    has_date = visit_at is not None if record_type == 'call' else first_followup_at is not None if record_type == 'visit' else False
    return method if has_date else None


def _is_first_purpose(d, purpose_id):
    """訪問の内容が「初回訪問」か"""
    return purpose_id is not None and d.value('SELECT name FROM telema_visit_purposes WHERE id = %s', (purpose_id,)) == FIRST_PURPOSE_NAME


def _check_first_result(get):
    if get('first_followup_at') is not None and get('first_result') != 'scheduled':
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（営業の日時は、結果が「営業時間設定」のときだけ設定できます）')


def _take_items(b, reply=False):
    """b の sales_items を取り出し、記録側の sales_*（先頭の商材・支払い内容、受注金額・粗利・台数の合計）を b に書く。送られていなければ None"""
    if 'sales_items' not in b:
        return None
    items = b.pop('sales_items') or []
    first = items[0] if items else {}
    b['sales_product'] = first.get('product')
    for k in _ITEM_PAY:
        b[f'sales_{k}'] = first.get(k)
    for k in _ITEM_SUM:
        vals = [i[k] for i in items if i[k] is not None]
        b[f'sales_{k}'] = sum(vals) if vals else None
    return items


def _check_items_won(items, result):
    """即決受注・受注にするときは、すべての商材を選んでおく"""
    if items and result == 'won' and any(not i['product'] for i in items):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（即決受注にするときは、すべての商材を選んでください）')


def _effective_items(d, call):
    """この記録の商材の行。行が無い記録（これまでの記録）は、記録側の sales_* から1行作る"""
    rows = d.all('SELECT product, product_monthly, product_term, server_monthly, server_term, cashback, amount, gross_profit, units '
                 'FROM telema_call_items WHERE call_id = %s ORDER BY pos', (call['id'],))
    if rows:
        return [dict(r) for r in rows]
    legacy = {'product': call['sales_product'], **{k: call[f'sales_{k}'] for k in (*_ITEM_PAY, *_ITEM_SUM)}}
    return [legacy] if any(v is not None for v in legacy.values()) else []


def _store_items(d, call_id, items):
    d.run('DELETE FROM telema_call_items WHERE call_id = %s', (call_id,))
    for pos, it in enumerate(items):
        d.run('INSERT INTO telema_call_items (call_id, pos, product, product_monthly, product_term, server_monthly, server_term, cashback, amount, gross_profit, units) '
              'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)', (call_id, pos, *(it[k] for k in _ITEM_COLS)))


def _sync_items_from_call(d, call_id):
    """商材の行を送らずに記録側の sales_*（商材・支払い内容・金額・結果）だけ直したときの、行へのそろえ直し。
    営業の内容がすべて外れたら行も消す。結果が受注でなくなったら受注金額・粗利・台数（返事待ち対応は支払い内容も）を外す。先頭の行は記録側の値にそろえる"""
    call = d.first('SELECT * FROM telema_call_logs WHERE id = %s', (call_id,))
    if not any(call[k] is not None for k in _SALES_COLS):
        d.run('DELETE FROM telema_call_items WHERE call_id = %s', (call_id,))
        return
    n = d.value('SELECT COUNT(*) FROM telema_call_items WHERE call_id = %s', (call_id,))
    if not n:
        return
    d.run('UPDATE telema_call_items SET product = %s, product_monthly = %s, product_term = %s, server_monthly = %s, server_term = %s, cashback = %s '
          'WHERE call_id = %s AND pos = 0', (call['sales_product'], *(call[f'sales_{k}'] for k in _ITEM_PAY), call_id))
    if n == 1:
        d.run('UPDATE telema_call_items SET amount = %s, gross_profit = %s, units = %s WHERE call_id = %s', (call['sales_amount'], call['sales_gross_profit'], call['sales_units'], call_id))
    if call['sales_result'] != 'won':
        d.run('UPDATE telema_call_items SET amount = NULL, gross_profit = NULL, units = NULL WHERE call_id = %s', (call_id,))
        if call['record_type'] == 'reply':
            d.run('UPDATE telema_call_items SET product_monthly = NULL, product_term = NULL, server_monthly = NULL, server_term = NULL, cashback = NULL WHERE call_id = %s', (call_id,))


# 受注の支払い内容の、記録（call_logs）側の列。契約情報へは同じ順で引き継ぐ（product_monthly, product_term, server_monthly, server_term, cashback）
_PAYMENT_COLS = ('sales_product_monthly', 'sales_product_term', 'sales_server_monthly', 'sales_server_term', 'sales_cashback')


def _sync_won_contract(d, user, call_id):
    """結果が「即決受注」の営業の訪問記録から、契約情報を商材ごとに1件作る（受注金額・粗利・台数も引き継ぐ）。作った契約は元の記録と結びつけ、
    記録の商材・日付・金額などを直したら契約にも反映する。商材の行を減らしたときは、なくなった行の契約を画面から外す。
    契約を画面から外した（無効にした）あとは作り直さない。結果を即決受注から変えても、契約は消さない"""
    call = d.first('SELECT * FROM telema_call_logs WHERE id = %s AND is_active = 1', (call_id,))
    if not call or call['record_type'] not in ('visit', 'reply') or call['sales_result'] != 'won':
        return
    day = datetime.fromisoformat(call['called_at'].replace('Z', '+00:00')).astimezone(JST).strftime('%Y-%m-%d')
    items = _effective_items(d, call)
    for pos, it in enumerate(items):
        pay = tuple(it[k] for k in _ITEM_PAY)
        values = (it['product'], day, it['amount'], it['gross_profit'], it['units'], *pay)
        # これまでの記録から作った契約（何番目の商材かを持たない）は、1番目の商材の契約として扱う
        linked = d.first('SELECT id, is_active FROM telema_contracts WHERE source_call_id = %s AND (source_item_pos = %s OR (source_item_pos IS NULL AND %s = 0)) ORDER BY id LIMIT 1',
                         (call_id, pos, pos))
        if not linked:
            new_id = d.value(
                """INSERT INTO telema_contracts (company_id, product_name, contract_date, amount, gross_profit, units,
                                                  product_monthly, product_term, server_monthly, server_term, cashback, assigned_user_id, created_by, source_call_id, source_item_pos)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (call['company_id'], *values, call['user_id'], user['id'], call_id, pos))
            audit(d, user['id'], 'create', 'contract', new_id, None, {'source_call_id': call_id, 'company_id': call['company_id'], 'product_name': it['product']})
        elif linked['is_active']:
            d.run('UPDATE telema_contracts SET product_name = %s, contract_date = %s, amount = %s, gross_profit = %s, units = %s, '
                  'product_monthly = %s, product_term = %s, server_monthly = %s, server_term = %s, cashback = %s, updated_at = telema_now() WHERE id = %s',
                  (*values, linked['id']))
    if items:
        d.run('UPDATE telema_contracts SET is_active = 0, updated_at = telema_now() WHERE source_call_id = %s AND source_item_pos >= %s AND is_active = 1', (call_id, len(items)))


def _check_reply(b, d, company_id, exclude_id=None):
    """返事待ち対応の入力を確かめ、対応する返事待ちの訪問記録の id を返す（なければ None）。exclude_id は、対象から外す記録（種類を変える記録自身）"""
    if b.get('sales_result') not in REPLY_RESULTS:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（返事待ち対応の結果は「受注」「NG」「再営業」から選んでください）')
    sent = [label for k, label in {**_CALL_ONLY, 'visit_method': '訪問の方法', 'visit_purpose_id': '訪問の内容', **_FIRST_FIELDS}.items() if b.get(k) is not None]
    if sent:
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（返事待ち対応には{"・".join(sent)}は付けられません）')
    open_waiting = ("cl.company_id = %s AND cl.is_active = 1 AND cl.record_type = 'visit' AND cl.sales_result = 'waiting' "
                    "AND NOT EXISTS (SELECT 1 FROM telema_call_logs r WHERE r.reply_to_id = cl.id AND r.is_active = 1)")
    if exclude_id is not None:
        open_waiting += f' AND cl.id <> {int(exclude_id)}'
    target = b.get('reply_to_id')
    if target is None:
        return d.value(f'SELECT cl.id FROM telema_call_logs cl WHERE {open_waiting} ORDER BY cl.called_at DESC, cl.id DESC LIMIT 1', (company_id,))
    if not d.first(f'SELECT 1 FROM telema_call_logs cl WHERE cl.id = %s AND {open_waiting}', (target, company_id)):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（reply_to_id: 対応できる返事待ちの訪問記録ではありません）')
    return target


def _check_section(d, section_id, current_section_id=None):
    """部署は実在するものだけ。無効にした部署を新しく付けることはできない（その記録にすでに付いている部署なら、そのまま残せる）"""
    if section_id is None or section_id == current_section_id:
        return
    sec = d.first('SELECT is_active FROM telema_sections WHERE id = %s', (section_id,))
    if not sec:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（section_id: 部署が見つかりません）')
    if not sec['is_active']:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（section_id: 無効な部署は選べません）')


@bp.get('/companies/<id>/calls')
def list_calls(id):
    id = parse_id(id)
    load_visible_company(id)
    return jsonify(db().all(f'{CALL_SELECT} WHERE cl.company_id = %s AND cl.is_active = 1 ORDER BY cl.called_at DESC, cl.id DESC', (id,)))


@bp.post('/companies/<id>/calls')
def create_call(id):
    id = parse_id(id)
    b = parse(CALL_BODY, body())
    items = _take_items(b)
    user = current_user()
    d = db()
    company = load_visible_company(id)
    if not can_edit_company(user, company['assigned_user_id']):
        raise forbidden()

    _check_section(d, b.get('section_id'))
    if b['record_type'] == 'call' and b.get('next_call_at'):
        check_recall_slot(d, company['assigned_user_id'] or user['id'], b['next_call_at'])     # 訪問の時間帯には再コールを入れられない
    is_visit = b['record_type'] == 'visit'
    is_reply = b['record_type'] == 'reply'
    is_pre = b['record_type'] == 'pre'
    reply_to = _check_reply(b, d, id) if is_reply else None
    if not is_reply and b.get('reply_to_id') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（reply_to_id: 返事待ち対応の記録だけに付けられます）')
    _check_visit_purpose(d, b.get('visit_purpose_id'))
    if not is_visit and b.get('visit_purpose_id') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_purpose_id: 架電の記録には付けられません）')
    if is_pre:
        sent = [label for k, label in _CALL_ONLY.items() if b.get(k) is not None]
        if sent:
            raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（事前対応の記録には{"・".join(sent)}は付けられません）')
        if not b.get('pre_result'):
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（pre_result: 事前対応のフラグを選んでください）')
    elif b.get('pre_result') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（pre_result: 事前対応の記録だけに付けられます）')
    if is_visit:
        if not b.get('visit_method'):
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_method: 訪問かZoomを選んでください）')
        sent = [label for k, label in _CALL_ONLY.items() if b.get(k) is not None]
        if sent:
            raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（訪問の記録には{"・".join(sent)}は付けられません）')
    elif b.get('visit_method') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_method: 架電の記録には付けられません）')
    elif any(b.get(k) is not None for k in _APPOINTMENT_ONLY) and not _is_appointment(d, b.get('result_status_id')):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（訪問日時・事前確認日時は結果が「時間設定」「初回訪問時間設定」のときだけ設定できます）')
    sent_sales = [label for k, label in _SALES_FIELDS.items() if b.get(k) is not None]
    if sent_sales and not (is_reply or (is_visit and _is_sales_purpose(d, b.get('visit_purpose_id')))):
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{"・".join(sent_sales)}は、訪問の内容が「営業」の訪問記録だけに付けられます）')
    _check_sales_result(b.get, is_reply)
    _check_items_won(items, b.get('sales_result'))
    sent_first = [label for k, label in _FIRST_FIELDS.items() if b.get(k) is not None]
    if sent_first and not (is_visit and _is_first_purpose(d, b.get('visit_purpose_id'))):
        raise ApiError(400, 'validation_error', f'入力内容に誤りがあります（{"・".join(sent_first)}は、訪問の内容が「初回訪問」の訪問記録だけに付けられます）')
    _check_first_result(b.get)
    b['appointment_method'] = _appointment_method(b['record_type'], b.get('appointment_method'), b.get('visit_at'), b.get('first_followup_at'))
    called_at = b.get('called_at') or now_iso()
    call_id = d.value(
        '''INSERT INTO telema_call_logs (company_id, contact_id, user_id, called_at, phone_number, result_status_id, raw_note, ai_status, section_id,
                                          record_type, visit_method, visit_at, precheck_at, visit_purpose_id,
                                          sales_product,
                                          sales_result, sales_followup_at, sales_amount, sales_gross_profit, sales_units,
                                          sales_product_monthly, sales_product_term, sales_server_monthly, sales_server_term, sales_cashback,
                                          first_result, first_followup_at, reply_to_id, pre_result, appointment_method)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id''',
        (id, b.get('contact_id'), user['id'], called_at, None if (is_visit or is_reply or is_pre) else (b.get('phone_number') or company['phone']), b.get('result_status_id'),
         b['raw_note'], 'pending' if b['raw_note'].strip() and not (is_visit or is_reply or is_pre) else 'skipped', b.get('section_id'),
         b['record_type'], b.get('visit_method'), b.get('visit_at'), b.get('precheck_at'), b.get('visit_purpose_id'),
         b.get('sales_product'),
         b.get('sales_result'), b.get('sales_followup_at'), b.get('sales_amount'), b.get('sales_gross_profit'), b.get('sales_units'),
         b.get('sales_product_monthly'), b.get('sales_product_term'), b.get('sales_server_monthly'), b.get('sales_server_term'), b.get('sales_cashback'),
         b.get('first_result'), b.get('first_followup_at'), reply_to, b.get('pre_result'), b['appointment_method']),
    )
    if items:
        _store_items(d, call_id, items)
        b['sales_items'] = items
    # 履歴を先に確定させる（この後の会社更新で失敗しても架電メモは残す）
    d.commit()
    if is_visit or is_reply or is_pre:
        # 訪問・返事待ち対応・事前対応は施設の「現在の状態」（ステータス・次回架電・架電件数・最終架電日時・担当）を変えない
        audit(d, user['id'], 'create', 'call_log', call_id, None, {'company_id': id, **b})
        _sync_won_contract(d, user, call_id)
        return jsonify(d.first(f'{CALL_SELECT} WHERE cl.id = %s', (call_id,))), 201

    # 会社の「現在の状態」を更新（利用者が入力した値のみ）
    sets = [
        'last_called_at = CASE WHEN last_called_at IS NULL OR last_called_at < %s THEN %s ELSE last_called_at END',
        'call_count = call_count + 1',
        'updated_at = telema_now()',
    ]
    params = [called_at, called_at]
    values = {col: b[key] for key, col in (('result_status_id', 'status_id'), ('next_call_at', 'next_call_at'), ('next_action', 'next_action')) if key in b}
    released = _released_recall(d, b.get('result_status_id'), company, b)
    if released:
        values.update({k: None for k in released})
        audit(d, user['id'], 'update', 'company', id, released, {k: None for k in released})
    for col, value in values.items():
        sets.append(f'{col} = %s')
        params.append(value)
    # 担当未割当の会社に sales が架電したら自分の担当にする
    if user['role'] == 'sales' and company['assigned_user_id'] is None:
        sets.append('assigned_user_id = %s')
        params.append(user['id'])
    d.run(f'UPDATE telema_companies SET {", ".join(sets)} WHERE id = %s', [*params, id])
    audit(d, user['id'], 'create', 'call_log', call_id, None, {'company_id': id, **b})

    return jsonify(d.first(f'{CALL_SELECT} WHERE cl.id = %s', (call_id,))), 201


CALL_PATCH = {
    # 記録の種類を変える（架電・訪問・返事待ち対応のあいだで）。変えた先で付けられない項目は外れる
    'record_type': Enum(['call', 'visit', 'reply', 'pre']),
    'pre_result': Enum(list(PRE_RESULTS), nullable=True),
    'raw_note': Str(max=5000, trim=False),
    'called_at': IsoDatetime(),
    'result_status_id': Int(nullable=True),
    'contact_id': Int(nullable=True),
    'section_id': Int(nullable=True),
    'visit_method': Enum(['visit', 'zoom']),
    'visit_purpose_id': Int(nullable=True),
    'sales_product': Str(max=200, nullable=True),
    'sales_items': _Items(nullable=True),
    'sales_result': Enum(SALES_RESULTS, nullable=True),
    'sales_followup_at': IsoDatetime(nullable=True),
    'sales_amount': Int(min=0, nullable=True),
    'sales_gross_profit': Int(nullable=True),
    'sales_units': Int(min=0, nullable=True),
    'sales_product_monthly': Int(min=0, nullable=True),
    'sales_product_term': Enum(PAYMENT_TERMS, nullable=True),
    'sales_server_monthly': Int(min=0, nullable=True),
    'sales_server_term': Enum(PAYMENT_TERMS, nullable=True),
    'sales_cashback': Int(min=0, nullable=True),
    'first_result': Enum(FIRST_RESULTS, nullable=True),
    'first_followup_at': IsoDatetime(nullable=True),
    'visit_at': IsoDatetime(nullable=True),
    'precheck_at': IsoDatetime(nullable=True),
    'appointment_method': Enum(['visit', 'zoom'], nullable=True),
    'user_id': Int(min=1),     # この記録の担当者（誰の架電・訪問として数えるか）。一般以上は誰でも付け替えられる
    'next_call_at': IsoDatetime(nullable=True),     # 施設の次回架電（履歴ではなく施設の予定。架電の記録を直すときに、あわせて足せる）
}

# メモを直したら、古いメモから作ったAI整理は内容と食い違うので消して再整理できる状態に戻す
_AI_RESET = ('ai_error', 'ai_model', 'ai_summary', 'ai_extracted_json', 'ai_next_action', 'ai_next_call_at')


def _recalc_company_calls(d, company_id):
    """件数・最終架電日時を有効な架電履歴から再計算（無効化・日時の修正で使う。訪問は数えない）"""
    d.run(
        '''UPDATE telema_companies SET call_count = (SELECT COUNT(*) FROM telema_call_logs WHERE company_id = %(cid)s AND is_active = 1 AND record_type = 'call'),
             last_called_at = (SELECT MAX(called_at) FROM telema_call_logs WHERE company_id = %(cid)s AND is_active = 1 AND record_type = 'call'),
             updated_at = telema_now() WHERE id = %(cid)s''',
        {'cid': company_id},
    )


def _sync_company_status(d, user, call, changes, next_call_given):
    """結果（フラグ）を直したのが、結果の付いた架電のうち一番新しい記録なら、施設のステータスもその結果にそろえる。
    古い記録を直しても、今のステータスは変えない（今のステータスは最新の結果で決まるため）。結果を外したときも変えない。
    「リリース」に直したときは、同時に次回架電を直していなければ、再コールの予定も消す"""
    new_status = changes.get('result_status_id')
    if call['record_type'] != 'call' or new_status is None:
        return
    latest = d.value(
        '''SELECT id FROM telema_call_logs WHERE company_id = %s AND is_active = 1 AND record_type = 'call' AND result_status_id IS NOT NULL
           ORDER BY called_at DESC, id DESC LIMIT 1''', (call['company_id'],))
    if latest != call['id']:
        return
    company = d.first('SELECT status_id, next_call_at, next_action FROM telema_companies WHERE id = %s', (call['company_id'],))
    released = {} if next_call_given else _released_recall(d, new_status, company, {})
    if released:
        d.run(f'UPDATE telema_companies SET {", ".join(f"{k} = NULL" for k in released)}, updated_at = telema_now() WHERE id = %s', (call['company_id'],))
        audit(d, user['id'], 'update', 'company', call['company_id'], released, {k: None for k in released})
    current = company['status_id']
    if current == new_status:
        return
    d.run('UPDATE telema_companies SET status_id = %s, updated_at = telema_now() WHERE id = %s', (new_status, call['company_id']))
    audit(d, user['id'], 'update', 'company', call['company_id'], {'status_id': current}, {'status_id': new_status})


# 記録の種類ごとに持てない項目。種類を変えるとき、変えた先で持てない項目は外す
_CALL_ONLY_COLS = ('result_status_id', 'phone_number', *_APPOINTMENT_ONLY, 'visit_done_at', 'precheck_done_at')
_VISIT_ONLY_COLS = ('visit_method', 'visit_purpose_id', *_FIRST_FIELDS)
_SALES_COLS = tuple(_SALES_FIELDS)


def _switch_record_type(d, call, company, b, new):
    """記録の種類（架電・訪問・返事待ち対応）を変える。変えた先で持てない項目は b に None で足して外し、変えた先の記録として確かめるための仮の記録を返す。
    施設のステータス・次回架電は、種類を変えても元に戻さない。架電の件数・最終架電日時は、あとで数え直す。
    返事待ちの訪問記録に返事待ち対応が紐づいているときは、種類を変えられない（紐づけが外れてしまうため）"""
    old = call['record_type']
    if old == 'visit' and d.first('SELECT 1 FROM telema_call_logs WHERE reply_to_id = %s AND is_active = 1', (call['id'],)):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（この訪問記録には返事待ち対応が紐づいているため、種類は変えられません）')
    drop = {
        'call': (*_VISIT_ONLY_COLS, *_SALES_COLS, 'reply_to_id', 'pre_result'),
        'visit': (*_CALL_ONLY_COLS, 'reply_to_id', 'pre_result'),
        'reply': (*_CALL_ONLY_COLS, *_VISIT_ONLY_COLS, 'pre_result'),
        'pre': (*_CALL_ONLY_COLS, *_VISIT_ONLY_COLS, *_SALES_COLS, 'reply_to_id'),
    }[new]
    cleared = []
    for k in drop:
        if call[k] is not None and k not in b:
            b[k] = None
            cleared.append(k)
    if new == 'call' and call['phone_number'] is None and b.get('phone_number') is None:
        b['phone_number'] = company['phone']
    if new == 'visit':
        b['visit_method'] = b.get('visit_method') or call['visit_method']
        if not b['visit_method']:
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_method: 訪問かZoomを選んでください）')
    if new == 'pre' and not (b.get('pre_result') or call['pre_result']):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（pre_result: 事前対応のフラグを選んでください）')
    if new == 'reply':
        b['reply_to_id'] = _check_reply({'sales_result': call['sales_result'], **b}, d, call['company_id'], exclude_id=call['id'])
    b['record_type'] = new
    virtual = {**call, 'record_type': new, **{k: None for k in cleared}}
    if new == 'reply':
        virtual['reply_to_id'] = b['reply_to_id']
    return virtual


@bp.patch('/calls/<id>')
def update_call(id):
    """過去の架電履歴を直す（日時・結果・話した相手・メモ・部署・訪問日時・事前確認日時・担当者）。無効化と同じく、sales は自分の架電だけ直せる。
    結果を直したのが最新の結果の記録なら、施設のステータスもその結果にそろえる（古い記録なら変えない）。
    次回架電は、next_call_at が送られて今の予定と違うときだけ、施設の次回架電を書き換える（架電の記録のみ。訪問には付けられない）。最終架電日時と件数は再計算する"""
    id = parse_id(id)
    b = parse(CALL_PATCH, body(), partial=True)
    items = _take_items(b)
    user = current_user()
    d = db()
    call = d.first('SELECT * FROM telema_call_logs WHERE id = %s AND is_active = 1', (id,))
    if not call:
        raise not_found('架電履歴')
    company = load_visible_company(call['company_id'])
    if user['role'] == 'sales' and call['user_id'] != user['id']:
        raise forbidden()
    orig = call
    new_type = b.pop('record_type', None)
    if new_type is not None and new_type != call['record_type']:
        call = _switch_record_type(d, call, company, b, new_type)

    if b.get('result_status_id') is not None and not d.first('SELECT 1 FROM telema_call_statuses WHERE id = %s', (b['result_status_id'],)):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（result_status_id: ステータスが見つかりません）')
    if 'user_id' in b and not d.first('SELECT 1 FROM users WHERE id = %s', (b['user_id'],)):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（user_id: ユーザーが見つかりません）')
    if b.get('contact_id') is not None and not d.first(
            'SELECT 1 FROM telema_contacts WHERE id = %s AND is_active = 1 AND (company_id = %s OR (company_id IS NULL AND organization_id = %s))',
            (b['contact_id'], company['id'], company['organization_id'])):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（contact_id: この施設の担当者ではありません）')
    if 'section_id' in b:
        _check_section(d, b['section_id'], call['section_id'])
    # 記録の種類は変えられない。方法（訪問／Zoom）は訪問だけ、結果は架電だけ
    if call['record_type'] in ('visit', 'reply', 'pre') and b.get('result_status_id') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（訪問・返事待ち対応・事前対応の記録には結果フラグは付けられません）')
    if 'visit_purpose_id' in b:
        _check_visit_purpose(d, b['visit_purpose_id'], call['visit_purpose_id'])
        if call['record_type'] != 'visit' and b['visit_purpose_id'] is not None:
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_purpose_id: 訪問の記録だけに付けられます）')
    if call['record_type'] != 'visit' and b.get('visit_method') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（visit_method: 訪問の記録だけに付けられます）')
    if call['record_type'] != 'pre' and b.get('pre_result') is not None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（pre_result: 事前対応の記録だけに付けられます）')
    if call['record_type'] == 'pre' and (b['pre_result'] if 'pre_result' in b else call['pre_result']) is None:
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（pre_result: 事前対応のフラグは外せません。選び直してください）')

    # 訪問日時・事前確認日時は結果が「時間設定」のときだけ。結果を時間設定以外に直したら、付いていた日時は外す
    final_status = b['result_status_id'] if 'result_status_id' in b else call['result_status_id']
    if call['record_type'] == 'call' and not _is_appointment(d, final_status):
        if any(b.get(k) is not None for k in _APPOINTMENT_ONLY):
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（訪問日時・事前確認日時は結果が「時間設定」「初回訪問時間設定」のときだけ設定できます）')
        b.update({k: None for k in _APPOINTMENT_ONLY if call[k] is not None})
    elif call['record_type'] in ('visit', 'reply', 'pre') and any(b.get(k) is not None for k in _APPOINTMENT_ONLY):
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（訪問の記録には付けられません）')

    if 'next_call_at' in b and call['record_type'] != 'call':
        raise ApiError(400, 'validation_error', '入力内容に誤りがあります（訪問の記録には次回架電は付けられません）')
    next_call_given = 'next_call_at' in b
    next_call = b.pop('next_call_at', None)
    # 商材・月額・期間は、訪問の内容が「営業」の訪問記録だけ。内容を「営業」以外に直したら、付いていた営業の内容は外す
    final_purpose = b['visit_purpose_id'] if 'visit_purpose_id' in b else call['visit_purpose_id']
    is_reply = call['record_type'] == 'reply'
    if not (is_reply or (call['record_type'] == 'visit' and _is_sales_purpose(d, final_purpose))):
        if any(b.get(k) is not None for k in _SALES_FIELDS):
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（商材・月額・期間は、訪問の内容が「営業」の訪問記録だけに付けられます）')
        b.update({k: None for k in _SALES_FIELDS if call[k] is not None})
    else:
        # 結果を変えたら、その結果では付けられない項目（次回日時・受注金額など）は外す。明示的に送られたものは _check_sales_result で弾く
        new_result = b['sales_result'] if 'sales_result' in b else call['sales_result']
        if 'sales_result' in b:
            dependent = [k for k in ('sales_followup_at', *_WON_FIELDS, *_PAYMENT_LABELS) if k not in b and call[k] is not None]
            for k in dependent:
                if (k == 'sales_followup_at' and new_result not in _FOLLOWUP_RESULTS) or (k in _WON_FIELDS and new_result != 'won') or (k in _PAYMENT_LABELS and is_reply and new_result != 'won'):
                    b[k] = None
        _check_sales_result(lambda k: b[k] if k in b else call[k], is_reply)
        _check_items_won(items, new_result)
        if is_reply and (b['sales_result'] if 'sales_result' in b else call['sales_result']) not in REPLY_RESULTS:
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（返事待ち対応の結果は「受注」「NG」「再営業」から選んでください）')
    # 初回訪問の結果・営業の日時は、訪問の内容が「初回訪問」の訪問記録だけ。内容を直したら外す。結果を営業時間設定以外に直したら、営業の日時も外す
    if not (call['record_type'] == 'visit' and _is_first_purpose(d, final_purpose)):
        if any(b.get(k) is not None for k in _FIRST_FIELDS):
            raise ApiError(400, 'validation_error', '入力内容に誤りがあります（結果・営業の日時は、訪問の内容が「初回訪問」の訪問記録だけに付けられます）')
        b.update({k: None for k in _FIRST_FIELDS if call[k] is not None})
    else:
        if 'first_result' in b and b['first_result'] != 'scheduled' and 'first_followup_at' not in b and call['first_followup_at'] is not None:
            b['first_followup_at'] = None
        _check_first_result(lambda k: b[k] if k in b else call[k])
    # 営業予定の方法（訪問／zoom）：予定の日時がなくなる（または記録の種類が変わる）ときは外す
    fin = lambda k: b[k] if k in b else call[k]
    method = _appointment_method(fin('record_type'), fin('appointment_method'), fin('visit_at'), fin('first_followup_at'))
    if method != call['appointment_method'] or 'appointment_method' in b:
        b['appointment_method'] = method
    changes = {k: v for k, v in b.items() if orig[k] != v}
    prev_items = _effective_items(d, orig)
    items_changed = items is not None and items != prev_items
    # 訪問する日時・事前確認日時を直した（または外れた）ときは、「対応済み」も外す（新しい予定として、また表示される）
    for k, done in (('visit_at', 'visit_done_at'), ('precheck_at', 'precheck_done_at')):
        if k in changes and orig[done] is not None:
            changes[done] = None
    if next_call_given and next_call and next_call != company['next_call_at']:
        check_recall_slot(d, company['assigned_user_id'] or user['id'], next_call)
    if next_call_given and next_call != company['next_call_at']:
        d.run('UPDATE telema_companies SET next_call_at = %s, updated_at = telema_now() WHERE id = %s', (next_call, company['id']))
        audit(d, user['id'], 'update', 'company', company['id'], {'next_call_at': company['next_call_at']}, {'next_call_at': next_call})
    if not changes and not items_changed:
        return jsonify(d.first(f'{CALL_SELECT} WHERE cl.id = %s', (id,)))

    sets = dict(changes)
    if 'raw_note' in changes:
        sets['ai_status'] = 'pending' if changes['raw_note'].strip() else 'skipped'
        sets.update({k: None for k in _AI_RESET})
    if 'record_type' in changes:
        # 種類を変えたら、AI整理は架電だけ（メモがあれば、あとから整理できる状態にする）。訪問・返事待ち対応には付けない
        note = b['raw_note'] if 'raw_note' in b else call['raw_note']
        sets['ai_status'] = 'pending' if (call['record_type'] == 'call' and note.strip()) else 'skipped'
        sets.update({k: None for k in _AI_RESET})
    d.run(
        f'UPDATE telema_call_logs SET {"".join(f"{k} = %s, " for k in sets)}updated_at = telema_now() WHERE id = %s',
        [*sets.values(), id],
    )
    if items is not None:
        if items_changed:
            _store_items(d, id, items)
    elif any(k in changes for k in _SALES_COLS):
        _sync_items_from_call(d, id)
    if ('called_at' in changes and call['record_type'] == 'call') or ('record_type' in changes and 'call' in (orig['record_type'], call['record_type'])):
        _recalc_company_calls(d, call['company_id'])       # 架電の件数・最終架電日時は、架電に変えた／架電から変えたときも数え直す
    _sync_company_status(d, user, call, changes, next_call_given)
    audit(d, user['id'], 'update', 'call_log', id, {**{k: orig[k] for k in changes}, **({'sales_items': prev_items} if items_changed else {})},
          {**changes, **({'sales_items': items} if items_changed else {})})
    if items_changed or any(k in changes for k in ('sales_result', 'sales_product', 'called_at', 'record_type', *_WON_FIELDS, *_PAYMENT_LABELS)):
        _sync_won_contract(d, user, id)
    return jsonify(d.first(f'{CALL_SELECT} WHERE cl.id = %s', (id,)))


@bp.post('/calls/<id>/deactivate')
def deactivate_call(id):
    """架電履歴は削除せず無効化する"""
    id = parse_id(id)
    user = current_user()
    d = db()
    call = d.first('SELECT * FROM telema_call_logs WHERE id = %s AND is_active = 1', (id,))
    if not call:
        raise not_found('架電履歴')
    load_visible_company(call['company_id'])
    if user['role'] == 'sales' and call['user_id'] != user['id']:
        raise forbidden()
    d.run('UPDATE telema_call_logs SET is_active = 0, updated_at = telema_now() WHERE id = %s', (id,))
    if call['record_type'] == 'call':
        _recalc_company_calls(d, call['company_id'])
    # 即決受注の訪問記録から自動で作った契約も、記録といっしょに画面から外す
    d.run('UPDATE telema_contracts SET is_active = 0, updated_at = telema_now() WHERE source_call_id = %s AND is_active = 1', (id,))
    audit(d, user['id'], 'deactivate', 'call_log', id, call)
    return jsonify({'ok': True})
