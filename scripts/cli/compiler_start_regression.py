#!/usr/bin/env python3
"""Builds that fail for another reason than the sources.

A file that an older compiler process left in /tmp must not fail a build.

The compiler's callback file is named after its process. Process numbers are
used again, so this leaves such files for the next numbers and then builds. And a
compiler that ends without a message is reported with how it ended.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
BIN = Path(os.environ.get("ELISAPKG_BIN", ROOT / "build/elisapkg"))
FOLDER = Path("/tmp").resolve()
# Enough for the processes that start before the compiler on a busy machine.
NEXT_PROCESSES = 60


def create_project(project: Path) -> None:
    (project / "src").mkdir(parents=True)
    (project / "src/main.elisa").write_text("def main() -> i64:\n    return 0\n", encoding="utf-8")
    (project / "elisapkg.json").write_text(json.dumps({"schema-version": 1, "package": {"name": "leftover", "version": "0.1.0"}, "targets": [{"name": "leftover", "kind": "bin", "entry": "src/main.elisa"}], "dependencies": {}}), encoding="utf-8")


def run(project: Path, *arguments: str, compiler: Path | None = None) -> subprocess.CompletedProcess[str]:
    environment = os.environ | ({"ELISAPKG_COMPILER": str(compiler)} if compiler else {})
    return subprocess.run([str(BIN), *arguments], cwd=project, env=environment, capture_output=True, text=True, timeout=120, check=False)


def changed(project: Path, attempt: int) -> Path:
    """The project with new sources, so that `check` starts the compiler."""
    (project / "src/main.elisa").write_text(f"def main() -> i64:\n    return 0\n# attempt {attempt}\n", encoding="utf-8")
    return project


def newest_process() -> int:
    process = subprocess.Popen(["/usr/bin/true"])
    process.wait()
    return process.pid


def leave(make: object) -> dict[Path, int]:
    """Make leftovers for the next processes. Returns their identities."""
    made, first = {}, newest_process() + 1
    for number in range(first, first + NEXT_PROCESSES):
        path = FOLDER / f"elisa-stage1-callback-{number}.c"
        try:
            make(path)
            made[path] = path.lstat().st_ino
        except FileExistsError:
            pass
    return made


def remove(made: dict[Path, int]) -> int:
    """Remove what is left of them. Returns how many someone else replaced."""
    replaced = 0
    for path, identity in made.items():
        if not path.exists() or path.lstat().st_ino != identity:
            replaced += 1
        elif path.is_dir():
            path.rmdir()
        else:
            path.unlink()
    return replaced


def check_files(project: Path) -> None:
    for attempt in range(30):
        made = leave(lambda path: path.touch(mode=0o600, exist_ok=False))
        try:
            result = run(changed(project, attempt), "check")
        finally:
            replaced = remove(made)
        assert result.returncode == 0, f"a leftover file failed the build: exit {result.returncode}: {result.stderr}"
        if replaced:
            return
    raise AssertionError("no compiler process got the number of a leftover file")


def check_unremovable(project: Path) -> None:
    """What cannot be replaced is named, since nothing else explains it."""
    for attempt in range(30):
        made = leave(lambda path: path.mkdir())
        try:
            result = run(changed(project, 100 + attempt), "check")
        finally:
            remove(made)
        if result.returncode != 0:
            assert result.returncode == 6 and "elisa-stage1-callback-" in result.stderr and "cannot be created" in result.stderr, f"exit {result.returncode}: {result.stderr}"
            return
    raise AssertionError("no compiler process got the number of a folder")


def check_silent_compiler(project: Path, compiler: Path) -> None:
    for ending, expected in (
        ("exit 3", "the compiler gave no message and ended with exit status 3"),
        ("kill -9 $$", "the compiler gave no message and was stopped by signal 9"),
        ("echo 'a reason' >&2; exit 1", "the compiler's messages are above"),
    ):
        compiler.write_text(f"#!/bin/sh\n{ending}\n", encoding="utf-8")
        compiler.chmod(0o755)
        result = run(changed(project, 200 + len(ending)), "check", compiler=compiler)
        assert result.returncode == 6 and expected in result.stderr, f"{ending}: exit {result.returncode}: {result.stderr}"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-leftover-", dir=ROOT / "build") as raw:
        project = Path(raw).resolve() / "project"
        create_project(project)
        assert run(project, "resolve").returncode == 0
        check_files(project)
        check_unremovable(project)
        check_silent_compiler(project, Path(raw).resolve() / "compiler.sh")
    print("compiler start regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
