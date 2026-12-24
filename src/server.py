"""Local LLM hub (lite): Anthropic-compatible and OpenAI-compatible endpoints.

Each request resolves its `model` field against `config/models.yaml`
(by registry id, display_name, or alias) and routes to a local
llama-server backend (chat) or whisper-server (audio).

Two shapes exposed:
  * POST /v1/messages          - Anthropic shape (drop-in for the SDK)
  * POST /v1/messages/count_tokens - prompt size (``routes/token_counting.py``)
  * POST /v1/chat/completions  - OpenAI shape (passthrough/translation)
  * GET  /v1/models            - union of enabled names (both shapes)
  * GET  /healthz, /api/version - liveness + build identity (`health_routes.py`)

Caveats: local llama-server backends are text-only and 400 on image
input. Streaming: ``/v1/chat/completions`` proxies upstream SSE through;
``/v1/messages`` translates it into Anthropic events
(``routes/anthropic_messages.py``). Both strip ``<think>`` blocks.
"""

from __future__ import annotations

import logging
from contextlib import closing
from functools import partial
from typing import Any, Dict, Iterator, List, Optional, Union

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel

from src.http.auth_middleware import ParentBearerTokenMiddleware
from src.http.cors_policy import install_cors
from src.http.security_headers import SecurityHeadersMiddleware
from src.http.server_common import ensure_backend_ready_or_503 as _ensure_backend_ready
from src.http.server_common import resolve_model_or_400 as _resolve
from src.http.trace_id_middleware import TraceIdHeaderMiddleware
from src.http.webapp_config import current_auth_token
from src.observability.hub_log import install_root_handler
from src.observability.hub_observability import ObservatoryMiddleware, stamp_ctx_failure
from src.process import on_demand as _on_demand
from src.process.model_registry import Model, enabled_models
from src.translation.chat_translation import MessagesRequest, _run_openai_backend
from src.translation.openai_upstream import (
    UpstreamError,
    call_openai_chat,
    call_openai_chat_stream,
    clean_openai_response,
    iter_cleaned_sse,
)

from .audio.server_audio_asr import router as _audio_router
from .compression import StreamSafeGZipMiddleware
from .health_routes import health_router
from .host_profile import hub_bind_host, hub_port
from .routes.anthropic_errors import install_anthropic_error_handlers
from .routes.anthropic_messages import ClosingStreamingResponse
from .routes.anthropic_messages import stream_messages as _stream_messages
from .routes.token_counting import count_tokens as _count_tokens

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%H:%M:%S",
)
# Wire the in-memory ring handler so the admin webapp's Hub tab can tail
# both our logs and uvicorn's (access + error) without re-reading stdout.
install_root_handler()
logger = logging.getLogger(__name__)


# ---- FastAPI app ----

app = FastAPI(title="Local LLM Hub Lite", version="0.3.0")
# Errors raised on the Anthropic-shape routes serialise as Anthropic's
# {"type": "error", "error": {...}} envelope instead of FastAPI's
# {"detail": ...}, so the anthropic SDK's typed exceptions and
# retry logic behave against the hub as they do against the real API.
# Path-scoped: /v1/chat/completions keeps its existing shape.
install_anthropic_error_handlers(app)
# Observability middleware records every /v1/messages + /v1/chat/completions
# call into an in-memory ring read by the admin webapp's Hub tab. Volatile
# by design.
app.add_middleware(ObservatoryMiddleware)


# Bearer-token gate on the parent app. Loopback callers bypass; non-
# loopback callers must present the token (or be in the configured
# extra_allowlist). The /admin sub-app has its own copy of this
# middleware — its prefix is exempted here so a single auth boundary
# governs the whole process.
app.add_middleware(ParentBearerTokenMiddleware, get_token=current_auth_token)

# Frame, nosniff and referrer policy on every response, the /admin sub-app's and the SSE streams included.
app.add_middleware(SecurityHeadersMiddleware)

# X-Trace-Id contract — accept client-supplied UUID4 / hex in, echo a
# deterministic trace ID out. Pure-ASGI middleware; added last so it
# sits OUTERMOST.
app.add_middleware(TraceIdHeaderMiddleware)


# Expose the same WebappConfig to the parent app so the middleware can
# read ``extra_allowlist`` without re-loading on every request. The token
# is not taken from this snapshot: ``current_auth_token`` follows the file,
# so a rotation applies without a restart.
try:
    from src.http.webapp_config import load_webapp_config as _load_wcfg
    app.state.webapp_config = _load_wcfg()
except Exception as _exc:  # noqa: BLE001
    logger.warning("⚠️ could not load webapp_config: %s", _exc)

# CORS for browser-based clients — added LAST so it sits outside
# every layer above, including the bearer gate. A preflight OPTIONS
# carries no Authorization header by the browser's design, so it has to
# be answered here rather than 401'd downstream; real requests still
# travel the full stack and meet the gate unchanged. Loopback origins are
# allowed by default, extra origins are named in webapp_config.json, and
# a wildcard never ships — the policy and its rationale live in
# src/http/cors_policy.py.
install_cors(app, getattr(app.state, "webapp_config", None))

# Response compression, added after CORS so it is the outermost layer: an auth
# failure, a 304 or a preflight reply is bodyless and passes through unchanged.
# The middleware never compresses event streams, websockets or audio, so no
# path needs a bypass; it covers the mounted /admin sub-app and /v1 alike.
app.add_middleware(StreamSafeGZipMiddleware, bypass_paths=())


# Startup/shutdown handlers + the background resource sampler live in
# server_lifecycle.py — server.py stays app construction +
# route registration.
from src.http.server_lifecycle import register as _register_lifecycle  # noqa: E402
from src.http.server_lifecycle import start_mounted_app  # noqa: E402
from src.safe_files.safe_redact import redact

_register_lifecycle(app)


# Mount the admin sub-app at /admin. Done at import time so a fresh
# uvicorn workers picks it up; the sub-app has its own bearer-token
# middleware, separate from the parent hub.
def _mount_admin() -> None:
    # Guard against double-mount when the module is imported twice (e.g.
    # `python -m src.server` loads us as ``__main__`` and uvicorn then
    # re-imports as ``src.server`` to resolve the ``src.server:app``
    # spec).
    if any(getattr(r, "name", None) == "admin" for r in app.routes):
        return
    try:
        from app_web import create_app as _create_admin
        admin_app = _create_admin()
        admin_app.state.parent = app
        app.mount("/admin", admin_app, name="admin")
        app.on_event("startup")(partial(start_mounted_app, admin_app))
        logger.info("ℹ️ /admin sub-app mounted")
    except Exception as exc:  # noqa: BLE001
        logger.error("⚠️ /admin sub-app failed to mount: %s", exc)


_mount_admin()


@app.get("/", include_in_schema=False)
def root() -> Response:
    # Old landing page is gone — / now redirects to the admin webapp.
    return RedirectResponse(url="/admin/", status_code=307)


@app.get("/info", include_in_schema=False)
def info() -> Dict[str, Any]:
    return {
        "name": "Local LLM Hub Lite",
        "version": app.version,
        "description": "Local hub: Anthropic-shape + OpenAI-shape over llama-server backends.",
        "endpoints": {
            "health": "GET /health",
            "healthz": "GET /healthz",
            "version": "GET /api/version",
            "audio_health": "GET /v1/audio/health",
            "messages": "POST /v1/messages",
            "count_tokens": "POST /v1/messages/count_tokens",
            "chat_completions": "POST /v1/chat/completions",
            "models": "GET /v1/models",
            "docs": "GET /docs",
        },
        "models": sorted({m.display_name for m in enabled_models()}),
    }


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


# The fleet's standard liveness and build-identity routes; /health stays for its
# current callers. /healthz is exempt from the parent bearer gate, /api/version
# keeps it (loopback bypasses), so a remote caller needs the token for the build.
app.include_router(health_router(service="local-llm-hub-lite"))


@app.get("/v1/models")
def list_models() -> Dict[str, Any]:
    data = []
    for m in enabled_models():
        for name in m.all_names:
            data.append({
                "id": name,
                "object": "model",
                "owned_by": m.backend,
                "backend": m.backend,
            })
    return {"object": "list", "data": data}


def _reject_non_chat_backend(model: Model, requested_name: str) -> Optional[HTTPException]:
    """Return the 400 to raise when a chat route is hit with an ASR backend.

    The whisper backend doesn't serve chat completions; both chat routes
    (/v1/messages and /v1/chat/completions) reject it with the same
    "POST to the right audio endpoint instead" 400. Returns ``None`` for
    any chat-capable backend so the caller can fall through to its normal
    handling.
    """
    if model.backend == "whisper":
        return HTTPException(
            status_code=400,
            detail=(
                f"{requested_name!r} is an ASR backend, not a chat model. "
                f"POST audio to http://127.0.0.1:{model.port}/v1/audio/transcriptions instead."
            ),
        )
    return None


@app.post("/v1/messages")
def messages(req: MessagesRequest, request: Request) -> Response:
    model = _resolve(req.model)
    ctx = getattr(request.state, "obs_ctx", None)
    if ctx is not None:
        ctx.backend = model.backend
    logger.info(
        "/v1/messages model=%s backend=%s stream=%s",
        req.model, model.backend, req.stream,
    )

    if (reject := _reject_non_chat_backend(model, req.model)) is not None:
        raise reject
    if model.backend != "openai":
        raise HTTPException(status_code=500, detail=f"unknown backend {model.backend!r}")
    if req.stream:
        return _stream_messages(model, req, ctx)
    payload = _run_openai_backend(model, req)

    u = payload["usage"]
    if ctx is not None:
        ctx.in_tok = int(u["input_tokens"])
        ctx.out_tok = int(u["output_tokens"])
        ctx.stop_reason = str(payload.get("stop_reason") or "")
    logger.info(
        "<- in=%d out=%d stop=%s backend=%s",
        u["input_tokens"], u["output_tokens"],
        payload["stop_reason"], model.backend,
    )
    return JSONResponse(payload)


@app.post("/v1/messages/count_tokens")
def count_message_tokens(req: MessagesRequest, request: Request) -> Response:
    model = _resolve(req.model)
    ctx = getattr(request.state, "obs_ctx", None)
    if ctx is not None:
        # No token counts on the ring: nothing was generated or consumed.
        ctx.backend = model.backend
    if (reject := _reject_non_chat_backend(model, req.model)) is not None:
        raise reject
    if model.backend != "openai":
        raise HTTPException(status_code=500, detail=f"unknown backend {model.backend!r}")
    return JSONResponse(_count_tokens(model, req))


# ---- OpenAI-shape endpoint ----

class ChatCompletionRequest(BaseModel):
    model: str
    messages: List[Dict[str, Any]]
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    stream: bool = False
    stream_options: Optional[Dict[str, Any]] = None
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Union[str, Dict[str, Any]]] = None
    response_format: Optional[Dict[str, Any]] = None
    chat_template_kwargs: Optional[Dict[str, Any]] = None


def _build_openai_extra(model: Model, req: "ChatCompletionRequest") -> Dict[str, Any]:
    """Build the upstream payload overlay for an OpenAI-shape backend call.

    Seeds from the model's server-side ``inject_extra`` (e.g. the no-think
    alias's ``chat_template_kwargs``), then layers caller-sent fields on top
    so the caller always wins. Shared by the streaming and non-streaming
    ``openai`` backend paths so both build the same overlay the same way.
    """
    extra: Dict[str, Any] = dict(model.inject_extra or {})
    if req.tools is not None:
        extra["tools"] = req.tools
    if req.tool_choice is not None:
        extra["tool_choice"] = req.tool_choice
    if req.response_format is not None:
        extra["response_format"] = req.response_format
    if req.chat_template_kwargs is not None:
        extra["chat_template_kwargs"] = req.chat_template_kwargs
    return extra


def _stream_openai_passthrough(
    model: Model,
    req: "ChatCompletionRequest",
    ctx: Any,
) -> StreamingResponse:
    """Proxy llama-server SSE through the hub, stripping ``<think>`` blocks.

    The upstream already speaks OpenAI-compatible SSE. We re-emit each
    line verbatim except ``data:`` frames whose JSON payload we mutate
    to fold ``reasoning_content`` and remove ``<think>...</think>``
    spans (using a per-stream :class:`ThinkStripper` so a tag split
    across chunks is still recognised).
    """
    base_url = model.url
    if not base_url:
        raise HTTPException(status_code=500, detail="model has no url")
    extra = _build_openai_extra(model, req)
    # Here, not in the shared overlay: it only means something on a stream.
    if req.stream_options is not None:
        extra["stream_options"] = req.stream_options

    def event_stream() -> Iterator[str]:
        import json as _json

        usage: Dict[str, Any] = {}
        outcome: Dict[str, str] = {}
        try:
            # On-demand idle tracking: an on_demand model must not be
            # idle-unloaded while its stream is in flight. Entered here, not
            # before the response, so a stream that never starts pins nothing.
            with _on_demand.tracking(model), closing(call_openai_chat_stream(
                base_url,
                model=model.display_name,
                messages=req.messages,
                max_tokens=req.max_tokens,
                temperature=req.temperature,
                extra=extra or None,
            )) as raw, closing(iter_cleaned_sse(raw, usage, outcome)) as cleaned:
                for line in cleaned:
                    # Before the yield: a client that leaves on reading the
                    # error must not turn it into a plain disconnect.
                    if "error" in outcome:
                        stamp_ctx_failure(ctx, f"upstream stream error: {outcome['error']}")
                    yield line + "\n"
            if "finish_reason" not in outcome:
                stamp_ctx_failure(ctx, "upstream stream ended before the reply was complete")
            if ctx is not None and ctx.error_detail:
                logger.error("❌ /v1/chat/completions stream failed: %s", ctx.error_detail)
            # SSE record terminator after the final line. llama-server
            # already sends ``data: [DONE]``; the trailing blank line
            # closes the last event for strict SSE parsers.
            yield "\n"
        except UpstreamError as e:
            # The 200 is already sent, so the failure travels in-band.
            logger.error("❌ /v1/chat/completions stream failed: %s", e)
            stamp_ctx_failure(ctx, str(e))
            err = {
                "error": {
                    "message": str(e),
                    "type": "upstream_error",
                    "code": "upstream_error",
                }
            }
            yield "data: " + _json.dumps(err) + "\n\n"
            yield "data: [DONE]\n\n"
        except GeneratorExit:
            # A client may close on ``[DONE]``, before this generator is
            # exhausted: after a finish_reason it has the whole reply.
            if "finish_reason" not in outcome:
                logger.info("ℹ️ /v1/chat/completions client disconnected mid-stream")
                stamp_ctx_failure(ctx, "client disconnected mid-stream")
            raise
        finally:
            if ctx is not None:
                ctx.in_tok = int(usage.get("prompt_tokens", 0) or 0)
                ctx.out_tok = int(usage.get("completion_tokens", 0) or 0)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return ClosingStreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers=headers,
    )


@app.post("/v1/chat/completions")
def chat_completions(req: ChatCompletionRequest, request: Request) -> Response:
    model = _resolve(req.model)
    ctx = getattr(request.state, "obs_ctx", None)
    if ctx is not None:
        ctx.backend = model.backend
    logger.info(
        "/v1/chat/completions model=%s backend=%s stream=%s",
        req.model, model.backend, req.stream,
    )

    if model.backend == "openai":
        # On-demand lifecycle: a cold ``startup: on_demand`` local
        # backend is spawned here and the request blocks until it answers
        # (distinct 503 on load failure). No-op for eager rows.
        _ensure_backend_ready(model)

    if req.stream and model.backend == "openai":
        return _stream_openai_passthrough(model, req, ctx)
    if req.stream:
        # Non-openai backends don't have an SSE source; fall back to a
        # single non-streaming response. Logged so it's visible.
        logger.warning(
            "stream=true on backend=%s - returning non-streaming response",
            model.backend,
        )

    reject = _reject_non_chat_backend(model, req.model)
    if reject is not None:
        raise reject

    if model.backend == "openai":
        base_url = model.url
        if not base_url:
            raise HTTPException(status_code=500, detail="model has no url")
        extra = _build_openai_extra(model, req)
        # On-demand idle tracking — see _stream_openai_passthrough.
        try:
            with _on_demand.tracking(model):
                raw = call_openai_chat(
                    base_url,
                    model=model.display_name,
                    messages=req.messages,
                    max_tokens=req.max_tokens,
                    temperature=req.temperature,
                    extra=extra or None,
                )
        except UpstreamError as e:
            raise HTTPException(status_code=502, detail=redact(e))
        cleaned = clean_openai_response(raw)
        usage = cleaned.get("usage") or {}
        if ctx is not None:
            ctx.in_tok = int(usage.get("prompt_tokens", 0) or 0)
            ctx.out_tok = int(usage.get("completion_tokens", 0) or 0)
        # Passthrough of upstream response (already OpenAI-shape), with
        # <think>...</think> stripped from message.content and
        # reasoning_content folded into content when content is empty.
        return JSONResponse(cleaned)

    raise HTTPException(status_code=500, detail=f"unknown backend {model.backend!r}")


# ---- Audio routes (sibling module) ----
# The /v1/audio/transcriptions proxy lives in server_audio_asr.py — a plain
# APIRouter mounted here so the auth boundary and the observability
# middleware still cover it. See that module for the handler bodies.
app.include_router(_audio_router)


def main() -> None:
    import uvicorn

    from src.http.event_loop import LOOP_FACTORY
    uvicorn.run(
        "src.server:app",
        host=hub_bind_host(),
        port=hub_port(),
        reload=False,
        loop=LOOP_FACTORY,
    )


if __name__ == "__main__":
    main()
