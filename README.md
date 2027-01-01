# Local LLM Hub Lite 🧠

A tiny local HTTP hub for running **open-weight LLMs and Whisper on your own machine** — a lite, single-machine fork of [ferraroroberto/local-llm-hub](https://github.com/ferraroroberto/local-llm-hub) with **no cloud backends and no external dependencies**: no Claude/Gemini CLIs, no Docker, no multi-host fleet, no telemetry stack. Just:

- **`POST /v1/messages`** (Anthropic shape) and **`POST /v1/chat/completions`** (OpenAI shape) on `:8020`, both with streaming, routed by `model` name to local [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server` backends.
- **`POST /v1/audio/transcriptions`** (OpenAI shape) proxied to a local [whisper.cpp](https://github.com/ggerganov/whisper.cpp) `whisper-server`.
- An **admin SPA** at `/admin` — three tabs: **Hub** (health, live requests, counters, errors, log, CPU/GPU/RAM/VRAM stats, install checks with one-click fixes, plus the Small/Default/Large text-size setting), **Models** (start/stop each backend, roles card), **Playground** (chat + transcribe).
- A **Windows tray icon** that owns the hub lifecycle (start at login, restart, per-model toggles).

How Lite stays in step with local-llm-hub, and what it deliberately does not take from it: [docs/upstream.md](docs/upstream.md).

Default model lineup (edit `config/models.yaml` to change it):

| Role | Model | Backend | Port |
|---|---|---|---|
| `agentic_light` / `agentic_heavy` | `qwen3.5-4b` (Q4_K_M, ~2.1 GB VRAM) | `llama-server` | `:8021` |
| `audio_transcribe` | `whisper-large-v3-turbo` (~2 GB VRAM) | `whisper-server` | `:8022` |

`qwen3.5-4b-nothink` is the same Qwen backend with thinking off, for a client that cannot send `chat_template_kwargs`; with thinking on, Qwen sometimes ends inside its reasoning block and the reply comes back empty.

Optional Nemotron roster, for a PC that opts in with `.venv\Scripts\python.exe -m src.foundry setup` (Microsoft Foundry Local SDK, an optional extra; a PC without it keeps the table above). It is enabled by a machine-local overlay and turns Whisper into the fallback: [docs/foundry-local.md](docs/foundry-local.md).

| Role | Model | Backend | Port |
|---|---|---|---|
| chat, by id | `nemotron-3-nano-4b` (Q4_K_M, ~3.7 GB VRAM) | `llama-server` | `:8023` |
| `audio_transcribe` | `nemotron-3.5-asr` (exact variant `nemotron-3.5-asr-streaming-0.6b-generic-cpu:3`, CPU) | `foundry-local` | `:8090` |
| by id, or the role when the overlay names it | `parakeet-tdt-0.6b-v2` (exact variant `parakeet-tdt-0.6b-v2-generic-cpu:1`, CPU; offline, not streaming; not in the roster) | `foundry-local` | `:8024` |

To compare speech-to-text engines on one PC's own hardware (Foundry, sherpa-onnx Parakeet Unified, whisper.cpp quantized, faster-whisper), run `.\.venv\Scripts\python.exe -m src.audio.bench run --clips <folder>`; it measures load time, real-time factor, accuracy, CPU, RAM and GPU in disposable processes and writes one table. Public-domain sample clips ship with it, `bundle` / `fetch --from` carry its files to a PC that cannot download them, and `kit` packs a fully offline P1000 run into text parts: [docs/asr-benchmark.md](docs/asr-benchmark.md).

Models can be `startup: eager` (autostart with the hub) or `startup: on_demand` (first request spawns the backend; optional `idle_unload_minutes` frees the VRAM again).

## Quick start

To install and run the hub, follow [docs/start-here.md](docs/start-here.md); how it works behind the screens is in [docs/quick-reference.md](docs/quick-reference.md), and updating, migrating and uninstalling are in [docs/install.md](docs/install.md).

## Calling it

Point any standard SDK at the hub and pick a backend with the `model` string — model ids, role aliases (`agentic_light`, `agentic_heavy`, `audio_transcribe`), and registry keys all resolve:

```python
# Anthropic shape
from anthropic import Anthropic
client = Anthropic(api_key="local-dummy", base_url="http://127.0.0.1:8020")
msg = client.messages.create(
    model="agentic_light",  # or "qwen3.5-4b"
    max_tokens=256,
    messages=[{"role": "user", "content": "Three bullet points on llama.cpp."}],
)
print(msg.content[0].text)
```

```python
# OpenAI shape
from openai import OpenAI
client = OpenAI(api_key="local-dummy", base_url="http://127.0.0.1:8020/v1")
out = client.chat.completions.create(
    model="qwen3.5-4b",
    messages=[{"role": "user", "content": "Say pong."}],
)
print(out.choices[0].message.content)
```

```bash
# Transcription (through the hub -> lands in the observability ring)
curl -F file=@clip.wav http://127.0.0.1:8020/v1/audio/transcriptions
```

Both chat shapes stream with `stream=true`. On `/v1/messages` the reply is the Anthropic event sequence (`message_start`, content block deltas, `message_delta`, `message_stop`), so `client.messages.stream(...)` works; the prompt token count arrives on `message_delta`, and `ping` events cover a model's thinking time. A backend that fails after the stream has started ends it with an `error` event instead of `message_stop`. On both shapes a stream that fails after its 200 counts as a failed request on the Hub tab, and a client that disconnects closes the backend request.

`POST /v1/messages/count_tokens` (`client.messages.count_tokens(...)`) takes a `/v1/messages` body and answers `input_tokens`, counted by the target model's own chat template and tokenizer, so it matches what that request would report. `exact: false` with a `warning` marks an estimate (a `llama-server` too old to render the template). Tool definitions and tool blocks are counted; an `exact: false` estimate leaves them out. Counting loads an on-demand model.

`GET /v1/models` lists every enabled model. Local requests never leave the machine.

GitHub Copilot CLI can use the hub as its model provider: setup and limits in [docs/copilot.md](docs/copilot.md).

`GET /admin/api/machines/health` is this machine's health verdict (`ok` / `watch` / `act` / `unknown`) with rows for ports in use, commit charge, per-disk load and the processes holding the most memory, in the same shape as local-llm-hub's endpoint; a cheap 30 s in-process tick fills it and the endpoint answers from memory. `GET /admin/api/machines/health/detail` adds free space per fixed drive and the port-exhaustion events Windows logged in the last hour, and a move into `act` is sent as one Telegram message per condition every 6 hours. What it measures, the alert rules and how an unmeasured reading shows: [docs/machine-health.md](docs/machine-health.md).

`GET /admin/api/machines/lanes` is the CPU (share of the whole machine), memory and process count of each running agent lane, with a flag on one that stays heavy, and the machine's CPU split by owner: [docs/lane-load.md](docs/lane-load.md).

Tool calling works on both chat shapes, through llama.cpp's `--jinja`. On `/v1/messages`, `tools` reach the model, its calls come back as `tool_use` blocks with `stop_reason: tool_use`, and `tool_result` blocks go back to it. When streaming, `tool_use` blocks arrive after the text, once the model has finished. What cannot be honored is a 400, never dropped: `tool_choice` of type `any` or `tool` (`llama-server` does not force a call), a built-in tool with no `input_schema`, and a `tool_result` holding anything but text. A call the backend returns with unreadable arguments (cut off by `max_tokens`, say) is an error: a 502, or an `error` event on a stream.

**Limitations (by design of the lite fork):** local backends are text-only — image/document content blocks are rejected with a 400.

### Response headers

Every response carries a small header contract, useful to a caller quoting the hub back in a bug report or branching on Anthropic-SDK behaviour:

| Header | When | Meaning |
| --- | --- | --- |
| `request-id` | Every non-static response | Ties the caller's own record to the matching hub log line; aliased to the derived trace ID. |
| `X-Trace-Id` | Only when the caller sent one | Deterministically derived from the caller's own `X-Trace-Id` so repeat calls with the same value correlate. |
| `anthropic-version` | Anthropic-shape routes | Echoes the caller's value, or `2023-06-01` when none was sent. The hub does not vary its wire shape by version. |
| `anthropic-beta` | Anthropic-shape routes, when the caller sent one | Accepted and echoed, never honoured — any requested beta not implemented by the hub also gets an RFC 7234 `Warning: 299` advisory on the same response. |

All four are CORS-exposed to browser callers (`src/http/cors_policy.py`).

## The admin tabs

### Hub

A **Serving** glance with requests, errors and median latency since the hub started (`GET /admin/api/hub/status` carries the counters and their `summary`), the uptime, and **one load sparkline** whose series a control swaps between CPU, GPU utilization, RAM and VRAM, sampled every 2 s while the Hub tab is open and every 30 s otherwise, so an unwatched hub starts `nvidia-smi` twice a minute (`GET /admin/api/hub/stats`, which the page reads every 4 s and whose read marks a viewer watching; GPU figures via `nvidia-smi` when present). One **Activity** feed (SSE stream of every `/v1/*` call) lists the 50 newest requests or, through its Filters & sort sheet, only the failed ones, each row with the model, latency, backend, tokens and the caller (the `X-Client-Id` header, else the `User-Agent`, else "unknown caller"), with a filter field; a row opens that request's sheet. At its foot, **By model** opens the per-model counters, **Server log** the live hub log tail and **Machine health** this computer's verdict (ports, memory, disks, free space, port-exhaustion events and the alerts sent), each in a sheet; a verdict that is not fine also reaches the header line (bar the warm-up after a start). On a window 1100 px or wider the glance and Activity sit side by side.

The **Copilot usage** card counts GitHub Copilot sessions and requests over the last 7 and 30 days from Copilot's own session files on this computer, with no network call; what it counts: [docs/copilot.md](docs/copilot.md#usage-card).

The admin page's polls pause and the Hub tab's event streams close while the tab is hidden. A relaunch paints the last good models list at once, marked not confirmed until the live read lands. At start the hub bundles the page's modules with a pinned esbuild through Node (a failed or missing build loads the separate modules, preloaded in one round trip), and it gzips every response except streams. Every `/admin/api/*` answer carries a `Server-Timing` header (`queue`, `worker`, `app`) naming the thread pool its blocking work ran on (`hot-poll`, `heavy-read`, `user-action`, `backend-lifecycle`, `backend-ready`, `sampler`, `health`; `src/http/request_pools.py`). A request slower than 3 s is logged with where its time went.

### Models

One row per registry row, under an Active · All scope: backend, port, declared footprint, serving state (`stopped`, `loading`, `ready`, `adopted`, `mismatched` when the server was started with another command line than the row now launches, `failed` with its reason, `unknown` when the port lookup fails, a command line cannot be read or the port holder is not this model's server binary; see [docs/serving-state.md](docs/serving-state.md)), one verb (Start or Stop) and a menu with Ping, the model log and Force stop. A row opens the model's sheet on a phone, or a detail pane beside the list on a wide window, with its process id, aliases, startup policy (always on, or on demand with its live word) and roles. The model log is the tail of `data/logs/backend-<id>.log` (`GET /admin/api/models/{id}/log`). Above the list, the **Memory** card shows one meter per GPU and one for RAM from the hub's resource reading, read when the tab opens and after a Start or Stop; it opens this computer's summary of what runs now and what does not. The **roles card** shows which model currently fills each role (`agentic_light`, `agentic_heavy`, `audio.transcribe`).

### Playground

One composer with a **Chat · Transcribe** switch; the last mode is remembered on this device. **Chat** sends a message to any enabled chat model (system prompt and max tokens under More options) and shows the reply, its time and its token usage; **Transcribe** uploads an audio file and shows the whisper transcript, through the hub's own `/v1/audio/transcriptions`. Each mode keeps its own result, so switching never cancels a request. On a wide window the composer and its result sit side by side.

### Settings

Every tab opens with the same header: the tab's title, one live line that names what is wrong (else one plain fact), the theme toggle and the **Settings gear**. The gear opens Settings as a full page:

- **Display:** text size, and theme (System, Light or Dark), both remembered in the browser.
- **Models at startup:** one switch per model this computer launches, on when it comes up with the hub (`GET`/`PATCH /admin/api/startup`). A flip is saved at once to the gitignored `config/models.local.yaml` as that model's `startup` (`eager` or `on_demand`) and applies the next time the hub starts; nothing starts or stops now.
- **Worker pools:** how many threads each of the hub's five request pools may use (`GET`/`PUT /admin/api/worker-pools`, 1 to 64). Saved to the gitignored `config/worker_pools.json` and read when the hub starts, so a size applies at the next restart.
- **Health & install:** the install checks with their Fix buttons; the last report is served for up to 5 min and re-run in the background, Re-check re-runs it now.
- **Data structure:** how the app's own SQLite database (the usage log) is built, its tables as a list or a diagram of their links, with **Copy Mermaid**. It is read when Settings opens (`GET /admin/api/schema`), read-only: structure only, never a row, and nothing written beside the file. This is the vendored `data-structure` component; a new database is one more `SchemaDatabase` row in `app_web/server.py`.
- **Security:** the **Password** row reads Set or Not set and opens a sheet that sets the admin sign-in password (`GET`/`POST /admin/api/security/password`, the vendored `security-settings` component and `src/security_routes.py`). It is stored as the same hash `python -m src.password set` writes, applies from the next sign-in with no restart, and a save on a config with no `auth_token` creates one. Who may call it: this PC, an allowlisted address or a caller with the token.
- **Info:** the running build and the hub's process id.
- **Update automatically** (in Startup): a switch kept by the hub and off by default (`GET`/`POST /admin/api/restart/auto-update`). With it on, the hub pulls a checkout that is only behind when it starts. It never restarts by itself.

## Configuration reference

### `config/models.yaml` (committed — the registry)

Single source of truth for models, ports, and roles. `hub.port` is the one place the hub's own port is written: the code, `tray.bat` and `run_hub.bat` all read it (`.\.venv\Scripts\python.exe -m src.host_profile` prints it), and a port-host ratchet in the gate fails any other script or code file that spells a port out. Structure:

```yaml
hub:    { port: 8020, bind_host: "0.0.0.0" }
tray:   { autostart_hub: true, hub_ready_timeout_s: 30 }
hosts:
  local:
    enabled: [qwen35_4b, qwen35_4b_nothink, whisper]
    vram_mb: 8192                    # optional discrete-GPU VRAM ceiling;
                                      # unset disables the on-demand
                                      # overcommit warning below
models:
  qwen35_4b:
    display_name: qwen3.5-4b        # the id clients send
    aliases: ["agentic_light"]      # extra ids that resolve here
    backend: openai                 # openai (chat) | whisper (ASR)
    engine: llama-server            # llama-server | whisper-server | foundry-local
                                     # (foundry-local also takes runtime_model:,
                                     # an exact catalog variant id name:version,
                                     # and asr_mode: streaming | offline)
    port: 8021
    model_path: "models/Qwen3.5-4B-Q4_K_M.gguf"
    hf_repo: "unsloth/Qwen3.5-4B-GGUF"   # where --fix downloads from
    hf_pattern: "Qwen3.5-4B-Q4_K_M.gguf"
    est_vram_mb: 2100                # rough VRAM footprint; feeds the
                                      # on-demand overcommit warning against
                                      # the host's vram_mb ceiling above
    startup: eager                  # eager | on_demand
    idle_unload_minutes: 30          # on_demand only: unload after N idle minutes
    args: [...]                     # extra backend CLI args
  qwen35_4b_nothink:
    display_name: qwen3.5-4b-nothink
    backend: openai
    virtual: true                   # alias of the backend on `port`; never
                                     # launched, stopped or downloaded
    port: 8021                      # that backend's port: move both together
    inject_extra:                   # server-side defaults folded into every chat
      chat_template_kwargs: { enable_thinking: false }   # call and token count
roles:  { ... }                     # display card in the Models tab
```

This PC's own choices go in the gitignored `config/models.local.yaml`, deep-merged over the registry (mappings merge, lists and values replace), so a pull never conflicts with them. An optional `foundry.model_cache_dir` there (env `LOCAL_LLM_HUB_LITE_FOUNDRY_CACHE_DIR`) points the Foundry Local SDK at another [model cache folder](docs/foundry-local.md#model-cache-folder), and an optional `foundry.cpu_threads` sets the [CPU threads](docs/foundry-local.md#cpu-threads) of Foundry workers. A row that is both `virtual` and runtime-backed is refused (logged, left out of `/v1/models`, an error row in `src.install`) rather than served under the wrong id.

To add a model: add a row, list its id in `hosts.local.enabled`, run `python -m src.install --fix` (or hit Fix in the admin), start it from the Models tab or `launchers\run_model.bat <id>`.

### `config/webapp_config.json` (gitignored; sample committed)

| Key | Default | Effect |
| --- | --- | --- |
| `auth_token` | auto-generated on first tray boot, or by the first password saved in Settings | Bearer token required for **non-loopback** callers (`Authorization: Bearer` or `x-api-key`; the URL query string is never read). Loopback needs no token. The hub and `/admin` read it from this one file and pick up an edit on the next request, no restart. |
| `auth_password` | `""` | Legacy plaintext login password for the admin SPA (`POST /api/login` swaps the password for the token), checked only until Settings › Security or `python -m src.password set` stores a salted hash in the git-ignored `config/app_password.json` through the vendored `src/password.py`; the hash then wins and this can be deleted. |
| `extra_allowlist` | `[]` | IPs allowed without a token (e.g. a trusted LAN peer). |
| `cors_allow_origins` | `[]` | CORS origins for browser callers. |
| `telegram_bot_token`, `telegram_alert_chat_id` | `""` | Telegram bot token and chat id for the wrong-password alert (below) and the machine health alert. Either empty sends nothing. |

`POST /admin/api/login` answers `429` with a `Retry-After` header once a client has typed six wrong passwords: the wait starts at 2 s and doubles to 300 s, and a correct password clears it. The PC itself (the same check that lets it skip the token) is never locked out. Behind a tunnel, a client is told apart by the tunnel's client header, read only when the request arrives over loopback. Three wrong passwords in a row from one client send one Telegram message (app name, client address, count; never a password or token), at most one per five minutes, through the vendored `src/login_alert.py`; with no Telegram chat set the alert is logged as `unconfigured`. State is in memory, so a restart clears it.

## Layout

```
src/               hub: FastAPI app, model registry, backend process manager,
                   anthropic<->openai translation, audio proxy, observability ring,
                   system stats, machine health (src/health), installer,
                   Foundry Local runtime + ASR worker (src/foundry)
app_web/           /admin sub-app: routers + static vanilla-JS SPA (3 tabs, PWA)
assets/            asr-bench-clips/ (the speech-to-text benchmark's sample clips)
config/            models.yaml (registry), models.foundry.yaml (opt-in overlay)
                   + webapp_config.sample.json
setup.bat          clone-and-setup installer launcher (src/installer.py, docs/install.md)
scripts/           installers (llama.cpp / whisper.cpp / weights), smoke test,
                   verify-before-ship gate, vendored tray_lifecycle.ps1
launchers/         run_model.bat/.sh <id>, run_all.bat/.sh (registry-driven)
tray/              pystray tray app (owns the hub process)
tests/             pytest suite + Playwright e2e (tests/e2e)
vendor/            llama.cpp + whisper.cpp binaries (downloaded, gitignored)
models/            GGUF/BIN weights (downloaded, gitignored)
```

Where new code goes, and the structure ratchet that enforces it: [`docs/layout.md`](docs/layout.md). Every screen, card, sheet, toast and state of the admin SPA, with how to reach it: [`docs/ux-surfaces.yaml`](docs/ux-surfaces.yaml), held to the markup by the UX-surface ratchet (each surface root carries a `data-surface` id). `python -m fleet_ratchets.ux_surface_map` writes a readable page from it, which is never committed.

## Restart & verify

The canonical restart is **`./.venv/Scripts/python.exe -m scripts.restart_hub`** (the same from PowerShell and Git Bash), which runs `tray.bat --restart` by absolute path and exits non-zero unless a different process serves `HEAD` — an orphan-proof reclaim-then-start (stops the tray and the hub, reclaims `:8020` by repo-scoped PID via the vendored `scripts\tray_lifecycle.ps1`, starts fresh, verifies the new build's `git_sha`). It stops nothing and fails when another checkout's process listens on `:8020` or `SPARE_MATCH` does not parse. It never stops a model server: `llama-server`, `whisper-server` and a Foundry Local worker keep their PIDs and ports (`SPARE_MATCH` in `tray.bat`), and the new hub inherits them. So a change to a running model's row or server binary applies only after you Stop and Start it on the Models tab; a tile whose running server no longer matches its row's command reads `mismatched`. Confirm with `GET /health` and `GET /healthz` (the `/admin/api/version` and `/api/version` payloads carry `git_sha`).

Once per hub start the hub also checks its remote (`GET /admin/api/restart/startup-check`). A checkout that is only behind shows "Update available · **Pull and restart**" over the page: one tap fast-forwards it, runs the tray restart above and confirms the new build. A checkout that is ahead, diverged, dirty or on another branch is never pulled. Nothing restarts without the tap.

Before shipping a change, run the local gate:

```powershell
powershell -File scripts\verify-before-ship.ps1   # byte-compile + static ratchet + pytest + routed e2e (chromium)
```

The gate also needs this computer's privacy term list, `~/.config/personal-data/terms.toml` (or the file `PERSONAL_DATA_TERMS` names; never committed): the personal-data ratchet fails a tracked file that holds a listed word (`LICENSE` excepted), and without a list it reports NOT CONFIRMED and the gate fails.

The e2e stage asks `scripts/classify_e2e.py` what the diff needs (rules in the `[e2e]` table of `.fleet.toml`): a docs/backend-only diff skips the browser suite, inert assets run the smoke test, anything touching `app_web/` or `tray/` runs the full suite. An unclassified path, an empty diff or a router failure runs the full suite and prints why. `-RouteOnly` prints the decision without running any stage. A full-suite run writes per-test timing to `data/logs/e2e-junit.xml` and, when green, copies it to the primary checkout.

The last stdout line of a gate run is `GATE-RESULT: PASS` or `GATE-RESULT: FAIL`, so a caller that must pipe the gate (a pipe reports its last command's exit code) asserts on that line; a run without it is not a pass.

The browser suite shares one context per engine and names a drained loopback port pool (`PORT POOL EXHAUSTED`) instead of a page defect: [`docs/e2e-loopback-ports.md`](docs/e2e-loopback-ports.md).

A runtime request check (`tests/e2e/budget/`) loads `/admin/` on a fake clock and counts its `/admin/api/` requests: at most `[request_budget] visible_requests_per_minute` from `.fleet.toml` in a visible minute, none while hidden (bar one usage-log flush), one catch-up read per path on return; a missing budget key reports NOT CONFIRMED, never a pass.

The fleet's design review measures the admin SPA on a disposable hub, never the live one: `scripts/design_review_synthetic.py` (named in `.fleet.toml [design.review.synthetic]`) boots a hub with two invented on-demand models, scratch settings and a scratch runtime-data folder on a free loopback port, prints its `URL=`, and exits when its stdin closes. That hub, and the e2e suite's hub while surfaces are captured, serve the fixed machine readings of `scripts/synthetic_readings.py` (health, load, drives, install checks, Copilot usage, LAN address), never this machine's. Tests mark each surface they open with `surface(page, "<area>.<surface>")` (`tests/e2e/_surface.py`, inert outside a design-review run).

There is no hosted CI workflow: the Mac Mini nightly runs the unit and e2e legs (`.fleet.toml [ci.nightly]`, WebKit, `windows_only` tests skipped) — advisory, the local gate is the contract.

## Scope & usage policy

This is a **personal tool** for running open-weight models on hardware you own. The hub binds `0.0.0.0` so your other devices on a trusted network can reach it (token-gated); don't port-forward it to the public internet. Model weights come with their own licenses (Qwen: Apache 2.0; Whisper: MIT) — check before redistributing.

The hub serves plain HTTP. HTTPS, for example across a VPN, comes from whatever terminates TLS in front of it; uvicorn's own `--ssl-keyfile`/`--ssl-certfile` work too. A self-signed certificate is enough: accept the browser's warning once (Proceed) and the admin loads as a secure context, so its copy buttons work. Over plain HTTP from another device they do not, because the browser keeps the clipboard from an insecure page. The admin uses only same-origin relative URLs and no service worker, so nothing else changes between the two.
