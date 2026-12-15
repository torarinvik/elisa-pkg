#!/usr/bin/env python3
"""Resolve packages from signed release files, with yanked and revoked releases."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from fixtures import ROOT, compile_probe, signed


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/catalog.elisa"}"
include "{ROOT / "src/tuf/releases.elisa"}"

def printed(number: u64) -> void can[Global.Read, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global.Read:
        CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_decimal([], number), " "))

# The releases in FILE, or nothing when they are not well formed.
def releases(path: cstr, package: darray[u8]&, registry: darray[u8]&) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    loaded: bool = Platform::read_bounded_file(ByteText::with_text([], path), 1048576.usize(), &content)
    content if loaded and TufReleases::problem(content, package, registry) == Tuf::ValidationCode.WellFormed else []

# `ALPHA BETA REQUIREMENT LOCKED` resolves `alpha` and prints each chosen
# version. `ALPHA VERSION` prints that version's status, length and path.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        registry: darray[u8] = ByteText::with_text([], "main")
        alpha: darray[u8] = ByteText::with_text([], "alpha")
        metadata: darray[u8] = releases(arguments[1].cast[cstr], alpha, registry)
        return 90 if metadata.count == 0.usize()
        if argument_count == 3:
            version: darray[u8] = ByteText::with_text([], arguments[2].cast[cstr])
            printed(TufCatalog::status(metadata, version, registry).u64())
            if TufCatalog::archive(metadata, version, registry) is archive:
                printed(archive.length)
                CliOutput::write_bytes(1, ByteText::with_bytes(ByteText::with_text(archive.digest, " "), archive.path))
            return 0
        beta: darray[u8] = ByteText::with_text([], "beta")
        dependency: darray[u8] = releases(arguments[2].cast[cstr], beta, registry)
        return 91 if dependency.count == 0.usize()
        candidates: mutable darray[Solver::Candidate] = TufCatalog::candidates(metadata, alpha, registry)
        others: darray[Solver::Candidate] = TufCatalog::candidates(dependency, beta, registry)
        for index in 0..<others.count |candidates, others|:
            candidates.push(others[index])
        return 92 if candidates.count == 0.usize()
        roots: darray[Solver::Constraint] = [Solver::Constraint{{package: ByteText::with_text([], "alpha"), requirement: ByteText::with_text([], arguments[3].cast[cstr])}}]
        locked: mutable Model::Version = Model::Version{{major: 0, minor: 0, patch: 0, prerelease: false}}
        has_lock: bool = SemVer::parse(ByteText::with_text([], arguments[4].cast[cstr]), &locked)
        preferences: mutable darray[Solver::Preference] = []
        if has_lock:
            preferences.push(Solver::Preference{{package: ByteText::with_text([], "alpha"), version: locked}})
        selected: mutable darray[usize] = []
        code: Solver::SolveCode = Solver::solve_with_preferences(candidates, roots, preferences, &selected)
        return 92 if code == Solver::SolveCode.Unsatisfiable
        return 93 if code != Solver::SolveCode.Solved
        for index in 0..<selected.count |selected, candidates|:
            printed(candidates[selected[index]].version.major)
            printed(candidates[selected[index]].version.minor)
            printed(candidates[selected[index]].version.patch)
        0
'''

STATUS = ("Unlisted", "Published", "Yanked", "Revoked", "NeedsAnotherRegistry")


def digest_of(package: str, version: str) -> str:
    return hashlib.sha256(f"{package} {version}".encode()).hexdigest()


def target_path(package: str, version: str) -> str:
    return f"packages/{package}/{version}/{digest_of(package, version)}.tar"


class Catalog:
    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.work = probe, work

    def write(self, package: str, releases: dict[str, dict[str, object]]) -> Path:
        targets = {}
        for version, changes in releases.items():
            details = {"schema-version": 1, "registry": "main", "package": package, "version": version, "dependencies": [], "elisa": ">=0.1.0", "archive-format": "ustar-v1", "status": "published", **changes}
            targets[target_path(package, version)] = {"length": 2048, "hashes": {"sha256": digest_of(package, version)}, "custom": {"elisapkg": details}}
        path = self.work / f"{package}.json"
        path.write_text(json.dumps({"signed": signed("targets", 2, targets=targets), "signatures": []}), encoding="utf-8")
        return path

    def run(self, *arguments: object) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.probe), *map(str, arguments)], capture_output=True, text=True, timeout=60, check=False)

    def resolve(self, description: str, expected: list[str] | None, alpha: dict[str, dict[str, object]], beta: dict[str, dict[str, object]] | None = None, requirement: str = ">=0.1.0", locked: str = "") -> None:
        result = self.run(self.write("alpha", alpha), self.write("beta", beta or {}), requirement, locked or "none")
        numbers = result.stdout.split()
        actual = [".".join(numbers[start:start + 3]) for start in range(0, len(numbers), 3)]
        assert result.returncode == (92 if expected is None else 0), f"{description}: exit {result.returncode} with {actual}"
        assert expected is None or actual == expected, f"{description}: expected {expected}, got {actual}"

    def status(self, version: str, expected: str, alpha: dict[str, dict[str, object]]) -> None:
        result = self.run(self.write("alpha", alpha), version)
        assert result.returncode == 0, f"{version}: exit {result.returncode}"
        number, *archive = result.stdout.split()
        assert STATUS[int(number)] == expected, f"{version}: expected {expected}, got {STATUS[int(number)]}"
        usable = ["2048", digest_of("alpha", version), target_path("alpha", version)]
        assert archive == (usable if expected in ("Published", "Yanked") else []), f"{version}: {archive}"


def needs(requirement: str, registry: str = "main") -> dict[str, object]:
    return {"dependencies": [{"registry": registry, "package": "beta", "requirement": requirement}]}


def check_choices(catalog: Catalog) -> None:
    three = {"1.0.0": {}, "1.10.0": {}, "1.9.0": {}}
    catalog.resolve("the highest version", ["1.10.0"], three)
    catalog.resolve("a requirement", ["1.9.0"], three, requirement="<1.10.0")
    catalog.resolve("a locked version", ["1.0.0"], three, locked="1.0.0")
    catalog.resolve("no releases", None, {})
    beta = {"1.0.0": {}, "1.5.0": {}, "2.0.0": {}}
    catalog.resolve("a dependency", ["1.0.0", "1.5.0"], {"1.0.0": needs("^1.0.0")}, beta)
    catalog.resolve("a dependency that only an older release can have", ["1.0.0", "2.0.0"], {"1.0.0": needs("^2.0.0"), "1.1.0": needs("^3.0.0")}, beta)
    catalog.resolve("a revoked dependency", None, {"1.0.0": needs("^1.0.0")}, {"1.0.0": {"status": "revoked"}})


def check_withdrawn(catalog: Catalog) -> None:
    for status, kept in (("yanked", "1.1.0"), ("revoked", "1.0.0")):
        releases = {"1.0.0": {}, "1.1.0": {"status": status}}
        catalog.resolve(f"a newest release that is {status}", ["1.0.0"], releases)
        catalog.resolve(f"a locked release that is {status}", [kept], releases, locked="1.1.0")
        catalog.resolve(f"only a {status} release", None, {"1.1.0": {"status": status}})
        catalog.status("1.1.0", status.capitalize(), releases)
    catalog.resolve("a locked yanked release that is asked for no longer", ["1.0.0"], {"1.0.0": {}, "1.1.0": {"status": "yanked"}}, requirement="<1.1.0", locked="1.1.0")
    catalog.status("1.0.0", "Published", {"1.0.0": {}})
    catalog.status("1.0.1", "Unlisted", {"1.0.0": {}})


def check_other_registries(catalog: Catalog) -> None:
    # `beta` of this registry must not stand in for the other registry's.
    foreign = needs("^1.0.0", "other")
    catalog.resolve("a dependency in another registry", None, {"1.0.0": foreign}, {"1.0.0": {}})
    catalog.resolve("an older release without it", ["1.0.0"], {"1.0.0": {}, "1.1.0": foreign}, {"1.0.0": {}})
    catalog.status("1.0.0", "NeedsAnotherRegistry", {"1.0.0": foreign})
    catalog.status("1.0.0", "Revoked", {"1.0.0": {**foreign, "status": "revoked"}})


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-catalog-") as raw:
        work = Path(raw).resolve()
        catalog = Catalog(compile_probe(work, PROBE), work)
        for check in (check_choices, check_withdrawn, check_other_registries):
            check(catalog)
    print("TUF catalog regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
