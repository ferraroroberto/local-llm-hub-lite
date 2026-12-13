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

## Ported by hand

The admin page is being brought up to local-llm-hub's in steps, each one ported from local-llm-hub's own files with every peer-machine, tracing and container call left out. These ports cover files, not merges, so they do not move the watermark: a later `/upstream-sync` still reviews the merges they came from and skips the parts already here.

| Piece | Lite files | From local-llm-hub at |
| --- | --- | --- |
| Shared rows, chips, header line, info sheet and wide split layout | `app_web/static/rows.js`, `app_web/static/rows.css` | `aa72a37` |
| Confirm dialog, used by Force stop | `app_web/static/confirm_dialog.js`, the `#confirmDialog` markup | `aa72a37` |
| Shared panel widgets: grouped lists, the row kebab, sheet labels | `app_web/static/panels.css` (the shared part only; tab-specific rules come with their tab) | `aa72a37` |
| Status tone map and chip | `app_web/static/styles.css` | `aa72a37` |
| The `action-row` and `row-menu` components | `app_web/static/_vendored/`, at the project-scaffolding sha in `.fleet.toml [vendored]` | `aa72a37` |
| Hub tab: the Serving glance with one swappable load sparkline, one Activity feed with a filter and a Requests / Errors scope, and the request, By model, server log and filters sheets; no services, trace or Langfuse parts, and a request's sheet shows its own facts instead of a trace | `app_web/static/hub.js`, the Hub pane and sheets in `app_web/static/index.html`, `app_web/static/hub.css`, `.glance-head` in `app_web/static/panels.css` | `aa72a37` |
| The glance's `summary` (totals and one median since start), carried in Lite's existing status read instead of a separate telemetry endpoint | `app_web/routers/hub.py`, `Observatory.overall_p50_ms` in `src/hub_observability.py` | `aa72a37` |
| Models tab: the Memory glance, read from Lite's resource reading for this computer's GPUs and RAM instead of a placement probe across machines; shared rows with one verb and a row menu; the model sheet and the wide detail pane; the model log tail. No placement chain or editor, failover, transcription dictionary or other machines | `app_web/static/models.js`, `app_web/static/models_memory.js`, `app_web/static/models.css`, `servingChip` in `app_web/static/serving_state.js`, the Models pane and `#modelSheet` in `app_web/static/index.html` | `aa72a37` |
| A manual Start and an on-demand load restart the idle window | `arm_idle_clock` in `src/on_demand.py`, the Start route in `app_web/routers/models.py` | `aa72a37` |
| Gzip for every response the hub serves, `/v1` and `/admin` alike, outermost and stream-safe, in place of the admin page's own gzip layer; each admin event stream opens with a comment frame so its head is not held back | `src/compression.py` (vendored), its registration in `src/server.py`, `sse_stream` in `app_web/routers/_helpers.py` | `aa72a37` |
| The admin page's ES modules bundled at start by a pinned esbuild and preloaded in one round trip; without Node or a good build the shell preloads the separate modules | `app_web/js_bundle.py` (vendored), its wiring in `app_web/server.py` and `app_web/routers/misc.py`, the bundle stamp in `src/static_versioning.py`, the `@modulepreload` marker in `app_web/static/index.html` | `aa72a37` |
| The last good models list painted at once on a relaunch, marked not confirmed until the live read lands, and forgotten on a sign-in prompt; the full hub's services copy has no Lite counterpart | `app_web/static/last_good.js`, `paintLastGoodModels` in `app_web/static/models.js`, `app_web/static/api.js` | `aa72a37` |
| A hidden tab closes the Hub tab's event streams and reopens them on return | `app_web/static/main.js` | `aa72a37` |

The full hub's script loader is not ported: it loads classic scripts (its chart and terminal libraries) on first use, and Lite's admin page has none; every Lite script is an ES module.
