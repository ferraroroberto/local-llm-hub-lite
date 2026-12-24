"""Catch-all routes for /admin: index, healthz."""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.responses import Response

from src.http.static_versioning import rewrite_index_html

from ._helpers import STATIC_DIR
from .version import IDENTITY

_INDEX_CACHE_CONTROL = "no-cache, must-revalidate"

router = APIRouter()


@lru_cache(maxsize=1)
def _icon_sprite() -> str:
    """The vendored Lucide `<svg>` sprite, injected inline into the served page.

    The sprite must ship **in-document** (iOS Safari does not resolve external
    `<use href="file.svg#id">` references). We keep a single source — the
    vendored ``_vendored/shell/icons/icons-sprite.html`` partial — and inject it at
    serve time rather than duplicating ~180 lines into ``index.html``. Cached
    once per process; a hub restart re-reads it.
    """
    sprite_path = STATIC_DIR / "_vendored" / "shell" / "icons" / "icons-sprite.html"
    try:
        text = sprite_path.read_text(encoding="utf-8")
    except OSError:
        return ""
    # Strip the leading HTML comment (its prose contains literal `<svg>`
    # examples, so a naive find("<svg") would land mid-comment and leak a
    # broken fragment as visible text). Drop all comments, keep the element.
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()


def index_etag(stamped_html: str, git_sha: str, asset_hashes: Dict[str, str]) -> str:
    """Weak validator over the whole build, not the body alone.

    The stamped page names only the assets it links directly, so a changed
    transitive module leaves the HTML byte-identical; folding in the git sha and
    every asset hash keeps a 304 from vouching for an out-of-date build. Weak,
    because the wire bytes differ with ``Content-Encoding``.
    """
    digest = hashlib.sha256()
    digest.update(stamped_html.encode("utf-8"))
    digest.update(b"|" + git_sha.encode("utf-8"))
    for name in sorted(asset_hashes):
        digest.update(f"|{name}:{asset_hashes[name]}".encode("utf-8"))
    return f'W/"{digest.hexdigest()[:16]}"'


def _etag_matches(if_none_match: str, etag: str) -> bool:
    """RFC 9110 weak comparison: ``*`` or any listed tag equal once ``W/`` is dropped."""
    wanted = etag.removeprefix("W/")
    for tag in if_none_match.split(","):
        tag = tag.strip()
        if tag == "*" or tag.removeprefix("W/") == wanted:
            return True
    return False


@router.get("/", include_in_schema=False)
async def index(request: Request) -> Response:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=500, detail="index.html missing")
    asset_hashes = getattr(request.app.state, "asset_hashes", {}) or {}
    body = index_path.read_text(encoding="utf-8")
    js_bundle = getattr(request.app.state, "js_bundle", None)
    if js_bundle is not None:
        # Before stamping, so the preload links and the entry script get the same ?v= the imports carry.
        body = js_bundle.render_shell(body)
    stamped = rewrite_index_html(body, asset_hashes)
    sprite = _icon_sprite()
    if sprite:
        # Inject the inline Lucide sprite immediately after <body> so every
        # `<use href="#i-NAME">` resolves (in-document, iOS-safe).
        stamped = stamped.replace("<body>", "<body>\n" + sprite, 1)
    # Browsers (especially the iOS Safari PWA) revalidate the HTML on every
    # load so a stale index.html never points at a `?v=<old hash>` script; a
    # matching ETag turns that revalidation into a body-less 304.
    etag = index_etag(stamped, IDENTITY["git_sha"], asset_hashes)
    headers = {"Cache-Control": _INDEX_CACHE_CONTROL, "ETag": etag}
    if _etag_matches(request.headers.get("if-none-match", ""), etag):
        return Response(status_code=304, headers=headers)
    return HTMLResponse(content=stamped, headers=headers)


@router.get("/api/healthz")
async def healthz() -> Dict[str, Any]:
    return {"ok": True, "service": "local-llm-hub-admin"}
