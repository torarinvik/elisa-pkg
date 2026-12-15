#!/usr/bin/env python3
"""Check that each TUF file vouches for the exact next one, down to the targets."""

from __future__ import annotations

import calendar
import hashlib
from pathlib import Path
import tempfile

from fixtures import ROOT, Checks, Signer, compile_probe, root_for


# 2026-12-15T12:00:00Z; the fixtures expire a day later unless a case says so.
NOW = calendar.timegm((2026, 12, 15, 12, 0, 0))

PROBE = f'''include "{ROOT / "src/tuf/chain.elisa"}"

def read(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    read_file: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &content)
    content if read_file else []

# `timestamp FILE ROOT`, `snapshot FILE TIMESTAMP ROOT`, `targets FILE SNAPSHOT
# ROOT` and `successor PREVIOUS SNAPSHOT` exit with the check's code.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    arguments: cstr&& = argument_vector.cast[cstr&&]
    now: u64 = {NOW}.u64()
    file: darray[u8] = read(arguments[2].cast[cstr])
    parent: darray[u8] = read(arguments[3].cast[cstr])
    return TufChain::verify_timestamp(file, parent, now).i64() if Platform::c_string_equal(arguments[1].cast[cstr], "timestamp")
    return TufChain::verify_snapshot_successor(file, parent).i64() if Platform::c_string_equal(arguments[1].cast[cstr], "successor")
    return 90 if argument_count != 5
    root: darray[u8] = read(arguments[4].cast[cstr])
    return TufChain::verify_snapshot(file, parent, root, now).i64() if Platform::c_string_equal(arguments[1].cast[cstr], "snapshot")
    TufChain::verify_targets(file, parent, root, now).i64()
'''


def described(path: Path, version: int, **changes: object) -> dict[str, object]:
    content = path.read_bytes()
    entry = {"version": version, "length": len(content), "hashes": {"sha256": hashlib.sha256(content).hexdigest()}, **changes}
    return {name: value for name, value in entry.items() if value != "absent"}


def signed(role: str, version: int, **content: object) -> dict[str, object]:
    return {"_type": role, "spec_version": "1.0.31", "version": version, "expires": "2026-12-16T12:00:00Z", **content}


class Repository:
    """One valid chain whose roles each have a key of their own."""

    def __init__(self, checks: Checks, work: Path) -> None:
        self.checks = checks
        self.signers = {name: Signer(work, name) for name in ("root", "timestamp", "snapshot", "targets")}
        self.root_content = root_for(list(self.signers.values()), 1)
        for name, signer in self.signers.items():
            self.root_content["roles"][name]["keyids"] = [signer.identifier]
        self.root = self.write("root", self.root_content)
        self.targets = self.write("targets", signed("targets", 5, targets={}))
        self.snapshot = self.write("snapshot", signed("snapshot", 4, meta={"targets.json": described(self.targets, 5)}))
        self.timestamp = self.write("timestamp", signed("timestamp", 3, meta={"snapshot.json": described(self.snapshot, 4)}))

    def write(self, role: str, content: object, name: str | None = None, signer: str | None = None) -> Path:
        return self.checks.write(f"{name or role}.json", content, [self.signers[signer or role]])


def check_timestamp(repository: Repository) -> None:
    good = signed("timestamp", 3, meta={"snapshot.json": described(repository.snapshot, 4)})

    def expect(description: str, expected: str, content: dict[str, object], signer: str = "timestamp", root: Path = repository.root) -> None:
        path = repository.write("timestamp", content, "case", signer)
        repository.checks.expect(description, repository.checks.run("timestamp", path, root), expected)

    expect("a good timestamp", "WellFormed", good)
    expect("signed by another role", "ThresholdInsufficient", good, "snapshot")
    expect("a snapshot in its place", "MalformedMetadata", {**good, "_type": "snapshot"})
    expect("expiring now", "ExpiredMetadata", {**good, "expires": "2026-12-15T12:00:00Z"})
    expect("expiring in a second", "WellFormed", {**good, "expires": "2026-12-15T12:00:01Z"})
    entry = good["meta"]["snapshot.json"]
    for description, meta in (("no snapshot", {}), ("another file", {"targets.json": entry}), ("a second file", {"snapshot.json": entry, "targets.json": entry}),
                              ("no version", {"snapshot.json": {name: value for name, value in entry.items() if name != "version"}}), ("text for a file", {"snapshot.json": "4"}), ("a list", [entry])):
        expect(description, "MalformedMetadata", {**good, "meta": meta})
    old_root = repository.write("root", {**repository.root_content, "expires": "2026-12-15T12:00:00Z"}, "old-root")
    expect("an expired root", "ExpiredMetadata", good, root=old_root)


def check_described(repository: Repository, role: str, parent_role: str) -> None:
    """The snapshot against its timestamp, or the targets against their snapshot."""
    version = {"snapshot": 4, "targets": 5}[role]
    good = signed(role, version, **({"meta": {"targets.json": described(repository.targets, 5)}} if role == "snapshot" else {"targets": {}}))

    def expect(description: str, expected: str, content: dict[str, object] = good, signer: str | None = None, **changes: object) -> None:
        path = repository.write(role, content, "case", signer)
        meta = {f"{role}.json": described(path, version, **changes)}
        parent = repository.write(parent_role, signed(parent_role, 1, meta=meta), "parent")
        repository.checks.expect(f"{role}: {description}", repository.checks.run(role, path, parent, repository.root), expected)

    expect("a good file", "WellFormed")
    expect("signed by another role", "ThresholdInsufficient", signer=parent_role)
    expect("another type", "MalformedMetadata", {**good, "_type": parent_role})
    expect("expired", "ExpiredMetadata", {**good, "expires": "2026-12-15T12:00:00Z"})
    expect("an older version than described", "WrongReference", {**good, "version": version - 1})
    expect("a newer version than described", "WrongReference", {**good, "version": version + 1})
    expect("another length", "WrongReference", length=1)
    expect("no length", "WrongReference", length="absent")
    expect("another digest", "WrongReference", hashes={"sha256": "0" * 64})
    expect("no digest", "WrongReference", hashes="absent")
    expect("another digest algorithm", "WrongReference", hashes={"sha512": "0" * 128})
    # Bytes nobody vouched for are refused before they are read.
    garbage = repository.checks.work / "garbage.json"
    garbage.write_bytes(b"{" * 100)
    parent = getattr(repository, parent_role)
    repository.checks.expect(f"{role}: unknown bytes", repository.checks.run(role, garbage, parent, repository.root), "WrongReference")


def check_snapshot_contents(repository: Repository) -> None:
    entry = described(repository.targets, 5)
    for description, meta, expected in (("a package beside the targets", {"targets.json": entry, "package-a.json": entry}, "WellFormed"), ("no targets", {"package-a.json": entry}, "MalformedMetadata"),
                                        ("a package without a version", {"targets.json": entry, "package-a.json": {}}, "MalformedMetadata"), ("text for a package", {"targets.json": entry, "package-a.json": "5"}, "MalformedMetadata")):
        path = repository.write("snapshot", signed("snapshot", 4, meta=meta), "case")
        parent = repository.write("timestamp", signed("timestamp", 1, meta={"snapshot.json": described(path, 4)}), "parent")
        repository.checks.expect(f"snapshot with {description}", repository.checks.run("snapshot", path, parent, repository.root), expected)


def check_successors(repository: Repository) -> None:
    def snapshot(name: str, versions: list[tuple[str, int]]) -> Path:
        return repository.write("snapshot", signed("snapshot", 4, meta={f"{file}.json": {"version": version} for file, version in versions}), name)

    before = [("targets", 5), ("package-a", 2), ("package-b", 7)]
    previous = snapshot("previous", before)
    for description, versions, expected in (
            ("the same versions", before, "WellFormed"), ("another order", before[::-1], "WellFormed"),
            ("newer versions and a new package", [("package-0", 1), ("targets", 6), ("package-a", 2), ("package-b", 8)], "WellFormed"),
            ("an older package", [("targets", 6), ("package-a", 1), ("package-b", 7)], "RolledBackReference"),
            ("an older targets file", [("targets", 4), *before[1:]], "RolledBackReference"),
            ("a package that disappeared", before[:2], "RolledBackReference"), ("nothing left", [], "RolledBackReference")):
        repository.checks.expect(f"snapshot with {description}", repository.checks.run("successor", previous, snapshot("next", versions)), expected)
    # The profile's largest registry, listed in the opposite order.
    largest = [(f"package-{number}", number + 1) for number in range(4096)]
    repository.checks.expect("the largest snapshot", repository.checks.run("successor", snapshot("previous", largest), snapshot("next", largest[::-1])), "WellFormed")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-chain-") as raw:
        # OpenSSL inputs and the probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        repository = Repository(Checks(compile_probe(work, PROBE), work), work)
        check_timestamp(repository)
        check_described(repository, "snapshot", "timestamp")
        check_described(repository, "targets", "snapshot")
        check_snapshot_contents(repository)
        check_successors(repository)
    print("TUF chain regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
