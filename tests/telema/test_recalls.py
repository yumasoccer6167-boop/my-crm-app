"""再コール一覧：担当の施設の次回架電を日時順に。件数は範囲で絞る前の全体"""
from datetime import datetime, timedelta, timezone


def make_company(client, name, assigned=None):
    return client.sql('INSERT INTO telema_companies (company_name, company_name_normalized, assigned_user_id) VALUES (%s, %s, %s) RETURNING id', (name, name, assigned))[0]['id']


def test_再コールは担当の施設を日時順に並べ_件数と範囲で絞れる(client):
    sid = client.add_user('再コールの営業', 'sales')
    other = client.add_user('再コールの別の営業', 'sales')
    now = datetime.now(timezone.utc)
    at = lambda **kw: (now + timedelta(**kw)).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    a, b, c, d, e = (make_company(client, f'再コール園{x}', sid) for x in 'ABCDE')
    make_company(client, '再コール園なし', sid)
    x = make_company(client, '再コール園別担当', other)
    client.sql('UPDATE telema_companies SET next_call_at = %s, next_action = %s WHERE id = %s', (at(days=-3), '見積の確認', a))     # 期限超過
    client.sql('UPDATE telema_companies SET next_call_at = %s WHERE id = %s', (at(days=60), b))
    client.sql('UPDATE telema_companies SET next_call_at = %s WHERE id = %s', (at(days=30), c))
    client.sql('UPDATE telema_companies SET next_call_at = %s WHERE id = %s', (at(days=-1), d))
    client.sql('UPDATE telema_companies SET next_call_at = %s WHERE id = %s', (at(days=90), x))
    client.sql('UPDATE telema_companies SET next_call_at = %s, is_active = 0 WHERE id = %s', (at(days=-2), e))                       # 無効な施設は出ない

    status, r = client.api(f'/recalls?user_id={sid}')
    assert status == 200 and r['user_id'] == sid and r['range'] == 'all'
    assert [i['company_name'] for i in r['items']] == ['再コール園A', '再コール園D', '再コール園C', '再コール園B']
    assert r['items'][0]['overdue'] and r['items'][0]['next_action'] == '見積の確認' and r['items'][0]['assigned_user_name'] == '再コールの営業' and not r['items'][2]['overdue']
    assert r['counts']['overdue'] == 2 and r['counts']['total'] == 4 and r['counts']['week'] >= 2 and r['counts']['today'] <= r['counts']['week']
    overdue = client.api(f'/recalls?user_id={sid}&range=overdue')[1]
    assert [i['company_name'] for i in overdue['items']] == ['再コール園A', '再コール園D'] and overdue['counts'] == r['counts']
    assert all(i['company_name'] != '再コール園B' for i in client.api(f'/recalls?user_id={sid}&range=week')[1]['items'])
    assert client.api('/recalls?range=x')[0] == 400 and client.api('/recalls?user_id=abc')[0] == 400
    everyone = client.api('/recalls?user_id=all')[1]
    assert '再コール園別担当' in [i['company_name'] for i in everyone['items']] and everyone['user_id'] is None

    # 営業は自分の分だけ。対応済みにすると一覧から消える
    client.set_my_role('sales')
    try:
        mid = client.sql("SELECT id FROM users WHERE username = 'owner'")[0]['id']
        assert client.api(f'/recalls?user_id={sid}')[1]['user_id'] == mid
    finally:
        client.set_my_role('admin')
    assert client.api('/schedule/done', {'items': [{'kind': 'recall', 'id': a}]})[1]['done'] == 1
    assert [i['company_name'] for i in client.api(f'/recalls?user_id={sid}')[1]['items']] == ['再コール園D', '再コール園C', '再コール園B']


def test_バッジは自分の担当で時刻の1時間前からと過ぎて未対応の件数(client):
    mid = client.sql("SELECT id FROM users WHERE username = 'owner'")[0]['id']
    base, base_late = (client.api('/recalls/count')[1][k] for k in ('soon', 'overdue'))
    now = datetime.now(timezone.utc)
    at = lambda **kw: (now + timedelta(**kw)).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    other = client.add_user('バッジの別の営業', 'sales')
    soon, near = make_company(client, 'バッジ園30分後', mid), make_company(client, 'バッジ園55分後', mid)
    late, old = make_company(client, 'バッジ園5分前', mid), make_company(client, 'バッジ園3日前', mid)
    for cid, when in ((soon, at(minutes=30)), (near, at(minutes=55)),
                      (make_company(client, 'バッジ園65分後', mid), at(minutes=65)),        # まだ1時間より先
                      (make_company(client, 'バッジ園明日', mid), at(days=1)),
                      (late, at(minutes=-5)), (old, at(days=-3)),                          # 過ぎた分も、対応済みにするまで数える
                      (make_company(client, 'バッジ園他人', other), at(minutes=30)),
                      (make_company(client, 'バッジ園未割当'), at(minutes=30))):
        client.sql('UPDATE telema_companies SET next_call_at = %s WHERE id = %s', (when, cid))
    status, c = client.api('/recalls/count')
    assert status == 200 and c == {'soon': base + 4, 'overdue': base_late + 2}      # 管理者でも、バッジは自分の担当の分。かけ漏れ（時刻を過ぎた分）は5分前と3日前の2件
    assert client.api('/schedule/done', {'items': [{'kind': 'recall', 'id': soon}]})[1]['done'] == 1
    assert client.api('/recalls/count')[1] == {'soon': base + 3, 'overdue': base_late + 2}
    assert client.api('/schedule/done', {'items': [{'kind': 'recall', 'id': late}, {'kind': 'recall', 'id': old}]})[1]['done'] == 2
    assert client.api('/recalls/count')[1] == {'soon': base + 1, 'overdue': base_late}      # 対応済みにすると、かけ漏れからも外れる
    client.sql('UPDATE telema_companies SET is_active = 0 WHERE id = %s', (near,))
    assert client.api('/recalls/count')[1]['soon'] == base


def test_リリースの架電を記録すると_入っていた再コールの予定が消える(client):
    api = client.api
    status_id = lambda label: client.sql('SELECT id FROM telema_call_statuses WHERE label = %s', (label,))[0]['id']
    release, hope = status_id('リリース'), status_id('見込み')
    now = datetime.now(timezone.utc)
    at = lambda **kw: (now + timedelta(**kw)).strftime('%Y-%m-%dT%H:%M:%S.000Z')

    def facility(name):
        cid = make_company(client, name)
        client.sql('UPDATE telema_companies SET next_call_at = %s, next_action = %s WHERE id = %s', (at(days=2), '見積の確認', cid))
        return cid

    def state(cid):
        r = client.sql('SELECT next_call_at, next_action, status_id FROM telema_companies WHERE id = %s', (cid,))[0]
        return r['next_call_at'], r['next_action'], r['status_id']

    def call(cid, **body):
        status, row = api(f'/companies/{cid}/calls', {'raw_note': 'メモ', **body})
        assert status == 201, row
        return row['id']

    # リリースなら消える。ほかの結果・結果なし・訪問の記録では残る
    a = facility('リリース園A')
    call(a, result_status_id=hope)
    call(a)
    call(a, record_type='visit', visit_method='visit')
    assert state(a) == (at(days=2), '見積の確認', hope)
    call(a, result_status_id=release)
    assert state(a) == (None, None, release)
    assert all(i['id'] != a for i in api('/recalls?user_id=all')[1]['items'])
    # 同じ記録で次回架電を入力したときは、その日時を残す
    b = facility('リリース園B')
    call(b, result_status_id=release, next_call_at=at(days=30))
    assert state(b) == (at(days=30), None, release)

    # 一番新しい架電の結果をリリースに直しても消える。古い記録を直しても、同時に次回架電を直したときも、予定は消さない
    c = facility('リリース園C')
    old = call(c, result_status_id=hope, called_at=at(days=-3))
    latest = call(c, result_status_id=hope, called_at=at(days=-1))
    assert api(f'/calls/{old}', {'result_status_id': release}, method='PATCH')[0] == 200
    assert state(c) == (at(days=2), '見積の確認', hope)
    assert api(f'/calls/{latest}', {'result_status_id': release}, method='PATCH')[0] == 200
    assert state(c) == (None, None, release)
    e = facility('リリース園E')
    latest = call(e, result_status_id=hope)
    assert api(f'/calls/{latest}', {'result_status_id': release, 'next_call_at': at(days=10)}, method='PATCH')[0] == 200
    assert state(e) == (at(days=10), '見積の確認', release)


def test_明日の再コールは日本時間の翌日の分だけを数えて絞れる(client):
    sid = client.add_user('明日の営業', 'sales')
    jst = timezone(timedelta(hours=9))
    midnight = datetime.now(jst).replace(hour=0, minute=0, second=0, microsecond=0)
    at = lambda **kw: (midnight + timedelta(**kw)).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    for name, when in (('明日園_今日の終わり', at(hours=23, minutes=59)), ('明日園_0時', at(days=1)),
                       ('明日園_夜', at(days=1, hours=23, minutes=59)), ('明日園_あさって', at(days=2))):
        client.sql('UPDATE telema_companies SET next_call_at = %s WHERE id = %s', (when, make_company(client, name, sid)))
    status, r = client.api(f'/recalls?user_id={sid}&range=tomorrow')
    assert status == 200 and [i['company_name'] for i in r['items']] == ['明日園_0時', '明日園_夜']
    assert r['counts']['tomorrow'] == 2 and r['counts']['today'] == 1 and r['counts']['total'] == 4
