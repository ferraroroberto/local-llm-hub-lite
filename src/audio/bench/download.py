"""Download one pinned file, trusting the operating system's certificate store, and check it.

A network that re-signs TLS installs its own root certificate in that store,
which Python's bundled list does not hold. Certificates are always verified.
"""

from __future__ import annotations

import hashlib
import logging
import ssl
from pathlib import Path

import httpx
import truststore

from src.process.runtime_files import checked_write_path

from .artifacts import Artifact

logger = logging.getLogger(__name__)

_TIMEOUT_S = 60.0
_CHUNK = 1 << 20


class ArtifactError(RuntimeError):
    """A file that cannot be used; the subclass and the message say why."""


class WrongSize(ArtifactError):
    """Truncated, or a block page saved in the file's place."""


class WrongHash(ArtifactError):
    """The right size, but not the pinned content."""


class Untrusted(ArtifactError):
    """The server's certificate is not in this PC's certificate store."""


def tls_context() -> ssl.SSLContext:
    """A verifying client context backed by the operating system's certificate store."""
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path, artifact: Artifact, source: str) -> None:
    """Raise unless ``path`` is the pinned file; ``source`` is the URL or path the bytes came from."""
    size = path.stat().st_size
    if size != artifact.size:
        raise WrongSize(f"wrong size: {size:,} bytes from {source}, expected {artifact.size:,}. "
                        f"A file far smaller than expected is usually a proxy's block page.")
    if _sha256(path) != artifact.sha256:
        raise WrongHash(f"wrong SHA-256: the file from {source} has the expected size but other content")


def download(artifact: Artifact, dest: Path) -> None:
    """Write ``artifact`` to ``dest``; ``dest`` is only touched once the bytes pass :func:`verify`."""
    partial = checked_write_path(dest.with_name(dest.name + ".part"))
    partial.parent.mkdir(parents=True, exist_ok=True)
    logger.info("ℹ️ downloading %s (%.1f MB)", artifact.url, artifact.size / 1e6)
    try:
        # security-exempt: `artifact.url` is a pinned catalog entry (fixed host, revision, size and SHA-256 checked below); httpx keeps the user's proxy settings, which safe_outbound ignores
        with httpx.stream("GET", artifact.url, follow_redirects=True, timeout=_TIMEOUT_S,
                          verify=tls_context()) as resp:
            resp.raise_for_status()
            with partial.open("wb") as fh:
                for chunk in resp.iter_bytes(_CHUNK):
                    # security-exempt: verify() below refuses a file whose SHA-256 differs, before it is used
                    fh.write(chunk)
    except httpx.ConnectError as exc:
        if "certificate" not in str(exc).lower():
            raise
        raise Untrusted(f"certificate not trusted by this PC's certificate store: {artifact.url} ({exc}). "
                        f"Install the network's root certificate, or bring the file in a bundle.") from exc
    try:
        verify(partial, artifact, artifact.url)
    except ArtifactError:
        partial.unlink()
        raise
    partial.replace(dest)
