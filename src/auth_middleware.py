"""Bearer-token middleware for the hub and its /admin sub-app.

Shared by both apps: :class:`ParentBearerTokenMiddleware` guards the
parent hub's ``/v1/*`` routes, :class:`BearerTokenMiddleware` guards the
``/admin`` sub-app — same auth boundary, one implementation, so it lives
in ``src/`` (the hub's package) rather than ``app_web/`` (the admin
panel's), which only ever depends on ``src/``, never the reverse.

Local programs on this PC bypass the bearer token: a loopback, unproxied
connection addressed to a loopback name, sent either with no ``Origin`` or
from a loopback / configured (``cors_allow_origins``) origin, and not marked
``Sec-Fetch-Site: cross-site`` by the browser. Every other
caller must present ``Authorization: Bearer <token>``, ``x-api-key:
<token>`` (the Anthropic SDK's own credential header), or
``?token=…`` on the URL (the last is what bookmarked / shared
URLs use; the SPA strips it from ``window.location`` on first load).
With no token configured, only local programs and ``extra_allowlist``
peers are admitted.

WebSocket handshakes are not seen by this middleware:
``BaseHTTPMiddleware`` only ever runs for ``http``-scope connections, so
a ``@router.websocket(...)`` route would get no coverage from it at all.
This app has no websocket routes — every live-ops stream uses SSE
(plain HTTP, covered here); any future websocket route must implement
its own guard before ``accept()``.
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import re
from typing import Any, FrozenSet, List, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from .cors_policy import LOOPBACK_ORIGIN_REGEX, resolve_allowed_origins

logger = logging.getLogger(__name__)

# Loopback addresses bypass the bearer-token gate so local probes keep
# working. Tunnel traffic arrives with a non-loopback client IP and must
# present the token. ``testclient`` is starlette's pseudo-host for its
# in-process TestClient — treating it as loopback keeps pytest happy
# without forcing every fixture to inject a fake token.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})

# Headers that a reverse proxy sets when forwarding a request. The
# presence of ANY of these means the loopback ``request.client.host``
# is the proxy's own address, not the real client — so we must enforce
# the bearer token even though the TCP source is 127.0.0.1.
#
# Covers:
#   * tailscale serve     → ``X-Forwarded-For``, ``X-Forwarded-Proto``
#   * cloudflared tunnel  → ``cf-ray``, ``cf-connecting-ip``
#   * generic nginx/caddy → ``X-Forwarded-For``
PROXY_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-host",
    "cf-ray",
    "cf-connecting-ip",
)


def _is_proxied(headers) -> bool:
    for h in PROXY_HEADERS:
        if h in headers:
            return True
    return False


# ``Host`` names a loopback connection may carry and still count as a local
# program. ``testserver`` is starlette's TestClient default, the Host-side
# twin of ``testclient`` in LOOPBACK_HOSTS.
LOCAL_HOST_NAMES = frozenset({"localhost", "testserver"})
_LOOPBACK_ORIGIN_RE = re.compile(LOOPBACK_ORIGIN_REGEX)


def _host_is_local(headers) -> bool:
    """True when the request's ``Host`` names this machine's loopback."""
    host = (headers.get("host", "") or "").strip()
    if not host:
        return True
    try:
        name = (urlsplit("//" + host).hostname or "").lower()
    except ValueError:
        return False
    if name in LOCAL_HOST_NAMES:
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def _origin_is_local(headers, cfg) -> bool:
    """True when no page origin is attached, or it is loopback or configured.

    A browser attaches ``Origin`` to the requests a page makes, and those
    requests leave from 127.0.0.1 whatever site the page came from, so the
    client IP alone does not say a local program sent them.
    """
    origin = headers.get("origin")
    if origin is None:
        return True
    origin = origin.strip().rstrip("/").lower()
    if _LOOPBACK_ORIGIN_RE.fullmatch(origin):
        return True
    return origin in resolve_allowed_origins(getattr(cfg, "cors_allow_origins", None))

def _is_cross_site(headers, cfg) -> bool:
    """True when the browser says another site sent this request and no allowed origin vouches for it.

    ``Sec-Fetch-Site`` is set by the browser and a page cannot change it. A
    ``cross-site`` request that names no ``Origin`` (a navigation, an image or
    a form post) is refused too, so a page open in this PC's browser cannot
    use the PC's address as a credential; one whose ``Origin`` is loopback or
    configured is the owner's own page and passes. A caller that is not a
    browser sends no ``Sec-Fetch-Site`` and is unaffected.
    """
    if headers.get("sec-fetch-site", "").strip().lower() != "cross-site":
        return False
    return headers.get("origin") is None or not _origin_is_local(headers, cfg)


def is_pc_itself(client_host: str, headers, cfg) -> bool:
    """True for a program on this PC, the one caller that skips the token.

    A loopback socket alone is not enough: a local tunnel delivers every
    public request over loopback, so the request must also carry no proxy
    header, name a loopback ``Host`` and come from no foreign page origin.
    """
    return (
        client_host in LOOPBACK_HOSTS
        and not _is_proxied(headers)
        and _host_is_local(headers)
        and _origin_is_local(headers, cfg)
    )


def resolve_client_address(client_host: str, headers) -> str:
    """The address of the real caller, for logs and per-client limits.

    Behind a local tunnel the socket peer is the proxy's loopback address, so
    a request that arrives over loopback with a proxy header is keyed on the
    tunnel's client header instead (``cf-connecting-ip``, else the last
    ``x-forwarded-for`` hop, which the nearest proxy appended and the caller
    cannot forge). A header from a non-loopback socket is never believed, and
    a header value that is not an IP address is ignored.
    """
    if client_host not in LOOPBACK_HOSTS or not _is_proxied(headers):
        return client_host
    candidates = [headers.get("cf-connecting-ip", "")]
    forwarded = headers.get("x-forwarded-for", "")
    if forwarded:
        candidates.append(forwarded.split(",")[-1])
    for value in candidates:
        value = (value or "").strip()
        try:
            return str(ipaddress.ip_address(value))
        except ValueError:
            continue
    return client_host


# Static + login + healthz/version are exempt: the login endpoint is
# how a phone-side user *gets* the token, and static assets must load
# before the login form can render. Paths here are the sub-app's view
# (the /admin mount prefix is stripped by starlette before we see them).
AUTH_EXEMPT_PREFIXES = ("/static/",)
AUTH_EXEMPT_EXACT = frozenset(
    {
        "",
        "/",            # SPA index — login overlay renders client-side
        "/api/login",
        "/api/healthz",
        "/api/version",
    }
)


def _client_in_allowlist(client_host: str, allowlist: List[str]) -> bool:
    try:
        ip = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    for entry in allowlist or []:
        try:
            if ip in ipaddress.ip_network(str(entry), strict=False):
                return True
        except ValueError:
            if client_host == str(entry):
                return True
    return False


def _caller_is_trusted(
    *,
    client_host: str,
    headers,
    query_params,
    app_state,
    get_token,
) -> bool:
    """Core caller-identity decision, independent of ASGI scope type.

    Used by :func:`_authenticate` (``http`` scope, via the two
    ``BaseHTTPMiddleware`` subclasses); kept scope-agnostic so a future
    websocket route can resolve caller trust from exactly one
    implementation. Returns ``True`` when the caller may proceed.

    Every ``True`` below is an independent OR — the *order* they're checked
    in doesn't change the outcome, only whether a token check is reached.
    Exempt *paths* are deliberately not part of this: they're an HTTP-only
    concern (login/static must load before a token exists).
    """
    token = (get_token() or "").strip()
    cfg = getattr(app_state, "webapp_config", None)
    cross_site = _is_cross_site(headers, cfg)
    if not cross_site and is_pc_itself(client_host, headers, cfg):
        return True
    extra = getattr(cfg, "extra_allowlist", []) if cfg else []
    if _client_in_allowlist(client_host, extra):
        return True
    if not token:
        # No token means nothing can authenticate, so only the local and
        # allowlisted callers above get in; the hub binds 0.0.0.0 by default.
        return False

    presented = ""
    auth_header = headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        presented = auth_header[7:].strip()
    if not presented:
        # ``x-api-key`` is how the Anthropic SDK authenticates, so an
        # SDK pointed at the hub the ordinary way — ``api_key=<hub token>``,
        # no ``default_headers`` special-casing — presents its credential
        # here. Accepted as an equal alternative to the bearer token: same
        # constant-time compare, same 401 when it's wrong.
        presented = (headers.get("x-api-key", "") or "").strip()
    if not presented:
        presented = query_params.get("token", "").strip()

    return bool(presented and hmac.compare_digest(presented, token))


def require_authenticated(request: Request) -> None:
    """Route dependency: refuse unless the bearer gate let this call in by auth.

    :func:`_authenticate` marks a request it admitted as a trusted caller
    (loopback, allowlisted or presenting the token); the exempt paths are
    admitted without that mark. A route that must never be reachable on an
    exempt path, such as the restart, depends on this so it cannot be mounted
    open, and an app built without the middleware refuses it too.
    """
    if not getattr(request.state, "auth_passed", False):
        raise HTTPException(status_code=401, detail="missing or invalid bearer token")


def _authenticate(
    request: Request,
    get_token,
    path: str,
    exempt_exact: FrozenSet[str],
    exempt_prefixes: Tuple[str, ...],
) -> Optional[JSONResponse]:
    """Shared bearer-token gate for both :class:`BearerTokenMiddleware` (the
    ``/admin`` sub-app) and :class:`ParentBearerTokenMiddleware` (the parent
    hub app) — same loopback/proxy detection, allowlist check, and token
    compare; only the exempt-path set differs between the two apps.

    Returns ``None`` when the request should proceed (caller calls
    ``call_next``), or the 401 :class:`JSONResponse` to return directly
    when it must be blocked.
    """
    if path in exempt_exact or any(path.startswith(p) for p in exempt_prefixes):
        return None
    if _caller_is_trusted(
        client_host=request.client.host if request.client else "",
        headers=request.headers,
        query_params=request.query_params,
        app_state=request.app.state,
        get_token=get_token,
    ):
        request.state.auth_passed = True
        return None

    return JSONResponse(
        status_code=401,
        content={"detail": "missing or invalid bearer token"},
        headers={"WWW-Authenticate": 'Bearer realm="local-llm-hub"'},
    )


class BearerTokenMiddleware(BaseHTTPMiddleware):
    """Require Authorization: Bearer <token> on /admin endpoints (non-loopback only).

    Paths are the sub-app's view — starlette strips the /admin mount
    prefix before invoking us.
    """

    def __init__(self, app: Any, get_token):
        super().__init__(app)
        self._get_token = get_token

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # ``request.url.path`` here is the original *parent* path — e.g.
        # ``/admin/static/styles.css`` — because Starlette's ``BaseHTTPMiddleware``
        # runs BEFORE the parent's Mount strips the mount prefix. Strip
        # it manually so AUTH_EXEMPT_PREFIXES (``/static/``) matches.
        path = request.url.path
        if path.startswith("/admin"):
            path = path[len("/admin"):] or "/"

        blocked = _authenticate(
            request, self._get_token, path, AUTH_EXEMPT_EXACT, AUTH_EXEMPT_PREFIXES
        )
        if blocked is not None:
            return blocked
        return await call_next(request)


# ----------------------------------------------------------------- parent

# Paths on the *parent* hub app (not the /admin sub-app) that bypass
# the bearer token even for non-loopback callers. The /admin SPA mounts
# under /admin so it has its own enforcement; / itself redirects there.
PARENT_AUTH_EXEMPT_PREFIXES = ("/admin/", "/admin")
PARENT_AUTH_EXEMPT_EXACT = frozenset(
    {
        "/",
        "/health",
        "/healthz",
        "/info",
        "/favicon.ico",
        "/docs",
        "/redoc",
        "/openapi.json",
    }
)


class ParentBearerTokenMiddleware(BaseHTTPMiddleware):
    """Same bearer enforcement as :class:`BearerTokenMiddleware`, but for
    the parent hub app — so a Cloudflare-exposed hub can't have its
    /v1/messages or /v1/chat/completions endpoints hit anonymously.

    The /admin sub-app is exempted here because it owns its own middleware.
    """

    def __init__(self, app: Any, get_token):
        super().__init__(app)
        self._get_token = get_token

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path
        blocked = _authenticate(
            request, self._get_token, path,
            PARENT_AUTH_EXEMPT_EXACT, PARENT_AUTH_EXEMPT_PREFIXES,
        )
        if blocked is not None:
            return blocked
        return await call_next(request)
