# Project Instructions

## This repository

**Local LLM Hub Lite** — single-machine local HTTP hub, a lite fork of [ferraroroberto/local-llm-hub](https://github.com/ferraroroberto/local-llm-hub) for environments with no cloud CLIs and no fleet: **local backends only** (llama.cpp `llama-server` for chat, whisper.cpp `whisper-server` for transcription), routed by `model` name from Anthropic-shape `POST /v1/messages` and OpenAI-shape `POST /v1/chat/completions` on `:8020`, plus `POST /v1/audio/transcriptions`. Admin SPA at `/admin` with exactly three tabs: **Hub · Models · Playground**. Setup, config reference and usage: `README.md`.

**Project specifics:**

- **Stack:** FastAPI + vanilla JS (no framework, no build step). Windows-first (tray via pystray); the hub itself is cross-platform Python 3.12+.
- **No cloud, no fleet — keep it that way.** Do not add subscription-CLI backends, multi-host routing, Docker services, or OTel/Langfuse exports here; those live in the upstream full fork. New model backends are `config/models.yaml` rows (engine `llama-server` or `whisper-server`), not new code paths.
- **Config & secrets:** the model registry is `config/models.yaml` (committed — models, ports, roles, startup policy). Runtime web config + bearer token in `config/webapp_config.json` (gitignored; sample committed; token auto-generated on first tray boot). There is no `.env`.
- **Ports:** hub `:8020` (tray-owned); backend ports come from `config/models.yaml` (defaults: llama-server `:8021`, whisper-server `:8022`) and are owned by the hub's process manager (`src/process/backend_process.py`), never by the tray.
- **Auth model:** loopback callers are trusted; non-loopback callers need the bearer token (`Authorization: Bearer` / `x-api-key`; never the URL query); `extra_allowlist` IPs bypass. One implementation in `src/http/auth_middleware.py`, mounted on both the hub and `/admin`.
- **Layout:** `src/` (hub, registry, process manager, translation, audio proxy, observability ring, system stats, installer), `app_web/` (admin routers + `app_web/static/` SPA), `tray/` (pystray app), `scripts/` (installers + gate + vendored `tray_lifecycle.ps1`), `launchers/` (registry-driven per-model consoles), `tests/` (+ `tests/e2e` Playwright). `vendor/` and `models/` are downloaded by `python -m src.install --fix`, gitignored.
- **Verification:** before declaring any change done, run the gate `powershell -File scripts\verify-before-ship.ps1` (byte-compile `src app_web tray scripts`, the ratchets below, `pytest -q --ignore=tests/e2e`, `pytest tests/e2e --browser chromium`). Unit tests need no GPU and no running backends: process and HTTP calls are mocked at client seams. Each ratchet is a vendored script configured in `.fleet.toml [<name>_ratchet]`; the rule, its exit codes and how to fix a hit are in `docs/<name>-ratchet.md`.
  - `[static_ratchet]`: `docs/ratchets/code/static-ratchet.md`. Node is a prerequisite; `vendor/`, `models/` and `_vendored/` are excluded.
  - `[comment_ratchet]`: `docs/ratchets/code/comment-ratchet.md`.
  - `[docs_ratchet]`: `docs/ratchets/writing/docs-ratchet.md`.
  - `[structure_ratchet]`: `docs/ratchets/code/structure-ratchet.md`. Shape `service`; the baseline records only the declared root `setup.bat`; where new code and tests go: `docs/layout.md`.
  - `[instruction_ratchet]`: `docs/ratchets/writing/instruction-ratchet.md`.
  - `[doc_refs_ratchet]`: `docs/ratchets/writing/doc-refs-ratchet.md`.
  - `[dead_code_ratchet]`: `docs/ratchets/code/dead-code-ratchet.md`.
  - `[conventions_ratchet]`: `docs/ratchets/code/conventions-ratchet.md`.
  - `[runtime_write_ratchet]`: `docs/ratchets/safety/runtime-write-ratchet.md`.
  - `[usage_track_ratchet]`: `docs/ratchets/web/usage-track-ratchet.md`.
  - `[ux_surface_ratchet]`: `docs/ratchets/web/ux-surface-ratchet.md`.
  - `[design_lint_ratchet]`: `docs/ratchets/web/design-lint-ratchet.md`.
  - `[request_budget_ratchet]`: `docs/ratchets/web/request-budget-ratchet.md`.
  - `[windows_only_ratchet]`: `docs/ratchets/testing/windows-only-ratchet.md`.
  - `[probe_fake_ratchet]`: `docs/ratchets/testing/probe-fake-ratchet.md`.
  - `[port_host_ratchet]`: `docs/ratchets/machine/port-host-ratchet.md`. The one resolver is `src/host_profile.py`; the hub port is `hub.port` in `config/models.yaml`, which `tray.bat` and `run_hub.bat` read with `.\.venv\Scripts\python.exe -m src.host_profile`, so a second hub on the machine differs by config alone.
  - `[install_standard_ratchet]`: `docs/ratchets/machine/install-standard-ratchet.md`. A new ignored file this PC needs after a reinstall joins `[install.migrate] copy`.
  - `[clean_tree_ratchet]`: `docs/ratchets/machine/clean-tree-ratchet.md`. The smoke is `scripts/smoke_hub.py`: a free port, a scratch models config with no backend rows and a scratch data dir, never the live `:8020` hub or a model backend.
  - `[personal_data_ratchet]`: `docs/ratchets/safety/personal-data-ratchet.md`. A copy of this repo is published to a team repo; write a neutral word or placeholder (`this computer`, `this-pc`). `LICENSE` is excluded and keeps its copyright holder's name, so never reword it.
  - `[glossary_ratchet]`: `docs/ratchets/writing/glossary-ratchet.md`.
- **Surface map.** A visible change to the admin SPA updates `docs/ux-surfaces.yaml` in the same PR.
- **Restart and verify before hand-off:** code edits do nothing until the `:8020` process restarts. Canonical restart: **`./.venv/Scripts/python.exe -m scripts.restart_hub`**, the same from PowerShell and Git Bash: it runs this checkout's `tray.bat --restart` by absolute path and exits non-zero unless a different process serves `HEAD` (never `src.restart_check` directly, whose path argument Git Bash rewrites; never the bare `tray.bat --restart`, which is found by no shell here, and never Git Bash `cmd.exe /c "tray.bat --restart"`, which exits 0 having restarted nothing; by hand only `.\tray.bat --restart` in PowerShell or `./tray.bat --restart` in Git Bash) (orphan-proof reclaim-then-start via the vendored `scripts\tray_lifecycle.ps1`; reclaims only `:8020`; never stops a model server or reclaims its port). Confirm the new build with `GET /admin/api/version` (`git_sha` matches `HEAD`) and `GET /health` → 200.
- **Latest-only model policy:** one model per role. When a newer release covers the same role on the same hardware, replace the row (registry, launcher usage, README table) rather than accumulating entries — old rows survive in git history.

## UX surface

*Design-conformance block — the product is the FastAPI + static SPA under `app_web/static/`.*

- design spec applies: yes
- paths:
  - app_web/static/**/*.css
  - app_web/static/**/*.{js,html}
- key views:                      # single tabbed SPA served at `/admin/`
  - /admin/    (Hub · Models · Playground tabs)

## CI expectations

- No hosted workflow. The Mac Mini nightly is the fleet's one CI: it runs the unit suite and the Playwright WebKit e2e leg per `.fleet.toml [ci.nightly]`, skipping tests marked `windows_only`. Its verdict is advisory — the local gate is the contract.

## Naming

Before naming anything, read the fleet glossary (`docs/fleet-glossary.md`) and this repo's `GLOSSARY.md`. The glossary ratchet (`fleet_ratchets.glossary_ratchet`) in the gate fails a new use of a word either lists under _Avoid_.
