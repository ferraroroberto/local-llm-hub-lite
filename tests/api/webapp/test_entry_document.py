"""The admin entry document: a build-keyed weak ETag answers a repeat with 304,
and the admin sub-app compresses what is worth compressing."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app_web.routers.misc import index_etag
from src import server as server_mod

_HASHES = {"main.js": "aaaa1111", "hub.js": "aaaa1111", "styles.css": "aaaa1111"}


def test_etag_changes_with_the_commit() -> None:
    assert index_etag("<html>", "abc1234", _HASHES) != index_etag("<html>", "def5678", _HASHES)


def test_etag_changes_with_a_transitive_module() -> None:
    # A module the page never names changes the fleet hash, not the stamped HTML.
    changed = {**_HASHES, "hub.js": "bbbb2222"}
    assert index_etag("<html>", "abc1234", _HASHES) != index_etag("<html>", "abc1234", changed)


def test_etag_changes_with_an_edited_index() -> None:
    assert index_etag("<html>", "abc1234", _HASHES) != index_etag("<html><p>", "abc1234", _HASHES)


def test_etag_is_weak() -> None:
    assert index_etag("<html>", "abc1234", _HASHES).startswith('W/"')


def test_repeat_with_matching_etag_gets_bodyless_304() -> None:
    client = TestClient(server_mod.app)
    first = client.get("/admin/")
    assert first.status_code == 200
    etag = first.headers["etag"]
    assert first.headers["cache-control"] == "no-cache, must-revalidate"

    for sent in (etag, etag.removeprefix("W/"), "*", f'W/"other", {etag}'):
        again = client.get("/admin/", headers={"If-None-Match": sent})
        assert again.status_code == 304, sent
        assert again.content == b""
        assert again.headers["etag"] == etag
        assert again.headers["cache-control"] == "no-cache, must-revalidate"
        assert "content-encoding" not in again.headers


def test_stale_etag_gets_the_full_page() -> None:
    r = TestClient(server_mod.app).get("/admin/", headers={"If-None-Match": 'W/"stale"'})
    assert r.status_code == 200
    assert b"<body>" in r.content


def test_entry_document_is_gzipped() -> None:
    r = TestClient(server_mod.app).get("/admin/", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"


def test_small_response_stays_uncompressed() -> None:
    # Behind the hub's BaseHTTPMiddleware layers a 200 body arrives re-streamed with no
    # Content-Length; the size minimum must still hold.
    r = TestClient(server_mod.app).get("/admin/api/healthz", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert "content-encoding" not in r.headers
