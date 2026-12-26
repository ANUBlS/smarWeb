"""HTTP requests of the forms (Indy TIdHTTP), made by the server.

The desktop program called bank-internal and government services directly from the workstation; a browser cannot.
The API makes the call instead, only to the hosts of SB_HTTP_HOSTS (none by default): otherwise any logged-on user
could reach every address the server can reach.
"""
from __future__ import annotations

import base64
import http.client
import ssl
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

from .config import settings
from .gateway import GatewayError

MAX_BODY = 32 * 1024 * 1024
TIMEOUT_MAX = 120
# set by the connection itself, or meant for this server and not for the other one
DROP = {'host', 'content-length', 'connection', 'transfer-encoding', 'te', 'upgrade', 'expect', 'keep-alive',
        'proxy-connection', 'proxy-authorization', 'accept-encoding', 'x-sb-session', 'cookie'}


def check_url(url: str) -> str:
    """The URL when its host is allowed. An entry is `host` (ports 80 and 443) or `host:port`."""
    try:
        p = urlsplit(url)
        port = p.port or {'http': 80, 'https': 443}.get(p.scheme)
    except ValueError as e:
        raise GatewayError(400, f'Bad URL: {url}') from e
    host = (p.hostname or '').lower()
    if p.scheme not in ('http', 'https') or not host or p.username is not None or '\\' in url:
        raise GatewayError(400, f'Bad URL: {url}')
    if f'{host}:{port}' in settings.http_hosts or (port in (80, 443) and host in settings.http_hosts):
        return url
    raise GatewayError(20403, f'{host}:{port} is not in SB_HTTP_HOSTS', status=403)


class _Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, follow: bool):
        self.follow = follow

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.follow:
            return None
        check_url(newurl)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        old_, new_ = urlsplit(req.full_url), urlsplit(newurl)
        if new is not None and (old_.scheme, old_.netloc) != (new_.scheme, new_.netloc):
            # keys and logons are for the first server only
            keep = {'accept', 'user-agent', 'accept-charset'}
            new.headers = {k: v for k, v in new.headers.items() if k.lower() in keep}
        return new


def request(method: str, url: str, headers: list[tuple[str, str]], body: str, redirects: bool, timeout: float) -> dict:
    check_url(url)
    url = quote(url, safe="%/:=&?~#+!$,;'@()*[]")
    sent = {k.strip(): v.strip() for k, v in headers if k.strip() and k.strip().lower() not in DROP}
    if any(c in k + v for k, v in sent.items() for c in '\r\n\0'):
        raise GatewayError(400, 'Bad header')
    data = base64.b64decode(body) if body else (b'' if method in ('POST', 'PUT') else None)
    try:
        req = urllib.request.Request(url, data=data, method=method, headers=sent)
        # bank-internal hosts: straight from the server, not through a proxy of its environment
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({} if not settings.http_use_proxy else None), _Redirects(redirects),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        try:
            res = opener.open(req, timeout=min(max(timeout, 1), TIMEOUT_MAX))
        except urllib.error.HTTPError as e:
            res = e  # 3xx (not followed), 4xx and 5xx are answers too: the form decides
        with res:
            content = res.read(MAX_BODY + 1)
            if len(content) > MAX_BODY:
                raise GatewayError(413, f'The answer of {urlsplit(url).hostname} is larger than {MAX_BODY // 1048576} MB')
            return {'status': res.status if hasattr(res, 'status') else res.code, 'reason': str(res.reason or ''),
                    'headers': [(k, v) for k, v in res.headers.items() if k.lower() != 'set-cookie'],
                    'body': base64.b64encode(content).decode('ascii')}
    except urllib.error.URLError as e:
        raise GatewayError(502, f'{urlsplit(url).netloc}: {e.reason}', status=502) from e
    except (OSError, http.client.HTTPException, UnicodeError) as e:
        raise GatewayError(502, f'{urlsplit(url).netloc}: {e or type(e).__name__}', status=502) from e
