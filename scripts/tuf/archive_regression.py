#!/usr/bin/env python3
"""Check the archives of signed releases before anything uses them."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from fixtures import ROOT, compile_probe


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/archives.elisa"}"

# `FOLDER VERSION DIGEST LENGTH [PACKAGE REQUIREMENT]` reads the archive of that
# release of `alpha`, prints its size in bytes and exits with the code.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        version: darray[u8] = ByteText::with_text([], arguments[2].cast[cstr])
        digest: darray[u8] = ByteText::with_text([], arguments[3].cast[cstr])
        length: mutable u64 = 0.u64()
        written: darray[u8] = ByteText::with_text([], arguments[4].cast[cstr])
        for index in 0..<written.count |length, written|:
            length <- length * 10.u64() + (written[index] - 48.u8()).u64()
        dependencies: mutable darray[Solver::Constraint] = []
        if argument_count > 6:
            dependencies.push(Solver::Constraint{{package: ByteText::with_text([], arguments[5].cast[cstr]), requirement: ByteText::with_text([], arguments[6].cast[cstr])}})
        folder: darray[u8] = ByteText::with_bytes(ByteText::with_text(ByteText::with_text([], "packages/alpha/"), arguments[2].cast[cstr]), ByteText::with_text([], "/"))
        archive: TufCatalog::Archive = TufCatalog::Archive{{path: ByteText::with_text(ByteText::with_bytes(folder, digest), ".tar"), digest: digest, length: length}}
        content: mutable darray[u8] = ByteText::with_text([], "left over")
        code: TufArchives::Code = TufArchives::read(ByteText::with_text([], arguments[1].cast[cstr]), ByteText::with_text([], "alpha"), version, dependencies, archive, &content)
        CliOutput::write_bytes(1, ByteText::with_decimal([], content.count.u64()))
        code.i64()
'''

CODES = ("Ok", "Missing", "Unreadable", "WrongContent", "MalformedArchive", "OtherRelease")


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


class Archives:
    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.folder = probe, work / "targets"

    def place(self, content: bytes, digest: str) -> Path:
        path = self.folder / "packages/alpha/1.0.0" / f"{digest}.{digest}.tar"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def expect(self, description: str, expected: str, content: bytes, *dependency: str, stored: bytes | None = None, length: int | None = None) -> None:
        """Sign `content` as a release, store it or `stored`, and read it."""
        digest = hashlib.sha256(content).hexdigest()
        self.place(content if stored is None else stored, digest)
        self.read(description, expected, digest, len(content) if length is None else length, *dependency)

    def read(self, description: str, expected: str, digest: str, length: int, *dependency: str) -> None:
        result = subprocess.run([str(self.probe), str(self.folder), "1.0.0", digest, str(length), *dependency], capture_output=True, text=True, timeout=120, check=False)
        assert CODES[result.returncode:result.returncode + 1] == (expected,), f"{description}: expected {expected}, got {CODES[result.returncode:result.returncode + 1] or result.returncode}"
        assert result.stdout == (str(length) if expected == "Ok" else "0"), f"{description}: {result.stdout} bytes were handed out"


def check_content(archives: Archives) -> None:
    good = release(manifest())
    archives.expect("a release", "Ok", good)
    archives.expect("a changed byte", "WrongContent", good, stored=good.replace(b"Alpha", b"Alphb"))
    archives.expect("a shorter file", "WrongContent", good, stored=good[:-512])
    archives.expect("a longer file", "WrongContent", good, stored=good + b"\0" * 512)
    archives.expect("another signed length", "WrongContent", good, length=len(good) + 1)
    archives.expect("an empty file", "WrongContent", good, stored=b"")
    archives.read("a file that is not there", "Missing", "ab" * 32, len(good))
    digest = hashlib.sha256(good).hexdigest()
    path = archives.place(good, digest)
    path.rename(path.with_name("moved.tar"))
    path.symlink_to("moved.tar")
    archives.read("a link in place of the file", "Unreadable", digest, len(good))
    path.unlink()


def check_form(archives: Archives) -> None:
    for description, content in {
        "a file that is no archive": b"#!/bin/sh\n",
        "a file outside the package": ustar({"elisapkg.json": manifest(), "../outside": b"x"}),
        "an absolute path": ustar({"elisapkg.json": manifest(), "/tmp/outside": b"x"}),
        "a program that may be run": ustar({"elisapkg.json": manifest()}, mode=0o755),
        "an archive without its end": release(manifest())[:-1024],
        "no files": b"\0" * 1024,
    }.items():
        archives.expect(description, "MalformedArchive", content)


def check_release(archives: Archives) -> None:
    beta = {"beta": {"registry": "primary", "version": "^1.0.0"}}
    archives.expect("no manifest", "OtherRelease", ustar({"src/lib.elisa": b""}))
    archives.expect("a manifest that is no JSON", "OtherRelease", release(b"{"))
    archives.expect("another name", "OtherRelease", release(manifest(package={"name": "alpine"})))
    archives.expect("another version", "OtherRelease", release(manifest("1.0.1")))
    archives.expect("a dependency that was not signed", "OtherRelease", release(manifest(dependencies=beta)))
    archives.expect("a signed dependency that is gone", "OtherRelease", release(manifest()), "beta", "^1.0.0")
    archives.expect("another requirement", "OtherRelease", release(manifest(dependencies=beta)), "beta", "^1.1.0")
    archives.expect("the signed dependency", "Ok", release(manifest(dependencies=beta)), "beta", "^1.0.0")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-archive-") as raw:
        work = Path(raw).resolve()
        archives = Archives(compile_probe(work, PROBE), work)
        for check in (check_content, check_form, check_release):
            check(archives)
    print("TUF archive regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
