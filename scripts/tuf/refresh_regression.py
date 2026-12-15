#!/usr/bin/env python3
"""Refresh whole registries, and check the order of files and what is refused."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from fixtures import CODES, NOW, ROOT, Signer, compile_probe, described, root_for, signed


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/refresh.elisa"}"

def read(folder: cstr, name: darray[u8]) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    path: darray[u8] = ByteText::with_bytes(ByteText::with_text(ByteText::with_text([], folder), "/"), name)
    read_file: bool = Platform::read_bounded_file(path, 4194304.usize(), &content)
    content if read_file else []

def named(folder: cstr, name: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    read(folder, ByteText::with_text([], name))

# `SOURCE TRUSTED PACKAGE` prints each wanted file and exits with the last code.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        source: cstr = arguments[1].cast[cstr]
        before: cstr = arguments[2].cast[cstr]
        trusted: TufRefresh::Files = TufRefresh::Files{{root: named(before, "root.json"), timestamp: named(before, "timestamp.json"), snapshot: named(before, "snapshot.json"), targets: [], package: []}}
        refresh: mutable TufRefresh::Refresh = TufRefresh::begin(trusted, ByteText::with_text([], "main"), ByteText::with_text([], arguments[3].cast[cstr]), {NOW}.u64())
        while refresh.step != TufRefresh::Step.Finished |refresh, source|:
            name: darray[u8] = TufRefresh::wanted(refresh)
            CliOutput::write_bytes(1, ByteText::with_text(name.clone(), "\\n"))
            content: darray[u8] = read(source, name)
            code: Tuf::ValidationCode = TufRefresh::absent(&refresh) if content.count == 0.usize() else TufRefresh::accept(&refresh, content)
            return code.i64() if code != Tuf::ValidationCode.WellFormed
        0
'''


class Registry:
    """A registry in memory. `publish` signs it and writes versioned files."""

    def __init__(self, work: Path) -> None:
        self.work = work
        self.signers = {name: [Signer(work, name)] for name in ("root", "timestamp", "snapshot", "targets", "alpha")}
        self.versions = {"root": 1, "timestamp": 1, "snapshot": 1, "targets": 1, "alpha": 1}
        self.releases = ["1.0.0"]
        self.extra: dict[str, dict[str, object]] = {}

    def copy(self) -> "Registry":
        return copy.deepcopy(self)

    def root(self) -> dict[str, object]:
        roles = ("root", "timestamp", "snapshot", "targets")
        content = root_for([signer for role in roles for signer in self.signers[role]], 1, self.versions["root"])
        for role in roles:
            content["roles"][role]["keyids"] = [signer.identifier for signer in self.signers[role]]
        return {**content, **self.extra.get("root", {})}

    def write(self, folder: Path, name: str, role: str, content: dict[str, object]) -> Path:
        path = folder / name
        content = {**content, **self.extra.get(role, {})}
        path.write_text(json.dumps({"signed": content, "signatures": [signer.sign(content) for signer in self.signers[role]]}), encoding="utf-8")
        return path

    def publish(self, name: str, earlier_roots: tuple[tuple[dict[str, object], list[Signer]], ...] = ()) -> Path:
        folder = self.work / name
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for content, signers in earlier_roots:
            (folder / f"{content['version']}.root.json").write_text(json.dumps({"signed": content, "signatures": [signer.sign(content) for signer in signers]}), encoding="utf-8")
        version = self.versions
        targets = {}
        for release in self.releases:
            digest = "ab" * 32
            details = {"schema-version": 1, "registry": "main", "package": "alpha", "version": release, "dependencies": [], "elisa": ">=0.1.0", "archive-format": "ustar-v1", "status": "published"}
            targets[f"packages/alpha/{release}/{digest}.tar"] = {"length": 10, "hashes": {"sha256": digest}, "custom": {"elisapkg": details}}
        alpha = self.write(folder, f"{version['alpha']}.package-alpha.json", "alpha", signed("targets", version["alpha"], targets=targets))
        role = {"name": "package-alpha", "keyids": [signer.identifier for signer in self.signers["alpha"]], "threshold": 1, "terminating": True, "paths": ["packages/alpha/*/*.tar"]}
        delegations = {"keys": {signer.identifier: signer.key for signer in self.signers["alpha"]}, "roles": [role]}
        listed = self.write(folder, f"{version['targets']}.targets.json", "targets", signed("targets", version["targets"], targets={}, delegations=delegations))
        meta = {"targets.json": described(listed, version["targets"]), "package-alpha.json": described(alpha, version["alpha"])}
        snapshot = self.write(folder, f"{version['snapshot']}.snapshot.json", "snapshot", signed("snapshot", version["snapshot"], meta=meta))
        self.write(folder, "timestamp.json", "timestamp", signed("timestamp", version["timestamp"], meta={"snapshot.json": described(snapshot, version["snapshot"])}))
        return folder

    def trust(self, name: str, root_only: bool = False) -> Path:
        """What a client holds after refreshing from this registry."""
        source = self.publish(f"{name}-source")
        folder = self.work / name
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        self.write(folder, "root.json", "root", self.root())
        if not root_only:
            shutil.copy(source / "timestamp.json", folder / "timestamp.json")
            shutil.copy(source / f"{self.versions['snapshot']}.snapshot.json", folder / "snapshot.json")
        return folder


class Refreshes:
    def __init__(self, probe: Path) -> None:
        self.probe = probe

    def expect(self, description: str, expected: str, source: Path, trusted: Path, files: list[str] | None = None, package: str = "alpha") -> None:
        result = subprocess.run([str(self.probe), str(source), str(trusted), package], capture_output=True, text=True, timeout=60, check=False)
        names = {index: name for name, index in CODES.items()}
        assert result.returncode == CODES[expected], f"{description}: expected {expected}, got {names.get(result.returncode, result.returncode)} after {result.stdout.split()}"
        assert files is None or result.stdout.split() == files, f"{description}: {result.stdout.split()}"


def check_order(refreshes: Refreshes, registry: Registry) -> None:
    first = registry.trust("first", root_only=True)
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    source = registry.publish("source")
    chain = ["2.root.json", "timestamp.json", "7.snapshot.json", "5.targets.json"]
    refreshes.expect("a first refresh", "WellFormed", source, first, [*chain, "3.package-alpha.json"])
    refreshes.expect("the list of packages only", "WellFormed", source, first, chain, package="")
    refreshes.expect("a package that does not exist", "UnknownPackage", source, first, chain, package="beta")
    refreshes.expect("the same registry again", "WellFormed", source, registry.trust("again"))
    for name in ("timestamp.json", "7.snapshot.json", "5.targets.json", "3.package-alpha.json"):
        source = registry.publish("source")
        (source / name).unlink()
        refreshes.expect(f"without {name}", "MissingMetadata", source, first)
        (source / name).write_text("<html>not found</html>", encoding="utf-8")
        refreshes.expect(f"a web page for {name}", "MalformedJson" if name == "timestamp.json" else "WrongReference", source, first)


def check_rollback(refreshes: Refreshes, registry: Registry) -> None:
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    trusted = registry.trust("trusted")

    def expect(description: str, expected: str, releases: list[str] | None = None, **versions: int) -> None:
        later = registry.copy()
        later.versions.update(versions)
        later.releases = releases or later.releases
        refreshes.expect(description, expected, later.publish("source"), trusted)

    expect("a newer registry", "WellFormed", ["1.0.0", "1.1.0"], timestamp=10, snapshot=8, targets=5, alpha=4)
    expect("an older timestamp", "RolledBackMetadata", timestamp=8)
    expect("an older snapshot", "RolledBackReference", timestamp=10, snapshot=6)
    expect("an older package", "RolledBackReference", timestamp=10, snapshot=8, alpha=2)
    expect("older targets", "RolledBackReference", timestamp=10, snapshot=8, targets=4)
    expect("another timestamp with the same version", "ConflictingMetadata", snapshot=8)
    expect("another snapshot with the same version", "ConflictingMetadata", ["1.0.0", "1.1.0"], timestamp=10, alpha=4)


def check_roots(refreshes: Refreshes, registry: Registry) -> None:
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    trusted = registry.trust("trusted")
    second, third = registry.copy(), registry.copy()
    second.versions["root"], third.versions["root"] = 2, 3
    # The second root expired long ago; it still leads to the third.
    second.extra["root"] = {"expires": "2001-01-01T00:00:00Z"}
    roots = ((second.root(), registry.signers["root"]), (third.root(), registry.signers["root"]))
    refreshes.expect("two newer roots", "WellFormed", third.publish("source", roots), trusted, ["2.root.json", "3.root.json", "4.root.json", "timestamp.json", "7.snapshot.json", "5.targets.json", "3.package-alpha.json"])
    refreshes.expect("a newest root that has expired", "ExpiredMetadata", second.publish("source", roots[:1]), trusted)
    stranger = [Signer(registry.work, "stranger")]
    refreshes.expect("a root by a stranger", "ThresholdInsufficient", third.publish("source", ((second.root(), stranger),)), trusted)

    def rotated(**signers: list[Signer]) -> tuple[Registry, tuple[tuple[dict[str, object], list[Signer]], ...]]:
        later = registry.copy()
        later.versions.update(root=2, timestamp=1, snapshot=1, targets=5, alpha=3)
        later.signers.update(signers)
        return later, ((later.root(), registry.signers["root"]),)

    # A thief used up the version numbers; new keys let them start over.
    new_keys = [Signer(registry.work, "replacement")]
    for role in ("timestamp", "snapshot"):
        later, root = rotated(**{role: new_keys})
        refreshes.expect(f"lower versions after a new {role} key", "WellFormed", later.publish("source", root), trusted)
    later, root = rotated()
    refreshes.expect("lower versions after a root with the same keys", "RolledBackMetadata", later.publish("source", root), trusted)
    later, root = rotated(targets=new_keys)
    refreshes.expect("lower versions after a new targets key", "RolledBackMetadata", later.publish("source", root), trusted)
    later, root = rotated(timestamp=new_keys)
    later.signers["timestamp"] = registry.signers["timestamp"]
    refreshes.expect("a timestamp by a replaced key", "ThresholdInsufficient", later.publish("source", root), trusted)


def check_package(refreshes: Refreshes, registry: Registry) -> None:
    trusted = registry.trust("trusted")
    for description, role, changes, expected in (("expired targets", "targets", {"expires": "2026-12-15T12:00:00Z"}, "ExpiredMetadata"), ("a package listed directly", "targets", {"targets": {"packages/alpha/1.0.0/x.tar": {}}}, "MalformedMetadata"),
                                                 ("an expired package", "alpha", {"expires": "2026-12-15T12:00:00Z"}, "ExpiredMetadata"), ("a malformed release", "alpha", {"targets": {"packages/alpha/1.0.0/x.tar": {}}}, "MalformedRelease")):
        later = registry.copy()
        later.versions.update({name: 2 for name in ("timestamp", "snapshot", "targets", "alpha")})
        later.extra[role] = changes
        refreshes.expect(description, expected, later.publish("source"), trusted)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-refresh-") as raw:
        # OpenSSL inputs and the probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        refreshes = Refreshes(compile_probe(work, PROBE))
        for check in (check_order, check_rollback, check_roots, check_package):
            check(refreshes, Registry(work))
    print("TUF refresh regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
