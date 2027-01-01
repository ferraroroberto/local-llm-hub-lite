# Quick reference: how Local LLM Hub Lite works

Local LLM Hub Lite is one local HTTP hub in front of model servers on the same PC. A program sends an Anthropic-shape or OpenAI-shape request with a `model` name; the hub resolves the name or role alias against its registry, starts an on-demand model if it has to, forwards the request to that model's server and answers in the caller's shape. Transcriptions go to the speech-to-text backend the same way. Nothing goes to a cloud service. Installing it: [start-here.md](start-here.md).

## Processes

| Process | Started by | Does |
|---|---|---|
| Tray (`python -m tray`) | `tray.bat` | tray icon; owns the hub's lifecycle and toggles models through the hub |
| Hub (`python -m src.server`) | the tray, or `run_hub.bat` / `run_hub.sh` without one | serves the API and the `/admin` SPA; starts and stops the model servers |
| llama.cpp `llama-server`, one per chat model | the hub: at its start (`startup: eager`) or on the first request (`on_demand`) | runs a chat model |
| whisper.cpp `whisper-server` | the hub, the same way | transcribes audio |
| Foundry Local worker (`python -m src.foundry.worker`), optional | the hub, for a `foundry-local` row | transcribes with a Foundry Local model ([foundry-local.md](foundry-local.md)) |

An `on_demand` model with `idle_unload_minutes` is stopped after sitting idle; every start the hub performs, a request's load or the Models tab's Start, restarts the idle window. What each state on a Models row means: [serving-state.md](serving-state.md).

## Ports

| Port | Serves | Notes |
|---|---|---|
| 8020 | the hub: `/v1/*` and `/admin/` | `hub.port` in `config/models.yaml`; reachable from the network, where a caller needs the bearer token or an allowed IP |
| 8021 | `llama-server`, Qwen | loopback only; `qwen3.5-4b-nothink` shares it |
| 8022 | `whisper-server` | loopback only |
| 8023 | `llama-server`, Nemotron chat | opt-in |
| 8090 | Foundry Local worker, Nemotron ASR | opt-in |
| 8024 | Foundry Local worker, Parakeet | only where this PC's overlay enables it |

Each model's port is the `port` of its row in `config/models.yaml`. The hub owns those ports; the tray and a restart claim only the hub's.

## Health and build routes

| Route | Answers |
|---|---|
| `GET /health`, `GET /healthz` | 200 once the hub is up; `/healthz` is open to every caller |
| `GET /api/version`, `GET /admin/api/version` | the build the running process serves (`git_sha`, `built_at`); needs the token off loopback |
| `GET /v1/audio/health` | the transcription backend, its `engine` and `model` included: 200 `ok` when reachable, 503 `degraded` / `none` / `refused` when it is down, disabled or refused by the registry, so a caller can branch on the status code before sending a clip |
| `GET /v1/models` | every enabled model id and alias |
| `GET /admin/api/machines/health` | this PC's own health verdict ([machine-health.md](machine-health.md)) |
| `GET /admin/api/machines/lanes` | CPU and memory per agent lane, and the machine's CPU by owner ([lane-load.md](lane-load.md)) |

## Where state lives

Paths are relative to the repo folder. A pull and `setup.bat` leave every ignored file as it is.

| State | Location | Tracked |
|---|---|---|
| Model registry: models, ports, roles, startup policy | `config/models.yaml` | yes |
| This PC's registry choices | `config/models.local.yaml` | no |
| Bearer token, allowed IPs, CORS origins, alert settings | `config/webapp_config.json` | no |
| Admin password hash | `config/app_password.json` | no |
| Worker pool sizes chosen in Settings | `config/worker_pools.json` | no |
| llama.cpp and whisper.cpp binaries | `vendor/` | no |
| Model weights | `models/` | no |
| Foundry Local model cache | outside the repo ([model cache folder](foundry-local.md#model-cache-folder)) | no |
| Usage log and restart settings | the runtime data root, in a folder named `local-llm-hub-lite` ([install.md](install.md#migrate)) | no |
| Model server logs | `data/logs/backend-<id>.log` | no |
| Sign-in log, tray crash report | `webapp/auth.log`, `tray-crash.log` | no |
| Live requests, counters, recent errors, hub log | in the hub's memory; lost at a restart | no |
| Theme and text size | the browser | no |

Every registry field and settings key: [README configuration reference](../README.md#configuration-reference).

## Restart matrix

The hub restart is `./.venv/Scripts/python.exe -m scripts.restart_hub`. It restarts the tray and the hub and leaves the model servers running; the new hub inherits them.

| You changed | Restart |
|---|---|
| Python under `src/`, `app_web/` or `tray/`, or `tray.bat` | hub restart |
| Static files under `app_web/static/` | hub restart (the asset versions are computed at start) |
| `config/models.yaml` or `config/models.local.yaml` | hub restart, then Stop and Start on the Models tab each running model whose row changed (it reads `mismatched`) |
| A model server binary in `vendor/`, or the Foundry worker under `src/foundry/` | Stop and Start that model on the Models tab |
| `auth_token` in `config/webapp_config.json`, or the admin password | nothing; the next request or login reads it |
| Any other key in `config/webapp_config.json` | hub restart |
| Worker pool sizes | hub restart |
| `requirements.txt` | `.\setup.bat`, then hub restart |
| `docs/`, `tests/` | nothing |

Before calling a change live, compare `git_sha` from `GET /admin/api/version` with `git rev-parse --short HEAD`.

## Go deeper

- [install.md](install.md): install, update, migrate, uninstall.
- [serving-state.md](serving-state.md): model states, adoption and the `mismatched` check.
- [machine-health.md](machine-health.md): what the health verdict measures.
- [lane-load.md](lane-load.md): what each agent lane uses of this PC.
- [foundry-local.md](foundry-local.md): the optional Nemotron and Parakeet models.
- [asr-benchmark.md](asr-benchmark.md): comparing speech-to-text engines on this PC.
- [copilot.md](copilot.md): GitHub Copilot CLI against the hub, and the usage card.
- [layout.md](layout.md): where code goes.
- [ux-surfaces.yaml](ux-surfaces.yaml): every screen of the admin SPA; `python -m fleet_ratchets.ux_surface_map` writes it as a readable page.
- [upstream.md](upstream.md): how this fork follows local-llm-hub.
- [README](../README.md): calling the hub, the admin tabs, restart and verify.
