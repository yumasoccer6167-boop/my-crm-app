"""テレマリストのテーブル定義（PostgreSQL）。起動時に未適用の分だけ順に適用する。

方針:
 * テーブルはすべて telema_ 始まり（CRM本体の app_state / users とぶつけない）
 * ユーザーは CRM本体の users.id をそのまま使う。CRM側でメンバーを削除できるよう外部キーは張らない
 * 架電対象は telema_companies（施設・拠点）。法人は telema_organizations として親に紐付ける（1法人:N施設）
 * 会社の「現在の状態」と「架電履歴(telema_call_logs)」を分離する
 * 履歴は削除せず is_active=0 で無効化する
 * AIの出力は提案として保存し、承認されたものだけを本体へ反映する
 * 日時はすべて UTC の ISO8601 文字列（例 2026-10-01T03:00:00.000Z）で保存し、表示時に JST へ変換する
   （画面・取り込みCLIと同じ形式のまま文字列比較できるようにするため TEXT にしている）
"""

MIGRATIONS = [
    # 1: 初期スキーマ
    r"""
CREATE OR REPLACE FUNCTION telema_now() RETURNS text LANGUAGE sql STABLE AS $$
  SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
$$;

-- ===== ステータスマスタ（管理者が追加・変更可能） =====
CREATE TABLE telema_call_statuses (
  id          SERIAL PRIMARY KEY,
  label       TEXT NOT NULL UNIQUE,
  category    TEXT NOT NULL CHECK (category IN ('not_started', 'in_progress', 'appointment', 'won', 'lost', 'excluded')),
  color       TEXT,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);

-- ===== 法人 =====
CREATE TABLE telema_organizations (
  id                    SERIAL PRIMARY KEY,
  name                  TEXT NOT NULL,
  name_normalized       TEXT NOT NULL,
  name_kana             TEXT,
  corporation_type      TEXT,
  corporate_number      TEXT,
  phone                 TEXT,
  phone_normalized      TEXT,
  postal_code           TEXT,
  address               TEXT,
  website               TEXT,
  representative_name   TEXT,
  representative_title  TEXT,
  notes                 TEXT,
  extra_attributes      TEXT,                  -- JSON: 標準項目に割り当てなかった列
  created_at            TEXT NOT NULL DEFAULT telema_now(),
  updated_at            TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_org_name_norm ON telema_organizations(name_normalized);
CREATE INDEX telema_idx_org_phone     ON telema_organizations(phone_normalized);

-- ===== 架電対象（施設・拠点・会社） =====
CREATE TABLE telema_companies (
  id                        SERIAL PRIMARY KEY,
  organization_id           INTEGER REFERENCES telema_organizations(id),
  company_name              TEXT NOT NULL,
  company_name_normalized   TEXT NOT NULL,
  name_kana                 TEXT,
  facility_code             TEXT,
  corporate_number          TEXT,
  phone                     TEXT,
  phone_normalized          TEXT,
  phone_alt                 TEXT,
  website                   TEXT,
  website_domain            TEXT,
  postal_code               TEXT,
  prefecture                TEXT,
  city                      TEXT,
  address                   TEXT,
  address_normalized        TEXT,
  latitude                  DOUBLE PRECISION,
  longitude                 DOUBLE PRECISION,
  industry                  TEXT,
  employee_count            INTEGER,
  notes                     TEXT,
  google_rating             DOUBLE PRECISION CHECK (google_rating BETWEEN 0 AND 5),
  google_review_count       INTEGER CHECK (google_review_count >= 0),
  map_url                   TEXT,
  -- 営業情報（現在の状態）
  status_id                 INTEGER REFERENCES telema_call_statuses(id),
  temperature               TEXT NOT NULL DEFAULT 'unrated' CHECK (temperature IN ('unrated', 'low', 'mid', 'high')),
  ai_temperature            TEXT CHECK (ai_temperature IN ('unrated', 'low', 'mid', 'high')),
  ai_temperature_score      INTEGER CHECK (ai_temperature_score BETWEEN 0 AND 100),
  interest                  TEXT,
  pain_point                TEXT,
  decision_timing           TEXT,
  budget                    TEXT,
  current_service           TEXT,
  competitor                TEXT,
  ng_reason                 TEXT,
  summary                   TEXT,
  current_note              TEXT,
  next_action               TEXT,
  next_call_at              TEXT,
  last_called_at            TEXT,
  call_count                INTEGER NOT NULL DEFAULT 0,
  assigned_user_id          INTEGER,           -- users.id（CRM本体）
  is_active                 INTEGER NOT NULL DEFAULT 1,
  extra_attributes          TEXT,              -- JSON: 標準項目に割り当てなかった列（捨てずに保持）
  search_text               TEXT,              -- キーワード検索用（トリガーで更新）
  created_at                TEXT NOT NULL DEFAULT telema_now(),
  updated_at                TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_co_org        ON telema_companies(organization_id);
CREATE INDEX telema_idx_co_name_norm  ON telema_companies(company_name_normalized);
CREATE INDEX telema_idx_co_phone      ON telema_companies(phone_normalized);
CREATE INDEX telema_idx_co_status     ON telema_companies(status_id);
CREATE INDEX telema_idx_co_next_call  ON telema_companies(next_call_at);
CREATE INDEX telema_idx_co_assigned   ON telema_companies(assigned_user_id);
CREATE INDEX telema_idx_co_updated    ON telema_companies(updated_at);

-- 項目ごとの情報源（現在値の出所）。変更履歴そのものは telema_audit_logs に残す
CREATE TABLE telema_company_field_sources (
  company_id   INTEGER NOT NULL REFERENCES telema_companies(id),
  field        TEXT NOT NULL,
  source       TEXT NOT NULL CHECK (source IN ('excel', 'csv', 'web', 'manual', 'call', 'ai', 'verified')),
  source_ref   TEXT,
  confidence   DOUBLE PRECISION CHECK (confidence BETWEEN 0 AND 1),
  updated_by   INTEGER,
  updated_at   TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (company_id, field)
);

-- ===== 先方担当者 =====
CREATE TABLE telema_contacts (
  id                 SERIAL PRIMARY KEY,
  company_id         INTEGER REFERENCES telema_companies(id),
  organization_id    INTEGER REFERENCES telema_organizations(id),
  name               TEXT,
  department         TEXT,
  role               TEXT,
  phone              TEXT,
  email              TEXT,
  is_decision_maker  INTEGER NOT NULL DEFAULT 0,
  notes              TEXT,
  source             TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('excel', 'csv', 'web', 'manual', 'call', 'ai', 'verified')),
  source_ref         TEXT,
  confidence         DOUBLE PRECISION CHECK (confidence BETWEEN 0 AND 1),
  is_active          INTEGER NOT NULL DEFAULT 1,
  created_at         TEXT NOT NULL DEFAULT telema_now(),
  updated_at         TEXT NOT NULL DEFAULT telema_now(),
  CHECK (company_id IS NOT NULL OR organization_id IS NOT NULL)
);
CREATE INDEX telema_idx_contacts_company ON telema_contacts(company_id);
CREATE INDEX telema_idx_contacts_org     ON telema_contacts(organization_id);

-- ===== 架電履歴（原文を必ず保存。AIが失敗しても保存される） =====
CREATE TABLE telema_call_logs (
  id                  SERIAL PRIMARY KEY,
  company_id          INTEGER NOT NULL REFERENCES telema_companies(id),
  contact_id          INTEGER REFERENCES telema_contacts(id),
  user_id             INTEGER,
  called_at           TEXT NOT NULL,
  phone_number        TEXT,
  result_status_id    INTEGER REFERENCES telema_call_statuses(id),
  raw_note            TEXT NOT NULL DEFAULT '',
  input_method        TEXT NOT NULL DEFAULT 'text' CHECK (input_method IN ('text', 'voice', 'import')),
  ai_status           TEXT NOT NULL DEFAULT 'pending' CHECK (ai_status IN ('pending', 'done', 'failed', 'skipped')),
  ai_error            TEXT,
  ai_model            TEXT,
  ai_summary          TEXT,
  ai_extracted_json   TEXT,
  ai_next_action      TEXT,
  ai_next_call_at     TEXT,
  is_active           INTEGER NOT NULL DEFAULT 1,
  created_at          TEXT NOT NULL DEFAULT telema_now(),
  updated_at          TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_calls_company ON telema_call_logs(company_id, called_at);
CREATE INDEX telema_idx_calls_user    ON telema_call_logs(user_id, called_at);
CREATE INDEX telema_idx_calls_called  ON telema_call_logs(called_at);

-- ===== リスト取得元 =====
CREATE TABLE telema_list_sources (
  id           SERIAL PRIMARY KEY,
  name         TEXT NOT NULL,
  source_type  TEXT NOT NULL DEFAULT 'excel' CHECK (source_type IN ('exhibition', 'web', 'purchased', 'referral', 'sales', 'customer', 'excel', 'csv', 'public_data', 'google_maps', 'other')),
  description  TEXT,
  created_at   TEXT NOT NULL DEFAULT telema_now()
);

-- ===== インポートジョブ =====
CREATE TABLE telema_import_jobs (
  id                 SERIAL PRIMARY KEY,
  file_name          TEXT NOT NULL,
  sheet_name         TEXT,
  list_source_id     INTEGER REFERENCES telema_list_sources(id),
  status             TEXT NOT NULL DEFAULT 'uploaded' CHECK (status IN ('uploaded', 'mapping', 'previewed', 'importing', 'completed', 'failed', 'cancelled')),
  total_rows         INTEGER NOT NULL DEFAULT 0,
  new_rows           INTEGER NOT NULL DEFAULT 0,
  candidate_rows     INTEGER NOT NULL DEFAULT 0,
  duplicate_rows     INTEGER NOT NULL DEFAULT 0,
  error_rows         INTEGER NOT NULL DEFAULT 0,
  mapping_json       TEXT,
  value_mapping_json TEXT,
  error_message      TEXT,
  created_by         INTEGER,
  created_at         TEXT NOT NULL DEFAULT telema_now(),
  completed_at       TEXT
);

-- インポート前の行（重複判定と利用者の判断を保持するステージング）
CREATE TABLE telema_import_rows (
  id                  SERIAL PRIMARY KEY,
  import_job_id       INTEGER NOT NULL REFERENCES telema_import_jobs(id),
  row_index           INTEGER NOT NULL,
  mapped_json         TEXT NOT NULL,
  extra_json          TEXT,
  validation_errors   TEXT,
  match_type          TEXT CHECK (match_type IN ('none', 'facility_code', 'corporate_number', 'phone', 'name_address', 'domain', 'ai', 'in_file')),
  matched_company_id  INTEGER REFERENCES telema_companies(id),
  match_score         DOUBLE PRECISION,
  decision            TEXT CHECK (decision IN ('new', 'merge', 'separate', 'skip')),
  result_company_id   INTEGER REFERENCES telema_companies(id),
  status              TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'imported', 'skipped', 'error')),
  UNIQUE (import_job_id, row_index)
);

-- 会社とリストの多対多（同じ会社が複数リストに存在してよい）
CREATE TABLE telema_company_sources (
  id              SERIAL PRIMARY KEY,
  company_id      INTEGER NOT NULL REFERENCES telema_companies(id),
  source_id       INTEGER REFERENCES telema_list_sources(id),
  import_job_id   INTEGER REFERENCES telema_import_jobs(id),
  source_row      INTEGER,
  created_at      TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_company_sources_company ON telema_company_sources(company_id);
CREATE INDEX telema_idx_company_sources_source  ON telema_company_sources(source_id);

-- ===== AI提案（直接確定しない） =====
CREATE TABLE telema_ai_suggestions (
  id                    SERIAL PRIMARY KEY,
  company_id            INTEGER REFERENCES telema_companies(id),
  call_log_id           INTEGER REFERENCES telema_call_logs(id),
  import_job_id         INTEGER REFERENCES telema_import_jobs(id),
  suggestion_type       TEXT NOT NULL CHECK (suggestion_type IN ('field_update', 'contact', 'next_action', 'summary', 'temperature', 'status', 'duplicate', 'column_mapping')),
  field                 TEXT,
  payload_json          TEXT NOT NULL,
  confidence            DOUBLE PRECISION CHECK (confidence BETWEEN 0 AND 1),
  model                 TEXT,
  status                TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'modified', 'rejected', 'superseded')),
  decided_payload_json  TEXT,
  approved_by           INTEGER,
  approved_at           TEXT,
  created_at            TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_ai_sugg_company ON telema_ai_suggestions(company_id, status);
CREATE INDEX telema_idx_ai_sugg_call    ON telema_ai_suggestions(call_log_id);

-- ===== AI呼び出しごとの利用量と概算料金（管理者だけが閲覧） =====
CREATE TABLE telema_ai_usage_logs (
  id              SERIAL PRIMARY KEY,
  provider        TEXT NOT NULL,
  model           TEXT NOT NULL,
  feature         TEXT NOT NULL,
  user_id         INTEGER,
  company_id      INTEGER REFERENCES telema_companies(id),
  call_log_id     INTEGER REFERENCES telema_call_logs(id),
  input_tokens    INTEGER NOT NULL DEFAULT 0,
  output_tokens   INTEGER NOT NULL DEFAULT 0,
  cost_usd        DOUBLE PRECISION NOT NULL DEFAULT 0,
  status          TEXT NOT NULL CHECK (status IN ('ok', 'error')),
  error           TEXT,
  latency_ms      INTEGER,
  created_at      TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_ai_usage_created ON telema_ai_usage_logs(created_at);

-- ===== 操作ログ =====
CREATE TABLE telema_audit_logs (
  id           SERIAL PRIMARY KEY,
  user_id      INTEGER,
  action       TEXT NOT NULL,
  entity_type  TEXT NOT NULL,
  entity_id    INTEGER,
  before_json  TEXT,
  after_json   TEXT,
  created_at   TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_audit_entity ON telema_audit_logs(entity_type, entity_id);

-- ===== 施設どうしのつながり（相関図の「線」） =====
-- 向きは持たない。同じ組を二重に登録しないよう company_a_id < company_b_id で保存する
CREATE TABLE telema_company_relations (
  id            SERIAL PRIMARY KEY,
  company_a_id  INTEGER NOT NULL REFERENCES telema_companies(id),
  company_b_id  INTEGER NOT NULL REFERENCES telema_companies(id),
  contact_a_id  INTEGER REFERENCES telema_contacts(id),
  contact_b_id  INTEGER REFERENCES telema_contacts(id),
  label         TEXT,
  notes         TEXT,
  is_active     INTEGER NOT NULL DEFAULT 1,
  created_by    INTEGER,
  created_at    TEXT NOT NULL DEFAULT telema_now(),
  updated_at    TEXT NOT NULL DEFAULT telema_now(),
  CHECK (company_a_id < company_b_id)
);
CREATE UNIQUE INDEX telema_idx_rel_pair ON telema_company_relations(company_a_id, company_b_id) WHERE is_active = 1;
CREATE INDEX telema_idx_rel_b ON telema_company_relations(company_b_id) WHERE is_active = 1;

-- ===== キーワード検索 =====
-- 施設名・カナ・住所・電話（正規化）・法人名・有効な先方担当者名を改行区切りで search_text に持つ。
-- トリガーで更新するので、API・取り込みCLIのどちらから書いても追従する
CREATE OR REPLACE FUNCTION telema_company_search_text(p_id INTEGER, p_name TEXT, p_kana TEXT, p_address TEXT, p_phone TEXT, p_org INTEGER)
RETURNS text LANGUAGE sql STABLE AS $$
  SELECT concat_ws(E'\n', p_name, p_kana, p_address, p_phone,
    (SELECT o.name FROM telema_organizations o WHERE o.id = p_org),
    (SELECT string_agg(ct.name, E'\n') FROM telema_contacts ct WHERE ct.company_id = p_id AND ct.is_active = 1 AND ct.name IS NOT NULL))
$$;

CREATE OR REPLACE FUNCTION telema_companies_search_trg() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.search_text := telema_company_search_text(NEW.id, NEW.company_name, NEW.name_kana, NEW.address, NEW.phone_normalized, NEW.organization_id);
  RETURN NEW;
END $$;
CREATE TRIGGER telema_companies_search BEFORE INSERT OR UPDATE OF company_name, name_kana, address, phone_normalized, organization_id, search_text
  ON telema_companies FOR EACH ROW EXECUTE FUNCTION telema_companies_search_trg();

-- 法人名・先方担当者が変わったら、関係する施設の search_text を作り直す（search_text への代入で上のトリガーが動く）
CREATE OR REPLACE FUNCTION telema_organizations_search_trg() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE telema_companies SET search_text = NULL WHERE organization_id = NEW.id;
  RETURN NULL;
END $$;
CREATE TRIGGER telema_organizations_search AFTER UPDATE OF name ON telema_organizations
  FOR EACH ROW EXECUTE FUNCTION telema_organizations_search_trg();

CREATE OR REPLACE FUNCTION telema_contacts_search_trg() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN
    UPDATE telema_companies SET search_text = NULL WHERE id = OLD.company_id;
  END IF;
  IF TG_OP <> 'DELETE' AND NEW.company_id IS DISTINCT FROM (CASE WHEN TG_OP = 'UPDATE' THEN OLD.company_id END) THEN
    UPDATE telema_companies SET search_text = NULL WHERE id = NEW.company_id;
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER telema_contacts_search AFTER INSERT OR DELETE OR UPDATE OF name, is_active, company_id ON telema_contacts
  FOR EACH ROW EXECUTE FUNCTION telema_contacts_search_trg();

-- ===== 初期データ：自社の既存ステータス区分（運用に合わせて管理画面から変更する） =====
INSERT INTO telema_call_statuses (label, category, sort_order) VALUES
  ('未コール',       'not_started', 10),
  ('再コール',       'in_progress', 20),
  ('見込み',         'in_progress', 30),
  ('条件見込み',     'in_progress', 40),
  ('決対話アポれず', 'in_progress', 50),
  ('決直電',         'in_progress', 60),
  ('直FAX',          'in_progress', 70),
  ('時間設定成立',   'appointment', 80),
  ('受注成立',       'won',         90),
  ('受注不成立',     'lost',        100),
  ('詰め直しNG',     'lost',        110),
  ('リリース',       'excluded',    120),
  ('アポ禁',         'excluded',    130),
  ('現アナ',         'excluded',    140),
  ('廃業',           'excluded',    150),
  ('5店舗以上',      'excluded',    160),
  ('10店鋪以上',     'excluded',    170);
""",
    # 2: 初回訪問の済み印（訪問ルートから外す）
    r"""
ALTER TABLE telema_companies ADD COLUMN visited_at TEXT;
""",
    # 3: ユーザー（導入済み）をステータスとは別の項目にする。ステータス「ユーザー」の施設は is_user = 1・ステータス「受注成立」へ移し、
    #    ステータス「ユーザー」は無効にする（見込み・再コールなどの営業ステータスはユーザーにも付けられる）
    r"""
ALTER TABLE telema_companies ADD COLUMN is_user INTEGER NOT NULL DEFAULT 0;
UPDATE telema_companies SET is_user = 1,
  status_id = COALESCE((SELECT id FROM telema_call_statuses WHERE label = '受注成立'), status_id), updated_at = telema_now()
  WHERE status_id IN (SELECT id FROM telema_call_statuses WHERE label = 'ユーザー');
UPDATE telema_call_statuses SET is_active = 0, updated_at = telema_now() WHERE label = 'ユーザー';
CREATE INDEX telema_idx_co_is_user ON telema_companies(is_user) WHERE is_user = 1;
""",
    # 4: 契約情報（商材・契約日・営業担当）。1施設に複数件（商材ごと）持てる。履歴と同じく削除せず is_active=0 で無効化する
    r"""
CREATE TABLE telema_contracts (
  id                SERIAL PRIMARY KEY,
  company_id        INTEGER NOT NULL REFERENCES telema_companies(id),
  product_name      TEXT NOT NULL,
  contract_date     TEXT NOT NULL,              -- 暦の日付 YYYY-MM-DD（時刻・タイムゾーンを持たない）
  assigned_user_id  INTEGER,                    -- 契約時の営業担当（users.id）
  is_active         INTEGER NOT NULL DEFAULT 1,
  created_by        INTEGER,
  created_at        TEXT NOT NULL DEFAULT telema_now(),
  updated_at        TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_contracts_company ON telema_contracts(company_id) WHERE is_active = 1;
""",
    # 5: 契約情報に「商材のリンク」「アポ担当者名」を追加。加盟協会（設定画面で管理するマスタ）と、施設ごとの加盟協会（複数）
    r"""
ALTER TABLE telema_contracts ADD COLUMN product_url TEXT;
ALTER TABLE telema_contracts ADD COLUMN appointment_user_name TEXT;   -- アポを取った人の名前（メンバー以外も書けるよう自由入力）

CREATE TABLE telema_associations (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);

CREATE TABLE telema_company_associations (
  company_id      INTEGER NOT NULL REFERENCES telema_companies(id),
  association_id  INTEGER NOT NULL REFERENCES telema_associations(id),
  created_at      TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (company_id, association_id)
);
CREATE INDEX telema_idx_co_assoc_assoc ON telema_company_associations(association_id);
""",
    # 6: リスト種類（「繋がりアプローチ」「群私幼」など、施設をどのリストで追うかの区分）。設定画面で管理者が増やせるマスタ。
    #    1施設に複数付けられる。初期値は「繋がり」のみ
    r"""
CREATE TABLE telema_list_types (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);

CREATE TABLE telema_company_list_types (
  company_id    INTEGER NOT NULL REFERENCES telema_companies(id),
  list_type_id  INTEGER NOT NULL REFERENCES telema_list_types(id),
  created_at    TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (company_id, list_type_id)
);
CREATE INDEX telema_idx_co_lt_lt ON telema_company_list_types(list_type_id);

INSERT INTO telema_list_types (name, sort_order) VALUES ('繋がり', 10);
""",
    # 7: 部署（営業部・制作部・CS など）。タイムラインの記録（架電履歴）ごとに1つ付け、ユーザーの施設では部署別に表示を切り替える。
    #    マスタは設定画面で管理者が増やせる。既存の記録は部署なし（NULL＝未分類）のまま
    r"""
CREATE TABLE telema_sections (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);
INSERT INTO telema_sections (name, sort_order) VALUES ('営業部', 10), ('制作部', 20), ('CS', 30);

ALTER TABLE telema_call_logs ADD COLUMN section_id INTEGER REFERENCES telema_sections(id);
CREATE INDEX telema_idx_calls_section ON telema_call_logs(company_id, section_id) WHERE is_active = 1;
""",
    # 8: 記録の種類。架電（call）と訪問（visit）を同じタイムラインで扱う。訪問は方法（訪問 visit／zoom）を持つ。
    #    既存の記録はすべて架電のまま。訪問は架電の件数・最終架電日時・施設のステータスには影響しない
    r"""
ALTER TABLE telema_call_logs ADD COLUMN record_type TEXT NOT NULL DEFAULT 'call' CHECK (record_type IN ('call', 'visit'));
ALTER TABLE telema_call_logs ADD COLUMN visit_method TEXT CHECK (visit_method IN ('visit', 'zoom'));
ALTER TABLE telema_call_logs ADD CONSTRAINT telema_calls_visit_method CHECK ((record_type = 'visit') = (visit_method IS NOT NULL));
""",
    # 9: 「時間設定」（ステータス区分 appointment）の架電結果に付ける、訪問する日時と事前確認の日時。架電の記録にだけ付く
    r"""
ALTER TABLE telema_call_logs ADD COLUMN visit_at TEXT;
ALTER TABLE telema_call_logs ADD COLUMN precheck_at TEXT;
""",
    # 10: CRM本体の顧客リストからの取り込み（管理者）。取り込んだ顧客・記録の対応を持ち、同じものを二重に取り込まない
    #     （CRMのIDは Date.now() 由来で桁が大きいので BIGINT）
    r"""
CREATE TABLE telema_crm_links (
  crm_customer_id  BIGINT PRIMARY KEY,
  company_id       INTEGER NOT NULL REFERENCES telema_companies(id),
  created_at       TEXT NOT NULL DEFAULT telema_now()
);
CREATE TABLE telema_crm_record_links (
  crm_record_id  BIGINT PRIMARY KEY,
  kind           TEXT NOT NULL,      -- call / visit / contract / skipped
  target_id      INTEGER,
  created_at     TEXT NOT NULL DEFAULT telema_now()
);
""",
    # 11: 訪問する日時・事前確認日時（時間設定の記録）の「対応済み」。付けた時刻を持ち、日時を直したら外す。再コール（次回架電）の対応済みは、次回架電を空にする
    r"""
ALTER TABLE telema_call_logs ADD COLUMN visit_done_at TEXT;
ALTER TABLE telema_call_logs ADD COLUMN precheck_done_at TEXT;
""",
    # 12: 先方担当者の「協会会長」。決裁者とは別に付けられ、施設一覧では王冠マークで目印にする
    r"""
ALTER TABLE telema_contacts ADD COLUMN is_association_chair INTEGER NOT NULL DEFAULT 0;
""",
    # 13: 先方担当者の「協会役員」。協会会長とは別に付けられ、施設一覧では銀の王冠で目印にする
    r"""
ALTER TABLE telema_contacts ADD COLUMN is_association_officer INTEGER NOT NULL DEFAULT 0;
""",
    # 14: 訪問記録の「訪問の内容」（ユーザー訪問・初回訪問・営業）。訪問の記録ごとに1つ付ける。マスタは設定画面で管理者が増やせる。既存の訪問記録は未設定のまま
    r"""
CREATE TABLE telema_visit_purposes (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);
INSERT INTO telema_visit_purposes (name, sort_order) VALUES ('ユーザー訪問', 10), ('初回訪問', 20), ('営業', 30);

ALTER TABLE telema_call_logs ADD COLUMN visit_purpose_id INTEGER REFERENCES telema_visit_purposes(id);
""",
    # 15: 訪問記録で訪問の内容が「営業」のときに残す、商材・月額・期間（現金一括／12〜84か月）。それ以外の記録は NULL
    r"""
ALTER TABLE telema_call_logs ADD COLUMN sales_product TEXT;
ALTER TABLE telema_call_logs ADD COLUMN sales_monthly_fee INTEGER;
ALTER TABLE telema_call_logs ADD COLUMN sales_term TEXT;
""",
    # 16: 姉妹園（同じ会社の施設）のうち、本部の施設。会社ごとに1施設だけ。会社から外れる・別の会社へ移ると外れる
    r"""
ALTER TABLE telema_companies ADD COLUMN is_headquarters INTEGER NOT NULL DEFAULT 0;
""",
    # 17: 協会の組織図。全日本私立幼稚園連合会 → 地区 → 都道府県の協会 → 地区単位の協会 → 各地域の協会、と続く階層を、協会ごとの「親の協会」で持つ。
    #     親が無い協会は都道府県の協会（都道府県を指定すると、その地区に入る。未指定なら加盟施設で一番多い都道府県）。地区は都道府県から決まる（コード側の固定の一覧）
    r"""
ALTER TABLE telema_associations ADD COLUMN parent_id INTEGER REFERENCES telema_associations(id) ON DELETE SET NULL;
ALTER TABLE telema_associations ADD COLUMN prefecture TEXT;
""",
    # 18: 協会の組織図の最上位（全日本私立幼稚園連合会と同じ位置に並べる組織）。複数登録できる。親・都道府県は持たない
    r"""
ALTER TABLE telema_associations ADD COLUMN is_top_level INTEGER NOT NULL DEFAULT 0;
""",
    # 19: 契約の納品日（契約日とは別。暦の日付 YYYY-MM-DD。未納品は空）／施設のWebサイト以外のリンク（Instagram・YouTube・採用サイトなど）
    r"""
ALTER TABLE telema_contracts ADD COLUMN delivery_date TEXT;
ALTER TABLE telema_companies ADD COLUMN instagram_url TEXT;
ALTER TABLE telema_companies ADD COLUMN youtube_url TEXT;
ALTER TABLE telema_companies ADD COLUMN recruit_url TEXT;
ALTER TABLE telema_companies ADD COLUMN facebook_url TEXT;
ALTER TABLE telema_companies ADD COLUMN x_url TEXT;
ALTER TABLE telema_companies ADD COLUMN tiktok_url TEXT;
ALTER TABLE telema_companies ADD COLUMN line_url TEXT;
""",
    # 20: 契約情報の課題（集客・採用・クチコミ対策など。複数選べる）とメモ
    r"""
ALTER TABLE telema_contracts ADD COLUMN issues TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE telema_contracts ADD COLUMN memo TEXT;
""",
    # 21: 営業の訪問記録の結果（即決受注・返事待ち・NG・再営業）と、返事待ち／再営業の次回日時、即決受注の受注金額・粗利・台数。
    #     契約情報にも受注金額・粗利・台数を持たせる（数値分析の元）。即決受注の訪問記録から自動で作った契約は、元の記録を source_call_id で持つ
    r"""
ALTER TABLE telema_call_logs ADD COLUMN sales_result TEXT CHECK (sales_result IN ('won', 'waiting', 'ng', 'resales'));
ALTER TABLE telema_call_logs ADD COLUMN sales_followup_at TEXT;
ALTER TABLE telema_call_logs ADD COLUMN sales_amount INTEGER;
ALTER TABLE telema_call_logs ADD COLUMN sales_gross_profit INTEGER;
ALTER TABLE telema_call_logs ADD COLUMN sales_units INTEGER;
ALTER TABLE telema_contracts ADD COLUMN amount INTEGER;
ALTER TABLE telema_contracts ADD COLUMN gross_profit INTEGER;
ALTER TABLE telema_contracts ADD COLUMN units INTEGER;
ALTER TABLE telema_contracts ADD COLUMN source_call_id INTEGER REFERENCES telema_call_logs(id);
""",
    # 22: 初回訪問の訪問記録の結果（営業時間設定・見込みなし）と、営業時間設定のときの営業の日時
    r"""
ALTER TABLE telema_call_logs ADD COLUMN first_result TEXT CHECK (first_result IN ('scheduled', 'no_prospect'));
ALTER TABLE telema_call_logs ADD COLUMN first_followup_at TEXT;
""",
    # 23: 営業ごと・月ごとの目標（粗利・台数）。数値分析の「今週の必要粗利・台数」「必要訪問件数」の元。管理者は誰の分も、それ以外は自分の分を設定できる
    r"""
CREATE TABLE telema_targets (
  user_id      INTEGER NOT NULL,
  month        TEXT NOT NULL CHECK (month ~ '^[0-9]{4}-[0-9]{2}$'),
  gross_profit BIGINT NOT NULL DEFAULT 0 CHECK (gross_profit >= 0),
  units        INTEGER NOT NULL DEFAULT 0 CHECK (units >= 0),
  updated_by   INTEGER,
  updated_at   TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (user_id, month)
);
""",
    # 24: 記録の種類に「返事待ち対応」（reply）を追加。営業で「返事待ち」にした訪問への、その後の対応（結果：受注・NG・再営業）。結果などは営業の訪問記録と同じ列（sales_*）に持ち、
    #     どの返事待ちへの対応かを reply_to_id で持つ。架電の結果ステータスに「初回訪問時間設定」を追加（数値分析のスケジューリング数の元。区分は進行中）
    r"""
ALTER TABLE telema_call_logs DROP CONSTRAINT telema_call_logs_record_type_check;
ALTER TABLE telema_call_logs ADD CONSTRAINT telema_call_logs_record_type_check CHECK (record_type IN ('call', 'visit', 'reply'));
ALTER TABLE telema_call_logs ADD COLUMN reply_to_id INTEGER REFERENCES telema_call_logs(id);
INSERT INTO telema_call_statuses (label, category, sort_order) VALUES ('初回訪問時間設定', 'in_progress', 75) ON CONFLICT (label) DO NOTHING;
""",
    # 25: 訪問の内容に「取り直し」を追加（訪問記録の訪問の内容のフラグ）
    r"""
INSERT INTO telema_visit_purposes (name, sort_order) VALUES ('取り直し', 40) ON CONFLICT (name) DO NOTHING;
""",
    # 26: 稼働日の設定。営業ごと・日ごとに「稼働日／休み」を持つ。設定のない日は平日（月〜金）が稼働日。数値分析の残り稼働日と、カレンダーの表示に使う
    r"""
CREATE TABLE telema_workdays (
  user_id     INTEGER NOT NULL,
  day         TEXT NOT NULL CHECK (day ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
  is_workday  INTEGER NOT NULL CHECK (is_workday IN (0, 1)),
  updated_by  INTEGER,
  updated_at  TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (user_id, day)
);
""",
    # 27: 組織図。部署のツリー（事業部 > 部 > 課 など、何階層でも）と、メンバーの所属（異動の履歴つき）。所属は「異動日以前で一番新しい記録」が今の所属
    #     （department_id が NULL は所属なし）。営業成績ダッシュボードの集計、日報の対象メンバー、マイページの経歴の元になる
    r"""
CREATE TABLE telema_departments (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL,
  parent_id   INTEGER REFERENCES telema_departments(id),
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);
CREATE TABLE telema_org_assignments (
  id             SERIAL PRIMARY KEY,
  user_id        INTEGER NOT NULL,
  department_id  INTEGER REFERENCES telema_departments(id),
  effective_date TEXT NOT NULL CHECK (effective_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
  note           TEXT,
  created_by     INTEGER,
  created_at     TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_org_assignments_user ON telema_org_assignments (user_id, effective_date);
""",
    # 28: 協会カルテ（協会ごとの協会HPのリンク・会長名・役員名）。加盟施設数・法人数・業種別・ユーザー率は加盟施設から数える
    r"""
ALTER TABLE telema_associations ADD COLUMN website_url TEXT;
ALTER TABLE telema_associations ADD COLUMN chair_name TEXT;
ALTER TABLE telema_associations ADD COLUMN officer_names TEXT;
""",
    # 29: 受注の支払い内容。商品（月額・回数）、サーバー（月額・回数）、CB（キャッシュバック料金）。回数は 現金一括（cash）・自社回収（inhouse）・12〜84回。
    #     営業の訪問記録・返事待ち対応の受注（sales_*）と、契約情報に持つ。受注から自動で作った契約へは引き継ぐ
    r"""
ALTER TABLE telema_call_logs ADD COLUMN sales_product_monthly INTEGER;
ALTER TABLE telema_call_logs ADD COLUMN sales_product_term TEXT;
ALTER TABLE telema_call_logs ADD COLUMN sales_server_monthly INTEGER;
ALTER TABLE telema_call_logs ADD COLUMN sales_server_term TEXT;
ALTER TABLE telema_call_logs ADD COLUMN sales_cashback INTEGER;
ALTER TABLE telema_contracts ADD COLUMN product_monthly INTEGER;
ALTER TABLE telema_contracts ADD COLUMN product_term TEXT;
ALTER TABLE telema_contracts ADD COLUMN server_monthly INTEGER;
ALTER TABLE telema_contracts ADD COLUMN server_term TEXT;
ALTER TABLE telema_contracts ADD COLUMN cashback INTEGER;
-- 営業の訪問記録のこれまでの「月額」「期間」は、商品の月額・回数として引き継ぐ（元の列はデータとして残す）
UPDATE telema_call_logs SET sales_product_monthly = sales_monthly_fee, sales_product_term = sales_term WHERE sales_monthly_fee IS NOT NULL OR sales_term IS NOT NULL;
""",
    # 30: マイページ（数字の自己認識・自己分析）。
    #     目標に、商談数・初回訪問件数・時間設定件数（月間）を追加。契約情報に「台数担当」（営業担当とは別に、台数を持つ人。自己ユーザーの絞り込み用）。
    #     今日のコミット（営業ごと・日ごと。定量＝粗利・台数・商談件数、定性＝コメント）
    r"""
ALTER TABLE telema_targets ADD COLUMN deals INTEGER NOT NULL DEFAULT 0 CHECK (deals >= 0);
ALTER TABLE telema_targets ADD COLUMN first_visits INTEGER NOT NULL DEFAULT 0 CHECK (first_visits >= 0);
ALTER TABLE telema_targets ADD COLUMN scheduled INTEGER NOT NULL DEFAULT 0 CHECK (scheduled >= 0);
ALTER TABLE telema_contracts ADD COLUMN units_user_id INTEGER;
CREATE INDEX telema_idx_contracts_units_user ON telema_contracts(units_user_id) WHERE is_active = 1 AND units_user_id IS NOT NULL;
CREATE TABLE telema_daily_commits (
  user_id       INTEGER NOT NULL,
  day           TEXT NOT NULL CHECK (day ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
  commit_gp     BIGINT CHECK (commit_gp >= 0),
  commit_units  INTEGER CHECK (commit_units >= 0),
  commit_deals  INTEGER CHECK (commit_deals >= 0),
  comment       TEXT,
  updated_at    TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (user_id, day)
);
""",
    # 31: 営業の訪問記録・返事待ち対応に、商材を複数登録できるようにする。商材ごとに行（商材・支払い内容・受注金額・粗利・台数）を持つ。
    #     記録側の sales_*（商材・支払い内容）は先頭の商材、受注金額・粗利・台数は全商材の合計として残す（集計・一覧は今までどおり）。
    #     受注から自動で作る契約は商材ごとに1件（source_item_pos は、何番目の商材から作った契約か）
    r"""
CREATE TABLE telema_call_items (
  call_id          INTEGER NOT NULL REFERENCES telema_call_logs(id),
  pos              INTEGER NOT NULL CHECK (pos >= 0),
  product          TEXT,
  product_monthly  INTEGER CHECK (product_monthly >= 0),
  product_term     TEXT,
  server_monthly   INTEGER CHECK (server_monthly >= 0),
  server_term      TEXT,
  cashback         INTEGER CHECK (cashback >= 0),
  amount           BIGINT CHECK (amount >= 0),
  gross_profit     BIGINT CHECK (gross_profit >= 0),
  units            INTEGER CHECK (units >= 0),
  PRIMARY KEY (call_id, pos)
);
ALTER TABLE telema_contracts ADD COLUMN source_item_pos INTEGER;
""",
    # 32: マイルール（マイページの3ページ目）。自分で決めたルールを、フラグ（テレアポ・商談・稼働・営業マン像）・ルールの内容・期待できる成果で残す。自分の分だけ。削除は無効化
    r"""
CREATE TABLE telema_my_rules (
  id          SERIAL PRIMARY KEY,
  user_id     INTEGER NOT NULL,
  flag        TEXT NOT NULL,
  rule        TEXT NOT NULL,
  outcome     TEXT,
  is_active   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT telema_now(),
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_my_rules_user ON telema_my_rules(user_id) WHERE is_active = 1;
""",
    # 33: 翌週の予定（マイページ）。営業ごと・週ごと（week_start＝その週の月曜日）に、粗利・台数・商談数・初回訪問件数・初回訪問時間設定件数・時間設定件数・スケジューリング数の予定を自分で入れる
    r"""
CREATE TABLE telema_week_plans (
  user_id          INTEGER NOT NULL,
  week_start       TEXT NOT NULL CHECK (week_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
  gross_profit     BIGINT CHECK (gross_profit >= 0),
  units            INTEGER CHECK (units >= 0),
  deals            INTEGER CHECK (deals >= 0),
  first_visits     INTEGER CHECK (first_visits >= 0),
  scheduled_first  INTEGER CHECK (scheduled_first >= 0),
  scheduled        INTEGER CHECK (scheduled >= 0),
  scheduling       INTEGER CHECK (scheduling >= 0),
  updated_at       TEXT NOT NULL DEFAULT telema_now(),
  PRIMARY KEY (user_id, week_start)
);
""",
    # 34: 月間目標に「スケジューリング数」を追加（結果が「初回訪問時間設定」の架電の数。テレアポの集計と同じ）。マイページの不足数・達成率・翌週の予定で使う
    r"""
ALTER TABLE telema_targets ADD COLUMN scheduling INTEGER NOT NULL DEFAULT 0 CHECK (scheduling >= 0);
""",
    # 35: 記録の種類に「事前対応」（pre）を追加。訪問の前後の対応を、フラグ（訪問前連絡・リスケ・詰め直しNG・リスケ未定）で残す。フラグは事前対応の記録だけが持つ
    r"""
ALTER TABLE telema_call_logs DROP CONSTRAINT telema_call_logs_record_type_check;
ALTER TABLE telema_call_logs ADD CONSTRAINT telema_call_logs_record_type_check CHECK (record_type IN ('call', 'visit', 'reply', 'pre'));
ALTER TABLE telema_call_logs ADD COLUMN pre_result TEXT CHECK (pre_result IN ('precheck', 'reschedule', 'retake_ng', 'reschedule_tbd'));
ALTER TABLE telema_call_logs ADD CONSTRAINT telema_calls_pre_result CHECK ((record_type = 'pre') = (pre_result IS NOT NULL));
""",
    # 36: 日報の文面の型（フォーマット）。全員共通の1件（id=1）。{{項目}}の差し込み方式。なければ標準の文面（daily_report.py の DEFAULT_TEMPLATE）
    r"""
CREATE TABLE telema_daily_report_template (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  body        TEXT NOT NULL,
  updated_by  INTEGER,
  updated_at  TEXT NOT NULL DEFAULT telema_now()
);
""",
    # 37: 営業予定の方法（訪問／zoom）。架電の訪問日時・初回訪問の営業の日時につく。日報の翌アポの「場所 or zoom」に使う
    r"""
ALTER TABLE telema_call_logs ADD COLUMN appointment_method TEXT CHECK (appointment_method IN ('visit', 'zoom'));
""",
    # 38: 商材の行の粗利にマイナスを入れられるようにする（値引き・返品など）。契約・記録側の粗利は元から下限なし
    r"""
ALTER TABLE telema_call_items DROP CONSTRAINT IF EXISTS telema_call_items_gross_profit_check;
""",
    # 39: 競合企業分析。競合企業のカルテ（代表者名・HP・商材）、協会の賛助会員（制度の有無と企業。協会カルテと競合カルテで同じ表を使う）、
    #     施設に入っている制作企業（どの競合企業のどのサービスか）。削除は無効化
    r"""
ALTER TABLE telema_associations ADD COLUMN supporter_system TEXT CHECK (supporter_system IN ('yes', 'no'));
CREATE TABLE telema_competitors (
  id                   SERIAL PRIMARY KEY,
  name                 TEXT NOT NULL,
  name_normalized      TEXT NOT NULL,
  representative_name  TEXT,
  website_url          TEXT,
  is_active            INTEGER NOT NULL DEFAULT 1,
  created_by           INTEGER,
  created_at           TEXT NOT NULL DEFAULT telema_now(),
  updated_at           TEXT NOT NULL DEFAULT telema_now()
);
CREATE UNIQUE INDEX telema_idx_competitors_name ON telema_competitors(name_normalized) WHERE is_active = 1;
CREATE TABLE telema_competitor_services (
  id             SERIAL PRIMARY KEY,
  competitor_id  INTEGER NOT NULL REFERENCES telema_competitors(id),
  name           TEXT NOT NULL,
  is_active      INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_competitor_services ON telema_competitor_services(competitor_id);
-- 賛助会員の企業。競合に登録した企業は competitor_id、登録していない企業は company_name（どちらか一方）
CREATE TABLE telema_association_supporters (
  id               SERIAL PRIMARY KEY,
  association_id   INTEGER NOT NULL REFERENCES telema_associations(id),
  competitor_id    INTEGER REFERENCES telema_competitors(id),
  company_name     TEXT,
  name_normalized  TEXT,
  is_active        INTEGER NOT NULL DEFAULT 1,
  created_at       TEXT NOT NULL DEFAULT telema_now(),
  CHECK ((competitor_id IS NULL) <> (company_name IS NULL))
);
CREATE INDEX telema_idx_supporters_assoc ON telema_association_supporters(association_id) WHERE is_active = 1;
CREATE INDEX telema_idx_supporters_competitor ON telema_association_supporters(competitor_id) WHERE is_active = 1;
CREATE TABLE telema_company_vendors (
  id             SERIAL PRIMARY KEY,
  company_id     INTEGER NOT NULL REFERENCES telema_companies(id),
  competitor_id  INTEGER NOT NULL REFERENCES telema_competitors(id),
  service_id     INTEGER REFERENCES telema_competitor_services(id),
  memo           TEXT,
  is_active      INTEGER NOT NULL DEFAULT 1,
  created_by     INTEGER,
  created_at     TEXT NOT NULL DEFAULT telema_now(),
  updated_at     TEXT NOT NULL DEFAULT telema_now()
);
CREATE INDEX telema_idx_vendors_company ON telema_company_vendors(company_id) WHERE is_active = 1;
CREATE INDEX telema_idx_vendors_competitor ON telema_company_vendors(competitor_id) WHERE is_active = 1;
""",
]

# 部分一致検索を速くする索引（pg_trgm）。拡張を作れない環境では索引なしの ILIKE で動く
OPTIONAL = [
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "CREATE INDEX IF NOT EXISTS telema_idx_co_search ON telema_companies USING gin (search_text gin_trgm_ops)",
]

_LOCK_KEY = 72_830_001  # pg_advisory_xact_lock のキー（gunicorn の複数ワーカーが同時に適用しないように）


def migrate(get_conn):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute('SELECT pg_advisory_xact_lock(%s)', (_LOCK_KEY,))
        cur.execute('CREATE TABLE IF NOT EXISTS telema_schema_version (version INTEGER NOT NULL)')
        cur.execute('SELECT MAX(version) FROM telema_schema_version')
        current = cur.fetchone()[0] or 0
        for i, sql in enumerate(MIGRATIONS, start=1):
            if i <= current:
                continue
            cur.execute(sql)
            cur.execute('INSERT INTO telema_schema_version (version) VALUES (%s)', (i,))
        conn.commit()
        for sql in OPTIONAL:
            try:
                cur = conn.cursor()
                cur.execute(sql)
                conn.commit()
            except Exception as e:
                conn.rollback()
                print('telema optional migration skipped:', e)
    finally:
        conn.close()
