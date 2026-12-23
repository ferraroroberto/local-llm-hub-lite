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
| Shared rows, chips, header line, info sheet and wide split layout | `app_web/static/shared/rows.js`, `app_web/static/styles/rows.css` | `aa72a37` |
| Confirm dialog, used by Force stop | `app_web/static/shared/confirm_dialog.js`, the `#confirmDialog` markup | `aa72a37` |
| Shared panel widgets: grouped lists, the row kebab, sheet labels | `app_web/static/styles/panels.css` (the shared part only; tab-specific rules come with their tab) | `aa72a37` |
| Status tone map and chip | `app_web/static/styles/styles.css` | `aa72a37` |
| The `action-row` and `row-menu` components | `app_web/static/_vendored/`, at the project-scaffolding sha in `.fleet.toml [vendored]` | `aa72a37` |
| Hub tab: the Serving glance with one swappable load sparkline, one Activity feed with a filter and a Requests / Errors scope, and the request, By model, server log and filters sheets; no services, trace or Langfuse parts, and a request's sheet shows its own facts instead of a trace | `app_web/static/hub/hub.js`, the Hub pane and sheets in `app_web/static/index.html`, `app_web/static/styles/hub.css`, `.glance-head` in `app_web/static/styles/panels.css` | `aa72a37` |
| The glance's `summary` (totals and one median since start), carried in Lite's existing status read instead of a separate telemetry endpoint | `app_web/routers/hub.py`, `Observatory.overall_p50_ms` in `src/observability/hub_observability.py` | `aa72a37` |
| Models tab: the Memory glance, read from Lite's resource reading for this computer's GPUs and RAM instead of a placement probe across machines; shared rows with one verb and a row menu; the model sheet and the wide detail pane; the model log tail. No placement chain or editor, failover, transcription dictionary or other machines | `app_web/static/models/models.js`, `app_web/static/models/models_memory.js`, `app_web/static/styles/models.css`, `servingChip` in `app_web/static/models/serving_state.js`, the Models pane and `#modelSheet` in `app_web/static/index.html` | `aa72a37` |
| Play tab: one mode switch over a composer and its result, side by side on a wide window, each mode keeping its own request and last result; the mode remembered on this device; the vendored segmented max-tokens presets; a log pane on the card's own surface rather than the true-black inset. Lite's two modes are Chat and Transcribe: no image, speech or decide mode, and no chat attachment | `app_web/static/playground/playground.js`, `app_web/static/styles/play.css`, the Play pane in `app_web/static/index.html`, the `transcribe_models` list in `app_web/routers/playground.py` | `aa72a37` |
| A manual Start and an on-demand load restart the idle window | `arm_idle_clock` in `src/process/on_demand.py`, the Start route in `app_web/routers/models.py` | `aa72a37` |
| Gzip for every response the hub serves, `/v1` and `/admin` alike, outermost and stream-safe, in place of the admin page's own gzip layer; each admin event stream opens with a comment frame so its head is not held back | `src/compression.py` (vendored), its registration in `src/server.py`, `sse_stream` in `app_web/routers/_helpers.py` | `aa72a37` |
| The admin page's ES modules bundled at start by a pinned esbuild and preloaded in one round trip; without Node or a good build the shell preloads the separate modules | `app_web/js_bundle.py` (vendored), its wiring in `app_web/server.py` and `app_web/routers/misc.py`, the bundle stamp in `src/http/static_versioning.py`, the `@modulepreload` marker in `app_web/static/index.html` | `aa72a37` |
| The last good models list painted at once on a relaunch, marked not confirmed until the live read lands, and forgotten on a sign-in prompt; the full hub's services copy has no Lite counterpart | `app_web/static/shared/last_good.js`, `paintLastGoodModels` in `app_web/static/models/models.js`, `app_web/static/shared/api.js` | `aa72a37` |
| A hidden tab closes the Hub tab's event streams and reopens them on return | `app_web/static/main.js` | `aa72a37` |
| The resource sampler's free-space reading and rule, folded into Lite's 30 s machine health tick instead of a separate per-minute loop with a SQLite history | `free_space` in `src/health/probes.py`, `_space_findings` in `src/health/verdict.py` | `aa72a37` |
| The port watch's ground truth: the Tcpip 4227, 4231 and 4266 events read from the System log, through the Event Log API in-process instead of a `wevtutil` spawn; no burst window, socket trace or on-disk port history | `exhaustion_events` in `src/health/probes.py`, `_event_findings` in `src/health/verdict.py` | `aa72a37` |
| Resource alerts: one Telegram message per condition every 6 h, counted from the last successful send and kept on disk, a failed send recorded and never counted as sent; through Lite's own notifier and config instead of the fleet's notify script | `AlertLedger` and `_deliver` in `src/health/watch.py`, the channel wiring in `app_web/server.py` | `aa72a37` |
| The health and resource views of the Machines tab, as one Machine health row and sheet on the Hub tab for this one computer | `app_web/static/hub/health.js`, `#healthSheet` in `app_web/static/index.html`, `/api/machines/health/detail` in `app_web/routers/machines.py` | `aa72a37` |
| The Startup settings group, saved on toggle; its rows are this computer's models (their `startup` policy, written to `config/models.local.yaml`) because Lite has none of the full hub's services | `app_web/static/settings/startup.js`, `app_web/routers/startup.py`, `src/process/startup_policy.py` | `aa72a37` |

The full hub's script loader is not ported: it loads classic scripts (its chart and terminal libraries) on first use, and Lite's admin page has none; every Lite script is an ES module.

The full hub's health pieces not ported: the full hub's thresholds file (Lite's lines are constants in `src/health/verdict.py`), the per-minute sample history and the weekly per-drive stall summary (Lite keeps no history, and its disk load rule already covers a stalled disk), the one-second port burst window and the owner-armed socket trace, and the per-process leak watch.
