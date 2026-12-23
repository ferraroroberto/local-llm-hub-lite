"""The streaming half of ``POST /v1/messages`` (``stream: true``).

``server.py`` owns the route and the buffered reply; this module owns the
streaming response and its lifecycle. ``chat_translation.py`` prepares the
upstream call for both, ``translation/anthropic_sse.py`` shapes the events.
"""

from __future__ import annotations

import logging
from contextlib import closing
from typing import Any, Dict, Iterator, List

import anyio
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from src.observability.hub_observability import stamp_ctx_failure
from src.process import on_demand as _on_demand
from src.process.model_registry import Model
from src.translation.chat_translation import MessagesRequest, prepare_openai_call
from src.translation.openai_upstream import (
    UpstreamError,
    call_openai_chat_stream,
    iter_cleaned_sse,
)

from ..translation.anthropic_sse import (
    AnthropicStreamState,
    anthropic_stream_error,
    iter_openai_anthropic_sse,
)

logger = logging.getLogger(__name__)

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ClosingStreamingResponse(StreamingResponse):
    """Close a synchronous stream when the response ends, however it ends.

    Starlette stops iterating on a client disconnect without closing the
    generator, which would leave the llama-server connection generating and
    an on-demand model pinned as busy until garbage collection.
    """

    def __init__(self, content: Iterator[str], **kwargs: Any) -> None:
        self._content_to_close = content
        super().__init__(content, **kwargs)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Shielded: a disconnect cancels this task, and the cleanup must
            # still finish.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(self._content_to_close.close)


def _event_stream(
    model: Model,
    req: MessagesRequest,
    base_url: str,
    messages: List[Dict[str, Any]],
    extra: Dict[str, Any],
    ctx: Any,
) -> Iterator[str]:
    state = AnthropicStreamState(req.model)
    try:
        with _on_demand.tracking(model):
            with closing(call_openai_chat_stream(
                base_url,
                model=model.display_name,
                messages=messages,
                max_tokens=req.max_tokens,
                temperature=req.temperature,
                extra={**extra, "stream_options": {"include_usage": True}},
            )) as raw, closing(iter_cleaned_sse(raw)) as cleaned:
                yield from iter_openai_anthropic_sse(cleaned, state)
    except UpstreamError as e:
        # The 200 is already sent, so the failure travels in-band.
        logger.error("❌ /v1/messages stream failed: %s", e)
        stamp_ctx_failure(ctx, str(e))
        yield anthropic_stream_error(str(e))
    except GeneratorExit:
        # Only an unfinished stream is closed this way.
        logger.info("ℹ️ /v1/messages stream closed before the end: client disconnected")
        stamp_ctx_failure(ctx, "client disconnected mid-stream")
        raise
    finally:
        if ctx is not None:
            ctx.in_tok = state.input_tokens
            ctx.out_tok = state.output_tokens
            ctx.stop_reason = state.stop_reason
        logger.info(
            "<- stream in=%d out=%d stop=%s backend=%s",
            state.input_tokens, state.output_tokens,
            state.stop_reason or "none", model.backend,
        )


def stream_messages(model: Model, req: MessagesRequest, ctx: Any) -> StreamingResponse:
    """Answer a chat-capable ``model`` with Anthropic Messages SSE."""
    if not req.messages:
        raise HTTPException(status_code=400, detail="messages must not be empty")
    # Before the response starts, so a bad request or a model that will not
    # load is a real HTTP status rather than an event on a 200.
    base_url, messages, extra = prepare_openai_call(model, req)
    return ClosingStreamingResponse(
        _event_stream(model, req, base_url, messages, extra, ctx),
        media_type="text/event-stream",
        headers=dict(_SSE_HEADERS),
    )
