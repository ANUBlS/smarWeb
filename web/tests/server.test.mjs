/* Web server: malformed requests, API failures and the protected application log.   npm test */
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import net from 'node:net';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const USERS = { s1: { username: 'SABUHI', database: 'PDBNBC' }, s2: { username: 'OPERATOR', database: 'PDBNBC' } };
let api, dir, child, base;

const freePort = () => new Promise((ok) => { const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => ok(port)); }); });

before(async () => {
  api = http.createServer((req, res) => {
    if (req.url === '/api/die') { res.writeHead(200, { 'Content-Length': 100 }); res.write('x'); return setTimeout(() => res.destroy(), 30); }
    const u = USERS[req.headers['x-sb-session']];
    res.writeHead(u ? 200 : 401, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(u ?? { errorCode: 401 }));
  });
  await new Promise((ok) => api.listen(0, '127.0.0.1', ok));
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'smartweb-'));
  fs.mkdirSync(path.join(dir, 'dist'));
  fs.writeFileSync(path.join(dir, 'dist', 'index.html'), '<p>app</p>');
  fs.mkdirSync(path.join(dir, 'dist-private'));
  fs.writeFileSync(path.join(dir, 'dist-private', 'x.txt'), 'private');
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  child = spawn(process.execPath, ['server.mjs'], { cwd: WEB, stdio: ['ignore', 'pipe', 'inherit'], env: { ...process.env, HOST: '127.0.0.1', PORT: port,
    DIST_DIR: path.join(dir, 'dist'), SB_LOG_DIR: path.join(dir, 'logs'), SB_LOG_ADMINS: 'sabuhi', API_TARGET: `http://127.0.0.1:${api.address().port}` } });
  await new Promise((ok, no) => { child.stdout.once('data', ok); child.once('exit', no); });
});
after(() => { child?.kill(); api?.close(); fs.rmSync(dir, { recursive: true, force: true }); });

const raw = (p) => new Promise((ok, no) => http.get(base, { path: p }, (r) => { let b = ''; r.on('data', (c) => { b += c; }); r.on('end', () => ok({ status: r.statusCode, body: b })); }).on('error', no));
const as = (sid, p, o = {}) => fetch(base + p, { ...o, headers: { 'X-SB-Session': sid, ...o.headers } });

test('malformed URLs are answered with 400 and the server keeps running', async () => {
  for (const p of ['/%', '/%E0%A4%A', '//']) assert.ok((await raw(p)).status >= 200);
  assert.equal((await raw('/%')).status, 400);
  assert.equal((await raw('/')).body, '<p>app</p>');
});

test('files outside the build folder are not served', async () => {
  assert.notEqual((await raw('/%2e%2e/dist-private/x.txt')).body, 'private');
  assert.notEqual((await raw('/..%2fdist-private/x.txt')).body, 'private');
});

test('an API that dies in the middle of an answer does not stop the server', async () => {
  await assert.rejects(async () => (await fetch(base + '/api/die')).text());
  assert.equal((await raw('/')).status, 200);
});

test('the log needs a logged-on user and records the verified name', async () => {
  const body = JSON.stringify({ entries: [{ t: '2001-01-01T00:00:00Z', user: 'BOSS', db: 'X', module: 'M', kind: 'call', msg: 'hello' }, null] });
  assert.equal((await fetch(base + '/applog', { method: 'POST', body })).status, 401);
  assert.equal((await as('nobody', '/applog', { method: 'POST', body })).status, 401);
  assert.equal((await as('s2', '/applog', { method: 'POST', body, headers: { 'X-Forwarded-For': '9.9.9.9' } })).status, 204);
  assert.equal((await fetch(base + '/applog/files')).status, 401);
  const files = await (await as('s1', '/applog/files')).json();
  assert.equal(files.length, 1);
  assert.notEqual(files[0].name, 'smartweb-2001-01-01.log');
  const text = await (await as('s1', `/applog/files/${files[0].name}`)).text();
  assert.match(text, /OPERATOR@PDBNBC \| M \| CALL \| hello/);
  assert.doesNotMatch(text, /BOSS|9\.9\.9\.9/);
});

test('only SB_LOG_ADMINS read the log and change the settings', async () => {
  const put = { method: 'PUT', body: JSON.stringify({ errors: true, actions: true, updatedBy: 'BOSS' }) };
  assert.equal((await fetch(base + '/applog/settings', put)).status, 401);
  assert.equal((await as('s2', '/applog/settings', put)).status, 403);
  assert.equal((await as('s2', '/applog/files')).status, 403);
  assert.equal((await (await as('s1', '/applog/settings', put)).json()).updatedBy, 'SABUHI');
  assert.equal((await (await fetch(base + '/applog/settings')).json()).actions, true); // read by every client at logon
});
