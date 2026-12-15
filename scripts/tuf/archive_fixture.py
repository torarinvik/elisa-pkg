"""Package archives made without elisapkg."""

from __future__ import annotations

import json


def ustar(files: dict[str, bytes], mode: int = 0o644) -> bytes:
    """An archive with the fixed metadata that elisapkg requires."""
    archive = b""
    for name, content in files.items():
        fields = [name.encode().ljust(100, b"\0"), b"%07o\0" % mode, b"%07o\0" % 0, b"%07o\0" % 0, b"%011o\0" % len(content), b"%011o\0" % 0, b" " * 8, b"0", b"\0" * 100, b"ustar\x0000"]
        header = b"".join(fields).ljust(512, b"\0")
        header = header[:148] + b"%06o\0 " % sum(header) + header[156:]
        archive += header + content.ljust(-(-len(content) // 512) * 512, b"\0")
    return archive + b"\0" * 1024


def manifest(version: str = "1.0.0", **changes: object) -> bytes:
    package = {"name": "alpha", "version": version, **changes.pop("package", {})}
    return json.dumps({"schema-version": 1, "package": package, "targets": [{"name": "alpha", "kind": "lib", "entry": "src/lib.elisa"}], "dependencies": {}, **changes}).encode()


def release(content: bytes) -> bytes:
    return ustar({"elisapkg.json": content, "src/lib.elisa": b"module Alpha:\n"})
