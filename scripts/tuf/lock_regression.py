#!/usr/bin/env python3
"""Write and read lockfiles whose packages come from a signed registry."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from fixtures import ROOT, compile_probe
from registry_fixture import digest_of


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/project/signed/tuf_lock.elisa"}"

def content(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    loaded: mutable darray[u8] = []
    read: bool = Platform::read_bounded_file(ByteText::with_text([], path), 1048576.usize(), &loaded)
    loaded if read else []

def dependency(package: cstr, requirement: cstr) -> Solver::Constraint can[Memory.Allocate, Abort.Panic]:
    Solver::Constraint{{package: ByteText::with_text([], package), requirement: ByteText::with_text([], requirement)}}

def sample(package: cstr, digest: cstr, dependencies: darray[Solver::Constraint]) -> TufResolution::Release can[Memory.Allocate, Abort.Panic]:
    TufResolution::Release{{package: ByteText::with_text([], package), version: ByteText::with_text([], "1.2.3"), yanked: false, dependencies: dependencies, metadata_version: 7.u64(), archive: TufCatalog::Archive{{path: [], digest: ByteText::with_text([], digest), length: 2048.u64()}}}}

# `write ALPHA-DIGEST BETA-DIGEST` prints a lock. `read LOCK` prints its locked
# versions. `compare LOCK LOCK` prints the first package that was changed.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        mode: darray[u8] = ByteText::with_text([], arguments[1].cast[cstr])
        if ByteText::equal_text(mode, "write"):
            registry: darray[u8] = ByteText::with_text([], "main")
            alpha: TufResolution::Release = sample("alpha", arguments[2].cast[cstr], [dependency("gamma", ">=1.0.0\\t<2.0.0"), dependency("beta", "^1.0.0")])
            beta: TufResolution::Release = sample("beta", arguments[3].cast[cstr], [])
            records: darray[TufLock::Record] = [TufLock::record(alpha, registry), TufLock::record(beta, registry)]
            local: darray[u8] = ByteText::with_text([], arguments[4].cast[cstr])
            CliOutput::write_bytes(1, TufLock::document(ByteText::with_text([], "demo"), ByteText::with_text([], "0.1.0"), ByteText::with_text([], "manifest"), records, local))
            return 0
        if TufLock::records(content(arguments[2].cast[cstr])) is records:
            if ByteText::equal_text(mode, "compare"):
                if TufLock::records(content(arguments[3].cast[cstr])) is current:
                    if TufLock::changed_release(records, current) is package:
                        CliOutput::write_bytes(1, package)
                    return 0
                return 1
            preferences: darray[Solver::Preference] = TufLock::preferences(records)
            for index in 0..<preferences.count |preferences|:
                CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_bytes(ByteText::with_text(preferences[index].package.clone(), " "), SemVer::text(preferences[index].version)), "\\n"))
            return 0
        1
'''

ALPHA, BETA = digest_of("alpha", "1.2.3"), digest_of("beta", "1.2.3")

EXPECTED = f'''{{
  "lock-version": 5,
  "resolver": "elisapkg-signed-v1",
  "package": {{
    "name": "demo",
    "version": "0.1.0",
    "manifest-digest": "sha256:{hashlib.sha256(b"manifest").hexdigest()}"
  }},
  "packages": [
    {{"name":"alpha","version":"1.2.3","source":{{"type":"signed-registry","registry":"main"}},"archive-size":2048,"archive-digest":"sha256:{ALPHA}","dependencies":[{{"name":"beta","requirement":"^1.0.0"}},{{"name":"gamma","requirement":">=1.0.0 <2.0.0"}}]}},
    {{"name":"beta","version":"1.2.3","source":{{"type":"signed-registry","registry":"main"}},"archive-size":2048,"archive-digest":"sha256:{BETA}","dependencies":[]}}
  ],
  "local-packages": []
}}
'''


class Locks:
    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.work = probe, work

    def run(self, *arguments: object) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.probe), *map(str, arguments)], capture_output=True, text=True, timeout=60, check=False)

    def file(self, name: str, content: str) -> Path:
        path = self.work / name
        path.write_text(content, encoding="utf-8")
        return path

    def read(self, description: str, content: str, accepted: bool) -> str:
        result = self.run("read", self.file("read.lock", content))
        assert result.returncode == (0 if accepted else 1), f"{description}: exit {result.returncode}"
        return result.stdout


def check_writing(locks: Locks) -> None:
    written = locks.run("write", ALPHA, BETA, "").stdout
    assert written == EXPECTED, written
    json.loads(written)
    assert locks.read("the lock just written", written, True) == "alpha 1.2.3\nbeta 1.2.3\n"
    local = locks.run("write", ALPHA, BETA, '\n    {"name":"near"}').stdout
    assert json.loads(local)["local-packages"] == [{"name": "near"}], local
    locks.read("a lock with a local package", local, True)


def check_reading(locks: Locks) -> None:
    first, second = EXPECTED.split('"packages": [')[1].split("\n  ],")[0].strip().split(",\n    ")
    locks.read("no packages", EXPECTED.replace(f"{first},\n    {second}", "").replace("[\n    \n  ]", "[\n  ]"), True)
    changes = {
        "an older lock version": ('"lock-version": 5', '"lock-version": 4'),
        "packages out of order": (f"{first},\n    {second}", f"{second},\n    {first}"),
        "a package listed twice": (second, first),
        "another source": ('"type":"signed-registry"', '"type":"registry"'),
        "an added member": ('"archive-size":2048', '"archive-size":2048,"url":"https://example.com"'),
        "a repeated member": ('"archive-size":2048', '"archive-size":2048,"archive-size":2048'),
        "a second list of packages": ('"local-packages": []', '"local-packages": [],\n  "packages": []'),
        "other spacing": ('"archive-size":2048', '"archive-size": 2048'),
        "an invalid name": ('"name":"alpha"', '"name":"Al/pha"'),
        "an invalid registry": ('"registry":"main"', '"registry":"../main"'),
        "a prerelease": ('"version":"1.2.3"', '"version":"1.2.3-rc.1"'),
        "an empty archive": ('"archive-size":2048', '"archive-size":0'),
        "an archive that is too large": ('"archive-size":2048', f'"archive-size":{64 * 1024 * 1024 + 1}'),
        "a digest that is too short": (ALPHA, ALPHA[1:]),
        "a digest in capitals": (ALPHA, ALPHA.upper()),
        "a malformed requirement": ("^1.0.0", "latest"),
        "dependencies out of order": ('"name":"beta","requirement":"^1.0.0"', '"name":"zeta","requirement":"^1.0.0"'),
        "packages that are no list": ('"packages": [', '"other": ['),
        "a merge conflict": ('  "packages"', '<<<<<<< ours\n  "packages"'),
    }
    for description, (before, after) in changes.items():
        assert before in EXPECTED, description
        locks.read(description, EXPECTED.replace(before, after, 1), False)


def check_changes(locks: Locks) -> None:
    locked = locks.file("locked.lock", EXPECTED)

    def expect(description: str, expected: str, before: str, after: str) -> None:
        assert before in EXPECTED, description
        result = locks.run("compare", locked, locks.file("current.lock", EXPECTED.replace(before, after)))
        assert (result.returncode, result.stdout) == (0, expected), f"{description}: exit {result.returncode}: {result.stdout}"

    expect("the same releases", "", ALPHA, ALPHA)
    expect("another archive for a locked version", "beta", BETA, ALPHA)
    expect("other dependencies for a locked version", "alpha", "^1.0.0", "^1.1.0")
    expect("a newer version with its own archive", "", f'"version":"1.2.3","source":{{"type":"signed-registry","registry":"main"}},"archive-size":2048,"archive-digest":"sha256:{BETA}"', f'"version":"1.2.4","source":{{"type":"signed-registry","registry":"main"}},"archive-size":2048,"archive-digest":"sha256:{ALPHA}"')


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-lock-") as raw:
        work = Path(raw).resolve()
        locks = Locks(compile_probe(work, PROBE), work)
        for check in (check_writing, check_reading, check_changes):
            check(locks)
    print("TUF lock regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
