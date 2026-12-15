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
        # Resolving `middle` recorded `base` 2.0.0, and one trust state never
        # goes back to an older release, so the application has its own.
        fixture.environment["ELISAPKG_TRUST_STATE"] = str(work / "trust" / "app-state")
        unknown = "the registry has no package named `bsae`"
        check(fixture, app, ["info", "bsae"], 3, unknown, "elisapkg search NAME")
        check(fixture, app, ["add", "bsae"], 3, unknown)
        edit_manifest(app, lambda manifest: manifest.update(dependencies={"bsae": registry_requirement("^1.0.0")}))
        check(fixture, app, ["resolve"], 3, unknown)
        edit_manifest(app, lambda manifest: manifest.update(dependencies={}))

        check(fixture, app, ["add", "base", "--version", "^9.0.0"], 3,
              "no registry release of `base` satisfies ^9.0.0\n", "elisapkg info base")
        check(fixture, app, ["add", "base", "--version", "^1.0.0"], 0)
        check(fixture, app, ["outdated"], 0, "base 1.1.0 -> 2.0.0", "your version requirements allow")
        check(fixture, app, ["add", "middle"], 3, "no registry release of `base` satisfies both ^1.0.0 and ^2.0.0\n")
    print("registry messages regression passed")


if __name__ == "__main__":
    main()
