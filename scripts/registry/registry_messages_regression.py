#!/usr/bin/env python3
"""Check what registry commands say when a name or version is not found.

A signed fixture registry offers `base` 1.0.0, 1.1.0 and 2.0.0, and `middle`,
which needs `base` ^2.0.0. Each failure must name the package and say what to
run next.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import time

sys.dont_write_bytecode = True

from registry_dependency_build_regression import BUILD_ROOT, Fixture, cli, require, require_text


def registry_requirement(requirement: str) -> dict:
    return {"registry": "primary", "version": requirement}


def edit_manifest(project: Path, change) -> None:
    path = project / "elisapkg.json"
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest) + "\n")


def list_versions(fixture: Fixture, name: str, versions: list[str]) -> None:
    """Replace the index `Fixture.publish` wrote with one listing `versions`."""
    lines = ["elisapkg-index:1", f"registry:{fixture.registry}", f"package:{name}", "generation:1",
             f"expires:{int(time.time()) + 3600}", "versions:", *versions]
    fixture.write_signed(fixture.registry / name / "index", ("\n".join(lines) + "\n").encode("ascii"), "index.sig")


def check(fixture: Fixture, project: Path, arguments: list[str], status: int, *messages: str) -> None:
    result = cli(fixture, project, *arguments)
    label = " ".join(arguments)
    require(result, status, label)
    for message in messages:
        require_text(result, message, label)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="registry-messages-", dir=BUILD_ROOT) as directory:
        work = Path(directory)
        fixture = Fixture(work)
        fixture.create_signing_key()
        for name in ("base", "middle", "app"):
            library = [] if name == "app" else ["--lib"]
            require(cli(fixture, work, "init", name, "--name", name, *library), 0, f"create {name}")
        versions = ["1.0.0", "1.1.0", "2.0.0"]
        for version in versions:
            edit_manifest(work / "base", lambda manifest: manifest["package"].update(version=version))
            fixture.publish(work / "base", "base", version, {})
        list_versions(fixture, "base", versions)
        needs_base = {"base": registry_requirement("^2.0.0")}
        edit_manifest(work / "middle", lambda manifest: manifest.update(dependencies=needs_base))
        middle_version = json.loads((work / "middle" / "elisapkg.json").read_text())["package"]["version"]
        fixture.publish(work / "middle", "middle", middle_version, needs_base)

        app = work / "app"
        unknown = "the registry has no package named `bsae`"
        check(fixture, app, ["info", "bsae"], 3, unknown, "elisapkg search NAME")
        check(fixture, app, ["add", "bsae"], 3, unknown)
        edit_manifest(app, lambda manifest: manifest.update(dependencies={"bsae": registry_requirement("^1.0.0")}))
        check(fixture, app, ["resolve"], 3, unknown)
        edit_manifest(app, lambda manifest: manifest.update(dependencies={}))

        check(fixture, app, ["add", "base", "--version", "^9.0.0"], 3,
              "no registry release of `base` satisfies ^9.0.0\n", "elisapkg info base")
        # `middle` already recorded `base` 2.0.0 in the trust state they share.
        # `NAME@RANGE` is short for `NAME --version RANGE`.
        check(fixture, app, ["add", "base@^9.0.0"], 3, "no registry release of `base` satisfies ^9.0.0\n")
        check(fixture, app, ["add", "base@one"], 2, "`one` is not a stable version range")
        check(fixture, app, ["add", "base@"], 2, "`base@` has no version after `@`")
        check(fixture, app, ["add", "base@^1.0.0", "--version", "^1.0.0"], 2, "is not a")
        # Several packages are added together, or not at all.
        manifest = (app / "elisapkg.json").read_bytes()
        check(fixture, app, ["add", "base@^1.0.0", "bsae"], 3, unknown)
        check(fixture, app, ["add", "base@^1.0.0", "middle"], 3, "satisfies both ^1.0.0 and ^2.0.0\n")
        check(fixture, app, ["add", "base", "middle", "--version", "^1.0.0"], 2, "of a single package")
        assert (app / "elisapkg.json").read_bytes() == manifest
        check(fixture, app, ["add", "base", "middle"], 0, "added registry dependency base", "added registry dependency middle")
        check(fixture, app, ["remove", "base", "middle"], 0)
        check(fixture, app, ["add", "base@^1.0.0"], 0, "added registry dependency base with requirement ^1.0.0")
        check(fixture, app, ["fetch"], 0, "base 1.1.0")
        check(fixture, work / "middle", ["fetch"], 0, "base 2.0.0")
        check(fixture, app, ["outdated"], 0, "base 1.1.0 -> 2.0.0", "your version requirements allow")
        check(fixture, app, ["add", "middle"], 3, "no registry release of `base` satisfies both ^1.0.0 and ^2.0.0\n")
        # What needs `base` is known only once `middle` is fetched.
        edit_manifest(app, lambda manifest: manifest.update(dependencies={"middle": registry_requirement(">=0.1.0")}))
        check(fixture, app, ["resolve"], 0)
        check(fixture, app, ["why", "base"], 3, "`base` is needed by a registry package that is not fetched yet")
        check(fixture, app, ["why", "absent"], 3, "`absent` is not a locked dependency")
        check(fixture, app, ["fetch"], 0)
        check(fixture, app, ["why", "base"], 0, "app -> middle -> base")
        # `update` moves every package, or only the named ones; `resolve` moves none.
        edit_manifest(app, lambda manifest: manifest.update(dependencies={}))
        check(fixture, app, ["resolve"], 0)
        require(cli(fixture, work, "init", "other", "--lib"), 0, "create other")
        for version in ("1.0.0", "1.1.0"):
            edit_manifest(work / "other", lambda manifest: manifest["package"].update(version=version))
            fixture.publish(work / "other", "other", version, {})
        list_versions(fixture, "other", ["1.0.0", "1.1.0"])
        current = "elisapkg.lock is already up to date"
        both = ("updated base 1.0.0 -> 1.1.0", "updated other 1.0.0 -> 1.1.0")
        for arguments, expected in (([], both), (["base"], both[:1]), (["base", "other"], both)):
            exact = {name: registry_requirement("1.0.0") for name in ("base", "other")}
            edit_manifest(app, lambda manifest: manifest.update(dependencies=exact))
            check(fixture, app, ["resolve"], 0)
            wide = {name: registry_requirement("^1.0.0") for name in ("base", "other")}
            edit_manifest(app, lambda manifest: manifest.update(dependencies=wide))
            check(fixture, app, ["resolve"], 0)
            locked = (app / "elisapkg.lock").read_bytes()
            check(fixture, app, ["update", *arguments, "--dry-run"], 0, *expected)
            check(fixture, app, ["update", "base", "missing"], 3, "`missing` is not a locked dependency")
            assert (app / "elisapkg.lock").read_bytes() == locked, arguments
            check(fixture, app, ["update", *arguments], 0, *expected)
            check(fixture, app, ["update", *arguments], 0, current)
        # A registry directory that does not exist is named.
        missing = str(work / "no-registry")
        fixture.environment["ELISAPKG_REGISTRY_DIR"] = missing
        check(fixture, app, ["info", "base"], 5, f"ELISAPKG_REGISTRY_DIR is set to {missing}, which is not a directory")
        check(fixture, app, ["search", "base"], 3, f"ELISAPKG_REGISTRY_DIR is set to {missing}, which is not a directory")
    print("registry messages regression passed")


if __name__ == "__main__":
    main()
