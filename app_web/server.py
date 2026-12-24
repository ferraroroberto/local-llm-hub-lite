"""FastAPI sub-app for /admin — three-tab control panel for the hub.

Mounted into the main hub's FastAPI app at /admin. Built as a sub-app
rather than a sibling uvicorn so there is only one Python process and
one port (:8020) for the whole stack.

Static-asset cache busting:
  * ``.js`` / ``.css`` get ``?v=<8-hex content hash>``, ``Cache-Control:
    public, max-age=31536000, immutable``
  * ``.webmanifest`` / ``.png`` / ``.ico`` get a day of cache
  * ``index.html`` itself is ``no-cache, must-revalidate`` so the page
    always picks up the latest hashed asset URLs after a deploy
  * the ES modules are bundled at start (``js_bundle.py``) and served under
    ``/static/js-bundle/``; the shell preloads the whole graph either way
  * responses are gzipped by the parent hub's ``StreamSafeGZipMiddleware``
"""

from __future__ import annotations

import logging
import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from src.health import watch as health_watch
from src.http.auth_middleware import BearerTokenMiddleware, require_authenticated
from src.http.security_headers import SecurityHeadersMiddleware
from src.http.static_versioning import (
    compute_asset_hashes,
    fleet_hash_of,
    rewrite_js_imports,
)
from src.http.webapp_config import (
    current_auth_token,
    load_webapp_config,
    store_auth_token,
)
from src.login_lockout import LoginLockout
from src.request_timing import RequestTimingMiddleware
from src.runtime_data import runtime_data_dir, runtime_db_path
from src.schema_routes import SchemaDatabase, schema_router
from src.security_routes import security_router
from src.self_restart import TRAY_RESTART, RestartTarget, restart_router
from src.usage_log import usage_router

from .js_bundle import BUNDLE_DIR, JsBundleHost
from .login_alert import APP_NAME, make_alert_owner, telegram_notifier
from .routers import (
    auth,
    copilot,
    hub,
    machines,
    misc,
    models,
    playground,
    roles,
    startup,
    version,
    worker_pools,
)
from .routers._helpers import STATIC_DIR

_log = logging.getLogger(__name__)

_LONG_CACHE = "public, max-age=31536000, immutable"
_DAY_CACHE = "public, max-age=86400"
_HASHED_SUFFIXES = {".js", ".css"}
_DAY_CACHE_SUFFIXES = {".webmanifest", ".png", ".ico", ".svg"}


# static-mount-exempt: this repo's own static mount; moving it to static_mount.py is its own change
class _VersionedStatic(StaticFiles):
    """Static mount that stamps Cache-Control + rewrites JS imports.

    JS files get their ``import './foo.js'`` calls rewritten to
    ``import './foo.js?v=<hash>'`` at serve time. Hashed assets get
    a year-long immutable cache; icons and manifest get a day; anything
    else falls back to defaults.
    """

    def __init__(self, *, directory: str, asset_hashes: Dict[str, str]) -> None:
        super().__init__(directory=directory)
        self._asset_hashes = asset_hashes

    def file_response(
        self,
        full_path: os.PathLike,
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        path = Path(full_path)
        suffix = path.suffix.lower()

        if suffix == ".js":
            try:
                body = path.read_text(encoding="utf-8")
            except OSError:
                return super().file_response(full_path, stat_result, scope, status_code)
            try:
                rel_parent = path.resolve().relative_to(STATIC_DIR.resolve()).parent
            except ValueError:
                rel_parent = Path(".")
            from_dir = "" if rel_parent == Path(".") else rel_parent.as_posix()
            rewritten = rewrite_js_imports(body, self._asset_hashes, from_dir)
            media_type, _ = mimetypes.guess_type(str(path))
            return Response(
                content=rewritten,
                status_code=status_code,
                media_type=media_type or "text/javascript",
                headers={"Cache-Control": _LONG_CACHE},
            )

        response = super().file_response(full_path, stat_result, scope, status_code)
        if suffix in _HASHED_SUFFIXES:
            response.headers["Cache-Control"] = _LONG_CACHE
        elif suffix in _DAY_CACHE_SUFFIXES:
            response.headers["Cache-Control"] = _DAY_CACHE
        return response


# Calls that stay open on purpose (an event stream) or wait on a model (a playground
# send): timing them would log a "slow request" on every normal close.
_UNTIMED_SUFFIXES = (
    "/api/hub/log/tail",
    "/api/hub/requests/stream",
    "/api/playground/send",
    "/api/playground/transcribe",
)


class _AdminTimingMiddleware(RequestTimingMiddleware):
    """Request timing for the admin API's short calls, where the polling lands."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and str(scope.get("path", "")).endswith(_UNTIMED_SUFFIXES):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    yield


def _js_bundle_enabled() -> bool:
    """False when ``LLM_HUB_JS_BUNDLE=0``: the unit suite builds many apps and none needs esbuild."""
    return os.environ.get("LLM_HUB_JS_BUNDLE", "1") != "0"


def _wire_js_bundle(app: FastAPI) -> None:
    """Build the ES-module bundle in the background and serve its files under ``/static/js-bundle/``."""
    app.state.js_bundle = JsBundleHost(
        STATIC_DIR,
        runtime_data_dir("local-llm-hub-lite") / "js-bundle",
        app.state.asset_fleet_hash,
        url_prefix="/admin/static/",
    )
    if _js_bundle_enabled():
        app.state.js_bundle.start()

    @app.get(f"/static/{BUNDLE_DIR}/{{name}}", include_in_schema=False)
    def js_bundle_file(name: str) -> Response:
        hit = app.state.js_bundle.file(name)
        if hit is None:
            return Response(status_code=404)
        return Response(hit[0], media_type=hit[1], headers={"Cache-Control": _LONG_CACHE})


def _include_shared_routers(app: FastAPI) -> None:
    """Mount the vendored fleet routers: usage log, data structure, password and restart."""
    # Local-only view/tap log. Behind the bearer-token middleware like every /api route;
    # static/shared/usage.js hands the vendored client the bearer header.
    app.include_router(usage_router(
        runtime_db_path("local-llm-hub-lite", "usage.sqlite3", create=True),
    ))
    # Settings › Data structure: the tables and links of each SQLite database this app keeps,
    # structure only, never a row. The path is resolved without create=True, so a file that
    # is not there reads Unknown instead of being made.
    app.include_router(schema_router(
        [SchemaDatabase("usage", "Usage log", runtime_db_path("local-llm-hub-lite", "usage.sqlite3"))],
        guard=require_authenticated,
    ))
    # Settings › Security: set the sign-in password in the app. Sign-in from another device also
    # needs the bearer token, so a save on a config without one makes it.
    app.include_router(security_router(
        guard=require_authenticated,
        # Every login reads the stored hash, and the bind does not depend on one.
        restart_needed=lambda: False,
        legacy=lambda: app.state.webapp_config.auth_password,
        read_access_token=current_auth_token,
        store_access_token=store_auth_token,
    ))
    # The build readout's restart sheet runs this repo's own `tray.bat --restart`
    # (it restarts the hub too), behind the same bearer gate as the sub-app's other routes.
    app.include_router(restart_router(
        targets=[RestartTarget("app", "Restart app", TRAY_RESTART)],
        status_dir=runtime_data_dir("local-llm-hub-lite") / "restart",
        guard=require_authenticated,
        startup_target="app",
    ))


def create_app() -> FastAPI:
    webapp_cfg = load_webapp_config()

    auth.ensure_log_handler()

    app = FastAPI(
        title="Local LLM Hub — admin",
        version="0.1.0",
        lifespan=_lifespan,
        # Hide swagger for the sub-app — the parent hub still has its own
        # docs for the public /v1 surface; we don't want a duplicate.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    # The same token source as the parent hub (one auth boundary): re-read when
    # the config file changes, so a rotation reaches /admin without a restart.
    app.add_middleware(BearerTokenMiddleware, get_token=current_auth_token)
    app.add_middleware(SecurityHeadersMiddleware)
    # Added last so it is outermost and times the whole admin stack. The sub-app is
    # mounted at /admin and the scope path keeps that prefix.
    app.add_middleware(_AdminTimingMiddleware, timed_prefix="/admin/api/")

    app.state.webapp_config = webapp_cfg
    app.state.login_lockout = LoginLockout(
        on_alert=make_alert_owner(lambda: app.state.webapp_config)
    )
    # The machine health watch pages through the same channel as the login alert.
    health_watch.WATCH.set_alert_channel(
        lambda: telegram_notifier(app.state.webapp_config), APP_NAME
    )

    asset_hashes = compute_asset_hashes(STATIC_DIR)
    app.state.asset_hashes = asset_hashes
    app.state.asset_fleet_hash = fleet_hash_of(asset_hashes)
    if asset_hashes:
        _log.info(
            "ℹ️ /admin assets stamped at fleet hash %s (%d files)",
            app.state.asset_fleet_hash,
            len(asset_hashes),
        )

    # Before the /static mount, which would claim every path under it.
    _wire_js_bundle(app)

    if STATIC_DIR.exists():
        app.mount(
            "/static",
            _VersionedStatic(directory=str(STATIC_DIR), asset_hashes=asset_hashes),
            name="static",
        )

    app.include_router(misc.router)
    app.include_router(version.router)
    app.include_router(auth.router)
    app.include_router(hub.router)
    app.include_router(copilot.router)
    app.include_router(machines.router)
    app.include_router(models.router)
    app.include_router(roles.router)
    app.include_router(startup.router)
    app.include_router(playground.router)
    app.include_router(worker_pools.router)
    _include_shared_routers(app)

    return app
