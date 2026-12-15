#!/usr/bin/env python3
"""Build a project that has both local and registry dependencies.

The application depends on `greeting` from a signed fixture registry and on
the local library `helper`, which itself depends on `base` from the registry.
The regression follows the ordinary workflow, then checks that a changed or
edited lock, and a name with two sources, are refused.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True

from registry_dependency_build_regression import (
    BUILD_ROOT, Fixture, cli, publish_libraries, require, require_text,
    sandbox_unavailable, withdraw_provider, write_package,
)

FROM_REGISTRY = {"registry": "primary", "version": "^1.0.0"}


def read_lock(project: Path) -> dict:
    return json.loads((project / "elisapkg.lock").read_text(encoding="utf-8"))


def render_lock(lock: dict) -> str:
    """Write a lock in elisapkg's own layout, so that a test lock differs from
    the original only in what the test changed."""
    def section(records: list) -> str:
        if not records:
            return "[]"
        return "[" + ",".join("\n    " + json.dumps(record, separators=(",", ":")) for record in records) + "\n  ]"

    fields = []
    for key, value in lock.items():
        rendered = section(value) if isinstance(value, list) else json.dumps(value, indent=2).replace("\n", "\n  ")
        fields.append(f'  "{key}": {rendered}')
    return "{\n" + ",\n".join(fields) + "\n}\n"


def edit_manifest(project: Path, change) -> None:
    path = project / "elisapkg.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    change(manifest)
    path.write_text(json.dumps(manifest) + "\n", encoding="utf-8")


def write_helper(fixture: Fixture, value: int) -> Path:
    helper = fixture.work / "helper"
    write_package(helper, "helper", "lib", "src/lib.elisa",
                  "module Helper:\n"
                  "    public:\n"
                  "        def answer() -> i64:\n"
                  f"            return Base::answer() + {value}\n", {"base": FROM_REGISTRY})
    return helper


def create_application(fixture: Fixture) -> Path:
    """Start with the registry dependency, then add the local one."""
    write_helper(fixture, 1)
    application = fixture.work / "application"
    write_package(application, "mixed-app", "bin", "src/main.elisa",
                  "extern puts(message: cstr) -> i32\n"
                  "\n"
                  "def main() -> i64:\n"
                  "    _ = puts(Greeting::message())\n"
                  "    return Helper::answer()\n", {"greeting": FROM_REGISTRY},
                  "def main() -> i64:\n"
                  "    return 0 if Helper::answer() == Greeting::answer() + 1 else 1\n")
    require(cli(fixture, application, "resolve"), 0, "resolve the registry dependency alone")
    if read_lock(application)["lock-version"] != 3:
        raise SystemExit("a registry-only project did not keep lock version 3")
    require(cli(fixture, application, "add", "helper", "--path", "../helper"), 0, "add a local dependency")
    lock = read_lock(application)
    registry = [record["name"] for record in lock["packages"]]
    local = [record["name"] for record in lock["local-packages"]]
    if lock["lock-version"] != 4 or registry != ["base", "greeting"] or local != ["helper"]:
        raise SystemExit(f"the application did not lock both kinds of dependency: {lock!r}")
    return application


def check_inspection(fixture: Fixture, application: Path) -> None:
    tree = cli(fixture, application, "tree")
    require(tree, 0, "show a mixed tree")
    for line in ("greeting 1.0.0 (registry)", "helper 1.0.0 (path ../helper)", "    `-- base 1.0.0 (registry)"):
        require_text(tree, line, "show a mixed tree")
    why = cli(fixture, application, "why", "helper")
    require(why, 0, "explain a local dependency")
    require_text(why, "mixed-app -> helper", "explain a local dependency")
    for name in ("helper", "base"):
        require(cli(fixture, application, "update", name), 0, f"update {name}")


def check_lock_is_tamper_evident(fixture: Fixture, application: Path) -> None:
    lock_path = application / "elisapkg.lock"
    original = lock_path.read_bytes()
    if render_lock(json.loads(original)).encode() != original:
        raise SystemExit("this test no longer writes locks the way elisapkg does")

    def refuse(label: str, change) -> None:
        lock = json.loads(original)
        change(lock)
        lock_path.write_text(render_lock(lock), encoding="utf-8")
        for command in (("resolve", "--frozen"), ("build", "--frozen")):
            require(cli(fixture, application, *command), 3, f"{label}: {' '.join(command)}")
        lock_path.write_bytes(original)

    def duplicate_local_name(lock: dict) -> None:
        lock["packages"].append(dict(lock["packages"][0], name="helper"))

    def list_release_twice(lock: dict) -> None:
        lock["packages"].insert(0, dict(lock["packages"][0]))

    refuse("a lock without its local packages", lambda lock: lock.pop("local-packages"))
    refuse("an emptied local section", lambda lock: lock.update({"local-packages": []}))
    refuse("a changed local path", lambda lock: lock["local-packages"][0]["source"].update(path="../application"))
    refuse("a local package also listed as a release", duplicate_local_name)
    refuse("a release listed twice", list_release_twice)
    refuse("a local package with other sources", lambda lock: lock["local-packages"][0].update({"source-digest": "sha256:" + "0" * 64}))
    refuse("a release the local package needs left out", lambda lock: lock["packages"].pop(0))
    refuse("the wrong lock version", lambda lock: lock.update({"lock-version": 3}))
    refuse("an unknown field", lambda lock: lock.update({"extra": 1}))


def check_everyday_edits(fixture: Fixture, application: Path) -> None:
    """With no registry available, editing local code keeps builds working."""
    with (application / "src" / "main.elisa").open("a", encoding="utf-8") as source:
        source.write("# edited\n")
    require(cli(fixture, application, "build", "--locked"), 0, "build after editing the project's own code")
    releases = read_lock(application)["packages"]
    write_helper(fixture, 2)
    refused = cli(fixture, application, "build", "--locked")
    require(refused, 3, "refuse a changed local dependency with --locked")
    require_text(refused, "no longer matches", "refuse a changed local dependency with --locked")
    require(cli(fixture, application, "run"), 44, "run with the edited local dependency")
    if read_lock(application)["packages"] != releases:
        raise SystemExit("updating the local part of a lock changed its registry releases")
    require(cli(fixture, application, "build", "--frozen"), 0, "build from the updated lock")

    edit_manifest(application, lambda document: document["package"].update(description="An example"))
    require(cli(fixture, application, "build", "--locked"), 3, "refuse a changed manifest with --locked")
    require(cli(fixture, application, "build"), 0, "build after describing the package")
    if read_lock(application)["packages"] != releases:
        raise SystemExit("editing the manifest changed the locked registry releases")

    # A release nothing asks for any more needs a real resolution.
    before = (application / "elisapkg.lock").read_bytes()
    manifest = (application / "elisapkg.json").read_bytes()
    edit_manifest(application, lambda document: document["dependencies"].pop("greeting"))
    stale = cli(fixture, application, "build")
    require(stale, 3, "refuse to keep a release that is no longer needed")
    require_text(stale, "elisapkg cannot update it without the registry", "refuse to keep a release that is no longer needed")
    require_text(stale, "run `elisapkg resolve`", "refuse to keep a release that is no longer needed")
    if "--offline" in stale.stdout:
        raise SystemExit(f"a plain build blamed an option nobody gave:\n{stale.stdout}")
    if (application / "elisapkg.lock").read_bytes() != before:
        raise SystemExit("a refused build changed the lock")
    (application / "elisapkg.json").write_bytes(manifest)


def check_shared_names(fixture: Fixture) -> None:
    """A registry package may not have the name of a local one."""
    base = fixture.work / "local-base"
    write_package(base, "base", "lib", "src/lib.elisa",
                  "module LocalBase:\n    public:\n        def one() -> i64:\n            return 1\n", {})
    by_release = fixture.work / "shared-by-release"
    write_package(by_release, "shared-by-release", "bin", "src/main.elisa", "def main() -> i64:\n    return 0\n",
                  {"greeting": FROM_REGISTRY, "base": {"path": "../local-base"}})
    by_local = fixture.work / "shared-by-local"
    write_package(by_local, "shared-by-local", "bin", "src/main.elisa", "def main() -> i64:\n    return 0\n",
                  {"helper": {"path": "../helper"}, "base": {"path": "../local-base"}})
    for project in (by_release, by_local):
        refused = cli(fixture, project, "resolve")
        require(refused, 3, f"refuse a name with two sources in {project.name}")
        require_text(refused, "the registry package `base` has the same name", project.name)
        if (project / "elisapkg.lock").exists():
            raise SystemExit(f"{project.name} was locked although `base` has two sources")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-mixed-build-", dir=BUILD_ROOT) as directory:
        work = Path(directory)
        work.chmod(0o700)
        fixture = Fixture(work)
        fixture.create_signing_key()
        publish_libraries(fixture)
        application = create_application(fixture)
        check_shared_names(fixture)
        unfetched = cli(fixture, application, "build")
        require(unfetched, 6, "build before fetching")
        require_text(unfetched, "is not fetched; run `elisapkg fetch`", "build before fetching")
        check_inspection(fixture, application)
        require(cli(fixture, application, "fetch"), 0, "fetch the registry packages")
        withdraw_provider(fixture)
        require(cli(fixture, application, "fetch", "--offline"), 0, "verify the fetched packages offline")
        built = cli(fixture, application, "build", "--frozen")
        if sandbox_unavailable(built):
            print("mixed dependency build regression skipped: no build sandbox")
            return 0
        require(built, 0, "build a mixed graph")
        ran = cli(fixture, application, "run", "--frozen")
        require(ran, 43, "run a mixed graph")
        require_text(ran, "hello from the registry", "run a mixed graph")
        require(cli(fixture, application, "test", "--frozen"), 0, "test a mixed graph")
        require(cli(fixture, application, "check", "--frozen"), 0, "check a mixed graph")
        require_text(cli(fixture, application, "build", "--frozen"), "(cached)", "reuse an unchanged build")
        check_lock_is_tamper_evident(fixture, application)
        check_everyday_edits(fixture, application)
    print("mixed dependency build regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
