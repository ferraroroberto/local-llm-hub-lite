"""Tool use on ``POST /v1/messages``: the request reaches llama-server as OpenAI
tools, its calls come back as ``tool_use`` blocks, and what cannot be honored
is refused rather than dropped.

The llama-server calls are faked at the hub's client seams; everything from
there to the client is real.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List, Optional

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

from src import server as server_mod
from src.routes import anthropic_messages, token_counting
from src.translation import chat_translation

_MODEL = "qwen3.5-4b"
_SCHEMA = {"type": "object", "properties": {"path": {"type": "string"}}}
_TOOL = {"name": "read_file", "description": "Read a file", "input_schema": _SCHEMA}
_FUNCTION = {
    "type": "function",
    "function": {"name": "read_file", "description": "Read a file", "parameters": _SCHEMA},
}
_REQUEST: Dict[str, Any] = {
    "model": _MODEL,
    "max_tokens": 64,
    "tools": [_TOOL],
    "messages": [{"role": "user", "content": "read a.txt"}],
}


def _call(arguments: str = '{"path": "a.txt"}', call_id: str = "call_1") -> Dict[str, Any]:
    return {
        "id": call_id, "type": "function",
        "function": {"name": "read_file", "arguments": arguments},
    }


def _fake_buffered(
    monkeypatch, content: str = "", calls: Optional[List[Dict[str, Any]]] = None,
    finish: str = "tool_calls",
) -> Dict[str, Any]:
    captured: Dict[str, Any] = {}

    def fake(base_url, model, messages, **kwargs) -> Dict[str, Any]:
        captured.update(kwargs, messages=messages)
        message = {"role": "assistant", "content": content, "tool_calls": calls or []}
        return {"choices": [{"message": message, "finish_reason": finish}]}

    monkeypatch.setattr(chat_translation, "call_openai_chat", fake)
    return captured


def _line(delta: Dict[str, Any], finish: Optional[str] = None) -> str:
    return "data: " + json.dumps(
        {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    )


def _fragment(index: int, arguments: str, call_id: str = "") -> str:
    function: Dict[str, Any] = {"arguments": arguments}
    call: Dict[str, Any] = {"index": index, "function": function}
    if call_id:
        call["id"] = call_id
        function["name"] = "read_file"
    return _line({"tool_calls": [call]})


def _fake_stream(monkeypatch, lines: List[str]) -> Dict[str, Any]:
    captured: Dict[str, Any] = {}

    def fake(base_url, model, messages, **kwargs) -> Iterator[str]:
        captured.update(kwargs, messages=messages)
        yield from [*lines, "data: [DONE]"]

    monkeypatch.setattr(anthropic_messages, "call_openai_chat_stream", fake)
    return captured


def _post(**overrides: Any) -> httpx.Response:
    return TestClient(server_mod.app).post("/v1/messages", json={**_REQUEST, **overrides})


def _sdk() -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key="local-dummy", base_url="http://testserver",
        http_client=TestClient(server_mod.app), max_retries=0,
    )


def _events(response: httpx.Response) -> List[Dict[str, Any]]:
    return [
        json.loads(line[len("data: "):])
        for line in response.text.splitlines() if line.startswith("data: ")
    ]


# ---- the call comes back ----

def test_tools_reach_the_backend_and_the_call_comes_back(monkeypatch):
    captured = _fake_buffered(monkeypatch, content="<think>\n</think>\n\n", calls=[_call()])

    message = _sdk().messages.create(**_REQUEST)

    assert captured["extra"] == {"tools": [_FUNCTION]}
    assert message.stop_reason == "tool_use"
    assert [(b.type, b.id, b.name, b.input) for b in message.content] == [
        ("tool_use", "call_1", "read_file", {"path": "a.txt"})
    ]


def test_text_beside_a_call_is_kept(monkeypatch):
    _fake_buffered(monkeypatch, content="Reading it.", calls=[_call()], finish="stop")

    body = _post().json()

    assert [b["type"] for b in body["content"]] == ["text", "tool_use"]
    assert body["stop_reason"] == "tool_use"


def test_tool_use_and_result_history_is_translated(monkeypatch):
    captured = _fake_buffered(monkeypatch, content="done", finish="stop")
    history = [
        {"role": "user", "content": "read both"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "read_file", "input": {"path": "a"}},
            {"type": "tool_use", "id": "t2", "name": "read_file", "input": {"path": "b"}},
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1",
             "content": [{"type": "text", "text": "alpha"}]},
            {"type": "tool_result", "tool_use_id": "t2", "content": "no such file",
             "is_error": True},
            {"type": "text", "text": "go on"},
        ]},
    ]

    assert _post(messages=history).status_code == 200

    _, assistant, first, second, user = captured["messages"]
    assert [c["id"] for c in assistant["tool_calls"]] == ["t1", "t2"]
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"path": "a"}
    assert first == {"role": "tool", "tool_call_id": "t1", "content": "alpha"}
    assert second == {"role": "tool", "tool_call_id": "t2", "content": "Error: no such file"}
    assert user == {"role": "user", "content": "go on"}


@pytest.mark.parametrize(
    "choice,sent",
    [
        ({"type": "auto"}, {"tools": [_FUNCTION]}),
        (
            {"type": "auto", "disable_parallel_tool_use": True},
            {"tools": [_FUNCTION], "parallel_tool_calls": False},
        ),
        ({"type": "none"}, None),
    ],
    ids=["auto", "one-at-a-time", "none"],
)
def test_tool_choice_reaches_the_backend(monkeypatch, choice, sent):
    captured = _fake_buffered(monkeypatch, content="ok", finish="stop")

    assert _post(tool_choice=choice).status_code == 200

    assert (captured["extra"] or None) == sent


def test_row_defaults_and_tools_travel_together(monkeypatch):
    captured = _fake_buffered(monkeypatch, content="ok", finish="stop")

    _post(model="qwen3.5-4b-nothink")

    assert captured["extra"] == {
        "chat_template_kwargs": {"enable_thinking": False}, "tools": [_FUNCTION],
    }


# ---- streaming ----

def test_stream_joins_interleaved_fragments_into_tool_use_blocks(monkeypatch):
    captured = _fake_stream(monkeypatch, [
        _line({"content": "<think>plan</think>\n\n"}),
        _fragment(0, '{"path":', "call_a"),
        _fragment(1, '{"path":', "call_b"),
        _fragment(1, '"b.txt"}'),
        _fragment(0, '"a.txt"}'),
        _line({}, "tool_calls"),
    ])

    with _sdk().messages.stream(**_REQUEST) as stream:
        message = stream.get_final_message()

    assert captured["extra"]["tools"] == [_FUNCTION]
    assert message.stop_reason == "tool_use"
    assert [(b.type, b.id, b.input) for b in message.content] == [
        ("tool_use", "call_a", {"path": "a.txt"}),
        ("tool_use", "call_b", {"path": "b.txt"}),
    ]


def test_streamed_text_precedes_the_tool_block(monkeypatch):
    _fake_stream(monkeypatch, [
        _line({"content": "\n"}), _line({"content": "Reading."}),
        _fragment(0, "", "call_a"), _line({}, "tool_calls"),
    ])

    events = _events(_post(stream=True))

    starts = [e for e in events if e["type"] == "content_block_start"]
    assert [(e["index"], e["content_block"]["type"]) for e in starts] == [
        (0, "text"), (1, "tool_use"),
    ]
    assert [e["index"] for e in events if e["type"] == "content_block_stop"] == [0, 1]
    deltas = [e["delta"] for e in events if e["type"] == "content_block_delta"]
    assert deltas[0] == {"type": "text_delta", "text": "\nReading."}
    assert deltas[1] == {"type": "input_json_delta", "partial_json": "{}"}


# ---- an unusable call from the backend ----

@pytest.mark.parametrize(
    "arguments,finish,expected",
    [
        ('{"path": ', "length", "hit max_tokens"),
        ('["a.txt"]', "tool_calls", "not a JSON object"),
    ],
    ids=["cut-off", "not-an-object"],
)
def test_unusable_arguments_are_an_error_not_an_empty_call(
    monkeypatch, arguments, finish, expected,
):
    _fake_buffered(monkeypatch, calls=[_call(arguments)], finish=finish)
    _fake_stream(monkeypatch, [_fragment(0, arguments, "call_a"), _line({}, finish)])

    buffered = _post()
    events = _events(_post(stream=True))

    assert buffered.status_code == 502
    assert expected in buffered.json()["error"]["message"]
    assert events[-1]["type"] == "error"
    assert expected in events[-1]["error"]["message"]
    assert not [e for e in events if e["type"] == "content_block_start"]


# ---- refused, never dropped ----

def _turn(*blocks: Dict[str, Any]) -> Dict[str, Any]:
    return {"messages": [{"role": "user", "content": list(blocks)}]}


@pytest.mark.parametrize("stream", [False, True], ids=["buffered", "stream"])
@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({"tool_choice": {"type": "any"}}, "cannot force a tool call"),
        ({"tool_choice": {"type": "tool", "name": "read_file"}}, "cannot force a tool call"),
        ({"tool_choice": {"type": "sometimes"}}, "unsupported tool_choice"),
        ({"tools": [{"type": "web_search_20250305", "name": "web_search"}]}, "input_schema"),
        (_turn({"type": "tool_result", "content": "x"}), "tool_use_id"),
        (_turn({"type": "tool_use", "name": "read_file"}), "'id'"),
        (
            _turn({"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "image"}]}),
            "text-only",
        ),
        (
            _turn({"type": "tool_result", "tool_use_id": "t1",
                   "content": [{"type": "search_result"}]}),
            "search_result",
        ),
    ],
    ids=[
        "any", "named-tool", "unknown-choice", "built-in-tool", "result-without-id",
        "call-without-id", "image-result", "other-result-block",
    ],
)
def test_what_cannot_be_honored_is_a_400(monkeypatch, stream, overrides, expected):
    def never(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a refused request reached the backend")

    monkeypatch.setattr(chat_translation, "call_openai_chat", never)
    monkeypatch.setattr(anthropic_messages, "call_openai_chat_stream", never)

    r = _post(stream=stream, **overrides)

    assert r.status_code == 400, r.text
    assert r.json()["error"]["type"] == "invalid_request_error"
    assert expected in r.json()["error"]["message"]


# ---- the token count ----

def test_count_tokens_renders_the_tool_definitions(monkeypatch):
    sent: List[Dict[str, Any]] = []

    class Llama:
        def post(self, url: str, *, json: Dict[str, Any], timeout: float) -> httpx.Response:
            sent.append(json)
            key = "prompt" if url.endswith("/apply-template") else "tokens"
            return httpx.Response(200, json={key: "p" if key == "prompt" else [1, 2]})

    monkeypatch.setattr(token_counting, "get_sync_client", Llama)

    r = TestClient(server_mod.app).post("/v1/messages/count_tokens", json=_REQUEST)

    assert r.status_code == 200, r.text
    assert sent[0]["tools"] == [_FUNCTION]
