# Machine health

`GET /admin/api/machines/health` answers whether this computer is under pressure: `ok`, `watch`, `act`, or `unknown`, with a one-line reason, a suggested fix and the rows behind it. A launcher on the same computer reads it over loopback the way app-launcher reads local-llm-hub's endpoint of the same name, so the response keeps that shape (`tests/fixtures/upstream_machine_health.json` is the contract). It is read-only: nothing here kills, restarts or closes anything.

`GET /admin/api/machines/health/detail` is the same verdict plus two rows of Lite's own, kept out of the upstream-shaped endpoint: `drives` (free space per fixed drive) and `port_events` (the port-exhaustion events of the last hour). The Hub tab's **Machine health** row and sheet read it every 30 s while the tab is shown.

## What it measures

One tick every 30 s (`src/health/watch.py`), on its own `health` thread pool, reads six probes in-process (`src/health/probes.py`):

| Reading | Source | Rows |
| --- | --- | --- |
| `memory` | `GetPerformanceInfo` via ctypes | `system.commit_*`, `system.ram_available_*` |
| `tcp` (the port table) | `psutil.net_connections` | `ports.tcp`, `ports.udp`, `ports.top_holders`, `system.tcp_time_wait`, `system.ephemeral_ports_*` |
| `disk` | `\PhysicalDisk(*)` performance counters via PDH and ctypes (`src/health/pdh.py`) | `disks[]`: busy %, queue, ms per read and write |
| `processes` | `NtQuerySystemInformation` via ctypes; psutil off Windows | `offenders.memory_mb`: the top 5 processes by memory |
| `space` | `psutil.disk_usage` per fixed drive (removable and optical drives left out) | `drives[]` in the detail; `system.disk_free_*` for the drive with the least free share |
| `port_events` | the System log through the Windows Event Log API (`EvtQuery` via ctypes) | `port_events[]` in the detail: Tcpip events 4227, 4231 and 4266 of the last hour, newest first |

`offenders.memory_mb` rows are `{name, pid, value, rate_per_hour}`, largest first, the shape local-llm-hub serves. `value` is in MB: private bytes on Windows (the process's share of commit charge), resident memory elsewhere, where a process this user may not read is left out. `rate_per_hour` is always `null` (no history is kept), and the rows carry no app label. Which agent lane a process belongs to is a separate reading: [lane-load.md](lane-load.md). The list ranks only; it adds no finding of its own.

No probe spawns a process: no PowerShell, WMI, `netstat`, `netsh` or `wevtutil`. The computer this runs on is slow, so a timer-driven spawn is the cost this design avoids. One consequence: the dynamic port range is taken as Windows' default 49152-65535 (`ports.tcp.range`) because reading a changed range needs `netsh`.

On a desktop with about 900 sockets and 1,000 processes a tick takes about 25 ms of CPU, under 0.1% of one core at the 30 s cadence (the first tick, which opens the PDH query, about 330 ms). Roughly 10-14 ms of it is the process table, most of that inside the one kernel call. The budget is 0.1% of one core: 30 ms of CPU per tick. `ports.cpu_ms` and `sample_ms` report each tick's actual cost.

## Verdict rules

Thresholds match local-llm-hub's defaults (`src/health/verdict.py`): commit charge watch 85% / act 95%; available RAM watch below 10% / act below 5%; TCP time wait watch 4,000 / act 10,000 sockets; TCP or UDP ephemeral ports in use watch 50% / act 80%; a disk is `watch` after 3 consecutive ticks at least 90% busy with a queue of 4 and 30 ms per operation, `alert` (an `act` finding) after 5 at 95%, 8 and 100 ms. A fixed drive is `act` below 10 GB or 5% free and `watch` below 15%. A Tcpip 4231 (TCP) or 4266 (UDP) event, Windows running out of ephemeral ports, is `act` for 15 minutes and `watch` for the rest of the hour; a 4227 (a port still in time wait could not be reused) is only ever `watch`. The event log is the ground truth for port exhaustion: a burst that drains between two port samples still leaves its event there.

## Alerts

A move into or out of `act` is logged once and kept in `alerts`, newest last. A move into `act` is also sent as one Telegram message through the bot in `config/webapp_config.json` (`telegram_bot_token`, `telegram_alert_chat_id`, the same as the wrong-password alert), on a send thread so the tick never waits on it. Each act alert records its `delivery`: `pending` while the send runs, `sent`, `failed` (the reason names only the error type, since a transport error can carry the bot URL), `unconfigured` (no token and chat id), or `held` with a `delivery_note`. The cooldown is one message per condition (the metric of the worst `act` finding) every 6 hours, counted from the last successful send and kept in `health_alerts.json` under the hub's runtime-data directory, so a restart does not re-send it. A failed send starts no cooldown: the next move into `act` tries again. A clear is shown and logged, never sent.

## Unknown is its own state

A reading that was not taken is never shown as healthy. Each probe reports one state: `ok`, `failed` (it raised; the reason carries the error), `unsupported` (no such counter on this platform: commit and disk off Windows), `warming` (the disk counters need a second tick) or `overrun` (it took longer than its 2,000 ms budget; its value is discarded). The four upstream readings report it in `coverage`; `space` and `port_events` have no upstream key, so theirs shows only as their finding. Any state but `ok` adds an `unknown` finding with that reason and leaves its rows empty (`ports.stale: true`, `ports.tcp: null`, no `disks`, no `offenders.memory_mb` key rather than an empty list). The Hub header line stays quiet while the only unknown readings are `warming` ones, which is every start until the disk counters' second sample; the Machine health row and sheet say so meanwhile.

The endpoint answers from memory only, so a slow probe can never stall a request. A tick is never started on top of a running one; once the last sample is older than three intervals the verdict turns `unknown`, saying the next tick is still running when it is.
