"""契約の粗利にマイナスを入れられる。成績は、営業P（粗利）が営業担当、台数が台数担当（未設定なら営業担当）につく"""


def add_user(client, name):
    return client.sql("INSERT INTO users (username, password_hash, display_name, role) VALUES (%s, 'x', %s, 'general') RETURNING id", (name, name))[0]['id']


def make_company(client, name):
    return client.sql('INSERT INTO telema_companies (company_name, company_name_normalized) VALUES (%s, %s) RETURNING id', (name, name))[0]['id']


def test_粗利はマイナスでも登録でき_変更もできる(client):
    api = client.api
    co = make_company(client, '値引き園')
    status, c = api(f'/companies/{co}/contracts', {'product_name': 'Site', 'contract_date': '2026-03-10', 'gross_profit': -50_000, 'units': 1})
    assert status == 201 and c['gross_profit'] == -50_000
    status, c = api(f"/contracts/{c['id']}", {'gross_profit': -120_000}, method='PATCH')
    assert status == 200 and c['gross_profit'] == -120_000
    assert api(f'/companies/{co}/contracts', {'product_name': 'Site', 'contract_date': '2026-03-10', 'units': -1})[0] == 400     # 台数は0以上のまま

    # 訪問記録の即決受注：商材の行・合計の粗利にもマイナスが入る
    purposes = {r['name']: r['id'] for r in api('/visit-purposes')[1]}
    item = {'product': '値引き商材', 'product_monthly': None, 'product_term': None, 'server_monthly': None, 'server_term': None, 'cashback': None,
            'amount': 100_000, 'gross_profit': -30_000, 'units': 1}
    status, v = api(f'/companies/{co}/calls', {'record_type': 'visit', 'visit_method': 'visit', 'raw_note': '値引き', 'visit_purpose_id': purposes['営業'],
                                                'sales_result': 'won', 'sales_items': [item]})
    assert status == 201 and v['sales_gross_profit'] == -30_000 and v['sales_items'][0]['gross_profit'] == -30_000
    assert any(k['gross_profit'] == -30_000 for k in api(f'/companies/{co}')[1]['contracts'])


def test_営業Pは営業担当_台数は台数担当につく_台数担当がなければ営業担当(client):
    api = client.api
    sales, appo, solo = add_user(client, '営業担当X'), add_user(client, '台数担当Y'), add_user(client, '一人Z')
    for u in (sales, appo, solo):
        assert api(f'/targets/{u}/2026-03', {'gross_profit': 1_000_000, 'units': 10}, method='PUT')[0] == 200
    before = api('/analytics?date_from=2026-03-01&date_to=2026-03-31')[1]['orders']
    co = make_company(client, '担当違い園')
    contract = lambda **kw: api(f'/companies/{co}/contracts', {'product_name': 'Site', 'contract_date': '2026-03-10', **kw})
    assert contract(assigned_user_id=sales, units_user_id=appo, gross_profit=400_000, units=3)[0] == 201          # 担当が違う：粗利→X、台数→Y
    assert contract(assigned_user_id=solo, gross_profit=100_000, units=1)[0] == 201                                # 台数担当なし：Z が両方
    assert contract(assigned_user_id=sales, units_user_id=appo, gross_profit=-50_000, units=0)[0] == 201          # マイナスの粗利は営業担当から引かれる

    rows = {x['name']: x for x in api('/sales-board?month=2026-03')[1]['rows'] if x['kind'] == 'member'}
    assert (rows['営業担当X']['act_gp'], rows['営業担当X']['act_units']) == (350_000, 0)
    assert (rows['台数担当Y']['act_gp'], rows['台数担当Y']['act_units']) == (0, 3)
    assert (rows['一人Z']['act_gp'], rows['一人Z']['act_units']) == (100_000, 1)

    def actuals(uid):
        r = api(f'/analytics?date_from=2026-03-01&date_to=2026-03-31&user_id={uid}')[1]
        return r['orders']['gross_profit'], r['orders']['units'], r['orders']['orders']
    assert actuals(sales) == (350_000, 0, 3 - 1)
    assert actuals(appo) == (0, 3, 0)
    assert actuals(solo) == (100_000, 1, 1)
    # 全員分は二重に数えない（粗利 400000+100000-50000、台数 3+1+0）
    all_ = api('/analytics?date_from=2026-03-01&date_to=2026-03-31')[1]['orders']
    assert (all_['gross_profit'] - before['gross_profit'], all_['units'] - before['units']) == (450_000, 4)
