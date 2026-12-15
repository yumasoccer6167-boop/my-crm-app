"""リストの絞り込み：協会会長・協会役員の園だけ／姉妹園を表示しない。"""
from datetime import datetime, timedelta

from telema.common import JST, jst_day_range


def make_company(client, name, org=None, hq=0, assigned=None):
    org_id = None
    if org:
        found = client.sql('SELECT id FROM telema_organizations WHERE name = %s', (org,))
        org_id = found[0]['id'] if found else client.sql('INSERT INTO telema_organizations (name, name_normalized) VALUES (%s, %s) RETURNING id', (org, org))[0]['id']
    return client.sql(
        'INSERT INTO telema_companies (company_name, company_name_normalized, search_text, organization_id, is_headquarters, assigned_user_id) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id',
        (name, name, name, org_id, hq, assigned))[0]['id']


def names(client, qs, q='絞込園'):
    return sorted(i['company_name'][-1] for i in client.api(f'/companies?q={q}&per_page=100&{qs}')[1]['items'])


def test_協会会長_協会役員の園だけを絞り込める(client):
    a, b, c, d = (make_company(client, f'絞込園{x}') for x in 'ABCD')
    client.api(f'/companies/{a}/contacts', {'name': '会長', 'is_association_chair': True})
    client.api(f'/companies/{b}/contacts', {'name': '役員', 'is_association_officer': True})
    client.api(f'/companies/{c}/contacts', {'name': '両方', 'is_association_chair': True, 'is_association_officer': True})
    client.api(f'/companies/{d}/contacts', {'name': '普通', 'is_decision_maker': True})
    assert names(client, '') == ['A', 'B', 'C', 'D']
    assert names(client, 'association_role=chair') == ['A', 'C']
    assert names(client, 'association_role=officer') == ['B', 'C']
    assert names(client, 'association_role=any') == ['A', 'B', 'C']
    assert client.api('/companies?association_role=x')[0] == 400
    # ほかの絞り込みと組み合わせられる。件数も合う
    body = client.api('/companies?q=絞込園&association_role=any&per_page=100')[1]
    assert body['total'] == 3
    # 法人に登録した会長は、同じ法人の施設にも効く
    e, f = make_company(client, '絞込園E', org='学校法人絞込会'), make_company(client, '絞込園F', org='学校法人絞込会')
    org_id = client.sql('SELECT organization_id FROM telema_companies WHERE id = %s', (e,))[0]['organization_id']
    client.sql("INSERT INTO telema_contacts (organization_id, name, is_association_chair) VALUES (%s, '法人会長', 1)", (org_id,))
    assert names(client, 'association_role=chair') == ['A', 'C', 'E', 'F']


def test_姉妹園を表示しない設定では_会社ごとに1施設だけ出る(client):
    Q = '姉妹絞込園'
    a, b = make_company(client, '姉妹絞込園A', org='学校法人姉妹絞込'), make_company(client, '姉妹絞込園B', org='学校法人姉妹絞込')
    c = make_company(client, '姉妹絞込園C', org='学校法人姉妹絞込', hq=1)
    d, e = make_company(client, '姉妹絞込園D'), make_company(client, '姉妹絞込園E')           # 会社に属していない施設は、そのまま出る
    g1, g2 = make_company(client, '姉妹絞込園F', org='学校法人別絞込'), make_company(client, '姉妹絞込園G', org='学校法人別絞込')
    assert names(client, '', Q) == ['A', 'B', 'C', 'D', 'E', 'F', 'G']
    assert names(client, 'hide_siblings=1', Q) == ['C', 'D', 'E', 'F']                    # 本部（C）、本部が無い会社は先に登録された施設（F）
    assert client.api('/companies?q=姉妹絞込園&hide_siblings=1&per_page=100')[1]['total'] == 4
    # ほかの絞り込みに合う施設の中から選ぶ（本部が絞り込みから外れても、会社が消えない）
    client.sql("UPDATE telema_companies SET city = '絞込市' WHERE id IN (%s, %s)", (a, b))
    assert names(client, 'hide_siblings=1&city=絞込市', Q) == ['A']
    # 協会の役職との組み合わせ（役員がいる施設の中から、会社ごとに1施設）
    client.api(f'/companies/{b}/contacts', {'name': '役員', 'is_association_officer': True})
    assert names(client, 'hide_siblings=1&association_role=officer', Q) == ['B']
    assert g1 and g2 and d and e


def test_口コミ評価は下限と上限の幅で絞り込める(client):
    for x, rating in (('A', 2.5), ('B', 3.0), ('C', 3.7), ('D', 4.0), ('E', 4.6), ('F', None)):
        cid = make_company(client, f'評価絞込園{x}')
        client.sql('UPDATE telema_companies SET google_rating = %s WHERE id = %s', (rating, cid))
    n = lambda qs: names(client, qs, q='評価絞込園')
    assert n('') == ['A', 'B', 'C', 'D', 'E', 'F']
    assert n('rating_min=3&rating_max=4') == ['B', 'C', 'D']          # 3.0〜4.0（両端を含む）
    assert n('rating_min=3') == ['B', 'C', 'D', 'E']
    assert n('rating_max=3') == ['A', 'B']                             # 上限だけでもよい。評価のない施設は出ない
    assert n('rating_min=4&rating_max=3') == []
    assert client.api('/companies?rating_max=6')[0] == 400 and client.api('/companies?rating_max=x')[0] == 400
    assert client.api('/companies?q=評価絞込園&rating_min=3&rating_max=4')[1]['total'] == 3
    # Excel出力にも同じ絞り込みが効く
    assert client.api('/companies/export?q=評価絞込園&rating_min=3&rating_max=4')[0] == 200


def test_電話番号が同じ施設は_一覧にリスト重複が出て_カルテで切り替えられる(client):
    def add(name, phone, org=None):
        cid = make_company(client, name, org=org)
        if phone:
            assert client.api(f'/companies/{cid}', {'phone': phone}, method='PATCH')[0] == 200
        return cid

    a = add('重複電話園A', '03-1234-5678')
    b = add('重複電話園B', '０３（１２３４）５６７８')                  # 表記が違っても同じ番号
    c = add('重複電話園C', '03-1234-5678', org='学校法人重複会')
    d = add('重複電話園D', '03-1234-5678', org='学校法人重複会')       # CとDは姉妹園でもある
    e = add('重複電話園E', '03-9999-0000')                              # 同じ番号の施設なし
    f, g = add('重複電話園F', None), add('重複電話園G', None)           # 電話番号なしどうしは重複にしない
    inactive = add('重複電話園H', '03-9999-0000')
    client.sql('UPDATE telema_companies SET is_active = 0 WHERE id = %s', (inactive,))

    flags = {i['company_name'][-1]: i['phone_duplicate'] for i in client.api('/companies?q=重複電話園&per_page=100')[1]['items']}
    assert flags == {'A': True, 'B': True, 'C': True, 'D': True, 'E': False, 'F': False, 'G': False}      # 無効にした施設とは重複にしない

    # カルテには、同じ電話番号の施設（自分以外）が入る。姉妹園とは別に持ち、統合はしない（施設は別々のまま）
    detail = client.api(f'/companies/{a}')[1]
    assert [s['company_name'] for s in detail['same_phone']] == ['重複電話園B', '重複電話園C', '重複電話園D'] and detail['siblings'] == []
    detail = client.api(f'/companies/{c}')[1]
    assert [s['id'] for s in detail['siblings']] == [d] and sorted(s['id'] for s in detail['same_phone']) == sorted([a, b, d])
    assert client.api(f'/companies/{e}')[1]['same_phone'] == [] and client.api(f'/companies/{f}')[1]['same_phone'] == []
    assert client.sql('SELECT COUNT(*) AS n FROM telema_companies WHERE company_name LIKE %s AND is_active = 1', ('重複電話園%',))[0]['n'] == 7


def test_リスト重複と契約情報未登録の施設だけを絞り込める(client):
    def add(name, phone=None, user=False):
        cid = make_company(client, name)
        body = {**({'phone': phone} if phone else {}), **({'is_user': True} if user else {})}
        if body:
            assert client.api(f'/companies/{cid}', body, method='PATCH')[0] == 200
        return cid

    a, b = add('目印絞込園A', '03-5555-0001'), add('目印絞込園B', '03-5555-0001', user=True)      # 電話番号が同じ
    c, d = add('目印絞込園C', user=True), add('目印絞込園D', user=True)                           # ユーザー。Dは契約情報あり
    add('目印絞込園E')                                                                              # どちらでもない
    client.sql("INSERT INTO telema_contracts (company_id, product_name, contract_date) VALUES (%s, 'テスト商材', '2026-01-01')", (d,))
    n = lambda qs: names(client, qs, q='目印絞込園')
    assert n('') == ['A', 'B', 'C', 'D', 'E']
    assert n('phone_duplicate=1') == ['A', 'B'] and n('phone_duplicate=0') == ['C', 'D', 'E']
    assert n('no_contract=1') == ['B', 'C']                       # ユーザーで契約情報が無い施設（一覧の「契約情報未登録」）
    assert n('phone_duplicate=1&no_contract=1') == ['B']          # 組み合わせられる
    items = client.api('/companies?q=目印絞込園&per_page=100&no_contract=1')[1]['items']
    assert all(i['is_user'] and i['contract_count'] == 0 for i in items)
    assert client.api('/companies?no_contract=0')[0] == 400 and client.api('/companies?phone_duplicate=x')[0] == 400
    assert client.api('/companies/export?q=目印絞込園&phone_duplicate=1&no_contract=1')[0] == 200


def test_同じ法人に姉妹園がある施設は_一覧に姉妹園ありが出て_絞り込める(client):
    a, b = make_company(client, '姉妹あり園A', org='学校法人姉妹ありの会'), make_company(client, '姉妹あり園B', org='学校法人姉妹ありの会')
    c = make_company(client, '姉妹あり園C', org='学校法人ひとりの会')         # 法人はあるが、施設は1つだけ
    d = make_company(client, '姉妹あり園D')                                   # 法人なし
    e, f = make_company(client, '姉妹あり園E', org='学校法人無効の会'), make_company(client, '姉妹あり園F', org='学校法人無効の会')
    client.sql('UPDATE telema_companies SET is_active = 0 WHERE id = %s', (f,))       # 相手が無効なら姉妹園とはみなさない
    n = lambda qs: names(client, qs, q='姉妹あり園')
    flags = {i['company_name'][-1]: i['has_siblings'] for i in client.api('/companies?q=姉妹あり園&per_page=100')[1]['items']}
    assert flags == {'A': True, 'B': True, 'C': False, 'D': False, 'E': False}
    assert n('has_siblings=1') == ['A', 'B'] and n('has_siblings=0') == ['C', 'D', 'E']
    assert client.api('/companies?has_siblings=x')[0] == 400
    assert client.api('/companies/export?q=姉妹あり園&has_siblings=1')[0] == 200


def test_受注商材で絞り込める(client):
    a, b, c = (make_company(client, f'商材絞込園{x}') for x in 'ABC')
    ins = lambda cid, product, active=1: client.sql("INSERT INTO telema_contracts (company_id, product_name, contract_date, is_active) VALUES (%s, %s, '2026-01-01', %s)", (cid, product, active))
    ins(a, '商材絞込X'); ins(a, '商材絞込Y'); ins(b, '商材絞込Y'); ins(c, '商材絞込X', 0)       # C の契約は無効（削除済み）
    n = lambda qs: names(client, qs, q='商材絞込園')
    assert n('') == ['A', 'B', 'C']
    assert n('contract_product=商材絞込X') == ['A'] and n('contract_product=商材絞込Y') == ['A', 'B']
    assert n('contract_product=商材絞込Y&no_contract=1') == []
    assert n('contract_product=存在しない商材') == []
    products = {f['value']: f['n'] for f in client.api('/companies/facets')[1]['products']}
    assert products['商材絞込X'] == 1 and products['商材絞込Y'] == 2                          # 契約がある施設の数（無効な契約は数えない）
    assert client.api('/companies/export?q=商材絞込園&contract_product=商材絞込Y')[0] == 200


def test_業種と施設類型は複数を選んで絞り込める(client):
    def add(name, industry):
        cid = make_company(client, name)
        if industry is not None:
            client.sql('UPDATE telema_companies SET industry = %s WHERE id = %s', (industry, cid))
    for name, industry in (('業種絞込園A', '絞込こども園'), ('業種絞込園B', '絞込保育所'), ('業種絞込園C', '絞込幼稚園'), ('業種絞込園D', None), ('業種絞込園E', '')):
        add(name, industry)
    n = lambda qs: names(client, qs, q='業種絞込園')
    assert n('industry=絞込保育所') == ['B']
    assert n('industry=絞込こども園%7C絞込幼稚園') == ['A', 'C']                  # どれかに当てはまる施設
    assert n('industry=__none__') == ['D', 'E']                                  # 未設定
    assert n('industry=絞込保育所%7C__none__') == ['B', 'D', 'E']
    assert client.api('/companies/export?q=業種絞込園&industry=絞込こども園%7C絞込幼稚園')[0] == 200


def test_最終架電の日付で絞り込める(client):
    def add(name, days_ago, hour=12):
        cid = make_company(client, name)
        if days_ago is not None:
            client.sql("UPDATE telema_companies SET last_called_at = %s::timestamptz + make_interval(hours => %s) WHERE id = %s",
                       (jst_day_range(-days_ago)[0], hour, cid))
    # A=今日、B=6日前、C=7日前、D=30日前、E=100日前、F=架電なし
    for name, days_ago in (('架電絞込園A', 0), ('架電絞込園B', 6), ('架電絞込園C', 7), ('架電絞込園D', 30), ('架電絞込園E', 100), ('架電絞込園F', None)):
        add(name, days_ago, 0)                                                     # 日本時間の0時ちょうどでも、その日に入る
    n = lambda qs: names(client, qs, q='架電絞込園')
    assert n('last_call=today') == ['A']
    assert n('last_call=within7') == ['A', 'B'] and n('last_call=over7') == ['C', 'D', 'E']
    assert n('last_call=within30') == ['A', 'B', 'C'] and n('last_call=over30') == ['D', 'E']
    assert n('last_call=over90') == ['E']
    assert n('last_call=never') == ['F']
    day = lambda days_ago: (datetime.now(JST) - timedelta(days=days_ago)).strftime('%Y-%m-%d')
    assert n(f'last_call=range&last_from={day(30)}&last_to={day(7)}') == ['C', 'D']   # 開始日も終了日も含む
    assert n(f'last_call=range&last_from={day(6)}') == ['A', 'B']
    assert n(f'last_call=range&last_to={day(30)}') == ['D', 'E']
    assert n('last_call=range') == ['A', 'B', 'C', 'D', 'E', 'F']                    # 日付を入れるまでは絞らない
    assert n('last_call=range&last_from=0002-01-01') == ['A', 'B', 'C', 'D', 'E', 'F']   # 年を入力している途中の値
    assert n(f'last_from={day(0)}') == ['A', 'B', 'C', 'D', 'E', 'F']               # 期間指定でなければ、日付は使わない
    assert client.api('/companies?last_call=x')[0] == 400
    assert client.api(f'/companies/export?q=架電絞込園&last_call=range&last_from={day(30)}')[0] == 200
