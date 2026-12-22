"""``POST /v1/messages/count_tokens``: the count, the errors it shares with
``/v1/messages``, and the estimate flag.

The llama-server calls are faked at ``get_sync_client``; everything from there
to the client is real.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

from src import server as server_mod
from src.routes import token_counting

_MODEL = "qwen3.5-4b"
_REQUEST = {
    "model": _MODEL,
    "system": "Be brief.",
    "messages": [{"role": "user", "content": "hi"}],
}


class _FakeLlama:
    """``/apply-template`` renders the contents; ``/tokenize`` splits on spaces."""

    def __init__(self, template_status: int = 200, error: Exception | None = None):
        self.template_status = template_status
        self.error = error
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    def post(self, url: str, *, json: Dict[str, Any], timeout: float) -> httpx.Response:
        path = httpx.URL(url).path
        self.calls.append((path, json))
        if self.error:
            raise self.error
        if path == "/apply-template":
            prompt = " ".join(["<turn>"] + [m["content"] for m in json["messages"]])
            return httpx.Response(self.template_status, json={"prompt": prompt})
        assert path == "/tokenize"
        return httpx.Response(200, json={"tokens": json["content"].split()})


def _fake(monkeypatch, **kwargs: Any) -> _FakeLlama:
    llama = _FakeLlama(**kwargs)
    monkeypatch.setattr(token_counting, "get_sync_client", lambda: llama)
    return llama


def _count(body: Dict[str, Any]) -> httpx.Response:
    return TestClient(server_mod.app).post("/v1/messages/count_tokens", json=body)


def test_counts_the_templated_prompt(monkeypatch):
    llama = _fake(monkeypatch)

    r = _count(_REQUEST)

    assert r.status_code == 200, r.text
    assert r.json() == {
        "input_tokens": 4,  # <turn> Be brief. hi
        "model": _MODEL,
        "backend": "openai",
        "method": token_counting.METHOD_TEMPLATED,
        "exact": True,
    }
    assert [path for path, _ in llama.calls] == ["/apply-template", "/tokenize"]
    assert llama.calls[0][1]["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "hi"},
    ]


def test_anthropic_sdk_reads_the_count(monkeypatch):
    _fake(monkeypatch)
    sdk = anthropic.Anthropic(
        api_key="local-dummy",
        base_url="http://testserver",
        http_client=TestClient(server_mod.app),
    )

    counted = sdk.messages.count_tokens(model=_MODEL, messages=_REQUEST["messages"])

    assert counted.input_tokens == 2


def test_a_server_without_apply_template_gives_a_labelled_estimate(monkeypatch):
    _fake(monkeypatch, template_status=404)

    body = _count(_REQUEST).json()

    assert body["input_tokens"] == 3
    assert body["exact"] is False
    assert body["method"] == token_counting.METHOD_UNTEMPLATED
    assert body["warning"].startswith("APPROXIMATE")


@pytest.mark.parametrize(
    "body",
    [
        {**_REQUEST, "model": "no-such-model"},
        {**_REQUEST, "model": "whisper"},
        {**_REQUEST, "messages": [{"role": "user", "content": [{"type": "image"}]}]},
    ],
    ids=["unknown-model", "asr-model", "image-block"],
)
def test_rejects_what_messages_rejects_in_the_same_shape(monkeypatch, body):
    llama = _fake(monkeypatch)

    counted = _count(body)
    sent = TestClient(server_mod.app).post("/v1/messages", json=body)

    assert counted.status_code == sent.status_code == 400
    assert counted.json() == sent.json()
    assert counted.json()["error"]["type"] == "invalid_request_error"
    assert llama.calls == []


@pytest.mark.parametrize(
    "error, status, says",
    [
        (httpx.ConnectError("refused"), 502, "unreachable"),
        (httpx.ReadTimeout("slow"), 504, "did not answer"),
    ],
    ids=["down", "timeout"],
)
def test_a_backend_that_cannot_count_is_an_error_not_a_number(
    monkeypatch, error, status, says
):
    _fake(monkeypatch, error=error)

    r = _count(_REQUEST)

    assert r.status_code == status
    assert says in r.json()["error"]["message"]
