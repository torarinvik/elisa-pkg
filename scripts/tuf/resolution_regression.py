#!/usr/bin/env python3
"""Choose releases for a project from whole signed registries."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from fixtures import CODES, ROOT, compile_probe
from registry_fixture import Registry, digest_of, needs, target_path


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/registry/tuf/resolution.elisa"}"

def printed(line: darray[u8]&) -> void can[Global.Read, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global.Read:
        CliOutput::write_bytes(1, ByteText::with_text(line.clone(), "\\n"))

def joined(left: darray[u8]&, right: darray[u8]&) -> darray[u8] can[Memory.Allocate, Abort.Panic]:
    ByteText::with_bytes(ByteText::with_text(left.clone(), " "), right)

# `enroll ROOT` enrolls a root. `FOLDER [PACKAGE REQUIREMENT LOCKED]...` resolves
# and prints the outcome, the solution and one line for each release.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        registry: darray[u8] = ByteText::with_text([], "main")
        if argument_count == 3:
            root: mutable darray[u8] = []
            return 90 if not Platform::read_bounded_file(ByteText::with_text([], arguments[2].cast[cstr]), 1048576.usize(), &root)
            return TufStore::enroll(registry, root).i64()
        roots: mutable darray[Solver::Constraint] = []
        locked: mutable darray[Solver::Preference] = []
        while cursor + 2 < argument_count |roots, locked, arguments, cursor: i64 = 2|:
            name: darray[u8] = ByteText::with_text([], arguments[cursor].cast[cstr])
            version: mutable Model::Version = Model::Version{{major: 0, minor: 0, patch: 0, prerelease: false}}
            if SemVer::parse(ByteText::with_text([], arguments[cursor + 2].cast[cstr]), &version):
                locked.push(Solver::Preference{{package: name.clone(), version: version}})
            roots.push(Solver::Constraint{{package: name, requirement: ByteText::with_text([], arguments[cursor + 1].cast[cstr])}})
            cursor <- cursor + 3
        report: TufResolution::Report = TufResolution::resolve(registry, TufLocation::folder(ByteText::with_text([], arguments[1].cast[cstr])), TufClient::Origin.Registry, roots, locked)
        printed(joined(ByteText::with_decimal([], report.registry.refusal.u64()), report.registry.file))
        printed(joined(ByteText::with_decimal([], report.solution.u64()), report.conflict.package))
        for index in 0..<report.releases.count |report|:
            chosen: TufResolution::Release = report.releases[index]
            named: darray[u8] = joined(joined(chosen.package, chosen.version), ByteText::with_decimal([], chosen.metadata_version))
            kept: darray[u8] = ByteText::with_text([], "yanked" if chosen.yanked else "published")
            printed(joined(joined(joined(joined(named, kept), ByteText::with_decimal([], chosen.archive.length)), chosen.archive.digest), chosen.archive.path))
        0 if report.registry.code == TufClient::Code.Ok else 1
'''

SOLVED, UNSATISFIABLE = "0", "1"


class Projects:
    """Resolves projects against one registry that the client has enrolled."""

    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.trust = probe, work / "trust"
        shutil.rmtree(self.trust, ignore_errors=True)
        self.trust.mkdir(mode=0o700)
        self.registry = Registry(work)
        self.registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in self.registry.signers}
        assert self.run("enroll", self.registry.trust("enrolled", root_only=True) / "root.json").returncode == 0, "could not enroll the root"

    def run(self, *arguments: object, folder: Path | None = None) -> subprocess.CompletedProcess[str]:
        environment = {**os.environ, "ELISAPKG_TRUST_STATE": str(self.trust / "state")}
        return subprocess.run([str(self.probe), *map(str, arguments)], cwd=folder, env=environment, text=True, capture_output=True, timeout=120, check=False)

    def publish(self, packages: dict[str, dict[str, dict[str, object]]]) -> Path:
        """Publish these packages as the registry's next version."""
        for role in ("timestamp", "snapshot", "targets"):
            self.registry.versions[role] += 1
        # A package may lose all its releases, but a registry that no longer
        # lists it at all is refused as rolled back.
        self.registry.packages = {**{package: {} for package in self.registry.packages}, **packages}
        for package in self.registry.packages:
            self.registry.versions[package] = self.registry.versions["timestamp"]
        return self.registry.publish("source")

    def resolve(self, description: str, expected: list[str], packages: dict[str, dict[str, dict[str, object]]], *wanted: tuple[str, str, str]) -> None:
        """`expected` names each release as `PACKAGE VERSION`, or `... yanked`."""
        result = self.run(self.publish(packages), *(argument for want in wanted for argument in want))
        assert result.returncode == 0, f"{description}: {result.stdout.splitlines()[:1]} {result.stderr}"
        _, solution, *releases = result.stdout.splitlines()
        assert solution.split()[0] == SOLVED, f"{description}: {solution}"
        actual = []
        for release in releases:
            package, version, listed_by, status, *archive = release.split(" ")
            assert archive == ["2048", digest_of(package, version), target_path(package, version)], f"{description}: {release}"
            assert int(listed_by) == self.registry.versions[package], f"{description}: {release}"
            actual.append(f"{package} {version}" + (" yanked" if status == "yanked" else ""))
        assert actual == expected, f"{description}: expected {expected}, got {actual}"

    def unsolvable(self, description: str, conflict: str, packages: dict[str, dict[str, dict[str, object]]], *wanted: tuple[str, str, str]) -> None:
        result = self.run(self.publish(packages), *(argument for want in wanted for argument in want))
        assert (result.returncode, result.stdout.splitlines()[1:]) == (0, [f"{UNSATISFIABLE} {conflict}"]), f"{description}: exit {result.returncode}: {result.stdout}"

    def refused(self, description: str, code: str, file: str, source: Path, *wanted: tuple[str, str, str]) -> None:
        result = self.run(source, *(argument for want in wanted for argument in want))
        assert (result.returncode, result.stdout.splitlines()) == (1, [f"{CODES[code]} {file}", f"{UNSATISFIABLE} "]), f"{description}: exit {result.returncode}: {result.stdout}"


def check_graphs(projects: Projects) -> None:
    alpha = ("alpha", "^1.0.0", "")
    projects.resolve("nothing at all", [], {"alpha": {"1.0.0": {}}})
    projects.resolve("one package", ["alpha 1.2.0"], {"alpha": {"1.0.0": {}, "1.2.0": {}}, "unused": {"1.0.0": {}}}, alpha)
    chain = {"alpha": {"1.0.0": needs("beta", "^1.0.0")}, "beta": {"1.0.0": needs("gamma", "<2.0.0"), "2.0.0": {}}, "gamma": {"1.5.0": {}, "2.0.0": {}}}
    projects.resolve("a chain of dependencies", ["alpha 1.0.0", "beta 1.0.0", "gamma 1.5.0"], chain, alpha)
    projects.resolve("two requirements", ["alpha 1.0.0", "beta 1.0.0", "gamma 1.5.0"], chain, ("gamma", ">=1.0.0", ""), alpha)
    circle = {"alpha": {"1.0.0": {}, "1.1.0": needs("beta", "^1.0.0")}, "beta": {"1.0.0": needs("alpha", "^1.0.0")}}
    projects.resolve("a release that depends on itself", ["alpha 1.0.0"], circle, alpha)
    projects.resolve("a newest release whose dependency is gone", ["alpha 1.0.0"], {"alpha": {"1.0.0": {}, "1.1.0": needs("gone", "^1.0.0")}}, alpha)
    projects.unsolvable("two requirements that exclude each other", "gamma", chain, ("gamma", "^2.0.0", ""), alpha)
    projects.unsolvable("a package without releases", "alpha", {"alpha": {}}, alpha)


def check_locks(projects: Projects) -> None:
    releases = {"1.0.0": {}, "1.1.0": {"status": "yanked"}, "1.2.0": {}}
    projects.resolve("a locked release", ["alpha 1.0.0"], {"alpha": releases}, ("alpha", "^1.0.0", "1.0.0"))
    projects.resolve("a locked yanked release", ["alpha 1.1.0 yanked"], {"alpha": releases}, ("alpha", "^1.0.0", "1.1.0"))
    projects.resolve("a locked release that was revoked", ["alpha 1.2.0"], {"alpha": {**releases, "1.0.0": {"status": "revoked"}}}, ("alpha", "^1.0.0", "1.0.0"))


def check_refusals(projects: Projects) -> None:
    packages = {"alpha": {"1.0.0": needs("beta", "^1.0.0")}, "beta": {"1.0.0": {}}}
    alpha = ("alpha", "^1.0.0", "")
    source = projects.publish(packages)
    projects.refused("a package that does not exist", "UnknownPackage", "missing", source, ("missing", "^1.0.0", ""))
    file = source / f"{projects.registry.versions['beta']}.package-beta.json"
    content = file.read_bytes()
    file.write_bytes(content.replace(b"1.0.0", b"1.0.1"))
    projects.refused("a changed dependency", "WrongReference", file.name, source, alpha)
    file.unlink()
    projects.refused("a dependency without its file", "MissingMetadata", file.name, source, alpha)
    projects.resolve("the whole registry", ["alpha 1.0.0", "beta 1.0.0"], packages, alpha)


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-resolution-", dir=ROOT / "build") as raw:
        work = Path(raw).resolve()
        probe = compile_probe(work, PROBE)
        for check in (check_graphs, check_locks, check_refusals):
            check(Projects(probe, work))
    print("TUF resolution regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
