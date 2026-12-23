"""``python -m src.audio.bench`` with ``run``, ``list``, ``fetch``, ``bundle`` and ``kit``.

``run`` measures every installed candidate (or those ``--only`` names, with
``*`` wildcards) on the clips and writes the table to stdout and ``--out``;
``--profile`` keeps one GPU's candidates and checks free VRAM (profiles.py).
``list`` shows each candidate and whether it is installed here. ``fetch`` and
``bundle`` get the files, over the network or by way of a folder (fetch.py).
``kit`` packs a fully offline benchmark into text parts (kit.py).
"""

from __future__ import annotations

import argparse
import fnmatch
import logging
import sys
from pathlib import Path
from typing import List, Optional

from src.process.runtime_files import checked_write_path

from . import candidates as cands
from .artifacts import python_versions
from .clips import ClipError, NoClips, load_clips
from .fetch import bundle, fetch, items
from .kit import DROPPABLE, PART_MB, PYTHONS, KitError, build
from .measure import GpuProbe, run_all
from .profiles import PROFILES
from .report import render, transcripts

logger = logging.getLogger(__name__)

SAMPLE_CLIPS = cands.PROJECT_ROOT / "assets" / "asr-bench-clips"
BUNDLE_DIR = Path("data") / "asr-bench-bundle"


def _selected(root: Path, patterns: Optional[List[str]]) -> List[cands.Candidate]:
    every = cands.catalog(root)
    if not patterns:
        return every
    return [c for c in every if any(fnmatch.fnmatch(c.id, p) for p in patterns)]


def _write(path: Optional[Path], text: str) -> None:
    if path:
        target = checked_write_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        logger.info("✅ wrote %s", target)


def _no_clips(why: str) -> int:
    logger.error("❌ %s: point --clips at a folder of 16 kHz mono 16-bit WAVs (docs/asr-benchmark.md), "
                 "or try the shipped samples: --clips \"%s\"", why, SAMPLE_CLIPS)
    return 2


def _run(args: argparse.Namespace) -> int:
    if args.clips is None:
        return _no_clips("no --clips folder given")
    try:
        clips = load_clips(args.clips)
    except NoClips as exc:
        return _no_clips(str(exc))
    except ClipError as exc:
        logger.error("❌ %s", exc)
        return 2
    selected = _selected(args.root, args.only)
    profile = PROFILES.get(args.profile)
    if profile is not None:
        selected = [c for c in selected if c.id in profile]
    if not selected:
        logger.error("❌ no candidate matches %s", args.only)
        return 2
    gpu = GpuProbe(args.gpu_index)
    rows = run_all(selected, clips, avoid=cands.registry_ports(), language=args.language, gpu=gpu,
                   vram_needs=profile)
    table = render(rows, clips, gpu.name())
    sys.stdout.write(table)
    _write(args.out, table)
    _write(args.transcripts, transcripts(rows, clips))
    return 0


def _list(args: argparse.Namespace) -> int:
    for c in _selected(args.root, args.only):
        try:
            reason = c.missing()
        except Exception as exc:  # noqa: BLE001 — one broken install must not hide the others
            reason = f"install check failed: {type(exc).__name__}: {exc}"
        sys.stdout.write(f"{c.id:36} {'installed' if reason is None else 'not installed: ' + reason}\n")
    return 0


def _kit(args: argparse.Namespace) -> int:
    try:
        build(args.out, cache=args.bundle, part_mb=args.part_mb, drop=args.drop,
              pythons=args.python, faster_whisper_dir=args.faster_whisper_model)
    except KitError as exc:
        logger.error("❌ %s", exc)
        return 1
    return 0


def _add_kit_parser(sub: argparse._SubParsersAction) -> None:
    kit = sub.add_parser("kit", help="pack a fully offline benchmark into base64 text parts")
    kit.add_argument("--out", type=Path, required=True, help="new or empty folder for the parts")
    kit.add_argument("--bundle", type=Path, default=BUNDLE_DIR,
                     help=f"download cache; what is already there is reused (default: {BUNDLE_DIR})")
    kit.add_argument("--part-mb", type=float, default=PART_MB, help=f"size of one text part (default: {PART_MB})")
    kit.add_argument("--drop", nargs="+", default=[], choices=DROPPABLE, help="components to leave out")
    kit.add_argument("--python", nargs="+", default=list(PYTHONS), choices=PYTHONS,
                     help="the other PC's possible Python versions (default: all)")
    kit.add_argument("--faster-whisper-model", type=Path,
                     help="a CTranslate2 model folder to carry instead of the pinned download")


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m src.audio.bench")
    parser.add_argument("--root", type=Path, default=cands.PROJECT_ROOT,
                        help="checkout whose vendor/ and models/ hold the engines (default: this one)")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="measure the installed candidates")
    run.add_argument("--clips", type=Path,
                     help="folder of 16 kHz mono 16-bit WAVs, each with an optional same-stem .txt reference")
    run.add_argument("--only", nargs="+", help="candidate ids or patterns (see `list`)")
    run.add_argument("--profile", choices=sorted(PROFILES), help="one GPU's candidates, with a free-VRAM check")
    run.add_argument("--language", default="en")
    run.add_argument("--gpu-index", type=int, default=0)
    run.add_argument("--out", type=Path, help="also write the table here")
    run.add_argument("--transcripts", type=Path, help="write each candidate's text per clip here")
    lst = sub.add_parser("list", help="show each candidate and whether it is installed")
    lst.add_argument("--only", nargs="+")
    get = sub.add_parser("fetch", help="download the benchmark-only models, or install them from a bundle")
    get.add_argument("items", nargs="*",
                     help=f"any of: {', '.join(items())} (default: the models; with --from, all)")
    get.add_argument("--from", dest="source", type=Path, help="install from a bundle folder, downloading nothing")
    pack = sub.add_parser("bundle", help="download everything into one folder to copy to another PC")
    pack.add_argument("items", nargs="*", help=f"any of: {', '.join(items())} (default: all)")
    pack.add_argument("--out", type=Path, default=BUNDLE_DIR, help=f"folder to fill (default: {BUNDLE_DIR})")
    pack.add_argument("--python", choices=python_versions(),
                      help="the other PC's Python version, for the CUDA wheel (default: this one)")
    _add_kit_parser(sub)
    args = parser.parse_args(argv)
    if args.command == "kit":
        return _kit(args)
    if args.command == "run":
        return _run(args)
    if args.command == "list":
        return _list(args)
    if args.command == "bundle":
        return bundle(args.out, args.items, python=args.python)
    return fetch(args.root, args.items, source=args.source)


if __name__ == "__main__":
    sys.exit(main())
