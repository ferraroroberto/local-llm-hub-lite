# Serving state

Each local model backend the hub manages (llama-server, whisper-server) is in exactly one declared **serving state**, derived in one place, [`src/process/serving_state.py`](../src/process/serving_state.py), and read the same way by every surface that shows or acts on it.

## Why it is declared

An *implicit state machine* has real modes (stopped, loading, ready, failed) that are never declared as one official state. They are inferred from scattered facts, so the legal combinations live only in someone's head and two screens can infer different answers from the same facts.

A backend's mode used to be inferred from five facts: the hub's own `Popen` handle, an adopted PID plus its identity, a listening-port snapshot, an HTTP reachability probe and, for on-demand rows, the idle clock. Each reader combined a different subset. A backend still reading weights read "running" on the Models badge and "idle-unloaded" on the startup badge of the same tile; a crash during load was invisible because the tile simply read "stopped"; and a listening-port lookup that failed was folded into "nothing is listening".

Declaring the states makes a bad transition fail loudly (a dead process with a live launch record is `failed`, with its exit code, never `stopped`) and lets a newcomer read the whole lifecycle from one module.

## The states

| State | Meaning | Start | Stop | Ping |
| --- | --- | --- | --- | --- |
| `stopped` | No process of ours, nothing on the port. | yes | no | no |
| `loading` | Ours, spawned or inherited, not yet answering, still inside the load deadline (`LOAD_DEADLINE_S`, 180 s, the same budget an on-demand first request waits). | no | yes | no |
| `ready` | Ours and answering. | no | yes | yes |
| `adopted` | Someone else's process holds the port and is confirmed to be this engine's binary running this row's command (see [Adoption needs identity](#adoption-needs-identity)); the hub routes to it but did not start it. | no | no (Force stop) | yes |
| `mismatched` | An engine binary the hub did not spawn (inherited, or on the port) runs a different command line than the row launches now (see [The command line must match the row](#the-command-line-must-match-the-row)). | no | yes if inherited, else no (Force stop) | no |
| `failed` | Ours exited on its own, missed the load deadline, or stopped answering after it was ready. `reason` says which. | yes | yes | no |
| `unknown` | A fact needed to tell the states apart could not be gathered (the listening-port snapshot failed, the readiness probe could not be run, the port holder's identity or a process's command line could not be read), the port holder is some other program, or the facts contradict each other. `reason` says which. | no | no | no |

A `failed` tile enables both Start and Stop because the state does not say whether the process is gone (Start restarts it) or hung (Stop kills it).

## How it is derived

`backend_process.serving(model, reachable, listening)` gathers one `Observation` and `serving_state.derive()` maps it to a state; `derive` is pure. The observation holds:

- whether a process of ours is alive (the `Popen` handle, or an adopted PID whose create time still matches), and its exit code once it died;
- the **launch record**: the spawn time and whether the launch has ever answered. `start` and `inherit_running_backends` create it; only a deliberate `stop` that ends the process drops it, so a process that survives a failed stop stays ours instead of reading `unknown`. That is what tells "died on its own" (`failed`) from "stopped" (`stopped`);
- the readiness probe, or `None` when it could not be run;
- whether someone listens on the model's port, or `None` when the listener scan (`src/ports_scan.py`) could not establish it (`snapshot_listening_pids` returns a `ListeningSnapshot` whose `known` is false in that case);
- whether that port holder is this engine's binary (`holder_confirmed`): `True` confirmed, `False` another program, `None` could not be read;
- whether the process (ours, or the confirmed holder) runs the row's launch command (`command_matches`): `True` for a process this hub spawned, else read from its command line, `None` when that could not be read.

`unknown` is never folded into a negative: an unknown snapshot is not "nothing listens", and an unrun probe is not "down".

## Adoption needs identity

A listener on a backend's port is `adopted` only when its process exe is the model's engine binary (`llama-server` or `whisper-server`, the same test inheritance uses) and its command line matches the row. A listener that is another program reads `unknown` ("port holder is not this model's server binary"); one whose exe cannot be read, or a port snapshot that failed, reads `unknown` too. `start` follows the same rule: a port that answers but whose holder is not confirmed returns `unconfirmed_listener`, one whose confirmed holder runs another command returns `mismatched_listener`, and neither adopts nor spawns over it. The Force stop button is offered only for `adopted` and for a `mismatched` backend the hub does not own; `POST /admin/api/models/{id}/force-stop` still reclaims any port holder when called directly.

## The command line must match the row

A restart leaves model servers running, so the next hub can find one that was started before the row changed: another model file, other `args`, a Foundry row's other `runtime_model`. `command_matches` compares the process's command line with `launch_command(model)`, the argv `start` would spawn, leaving out the program itself. A server that differs reads `mismatched`, never `ready` or `adopted`; one that cannot be read reads `unknown`. The hub does not stop or relaunch it: inherited, it stays the hub's (Stop, then Start applies the row), and until then requests to the model still reach it. `GET /v1/audio/health` reads `degraded` for a `mismatched` transcription server. A model file replaced under the same name, or a server binary updated in place, leaves the command line unchanged and is not detected.

A server may not listen while it loads: llama-server opens its port at once and answers 503, whisper-server and a Foundry worker open theirs once the model is loaded, and on Windows a second server can bind the same port. So `inherit_running_backends` also looks a port with no listener (or a failed port scan) up by command line: this engine's server, launched with the row's `--port`.

## Start and stop outcomes

`bp.start` and `bp.stop` return a [`Result`](../src/process/outcomes.py) whose `outcome` is a declared `Outcome` (`started`, `adopted`, `already_running`, `unknown_model`, `not_launchable`, `launch_failed`, `unconfirmed_listener`, `mismatched_listener`, `stopped`, `not_running`, `stop_failed`). `ok` and the operator-facing `message` are derived from it, so a caller branches on the outcome and rewording a message changes no behaviour. `POST /admin/api/models/{id}/start|stop` returns `outcome` beside `ok` and `detail` (HTTP 409 when `ok` is false), and the tray reads that field instead of the text.

## Shutdown leaves adopted backends

A hub stops only the backends it spawned (`bp.spawned_backends()`) when it shuts down. A backend it inherited from a previous hub or adopted from a launcher keeps running; the explicit Stop button and the on-demand idle unload still stop an inherited one, because those are deliberate acts on a tile the hub manages.

## Who reads it

- `GET /admin/api/models` adds `state` and `reason` to each controllable row. The older `ownership`, `pid` and `reachable` fields stay, derived from the same observation. The list is served from memory ([`src/process/hot_snapshot.py`](../src/process/hot_snapshot.py)) with its age in `age_s`: a read older than 1 s starts a background rebuild, one older than 15 s or after a start, stop or force-stop rebuilds inline, so a tile trails the backend by at most one 5 s poll and never shows the state a click replaced.
- The Models tab ([`app_web/static/models/serving_state.js`](../app_web/static/models/serving_state.js)) builds the chip, the Start / Stop / Force stop / Ping enablement, the Active scope and the on-demand label from `state`. A row from an older hub, which has no `state`, falls back to its `ownership`.
- `GET /v1/audio/health` reports the whisper backend's `state` and `reason` beside `reachable`; the `ok` / `degraded` verdict follows `reachable`, and a `mismatched` server is `degraded`.
- `on_demand.ensure_ready` raises its not-ready error at once, with the reason, when the spawned process turns `failed`, instead of waiting out the deadline.

A new reader calls `backend_process.serving()`; it never re-derives a mode from the process handle, the port or the probe.

## Not covered

The tray's own hub state and the on-demand idle clock are separate machines. The command comparison confirms what a server was launched with, not what it holds in memory.

## Proof

`tests/process/test_serving_state.py` has one row per reachable observation, the impossible combinations (ready with no process, loading with a dead process, a probe that was never run) and every `unknown` case, plus a sweep of the whole observation space. `tests/process/test_backend_serving.py` covers the launch record, a deliberate stop and the failed snapshot. `tests/process/test_inherited_command.py` covers the command comparison and the restart during a load, with fake processes. `tests/process/test_adopted_identity.py` uses stub listeners and stub processes only: an unrelated listener reads `unknown`, `start` declines it, outcomes are read from the declared value, and shutdown leaves an inherited backend running. The tests carry the `state-machine-proof: serving` marker the scaffold's scoreboard counts.
