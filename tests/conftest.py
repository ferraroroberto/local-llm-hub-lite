"""Shared test configuration."""

from __future__ import annotations

import atexit
import os
import shutil
import socket
import tempfile
from pathlib import Path

import pytest
import yaml

from tests.unit.harness.retry import retrying_socketpair

# asyncio looks socketpair up at each loop's start, so this covers every
# TestClient request and asyncio.run in the suite (tests/unit/harness/retry.py).
socket.socketpair = retrying_socketpair(socket.socketpair)

# The login password hash (src/password.py) is read on every login, so a run
# must never see the live config/app_password.json: point it at a file that
# does not exist. Assigned, not defaulted, so no outer value reaches the live
# file; servers the suite spawns inherit it.
# No test needs the admin ES-module bundle, and building it runs esbuild through npx;
# the shell then preloads the separate modules instead. Servers the suite spawns inherit it.
os.environ["LLM_HUB_JS_BUNDLE"] = "0"

_PASSWORD_DIR = Path(tempfile.mkdtemp(prefix="local-llm-hub-lite-password-"))
# Created at import, once per pytest process; nothing else owns its removal.
atexit.register(shutil.rmtree, _PASSWORD_DIR, ignore_errors=True)
os.environ["APP_PASSWORD_FILE"] = str(_PASSWORD_DIR / "app_password.json")


@pytest.fixture
def write_config(tmp_path, monkeypatch):
    """Write a throwaway ``models.yaml`` and point the config readers at it.

    Four test modules each carried their own ``_write_config`` /
    ``_patch_config_path`` pair — two of them with a comment saying they
    mirror ``test_model_registry.py``'s (#470). This is that pair, once:
    dump ``content`` to a temp ``models.yaml``, repoint both modules'
    ``CONFIG_PATH`` (each ``_load_config()`` reads the module attribute at
    call time, so no reload is needed) and drop ``host_profile``'s parsed
    cache so the next read actually re-parses the new file.

    Pass ``dirpath`` to write a *second* config in the same test — the file
    name is fixed, so a distinct directory is what makes it a distinct file.
    """
    from src import host_profile
    from src.process import model_registry

    def _write(content: dict, *, dirpath=None) -> Path:
        cfg = Path(dirpath or tmp_path) / "models.yaml"
        cfg.write_text(yaml.safe_dump(content), encoding="utf-8")
        monkeypatch.setattr(host_profile, "CONFIG_PATH", cfg)
        monkeypatch.setattr(model_registry, "CONFIG_PATH", cfg, raising=False)
        host_profile._CONFIG_CACHE.clear()
        return cfg

    return _write


@pytest.fixture(autouse=True)
def _no_live_registry_overlay(monkeypatch):
    """Keep this PC's own ``config/models.local.yaml`` out of the suite.

    Tests that read the shipped registry assert its defaults; a PC that opted
    into another roster must not change them. A test that points
    ``CONFIG_PATH`` elsewhere (``write_config``) still gets the overlay beside
    its own file, so overlay behaviour stays testable.
    """
    from src import host_profile

    shipped = host_profile.CONFIG_PATH
    beside = host_profile.local_overlay_path
    monkeypatch.setattr(
        host_profile, "local_overlay_path",
        lambda: shipped.with_name("models.local.absent-in-tests.yaml")
        if host_profile.CONFIG_PATH == shipped else beside(),
    )
    host_profile._CONFIG_CACHE.clear()
    yield
    host_profile._CONFIG_CACHE.clear()


@pytest.fixture(autouse=True)
def _reset_shared_http_clients():
    """Reset the hub's shared httpx client singletons around every test.

    The hub reuses one pooled ``httpx.AsyncClient`` / ``httpx.Client`` across
    requests (issue #165) and caches it module-side. Tests that monkeypatch
    ``httpx.AsyncClient`` / ``httpx.Client`` to a fake need the cache cleared so
    ``get_async_client()`` / ``get_sync_client()`` reconstruct the patched class
    fresh, and so a real client built in one test never leaks into the next.
    """
    from src.http import http_client

    http_client._async_client = None
    http_client._sync_client = None
    yield
    http_client._async_client = None
    http_client._sync_client = None


@pytest.fixture(autouse=True)
def _isolated_webapp_config(tmp_path, monkeypatch):
    """Point the webapp config at a file that does not exist, per test.

    The bearer token is read from ``config/webapp_config.json`` by both apps and
    cached on the file's mtime, so a test must neither see the live token nor
    inherit another test's cached one. Tests that need a token write it with
    ``tests._webapp_token.pin_auth_token``.
    """
    from src.http import webapp_config

    monkeypatch.setattr(webapp_config, "DEFAULT_CONFIG_PATH", tmp_path / "webapp_config.json")
    webapp_config.reset_auth_token_cache()
    yield
    webapp_config.reset_auth_token_cache()


@pytest.fixture(autouse=True)
def _fresh_models_tile_snapshot():
    """Start every test with no stored Models tile list.

    ``GET /admin/api/models`` answers from an in-memory snapshot; a list built
    under one test's fakes must not be served to the next test.
    """
    from app_web.routers import models as models_router

    models_router._TILES.reset()
    yield
    models_router._TILES.reset()
