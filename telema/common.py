"""機能をまたいで使う小さな部品（操作ログ・閲覧範囲・JSTの日付計算）。"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .context import dumps
from .validate import iso_utc

JST = timezone(timedelta(hours=9))

# 契約の成績の数え方：粗利（P）は営業担当（assigned_user_id）に、台数は台数担当（units_user_id）につく。台数担当が未設定なら営業担当につく
CT_UNITS_OWNER = 'COALESCE(ct.units_user_id, ct.assigned_user_id)'


# 契約情報の取得（営業担当の表示名つき）。会社詳細と契約APIで共有する
# 施設一覧に出す契約件数（有効な契約情報）。ユーザーなのに契約情報が未登録の施設を一覧で見分けるのに使う
# 同じ法人の施設（姉妹園）の契約情報は共有される（カルテの契約情報と同じ範囲を数える）
CONTRACT_COUNT_EXPR = (
    '(SELECT COUNT(*) FROM telema_contracts k WHERE k.is_active = 1 AND (k.company_id = c.id OR (c.organization_id IS NOT NULL AND k.company_id IN '
    '(SELECT s.id FROM telema_companies s WHERE s.organization_id = c.organization_id AND s.is_active = 1))))'
)
CONTRACT_COUNT_COLUMN = f'{CONTRACT_COUNT_EXPR} AS contract_count'
NO_CONTRACT_COND = f'(c.is_user = 1 AND {CONTRACT_COUNT_EXPR} = 0)'       # 一覧の「契約情報未登録」の施設（ユーザーなのに契約情報が無い）

def _deal_key(company):
    """法人ごとのまとまり。法人が登録されていない施設は、施設ごと"""
    return f"COALESCE('o' || {company}.organization_id, 'c' || {company}.id)"


def jst_month(column):
    """UTCの日時の文字列の列を、日本時間の月（YYYY-MM）にするSQL"""
    return f"to_char({column}::timestamptz AT TIME ZONE 'Asia/Tokyo', 'YYYY-MM')"


DEAL_KEY = _deal_key('c')
# 商談件数の数え方：同じ担当者の、同じ月（日本時間）の、同じ法人への「営業」の訪問は、まとめて1件。
# その月の最初の訪問の日に数えるので、日・週・月のどの期間で足しても、月の件数と合う。
# 外側のクエリで、訪問記録を cl、施設を c の名前にして使う
FIRST_DEAL_OF_MONTH = f'''NOT EXISTS (
    SELECT 1 FROM telema_call_logs pd
      JOIN telema_companies pc ON pc.id = pd.company_id AND pc.is_active = 1
      JOIN telema_visit_purposes pv ON pv.id = pd.visit_purpose_id AND pv.name = '営業'
     WHERE pd.is_active = 1 AND pd.record_type = 'visit' AND pd.user_id IS NOT DISTINCT FROM cl.user_id
       AND {_deal_key('pc')} = {DEAL_KEY}
       AND {jst_month('pd.called_at')} = {jst_month('cl.called_at')}
       AND (pd.called_at::timestamptz, pd.id) < (cl.called_at::timestamptz, cl.id))'''

# 落ち率＝受注した法人の数 ÷ 商談した法人の数。法人を数えるときのまとまり（担当者が違えば別に数えるので、担当者ごとの数字の合計が全体と合う）。
# 商談した法人は、「営業」の訪問か受注の記録がある法人。前の月に訪問して今月受注した法人も入るので、落ち率は100%を超えない
DEAL_COMPANY = f"(COALESCE(cl.user_id, 0)::text || ':' || {DEAL_KEY})"

# 施設一覧に出す「協会会長がいる施設」の印（施設または法人の有効な担当者に、協会会長がいる）。一覧で王冠マークを出すのに使う
ASSOCIATION_CHAIR_EXISTS = (
    'EXISTS (SELECT 1 FROM telema_contacts kc WHERE kc.is_active = 1 AND kc.is_association_chair = 1 '
    'AND (kc.company_id = c.id OR (kc.company_id IS NULL AND kc.organization_id = c.organization_id)))'
)
ASSOCIATION_CHAIR_COLUMN = f'{ASSOCIATION_CHAIR_EXISTS} AS has_association_chair'

# 同じく「協会役員がいる施設」の印。銀の王冠で出す
ASSOCIATION_OFFICER_EXISTS = (
    'EXISTS (SELECT 1 FROM telema_contacts ko WHERE ko.is_active = 1 AND ko.is_association_officer = 1 '
    'AND (ko.company_id = c.id OR (ko.company_id IS NULL AND ko.organization_id = c.organization_id)))'
)
ASSOCIATION_OFFICER_COLUMN = f'{ASSOCIATION_OFFICER_EXISTS} AS has_association_officer'

# 施設の「訪問ステータス」（架電のステータスとは別）。一番新しい訪問記録（訪問の内容が付いているもの）の訪問の内容。施設一覧・カルテに出し、一覧では絞り込みにも使う
LATEST_VISIT_PURPOSE_ID = (
    "(SELECT v.visit_purpose_id FROM telema_call_logs v WHERE v.company_id = c.id AND v.is_active = 1 AND v.record_type = 'visit' "
    "AND v.visit_purpose_id IS NOT NULL ORDER BY v.called_at DESC, v.id DESC LIMIT 1)"
)
VISIT_STATUS_COLUMN = (
    f'{LATEST_VISIT_PURPOSE_ID} AS visit_purpose_id, '
    f'(SELECT vp.name FROM telema_visit_purposes vp WHERE vp.id = {LATEST_VISIT_PURPOSE_ID}) AS visit_purpose_name'
)

CONTRACT_SELECT = '''SELECT ct.*, u.display_name AS assigned_user_name, uu.display_name AS units_user_name
  FROM telema_contracts ct LEFT JOIN users u ON u.id = ct.assigned_user_id LEFT JOIN users uu ON uu.id = ct.units_user_id'''


@dataclass(frozen=True)
class MasterKind:
    """設定画面で管理者が追加・名称変更・有効/無効を切り替えるマスタ（名前の一覧）。実際の処理は tags.py"""
    key: str      # 監査ログ・APIの項目名の元
    slug: str     # URL（/associations, /sections …）
    label: str    # 画面に出す名前（エラーメッセージ用）
    master: str   # マスタのテーブル


@dataclass(frozen=True)
class TagKind(MasterKind):
    """施設に複数付けられるラベルの種類（加盟協会・リスト種類）。API・一覧の列・絞り込みの名前はすべてここから決まる"""
    field: str    # 施設詳細・一覧の項目名（詳細は {id,name,is_active} の配列、一覧は名前の配列）
    link: str     # 施設との紐付けテーブル
    fk: str       # 紐付けテーブルのマスタ側の列

    @property
    def of_company(self):
        """施設に付いているラベル（マスタ順）。無効にしたものでも付いている間は返す"""
        return (f'SELECT m.id, m.name, m.is_active FROM {self.link} l JOIN {self.master} m ON m.id = l.{self.fk} '
                'WHERE l.company_id = %s ORDER BY m.sort_order, m.id')

    @property
    def names_column(self):
        """一覧の1行に載せるラベルの名前（マスタ順の配列）。施設一覧とダッシュボードで同じ列を返す"""
        return (f"COALESCE((SELECT json_agg(m.name ORDER BY m.sort_order, m.id) FROM {self.link} l JOIN {self.master} m ON m.id = l.{self.fk} "
                f"WHERE l.company_id = c.id), '[]'::json) AS {self.field}")


ASSOCIATION = TagKind(key='association', slug='associations', label='加盟協会', master='telema_associations',
                      field='associations', link='telema_company_associations', fk='association_id')
LIST_TYPE = TagKind(key='list_type', slug='list-types', label='リスト種類', master='telema_list_types',
                    field='list_types', link='telema_company_list_types', fk='list_type_id')
TAG_KINDS = (ASSOCIATION, LIST_TYPE)

# 部署（営業部・制作部・CS など）。タイムラインの記録ごとに1つ付ける（施設への紐付けではなく、架電履歴の列 section_id）
SECTION = MasterKind(key='section', slug='sections', label='部署', master='telema_sections')
# 訪問の内容（ユーザー訪問・初回訪問・営業）。訪問の記録ごとに1つ付ける（架電履歴の列 visit_purpose_id）
VISIT_PURPOSE = MasterKind(key='visit_purpose', slug='visit-purposes', label='訪問の内容', master='telema_visit_purposes')
MASTER_KINDS = (*TAG_KINDS, SECTION, VISIT_PURPOSE)


def audit(db, user_id, action, entity_type, entity_id, before=None, after=None):
    """操作ログ。本体の更新と同じトランザクションで書く"""
    db.run(
        'INSERT INTO telema_audit_logs (user_id, action, entity_type, entity_id, before_json, after_json) VALUES (%s, %s, %s, %s, %s, %s)',
        (user_id, action, entity_type, entity_id, None if before is None else dumps(before), None if after is None else dumps(after)),
    )


# リストを担当者に割り振ったときに自動で付けるステータス。アプリの設定・管理で登録したものを名前で探す（無いときは、ステータスは変えない）
LIST_ASSIGN_STATUS_LABEL = '未アプローチ'


def record_list_assign(d, user, company_id, before_user_id, target_user_id, set_status=True):
    """リストの担当者への割り振り（担当者が付いた・別の担当者に替わった）を記録する。タイムラインに「リスト割り振り」として出る。
    set_status なら、ステータスを「未アプローチ」にする。ただし、すでに進んでいる施設（ステータスが「未対応」の区分以外）は、そのままにする。
    担当者を外したとき（target が None）は何もしない"""
    if target_user_id is None or target_user_id == before_user_id:
        return
    status_id = d.value('SELECT id FROM telema_call_statuses WHERE label = %s', (LIST_ASSIGN_STATUS_LABEL,)) if set_status else None
    if status_id is not None and not d.value(
            "SELECT 1 FROM telema_companies c LEFT JOIN telema_call_statuses s ON s.id = c.status_id WHERE c.id = %s AND (c.status_id IS NULL OR s.category = 'not_started')", (company_id,)):
        status_id = None       # すでに進んでいる施設は、ステータスを変えない
    if status_id is not None:
        d.run('UPDATE telema_companies SET status_id = %s, updated_at = telema_now() WHERE id = %s', (status_id, company_id))
    audit(d, user['id'], 'list_assign', 'company', company_id, {'assigned_user_id': before_user_id}, {'assigned_user_id': target_user_id, 'status_id': status_id})


def company_visibility(user, alias='c'):
    """会社の閲覧（検索・詳細・一覧）の範囲。sales は「自分の担当」「未割当（共有プール）」に加えて、ユーザー（導入済み）の施設は誰の担当でも見られる。
    manager / admin は全件。見られても編集できるかは can_edit_company（ユーザーでも他の人の担当なら、sales は閲覧のみ）"""
    if user['role'] == 'sales':
        return f'({alias}.assigned_user_id = %s OR {alias}.assigned_user_id IS NULL OR {alias}.is_user = 1)', [user['id']]
    return '1 = 1', []


def company_workload(user, alias='c'):
    """自分が営業として動く範囲（今日やること・件数・訪問ルートの対象）。sales は「自分の担当」と「未割当」のみ。manager / admin は全件"""
    if user['role'] == 'sales':
        return f'({alias}.assigned_user_id = %s OR {alias}.assigned_user_id IS NULL)', [user['id']]
    return '1 = 1', []


def can_edit_company(user, assigned_user_id):
    return user['role'] != 'sales' or assigned_user_id is None or assigned_user_id == user['id']


def jst_day_range(days_ahead=0, now=None):
    """JSTの「今日」の開始・終了（UTCのISO文字列）。days_ahead で翌日以降にずらせる"""
    now = now or datetime.now(timezone.utc)
    j = now.astimezone(JST)
    start = datetime(j.year, j.month, j.day, tzinfo=JST) + timedelta(days=days_ahead)
    return iso_utc(start), iso_utc(start + timedelta(days=1))


def jst_month_range(month=None, now=None):
    """JSTの月（YYYY-MM、省略時は今月）の開始・終了（UTCのISO文字列）"""
    now = now or datetime.now(timezone.utc)
    m = month or now.astimezone(JST).strftime('%Y-%m')
    y, mo = int(m[:4]), int(m[5:7])
    start = datetime(y, mo, 1, tzinfo=JST)
    end = datetime(y + (mo == 12), mo % 12 + 1, 1, tzinfo=JST)
    return m, iso_utc(start), iso_utc(end)
