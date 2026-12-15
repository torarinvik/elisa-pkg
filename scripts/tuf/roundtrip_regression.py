#!/usr/bin/env python3
"""Publish packages to a signed registry in a folder, and get them back.

Other tests give each side of elisapkg files made by hand. Here what its
publishing side makes is what its client reads, starting from `elisapkg package`.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from archive_fixture import manifest, release
from fixtures import OPENSSL, ROOT, compile_probe
from registry_fixture import Registry


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/registry/tuf_resolution.elisa"}"
include "{ROOT / "src/tuf/archives.elisa"}"
include "{ROOT / "src/tuf/publication.elisa"}"
include "{ROOT / "src/tuf/signing.elisa"}"

def content(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    loaded: mutable darray[u8] = []
    read: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &loaded)
    loaded if read else []

# `enroll ROOT` trusts a root. `add LIST ARCHIVE` and `yank LIST PACKAGE VERSION`
# print the bytes to sign. `sign SIGNED PACKAGE TARGETS SIGNATURE` prints the
# signed list. `get FOLDER PACKAGE REQUIREMENT` prints each release it checked.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        mode: darray[u8] = ByteText::with_text([], arguments[1].cast[cstr])
        registry: darray[u8] = ByteText::with_text([], "main")
        expires: u64 = 4070908800.u64()
        result: mutable darray[u8] = []
        if ByteText::equal_text(mode, "enroll"):
            return TufStore::enroll(registry, content(arguments[2].cast[cstr])).i64()
        if ByteText::equal_text(mode, "add"):
            added: TufPublication::Code = TufPublication::with_release(content(arguments[2].cast[cstr]), registry, content(arguments[3].cast[cstr]), expires, &result)
            CliOutput::write_bytes(1, result)
            return added.i64()
        if ByteText::equal_text(mode, "yank"):
            yanked: TufPublication::Code = TufPublication::with_status(content(arguments[2].cast[cstr]), ByteText::with_text([], arguments[3].cast[cstr]), registry, ByteText::with_text([], arguments[4].cast[cstr]), TufCatalog::Status.Yanked, expires, &result)
            CliOutput::write_bytes(1, result)
            return yanked.i64()
        if ByteText::equal_text(mode, "sign"):
            signed: TufSigning::Code = TufSigning::with_package_signature(TufSigning::unsigned(content(arguments[2].cast[cstr])), ByteText::with_text([], arguments[3].cast[cstr]), content(arguments[4].cast[cstr]), content(arguments[5].cast[cstr]), &result)
            CliOutput::write_bytes(1, result)
            return signed.i64()
        folder: darray[u8] = ByteText::with_text([], arguments[2].cast[cstr])
        roots: mutable darray[Solver::Constraint] = []
        roots.push(Solver::Constraint{{package: ByteText::with_text([], arguments[3].cast[cstr]), requirement: ByteText::with_text([], arguments[4].cast[cstr])}})
        report: TufResolution::Report = TufResolution::resolve(registry, folder, roots, [])
        return 100 + report.registry.refusal.i64() if report.registry.code != TufClient::Code.Ok
        return 90 if report.solution != Solver::SolveCode.Solved
        for index in 0..<report.releases.count |report, folder|:
            chosen: TufResolution::Release = report.releases[index]
            archive: mutable darray[u8] = []
            checked: TufArchives::Code = TufArchives::read(folder, chosen.package, chosen.version, chosen.dependencies, chosen.archive, &archive)
            return 80 + checked.i64() if checked != TufArchives::Code.Ok
            digest: mutable darray[u8] = []
            return 70 if not Integrity::sha256_hex(archive, &digest)
            named: darray[u8] = ByteText::with_bytes(ByteText::with_text(chosen.package.clone(), " "), chosen.version)
            CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_bytes(ByteText::with_text(named, " "), digest), "\\n"))
        0
'''

WRONG_CONTENT = 83


def digest_of(archive: bytes) -> str:
    return hashlib.sha256(archive).hexdigest()


def packaged(work: Path, name: str) -> bytes:
    """The archive that `elisapkg package` makes of a new library."""
    elisapkg = str(ROOT / "build/elisapkg")
    for folder, arguments in ((work, ["init", "--lib", name]), (work / name, ["resolve"]), (work / name, ["package"])):
        result = subprocess.run([elisapkg, *arguments], cwd=folder, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 0, f"elisapkg {arguments[0]}: {result.stderr}"
    return (work / name / ".elisapkg/package.tar").read_bytes()


class World:
    """One registry, its publisher, and one user who has enrolled its root."""

    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.work = probe, work
        self.archives: dict[str, bytes] = {}
        self.trust = work / "trust"
        self.trust.mkdir(mode=0o700)
        self.registry = Registry(work)
        self.registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in ("root", "timestamp", "snapshot", "targets")}
        # The registry knows both packages before anything is published.
        self.registry.packages = {"alpha": {}, "beta": {}}
        self.registry.versions["beta"] = 1
        self.folder = self.registry.publish("registry")
        root = self.registry.trust("enrolled", root_only=True) / "root.json"
        assert self.run("enroll", root).returncode == 0, "could not enroll the root"

    def run(self, *arguments: object) -> subprocess.CompletedProcess[str]:
        environment = {**os.environ, "ELISAPKG_TRUST_STATE": str(self.trust / "state")}
        return subprocess.run([str(self.probe), *map(str, arguments)], env=environment, text=True, capture_output=True, timeout=120, check=False)

    def current(self, package: str) -> Path:
        path = self.work / f"{package}-list.json"
        path.write_bytes(self.registry.published.get(package, b""))
        return path

    def publish(self, package: str, *arguments: object) -> None:
        """Make a list, sign its exact bytes, and let the registry take it."""
        made = self.run(*arguments)
        assert made.returncode == 0, f"{arguments[0]} {package}: {made.returncode}"
        signed, signature = self.work / "to-sign", self.work / "signature"
        signed.write_text(made.stdout, encoding="utf-8")
        private = self.registry.signers["alpha"][0].private
        subprocess.run([OPENSSL, "pkeyutl", "-sign", "-rawin", "-inkey", str(private), "-in", str(signed), "-out", str(signature)], check=True, capture_output=True, timeout=10)
        result = self.run("sign", signed, package, self.folder / f"{self.registry.versions['targets']}.targets.json", signature)
        assert result.returncode == 0, f"signing {package}: {result.returncode}"
        self.registry.published[package] = result.stdout.encode()
        self.registry.versions[package] = json.loads(result.stdout)["signed"]["version"]
        for role in ("timestamp", "snapshot"):
            self.registry.versions[role] += 1
        self.registry.publish("registry")
        for path, archive in self.archives.items():
            (self.folder / path).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / path).write_bytes(archive)

    def release(self, package: str, version: str, archive: bytes) -> Path:
        source = self.work / "package.tar"
        source.write_bytes(archive)
        path = f"packages/{package}/{version}/{digest_of(archive)}.{digest_of(archive)}.tar"
        self.archives[path] = archive
        self.publish(package, "add", self.current(package), source)
        return self.folder / path

    def yank(self, package: str, version: str) -> None:
        self.publish(package, "yank", self.current(package), package, version)

    def expect(self, description: str, requirement: str, *releases: tuple[str, str, bytes]) -> None:
        result = self.run("get", self.folder, "alpha", requirement)
        expected = [f"{package} {version} {digest_of(archive)}" for package, version, archive in releases]
        assert (result.returncode, result.stdout.splitlines()) == (0, expected), f"{description}: exit {result.returncode}: {result.stdout}"


def alpha_release(version: str) -> bytes:
    return release(manifest(version, package={"elisa": ">=0.1.0 <1.0.0"}, dependencies={"beta": {"registry": "primary", "version": "^0.1.0"}}))


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-roundtrip-", dir=ROOT / "build") as raw:
        work = Path(raw).resolve()
        world = World(compile_probe(work, PROBE), work)
        beta, first, second = packaged(work, "beta"), alpha_release("1.0.0"), alpha_release("1.1.0")
        stored_beta = world.release("beta", "0.1.0", beta)
        world.release("alpha", "1.0.0", first)
        world.expect("a first release and its dependency", "^1.0.0", ("alpha", "1.0.0", first), ("beta", "0.1.0", beta))
        world.release("alpha", "1.1.0", second)
        world.expect("a newer release", "^1.0.0", ("alpha", "1.1.0", second), ("beta", "0.1.0", beta))
        world.expect("an exact older release", "1.0.0", ("alpha", "1.0.0", first), ("beta", "0.1.0", beta))
        world.yank("alpha", "1.1.0")
        world.expect("a yanked newer release", "^1.0.0", ("alpha", "1.0.0", first), ("beta", "0.1.0", beta))
        stored_beta.write_bytes(beta[:600] + bytes([beta[600] ^ 1]) + beta[601:])
        changed = world.run("get", world.folder, "alpha", "^1.0.0").returncode
        assert changed == WRONG_CONTENT, f"a changed archive: exit {changed}"
    print("TUF round trip regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
