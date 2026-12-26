/*
 * Oracle gateway contract.
 *
 * The transpiled Delphi code talks to Oracle exactly as before (DOA components:
 * TOracleSession, TOracleDataSet, TOracleQuery, TOraclePackage).  Every database
 * round-trip ends up in one of the calls below, so the real backend (Node /
 * Express, to be written) only has to implement these endpoints against the
 * existing Oracle schema and PL/SQL packages — no business logic moves.
 *
 *   POST /api/logon          LogonRequest        -> LogonResult
 *   POST /api/logoff
 *   POST /api/query          QueryRequest        -> QueryResult
 *   POST /api/execute        ExecuteRequest      -> ExecuteResult
 *   POST /api/package        PackageCallRequest  -> PackageCallResult
 *   POST /api/apply-record   ApplyRecordRequest  -> ApplyRecordResult
 *   POST /api/http           HttpRequest         -> HttpResult (TIdHTTP; hosts of SB_HTTP_HOSTS)
 *   POST /api/commit | /api/rollback | /api/savepoint
 *
 * All requests carry the session id returned by logon (header X-SB-Session).
 */

export type OraType = 'string' | 'integer' | 'float' | 'date' | 'boolean' | 'blob' | 'clob' | 'cursor' | 'unknown';

export interface LogonRequest { username: string; password: string; database: string }
export interface LogonResult {
  sessionId: string;
  username: string;
  database: string;
  /** Oracle session id (V$SESSION.SID) used by SmartBank's alerts (MsgToUser_%d). */
  sid: number;
  serverDate: string;
}

export interface ColumnDef { name: string; type: OraType; size?: number; precision?: number; scale?: number }

export interface BindValue { name: string; type?: OraType; value: unknown }

export interface QueryRequest {
  /** Stable id of the component issuing the query: "<Module>/<Unit>/<Form>.<DataSet>". */
  source: string;
  sql: string;
  variables: BindValue[];
  /** Mock mode only: field definitions from the DFM help synthesise realistic rows. */
  fieldHints?: ColumnDef[];
  maxRows?: number;
  /** DOA QueryAllRecords = False: only this many rows first; the rest with fetchRows(cursorId). */
  fetch?: number;
}
export interface QueryResult {
  columns: ColumnDef[];
  /** Row values in column order; dates as ISO strings. ROWID, if selected, is a normal column. */
  rows: unknown[][];
  /** Query with `fetch`: more rows are waiting on the server under this cursor id. */
  cursorId?: string | null;
  more?: boolean;
  /** The API cut the result off at SB_MAX_ROWS: the dataset is incomplete. */
  truncated?: boolean;
}

export interface ExecuteRequest { source: string; sql: string; variables: BindValue[] }
export interface ExecuteResult {
  rowsProcessed: number;
  /** Values of OUT / IN OUT bind variables after execution. */
  variables: Record<string, unknown>;
  /** For SELECT executed through TOracleQuery: fetched rows. */
  columns?: ColumnDef[];
  rows?: unknown[][];
}

export type PackageCallKind = 'procedure' | 'integer' | 'float' | 'string' | 'date' | 'boolean' | 'variant';
export interface PackageCallRequest {
  source: string;
  package: string;
  name: string;
  kind: PackageCallKind;
  /** DOA ParameterMode: 'named' → [name, value, name, value…]; 'positional' → [value…]. */
  mode: 'named' | 'positional';
  /** Parameters; OUT parameters are given as {out: OraType}. */
  params: (unknown | { out: OraType })[];
}
export interface PackageCallResult {
  result: unknown;
  /** OUT parameter values by position (DOA GetParameter(index)). */
  outParams: Record<number, unknown>;
}

export type ApplyAction = 'insert' | 'update' | 'delete' | 'lock' | 'refresh';
export interface ApplyRecordRequest {
  source: string;
  /** The dataset SELECT, from which the server derives the updating table (DOA semantics). */
  sql: string;
  updatingTable?: string;
  action: ApplyAction;
  rowid?: string | null;
  values: Record<string, unknown>;
  oldValues: Record<string, unknown>;
  /** Fields belonging to the updating table (non-calculated, non-lookup). */
  fields: string[];
  /** Database values of fields that code changed in browse state (shown, never posted). */
  original?: Record<string, unknown>;
  /** DOA LockingMode: 'none' = lmNone, otherwise the server refuses to overwrite another user's change. */
  locking?: 'check' | 'none';
}
export interface ApplyRecordResult { rowid?: string | null; values?: Record<string, unknown> }

export interface HttpRequest {
  source: string;
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'HEAD';
  url: string;
  headers: [string, string][];
  /** base64 */
  body: string;
  redirects: boolean;
  timeoutMs: number;
}
export interface HttpResult { status: number; reason: string; headers: [string, string][]; body: string }

export interface OracleApi {
  readonly name: string;
  /** Database aliases offered on the logon screen (real API only). */
  databases?(): Promise<string[]>;
  logon(r: LogonRequest): Promise<LogonResult>;
  /** Rolls back and closes the Oracle connection; `leaving`: the page is being closed. */
  logoff(leaving?: boolean): Promise<void>;
  /** Header of the logged-on session, for the web server's own endpoints (/applog). */
  authHeaders?(): Record<string, string>;
  query(r: QueryRequest): Promise<QueryResult>;
  /** Next rows of a query opened with `fetch` (count 0 = all remaining). */
  fetchRows?(cursorId: string, count: number): Promise<{ rows: unknown[][]; more: boolean }>;
  /** A cursor that is not fetched to the end (dataset closed or refreshed). */
  closeCursor?(cursorId: string): Promise<void>;
  execute(r: ExecuteRequest): Promise<ExecuteResult>;
  callPackage(r: PackageCallRequest): Promise<PackageCallResult>;
  applyRecord(r: ApplyRecordRequest): Promise<ApplyRecordResult>;
  /** HTTP request to another server, made by the API (real API only). */
  http?(r: HttpRequest): Promise<HttpResult>;
  commit(): Promise<void>;
  rollback(): Promise<void>;
  savepoint(name: string): Promise<void>;
  rollbackToSavepoint(name: string): Promise<void>;
}

export class OracleError extends Error {
  constructor(public errorCode: number, message: string) { super(message); }
}
