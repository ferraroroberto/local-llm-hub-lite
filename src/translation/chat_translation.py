"""Chat-shape translation: request/response schemas and the Anthropic→OpenAI
bridge shared by the ``/v1/messages`` route in ``server.py``.

Holds the Pydantic schemas for the Anthropic ``/v1/messages`` shape,
``prepare_openai_call`` — the translation of an Anthropic-shape request (tools
included) into an OpenAI-shape call against a local llama-server backend — and
``_run_openai_backend``, which makes that call and shapes the buffered
response back. The streamed reply is ``routes/anthropic_messages.py``.

A leaf module with no dependency on ``server.py``'s ``app`` — mirrors
``server_common.py``'s reason for existing, so route modules (and this one)
can import each other without a circular import back into ``server.py``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import HTTPException
from pydantic import BaseModel

from src.process.model_registry import Model
from src.safe_files.safe_redact import redact
from src.translation.openai_upstream import (
    UpstreamError,
    anthropic_to_openai_messages,
    anthropic_tool_params,
    call_openai_chat,
    openai_to_anthropic_message,
)

# ---- shared content-block helpers (unchanged shape) ----

class ContentBlock(BaseModel):
    type: str
    text: Optional[str] = None
    # Anthropic image block: {"type": "image", "source": {"type": "base64",
    # "media_type": "image/png", "data": "<b64>"}} or {"type": "url",
    # "url": "https://..."}. Kept loose so the 400 below can name the block.
    source: Optional[Dict[str, Any]] = None
    # tool_use block (assistant turn).
    id: Optional[str] = None
    name: Optional[str] = None
    input: Optional[Dict[str, Any]] = None
    # tool_result block (user turn).
    tool_use_id: Optional[str] = None
    content: Optional[Union[str, List[Dict[str, Any]]]] = None
    is_error: Optional[bool] = None


class Message(BaseModel):
    role: str
    content: Union[str, List[ContentBlock]]


class MessagesRequest(BaseModel):
    model: str
    messages: List[Message]
    max_tokens: Optional[int] = None
    system: Optional[Union[str, List[ContentBlock]]] = None
    stream: bool = False
    temperature: Optional[float] = None
    metadata: Optional[Dict[str, Any]] = None
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Dict[str, Any]] = None


def _content_to_text(content: Union[str, List[ContentBlock]]) -> str:
    if isinstance(content, str):
        return content
    parts: List[str] = []
    for block in content:
        if block.type == "text" and block.text:
            parts.append(block.text)
    return "\n".join(parts)


def _system_to_text(system: Optional[Union[str, List[ContentBlock]]]) -> Optional[str]:
    if system is None:
        return None
    if isinstance(system, str):
        return system
    return _content_to_text(system) or None


# ---- routing ----

def _has_media(message: Message) -> bool:
    """True when a turn carries an image or document, tool results included."""
    if not isinstance(message.content, list):
        return False
    types = [block.type for block in message.content]
    for block in message.content:
        if isinstance(block.content, list):
            types.extend(inner.get("type") for inner in block.content)
    return any(t in ("image", "document") for t in types)


def prepare_openai_call(
    model: Model, req: MessagesRequest
) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """The upstream base URL, OpenAI-shape messages and extra parameters.

    The extra parameters are the model row's ``inject_extra`` plus the
    request's tools.

    Shared by the buffered and streaming replies and by the token count
    (``routes/token_counting.py``), so all load the backend and reject a
    request the same way, before anything is sent to the client.
    """
    # On-demand lifecycle: a cold ``startup: on_demand`` local backend
    # is spawned here and the request blocks until it answers (503 on load
    # failure) — same hook the OpenAI-shape route applies in server.py.
    from src.http.server_common import ensure_backend_ready_or_503
    ensure_backend_ready_or_503(model)
    base_url = model.url
    if not base_url:
        raise HTTPException(status_code=500, detail=f"model {model.id} has no url")
    if any(_has_media(m) for m in req.messages):
        raise HTTPException(
            status_code=400,
            detail=(
                f"backend {model.id!r} ({model.display_name}) is text-only. "
                "This hub serves local llama-server models only — send "
                "image/document requests elsewhere."
            ),
        )
    try:
        messages = anthropic_to_openai_messages(
            [m.model_dump() for m in req.messages],
            _system_to_text(req.system),
        )
        tool_params = anthropic_tool_params(req.tools, req.tool_choice)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return base_url, messages, {**(model.inject_extra or {}), **tool_params}


def _run_openai_backend(model: Model, req: MessagesRequest) -> Dict[str, Any]:
    base_url, messages, extra = prepare_openai_call(model, req)
    from src.process import on_demand as _on_demand
    try:
        with _on_demand.tracking(model):
            raw = call_openai_chat(
                base_url,
                model=model.display_name,
                messages=messages,
                max_tokens=req.max_tokens,
                temperature=req.temperature,
                extra=extra,
            )
        return openai_to_anthropic_message(raw, req.model)
    except UpstreamError as e:
        raise HTTPException(status_code=502, detail=redact(e))
