"""営業結果管理・初回訪問結果管理・営業成績表。期間は他のテストと重ならない過去の月を使う"""

Q = 'date_from=2025-04-01&date_to=2025-04-30'


def make_company(client, name):
    return client.sql('INSERT INTO telema_companies (company_name, company_name_normalized) VALUES (%s, %s) RETURNING id', (name, name))[0]['id']


def visit(client, cid, purpose, at, **kw):
    status, row = client.api(f'/companies/{cid}/calls', {'record_type': 'visit', 'visit_method': 'visit', 'raw_note': '訪問', 'visit_purpose_id': purpose, 'called_at': at, **kw})
    assert status == 201, row
    return row


def test_営業結果管理と初回訪問結果管理は訪問記録がそのまま一覧に出る(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    a, b = make_company(client, '結果管理園A'), make_company(client, '結果管理園B')
    visit(client, a, p['初回訪問'], '2025-04-02T01:00:00Z')
    visit(client, a, p['営業'], '2025-04-10T01:00:00Z', sales_result='waiting', sales_followup_at='2025-04-20T01:00:00Z', sales_product='SP')
    visit(client, a, p['営業'], '2025-04-15T01:00:00Z', sales_result='won', sales_product='SP', sales_amount=300000, sales_gross_profit=90000, sales_units=2)
    visit(client, b, p['初回訪問'], '2025-04-03T01:00:00Z')
    visit(client, b, p['営業'], '2025-04-05T01:00:00Z', sales_result='ng')
    visit(client, b, p['ユーザー訪問'], '2025-04-06T01:00:00Z')
    visit(client, b, p['営業'], '2025-05-05T01:00:00Z', sales_result='won', sales_product='SP')                    # 期間外

    status, body = client.api(f'/sales-results?kind=sales&{Q}')
    items = body['items']
    assert status == 200 and [i['sales_result'] for i in items] == ['won', 'waiting', 'ng'] and not body['truncated']     # 新しい順
    assert (items[0]['company_name'], items[0]['sales_amount'], items[0]['sales_gross_profit'], items[0]['sales_units']) == ('結果管理園A', 300000, 90000, 2)
    assert items[1]['sales_followup_at'] == '2025-04-20T01:00:00.000Z'
    assert [i['sales_result'] for i in client.api(f'/sales-results?kind=sales&result=ng&{Q}')[1]['items']] == ['ng']
    assert client.api(f'/sales-results?kind=sales&result=bad&{Q}')[0] == 400
    assert client.api(f'/sales-results?kind=other&{Q}')[0] == 400

    first = {i['company_name']: i for i in client.api(f'/sales-results?kind=first&{Q}')[1]['items']}
    assert set(first) == {'結果管理園A', '結果管理園B'}
    assert (first['結果管理園A']['later_sales_visits'], first['結果管理園A']['later_won']) == (2, True)              # その後に営業があり、受注した
    assert (first['結果管理園B']['later_sales_visits'], first['結果管理園B']['later_won']) == (2, True)              # 期間外の訪問も「その後」に数える


def test_営業成績表は営業担当ごとに件数と結果の内訳_受注の粗利と台数を数える(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    other = client.add_user('成績表の別の営業', 'sales')
    c = make_company(client, '成績表園')
    q = 'date_from=2025-06-01&date_to=2025-06-30'
    visit(client, c, p['初回訪問'], '2025-06-02T01:00:00Z')
    visit(client, c, p['ユーザー訪問'], '2025-06-03T01:00:00Z')
    visit(client, c, p['営業'], '2025-06-04T01:00:00Z', sales_result='won', sales_product='SP', sales_amount=100000, sales_gross_profit=30000, sales_units=1)
    visit(client, c, p['営業'], '2025-06-05T01:00:00Z', sales_result='ng')
    visit(client, c, p['営業'], '2025-06-06T01:00:00Z', sales_result='resales')
    visit(client, c, p['営業'], '2025-06-07T01:00:00Z')                                                          # 同じ月の同じ施設なので、営業件数は1件
    mine = client.api(f'/sales-scorecard?{q}')[1]['items']
    assert len(mine) == 1
    row = mine[0]
    assert {k: row[k] for k in ('first_visits', 'user_visits', 'sales_visits', 'won', 'waiting', 'ng', 'resales', 'amount', 'gross_profit', 'units')} == {
        'first_visits': 1, 'user_visits': 1, 'sales_visits': 1, 'won': 1, 'waiting': 0, 'ng': 1, 'resales': 1, 'amount': 100000, 'gross_profit': 30000, 'units': 1}
    # 別の営業担当の記録に付け替えると、その人の行になる。担当者で絞り込める
    sid = client.api(f'/sales-results?kind=sales&{q}')[1]['items'][0]['id']
    client.api(f'/calls/{sid}', {'user_id': other}, method='PATCH')
    assert len(client.api(f'/sales-scorecard?{q}')[1]['items']) == 2
    assert [r['user_id'] for r in client.api(f'/sales-scorecard?{q}&user_id={other}')[1]['items']] == [other]
    assert client.api(f'/sales-scorecard?{q}&user_id=x')[0] == 400
    # 一般は自分の分だけ
    client.set_my_role('sales')
    try:
        assert [r['sales_visits'] for r in client.api(f'/sales-scorecard?{q}&user_id={other}')[1]['items']] == [1]
        assert all(i['user_id'] != other for i in client.api(f'/sales-results?kind=sales&{q}')[1]['items'])
    finally:
        client.set_my_role('admin')


def test_返事待ち対応は営業結果管理と営業成績表に反映される(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    c = make_company(client, '返事待ち反映園')
    q = 'date_from=2025-07-01&date_to=2025-07-31'
    w = visit(client, c, p['営業'], '2025-07-02T01:00:00Z', sales_result='waiting')
    visit(client, c, p['営業'], '2025-07-03T01:00:00Z', sales_result='waiting')
    ok = lambda **kw: client.api(f'/companies/{c}/calls', {'record_type': 'reply', 'raw_note': '返事', **kw})
    assert ok(sales_result='won', sales_product='SP', sales_amount=200000, sales_gross_profit=60000, sales_units=1, called_at='2025-07-10T01:00:00Z', reply_to_id=w['id'])[0] == 201
    assert ok(sales_result='ng', called_at='2025-07-11T01:00:00Z')[0] == 201
    items = client.api(f'/sales-results?kind=sales&{q}')[1]['items']
    assert [(i['record_type'], i['sales_result']) for i in items] == [('reply', 'ng'), ('reply', 'won'), ('visit', 'waiting'), ('visit', 'waiting')]
    assert next(i for i in items if i['id'] == w['id'])['replied_result'] == 'won'
    assert [i['sales_result'] for i in client.api(f'/sales-results?kind=sales&result=won&{q}')[1]['items']] == ['won']
    row = client.api(f'/sales-scorecard?{q}')[1]['items'][0]
    assert {k: row[k] for k in ('sales_visits', 'won', 'waiting', 'reply_won', 'reply_ng', 'reply_resales', 'amount', 'gross_profit', 'units')} == {
        'sales_visits': 1, 'won': 0, 'waiting': 2, 'reply_won': 1, 'reply_ng': 1, 'reply_resales': 0, 'amount': 200000, 'gross_profit': 60000, 'units': 1}
    # 数値分析にも反映：営業落ち率は返事待ち対応の受注も数え、受注は契約から数える
    a = client.api(f'/analytics?{q}')[1]
    assert (a['visits']['reply_won'], a['visits']['reply_ng'], a['orders']['gross_profit']) == (1, 1, 60000)
    assert abs(a['visits']['fall_rate'] - 1) < 1e-9


def test_初回訪問結果管理の件数と営業時間設定件数は_期間と担当者で絞り_結果の絞り込みには左右されない(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    me = client.sql("SELECT id FROM users WHERE username = 'owner'")[0]['id']
    cid = make_company(client, '初回集計園')
    q = 'kind=first&date_from=2024-02-01&date_to=2024-02-29'
    visit(client, cid, p['初回訪問'], '2024-02-01T01:00:00Z', first_result='scheduled', first_followup_at='2024-02-20T01:00:00Z')
    visit(client, cid, p['初回訪問'], '2024-02-05T01:00:00Z', first_result='no_prospect')
    visit(client, cid, p['初回訪問'], '2024-02-06T01:00:00Z', first_result='no_prospect')
    visit(client, cid, p['初回訪問'], '2024-02-07T01:00:00Z')                                          # 結果なしも初回訪問に数える
    visit(client, cid, p['営業'], '2024-02-08T01:00:00Z', sales_result='ng')                            # 初回訪問以外は数えない
    visit(client, cid, p['初回訪問'], '2024-03-01T01:00:00Z', first_result='no_prospect')               # 期間外

    body = client.api(f'/sales-results?{q}')[1]
    assert body['summary'] == {'first_visits': 4, 'scheduled': 1} and len(body['items']) == 4
    for result, n in (('scheduled', 1), ('no_prospect', 2), ('none', 1)):
        body = client.api(f'/sales-results?{q}&result={result}')[1]
        assert body['summary'] == {'first_visits': 4, 'scheduled': 1} and len(body['items']) == n
    assert client.api(f'/sales-results?{q}&user_id={me}')[1]['summary'] == {'first_visits': 4, 'scheduled': 1}
    assert client.api(f"/sales-results?{q}&user_id={client.add_user('初回のない人')}")[1]['summary'] == {'first_visits': 0, 'scheduled': 0}
    assert client.api('/sales-results?kind=sales&date_from=2024-02-01&date_to=2024-02-29')[1]['summary'] is None


def test_営業結果管理の商談件数_契約件数_粗利_台数は_期間と担当者で絞り_結果の絞り込みには左右されない(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    me = client.sql("SELECT id FROM users WHERE username = 'owner'")[0]['id']
    cid, cid2, cid3, cid4 = (make_company(client, f'営業集計園{x}') for x in ('', '2', '3', '4'))     # 同じ法人は月に1件なので、商談ごとに別の施設
    q = 'kind=sales&date_from=2024-05-01&date_to=2024-05-31'
    visit(client, cid, p['営業'], '2024-05-01T01:00:00Z', sales_result='won', sales_product='SP', sales_gross_profit=200000, sales_units=2)
    waiting = visit(client, cid2, p['営業'], '2024-05-02T01:00:00Z', sales_result='waiting', sales_followup_at='2024-05-09T01:00:00Z')
    visit(client, cid3, p['営業'], '2024-05-03T01:00:00Z', sales_result='ng')
    visit(client, cid4, p['営業'], '2024-05-04T01:00:00Z', sales_result='won', sales_product='SP', sales_gross_profit=-50000, sales_units=1)     # マイナスの粗利は引く
    status, _ = client.api(f'/companies/{cid2}/calls', {'record_type': 'reply', 'raw_note': '返事', 'sales_result': 'won', 'sales_product': 'SP', 'sales_gross_profit': 300000,
                                                       'sales_units': 1, 'reply_to_id': waiting['id'], 'called_at': '2024-05-09T01:00:00Z'})
    assert status == 201
    visit(client, cid, p['初回訪問'], '2024-05-10T01:00:00Z')                                                    # 営業以外は数えない
    visit(client, cid, p['営業'], '2024-06-01T01:00:00Z', sales_result='won', sales_product='SP', sales_units=9)    # 期間外

    expected = {'deals': 4, 'contracts': 3, 'deal_companies': 4, 'won_companies': 3, 'gross_profit': 450000, 'units': 4}          # 返事待ち対応は商談に数えず、その受注は契約に数える
    body = client.api(f'/sales-results?{q}')[1]
    assert body['sales_summary'] == expected and body['summary'] is None and len(body['items']) == 5
    for result in ('won', 'ng', 'none'):
        assert client.api(f'/sales-results?{q}&result={result}')[1]['sales_summary'] == expected
    assert client.api(f'/sales-results?{q}&user_id={me}')[1]['sales_summary'] == expected
    assert client.api(f"/sales-results?{q}&user_id={client.add_user('営業のない人')}")[1]['sales_summary'] == {'deals': 0, 'contracts': 0, 'deal_companies': 0, 'won_companies': 0, 'gross_profit': 0, 'units': 0}
    assert client.api('/sales-results?kind=first&date_from=2024-05-01&date_to=2024-05-31')[1]['sales_summary'] is None

    # 落ち率はどの画面も「受注した法人 ÷ 商談した法人」（3 ÷ 4）：数値分析・営業成績ダッシュボード・日報
    assert client.api('/analytics?date_from=2024-05-01&date_to=2024-05-31')[1]['visits']['fall_rate'] == 0.75
    board = [x for x in client.api('/sales-board?month=2024-05')[1]['rows'] if x['kind'] == 'member' and x['user_id'] == me]
    assert (board[0]['deals'], board[0]['orders'], board[0]['rate_fall']) == (4, 3, 75.0)
    assert '営業落ち率 75%' in client.api(f'/daily-report?date=2024-05-31&user_ids={me}')[1]['text']


def test_営業結果管理の一覧には法人名も出る(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    org = client.sql('INSERT INTO telema_organizations (name, name_normalized) VALUES (%s, %s) RETURNING id', ('学校法人結果会', '学校法人結果会'))[0]['id']
    a, b = make_company(client, '法人名確認園A'), make_company(client, '法人名確認園B')
    client.sql('UPDATE telema_companies SET organization_id = %s WHERE id = %s', (org, a))
    visit(client, a, p['営業'], '2025-03-02T01:00:00Z', sales_result='ng')
    visit(client, b, p['営業'], '2025-03-03T01:00:00Z', sales_result='ng')
    items = client.api('/sales-results?kind=sales&date_from=2025-03-01&date_to=2025-03-31')[1]['items']
    assert {i['company_name']: i['organization_name'] for i in items} == {'法人名確認園A': '学校法人結果会', '法人名確認園B': None}


def test_同じ月の同じ法人への営業は_商談件数を1件と数える(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    org = client.sql('INSERT INTO telema_organizations (name, name_normalized) VALUES (%s, %s) RETURNING id', ('学校法人まとめ会', '学校法人まとめ会'))[0]['id']
    a, b, c = (make_company(client, f'まとめ確認園{x}') for x in 'ABC')
    client.sql('UPDATE telema_companies SET organization_id = %s WHERE id IN (%s, %s)', (org, a, b))     # A・Bは同じ法人、Cは法人なし
    before = client.api('/mypage/analysis')[1]['summary']['deal_companies']                                # 全期間の数字は、ほかのテストの分もあるので差で比べる
    visit(client, a, p['営業'], '2023-06-03T01:00:00Z', sales_result='ng', sales_product='SPまとめ')
    visit(client, b, p['営業'], '2023-06-10T01:00:00Z', sales_result='ng', sales_product='SPまとめ')     # 同じ法人 → 数えない
    visit(client, c, p['営業'], '2023-06-11T01:00:00Z', sales_result='ng')
    visit(client, c, p['営業'], '2023-06-20T01:00:00Z', sales_result='ng')                              # 同じ施設 → 数えない
    visit(client, a, p['営業'], '2023-06-30T16:00:00Z', sales_result='ng')                              # 日本時間では7月 → 7月の1件

    def deals(date_from, date_to):
        return client.api(f'/sales-results?kind=sales&date_from={date_from}&date_to={date_to}')[1]['sales_summary']['deals']
    assert deals('2023-06-01', '2023-06-30') == 2
    assert deals('2023-07-01', '2023-07-31') == 1
    assert deals('2023-06-01', '2023-07-31') == 3                                                       # 月ごとに数える
    assert deals('2023-06-08', '2023-06-30') == 1                                                       # その月の最初の訪問の日に数える
    assert len(client.api('/sales-results?kind=sales&date_from=2023-06-01&date_to=2023-06-30')[1]['items']) == 4   # 一覧には全部出る
    card = client.api('/sales-scorecard?date_from=2023-06-01&date_to=2023-06-30')[1]['items']
    assert sum(r['sales_visits'] for r in card) == 2 and sum(r['ng'] for r in card) == 4
    assert client.api('/analytics?date_from=2023-06-01&date_to=2023-06-30')[1]['visits']['sales_visits'] == 2
    board = client.api('/sales-board?month=2023-06')[1]['rows']
    assert max(r['deals'] for r in board if r['kind'] == 'member') == 2
    analysis = client.api('/mypage/analysis')[1]
    assert analysis['summary']['deal_companies'] - before == 2                                           # 商談した法人は、まとめ会と園Cの2社
    assert {p['name']: p['deal_companies'] for p in analysis['product_rates']}['SPまとめ'] == 1


def test_落ち率は受注した法人の数を商談した法人の数で割る(client):
    p = {r['name']: r['id'] for r in client.api('/visit-purposes')[1]}
    me = client.sql("SELECT id FROM users WHERE username = 'owner'")[0]['id']
    org = client.sql('INSERT INTO telema_organizations (name, name_normalized) VALUES (%s, %s) RETURNING id', ('学校法人受注会', '学校法人受注会'))[0]['id']
    a, b, c = (make_company(client, f'受注法人園{x}') for x in 'ABC')
    client.sql('UPDATE telema_companies SET organization_id = %s WHERE id IN (%s, %s)', (org, a, b))
    visit(client, a, p['営業'], '2023-09-04T01:00:00Z', sales_result='won', sales_product='SP')
    visit(client, b, p['営業'], '2023-09-05T01:00:00Z', sales_result='won', sales_product='SP')       # 同じ法人の2件目の受注
    w = visit(client, c, p['営業'], '2023-09-06T01:00:00Z', sales_result='waiting')

    def check(month, last, contracts, won, deal):
        q = f'date_from={month}-01&date_to={month}-{last}'
        s = client.api(f'/sales-results?kind=sales&{q}')[1]['sales_summary']
        assert (s['contracts'], s['won_companies'], s['deal_companies']) == (contracts, won, deal)
        card = client.api(f'/sales-scorecard?{q}')[1]['items']
        assert (sum(r['won_companies'] for r in card), sum(r['deal_companies'] for r in card)) == (won, deal)
        assert client.api(f'/analytics?{q}')[1]['visits']['fall_rate'] == won / deal
        row = next(r for r in client.api(f'/sales-board?month={month}')[1]['rows'] if r['kind'] == 'member' and r['user_id'] == me)
        assert row['rate_fall'] == round(won / deal * 100, 1)
        assert f'営業落ち率 {round(won / deal * 100)}%' in client.api(f'/daily-report?date={month}-{last}&user_ids={me}')[1]['text']
    check('2023-09', '30', 2, 1, 2)                                                       # 契約2件でも、受注した法人は1社（50%）

    # 前の月に訪問して返事待ちだった法人が受注した月は、訪問がなくても商談した法人に入る（100%を超えない）
    status, _ = client.api(f'/companies/{c}/calls', {'record_type': 'reply', 'raw_note': '返事', 'sales_result': 'won', 'sales_product': 'SP', 'reply_to_id': w['id'], 'called_at': '2023-10-02T01:00:00Z'})
    assert status == 201
    check('2023-10', '31', 1, 1, 1)
