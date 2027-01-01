# Load per lane

`GET /admin/api/machines/lanes` says which agent lane is using this computer: CPU, memory and process count for each running session, and the whole machine's CPU split by owner. app-launcher-lite reads it for the CPU ring in its session list and the CPU section below it. It is read-only: nothing here stops, restarts or signals a process.

## The answer

| Field | Meaning |
| --- | --- |
| `reading` | `ok`; `warming` (CPU needs a second sample, so it is `null`); `failed` or `stale` (no lanes are listed, and that means unknown, not idle) |
| `reason` | why `reading` is not `ok`, else `null` |
| `ts`, `interval_s` | when the sample was taken (epoch seconds) and the 5 s cadence |
| `core_count` | this computer's logical cores |
| `heavy_percent`, `heavy_sustain_s` | the limits in force |
| `sample_ms`, `cpu_ms` | what the sample itself cost |
| `lanes[]` | one row per session, heaviest first |
| `machine` | the whole machine: `cpu_percent`, `cores_used`, `cores`; `null` unless `reading` is `ok` |
| `owners` | the same reading for each owner, in local-llm-hub's kinds (below); `null` unless `reading` is `ok` |
| `others[]` | the 10 heaviest apps outside every lane, by process name (`unknown` when it has none), with the same load fields |

A lane row:

| Field | Meaning |
| --- | --- |
| `session_id` | the launcher's id for the session |
| `repo`, `issue` | from the newest issue claim the session holds, else from its checkout's folder name (`<repo>-wt-<N>`); `unknown` and `null` when neither says |
| `cpu_percent` | share of the whole machine: 4 of 16 cores busy is 25, and 100 is every core |
| `cores_used`, `core_count` | the same reading in cores |
| `memory_mb` | the private working set on Windows (Task Manager's Memory column), resident memory elsewhere |
| `processes` | how many processes the lane has |
| `heavy` | `true` once the share stayed above `heavy_percent` for `heavy_sustain_s`; `null` while a missing sample leaves that open |
| `above_since` | when the share went above the limit, else `null` |
| `gate` | `running` (`null` when it cannot be told), `label`, and `stage` when the gate publishes one |

A value that could not be read is `null`, never 0.

## The split by owner

The entries of `owners` add up to every core for the whole window.

| Owner | What it holds |
| --- | --- |
| `lane` | the processes of every lane |
| `job` | the tree under each running Job that the launcher lists in `GET /api/jobs/running` |
| `app` | processes outside lanes and Jobs that run in a git checkout, or under a process that does |
| `other` | the rest |
| `unknown` | a folder on the way up was refused, or a Job executor's tree while the Jobs list is incomplete |
| `unseen` | what the machine used beyond the processes that were read, mostly ones shorter than a sample |
| `idle` | what nothing used |

An owner that could not be measured is `null`, never 0: one of its processes had no CPU reading (then `unseen` is `null` too), or `job` while a Job's processes are counted as `unknown`. A Job's processes are left out of `lanes[]`.

## Whose process it is

A lane's root is the process a launcher's session host started for the session, or the console of a detached session. Everything below it in the parent chain is the lane's, so a scanner or browser that a gate started counts for that lane. A session started inside another lane's tree, such as a test's, counts for the outer lane.

The session id in a process's environment is not enough on its own. An app restarted from a lane inherits the id and keeps it after it has left the lane's tree, so such an app is listed under its own name. The same holds for a background process whose parent has ended.

## CPU between samples

Each sample compares every process's CPU time with the previous one. A process that starts and ends between two samples is never seen, and one that ends loses the time since its last sample, so a lane that runs many very short commands reads a little low.

## Settings

Nothing needs configuring. `lane_load.heavy_percent` (25) and `lane_load.heavy_sustain_s` (30) can be set in `config/models.local.yaml` and apply at the next hub start. `lane_load.launcher_url` is the launcher asked for its running Jobs (default: app-launcher-lite on loopback); empty means there is none. A certificate is not checked on loopback.

## Cost

On Windows the process table is one kernel call. A process's command line, environment or folder is opened once per process, to find lane roots and what an app is. The running Jobs are one loopback read per sample, asked again after 15 s when it fails. At about 700 processes and 14 lanes the sampler uses about 0.5% of one core, 0.03% of a 16-core machine.
