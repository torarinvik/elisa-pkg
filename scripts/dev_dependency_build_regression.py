#!/usr/bin/env python3
"""Check that dev-dependencies are locked with the root but compiled only into tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "elisapkg"
BUILD_ROOT = ROOT / "build"
CI_ENABLED = os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}
REQUIRE_SANDBOX = os.environ.get("ELISAPKG_REQUIRE_SANDBOX_TESTS") == "1" or CI_ENABLED


def write_manifest(path: Path, name: str, targets: list[dict], dependencies: dict, dev_dependencies: dict | None = None) -> None:
    document = {
        "schema-version": 1,
        "package": {"name": name, "version": "1.0.0"},
        "targets": targets,
        "dependencies": dependencies,
    }
    if dev_dependencies is not None:
        document["dev-dependencies"] = dev_dependencies
    path.write_text(json.dumps(document) + "\n", encoding="utf-8")


def write_library(root: Path, module: str, answer: int) -> None:
    (root / "src").mkdir(parents=True, mode=0o700)
    write_manifest(root / "elisapkg.json", root.name, [{"name": root.name, "kind": "lib", "entry": "src/main.elisa"}], {})
    (root / "src" / "main.elisa").write_text(
        f"module {module}:\n"
        "    public:\n"
        "        def answer() -> i64:\n"
        f"            return {answer}\n",
        encoding="utf-8",
    )


def cli(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BIN), *arguments], cwd=root, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=180, check=False,
    )


def require(status: subprocess.CompletedProcess[str], code: int, label: str) -> None:
    if status.returncode != code:
        raise SystemExit(f"{label}: expected exit {code}, got {status.returncode}\n{status.stdout}")


def sandbox_unavailable(status: subprocess.CompletedProcess[str]) -> bool:
    denied = (
        "sandbox_apply: Operation not permitted" in status.stdout
        or "builds require the macOS Seatbelt sandbox" in status.stdout
    )
    license_missing = "You have not agreed to the Xcode license agreements" in status.stdout
    return denied or (license_missing and not REQUIRE_SANDBOX)


def check_manifest_rules(root: Path) -> None:
    """Reject an alias declared as both a dependency and a dev-dependency."""
    manifest = root / "elisapkg.json"
    valid = manifest.read_text(encoding="utf-8")
    write_manifest(
        manifest, "dev-app",
        [{"name": "dev-app", "kind": "bin", "entry": "src/main.elisa"}],
        {"helper": {"path": "deps/helper"}},
        {"helper": {"path": "deps/helper"}},
    )
    require(cli(root, "check-manifest"), 2, "reject an alias in both dependency maps")
    manifest.write_text(valid, encoding="utf-8")
    require(cli(root, "check-manifest"), 0, "accept a manifest with dev-dependencies")


def check_dependency_edits(root: Path) -> None:
    """`add --dev` and `remove` edit the dev-dependencies object."""
    manifest = root / "elisapkg.json"
    valid = manifest.read_text(encoding="utf-8")
    write_manifest(
        manifest, "dev-app",
        [{"name": "dev-app", "kind": "bin", "entry": "src/main.elisa"}],
        {"helper": {"path": "deps/helper"}},
    )
    added = cli(root, "add", "probe", "--dev", "--path", "deps/probe")
    require(added, 0, "add a dev-dependency")
    if added.stdout != "added local dev-dependency probe from deps/probe\n":
        raise SystemExit(f"add --dev reported unexpected output:\n{added.stdout}")
    edited = json.loads(manifest.read_text(encoding="utf-8"))
    if edited["dev-dependencies"] != {"probe": {"path": "deps/probe"}} or "probe" in edited["dependencies"]:
        raise SystemExit(f"add --dev edited the wrong object: {edited}")
    require(cli(root, "add", "probe", "--path", "deps/probe"), 3, "refuse a dependency already declared as a dev-dependency")
    require(cli(root, "add", "helper", "--path", "deps/helper", "--dev"), 3, "refuse a dev-dependency already declared as a dependency")
    require(cli(root, "add", "probe", "--dev", "--dev", "--path", "deps/probe"), 2, "refuse a repeated --dev")
    require(cli(root, "remove", "probe"), 0, "remove a dev-dependency")
    if json.loads(manifest.read_text(encoding="utf-8"))["dev-dependencies"] != {}:
        raise SystemExit("remove left the dev-dependency in place")
    manifest.write_text(valid, encoding="utf-8")


def check_lock(root: Path) -> None:
    """The lock names normal and dev-dependencies alike."""
    require(cli(root, "resolve"), 0, "resolve a graph with dev-dependencies")
    lock = json.loads((root / "elisapkg.lock").read_text(encoding="utf-8"))
    names = [record["name"] for record in lock["packages"]]
    if names != ["helper", "probe"]:
        raise SystemExit(f"lock does not record dev-dependencies: {names}")
    require(cli(root, "resolve", "--locked"), 0, "validate a lock with dev-dependencies")
    tree = cli(root, "tree")
    require(tree, 0, "draw a tree with dev-dependencies")
    if "helper 1.0.0 (path deps/helper)\n" not in tree.stdout or "probe 1.0.0 (path deps/probe, dev)\n" not in tree.stdout:
        raise SystemExit(f"tree does not mark the dev-dependency:\n{tree.stdout}")
    listed = cli(root, "tree", "--json")
    require(listed, 0, "list a tree with dev-dependencies as JSON")
    package = json.loads(listed.stdout)["packages"][0]
    if package["dependencies"] != ["helper"] or package["dev-dependencies"] != ["probe"]:
        raise SystemExit(f"tree --json does not tell the dev-dependency apart:\n{listed.stdout}")
    why = cli(root, "why", "probe")
    require(why, 0, "explain a dev-dependency")
    if why.stdout != "dev-app -> probe (dev)\n":
        raise SystemExit(f"why does not mark the dev-dependency:\n{why.stdout}")


def check_builds(root: Path) -> bool:
    """A bin build leaves the dev-only package out; a test build compiles it."""
    build = cli(root, "build", "--frozen", "--bin", "dev-app")
    if build.returncode != 0 and sandbox_unavailable(build):
        print("dev-dependency build assertions skipped: host cannot run the sandboxed compiler")
        return False
    require(build, 0, "build a bin target without its dev-dependencies")
    executed = subprocess.run([str(root / ".elisapkg" / "build" / "dev-app")], timeout=20, check=False)
    require(executed, 0, "run the bin built from normal dependencies")
    require(cli(root, "test", "--frozen"), 0, "build and run a test that uses a dev-dependency")
    return True


def check_bin_without_dependency_graph(root: Path) -> None:
    """A bin whose only local packages are dev-dependencies builds with none."""
    write_manifest(
        root / "elisapkg.json", "dev-app",
        [
            {"name": "dev-app", "kind": "bin", "entry": "src/plain.elisa"},
            {"name": "dev-app-tests", "kind": "test", "entry": "tests/main.elisa"},
        ],
        {},
        {"probe": {"path": "deps/probe"}},
    )
    # The bin defines its own `Probe`; compiling the dev-only package into the
    # bin would clash with it or change the answer.
    (root / "src" / "plain.elisa").write_text(
        "module Probe:\n"
        "    public:\n"
        "        def answer() -> i64:\n"
        "            return 1\n"
        "\n"
        "def main() -> i64:\n"
        "    return 1 if Probe::answer() != 1\n"
        "    return 0\n",
        encoding="utf-8",
    )
    (root / "tests" / "main.elisa").write_text(
        "def main() -> i64:\n"
        "    return 1 if Probe::answer() != 42\n"
        "    return 0\n",
        encoding="utf-8",
    )
    require(cli(root, "resolve"), 0, "resolve a graph with only dev-dependencies")
    require(cli(root, "build", "--frozen", "--bin", "dev-app"), 0, "build a bin whose packages are all dev-only")
    executed = subprocess.run([str(root / ".elisapkg" / "build" / "dev-app")], timeout=20, check=False)
    require(executed, 0, "run the bin built without its dev-only package")
    require(cli(root, "test", "--frozen"), 0, "test with only dev-dependencies")


def check_packaging(root: Path) -> None:
    """An archive keeps the manifest as it is, dev-dependencies included."""
    require(cli(root, "resolve"), 0, "resolve before packaging")
    require(cli(root, "package"), 0, "package a manifest with dev-dependencies")
    with tarfile.open(root / ".elisapkg" / "package.tar") as archive:
        manifest = archive.extractfile("elisapkg.json").read()
    if manifest != (root / "elisapkg.json").read_bytes():
        raise SystemExit("the archived manifest differs from the project's")


def main() -> int:
    if not BIN.is_file():
        raise SystemExit(f"error: build elisapkg before running this regression: {BIN}")
    if not os.environ.get("ELISA_COMPILER_ROOT"):
        raise SystemExit("error: set ELISA_COMPILER_ROOT to an Elisa compiler checkout")

    BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="elisapkg dev graph ", dir=BUILD_ROOT) as raw:
        root = Path(raw)
        os.chmod(root, 0o700)
        (root / "src").mkdir(mode=0o700)
        (root / "tests").mkdir(mode=0o700)
        (root / "deps").mkdir(mode=0o700)
        write_library(root / "deps" / "helper", "Helper", 7)
        write_library(root / "deps" / "probe", "Probe", 42)
        write_manifest(
            root / "elisapkg.json", "dev-app",
            [
                {"name": "dev-app", "kind": "bin", "entry": "src/main.elisa"},
                {"name": "dev-app-tests", "kind": "test", "entry": "tests/main.elisa"},
            ],
            {"helper": {"path": "deps/helper"}},
            {"probe": {"path": "deps/probe"}},
        )
        (root / "src" / "main.elisa").write_text(
            "def main() -> i64:\n"
            "    return 1 if Helper::answer() != 7\n"
            "    return 0\n",
            encoding="utf-8",
        )
        (root / "tests" / "main.elisa").write_text(
            "def main() -> i64:\n"
            "    return 1 if Probe::answer() != 42 or Helper::answer() != 7\n"
            "    return 0\n",
            encoding="utf-8",
        )

        check_manifest_rules(root)
        check_dependency_edits(root)
        check_lock(root)
        check_packaging(root)
        built = check_builds(root)
        if built:
            check_bin_without_dependency_graph(root)
        elif REQUIRE_SANDBOX:
            raise SystemExit("error: dev-dependency build regression requires Seatbelt")
    print("dev-dependency regression passed" if built else "dev-dependency checks passed; builds skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
