"""Machine health: a cheap, read-only verdict on ports, commit charge and disk load.

One background tick every ``interval_s`` reads four probes in-process
(psutil and Windows APIs through ctypes; never a spawned tool), judges them
``ok`` / ``watch`` / ``act`` / ``unknown`` and keeps the answer in memory for
``GET /admin/api/machines/health``. Nothing here kills, restarts or closes
anything.

  * ``probes``  — the four readings: memory (commit + RAM), ports, disk load,
    the processes holding the most memory.
  * ``verdict`` — pure rules over the readings; the response shape.
  * ``watch``   — the tick, the per-reading time budget, staleness and alerts.
"""
