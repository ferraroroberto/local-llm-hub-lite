"""Adapter to call an OpenAI-compatible upstream (e.g. llama-server).

Used by the hub when routing to a local llama-server backend. Helpers:

- ``call_openai_chat()``: POST {base_url}/chat/completions, return dict.
- ``call_openai_chat_stream()``: POST with ``stream: true``, yield raw
  SSE byte chunks from the upstream (used to proxy SSE through the hub
  without translating shapes).
- ``anthropic_to_openai_messages()`` / ``anthropic_tool_params()``: the
  request half of the Anthropic bridge, tool blocks and definitions included.
- ``openai_to_anthropic_message()``: shape the response into an Anthropic
  ``/v1/messages`` response body; ``anthropic_tool_use_block()`` turns one
  upstream tool call into a ``tool_use`` block.
- ``strip_think_blocks()`` / ``ThinkStripper``: scrub ``<think>...``
  ``</think>`` segments from text or from streamed deltas, with carry
  over so a tag split across SSE chunks is still cleaned correctly.
- ``clean_openai_response()`` / ``clean_openai_chunk()``: in-place
  cleanup that folds ``reasoning_content`` into ``content`` when the
  upstream emits the answer in the reasoning channel, and strips any
  ``<think>`` tags left in ``content`` (Qwen3-style models when run
  with ``--reasoning-format none``).
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, Iterator, List, Optional, Set

import httpx

from src.http.http_client import get_sync_client


class UpstreamError(RuntimeError):
    pass


def _tool_result_text(block: Dict[str, Any]) -> str:
    """A ``tool_result`` as the string an OpenAI ``tool`` message takes.

    OpenAI has no ``is_error`` flag, so a failed call says so in the text.
    Raises ``ValueError`` on a nested block that is not text.
    """
    content = block.get("content") or ""
    if not isinstance(content, str):
        other = sorted({str(b.get("type")) for b in content if b.get("type") != "text"})
        if other:
            raise ValueError(
                f"tool_result content blocks of type {', '.join(other)} are "
                "not supported: send text"
            )
        content = "\n".join(str(b.get("text") or "") for b in content)
    return f"Error: {content}" if block.get("is_error") else content


def anthropic_to_openai_messages(
    messages: List[Dict[str, Any]],
    system: Optional[str],
) -> List[Dict[str, Any]]:
    """Translate Anthropic message blocks into OpenAI-shape messages.

    ``tool_use`` blocks become their turn's ``tool_calls``. Each
    ``tool_result`` block becomes its own ``tool`` message, placed before any
    text of the same turn so it still follows the call it answers. Images and
    documents are refused by the caller before this runs.

    Raises ``ValueError`` on a tool block that cannot be translated.
    """
    out: List[Dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if not isinstance(content, list):
            out.append({"role": role, "content": content or ""})
            continue
        parts: List[str] = []
        calls: List[Dict[str, Any]] = []
        results: List[Dict[str, Any]] = []
        for block in content:
            btype = block.get("type")
            if btype == "text" and block.get("text"):
                parts.append(block["text"])
            elif btype == "tool_use":
                if not block.get("id") or not block.get("name"):
                    raise ValueError("a tool_use block needs an 'id' and a 'name'")
                arguments = json.dumps(block.get("input") or {}, ensure_ascii=False)
                calls.append({
                    "id": block["id"],
                    "type": "function",
                    "function": {"name": block["name"], "arguments": arguments},
                })
            elif btype == "tool_result":
                if not block.get("tool_use_id"):
                    raise ValueError("a tool_result block needs a 'tool_use_id'")
                results.append({
                    "role": "tool",
                    "tool_call_id": block["tool_use_id"],
                    "content": _tool_result_text(block),
                })
        out.extend(results)
        text = "\n".join(parts)
        if calls:
            out.append({"role": role, "content": text, "tool_calls": calls})
        elif text or not results:
            # An empty user turn after tool results reads as a new prompt.
            out.append({"role": role, "content": text})
    return out


def anthropic_tool_params(
    tools: Optional[List[Dict[str, Any]]],
    tool_choice: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """llama-server parameters for a request's ``tools`` and ``tool_choice``.

    llama-server does not enforce a forced call (``required`` or a named
    function can come back as prose), so those choices raise ``ValueError``
    rather than being accepted and ignored. ``none`` sends no definitions:
    with them in the prompt and call parsing off, the model writes a tool
    call out as text.
    """
    choice = tool_choice or {"type": "auto"}
    kind = choice.get("type")
    if kind in ("any", "tool"):
        raise ValueError(
            f"tool_choice type {kind!r} is not supported: the local backend "
            'cannot force a tool call. Send {"type": "auto"} or {"type": "none"}.'
        )
    if kind not in ("auto", "none"):
        raise ValueError(f"unsupported tool_choice type {kind!r}")
    if kind == "none" or not tools:
        return {}
    functions: List[Dict[str, Any]] = []
    for tool in tools:
        name = tool.get("name")
        schema = tool.get("input_schema")
        if not name or not isinstance(schema, dict):
            raise ValueError(
                f"tool {name!r} needs a 'name' and an 'input_schema' object: "
                "Anthropic's built-in tools have no local equivalent"
            )
        function: Dict[str, Any] = {"name": name, "parameters": schema}
        if tool.get("description"):
            function["description"] = tool["description"]
        functions.append({"type": "function", "function": function})
    params: Dict[str, Any] = {"tools": functions}
    if choice.get("disable_parallel_tool_use"):
        params["parallel_tool_calls"] = False
    return params


def call_openai_chat(
    base_url: str,
    model: str,
    messages: List[Dict[str, Any]],
    *,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    timeout: float = 600.0,
    extra: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload: Dict[str, Any] = {"model": model, "messages": messages}
    if max_tokens is not None:
        payload["max_tokens"] = int(max_tokens)
    if temperature is not None:
        payload["temperature"] = float(temperature)
    if extra:
        payload.update(extra)
    try:
        r = get_sync_client().post(url, json=payload, headers=headers, timeout=timeout)
    except httpx.HTTPError as e:
        raise UpstreamError(f"upstream {url} unreachable: {e}") from e
    if r.status_code >= 400:
        raise UpstreamError(f"upstream {url} HTTP {r.status_code}: {r.text[:500]}")
    try:
        return r.json()
    except Exception as e:
        raise UpstreamError(f"upstream returned non-JSON: {r.text[:200]!r}") from e


def call_openai_chat_stream(
    base_url: str,
    model: str,
    messages: List[Dict[str, Any]],
    *,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    timeout: float = 600.0,
    extra: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Iterator[str]:
    """POST with ``stream: true`` and yield SSE *lines* from the upstream.

    Each yielded item is a single line of the SSE body (without the
    trailing ``\\n``). The caller re-emits these as ``line + "\\n"``
    plus the SSE record terminator. Lines may be empty (record
    separators), comments (``: keepalive``), or ``data: ...`` payloads.
    Yields nothing extra after the upstream closes — callers are
    responsible for ensuring a final ``data: [DONE]`` if the upstream
    didn't already send one (llama-server does).
    """
    url = base_url.rstrip("/") + "/chat/completions"
    payload: Dict[str, Any] = {"model": model, "messages": messages, "stream": True}
    if max_tokens is not None:
        payload["max_tokens"] = int(max_tokens)
    if temperature is not None:
        payload["temperature"] = float(temperature)
    if extra:
        payload.update(extra)
    req_headers = {"Accept": "text/event-stream", **(headers or {})}
    try:
        with get_sync_client().stream(
            "POST", url, json=payload, headers=req_headers, timeout=timeout
        ) as r:
            if r.status_code >= 400:
                body = r.read().decode("utf-8", errors="replace")
                raise UpstreamError(
                    f"upstream {url} HTTP {r.status_code}: {body[:500]}"
                )
            for line in r.iter_lines():
                yield line
    except httpx.HTTPError as e:
        raise UpstreamError(f"upstream {url} unreachable: {e}") from e


# -----------------------------------------------------------------------
# Thinking / reasoning cleanup
# -----------------------------------------------------------------------
#
# Qwen3-style models (and others) emit chain-of-thought between
# ``<think>`` and ``</think>`` tags when run with
# ``--reasoning-format none``. OpenAI-shape clients (e.g. openClaw's
# vllm provider) only read ``message.content`` / ``delta.content`` and
# don't know what to do with raw thinking text — it pollutes tool
# decisions and confuses downstream parsers. We strip those blocks
# server-side so callers see only the final answer.
#
# When the upstream uses ``--reasoning-format deepseek`` (the default
# in some llama.cpp builds), the thinking lands in
# ``message.reasoning_content`` instead. If ``content`` is empty we
# fold ``reasoning_content`` into ``content`` so the caller still gets
# *something* — better than an empty response.

_THINK_RE = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN_RE = re.compile(r"<think\b[^>]*>", re.IGNORECASE)


def strip_think_blocks(text: str) -> str:
    """Remove ``<think>...</think>`` segments from a complete string.

    A block that never closes (``max_tokens`` ran out mid-thinking) is
    dropped from its opening tag to the end, as
    :meth:`ThinkStripper.flush` does, so a reply does not depend on
    ``stream``.

    Used for non-streaming responses where we have the full content in
    one shot. For streaming, use :class:`ThinkStripper` instead — it
    keeps a buffer so a tag split across SSE chunks still gets stripped.
    """
    if not text:
        return text
    text = _THINK_RE.sub("", text)
    unterminated = _THINK_OPEN_RE.search(text)
    return text[: unterminated.start()] if unterminated else text


class ThinkStripper:
    """Stateful filter that removes ``<think>...</think>`` from a stream.

    Maintains a small buffer so a tag straddling two upstream chunks is
    still recognised. The contract:

    - ``feed(chunk)`` returns the safe-to-emit prefix from this chunk
      (after concatenation with any retained buffer).
    - ``flush()`` returns whatever's left when the stream closes —
      only the bytes we held back waiting to see if a tag would form.

    Three internal modes:

    - ``out``: outside any think block. We retain a small tail (up to
      ``len('<think')``) in case a partial tag appears at the end.
    - ``in``: inside a think block. We discard everything until we see
      a closing ``</think>``.
    - ``in_tail``: inside a think block, retaining a short tail so a
      ``</think>`` split across chunks is recognised.
    """

    _OPEN_PREFIX_MAX = len("<think")
    _CLOSE_PREFIX_MAX = len("</think")

    def __init__(self) -> None:
        self._buf = ""
        self._mode = "out"  # "out" | "in"

    def feed(self, chunk: str) -> str:
        if not chunk and not self._buf:
            return ""
        self._buf += chunk
        out_parts: List[str] = []
        while True:
            if self._mode == "out":
                m = _THINK_OPEN_RE.search(self._buf)
                if m is not None:
                    out_parts.append(self._buf[: m.start()])
                    self._buf = self._buf[m.end():]
                    self._mode = "in"
                    continue
                # No full open tag. If a ``<`` appears within the last
                # ``_OPEN_PREFIX_MAX`` chars, retain from that ``<``
                # onward — it might be the start of a split open tag.
                # Otherwise emit everything.
                tail_len = self._OPEN_PREFIX_MAX
                tail_start = max(0, len(self._buf) - tail_len)
                lt_in_tail = self._buf.find("<", tail_start)
                if lt_in_tail >= 0:
                    out_parts.append(self._buf[:lt_in_tail])
                    self._buf = self._buf[lt_in_tail:]
                else:
                    out_parts.append(self._buf)
                    self._buf = ""
                break
            # mode == "in"
            close_idx = self._buf.lower().find("</think>")
            if close_idx >= 0:
                self._buf = self._buf[close_idx + len("</think>"):]
                self._mode = "out"
                continue
            # No close tag yet. Retain a tail so a split close tag is
            # still recognised; drop everything before it (still
            # thinking).
            keep_from = max(0, len(self._buf) - self._CLOSE_PREFIX_MAX)
            self._buf = self._buf[keep_from:]
            break
        return "".join(out_parts)

    def flush(self) -> str:
        # If we're outside any think block, anything we held back was
        # an innocent ``<...`` lookalike — emit it verbatim.
        # If we're inside a block at end-of-stream, drop the buffer:
        # the upstream cut off mid-thinking, no answer to recover.
        out = self._buf if self._mode == "out" else ""
        self._buf = ""
        return out


def _fold_reasoning_into_content(message: Dict[str, Any]) -> None:
    """If ``content`` is empty but ``reasoning_content`` isn't, swap them.

    Mutates ``message`` in place. Used for non-streaming responses;
    the streaming fold lives in :func:`clean_openai_chunk`.
    """
    content = message.get("content")
    reasoning = message.get("reasoning_content")
    if (not content) and reasoning:
        message["content"] = reasoning
        message["reasoning_content"] = ""


def clean_openai_response(resp: Dict[str, Any]) -> Dict[str, Any]:
    """Strip ``<think>`` blocks and fold reasoning_content for non-stream.

    Returns ``resp`` (mutated) for chaining. Safe to call on any
    OpenAI-shape chat completion dict; no-op on shapes that don't
    contain ``choices``.
    """
    for choice in resp.get("choices") or []:
        msg = choice.get("message")
        if not isinstance(msg, dict):
            continue
        _fold_reasoning_into_content(msg)
        content = msg.get("content")
        if isinstance(content, str):
            msg["content"] = strip_think_blocks(content)
    return resp


def clean_openai_chunk(
    chunk: Dict[str, Any],
    strippers: Dict[int, ThinkStripper],
    content_seen: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    """Apply think-strip + reasoning fold to a single SSE chunk dict.

    ``strippers`` is a per-stream cache keyed by ``choice.index`` so a
    ``<think>`` tag spanning multiple chunks is still recognised.
    ``content_seen`` is the per-stream set of choice indexes that have
    already produced a real ``content`` delta; pass the same set for every
    chunk of one stream. Mutates and returns ``chunk``.
    """
    if content_seen is None:
        content_seen = set()
    for choice in chunk.get("choices") or []:
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            continue
        idx = int(choice.get("index", 0) or 0)
        # llama-server with --reasoning-format=deepseek emits
        # ``reasoning_content`` deltas separately; OpenAI-shape clients
        # ignore them. Fold such a delta into ``content`` only until the
        # choice has produced a real content delta. A stream cannot know
        # ahead whether content will follow, so unlike the non-stream path
        # (which folds only when the final content is empty) reasoning that
        # arrives before the answer is still folded; registry rows avoid
        # that with ``--reasoning-format none``.
        if delta.get("content"):
            content_seen.add(idx)
        elif delta.get("reasoning_content") and idx not in content_seen:
            delta["content"] = delta["reasoning_content"]
            delta["reasoning_content"] = ""
        text = delta.get("content")
        if isinstance(text, str) and text:
            stripper = strippers.get(idx)
            if stripper is None:
                stripper = ThinkStripper()
                strippers[idx] = stripper
            delta["content"] = stripper.feed(text)
    return chunk


def _flush_stripper_chunks(
    strippers: Dict[int, ThinkStripper],
    meta: Optional[Dict[str, Any]],
) -> Iterator[str]:
    """Yield one synthetic content-delta SSE line per choice with a
    non-empty ``flush()`` tail. ``flush()`` is idempotent (empty after the
    first call), so calling this more than once on the same strippers is
    safe — already-flushed choices simply contribute nothing."""
    for idx, stripper in strippers.items():
        tail = stripper.flush()
        if not tail:
            continue
        chunk: Dict[str, Any] = dict(meta or {})
        chunk["choices"] = [{"index": idx, "delta": {"content": tail}, "finish_reason": None}]
        yield "data: " + json.dumps(chunk, ensure_ascii=False)


def iter_cleaned_sse(
    raw_lines: Iterator[str],
    usage: Optional[Dict[str, Any]] = None,
    outcome: Optional[Dict[str, str]] = None,
) -> Iterator[str]:
    """Filter raw SSE lines, applying think-strip to ``data:`` payloads.

    Yields cleaned SSE lines (without trailing newline). The caller is
    responsible for joining lines back with ``\\n`` (each line + ``\\n``
    is the wire format).

    Each choice's :class:`ThinkStripper` retains up to ``len('<think')``
    bytes against a tag split across chunks (see its docstring); that tail
    must be flushed once the stream ends or it is silently dropped. Flushed
    on whichever comes first: the chunk whose choice carries a
    ``finish_reason`` (merged into that choice's own delta), or — if the
    upstream never sends one — the ``[DONE]`` sentinel / raw-line exhaustion
    (emitted as one extra synthetic chunk per choice).

    ``usage``, when given, is filled with the stream's token counts if a chunk
    carries them, so the caller can record what it forwarded. ``outcome``,
    when given, gets ``error`` (reported in-band) and ``finish_reason`` as they
    pass, so the caller can tell a failed stream from a complete one.
    """
    strippers: Dict[int, ThinkStripper] = {}
    content_seen: Set[int] = set()
    last_meta: Optional[Dict[str, Any]] = None
    for line in raw_lines:
        if not line.startswith("data:"):
            yield line
            continue
        payload = line[len("data:"):].lstrip()
        if payload == "[DONE]":
            yield from _flush_stripper_chunks(strippers, last_meta)
            yield line
            continue
        if payload == "":
            yield line
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            # Not JSON we recognise — pass through unchanged. Better to
            # forward an oddly shaped line than to drop it silently.
            yield line
            continue
        clean_openai_chunk(obj, strippers, content_seen)
        if usage is not None and obj.get("usage"):
            usage.update(obj["usage"])
        if outcome is not None:
            if obj.get("error"):
                outcome["error"] = str(obj["error"])[:500]
            for choice in obj.get("choices") or []:
                if choice.get("finish_reason"):
                    outcome["finish_reason"] = str(choice["finish_reason"])
        last_meta = {k: obj[k] for k in ("id", "object", "created", "model") if k in obj}
        for choice in obj.get("choices") or []:
            if not choice.get("finish_reason"):
                continue
            idx = int(choice.get("index", 0) or 0)
            stripper = strippers.get(idx)
            if stripper is None:
                continue
            tail = stripper.flush()
            if not tail:
                continue
            delta = choice.get("delta")
            if not isinstance(delta, dict):
                delta = {}
                choice["delta"] = delta
            delta["content"] = (delta.get("content") or "") + tail
        yield "data: " + json.dumps(obj, ensure_ascii=False)
    # Defensive: upstream closed without ever sending [DONE].
    yield from _flush_stripper_chunks(strippers, last_meta)


def openai_response_text(resp: Dict[str, Any]) -> str:
    """Extract assistant text from an OpenAI chat completion.

    Strips ``<think>`` blocks and falls back to ``reasoning_content``
    if ``content`` is empty.
    """
    choices = resp.get("choices") or []
    if not choices:
        return ""
    msg = choices[0].get("message") or {}
    text = msg.get("content") or ""
    if not text:
        # Qwen3-family reasoning models put the answer in reasoning_content
        # when --jinja is on and the client doesn't opt out of thinking.
        text = msg.get("reasoning_content") or ""
    return strip_think_blocks(text)


STOP_MAP = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "content_filter": "end_turn",
}


def anthropic_tool_use_block(
    call_id: Optional[str], name: Optional[str], arguments: Any, finish: str
) -> Dict[str, Any]:
    """One upstream tool call as an Anthropic ``tool_use`` block.

    Raises :class:`UpstreamError` on a call with no name or unreadable
    arguments: an empty ``input`` in their place is a call the client would run.
    """
    if not name:
        raise UpstreamError("upstream tool call carries no function name")
    cut = " (the reply hit max_tokens)" if finish == "length" else ""
    try:
        parsed = json.loads(arguments or "{}")
    except (TypeError, ValueError) as e:
        raise UpstreamError(
            f"upstream tool call {name!r} has unparseable arguments{cut}: {e}"
        ) from e
    if not isinstance(parsed, dict):
        raise UpstreamError(
            f"upstream tool call {name!r} arguments are not a JSON object{cut}"
        )
    return {
        "type": "tool_use",
        "id": call_id or f"toolu_{uuid.uuid4().hex[:24]}",
        "name": name,
        "input": parsed,
    }


def anthropic_stop_reason(finish: str, called_tool: bool) -> str:
    """Anthropic's ``stop_reason``. The calls themselves decide ``tool_use``:
    a client told ``tool_use`` with no block waits for a call that is not there.
    """
    if called_tool:
        return "tool_use"
    reason = STOP_MAP.get(finish, "end_turn")
    return "end_turn" if reason == "tool_use" else reason


def openai_to_anthropic_message(
    resp: Dict[str, Any], requested_model: str
) -> Dict[str, Any]:
    """Shape an OpenAI chat completion into an Anthropic ``/v1/messages`` body.

    llama-server reports no prompt-cache accounting, so the two cache usage
    fields are always zero; they stay on the wire because the real API
    always sends them.

    Raises :class:`UpstreamError` on a tool call that cannot be translated.
    """
    usage = resp.get("usage") or {}
    choice = (resp.get("choices") or [{}])[0]
    finish = choice.get("finish_reason") or "stop"
    message = choice.get("message") or {}
    calls = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        calls.append(anthropic_tool_use_block(
            call.get("id"), function.get("name"), function.get("arguments"), finish
        ))
    if calls:
        # Beside a call, empty content is normal: no reasoning fallback, and
        # the blank lines a stripped think block leaves are not a text block.
        text = strip_think_blocks(message.get("content") or "")
        content = [{"type": "text", "text": text}] if text.strip() else []
    else:
        content = [{"type": "text", "text": openai_response_text(resp)}]
    return {
        "id": f"msg_{uuid.uuid4().hex[:24]}",
        "type": "message",
        "role": "assistant",
        "content": content + calls,
        "model": requested_model,
        "stop_reason": anthropic_stop_reason(finish, bool(calls)),
        "stop_sequence": None,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens", 0) or 0),
            "output_tokens": int(usage.get("completion_tokens", 0) or 0),
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }
