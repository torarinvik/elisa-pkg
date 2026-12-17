#!/usr/bin/env python3
"""Add releases to a package's list, withdraw them, and check what is signed."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from archive_fixture import manifest, release, ustar
from fixtures import NOW, ROOT, canonical, compile_probe


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/publication.elisa"}"

def content(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    loaded: mutable darray[u8] = []
    read: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &loaded)
    loaded if read else []

# `release CURRENT ARCHIVE` or `status CURRENT VERSION STATUS` prints the list to
# sign and exits with the code. `time SECONDS` prints a time.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        mode: darray[u8] = ByteText::with_text([], arguments[1].cast[cstr])
        if ByteText::equal_text(mode, "time"):
            for index in 2..<argument_count |arguments|:
                digits: darray[u8] = ByteText::with_text([], arguments[index].cast[cstr])
                seconds: mutable u64 = 0.u64()
                for position in 0..<digits.count |seconds, digits|:
                    seconds <- seconds * 10.u64() + (digits[position] - 48.u8()).u64()
                CliOutput::write_bytes(1, ByteText::with_text(TufTimestamp::text(seconds), "\\n"))
            return 0
        registry: darray[u8] = ByteText::with_text([], "main")
        current: darray[u8] = content(arguments[2].cast[cstr])
        signed: mutable darray[u8] = ByteText::with_text([], "left over")
        code: mutable TufPublication::Code = TufPublication::Code.Ok
        if ByteText::equal_text(mode, "release"):
            code <- TufPublication::with_release(current, registry, content(arguments[3].cast[cstr]), {NOW + 86400}.u64(), &signed)
        else:
            wanted: darray[u8] = ByteText::with_text([], arguments[4].cast[cstr])
            status: TufCatalog::Status = TufCatalog::Status.Yanked if ByteText::equal_text(wanted, "yanked") else TufCatalog::Status.Revoked if ByteText::equal_text(wanted, "revoked") else TufCatalog::Status.Published
            code <- TufPublication::with_status(current, ByteText::with_text([], "alpha"), registry, ByteText::with_text([], arguments[3].cast[cstr]), status, {NOW + 86400}.u64(), &signed)
        CliOutput::write_bytes(1, signed)
        code.i64()
'''

CODES = ("Ok", "MalformedArchive", "NotPublishable", "MissingCompilerRequirement", "OtherPackage", "AlreadyPublished", "UnknownVersion", "AlreadyRevoked", "Refused")
ELISA = {"elisa": ">=0.1.0 <1.0.0"}


class Publisher:
    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.work = probe, work
        self.current = work / "current.json"
        self.start()

    def start(self, signed: object = None) -> None:
        """Begin with this list, or with a package that has no list yet."""
        self.current.write_text("" if signed is None else json.dumps({"signed": signed, "signatures": []}), encoding="utf-8")

    def run(self, description: str, expected: str, *arguments: object) -> dict[str, object] | None:
        result = subprocess.run([str(self.probe), arguments[0], str(self.current), *map(str, arguments[1:])], capture_output=True, text=True, timeout=120, check=False)
        actual = CODES[result.returncode] if 0 <= result.returncode < len(CODES) else result.returncode
        assert actual == expected, f"{description}: expected {expected}, got {actual}"
        if expected != "Ok":
            assert result.stdout == "", f"{description}: {result.stdout}"
            return None
        signed = json.loads(result.stdout)
        assert result.stdout == canonical(signed), f"{description}: not the canonical form"
        self.start(signed)
        return signed

    def release(self, description: str, expected: str, archive: bytes) -> dict[str, object] | None:
        path = self.work / "package.tar"
        path.write_bytes(archive)
        return self.run(description, expected, "release", path)

    def status(self, description: str, expected: str, version: str, status: str) -> dict[str, object] | None:
        return self.run(description, expected, "status", version, status)


def package(version: str = "1.0.0", **changes: object) -> bytes:
    return release(manifest(version, package=ELISA, **changes))


def target(archive: bytes, version: str, status: str = "published", dependencies: tuple[tuple[str, str], ...] = (), description: str = "") -> tuple[str, dict[str, object]]:
    digest = hashlib.sha256(archive).hexdigest()
    details = {"schema-version": 2, "description": description, "registry": "main", "package": "alpha", "version": version, "elisa": ELISA["elisa"], "archive-format": "ustar-v1", "status": status,
               "dependencies": [{"registry": "main", "package": name, "requirement": requirement} for name, requirement in dependencies]}
    return f"packages/alpha/{version}/{digest}.tar", {"length": len(archive), "hashes": {"sha256": digest}, "custom": {"elisapkg": details}}


def listing(version: int, *targets: tuple[str, dict[str, object]]) -> dict[str, object]:
    return {"_type": "targets", "spec_version": "1.0.31", "version": version, "expires": "2026-12-16T12:00:00Z", "targets": dict(targets)}


def check_releases(publisher: Publisher) -> None:
    first = package()
    second = package("1.10.0", dependencies={"gamma": {"registry": "primary", "version": "~2.0.0"}, "beta": {"registry": "primary", "version": "^1.0.0"}})
    third = package("1.9.0")
    assert publisher.release("the first release", "Ok", first) == listing(1, target(first, "1.0.0"))
    with_second = publisher.release("a release with dependencies", "Ok", second)
    assert with_second == listing(2, target(first, "1.0.0"), target(second, "1.10.0", dependencies=(("gamma", "~2.0.0"), ("beta", "^1.0.0")))), with_second
    publisher.release("the same release again", "AlreadyPublished", second)
    publisher.release("other content for a version", "AlreadyPublished", release(manifest(package={**ELISA, "license": "MIT"})))
    assert publisher.release("an older version", "Ok", third)["version"] == 3
    # Development dependencies stay in the manifest; the signed list omits them.
    tested = package("1.11.0", **{"dev-dependencies": {"beta": {"registry": "primary", "version": "^1.0.0"}, "near": {"path": "../near"}}})
    assert target(tested, "1.11.0")[0] in publisher.release("a release with development dependencies", "Ok", tested)["targets"]


def check_refusals(publisher: Publisher) -> None:
    publisher.start()
    publisher.release("a file that is no archive", "MalformedArchive", b"#!/bin/sh\n")
    publisher.release("an archive without a manifest", "MalformedArchive", ustar({"src/lib.elisa": b""}))
    publisher.release("no compiler requirement", "MissingCompilerRequirement", release(manifest()))
    publisher.release("a dependency that is a folder", "NotPublishable", package(dependencies={"near": {"path": "../near"}}))
    beta = {"beta": {"registry": "primary", "version": "^1.0.0"}}
    publisher.release("a package that is both kinds of dependency", "NotPublishable", package(dependencies=beta, **{"dev-dependencies": beta}))
    publisher.release("damaged development dependencies", "NotPublishable", package(**{"dev-dependencies": {"beta": "^1.0.0"}}))
    publisher.release("a prerelease", "Refused", package("1.0.0-rc.1"))
    publisher.release("a release", "Ok", package())
    publisher.release("another package", "OtherPackage", release(manifest(package={**ELISA, "name": "beta"})))


def check_statuses(publisher: Publisher) -> None:
    first, second = package(), package("1.1.0")
    publisher.start(listing(7, target(first, "1.0.0"), target(second, "1.1.0")))
    for number, status in enumerate(("yanked", "published", "revoked"), 8):
        expected = listing(number, target(first, "1.0.0", status), target(second, "1.1.0"))
        assert publisher.status(f"a release made {status}", "Ok", "1.0.0", status) == expected, status
    publisher.status("a revoked release made available", "AlreadyRevoked", "1.0.0", "published")
    publisher.status("a revoked release yanked", "AlreadyRevoked", "1.0.0", "yanked")
    publisher.status("a version that does not exist", "UnknownVersion", "2.0.0", "yanked")
    publisher.release("a revoked version again", "AlreadyPublished", first)
    publisher.start(listing(1, target(first, "1.0.1")) | {"targets": {"elsewhere": {}}})
    publisher.status("a list that is malformed", "OtherPackage", "1.0.1", "yanked")


def check_times(publisher: Publisher) -> None:
    moments = [0, 86399, 86400, 951782399, 951782400, 4107542399, 4107542400, 253402300799] + [NOW + step * 2_000_003 for step in range(400)]
    result = subprocess.run([str(publisher.probe), "time", *map(str, moments)], capture_output=True, text=True, timeout=60, check=True)
    expected = [datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for moment in moments]
    assert result.stdout.splitlines() == expected, next(pair for pair in zip(result.stdout.splitlines(), expected) if pair[0] != pair[1])


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-publication-") as raw:
        work = Path(raw).resolve()
        publisher = Publisher(compile_probe(work, PROBE), work)
        for check in (check_releases, check_refusals, check_statuses, check_times):
            check(publisher)
    print("TUF publication regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
