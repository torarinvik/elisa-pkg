"""Copy a local file or an HTTPS download only when its SHA-256 matches."""

from __future__ import annotations

import hashlib
import hmac
from http.client import HTTPException
from pathlib import Path
import sys
import time
from typing import Callable, TypeVar
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen

BLOCK_BYTES = 1024 * 1024
RETRY_PAUSES_SECONDS = (2, 10)
Result = TypeVar("Result")


def with_retries(url: str, action: Callable[[], Result]) -> Result:
    """Run `action`, which reads `url`, and again after a failed connection.

    A server that answers with a 4xx status would say the same again, except
    that it was too busy (408 and 429).
    """
    for pause in RETRY_PAUSES_SECONDS:
        try:
            return action()
        except (OSError, HTTPException) as error:
            if isinstance(error, HTTPError) and error.code < 500 and error.code not in (408, 429):
                raise
            print(f"could not read {url}: {error}; trying again in {pause} seconds", file=sys.stderr)
            time.sleep(pause)
    return action()


def read_bytes(url: str, limit_bytes: int) -> bytes:
    """The content of the HTTPS address `url`, or at most its first `limit_bytes`."""
    def read() -> bytes:
        with urlopen(url, timeout=30) as stream:
            return stream.read(limit_bytes)
    return with_retries(url, read)


def copy_verified(source: str, destination: Path, expected_sha256: str, limit_bytes: int) -> None:
    """Write `source` to `destination` and raise ValueError unless its digest is expected.

    `source` is a local path or an HTTPS URL. Redirects must stay on HTTPS. The
    destination must not exist yet, and it holds unverified bytes after a failure,
    so callers write it inside a private temporary directory.
    """
    url = urlsplit(source)
    if url.scheme and url.scheme != "https":
        raise ValueError(f"downloads must use HTTPS: {source}")
    if url.scheme:
        digest = with_retries(source, lambda: copy_download(source, destination, limit_bytes))
    else:
        with open(source, "rb") as stream:
            digest = copy_stream(source, stream, destination, limit_bytes)
    if not hmac.compare_digest(digest, expected_sha256.lower()):
        raise ValueError(f"SHA-256 of {source} does not match the expected digest")


def copy_download(source: str, destination: Path, limit_bytes: int) -> str:
    """Write the download to `destination`, without what an earlier try left there."""
    with urlopen(source, timeout=30) as stream:
        if urlsplit(stream.geturl()).scheme != "https":
            raise ValueError(f"download redirected outside HTTPS: {source}")
        destination.unlink(missing_ok=True)
        digest = copy_stream(source, stream, destination, limit_bytes)
        announced = stream.headers.get("Content-Length")
    if announced is not None and destination.stat().st_size < int(announced):
        raise ConnectionError("the connection ended early")
    return digest


def copy_stream(source: str, stream, destination: Path, limit_bytes: int) -> str:
    """Write `stream` to the new file `destination` and return its SHA-256."""
    digest = hashlib.sha256()
    with destination.open("xb") as output:
        for block in iter(lambda: stream.read(BLOCK_BYTES), b""):
            if output.tell() + len(block) > limit_bytes:
                raise ValueError(f"{source} exceeds the {limit_bytes}-byte size limit")
            digest.update(block)
            output.write(block)
    return digest.hexdigest()
