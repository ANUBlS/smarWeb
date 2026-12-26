"""Request/response models — the same contract as web/src/api/types.ts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

OraType = Literal['string', 'integer', 'float', 'date', 'boolean', 'blob', 'clob', 'cursor', 'unknown']


class ErrorBody(BaseModel):
    errorCode: int = Field(description='ORA error number (EOracleError.ErrorCode), 401 for an unknown session')
    message: str = Field(examples=['ORA-01403: no data found'])


class LogonRequest(BaseModel):
    username: str = Field(examples=['SABUHI'])
    password: str
    database: str = Field('', description='Alias from SB_DATABASES (TOracleSession.LogonDatabase)', examples=['PDBNBC'])


class LogonResult(BaseModel):
    sessionId: str = Field(description='Send it back in the X-SB-Session header')
    username: str
    database: str
    sid: int = Field(description='V$SESSION.SID of the Oracle session')
    serverDate: str = Field(examples=['2026-10-29T12:00:00'])


class SessionResult(BaseModel):
    username: str
    database: str


class HttpRequest(BaseModel):
    source: str = ''
    method: Literal['GET', 'POST', 'PUT', 'DELETE', 'HEAD'] = 'GET'
    url: str = Field(max_length=8000, examples=['https://www.cbar.az/bankinfonew/banks.xml'])
    headers: list[tuple[str, str]] = Field(default_factory=list, max_length=100)
    body: str = Field('', description='Request body, base64')
    redirects: bool = False
    timeoutMs: int = Field(30000, ge=0)


class HttpResult(BaseModel):
    status: int = Field(description='Status of the other server; 4xx and 5xx are returned here too')
    reason: str
    headers: list[tuple[str, str]]
    body: str = Field(description='Response body, base64')


class ColumnDef(BaseModel):
    name: str
    type: OraType
    size: int | None = None
    precision: int | None = None
    scale: int | None = None


class BindValue(BaseModel):
    name: str = Field(examples=['ACCID'])
    type: OraType | None = Field(None, description='DOA variable type; dates are ISO strings')
    value: Any = None


class QueryRequest(BaseModel):
    source: str = Field('', description='Issuing component, "<Form class>.<Dataset>"', examples=['TAccountMainForm.AccountsData'])
    sql: str = Field(examples=['select * from avalute where valute = :VAL'])
    variables: list[BindValue] = []
    maxRows: int | None = None
    fetch: int | None = Field(None, description='DOA QueryAllRecords = False: return only this many rows first; '
                              'the rest is read with /api/fetch (cursorId)')
    fieldHints: list[ColumnDef] | None = Field(None, description='Ignored by the server (mock mode only)')


class QueryResult(BaseModel):
    columns: list[ColumnDef]
    rows: list[list[Any]]
    cursorId: str | None = Field(None, description='set when more rows are waiting (query with fetch)')
    more: bool = False
    truncated: bool = Field(False, description='the result was cut off at SB_MAX_ROWS')


class FetchRequest(BaseModel):
    cursorId: str
    count: int = Field(0, description='rows to read; 0 = all remaining')


class FetchResult(BaseModel):
    rows: list[list[Any]]
    more: bool = False


class CursorRequest(BaseModel):
    cursorId: str


class ExecuteRequest(BaseModel):
    source: str = ''
    sql: str = Field(examples=["begin DBMS_SESSION.SET_CONTEXT('CLIENTCONTEXT', 'user_company', :COMP_ID); end;"])
    variables: list[BindValue] = []


class ExecuteResult(BaseModel):
    rowsProcessed: int
    variables: dict[str, Any] = Field(description='Values of all bind variables after execution (IN OUT)')
    columns: list[ColumnDef] | None = None
    rows: list[list[Any]] | None = None


class PackageCallRequest(BaseModel):
    source: str = ''
    package: str = Field(examples=['SBOP'], description="Package name; '' calls a schema-level procedure/function (DOA TOraclePackage without PackageName)")
    name: str = Field(examples=['GetCurrentDate'])
    kind: Literal['procedure', 'integer', 'float', 'string', 'date', 'boolean', 'variant'] = 'procedure'
    mode: Literal['named', 'positional'] = Field('positional', description="DOA ParameterMode; named: [name, value, name, value …]")
    params: list[Any] = Field([], description='Values; an OUT parameter is given as {"out": "<type>"}')


class PackageCallResult(BaseModel):
    result: Any = None
    outParams: dict[int, Any] = Field({}, description='Parameter values after the call, by position (GetParameter)')


class ApplyRecordRequest(BaseModel):
    source: str = ''
    sql: str = Field(description='The dataset SELECT; the updating table is its first FROM table (DOA)')
    updatingTable: str | None = None
    action: Literal['insert', 'update', 'delete', 'lock', 'refresh']
    rowid: str | None = None
    values: dict[str, Any] = {}
    oldValues: dict[str, Any] = {}
    fields: list[str] = []
    original: dict[str, Any] = Field({}, description='Database values of fields the client changed in browse state '
                                     '(they replace oldValues in the changed-by-another-user check)')
    locking: Literal['check', 'none'] = Field('check', description="DOA LockingMode; 'none' = lmNone: no lock and no check")


class ApplyRecordResult(BaseModel):
    rowid: str | None = None
    values: dict[str, Any] | None = None


class SavepointRequest(BaseModel):
    name: str | None = None
    savepoint: str | None = Field(None, description='/rollback only: roll back to this savepoint')


class OkResult(BaseModel):
    ok: bool = True
