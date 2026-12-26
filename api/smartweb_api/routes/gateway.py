"""Oracle gateway — the endpoints every SmartWeb module uses (web/src/api/http.ts)."""
from __future__ import annotations

from fastapi.responses import JSONResponse
from fastapi import APIRouter, Depends, Header

from .. import gateway, outbound, registry
from ..config import settings
from ..schemas import (ApplyRecordRequest, ApplyRecordResult, CursorRequest, ErrorBody, ExecuteRequest, ExecuteResult, FetchRequest, FetchResult, HttpRequest, HttpResult,
                       LogonRequest,
                       LogonResult, OkResult, PackageCallRequest, PackageCallResult, QueryRequest, QueryResult,
                       SavepointRequest, SessionResult)
from ..sessions import Session, store

router = APIRouter(prefix='/api', tags=['Gateway'], responses={400: {'model': ErrorBody}, 401: {'model': ErrorBody}})


def current(x_sb_session: str | None = Header(None, description='sessionId returned by /api/logon')) -> Session:
    s = store.get(x_sb_session)
    if not s:
        raise gateway.GatewayError(401, 'Session expired or not logged on', status=401)
    return s


def _check(sql: str, source: str, s: Session):
    try:
        registry.check(sql, source, s.username)
    except PermissionError as e:
        raise gateway.GatewayError(20403, str(e), status=403) from e


@router.post('/logon', response_model=LogonResult, summary='Log on (TOracleSession.LogOn)')
def logon(r: LogonRequest):
    """Opens an Oracle connection with the user's own credentials, like the desktop logon dialog."""
    try:
        s = store.open(r.username, r.password, r.database)
    except KeyError as e:
        raise gateway.GatewayError(12154, f'ORA-12154: TNS:could not resolve the connect identifier {e}') from e
    except Exception as e:  # noqa: BLE001 - driver error
        raise gateway.oracle_error(e) from e
    try:
        info = gateway.session_info(s)
    except Exception as e:  # noqa: BLE001 - do not leave the connection behind
        store.close(s.id)
        raise gateway.oracle_error(e) from e
    return LogonResult(sessionId=s.id, username=s.username, database=s.database, **info)


@router.post('/logoff', response_model=OkResult, summary='Log off (rolls back and closes the connection)')
def logoff(s: Session = Depends(current)):
    store.close(s.id)
    return OkResult()


@router.get('/session', response_model=SessionResult, summary='User of this session')
def session(x_sb_session: str | None = Header(None)):
    """Used by the web server to check who reads or writes the application log. Does not count as activity."""
    s = store.get(x_sb_session, touch=False)
    if not s:
        raise gateway.GatewayError(401, 'Session expired or not logged on', status=401)
    return SessionResult(username=s.username, database=s.database)


@router.post('/http', response_model=HttpResult, summary='HTTP request of a form (TIdHTTP), to the hosts of SB_HTTP_HOSTS')
def http(r: HttpRequest, s: Session = Depends(current)):
    return outbound.request(r.method, r.url, r.headers, r.body, r.redirects, (r.timeoutMs or 30000) / 1000)


@router.post('/query', response_model=QueryResult, summary='Open a dataset (TOracleDataSet.Open)')
def query(r: QueryRequest, s: Session = Depends(current)):
    _check(r.sql, r.source, s)
    # returned as is: response validation of a list of hundreds of thousands of rows costs seconds and memory
    res = gateway.query(s, r.sql, [v.model_dump() for v in r.variables], r.maxRows, r.fetch, r.source)
    res.setdefault('cursorId', None)
    res.setdefault('more', False)
    res.setdefault('truncated', False)
    return JSONResponse(res)


@router.post('/fetch', response_model=FetchResult, summary='Fetch more rows of an open dataset (QueryAllRecords = False)')
def fetch(r: FetchRequest, s: Session = Depends(current)):
    return gateway.fetch_rows(s, r.cursorId, r.count)


@router.post('/close-cursor', response_model=OkResult, summary='Close a dataset cursor that was not fetched to the end')
def close_cursor(r: CursorRequest, s: Session = Depends(current)):
    gateway.close_cursor(s, r.cursorId)
    return OkResult()


@router.post('/execute', response_model=ExecuteResult, summary='Execute SQL / PL/SQL (TOracleQuery.Execute)')
def execute(r: ExecuteRequest, s: Session = Depends(current)):
    _check(r.sql, r.source, s)
    return gateway.execute(s, r.sql, [v.model_dump() for v in r.variables], r.source)


@router.post('/package', response_model=PackageCallResult, summary='Call a package routine (TOraclePackage.Call…)')
def package(r: PackageCallRequest, s: Session = Depends(current)):
    try:
        registry.check_routine(r.package, r.name, r.source, s.username)
    except PermissionError as e:
        raise gateway.GatewayError(20403, str(e), status=403) from e
    return gateway.call_package(s, r.package, r.name, r.kind, r.mode, r.params)


@router.post('/apply-record', response_model=ApplyRecordResult, summary='Post / delete a dataset record (DOA DML by ROWID)')
def apply_record(r: ApplyRecordRequest, s: Session = Depends(current)):
    _check(r.sql, r.source, s)
    if settings.allowlist == 'enforce' and r.updatingTable and not registry.names_table(r.sql, r.updatingTable):
        raise gateway.GatewayError(20403, f'{r.updatingTable} is not a table of the dataset {r.source}', status=403)
    return gateway.apply_record(s, r.model_dump())


@router.post('/commit', response_model=OkResult, summary='Session.Commit')
def commit(s: Session = Depends(current)):
    gateway.transaction(s, 'commit')
    return OkResult()


@router.post('/rollback', response_model=OkResult, summary='Session.Rollback / RollbackToSavepoint')
def rollback(r: SavepointRequest | None = None, s: Session = Depends(current)):
    gateway.transaction(s, 'rollback', r.savepoint if r else None)
    return OkResult()


@router.post('/savepoint', response_model=OkResult, summary='Session.Savepoint')
def savepoint(r: SavepointRequest, s: Session = Depends(current)):
    gateway.transaction(s, 'savepoint', r.name)
    return OkResult()


@router.get('/databases', response_model=list[str], summary='Database aliases for the logon screen')
def databases():
    """The aliases of SB_DATABASES (default first) — what TOracleLogon offered as databases."""
    d = list(settings.databases)
    if settings.default_database in d:
        d.remove(settings.default_database)
        d.insert(0, settings.default_database)
    return d


@router.get('/health', tags=['Service'], summary='Liveness and configuration summary')
def health():
    return {'status': 'ok', 'sessions': store.count(), 'databases': list(settings.databases),
            'allowlist': settings.allowlist, 'modules': len(registry.index())}
