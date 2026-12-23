"""Port and PID helpers for the hub and its backends.

The tray (``tray.tray.HubProcess``) owns the hub process; the per-model
backends are owned by :mod:`src.process.backend_process`. This module holds what
both share: the hub's loopback URL and reachability probe, listening-port
and PID lookups, and a force-kill.

**Ownership model.** A single hub process binds :8020; whoever spawned it
owns it. Callers that did not spawn a listener *adopt* it: they see it as
reachable but don't start a duplicate and don't tear it down on their own
exit. The three ownership states reported by the Models tab:

* ``OWNERSHIP_OURS`` — this hub spawned the process holding the port.
* ``OWNERSHIP_EXTERNAL`` — the port is held by someone else's process. It
  can be reached over the network and force-killed by PID, but there is no
  log tail (Windows can't attach to another process's stdout post-hoc).
* ``OWNERSHIP_NONE`` — nothing on the port.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
from collections.abc import Iterable
from typing import Optional

from src.http.http_client import get_sync_client

from ..host_profile import hub_port
from ..no_window import NO_WINDOW
from ..ports_scan import Reason, ScanResult, ScanUnknown, scan_listeners

logger = logging.getLogger(__name__)

# Health checks and the canonical "self" URL use loopback whatever interface
# uvicorn binds (`hub.bind_host`). The port comes from config/models.yaml
# `hub.port`.
LOCAL_HOST = "127.0.0.1"
PORT = hub_port()
BASE_URL = f"http://{LOCAL_HOST}:{PORT}"

OWNERSHIP_OURS = "ours"
OWNERSHIP_EXTERNAL = "external"
OWNERSHIP_NONE = "none"

# On Windows, give the child its own process group and a hidden console of
# its own, so a console event at the launcher's group never reaches it and
# silent parents (pythonw, e.g. the tray) don't spawn a stray cmd window.
WIN_NEW_GROUP = (
    subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW if sys.platform == "win32" else 0
)


def lan_ip() -> Optional[str]:
    """Best-effort LAN IP of this machine.

    Uses the UDP-connect trick: no packet is actually sent, but the OS
    routing table picks the outbound interface, which is the address
    other machines on the LAN should use to reach us. Returns None if
    no route is available (fully offline).
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def is_reachable(timeout: float = 1.5) -> bool:
    try:
        # hub-client-id-exempt: the hub probing its own liveness; no feature sends this
        r = get_sync_client().get(f"{BASE_URL}/health", timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


class ListeningSnapshot(dict):
    """Port → PIDs map that also says whether the scan worked.

    ``known`` is False when the scan did not establish who listens: the map is
    then empty because nothing could be read, not because nothing listens. A
    plain ``dict`` (a test double, an older caller) counts as known; use
    :func:`snapshot_is_known` to read the flag.
    """

    known: bool = True


def snapshot_is_known(snapshot: dict) -> bool:
    """False only for a :class:`ListeningSnapshot` whose scan failed."""
    return getattr(snapshot, "known", True)


def _port_map(results: Iterable[ScanResult]) -> ListeningSnapshot:
    """Fold scan results into one snapshot; any unknown result makes it unknown."""
    snapshot = ListeningSnapshot()
    pids: dict[int, set[int]] = {}
    for result in results:
        if isinstance(result, ScanUnknown):
            snapshot.known = False
            return snapshot
        for listener in result:
            pids.setdefault(listener.port, set()).add(listener.pid)
    snapshot.update({port: sorted(found) for port, found in pids.items()})
    return snapshot


def snapshot_listening_pids(ports: Iterable[int] = ()) -> ListeningSnapshot:
    """Every listening TCP port → PID list, from one scan.

    ``ports`` are the ports the caller will look up. macOS and Linux hide the
    owner of another user's socket, so a machine-wide scan there is ``partial``
    whenever any such service listens; each of ``ports`` is then asked on its
    own.

    A scan that could not establish the answer gives an empty snapshot with
    ``known = False``: callers that act on ownership must read that as "no
    information", never as "nothing listens".
    """
    result = scan_listeners()
    wanted = sorted(set(ports))
    if wanted and isinstance(result, ScanUnknown) and result.reason is Reason.PARTIAL:
        return _port_map(scan_listeners(port=port) for port in wanted)
    return _port_map([result])


def find_port_pids(port: int) -> Optional[list[int]]:
    """PIDs listening on ``port``: ``[]`` when nothing does, ``None`` when the scan could not tell."""
    snapshot = _port_map([scan_listeners(port=port)])
    return snapshot.get(port, []) if snapshot_is_known(snapshot) else None


def resolve_external_pid(running: bool, port: int) -> Optional[int]:
    """PID of the process holding *port* when it isn't ours (``running`` is False).

    ``None`` means no holder is established: the port is free or the scan could
    not tell. A caller that has to tell those apart reads :func:`find_port_pids`.
    """
    if running:
        return None
    pids = find_port_pids(port)
    return pids[0] if pids else None


def external_pid() -> Optional[int]:
    """PID listening on the hub port, or ``None`` if none is established.

    The hub is never a child of the caller, so any listener is external.
    """
    return resolve_external_pid(False, PORT)


def kill_pid(target_pid: int) -> tuple[bool, str]:
    """Force-kill a PID. Uses taskkill on Windows, SIGKILL elsewhere."""
    try:
        if sys.platform == "win32":
            r = subprocess.run(
                ["taskkill", "/F", "/PID", str(target_pid)],
                capture_output=True, text=True, timeout=5,
                creationflags=NO_WINDOW,
            )
            if r.returncode == 0:
                return True, f"killed pid {target_pid}"
            return False, (r.stderr or r.stdout or "taskkill failed").strip()
        else:
            os.kill(target_pid, signal.SIGKILL)
            return True, f"killed pid {target_pid}"
    except ProcessLookupError:
        return True, f"pid {target_pid} already gone"
    except Exception as e:
        return False, f"error killing {target_pid}: {e}"
