"""Loopback calls ignore the proxy settings; outside downloads keep using them."""

from __future__ import annotations

import asyncio
import hashlib
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import pytest

from src.audio.bench.artifacts import Artifact
from src.audio.bench.download import download
from src.http import http_client
from src.process import backend_process
from src.process.model_registry import Model

_BODY = b"ok"
_PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


@pytest.fixture
def server() -> Iterator[tuple[int, list[str]]]:
    """A loopback HTTP server answering 200; yields its port and the paths asked."""
    seen: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(_BODY)))
            self.end_headers()
            self.wfile.write(_BODY)

        def log_message(self, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], seen
    httpd.shutdown()
    httpd.server_close()


def _set_proxy(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    for name in _PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("HTTP_PROXY", url)


def _dead_proxy() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


def test_probe_reaches_a_loopback_backend_past_a_dead_proxy(monkeypatch, server):
    port, _ = server
    _set_proxy(monkeypatch, _dead_proxy())
    model = Model(id="m", display_name="m", backend="openai", engine="llama-server", port=port)

    assert backend_process.is_reachable(model) is True


def test_async_client_reaches_loopback_past_a_dead_proxy(monkeypatch, server):
    port, _ = server
    _set_proxy(monkeypatch, _dead_proxy())

    async def _get() -> int:
        try:
            return (await http_client.get_async_client().get(f"http://127.0.0.1:{port}/")).status_code
        finally:
            await http_client.aclose()

    assert asyncio.run(_get()) == 200


def test_outside_download_still_goes_through_the_proxy(monkeypatch, server, tmp_path):
    port, seen = server
    _set_proxy(monkeypatch, f"http://127.0.0.1:{port}")
    url = "http://outside.invalid/file.bin"
    artifact = Artifact(
        name="file.bin", url=url, size=len(_BODY),
        sha256=hashlib.sha256(_BODY).hexdigest(), target=Path("file.bin"),
    )

    download(artifact, tmp_path / "file.bin")

    assert seen == [url]
