"""Concurrent edits, session clean-up and the statement allow-list."""
import threading

import pytest

from smartweb_api import gateway, registry
from smartweb_api.config import settings
from smartweb_api.sessions import store

COLS = [('ID', 'NUMBER', 10, 0), ('NAME', 'VARCHAR2'), ('AMOUNT', 'NUMBER', 14, 2)]


def update(client, session, sql='select a.rowid, a.* from T a', **kw):
    return client.post('/api/apply-record', headers=session, json={
        'sql': sql, 'action': 'update', 'rowid': 'AAA', 'values': {'ID': 1, 'NAME': 'x', 'AMOUNT': 120},
        'oldValues': {'ID': 1, 'NAME': 'x', 'AMOUNT': 100}, 'fields': ['ID', 'NAME', 'AMOUNT'], **kw})


@pytest.fixture
def table(conn):
    def setup(amount):
        conn.on(r'select \* from T where 1 = 0', columns=COLS)
        conn.on(r'^update T', rowcount=1)
        conn.on(r'for update nowait', columns=[('ROWID', 'ROWID'), ('AMOUNT', 'NUMBER')],
                rows=[] if amount is None else [('AAA', amount)])
    return setup


def test_update_locks_and_saves_unchanged_record(client, conn, session, table):
    table(100)
    assert update(client, session).status_code == 200
    kinds = [s.split()[0] for s, _ in conn.log if 'for update' in s or s.startswith('update')]
    assert kinds == ['select', 'update']


def test_update_refuses_record_changed_by_another_user(client, conn, session, table):
    table(500)
    r = update(client, session)
    assert r.status_code == 400 and 'AMOUNT' in r.json()['message'] and not conn.statements('^update T')


def test_update_refuses_deleted_record(client, conn, session, table):
    table(None)
    r = update(client, session)
    assert r.status_code == 400 and r.json()['message'] == gateway.RECORD_DELETED


def test_locked_record_reports_ora_54(client, conn, session, table):
    table(100)
    conn.on(r'for update nowait', error=(54, 'ORA-00054: resource busy'))
    r = update(client, session)
    assert r.status_code == 400 and r.json()['errorCode'] == 54


def test_view_that_cannot_be_locked_is_still_compared(client, conn, session, table):
    table(100)
    conn.on(r'^select rowid, AMOUNT from T where rowid = :rid$', columns=[('ROWID', 'ROWID'), ('AMOUNT', 'NUMBER')], rows=[('AAA', 7)])
    conn.on(r'for update nowait', error=(2014, 'ORA-02014: cannot select FOR UPDATE'))
    assert 'AMOUNT' in update(client, session).json()['message']


def test_locking_none_and_values_set_in_browse_state(client, conn, session, table):
    table(500)
    assert update(client, session, locking='none').status_code == 200
    assert update(client, session, original={'AMOUNT': 500}).status_code == 200


def test_computed_column_is_not_compared(client, conn, session, table):
    table(500)
    conn.on(r'for update nowait', columns=[('ROWID', 'ROWID')], rows=[('AAA',)])
    assert update(client, session, sql='select a.rowid, a.id, a.name, round(a.amount) amount from T a').status_code == 200


@pytest.mark.parametrize('sql,expect', [
    ('select a.rowid, a.* from t a', set()), ('select id, name as name from t', set()),
    ("select nvl(name, 'a,b from') name, (select x from y) z, id from t", {'NAME', 'Z'}), ('begin p; end;', None)])
def test_derived_columns(sql, expect):
    assert gateway._derived_columns(sql) == expect


@pytest.mark.parametrize('db,seen,t,same', [
    (1, 1.0, 'float', True), (0.1 + 0.2, 0.3, 'float', True), (1, 2, 'integer', False), (None, '', 'string', True), ('a ', 'a', 'string', True),
    ('2026-10-29T00:00:00', '29.10.2026', 'date', True), ('2026-10-29T00:00:00', '2026-10-30T00:00:00', 'date', False), (None, 0, 'float', False)])
def test_same(db, seen, t, same):
    assert gateway._same(db, seen, t) is same


def test_delete_of_missing_record(client, conn, session, table):
    table(None)
    r = client.post('/api/apply-record', headers=session, json={'sql': 'select rowid, t.* from T t', 'action': 'delete', 'rowid': 'AAA'})
    assert r.status_code == 400 and not conn.statements('^delete')


# ------------------------------------------------------------------ sessions

def test_sweep_closes_idle_but_not_busy_sessions(conn, session):
    s = store.get(session['X-SB-Session'])
    s.last_used -= 10 ** 6
    held, done = threading.Event(), threading.Event()

    def busy():
        with s.lock:
            held.set()
            done.wait(5)
    t = threading.Thread(target=busy)
    t.start()
    held.wait(5)
    store.sweep()
    assert not conn.closed
    done.set()
    t.join()
    s.last_used -= 10 ** 6
    store.sweep()
    assert conn.closed and conn.rollbacks == 1


def test_service_sweeps_without_requests_and_closes_all_on_stop(conn, monkeypatch):
    from fastapi.testclient import TestClient
    from smartweb_api import main
    monkeypatch.setattr(main, 'SWEEP_SECONDS', 0.05)
    with TestClient(main.create_app()) as c:
        sid = c.post('/api/logon', json={'username': 'a', 'password': 'x'}).json()['sessionId']
        store.get(sid).last_used -= 10 ** 6
        for _ in range(100):
            if conn.closed:
                break
            threading.Event().wait(0.02)
        assert conn.closed
        conn.closed = False
        c.post('/api/logon', json={'username': 'a', 'password': 'x'})
    assert conn.closed


def test_failed_session_info_does_not_leave_a_session(client, conn):
    n = store.count()
    conn.on('sys_context', error=(1017, 'ORA-01017: x'))
    assert client.post('/api/logon', json={'username': 'a', 'password': 'x'}).status_code == 400
    assert store.count() == n and conn.closed


def test_session_endpoint(client, session):
    assert client.get('/api/session', headers=session).json() == {'username': 'SABUHI', 'database': 'PDBNBC'}
    assert client.get('/api/session').status_code == 401


# ------------------------------------------------------------------ allow-list

@pytest.fixture
def enforce(monkeypatch):
    monkeypatch.setattr(settings, 'allowlist', 'enforce')
    known = frozenset(['SELECT A.ROWID, A.* FROM SOME_LONG_TABLE A', 'SELECT A.ROWID, A.* FROM SOME_LONG_TABLE A WHERE'])
    monkeypatch.setattr(registry, '_known', lambda: (known, {}))


BASE = 'select a.rowid, a.* from some_long_table a'


@pytest.mark.parametrize('tail,ok', [
    ('', True), (" where a.name = 'union select'", True), (' order by a.id desc', True), (' where a.id in (1, 2) and (a.x = 1)', True),
    (' where upper(a.name) like :N', True), (' union all select * from secret', False), (', secret s', False), ('2', False),
    (' where exists (select 1 from secret)', False), (' where a.id = 1) or (1 = 1', False), ('; drop table x', False), (' where 1=1 -- x', False)])
def test_enforce_accepts_only_filters_and_sorting(client, session, enforce, tail, ok):
    r = client.post('/api/query', headers=session, json={'sql': BASE + tail})
    assert (r.status_code == 200) is ok, r.text


def test_enforce_covers_packages_and_record_posts(client, conn, session, enforce):
    bad = client.post('/api/package', headers=session, json={'package': 'ANY_PKG', 'name': 'DROP_IT'})
    assert bad.status_code == 403 and not conn.statements('DROP_IT')
    assert client.post('/api/package', headers=session, json={'package': 'sb_custinfo', 'name': 'ADD_CUSTINFO'}).status_code == 200
    rec = {'action': 'delete', 'rowid': 'AAA', 'locking': 'none'}
    assert client.post('/api/apply-record', headers=session, json={'sql': 'select * from secret', **rec}).status_code == 403
    assert client.post('/api/apply-record', headers=session, json={'sql': BASE, 'updatingTable': 'SECRET', **rec}).status_code == 403
