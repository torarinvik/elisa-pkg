#!/usr/bin/env python3
"""Resolve whole projects, with their manifests and locks, against a signed registry."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from fixtures import CODES, ROOT, compile_probe
from registry_fixture import digest_of, needs
from resolution_regression import Projects


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/project/signed/tuf_project.elisa"}"

def text_of(value: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic]:
    ByteText::with_text([], value)

def content(path: darray[u8]) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    loaded: mutable darray[u8] = []
    read: bool = Platform::read_bounded_file(path, 1048576.usize(), &loaded)
    loaded if read else []

# `enroll ROOT` enrolls a root. `PROJECT FOLDER LOCK [everything | PACKAGE...]`
# resolves the project in the current folder, whose name is PROJECT, and prints
# the outcome, what it names, and then the lock.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        registry: darray[u8] = text_of("main")
        if argument_count == 3:
            return TufStore::enroll(registry, content(text_of(arguments[2].cast[cstr]))).i64()
        root: darray[u8] = text_of(".")
        updates: mutable Model::UpdateSelection = Model::UpdateSelection{{everything: false, names: []}}
        for index in 4..<argument_count |updates, arguments|:
            word: darray[u8] = text_of(arguments[index].cast[cstr])
            updates.everything <- true if ByteText::equal_text(word, "everything")
            ByteText::append(&updates.names, word)
            updates.names.push(0)
        source: TufProject::Source = TufProject::Source{{registry: registry, folder: text_of(arguments[2].cast[cstr]), origin: TufClient::Origin.Registry}}
        result: TufProject::Result = TufProject::resolve(text_of(arguments[1].cast[cstr]), text_of("0.1.0"), content(text_of("elisapkg.json")), root, source, content(text_of(arguments[3].cast[cstr])), updates)
        CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_decimal([], result.code.u64()), " "))
        CliOutput::write_bytes(1, result.package)
        CliOutput::write_bytes(1, result.report.conflict.package)
        CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_decimal(text_of(" "), result.report.registry.refusal.u64()), "\\n"))
        CliOutput::write_bytes(1, result.lock)
        0
'''

DECLARATION = (ROOT / "src/project/signed/tuf_project.elisa").read_text(encoding="utf-8").split("const enum Code of u8:\n")[1].split("\n\n")[0]
OUTCOMES = {name.strip(): index for index, name in enumerate(line for line in DECLARATION.splitlines() if "#" not in line)}


class SignedProjects(Projects):
    def __init__(self, probe: Path, work: Path) -> None:
        super().__init__(probe, work)
        self.work, self.lock = work, work / "elisapkg.lock"
        self.lock.unlink(missing_ok=True)

    def manifest(self, folder: str, name: str, kind: str, dependencies: dict[str, object]) -> Path:
        root = self.work / folder
        (root / "src").mkdir(parents=True, exist_ok=True)
        (root / "src/main.elisa").write_text("def main() -> i64:\n    return 0\n" if kind == "bin" else "def one() -> i64:\n    return 1\n", encoding="utf-8")
        (root / "elisapkg.json").write_text(json.dumps({"schema-version": 1, "package": {"name": name, "version": "0.1.0"}, "targets": [{"name": name, "kind": kind, "entry": "src/main.elisa"}], "dependencies": dependencies}), encoding="utf-8")
        return root

    def attempt(self, project: Path, source: Path, *updates: str) -> tuple[str, dict[str, object] | None]:
        result = self.run("demo", source, self.lock, *updates, folder=project)
        assert result.returncode == 0 and not result.stderr, (result.returncode, result.stderr)
        outcome, _, lock = result.stdout.partition("\n")
        if lock:
            self.lock.write_text(lock, encoding="utf-8")
        return outcome, json.loads(lock) if lock else None

    def locks(self, description: str, expected: list[str], project: Path, source: Path, *updates: str) -> dict[str, object]:
        outcome, lock = self.attempt(project, source, *updates)
        assert outcome == f"{OUTCOMES['Ok']}  {CODES['WellFormed']}" and lock is not None, f"{description}: {outcome}"
        actual = [f"{entry['name']} {entry['version']}" for entry in lock["packages"]]
        assert actual == expected, f"{description}: expected {expected}, got {actual}"
        return lock

    def fails(self, description: str, outcome: str, named: str, refusal: str, project: Path, source: Path) -> None:
        before = self.lock.read_bytes() if self.lock.exists() else None
        actual, lock = self.attempt(project, source)
        assert (actual, lock) == (f"{OUTCOMES[outcome]} {named} {CODES[refusal]}", None), f"{description}: {actual}"
        assert before == (self.lock.read_bytes() if self.lock.exists() else None), description


def asks(requirement: str) -> dict[str, str]:
    return {"registry": "primary", "version": requirement}


def check_locking(projects: SignedProjects) -> None:
    project = projects.manifest("project", "demo", "bin", {"alpha": asks("^1.0.0")})
    first = {"alpha": {"1.0.0": needs("beta", "^1.0.0")}, "beta": {"1.0.0": {}}}
    lock = projects.locks("a first lock", ["alpha 1.0.0", "beta 1.0.0"], project, projects.publish(first))
    alpha = lock["packages"][0]
    assert lock["lock-version"] == 5 and alpha["source"] == {"type": "signed-registry", "registry": "main"}, lock
    assert alpha["archive-digest"] == f"sha256:{digest_of('alpha', '1.0.0')}" and alpha["dependencies"] == [{"name": "beta", "requirement": "^1.0.0"}], alpha
    written = projects.lock.read_bytes()
    later = {"alpha": {**first["alpha"], "1.1.0": needs("beta", "^1.0.0")}, "beta": {"1.0.0": {}, "1.1.0": {}}}
    projects.locks("newer releases", ["alpha 1.0.0", "beta 1.0.0"], project, projects.publish(later))
    assert projects.lock.read_bytes() == written, "a lock that still fits has to stay as it is"
    projects.locks("an update of one package", ["alpha 1.0.0", "beta 1.1.0"], project, projects.publish(later), "beta")
    projects.locks("an update of everything", ["alpha 1.1.0", "beta 1.1.0"], project, projects.publish(later), "everything")
    projects.lock.write_text('{"lock-version": 1}', encoding="utf-8")
    projects.locks("a lock of another kind", ["alpha 1.1.0", "beta 1.1.0"], project, projects.publish(later))


def check_local_packages(projects: SignedProjects) -> None:
    projects.manifest("local", "local-util", "lib", {"beta": asks("^1.0.0")})
    project = projects.manifest("project", "demo", "bin", {"alpha": asks("^1.0.0"), "local-util": {"path": "../local"}})
    packages = {"alpha": {"1.0.0": {}}, "beta": {"1.0.0": {}}}
    lock = projects.locks("a local package that needs the registry", ["alpha 1.0.0", "beta 1.0.0"], project, projects.publish(packages))
    assert [entry["name"] for entry in lock["local-packages"]] == ["local-util"], lock
    hidden = {"alpha": {"1.0.0": needs("local-util", "^1.0.0")}, "beta": {"1.0.0": {}}, "local-util": {"1.0.0": {}}}
    projects.lock.unlink()
    projects.fails("a release that needs a local package's name", "SharedName", "local-util", "WellFormed", project, projects.publish(hidden))
    itself = projects.manifest("itself", "demo", "bin", {"demo": asks("^1.0.0")})
    projects.fails("a project that asks for its own name", "SharedName", "demo", "WellFormed", itself, projects.publish(hidden))


def check_failures(projects: SignedProjects) -> None:
    project = projects.manifest("project", "demo", "bin", {"alpha": asks("^1.0.0")})
    packages = {"alpha": {"1.0.0": {}}}
    source = projects.publish(packages)
    projects.fails("a project without a registry package", "NoRegistryPackages", "", "WellFormed", projects.manifest("plain", "demo", "bin", {}), source)
    projects.fails("no release that fits", "NoSolution", "alpha", "WellFormed", projects.manifest("newer", "demo", "bin", {"alpha": asks("^2.0.0")}), source)
    projects.fails("a package that does not exist", "RegistryRefused", "", "UnknownPackage", projects.manifest("gone", "demo", "bin", {"gone": asks("^1.0.0")}), source)
    missing = projects.manifest("missing", "demo", "bin", {"alpha": asks("^1.0.0"), "local-util": {"path": "../nowhere"}})
    projects.fails("a local package that is not there", "UnreadableProject", "", "WellFormed", missing, source)
    projects.locks("a lock", ["alpha 1.0.0"], project, source)
    good = projects.lock.read_text(encoding="utf-8")
    projects.lock.write_text(good.replace(digest_of("alpha", "1.0.0"), "0" * 64), encoding="utf-8")
    projects.fails("a locked release that is another one now", "ChangedRelease", "alpha", "WellFormed", project, source)
    projects.lock.write_text(good.replace('"archive-size":2048', '"archive-size": 2048'), encoding="utf-8")
    projects.fails("an edited lock", "MalformedLock", "", "WellFormed", project, source)


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-project-", dir=ROOT / "build") as raw:
        work = Path(raw).resolve()
        probe = compile_probe(work, PROBE)
        for check in (check_locking, check_local_packages, check_failures):
            check(SignedProjects(probe, work))
    print("TUF project regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
