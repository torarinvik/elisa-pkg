#!/usr/bin/env python3
"""Check how a source bootstrap chooses its LLVM and its Stage0 revision, offline."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from toolchain import llvm, stage0_revision  # noqa: E402

COMPILER = "c" * 40
STAGE0 = "5" * 40
LLVM_KEY_LISTING = """\
pub:-:4096:1:15CF4D18AF4F7421:1324339215:::-:::scESC::::::23::0:
fpr:::::::::6084F3CF814B57C1CF12EFD515CF4D18AF4F7421:
uid:-::::1324339215::A1B2::Sylvestre Ledru - Debian LLVM packages <sylvestre@debian.org>::::::::::0:
sub:-:4096:1:5B3D8846AF9463CE:1324339215::::::e::::::23:
fpr:::::::::56E1477F57BAB5ECF37818045B3D8846AF9463CE:
"""
INSTALL_SCRIPT = """\
CURRENT_LLVM_STABLE=22
LLVM_VERSION_PATTERNS[21]="-21"
LLVM_VERSION_PATTERNS[22]="-22"
LLVM_VERSION_PATTERNS[23]="-23"
LLVM_VERSION_PATTERNS[24]=""
"""


def expect_error(action, fragment: str) -> None:
    try:
        action()
    except ValueError as error:
        if fragment not in str(error):
            raise AssertionError(f"error {error!r} does not mention {fragment!r}") from error
        return
    raise AssertionError(f"expected an error mentioning {fragment!r}")


def check_versions_and_key() -> None:
    assert llvm.version_numbers("23.1.6\n") == (23, 1, 6)
    assert llvm.version_numbers("24.0.0git") == (24, 0, 0)
    assert llvm.version_numbers("unknown") == ()
    assert llvm.primary_fingerprints(LLVM_KEY_LISTING) == [llvm.KEY_FINGERPRINT]
    assert llvm.primary_fingerprints("") == []


def check_newest_stable() -> None:
    """llvm.sh's declared stable major, or a newer packaged release branch."""
    assert llvm.stable_major(INSTALL_SCRIPT, None) == 22
    assert llvm.stable_major(INSTALL_SCRIPT, 23) == 23
    assert llvm.stable_major(INSTALL_SCRIPT, 24) == 23, "trunk is not a release branch"
    assert llvm.stable_major(INSTALL_SCRIPT, 21) == 22
    expect_error(lambda: llvm.stable_major("echo llvm\n", 23), "CURRENT_LLVM_STABLE")


def check_newest_installed(work: Path) -> None:
    """The newest installed llvm-config wins unless a major or LLVM_CONFIG is given."""
    directory = work / "llvm-bin"
    directory.mkdir()
    directory = directory.resolve()
    for name, version in (("llvm-config-98", "98.1.0"), ("llvm-config-99", "99.0.1"),
                          ("llvm-config", "98.0.4")):
        script = directory / name
        script.write_text(f"#!/bin/sh\necho {version}\n")
        script.chmod(0o755)
    saved = {name: os.environ.get(name) for name in ("PATH", "LLVM_CONFIG")}
    try:
        os.environ["PATH"] = f"{directory}{os.pathsep}{saved['PATH'] or '/usr/bin:/bin'}"
        os.environ.pop("LLVM_CONFIG", None)
        assert llvm.select_llvm_config(None) == directory / "llvm-config-99"
        assert llvm.select_llvm_config("98") == directory / "llvm-config-98"
        assert llvm.select_llvm_config("97") is None
        os.environ["LLVM_CONFIG"] = str(directory / "llvm-config")
        assert llvm.select_llvm_config(None) == directory / "llvm-config"
        expect_error(lambda: llvm.select_llvm_config("99"), "not LLVM 99")
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def write_record(path: Path, record: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record))
    return path


def stage1_record(compiler: str, commit: str, matches: bool) -> dict:
    return {"source_revision": compiler,
            "stage0_source_revision": {"commit": commit, "matches_sources": matches}}


def git(repository: Path, *arguments: str) -> str:
    return subprocess.run(["git", "-C", str(repository), "-c", "user.name=Elisa",
                           "-c", "user.email=elisa@example.invalid", *arguments],
                          check=True, capture_output=True, text=True).stdout.strip()


def check_stage0_default(work: Path) -> None:
    """A given record, then an earlier snapshot's record, then the Stage0 source's tip."""
    repository = work / "Elisa-core"
    repository.mkdir()
    git(repository, "init", "-q")
    git(repository, "commit", "-q", "--allow-empty", "-m", "stage0")
    tip = git(repository, "rev-parse", "HEAD")
    no_snapshot = work / "no-snapshot"
    assert stage0_revision.default_revision(str(repository), COMPILER, None, no_snapshot) == \
        (tip, f"the tip of {repository}")

    snapshot = work / "snapshot"
    earlier = write_record(snapshot / stage0_revision.STAGE1_RECORD, stage1_record(COMPILER, STAGE0, True))
    assert stage0_revision.default_revision(str(repository), COMPILER, None, snapshot)[0] == STAGE0
    other = "d" * 40
    assert stage0_revision.default_revision(str(repository), other, None, snapshot)[0] == tip

    given = write_record(work / "given.json", stage1_record(COMPILER, "6" * 40, True))
    assert stage0_revision.default_revision(str(repository), COMPILER, given, snapshot)[0] == "6" * 40
    assert stage0_revision.default_revision(str(repository), COMPILER, snapshot, no_snapshot)[0] == STAGE0
    expect_error(lambda: stage0_revision.default_revision(str(repository), other, given, snapshot),
                 "describes compiler")
    write_record(given, {"source_revision": COMPILER})
    expect_error(lambda: stage0_revision.default_revision(str(repository), COMPILER, given, snapshot),
                 "names no Stage0 commit")
    write_record(earlier, stage1_record(COMPILER, STAGE0, False))
    expect_error(lambda: stage0_revision.default_revision(str(repository), COMPILER, None, snapshot),
                 "did not match")


def check_built_stage0(work: Path) -> None:
    """A built Stage0 must record the commit it was asked for, built from matching sources."""
    binary = work / "stage0" / "elisac"
    record = binary.with_name("elisac.provenance.json")
    write_record(record, {"schema": "elisa-stage0-provenance-v4"})
    stage0_revision.require_built_from(binary, STAGE0)
    write_record(record, {"source_revision": {"commit": STAGE0, "matches_sources": True}})
    stage0_revision.require_built_from(binary, STAGE0)
    expect_error(lambda: stage0_revision.require_built_from(binary, "7" * 40), "not " + "7" * 40)
    write_record(record, {"source_revision": {"commit": STAGE0, "matches_sources": False}})
    expect_error(lambda: stage0_revision.require_built_from(binary, STAGE0), "did not match")


def main() -> int:
    check_versions_and_key()
    check_newest_stable()
    with tempfile.TemporaryDirectory(prefix="elisa-selection-regression-") as raw:
        work = Path(raw)
        check_newest_installed(work)
        check_stage0_default(work)
        check_built_stage0(work)
    print("toolchain selection regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
