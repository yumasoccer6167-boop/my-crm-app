"""リストの絞り込み：協会会長・協会役員の園だけ／姉妹園を表示しない。"""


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
