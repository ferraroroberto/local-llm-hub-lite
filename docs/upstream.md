# Upstream: local-llm-hub

Lite is a copy of [local-llm-hub](https://github.com/ferraroroberto/local-llm-hub) cut down to one computer and local models. The two share code, so a fix in local-llm-hub may apply here too.

## The watermark

The `[upstream]` table in `.fleet.toml` names the source repo, its branch and `synced_sha`: the last local-llm-hub commit accounted for here. Every local-llm-hub merge after it is pending until it is brought over or recorded as skipped. The fleet's `/upstream-sync` skill writes the table; do not edit it by hand.

`/upstream-sync --dry-run` lists the pending merges and classes each one as apply, adapt or skip. It leaves the table and the work tree alone; it only fetches local-llm-hub into the fetch-only git remote `upstream-sync`. Without `--dry-run`, the skill ports one item at a time and moves the watermark in the same PR.

## What Lite does not take

| Area | In Lite instead |
| --- | --- |
| Cloud CLI backends | Local backends only: `llama-server`, `whisper-server` and the opt-in Foundry Local runtime. |
| Image generation | Nothing. |
| Text to speech | Nothing: audio goes one way, speech to text. |
| Tracing | The in-memory observability ring and the hub log. |
| Multi-computer routing | One computer serves every model. |
| The Machines tab | The admin page has three tabs: Hub, Models and Playground. |
| Diagnostics | The Hub tab's health, stats, errors and log. |

A merge that only touches these areas is skipped, with the area as its reason. A merge that also touches something Lite has is adapted: the shared part comes over and the rest stays out.
