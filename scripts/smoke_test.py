"""End-to-end smoke test — requires a running hub (and live backends for local models).

Usage (in two terminals):

    # Terminal 1
    .venv\\Scripts\\python -m src.run_backend hub

    # Terminal 2
    .venv\\Scripts\\python scripts/smoke_test.py

Loops over every chat model enabled for this host via raw /v1/messages
(Anthropic shape, routed through the hub to the local llama-server backend).

Any model whose backend is not reachable is skipped with a warning rather
than failed — this is a smoke test, not a coverage gate.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.host_profile import hub_port  # noqa: E402
from src.process import backend_process as lp  # noqa: E402
from src.process.model_registry import enabled_models  # noqa: E402

BASE_URL = f"http://127.0.0.1:{hub_port()}"


def via_raw_http(model_name: str) -> str:
    log.info("-> POST /v1/messages  model=%s", model_name)
    r = httpx.post(
        f"{BASE_URL}/v1/messages",
        json={
            "model": model_name,
            "max_tokens": 64,
            "messages": [{"role": "user", "content": "Reply with exactly: pong"}],
        },
        timeout=300.0,
        trust_env=False,
    )
    r.raise_for_status()
    body = r.json()
    text = body["content"][0]["text"] if body.get("content") else ""
    log.info("   model=%s  usage=%s", body.get('model'), body.get('usage'))
    log.info("   text=%r", text)
    return text


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        httpx.get(f"{BASE_URL}/health", timeout=5.0, trust_env=False).raise_for_status()
    except Exception as e:
        log.error("hub not reachable at %s: %s", BASE_URL, e)
        log.error("start it with: .venv\\Scripts\\python -m src.run_backend hub")
        return 1

    failures: list[str] = []
    skipped: list[str] = []
    passed: list[str] = []

    for m in enabled_models():
        if m.backend == "whisper":
            log.info("[skip] %s — audio backend, not a chat model", m.display_name)
            skipped.append(m.display_name)
            continue
        if m.backend == "openai" and not lp.is_reachable(m):
            log.info("[skip] %s — backend on :%s not reachable", m.display_name, m.port)
            skipped.append(m.display_name)
            continue
        log.info("\n=== %s (%s) ===", m.display_name, m.backend)
        try:
            t = via_raw_http(m.display_name)
            if not t:
                failures.append(f"{m.display_name}: empty response")
                continue
            passed.append(m.display_name)
        except Exception as e:
            failures.append(f"{m.display_name}: {e}")

    log.info("\n---- summary ----")
    log.info("  passed : %d — %s", len(passed), ', '.join(passed) or '(none)')
    log.info("  skipped: %d — %s", len(skipped), ', '.join(skipped) or '(none)')
    log.info("  failed : %d", len(failures))
    for f in failures:
        log.info("    - %s", f)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
