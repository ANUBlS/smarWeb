"""The database operations behind the gateway endpoints, with Direct Oracle Access (DOA) semantics:

  query          TOracleDataSet.Open / Refresh                 — SELECT with bind variables
  execute        TOracleQuery.Execute / ExecSQL, PL/SQL blocks  — DML or blocks; variables are IN OUT
  call_package   TOraclePackage.CallProcedure / Call*Function   — positional or named (ParameterMode)
  apply_record   dataset Post / Delete                          — DML on the updating table by ROWID

Nothing here contains business logic: the statements come from the transpiled Delphi code and all
rules stay in the existing PL/SQL packages.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from datetime import datetime
from typing import Any

import oracledb

from . import convert
from .config import settings
from .sessions import Session

IDENT = re.compile(r'^[A-Za-z][\w$#]*(\.[A-Za-z][\w$#]*){0,2}$')


class GatewayError(Exception):
    """An error reported to the client as {errorCode, message} (EOracleError on the Delphi side)."""

    def __init__(self, code: int, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def oracle_error(e: Exception, s: Session | None = None, sql: str | None = None, table: str | None = None) -> GatewayError:
    err = e.args[0] if e.args else None
    code = getattr(err, 'code', 0) or 0
    msg = str(getattr(err, 'message', None) or str(e)).strip()
    # ORA-00942 does not say which table or view: find it and name it (code and text stay as Oracle's)
    if 'ORA-00942' in msg and s is not None:
        try:
            missing = table and _missing_names(s, [table]) or (sql and missing_object(s, sql, getattr(err, 'offset', 0) or 0, msg))
        except Exception:  # noqa: BLE001 - the explanation must never hide the original error
            missing = None
        if missing:
            names = ', '.join(missing)
            note = f'Tapılmayan cədvəl/görünüş (və ya ona icazə yoxdur): {names}'
            head, sep, helpline = msg.partition('\nHelp:')
            msg = f'{head}\n{note}{sep}{helpline}'
    return GatewayError(int(code), msg)


# --------------------------------------------------------------------------- ORA-00942: which object

_NAME = r'(?:"[^"]+"|[A-Za-z][\w$#]*)(?:\s*\.\s*(?:"[^"]+"|[A-Za-z][\w$#]*))?(?:@[\w$#.]+)?'
_OBJ_AFTER = re.compile(r'\b(?:from|join|into|update|table|using)\s+(' + _NAME + r')', re.I)
_FROM_LIST = re.compile(r'\bfrom\s+(.*?)(?=\bwhere\b|\bgroup\b|\border\b|\bconnect\b|\bstart\b|\bunion\b|\bminus\b|'
                        r'\bintersect\b|\bhaving\b|\bfor\b|\)|;|$)', re.I | re.S)
_NOT_OBJECTS = {'DUAL', 'SELECT', 'TABLE', 'THE', 'LATERAL', 'ONLY'}


def _strip_literals(sql: str) -> str:
    """Comments and string literals blanked (same length, so offsets keep pointing at the same text)."""
    sql = re.sub(r'--[^\n]*', lambda m: ' ' * len(m.group(0)), sql)
    sql = re.sub(r'/\*.*?\*/', lambda m: ' ' * len(m.group(0)), sql, flags=re.S)
    return re.sub(r"'(?:[^']|'')*'", lambda m: "'" + ' ' * (len(m.group(0)) - 2) + "'", sql)


def _candidates(sql: str) -> list[str]:
    text = _strip_literals(sql)
    names: list[str] = []
    for m in _OBJ_AFTER.finditer(text):
        names.append(m.group(1))
    # comma lists: from a, b x, c
    for m in _FROM_LIST.finditer(text):
        for part in m.group(1).split(','):
            mm = re.match(r'\s*(' + _NAME + r')', part)
            if mm and not part.strip().startswith('('):
                names.append(mm.group(1))
    out, seen = [], set()
    for n in names:
        key = re.sub(r'\s+', '', n).upper()
        if key.split('.')[-1].strip('"') in _NOT_OBJECTS or key in seen:
            continue
        seen.add(key)
        out.append(re.sub(r'\s+', '', n))
    return out


def _missing_names(s: Session, names: list[str]) -> list[str]:
    """The names Oracle cannot resolve for this user (parsed, never executed; same rules as the statement)."""
    out = []
    for n in names:
        if not re.fullmatch(_NAME, n):
            continue
        cur = s.conn.cursor()
        try:
            cur.parse(f'select * from {n} where 1 = 0')
        except oracledb.DatabaseError as e:
            ge = oracle_error(e)
            if ge.code in (942, 4043) or 'ORA-00942' in ge.message:
                out.append(n.upper() if '"' not in n else n)
        finally:
            cur.close()
    return out


def missing_object(s: Session, sql: str, offset: int, msg: str) -> list[str]:
    """The table / view an ORA-00942 is about: at Oracle's error offset (SQL) or line/column (PL/SQL, ORA-06550),
    checked by parsing; otherwise every table or view the statement names is checked."""
    text = _strip_literals(sql)
    at = None
    m = re.search(r'ORA-06550: line (\d+), column (\d+):[^\n]*\n?[^\n]*ORA-00942', msg)
    if m:
        lines = text.split('\n')
        ln, col = int(m.group(1)), int(m.group(2))
        if 1 <= ln <= len(lines):
            at = sum(len(x) + 1 for x in lines[:ln - 1]) + max(0, col - 1)
    elif offset:
        at = offset
    if at is not None and 0 <= at < len(text):
        mm = re.compile(_NAME).match(text, at) or re.compile(_NAME).match(text, max(0, at - 1))
        if mm:
            hit = _missing_names(s, [re.sub(r'\s+', '', mm.group(0))])
            if hit:
                return hit
    hit = _missing_names(s, _candidates(sql)) if sql else []
    return hit or _missing_in_source(s, msg)


def _missing_in_source(s: Session, msg: str) -> list[str]:
    """ORA-00942 raised inside a package / procedure / trigger (ORA-06512: at "OWNER.NAME", line N): the names
    on that source line (and the few before it — a statement spans lines) are checked."""
    for m in re.finditer(r'ORA-06512: at "([\w$#]+)\.([\w$#]+)", line (\d+)', msg):
        owner, name, line = m.group(1), m.group(2), int(m.group(3))
        cur = s.conn.cursor()
        try:
            cur.execute("""select text from all_source where owner = :o and name = :n
                             and type in ('PACKAGE BODY', 'PROCEDURE', 'FUNCTION', 'TRIGGER', 'TYPE BODY')
                             and line between :a and :b order by type, line""", o=owner, n=name, a=max(1, line - 6), b=line + 2)
            src = ''.join(r[0] or '' for r in cur.fetchall())
        except oracledb.DatabaseError:
            src = ''
        finally:
            cur.close()
        if src:
            hit = _missing_names(s, _candidates(src))
            if hit:
                return hit
    return []


def _check_ident(name: str, what: str) -> str:
    if not name or not IDENT.match(name):
        raise GatewayError(20000, f'Invalid {what} name: {name!r}')
    return name


# --------------------------------------------------------------------------- binds

def _bind_names(cur, sql: str) -> list[str]:
    cur.prepare(sql)
    return [n.upper() for n in cur.bindnames()]


def _bind_map(variables: list[dict]) -> dict[str, dict]:
    return {str(v['name']).lstrip(':').upper(): v for v in variables or []}


def _rows(cur, limit: int | None = None) -> list[list]:
    return _rows_t(cur, limit)[0]


def _rows_t(cur, limit: int | None = None) -> tuple[list[list], bool]:
    """All rows up to `limit` / SB_MAX_ROWS, and whether more were left (the result is cut off)."""
    cap = min(limit or settings.max_rows, settings.max_rows)
    out = []
    while True:
        batch = cur.fetchmany(1000)
        if not batch:
            return out, False
        out.extend([convert.to_json(x) for x in r] for r in batch)
        if len(out) > cap:
            return out[:cap], True
        if len(out) == cap:
            return out, bool(cur.fetchmany(1))


# --------------------------------------------------------------------------- partitions

# `FROM ACCOUNT PARTITION (ACTIVACC)` (DebitAccData, CreditAccData, …) works only where ACCOUNT is the partitioned
# table. Where the login user's ACCOUNT is a view, Oracle answers ORA-14109; the partition is then replaced by its
# definition (SQL_credit/all_smart_t.sql). NULL partition keys belong to the MAXVALUE partition.
PARTITIONS = {
    ('ACCOUNT', 'ACTIVACC'): "close_dat is null or close_dat >= date '2100-01-01'",
    ('ACCOUNT', 'CLOSEACC'): "close_dat < date '2100-01-01'",
    ('OUT_ACCOUNT', 'ACTIVACC'): "close_dat is null or close_dat >= date '2100-01-01'",
    ('OUT_ACCOUNT', 'CLOSEACC'): "close_dat < date '2100-01-01'",
    ('OPERKURS', 'ARCHIVALDAY'): 'shifr < 1',
    ('OPERKURS', 'RESERVE'): 'shifr >= 1 and shifr < 2',
    ('OPERKURS', 'YESTERDAY'): 'shifr >= 2 and shifr < 3',
    ('OPERKURS', 'TODAY'): 'shifr >= 3 and shifr < 4',
}
_NOT_ALIAS = ('where|order|group|having|union|minus|intersect|connect|start|for|join|inner|left|right|full|cross|'
              'natural|on|using|fetch|offset|model|pivot|unpivot|partition|sample|as')
_PARTITION = re.compile(
    r'(?<![\w$#."])("?[A-Za-z][\w$#]*"?(?:\."?[A-Za-z][\w$#]*"?)?)\s+partition\s*\(\s*"?([A-Za-z][\w$#]*)"?\s*\)'
    rf'(\s+(?!(?:{_NOT_ALIAS})\b)[A-Za-z][\w$#]*)?', re.I)


def rewrite_partitions(sql: str) -> str | None:
    """The statement with partition-extended names replaced by filtered inline views; None when a partition is unknown."""
    unknown = False

    def rep(m: re.Match) -> str:
        nonlocal unknown
        table = m.group(1).replace('"', '')
        base = table.split('.')[-1].upper()
        cond = PARTITIONS.get((base, m.group(2).upper()))
        if cond is None:
            unknown = True
            return m.group(0)
        alias = (m.group(3) or '').strip() or base
        return f'(select * from {table} where {cond}) {alias}'

    out = _PARTITION.sub(rep, sql)
    return None if unknown else out


def _with_partitions(s: Session, sql: str, run):
    if s.no_partitions:
        sql = rewrite_partitions(sql) or sql
        return run(sql)
    try:
        return run(sql)
    except oracledb.DatabaseError as e:
        if oracle_error(e).code != 14109:
            raise
        fixed = rewrite_partitions(sql)
        if not fixed or fixed == sql:
            raise
        s.no_partitions = True
        return run(fixed)


# --------------------------------------------------------------------------- slow statements

_slow_lock = threading.Lock()


def _log_slow(s: Session, kind: str, source: str, sql: str, started: float, rows: int | None, error: str = '') -> None:
    ms = int((time.monotonic() - started) * 1000)
    if not settings.slow_ms or ms < settings.slow_ms:
        return
    try:
        settings.slow_file.parent.mkdir(parents=True, exist_ok=True)
        line = '\t'.join([datetime.now().isoformat(timespec='seconds'), s.username, kind, source or '-', f'{ms} ms',
                          f'{rows} rows' if rows is not None else '-', error[:200], ' '.join(sql.split())[:1000]])
        with _slow_lock, settings.slow_file.open('a', encoding='utf-8') as fh:
            fh.write(line + '\n')
    except OSError:
        pass


def _log_truncated(s: Session, source: str, sql: str, rows: int) -> None:
    """Always written (slow-sql.log): a result cut off at SB_MAX_ROWS makes the module see incomplete data."""
    try:
        settings.slow_file.parent.mkdir(parents=True, exist_ok=True)
        line = '\t'.join([datetime.now().isoformat(timespec='seconds'), s.username, 'TRUNCATED', source or '-',
                          f'{rows} rows (SB_MAX_ROWS)', ' '.join(sql.split())[:1000]])
        with _slow_lock, settings.slow_file.open('a', encoding='utf-8') as fh:
            fh.write(line + '\n')
    except OSError:
        pass


# --------------------------------------------------------------------------- query / execute

MAX_CURSORS = 30


def _page(s: Session, cur, cols: list, max_rows: int | None, fetch: int | None) -> dict:
    """All rows, or with `fetch` (DOA QueryAllRecords = False) the first rows; the cursor stays open for /api/fetch."""
    if not fetch:
        rows, cut = _rows_t(cur, max_rows)
        res = {'columns': cols, 'rows': rows}
        if cut and not max_rows:
            # a dataset the Delphi code reads completely (lookup lists …) is incomplete: SB_MAX_ROWS is too small
            res['truncated'] = True
        return res
    fetch = max(1, min(fetch, settings.max_rows))
    rows = [[convert.to_json(x) for x in r] for r in cur.fetchmany(fetch + 1)]
    if len(rows) <= fetch:
        cur.close()
        return {'columns': cols, 'rows': rows}
    pending = [rows.pop()]
    while len(s.cursors) >= MAX_CURSORS:  # a client that never fetched to the end or closed
        close_cursor(s, next(iter(s.cursors)))
    cid = secrets.token_urlsafe(12)
    s.cursors[cid] = {'cur': cur, 'pending': pending, 'sent': len(rows)}
    return {'columns': cols, 'rows': rows, 'cursorId': cid, 'more': True}


def query(s: Session, sql: str, variables: list[dict], max_rows: int | None = None, fetch: int | None = None,
          source: str = '') -> dict:
    with s.lock:
        started, res, err = time.monotonic(), None, ''
        try:
            res = _with_partitions(s, sql, lambda q: _query(s, q, variables, max_rows, fetch))
            return res
        except oracledb.DatabaseError as e:
            ge = oracle_error(e, s, sql)
            err = ge.message
            raise ge from e
        finally:
            if res and res.get('truncated'):
                _log_truncated(s, source, sql, len(res['rows']))
            _log_slow(s, 'query', source, sql, started, len(res['rows']) if res else None, err)


def _query(s: Session, sql: str, variables: list[dict], max_rows: int | None, fetch: int | None) -> dict:
    cur = s.conn.cursor()
    cur.arraysize = max(500, (fetch or 0) + 1)
    names = _bind_names(cur, sql)
    given = _bind_map(variables)
    cursors = [n for n in names if (given.get(n) or {}).get('type') == 'cursor']
    if cursors:
        # DOA dataset over a PL/SQL block returning a REF CURSOR:
        #   begin pkg_report.get_customers(p_result => :p_result); end;
        binds: dict[str, Any] = {}
        for n in names:
            if n in cursors:
                binds[n] = cur.var(oracledb.DB_TYPE_CURSOR)
            else:
                binds[n] = convert.to_db(given[n].get('value'), given[n].get('type')) if n in given else None
        cur.execute(None, binds)
        rc = binds[cursors[0]].getvalue()
        if rc is None or rc.description is None:  # the routine did not open the cursor
            return {'columns': [], 'rows': []}
        rc.arraysize = max(500, (fetch or 0) + 1)
        return _page(s, rc, convert.columns_of(rc.description), max_rows, fetch)
    binds = {n: convert.to_db(given[n].get('value'), given[n].get('type')) if n in given else None for n in names}
    cur.execute(None, binds)
    return _page(s, cur, convert.columns_of(cur.description), max_rows, fetch)


def fetch_rows(s: Session, cursor_id: str, count: int) -> dict:
    """Next rows of a dataset opened with `fetch` (scrolling the grid, Next past the last fetched record, Last, Locate).
    count <= 0: all remaining rows (up to SB_MAX_ROWS in total)."""
    with s.lock:
        c = s.cursors.get(cursor_id)
        if not c:
            return {'rows': [], 'more': False}
        room = settings.max_rows - c['sent']
        limit = room if count <= 0 else min(count, room)
        rows, c['pending'] = c['pending'], []
        try:
            while len(rows) < limit + 1:
                batch = c['cur'].fetchmany(min(1000, limit + 1 - len(rows)))
                if not batch:
                    break
                rows.extend([convert.to_json(x) for x in r] for r in batch)
        except oracledb.DatabaseError as e:
            close_cursor(s, cursor_id)
            raise oracle_error(e) from e
        more = len(rows) > limit
        if more:
            c['pending'] = rows[limit:]
            rows = rows[:limit]
        c['sent'] += len(rows)
        if not more or c['sent'] >= settings.max_rows:
            close_cursor(s, cursor_id)
            more = False
        return {'rows': rows, 'more': more}


def close_cursor(s: Session, cursor_id: str) -> None:
    with s.lock:
        c = s.cursors.pop(cursor_id, None)
        if c:
            try:
                c['cur'].close()
            except Exception:  # noqa: BLE001 - connection may be gone
                pass


def execute(s: Session, sql: str, variables: list[dict], source: str = '') -> dict:
    """DOA TOracleQuery: every declared variable is IN OUT; their values come back after execution."""
    with s.lock:
        started, err = time.monotonic(), ''
        try:
            return _with_partitions(s, sql, lambda q: _execute(s, q, variables))
        except oracledb.DatabaseError as e:
            ge = oracle_error(e, s, sql)
            err = ge.message
            raise ge from e
        finally:
            _log_slow(s, 'execute', source, sql, started, None, err)


def _execute(s: Session, sql: str, variables: list[dict]) -> dict:
    cur = s.conn.cursor()
    names = _bind_names(cur, sql)
    given = _bind_map(variables)
    binds: dict[str, Any] = {}
    for n in names:
        v = given.get(n, {})
        t = v.get('type') or _guess_type(v.get('value'))
        var = cur.var(convert.DB_TYPE_OF.get(t, oracledb.DB_TYPE_VARCHAR),
                      size=32767 if t in ('string', None) else 0)
        if t != 'cursor':
            var.setvalue(0, convert.to_db(v.get('value'), t))
        binds[n] = var
    cur.execute(None, binds)
    res: dict[str, Any] = {'rowsProcessed': cur.rowcount if cur.rowcount is not None else 0,
                           'variables': {n: convert.to_json(b.getvalue()) for n, b in binds.items()}}
    if cur.description:
        res['columns'] = convert.columns_of(cur.description)
        res['rows'] = _rows(cur)
        res['rowsProcessed'] = len(res['rows'])
    return res


def _guess_type(v: Any) -> str:
    if isinstance(v, bool):
        return 'boolean'
    if isinstance(v, int):
        return 'integer'
    if isinstance(v, float):
        return 'float'
    return 'string'


def transaction(s: Session, op: str, savepoint: str | None = None) -> None:
    with s.lock:
        try:
            if op == 'commit':
                s.conn.commit()
            elif op == 'rollback' and savepoint:
                s.conn.cursor().execute(f'rollback to savepoint {_check_ident(savepoint, "savepoint")}')
            elif op == 'rollback':
                s.conn.rollback()
            elif op == 'savepoint':
                s.conn.cursor().execute(f'savepoint {_check_ident(savepoint or "", "savepoint")}')
        except oracledb.DatabaseError as e:
            raise oracle_error(e) from e


# --------------------------------------------------------------------------- packages

def _arguments(s: Session, package: str, name: str) -> list[list[dict]]:
    """ALL_ARGUMENTS of package.name, grouped by overload (position 0 = function result)."""
    key = f'{package}.{name}'.upper()
    if key in s.arguments:
        return s.arguments[key]
    if not package:
        return _standalone_arguments(s, name, key)
    parts = package.upper().split('.')
    owner, pkg = (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])
    cur = s.conn.cursor()
    try:
        cur.execute(
            """select nvl(overload, '0'), position, argument_name, data_type, in_out
                 from all_arguments
                where package_name = :pkg and object_name = :obj and data_level = 0
                  and owner = nvl(:own, (select table_owner from all_synonyms
                                          where synonym_name = :pkg and owner in (user, 'PUBLIC') and rownum = 1))
                order by 1, 2""",
            pkg=pkg, obj=name.upper(), own=owner)
        rows = cur.fetchall()
        if not rows and owner is None:
            cur.execute(
                """select nvl(overload, '0'), position, argument_name, data_type, in_out
                     from user_arguments where package_name = :pkg and object_name = :obj and data_level = 0
                    order by 1, 2""", pkg=pkg, obj=name.upper())
            rows = cur.fetchall()
    except oracledb.DatabaseError:
        rows = []
    groups: dict[str, list[dict]] = {}
    for ov, pos, arg, dtype, io in rows:
        groups.setdefault(ov, []).append({'position': pos, 'name': (arg or '').upper(), 'type': dtype, 'inout': io})
    s.arguments[key] = list(groups.values())
    return s.arguments[key]


def _standalone_arguments(s: Session, name: str, key: str) -> list[list[dict]]:
    """Arguments of a schema-level procedure/function (TOraclePackage without PackageName)."""
    parts = name.upper().split('.')
    owner, obj = (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])
    cur = s.conn.cursor()
    try:
        cur.execute(
            """select nvl(overload, '0'), position, argument_name, data_type, in_out
                 from all_arguments
                where package_name is null and object_name = :obj and data_level = 0
                  and owner = nvl(:own, nvl((select table_owner from all_synonyms
                                              where synonym_name = :obj and owner in (user, 'PUBLIC') and rownum = 1), user))
                order by 1, 2""", obj=obj, own=owner)
        rows = cur.fetchall()
    except oracledb.DatabaseError:
        rows = []
    groups: dict[str, list[dict]] = {}
    for ov, pos, arg, dtype, io in rows:
        groups.setdefault(ov, []).append({'position': pos, 'name': (arg or '').upper(), 'type': dtype, 'inout': io})
    s.arguments[key] = list(groups.values())
    return s.arguments[key]


def call_package(s: Session, package: str, name: str, kind: str, mode: str, params: list) -> dict:
    # DOA: an empty PackageName calls a schema-level procedure / function
    if package:
        _check_ident(package, 'package')
    _check_ident(name, 'procedure')
    with s.lock:
        try:
            # (name or None, value) pairs
            pairs: list[tuple[str | None, Any]] = []
            if mode == 'named':
                for i in range(0, len(params) - 1, 2):
                    pairs.append((str(params[i]).upper(), params[i + 1]))
            else:
                pairs = [(None, p) for p in params]
            overloads = _arguments(s, package, name)
            args = _pick_overload(overloads, pairs, kind != 'procedure')
            cur = s.conn.cursor()
            binds: dict[str, Any] = {}
            exprs: list[str] = []
            for i, (pname, value) in enumerate(pairs):
                meta = _arg_meta(args, pname, i)
                t = convert.plsql_type(meta['type']) if meta else None
                is_out = isinstance(value, dict) and 'out' in value
                if is_out:
                    t = t or value.get('out') or 'string'
                t = t or _guess_type(value)
                b = f'p{i}'
                var = cur.var(convert.DB_TYPE_OF.get(t if t != 'boolean' else 'integer', oracledb.DB_TYPE_VARCHAR),
                              size=32767 if t == 'string' else 0)
                if not is_out and t != 'cursor':
                    var.setvalue(0, convert.to_db(value, t))
                binds[b] = var
                ref = f':{b}'
                if t == 'boolean':
                    ref = f'sys.diutil.int_to_bool(:{b})'
                exprs.append(f'{pname} => {ref}' if pname else ref)
            call = (f'{package}.{name}' if package else name) + (f'({", ".join(exprs)})' if exprs else '')
            if kind == 'procedure':
                block = f'begin {call}; end;'
            else:
                rtype = _result_type(args) or ('integer' if kind == 'integer' else 'float' if kind == 'float'
                                               else 'date' if kind == 'date' else 'string')
                if kind == 'boolean' or rtype == 'boolean':
                    block = f'begin :r := case when {call} then 1 else 0 end; end;'
                    binds['r'] = cur.var(oracledb.DB_TYPE_NUMBER)
                else:
                    block = f'begin :r := {call}; end;'
                    binds['r'] = cur.var(convert.DB_TYPE_OF.get(rtype, oracledb.DB_TYPE_VARCHAR),
                                         size=32767 if rtype == 'string' else 0)
            cur.execute(block, binds)
            result = None
            if 'r' in binds:
                result = convert.to_json(binds['r'].getvalue())
                if kind == 'boolean':
                    result = bool(result)
            out = {i: convert.to_json(binds[f'p{i}'].getvalue()) for i in range(len(pairs))}
            return {'result': result, 'outParams': out}
        except oracledb.DatabaseError as e:
            raise oracle_error(e, s) from e


def _pick_overload(overloads: list[list[dict]], pairs, is_function: bool) -> list[dict]:
    if not overloads:
        return []
    n = len(pairs)
    best = None
    for args in overloads:
        params = [a for a in args if a['position'] > 0]
        has_result = any(a['position'] == 0 for a in args)
        if has_result != is_function:
            continue
        if len(params) >= n and (best is None or len(params) < len([a for a in best if a['position'] > 0])):
            best = args
    return best or overloads[0]


def _arg_meta(args: list[dict], pname: str | None, index: int) -> dict | None:
    params = [a for a in args if a['position'] > 0]
    if pname:
        return next((a for a in params if a['name'] == pname), None)
    return params[index] if index < len(params) else None


def _result_type(args: list[dict]) -> str | None:
    r = next((a for a in args if a['position'] == 0), None)
    return convert.plsql_type(r['type']) if r else None


# --------------------------------------------------------------------------- apply record

_FROM = re.compile(r'\bfrom\s+("?[\w$#]+"?(?:\."?[\w$#]+"?)?)', re.I)


def updating_table(sql: str, explicit: str | None) -> str:
    """DOA: the UpdatingTable property, or the first table of the FROM clause."""
    if explicit:
        return _check_ident(explicit.replace('"', ''), 'table')
    clean = re.sub(r"'(?:[^']|'')*'", "''", re.sub(r'--[^\n]*|/\*.*?\*/', ' ', sql, flags=re.S))
    m = _FROM.search(clean)
    if not m:
        raise GatewayError(20000, 'Updating table cannot be determined from the dataset SQL')
    return _check_ident(m.group(1).replace('"', ''), 'table')


def _table_columns(s: Session, table: str) -> dict[str, str]:
    key = table.upper()
    if key not in s.table_cols:
        cur = s.conn.cursor()
        cur.execute(f'select * from {table} where 1 = 0')
        s.table_cols[key] = {c['name']: c['type'] for c in convert.columns_of(cur.description)}
    return s.table_cols[key]


def _reselect(cur, table: str, rowid: str) -> dict:
    cur.execute(f'select t.*, t.rowid from {table} t where t.rowid = :rid', rid=rowid)
    row = cur.fetchone()
    if not row:
        return {}
    cols = [c['name'] for c in convert.columns_of(cur.description)]
    return {c: convert.to_json(v) for c, v in zip(cols, row)}


# --- locking (DOA LockingMode lmCheckImmediate: "record has been changed by another user")
#
# The desktop locked and compared the record when editing began. Here that happens when it is saved: a web
# page may be left open for hours, and its row lock would block everybody else. A concurrent change is
# still never overwritten.

_LOCK_NOT_POSSIBLE = {2014, 1445, 1446, 1732, 1733, 1779}  # views that cannot be locked / have no ROWID for update


def _derived_columns(sql: str) -> set[str] | None:
    """Select-list names computed by an expression (`nvl(a.name, '-') name`): what the client saw is not the column's
    value, so it cannot be compared. None when the select list cannot be read (nothing is compared then)."""
    text = _strip_literals(sql)
    m = re.match(r'\s*select\s+(?:/\*.*?\*/\s*)?(?:distinct\s+|all\s+)?', text, re.I | re.S)
    if not m:
        return None
    items, depth, start, end = [], 0, m.end(), None
    for t in re.finditer(r'[(),]|\bfrom\b', text[m.end():], re.I):
        at = m.end() + t.start()
        ch = t.group(0).lower()
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        elif depth == 0:
            items.append(text[start:at])
            start = at + 1
            if ch == 'from':
                end = at
                break
    if end is None:
        return None
    out = set()
    for it in items:
        it = it.strip().replace('"', '')
        if re.fullmatch(r'(?:[\w$#]+\s*\.\s*){0,2}(?:[\w$#]+|\*)', it):
            continue
        mm = re.search(r'([\w$#]+)$', it)
        if mm:
            plain = re.fullmatch(r'(?:[\w$#]+\s*\.\s*){0,2}([\w$#]+)\s+(?:as\s+)?([\w$#]+)', it, re.I)
            if not (plain and plain.group(1).upper() == plain.group(2).upper()):
                out.add(mm.group(1).upper())
    return out


def _same(db: Any, seen: Any, ctype: str) -> bool:
    """Does the database still hold the value the user saw? Values that cannot be compared count as the same."""
    db = None if db == '' else db
    seen = None if seen == '' else seen
    if db is None or seen is None:
        return db is None and seen is None
    try:
        if ctype == 'date':
            return convert.parse_date(db).replace(microsecond=0) == convert.parse_date(seen).replace(microsecond=0)
        if ctype in ('integer', 'float'):
            a, b = float(str(db).replace(',', '.')), float(str(seen).replace(',', '.'))
            return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
    except (ValueError, TypeError, AttributeError):
        return True
    return str(db).replace('\r\n', '\n').rstrip() == str(seen).replace('\r\n', '\n').rstrip()


RECORD_DELETED = 'Qeyd başqa istifadəçi tərəfindən silinib. Siyahını yeniləyin.'
RECORD_CHANGED = 'Qeyd başqa istifadəçi tərəfindən dəyişdirilib ({}). Siyahını yeniləyin və dəyişikliyi yenidən edin.'


def _check_unchanged(cur, table: str, rowid: str, changed: list[str], cols: dict, seen: dict, sql: str) -> None:
    derived = _derived_columns(sql)
    comparable = [] if derived is None else [f for f in changed if cols[f] not in ('blob', 'clob') and f in seen and f not in derived]
    now = _lock_record(cur, table, rowid, comparable)
    if now is None:
        raise GatewayError(20000, RECORD_DELETED)
    diff = [f for f in comparable if not _same(now[f], seen[f], cols[f])]
    if diff:
        raise GatewayError(20000, RECORD_CHANGED.format(', '.join(diff)))


def _lock_record(cur, table: str, rowid: str, cols: list[str]) -> dict | None:
    """Locks the record and returns the current values of `cols`; None when it no longer exists."""
    sql = f'select {", ".join(["rowid"] + cols)} from {table} where rowid = :rid'
    try:
        cur.execute(sql + ' for update nowait', rid=rowid)
    except oracledb.DatabaseError as e:
        code = oracle_error(e).code
        if code in (54, 30006):
            raise GatewayError(54, 'ORA-00054: Qeyd başqa istifadəçi tərəfindən dəyişdirilir (kilidlənib). Bir azdan yenidən cəhd edin.') from e
        if code not in _LOCK_NOT_POSSIBLE:
            raise
        cur.execute(sql, rid=rowid)
    row = cur.fetchone()
    return None if row is None else {c: convert.to_json(v) for c, v in zip(cols, row[1:])}


def apply_record(s: Session, req: dict) -> dict:
    with s.lock:
        try:
            table = updating_table(req.get('sql', ''), req.get('updatingTable'))
            cols = _table_columns(s, table)
            values = {k.upper(): v for k, v in (req.get('values') or {}).items()}
            old = {k.upper(): v for k, v in (req.get('oldValues') or {}).items()}
            fields = [f.upper() for f in req.get('fields') or values.keys()]
            original = {k.upper(): v for k, v in (req.get('original') or {}).items()}
            own = [f for f in fields if f in cols and f not in ('ROWID',)]
            action = req.get('action')
            rowid = req.get('rowid')
            cur = s.conn.cursor()
            if action == 'insert':
                ins = [f for f in own if values.get(f) is not None]
                rid = cur.var(oracledb.DB_TYPE_ROWID)
                binds = {f'v{i}': convert.to_db(values[f], cols[f]) for i, f in enumerate(ins)}
                binds['rid'] = rid
                cur.execute(f'insert into {table} ({", ".join(ins)}) values ({", ".join(f":v{i}" for i in range(len(ins)))}) '
                            f'returning rowid into :rid', binds)
                rowid = rid.getvalue()
                rowid = rowid[0] if isinstance(rowid, list) else rowid
                return {'rowid': rowid, 'values': _reselect(cur, table, rowid) if rowid else {}}
            if not rowid:
                raise GatewayError(20000, f'{table}: ROWID is not selected by the dataset, the record cannot be located')
            if action == 'update':
                changed = [f for f in own if values.get(f) != old.get(f)]
                if changed:
                    if req.get('locking') != 'none':
                        _check_unchanged(cur, table, rowid, changed, cols, {**old, **original}, req.get('sql', ''))
                    binds = {f'v{i}': convert.to_db(values.get(f), cols[f]) for i, f in enumerate(changed)}
                    binds['rid'] = rowid
                    cur.execute(f'update {table} set {", ".join(f"{f} = :v{i}" for i, f in enumerate(changed))} '
                                f'where rowid = :rid', binds)
                    if cur.rowcount == 0:
                        raise GatewayError(20000, RECORD_DELETED)
                return {'rowid': rowid, 'values': _reselect(cur, table, rowid)}
            if action == 'delete':
                if req.get('locking') != 'none' and _lock_record(cur, table, rowid, []) is None:
                    raise GatewayError(20000, RECORD_DELETED)
                cur.execute(f'delete from {table} where rowid = :rid', rid=rowid)
                return {'rowid': rowid}
            if action == 'lock':
                cur.execute(f'select rowid from {table} where rowid = :rid for update nowait', rid=rowid)
                return {'rowid': rowid}
            if action == 'refresh':
                return {'rowid': rowid, 'values': _reselect(cur, table, rowid)}
            raise GatewayError(20000, f'Unknown action {action!r}')
        except oracledb.DatabaseError as e:
            raise oracle_error(e, s, req.get('sql'), locals().get('table')) from e


# --------------------------------------------------------------------------- logon

def session_info(s: Session) -> dict:
    with s.lock:
        cur = s.conn.cursor()
        cur.execute("select sys_context('USERENV', 'SID'), sysdate from dual")
        sid, now = cur.fetchone()
        s.sid = int(sid)
        return {'sid': s.sid, 'serverDate': convert.to_json(now)}
