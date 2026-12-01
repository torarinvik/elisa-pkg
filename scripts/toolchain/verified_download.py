"""Copy a local file or an HTTPS download only when its SHA-256 matches."""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

BLOCK_BYTES = 1024 * 1024


def copy_verified(source: str, destination: Path, expected_sha256: str, limit_bytes: int) -> None:
    """Write `source` to `destination` and raise ValueError unless its digest is expected.

    `source` is a local path or an HTTPS URL. Redirects must stay on HTTPS. The
    destination must not exist yet, and it holds unverified bytes after a failure,
    so callers write it inside a private temporary directory.
    """
    url = urlsplit(source)
    if url.scheme and url.scheme != "https":
        raise ValueError(f"downloads must use HTTPS: {source}")
    digest = hashlib.sha256()
    with (urlopen(source, timeout=30) if url.scheme else open(source, "rb")) as stream:
        if url.scheme and urlsplit(stream.geturl()).scheme != "https":
            raise ValueError(f"download redirected outside HTTPS: {source}")
        with destination.open("xb") as output:
            for block in iter(lambda: stream.read(BLOCK_BYTES), b""):
                if output.tell() + len(block) > limit_bytes:
                    raise ValueError(f"{source} exceeds the {limit_bytes}-byte size limit")
                digest.update(block)
                output.write(block)
    if not hmac.compare_digest(digest.hexdigest(), expected_sha256.lower()):
        raise ValueError(f"SHA-256 of {source} does not match the expected digest")
