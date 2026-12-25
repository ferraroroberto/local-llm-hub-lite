"""Prompt-token counting behind ``POST /v1/messages/count_tokens``.

llama-server owns the tokenizer, so the hub asks it: ``POST /apply-template``
renders the messages through the model's own chat template and
``POST /tokenize`` counts the rendered prompt. The messages and tool
definitions come from ``prepare_openai_call``, the translation ``/v1/messages``
sends, so the count is the ``usage.input_tokens`` that request would report.

A llama-server without ``/apply-template`` can only count the bare message
text, without tool definitions or calls; that answer carries ``exact: false``
and a ``warning``.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

import httpx
from fastapi import HTTPException

from src.http.http_client import get_sync_client
from src.process import on_demand as _on_demand
from src.process.model_registry import Model
from src.safe_files.safe_redact import redact
from src.translation.chat_translation import MessagesRequest, prepare_openai_call

logger = logging.getLogger(__name__)

# Stable slugs a client can branch on; ``warning`` carries the explanation.
METHOD_TEMPLATED = "llama_server_tokenizer"
METHOD_UNTEMPLATED = "llama_server_tokenizer_untemplated"

_UNTEMPLATED_WARNING = (
    "APPROXIMATE: this llama-server build has no /apply-template, so the message "
    "text was tokenized without the model's chat template and the real prompt "
    "is larger. Upgrade llama-server for an exact count."
)

# Neither call generates anything, so half a minute means a wedged backend.
_UPSTREAM_TIMEOUT_S = 30.0

# What a llama-server that predates /apply-template answers for it.
_NO_ROUTE_STATUSES = (404, 405, 501)


def _post(url: str, payload: Dict[str, Any]) -> httpx.Response:
    try:
        return get_sync_client().post(url, json=payload, timeout=_UPSTREAM_TIMEOUT_S)
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail=f"upstream {url} did not answer within {_UPSTREAM_TIMEOUT_S:g}s",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"upstream {url} unreachable: {redact(exc)}"
        ) from exc


def _read(response: httpx.Response, url: str, key: str, kind: type) -> Any:
    """``response``'s ``key``, or a 502 naming what the upstream sent instead."""
    if response.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"upstream {url} HTTP {response.status_code}: {response.text[:300]}",
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"upstream {url} returned non-JSON: {response.text[:200]!r}",
        ) from exc
    value = body.get(key) if isinstance(body, dict) else None
    if not isinstance(value, kind):
        raise HTTPException(status_code=502, detail=f"upstream {url} returned no {key}")
    return value


def _tokenize(root: str, text: str) -> int:
    # ``add_special`` mirrors what llama-server does for a real completion.
    url = f"{root}/tokenize"
    response = _post(url, {"content": text, "add_special": True})
    return len(_read(response, url, "tokens", list))


def _count(
    root: str, messages: List[Dict[str, Any]], extra: Dict[str, Any]
) -> Dict[str, Any]:
    url = f"{root}/apply-template"
    # ``extra`` changes what the template renders (thinking off, say).
    response = _post(url, {**extra, "messages": messages})
    if response.status_code in _NO_ROUTE_STATUSES:
        text = "\n".join(str(m["content"]) for m in messages)
        return {
            "input_tokens": _tokenize(root, text),
            "method": METHOD_UNTEMPLATED,
            "exact": False,
            "warning": _UNTEMPLATED_WARNING,
        }
    prompt = _read(response, url, "prompt", str)
    return {
        "input_tokens": _tokenize(root, prompt),
        "method": METHOD_TEMPLATED,
        "exact": True,
    }


def count_tokens(model: Model, req: MessagesRequest) -> Dict[str, Any]:
    """The ``count_tokens`` response body for ``req`` on a chat ``model``.

    Anthropic's ``input_tokens`` plus ``model``, ``backend``, ``method``,
    ``exact`` and, when ``exact`` is false, ``warning``. A cold on-demand
    model is loaded, because only its server has the tokenizer.
    """
    if not req.messages:
        raise HTTPException(status_code=400, detail="messages must not be empty")
    base_url, messages, extra = prepare_openai_call(model, req)
    # /apply-template and /tokenize hang off the server root, not off /v1.
    root = base_url.rstrip("/").removesuffix("/v1")
    with _on_demand.tracking(model):
        result = _count(root, messages, extra)
    # security-exempt: "tokens" here is a prompt length; the line logs a model name, a count and a flag, no credential
    logger.info(
        "/v1/messages/count_tokens model=%s -> input_tokens=%d exact=%s",
        req.model, result["input_tokens"], result["exact"],
    )
    return {"model": req.model, "backend": model.backend, **result}
