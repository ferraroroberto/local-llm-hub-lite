"""OpenAI upstream SSE translated into the ``/v1/messages`` streaming events.

The sequence is Anthropic's: ``message_start``, the content blocks (each
``content_block_start`` / ``_delta`` / ``_stop``), ``message_delta``,
``message_stop``, with ``ping`` events while there is no text to send. A text
block streams as it arrives; ``tool_use`` blocks follow it once the upstream
has finished, because only one block may be open at a time and OpenAI may
interleave the fragments of several calls.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List

from src.translation.openai_upstream import (
    UpstreamError,
    anthropic_stop_reason,
    anthropic_tool_use_block,
)


@dataclass
class AnthropicStreamState:
    """What one stream has produced so far, read after it ends (or breaks)."""

    requested_model: str
    message_id: str = field(default_factory=lambda: f"msg_{uuid.uuid4().hex[:24]}")
    input_tokens: int = 0
    output_tokens: int = 0
    # Empty until the upstream says why it stopped, so a stream that broke
    # never reads as a completed turn.
    stop_reason: str = ""


def _anthropic_sse(event: Dict[str, Any]) -> str:
    """Encode one Anthropic event with both its SSE name and JSON body."""
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _message_start(state: AnthropicStreamState) -> str:
    return _anthropic_sse({
        "type": "message_start",
        "message": {
            "id": state.message_id,
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": state.requested_model,
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
        },
    })


_TEXT_BLOCK_START = _anthropic_sse({
    "type": "content_block_start",
    "index": 0,
    "content_block": {"type": "text", "text": ""},
})


def _text_delta(text: str) -> str:
    return _anthropic_sse({
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "text_delta", "text": text},
    })


# A thinking model produces nothing visible for many seconds. A ping keeps an
# idle-timeout client waiting, and is the point where a disconnect is noticed:
# the response cannot close a generator that never yields.
PING_INTERVAL_S = 1.0
_PING = _anthropic_sse({"type": "ping"})


def _collect_tool_calls(calls: Dict[int, Dict[str, Any]], deltas: Any) -> None:
    """Join the upstream's tool-call fragments by their ``index``."""
    for delta in deltas or []:
        call = calls.setdefault(
            int(delta.get("index", 0) or 0), {"id": None, "name": None, "arguments": ""}
        )
        function = delta.get("function") or {}
        call["id"] = call["id"] or delta.get("id")
        call["name"] = call["name"] or function.get("name")
        call["arguments"] += function.get("arguments") or ""


def _tool_block_events(index: int, block: Dict[str, Any]) -> List[str]:
    arguments = json.dumps(block["input"], ensure_ascii=False)
    return [
        _anthropic_sse({
            "type": "content_block_start",
            "index": index,
            "content_block": {**block, "input": {}},
        }),
        _anthropic_sse({
            "type": "content_block_delta",
            "index": index,
            "delta": {"type": "input_json_delta", "partial_json": arguments},
        }),
        _anthropic_sse({"type": "content_block_stop", "index": index}),
    ]


def iter_openai_anthropic_sse(
    lines: Iterator[str],
    state: AnthropicStreamState,
) -> Iterator[str]:
    """Translate cleaned OpenAI SSE lines into Anthropic Messages events.

    Raises :class:`UpstreamError` when the upstream reports an error in-band,
    ends without a ``finish_reason`` or sends a tool call that cannot be
    translated: closing such a stream with ``message_stop`` would hand the
    client a truncated answer as a whole one.
    """
    yield _message_start(state)
    block_open = False
    # Whitespace waits for real text: a stripped think block before a tool
    # call leaves blank lines that are not a text block.
    blank = ""
    calls: Dict[int, Dict[str, Any]] = {}
    finish = ""
    last_sent = time.monotonic()
    for line in lines:
        if time.monotonic() - last_sent >= PING_INTERVAL_S:
            last_sent = time.monotonic()
            yield _PING
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if chunk.get("error"):
            raise UpstreamError(f"upstream stream error: {str(chunk['error'])[:500]}")
        # llama-server sends usage on a last chunk with no choices.
        usage = chunk.get("usage") or {}
        state.input_tokens = max(state.input_tokens, int(usage.get("prompt_tokens", 0) or 0))
        state.output_tokens = max(state.output_tokens, int(usage.get("completion_tokens", 0) or 0))
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            content = delta.get("content")
            if isinstance(content, str) and content:
                if not block_open and not content.strip():
                    blank += content
                else:
                    if not block_open:
                        block_open = True
                        yield _TEXT_BLOCK_START
                        content, blank = blank + content, ""
                    last_sent = time.monotonic()
                    yield _text_delta(content)
            _collect_tool_calls(calls, delta.get("tool_calls"))
            finish = str(choice.get("finish_reason") or finish)
    if not finish:
        raise UpstreamError("upstream stream ended before the reply was complete")
    # All translated before any is sent, so a bad call sends none of them.
    blocks = [
        anthropic_tool_use_block(call["id"], call["name"], call["arguments"], finish)
        for _, call in sorted(calls.items())
    ]
    state.stop_reason = anthropic_stop_reason(finish, bool(blocks))
    if not block_open and not blocks:
        # An Anthropic message always carries at least one content block.
        block_open = True
        yield _TEXT_BLOCK_START
        if blank:
            yield _text_delta(blank)
    if block_open:
        yield _anthropic_sse({"type": "content_block_stop", "index": 0})
    for index, block in enumerate(blocks, start=int(block_open)):
        yield from _tool_block_events(index, block)
    # The prompt count is only known now, so it rides here rather than on
    # message_start; the SDKs fold it into the final message's usage.
    yield _anthropic_sse({
        "type": "message_delta",
        "delta": {"stop_reason": state.stop_reason, "stop_sequence": None},
        "usage": {"input_tokens": state.input_tokens, "output_tokens": state.output_tokens},
    })
    yield _anthropic_sse({"type": "message_stop"})


def anthropic_stream_error(message: str) -> str:
    """The Anthropic error event used once the SSE response has begun."""
    return _anthropic_sse({
        "type": "error",
        "error": {"type": "api_error", "message": message},
    })
