"""Fail when wording from features this lite fork removed reappears.

Multi-host routing, the Cloudflare surface and fleet satellites live in the
upstream full fork; copied code or docs keep dragging their vocabulary back in
and misleading readers about what this fork does.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
THIS_FILE = Path(__file__).resolve()

# Phrases only the removed upstream features use. `cloudflared`-style header
# names in auth_middleware are a live concern and deliberately not matched.
VESTIGES = re.compile(
    r"satellite|another host|remote-owned|mac-mini|gaming's"
    r"|cloudflare tunnel|copy cloudflare url"
    r"|voice-transcriber|:8091\b",
    re.IGNORECASE,
)

SKIPPED_PREFIXES = ("app_web/static/_vendored/", "vendor/", "models/")


def _vendored_dests() -> tuple[str, ...]:
    # A vendored file is never edited here, and the fleet's shared text may
    # name things this fork removed, so the manifest's copies are not scanned.
    manifest = tomllib.loads((REPO / ".fleet.toml").read_text(encoding="utf-8"))
    return tuple(entry["dest"].rstrip("/") for entry in manifest["vendored"].values())


def _scanned(rels: list[str], vendored: tuple[str, ...]) -> list[str]:
    return [
        rel for rel in rels
        if rel and not rel.startswith(SKIPPED_PREFIXES)
        and not any(rel == dest or rel.startswith(f"{dest}/") for dest in vendored)
    ]


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True,
        check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    return out.split("\0")


def _hits(root: Path, rels: list[str]) -> list[str]:
    hits: list[str] = []
    for rel in rels:
        path = root / rel
        if path.resolve() == THIS_FILE or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary asset
        for lineno, line in enumerate(text.splitlines(), start=1):
            if VESTIGES.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()}")
    return hits


def test_no_removed_feature_vocabulary_in_tracked_text():
    hits = _hits(REPO, _scanned(_tracked_files(), _vendored_dests()))
    assert not hits, "removed-feature vocabulary found:\n" + "\n".join(hits)


def test_a_vendored_copy_is_skipped_and_any_other_file_still_fails(tmp_path: Path):
    rels = ["docs/shared.md", "docs/shared.md.bak", "kit/part.md", "docs/own.md"]
    for rel in rels:
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_text("A satellite machine.\n", encoding="utf-8")
    hits = _hits(tmp_path, _scanned(rels, ("docs/shared.md", "kit")))
    assert hits == [
        "docs/shared.md.bak:1: A satellite machine.",
        "docs/own.md:1: A satellite machine.",
    ]
