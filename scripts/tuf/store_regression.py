#!/usr/bin/env python3
"""Refresh registries from a folder, and check what is kept between refreshes."""

from __future__ import annotations

import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from fixtures import CODES, ROOT, Signer, compile_probe
from registry_fixture import Registry


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/registry/tuf/client.elisa"}"

def printed(number: u8) -> void can[Global.Read, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global.Read:
        CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_decimal([], number.u64()), " "))

# `enroll REGISTRY ROOT` prints a store code. `refresh REGISTRY PACKAGE FOLDER`
# prints the outcome's three codes, its file, and the size of the package file.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        registry: darray[u8] = ByteText::with_text([], arguments[2].cast[cstr])
        if argument_count == 4:
            root: mutable darray[u8] = []
            return 1 if not Platform::read_bounded_file(ByteText::with_text([], arguments[3].cast[cstr]), 1048576.usize(), &root)
            printed(TufStore::enroll(registry, root).u8())
        else:
            roots: darray[Solver::Constraint] = [Solver::Constraint{{package: ByteText::with_text([], arguments[3].cast[cstr]), requirement: ByteText::with_text([], ">=0.1.0")}}]
            collection: mutable TufClient::Collection = TufClient::empty_collection()
            outcome: TufClient::Outcome = TufClient::collect(registry, TufLocation::folder(ByteText::with_text([], arguments[4].cast[cstr])), TufClient::Origin.Registry, roots, &collection)
            printed(outcome.code.u8())
            printed(outcome.store.u8())
            printed(outcome.refusal.u8())
            CliOutput::write_bytes(1, ByteText::with_text(outcome.file.clone(), " "))
            CliOutput::write_bytes(1, ByteText::with_decimal([], (collection.packages[0].metadata.count if collection.packages.count > 0.usize() else 0.usize()).u64()))
        0
'''


def members(path: str, declaration: str) -> list[str]:
    """The names in an enum, in order, without its comments."""
    body = (ROOT / path).read_text(encoding="utf-8").split(f"const enum {declaration} of u8:\n")[1].split("\n\n")[0]
    return re.findall(r"^\s+(\w+)$", body, re.MULTILINE)


STORE = members("src/registry/tuf/store.elisa", "Code")
CLIENT = members("src/registry/tuf/client.elisa", "Code")
REFUSALS = {index: name for name, index in CODES.items()}


class Client:
    """One user's saved trust state."""

    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.folder = probe, work / "trust"
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(mode=0o700)

    def run(self, *arguments: object) -> list[str]:
        environment = {**os.environ, "ELISAPKG_TRUST_STATE": str(self.folder / "state")}
        result = subprocess.run([str(self.probe), *map(str, arguments)], env=environment, text=True, capture_output=True, timeout=60, check=False)
        assert result.returncode == 0, f"{arguments}: exit {result.returncode}: {result.stderr}"
        return result.stdout.split(" ")

    def enroll(self, description: str, expected: str, root: Path, registry: str = "main") -> None:
        actual = STORE[int(self.run("enroll", registry, root)[0])]
        assert actual == expected, f"{description}: expected {expected}, got {actual}"

    def refresh(self, description: str, expected: str, source: Path, file: str = "", registry: str = "main") -> None:
        code, store, refusal, at, size = self.run("refresh", registry, "alpha", source)
        outcome = {"Ok": "Ok", "StoreFailed": STORE[int(store)], "Refused": REFUSALS[int(refusal)], "SourceUnavailable": "SourceUnavailable"}[CLIENT[int(code)]]
        assert outcome == expected, f"{description}: expected {expected}, got {outcome} at {at}"
        assert not file or at == file, f"{description}: stopped at {at}"
        assert (int(size) > 0) == (expected == "Ok"), f"{description}: {size} bytes of package metadata"

    def saved(self, kind: str) -> list[Path]:
        return sorted(self.folder.glob(f"state.tuf-*.{kind}"))

    def contents(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in self.folder.iterdir() if path.suffix != ".lock"}


def new_registry(work: Path) -> Registry:
    """A registry whose files stay valid, because the store uses the real time."""
    registry = Registry(work)
    registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in registry.signers}
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    return registry


def first_root(registry: Registry) -> Path:
    return registry.trust("enrolled", root_only=True) / "root.json"


def check_enrolling(client: Client, registry: Registry) -> None:
    source, root = registry.publish("source"), first_root(registry)
    client.refresh("a registry without a root", "NotEnrolled", source)
    client.enroll("a file that is not a root", "RefusedRoot", source / "timestamp.json")
    client.enroll("an invalid registry name", "InvalidRegistry", root, "Main Registry")
    client.enroll("the first root", "Ok", root)
    client.enroll("a second first root", "AlreadyEnrolled", root)
    client.refresh("the enrolled registry", "Ok", source)
    client.refresh("another registry", "NotEnrolled", source, registry="other")


def check_saving(client: Client, registry: Registry) -> None:
    client.enroll("the root", "Ok", first_root(registry))
    client.refresh("the first refresh", "Ok", registry.publish("source"))
    before = client.contents()
    assert len(client.saved("timestamp")) == len(client.saved("snapshot")) == 1
    older, later = registry.copy(), registry.copy()
    older.versions["timestamp"] = 8
    client.refresh("an older timestamp", "RolledBackMetadata", older.publish("source"), "timestamp.json")
    later.versions.update(timestamp=10, snapshot=8, alpha=4)
    source = later.publish("source")
    (source / "4.package-alpha.json").unlink()
    client.refresh("a newer registry without its package", "MissingMetadata", source, "4.package-alpha.json")
    assert client.contents() == before, "a refused refresh changed the saved files"
    client.refresh("the newer registry", "Ok", later.publish("source"))
    client.refresh("the earlier registry again", "RolledBackMetadata", registry.publish("source"), "timestamp.json")


def check_roots(client: Client, registry: Registry) -> None:
    """A root is kept at once, and a stop right after it must not block anyone."""
    client.enroll("the root", "Ok", first_root(registry))
    client.refresh("the first refresh", "Ok", registry.publish("source"))
    later = registry.copy()
    later.versions.update(root=2, timestamp=1, snapshot=1)
    later.signers["timestamp"] = [Signer(registry.work, "replacement")]
    roots = ((later.root(), registry.signers["root"]),)
    source = later.publish("source", roots)
    (source / "timestamp.json").unlink()
    client.refresh("a newer root and nothing else", "MissingMetadata", source, "timestamp.json")
    assert b'"version": 2' in client.saved("root")[0].read_bytes(), "the newer root was not kept"
    # The client now starts from the second root and no longer sees the change.
    client.refresh("lower versions after the stop", "Ok", later.publish("source", roots))
    client.refresh("files by the replaced key", "ThresholdInsufficient", registry.publish("source"), "timestamp.json")


def check_damage(client: Client, registry: Registry) -> None:
    source = registry.publish("source")
    client.enroll("the root", "Ok", first_root(registry))
    client.refresh("the first refresh", "Ok", source)
    for kind in ("root", "timestamp", "snapshot", "clock"):
        path = client.saved(kind)[0]
        content = path.read_bytes()
        for description, damaged in (("cut short", content[: len(content) // 2]), ("empty", b"")):
            path.write_bytes(damaged)
            client.refresh(f"a {kind} that is {description}", "Malformed", source)
        path.write_bytes(content)
    client.refresh("the repaired files", "Ok", source)
    owner = hashlib.sha256(b"main").hexdigest()
    for description, seconds, expected in (("a clock set back", int(time.time()) + 86400, "ClockRollback"), ("a clock that moved on", int(time.time()) - 86400, "Ok")):
        client.saved("clock")[0].write_text(f"clock:{seconds}\nstate-sha256:{owner}\n", encoding="ascii")
        client.refresh(description, expected, source)
    (source / "timestamp.json").unlink()
    (source / "timestamp.json").mkdir()
    client.refresh("a folder in place of a file", "SourceUnavailable", source, "timestamp.json")


def check_lock(client: Client, registry: Registry) -> None:
    source = registry.publish("source")
    client.enroll("the root", "Ok", first_root(registry))
    client.refresh("the first refresh", "Ok", source)
    with client.saved("lock")[0].open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        client.refresh("a registry that another command refreshes", "Unavailable", source)
    client.refresh("the registry after that command", "Ok", source)
    client.folder.chmod(0o500)
    client.refresh("a folder that cannot be written", "Unavailable", source)
    client.folder.chmod(0o700)


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-store-", dir=ROOT / "build") as raw:
        work = Path(raw).resolve()
        probe = compile_probe(work, PROBE)
        for check in (check_enrolling, check_saving, check_roots, check_damage, check_lock):
            check(Client(probe, work), new_registry(work))
    print("TUF store regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
