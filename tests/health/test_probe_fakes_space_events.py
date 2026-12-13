"""Free space and the port-exhaustion events, pinned on every platform.

The partition table and the event log are faked in the shape each platform
returns them, so no drive or log is read.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.health import probes

_GIB = 1024 ** 3


def _part(mountpoint: str, opts: str, fstype: str = "NTFS") -> SimpleNamespace:
    return SimpleNamespace(mountpoint=mountpoint, opts=opts, fstype=fstype)


def _usage(free_gb: float, total_gb: float) -> SimpleNamespace:
    return SimpleNamespace(free=free_gb * _GIB, total=total_gb * _GIB)


@pytest.mark.parametrize(
    ("platform", "parts", "names"),
    [
        # Windows tags each volume fixed, removable or cdrom, and roots read as C:\.
        pytest.param("win32", [_part("C:\\", "rw,fixed"), _part("E:\\", "rw,removable"),
                               _part("F:\\", "cdrom", "")], ["C:"], id="windows"),
        # macOS lists the sealed system volume and the data volume.
        pytest.param("darwin", [_part("/", "ro,local,rootfs", "apfs"),
                                _part("/System/Volumes/Data", "rw,local", "apfs")],
                     ["/", "/System/Volumes/Data"], id="macos"),
        pytest.param("linux", [_part("/", "rw,relatime", "ext4")], ["/"], id="linux"),
    ],
)
def test_free_space_reads_fixed_drives_only(platform, parts, names, monkeypatch):
    monkeypatch.setattr(probes.sys, "platform", platform)
    rows = probes.free_space(partitions=lambda: parts, usage=lambda mount: _usage(50.0, 200.0))
    assert [r["drive"] for r in rows] == names
    assert rows[0] == {**rows[0], "free_gb": 50.0, "total_gb": 200.0, "free_percent": 25.0}


def test_a_drive_that_is_not_ready_is_skipped_and_none_read_raises():
    def usage(mount):
        raise OSError("The device is not ready")

    with pytest.raises(OSError, match="no fixed drive"):
        probes.free_space(partitions=lambda: [_part("D:\\", "rw,fixed")], usage=usage)


_EVENT = ("<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System>"
          "<Provider Name='Tcpip'/><EventID>{id}</EventID>"
          "<TimeCreated SystemTime='{ts}'/><EventRecordID>{rec}</EventRecordID></System></Event>")


def test_windows_exhaustion_events_parse_newest_first(monkeypatch):
    monkeypatch.setattr(probes.sys, "platform", "win32")
    queries = []

    def read_xml(query):
        queries.append(query)
        return [_EVENT.format(id=4266, ts="2026-12-12T13:30:25.5697238Z", rec=101383),
                _EVENT.format(id=4231, ts="2026-12-12T17:00:16.8501866Z", rec=101450),
                _EVENT.format(id=7036, ts="2026-12-12T17:10:00.0Z", rec=101460)]

    events = probes.exhaustion_events(read_xml=read_xml)
    assert [(e["event_id"], e["protocol"], e["record_id"]) for e in events] == [(4231, "tcp", 101450),
                                                                               (4266, "udp", 101383)]
    assert events[0]["ts"] == pytest.approx(1797094816.85, abs=0.01)
    assert "Provider[@Name='Tcpip']" in queries[0] and "timediff(@SystemTime) <= 3600000" in queries[0]


@pytest.mark.parametrize("platform", [pytest.param("darwin", id="macos"), pytest.param("linux", id="linux")])
def test_exhaustion_events_are_unsupported_off_windows(platform, monkeypatch):
    monkeypatch.setattr(probes.sys, "platform", platform)
    with pytest.raises(probes.Unsupported):
        probes.exhaustion_events()
