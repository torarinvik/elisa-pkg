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
import shutil
import subprocess
import tempfile

from archive_fixture import manifest, release
from fixtures import OPENSSL, ROOT, compile_probe
from registry_fixture import Registry


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/registry/tuf/resolution.elisa"}"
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
        report: TufResolution::Report = TufResolution::resolve(registry, TufLocation::folder(folder), TufClient::Origin.Registry, roots, [])
        return 100 + report.registry.refusal.i64() if report.registry.code != TufClient::Code.Ok
        return 90 if report.solution != Solver::SolveCode.Solved
        for index in 0..<report.releases.count |report, folder|:
            chosen: TufResolution::Release = report.releases[index]
            archive: mutable darray[u8] = []
            checked: TufArchives::Code = TufArchives::read(TufLocation::folder(folder), chosen.package, chosen.version, chosen.dependencies, chosen.archive, &archive)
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


class User:
    """Someone at a terminal, who runs `elisapkg registry` beside the registry."""

    def __init__(self, world: World) -> None:
        self.world = world
        trust = world.work / "terminal"
        trust.mkdir(mode=0o700)
        self.environment = {"PATH": "/usr/bin:/bin", "HOME": str(trust), "ELISAPKG_TRUST_STATE": str(trust / "state")}

    def expect(self, description: str, status: int, text: str, *arguments: str) -> None:
        result = subprocess.run([str(ROOT / "build/elisapkg"), "registry", *arguments], cwd=self.world.work, env=self.environment, capture_output=True, text=True, timeout=120, check=False)
        shown, silent = (result.stdout, result.stderr) if status == 0 else (result.stderr, result.stdout)
        assert result.returncode == status and text in shown and silent == "", f"{description}: exit {result.returncode}: {result.stdout}{result.stderr}"


def check_commands(world: World) -> None:
    user, root = User(world), world.work / "enrolled/root.json"
    user.expect("a registry that is not trusted", 7, "elisapkg registry trust NAME ROOT", "check", "main", "registry")
    user.expect("a root file that is none", 5, "not a root file with enough valid signatures", "trust", "main", "registry/timestamp.json")
    user.expect("a root file", 0, f"trusted registry main by the root file sha256:{digest_of(root.read_bytes())}\n", "trust", "main", "enrolled/root.json")
    user.expect("a root file again", 7, "`main` is already trusted", "trust", "main", "enrolled/root.json")
    user.expect("a registry", 0, "registry main is valid\n", "check", "main", "registry")
    user.expect("a package and its dependency", 0, "registry main is valid; checked 3 releases of 2 packages\n", "check", "main", "registry", "alpha")
    user.expect("one release", 0, "checked 1 release of 1 package\n", "check", "main", str(world.folder), "beta")
    user.expect("a package that does not exist", 3, "no package named `gamma`", "check", "main", "registry", "gamma")
    shutil.copytree(world.folder, world.work / "older")
    world.yank("alpha", "1.0.0")
    user.expect("a newer registry", 0, "is valid", "check", "main", "registry")
    user.expect("an older copy", 5, "`timestamp.json` is older than what this registry showed before", "check", "main", "older")
    world.registry.extra["timestamp"] = {"expires": "2020-01-01T00:00:00Z"}
    world.registry.versions["timestamp"] += 1
    world.registry.publish("expired")
    user.expect("an expired registry", 5, "registry `main` is refused: `timestamp.json` has expired", "check", "main", "expired")
    stored = next((world.folder / "packages/beta/0.1.0").iterdir())
    content = stored.read_bytes()
    stored.write_bytes(content[:600] + bytes([content[600] ^ 1]) + content[601:])
    user.expect("a changed archive", 5, "the archive of beta 0.1.0 is not the one that the registry signed", "check", "main", "registry", "beta")
    stored.unlink()
    user.expect("a missing archive", 4, "the archive of beta 0.1.0 is missing", "check", "main", "registry", "beta")
    user.expect("a folder that is no registry", 5, "`timestamp.json` is missing", "check", "main", "enrolled")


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
        stored_beta.write_bytes(beta)
        check_commands(world)
    print("TUF round trip regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
