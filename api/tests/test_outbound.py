"""POST /api/http: HTTP requests of the forms, only to the hosts of SB_HTTP_HOSTS."""
import base64
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from smartweb_api.config import settings


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, dict(self.headers), b''))
        if self.path.startswith('/to?'):
            self.send_response(302)
            self.send_header('Location', self.path[4:])
            self.end_headers()
            return
        self.answer(404 if self.path == '/missing' else 200, b'<a>\xc9\x99</a>')

    def do_POST(self):
        self.server.seen.append((self.path, dict(self.headers), self.rfile.read(int(self.headers['Content-Length']))))
        self.answer(200, b'{"ok":1}')

    def answer(self, status, body):
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def servers(monkeypatch):
    out = []
    for _ in range(2):
        srv = HTTPServer(('127.0.0.1', 0), Handler)
        srv.seen = []
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        out.append(srv)
    monkeypatch.setattr(settings, 'http_hosts', {f'127.0.0.1:{out[0].server_port}'})
    yield out
    for srv in out:
        srv.shutdown()
        srv.server_close()


def call(client, session, url, **kw):
    return client.post('/api/http', headers=session, json={'url': url, **kw})


def test_needs_a_session(client, servers):
    assert call(client, {}, f'http://127.0.0.1:{servers[0].server_port}/').status_code == 401


def test_nothing_is_allowed_by_default(client, session):
    assert settings.http_hosts == set()
    assert call(client, session, 'http://127.0.0.1/').status_code == 403


def test_get_and_post(client, session, servers):
    base = f'http://127.0.0.1:{servers[0].server_port}'
    r = call(client, session, base + '/ə b?x=ə', headers=[['key', 'k1'], ['Host', 'evil'], ['X-SB-Session', 's']]).json()
    assert r['status'] == 200 and base64.b64decode(r['body']) == '<a>ə</a>'.encode()
    path, headers, _ = servers[0].seen[0]
    low = {k.lower(): v for k, v in headers.items()}
    assert path == '/%C9%99%20b?x=%C9%99' and low['key'] == 'k1' and low['host'] != 'evil' and 'x-sb-session' not in low
    r = call(client, session, base + '/p', method='POST', body=base64.b64encode(b'{"a":1}').decode(), headers=[['Content-Type', 'application/json']])
    assert r.json()['status'] == 200 and servers[0].seen[1][2] == b'{"a":1}'


def test_error_status_is_an_answer(client, session, servers):
    r = call(client, session, f'http://127.0.0.1:{servers[0].server_port}/missing')
    assert r.status_code == 200 and r.json()['status'] == 404


@pytest.mark.parametrize('url', ['file:///etc/passwd', 'ftp://127.0.0.1/', 'http://u:p@127.0.0.1/', 'http:///x', 'http://127.0.0.1:99999/', 'x'])
def test_bad_urls(client, session, servers, url):
    assert call(client, session, url).status_code == 400


def test_other_port_and_host_are_refused(client, session, servers):
    for url in (f'http://127.0.0.1:{servers[1].server_port}/', f'http://localhost:{servers[0].server_port}/', 'http://169.254.169.254/'):
        assert call(client, session, url).status_code == 403
    assert not servers[1].seen


def test_redirects(client, session, servers, monkeypatch):
    a, b = (f'http://127.0.0.1:{s.server_port}' for s in servers)
    assert call(client, session, f'{a}/to?{b}/').json()['status'] == 302
    assert call(client, session, f'{a}/to?{b}/', redirects=True).status_code == 403 and not servers[1].seen
    monkeypatch.setattr(settings, 'http_hosts', {a[7:], b[7:]})
    r = call(client, session, f'{a}/to?{b}/', redirects=True, headers=[['Authorization', 'secret'], ['key', 'k']])
    assert r.json()['status'] == 200
    assert not {'authorization', 'key'} & {k.lower() for k in servers[1].seen[0][1]}


def test_header_injection_and_dead_host(client, session, servers, monkeypatch):
    base = f'http://127.0.0.1:{servers[0].server_port}'
    assert call(client, session, base, headers=[['a', 'b\r\nHost: x']]).status_code == 400
    monkeypatch.setattr(settings, 'http_hosts', {'127.0.0.1:1'})
    assert call(client, session, 'http://127.0.0.1:1/').status_code == 502
