"""Fixtures for the chat-route tests."""

from __future__ import annotations

import threading
from typing import Iterator

import pytest
import uvicorn

from src import server as server_mod
from src.process import on_demand
from tests.api.chat._disconnect import wait_for


@pytest.fixture
def served_app() -> Iterator[str]:
    """The hub app on a free loopback port. ``lifespan="off"`` keeps the
    startup handlers from launching any backend."""
    server = uvicorn.Server(uvicorn.Config(
        server_mod.app, host="127.0.0.1", port=0, lifespan="off", log_config=None,
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert wait_for(lambda: server.started)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def lazy_model(write_config, monkeypatch) -> str:
    """A registry holding one on-demand model that needs no process to load."""
    write_config({
        "hub": {"port": 8000},
        "hosts": {"pc": {"platform": "win32", "default": True, "enabled": ["lazy"]}},
        "models": {"lazy": {
            "display_name": "lazy-model", "backend": "openai",
            "port": 8088, "startup": "on_demand",
        }},
    })
    monkeypatch.setattr(on_demand, "ensure_ready", lambda model: None)
    return "lazy-model"
