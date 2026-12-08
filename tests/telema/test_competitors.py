"""競合企業分析：競合カルテ（代表者名・HP・商材・賛助会員の協会）、協会の賛助会員、施設の制作企業。権限と、両方から登録した内容がそろうこと"""


def make_company(client, name, **cols):
    keys = ['company_name', 'company_name_normalized', *cols]
    return client.sql(f"INSERT INTO telema_companies ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) RETURNING id", (name, name, *cols.values()))[0]['id']


def make_association(client, name):
    status, row = client.api('/associations', {'name': name})
    assert status == 201, row
    return row['id']


def test_競合カルテを作成して_代表者_HP_商材_賛助会員の協会を登録できる(client):
    api = client.api
    a1, a2 = make_association(client, '競合テスト協会1'), make_association(client, '競合テスト協会2')
    status, k = api('/competitors', {'name': '株式会社ライバル制作', 'representative_name': '競合 太郎', 'website_url': 'https://rival.example.com',
                                     'services': [{'name': 'HP制作'}, {'name': 'SNS運用'}, {'name': ''}], 'association_ids': [a1]})
    assert status == 201, k
    cid = k['competitor']['id']
    assert (k['competitor']['representative_name'], [s['name'] for s in k['services']], [a['id'] for a in k['associations']]) == ('競合 太郎', ['HP制作', 'SNS運用'], [a1])
    # 協会カルテにも出る（制度は「有り」になる）
    karte = api(f'/associations/{a1}/karte')[1]
    assert karte['association']['supporter_system'] == 'yes' and [(s['name'], s['competitor_id']) for s in karte['supporters']] == [('株式会社ライバル制作', cid)]
    # 同じ企業名（法人格の違いは同じとみなす）は登録できない。URLの形式も確認する
    assert api('/competitors', {'name': 'ライバル制作'})[0] == 409
    assert api('/competitors', {'name': '別の制作', 'website_url': 'rival'})[0] == 400
    assert api('/competitors', {'name': '　'})[0] == 400
    # 編集：商材の名前を変え・外し・足す。協会を入れ替える。空にした項目は消える
    hp = next(s for s in k['services'] if s['name'] == 'HP制作')
    status, k = api(f'/competitors/{cid}', {'services': [{'id': hp['id'], 'name': 'ホームページ制作'}, {'name': '動画制作'}], 'association_ids': [a2], 'representative_name': ''}, method='PATCH')
    assert status == 200, k
    assert [s['name'] for s in k['services']] == ['ホームページ制作', '動画制作'] and k['services'][0]['id'] == hp['id']
    assert k['competitor']['representative_name'] is None and [a['id'] for a in k['associations']] == [a2]
    assert api(f'/associations/{a1}/karte')[1]['supporters'] == []
    row = next(x for x in api('/competitors')[1]['items'] if x['id'] == cid)
    assert [s['name'] for s in row['services']] == ['ホームページ制作', '動画制作'] and [a['id'] for a in row['associations']] == [a2]


def test_協会カルテで賛助会員の有無と企業を登録でき_同じ名前の競合カルテと結びつく(client):
    api = client.api
    a = make_association(client, '賛助テスト協会')
    assert api(f'/associations/{a}/karte')[1]['association']['supporter_system'] is None
    status, k = api(f'/associations/{a}/supporters', {'supporter_system': 'yes', 'companies': ['給食サービス株式会社', 'のちの競合', '給食サービス']}, method='PUT')
    assert status == 200, k
    assert [(s['name'], s['competitor_id']) for s in k['supporters']] == [('給食サービス株式会社', None), ('のちの競合', None)]     # 法人格違いは1社
    # あとで同じ名前の競合カルテを作ると、結びついて競合カルテにも協会が出る
    comp = api('/competitors', {'name': '株式会社のちの競合'})[1]
    assert [x['id'] for x in comp['associations']] == [a]
    assert [(s['name'], s['competitor_id']) for s in api(f'/associations/{a}/karte')[1]['supporters']][1] == ('株式会社のちの競合', comp['competitor']['id'])
    # 「無し」にするときは企業を送れない。無しにすると企業は外れる
    assert api(f'/associations/{a}/supporters', {'supporter_system': 'no', 'companies': ['x社']}, method='PUT')[0] == 400
    k = api(f'/associations/{a}/supporters', {'supporter_system': 'no'}, method='PUT')[1]
    assert k['association']['supporter_system'] == 'no' and k['supporters'] == []
    assert api(f"/competitors/{comp['competitor']['id']}")[1]['associations'] == []
    assert api(f'/associations/{a}/supporters', {'supporter_system': 'maybe'}, method='PUT')[0] == 400
    assert api('/associations/999999/supporters', {'supporter_system': 'no'}, method='PUT')[0] == 404


def test_施設の制作企業を登録すると_競合カルテと商材に反映され_削除は使用中だと止まる(client):
    api = client.api
    one, two = make_company(client, '制作テスト園1', is_user=1), make_company(client, '制作テスト園2')
    status, v = api(f'/companies/{one}/vendors', {'competitor_name': '株式会社ウェブ屋', 'service_name': 'HP制作', 'memo': '2025年から'})
    assert status == 201, v
    assert (v['competitor_name'], v['service_name'], v['memo']) == ('株式会社ウェブ屋', 'HP制作', '2025年から')
    cid = v['competitor_id']
    assert api(f'/companies/{one}/vendors', {'competitor_name': 'ウェブ屋', 'service_name': 'ＨＰ制作'})[0] == 409          # 表記ゆれは同じ
    status, w = api(f'/companies/{two}/vendors', {'competitor_name': 'ウェブ屋', 'service_name': ''})
    assert status == 201 and w['competitor_id'] == cid and w['service_id'] is None
    assert api(f'/companies/{one}/vendors', {'service_name': 'x'})[0] == 400
    assert [x['id'] for x in api(f'/companies/{one}')[1]['vendors']] == [v['id']]

    k = api(f'/competitors/{cid}')[1]
    assert [s['name'] for s in k['services']] == ['HP制作'] and k['metrics'] == {'facility_count': 2, 'user_facility_count': 1}
    assert k['service_usage'] == [{'name': 'HP制作', 'facility_count': 1}, {'name': None, 'facility_count': 1}]
    assert [f['company_id'] for f in k['facilities']] == [one, two]

    status, w = api(f"/vendors/{w['id']}", {'competitor_name': 'ウェブ屋', 'service_name': 'SNS運用', 'memo': ''}, method='PATCH')
    assert status == 200 and w['service_name'] == 'SNS運用' and w['memo'] is None
    # 商材を競合カルテから外しても、施設に入れた名前は残る。メモだけ直しても変わらない
    api(f'/competitors/{cid}', {'services': []}, method='PATCH')
    status, v2 = api(f"/vendors/{v['id']}", {'competitor_name': '株式会社ウェブ屋', 'service_name': 'HP制作', 'memo': '更新'}, method='PATCH')
    assert status == 200 and v2['service_id'] == v['service_id'] and api(f'/competitors/{cid}')[1]['services'] == []

    assoc = make_association(client, '削除テスト協会')
    api(f'/competitors/{cid}', {'association_ids': [assoc]}, method='PATCH')
    assert api(f'/competitors/{cid}/deactivate', {})[0] == 409
    for x in (v, w):
        assert api(f"/vendors/{x['id']}/deactivate", {})[0] == 200
    assert api(f'/companies/{one}')[1]['vendors'] == []
    assert api(f'/competitors/{cid}/deactivate', {})[0] == 200
    assert api(f'/competitors/{cid}')[0] == 404
    assert [(s['name'], s['competitor_id']) for s in api(f'/associations/{assoc}/karte')[1]['supporters']] == [('株式会社ウェブ屋', None)]


def test_権限_一般は競合カルテを作れるが_賛助会員と削除はできず_他人の担当の施設は編集できない(client):
    api = client.api
    a = make_association(client, '権限テスト協会')
    other = client.add_user('競合テストの別営業')
    mine, theirs = make_company(client, '自由な園'), make_company(client, '他人の園', assigned_user_id=other, is_user=1)
    client.set_my_role('sales')
    sales = api
    status, k = sales('/competitors', {'name': '一般が作る競合', 'services': [{'name': 'LP'}]})
    assert status == 201, k
    cid = k['competitor']['id']
    assert sales('/competitors', {'name': '協会つき競合', 'association_ids': [a]})[0] == 403
    assert not [x for x in api('/competitors')[1]['items'] if x['name'] == '協会つき競合']          # 途中で止まったら何も残らない
    assert sales(f'/associations/{a}/supporters', {'supporter_system': 'yes', 'companies': []}, method='PUT')[0] == 403
    assert sales(f'/competitors/{cid}/deactivate', {})[0] == 403
    assert sales(f'/companies/{mine}/vendors', {'competitor_name': '一般が作る競合'})[0] == 201
    assert sales(f'/companies/{theirs}/vendors', {'competitor_name': '一般が作る競合'})[0] == 403
    client.set_my_role('admin')
    v = api(f'/companies/{theirs}/vendors', {'competitor_name': '一般が作る競合'})[1]
    client.set_my_role('sales')
    assert sales(f"/vendors/{v['id']}/deactivate", {})[0] == 403
    client.set_my_role('admin')


def test_リストを現状の制作企業で絞り込める(client):
    api = client.api
    a, b, c = (make_company(client, f'制作絞込園{x}') for x in 'ABC')
    first = api(f'/companies/{a}/vendors', {'competitor_name': '絞込制作X', 'service_name': 'HP制作'})[1]
    second = api(f'/companies/{a}/vendors', {'competitor_name': '絞込制作X', 'service_name': 'SNS運用'})[1]     # 同じ企業のサービスが2つでも、施設は1件
    other = api(f'/companies/{b}/vendors', {'competitor_name': '絞込制作Y'})[1]

    def names(vendor):
        status, r = api(f'/companies?q=制作絞込園&sort=company_name&vendor={vendor}')
        assert status == 200 and r['total'] == len(r['items']), r
        return [i['company_name'] for i in r['items']]

    assert names(first['competitor_id']) == ['制作絞込園A']
    assert names(other['competitor_id']) == ['制作絞込園B']
    assert names('none') == ['制作絞込園C']
    assert names('') == ['制作絞込園A', '制作絞込園B', '制作絞込園C']
    # 顧客カルテから外すと、絞り込みにも出なくなる
    for v in (first, second):
        assert api(f"/vendors/{v['id']}/deactivate", {})[0] == 200
    assert names(first['competitor_id']) == [] and names('none') == ['制作絞込園A', '制作絞込園C']
    assert api('/companies?vendor=abc')[0] == 400 and api('/companies?vendor=0')[0] == 400
