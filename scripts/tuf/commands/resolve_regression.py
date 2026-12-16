#!/usr/bin/env python3
"""Resolve projects against a signed registry with `elisapkg resolve`."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures import ROOT
from registry_fixture import Registry, needs


PROGRAM = ROOT / "build/elisapkg"


class Client:
    """A user with one project, and a signed registry in a folder."""

    def __init__(self, work: Path) -> None:
        self.work, self.project = work, work / "project"
        self.trust = work / "trust"
        self.trust.mkdir(mode=0o700)
        self.registry = Registry(work)
        self.registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in self.registry.signers}
        self.folder: Path | None = None
        (self.project / "src").mkdir(parents=True)
        (self.project / "src/main.elisa").write_text("def main() -> i64:\n    return 0\n", encoding="utf-8")
        self.lock = self.project / "elisapkg.lock"
        self.asks_for(alpha="^1.0.0")

    def asks_for(self, **requirements: str) -> None:
        dependencies = {package: {"registry": "primary", "version": requirement} for package, requirement in requirements.items()}
        (self.project / "elisapkg.json").write_text(json.dumps({"schema-version": 1, "package": {"name": "demo", "version": "0.1.0"}, "targets": [{"name": "demo", "kind": "bin", "entry": "src/main.elisa"}], "dependencies": dependencies}), encoding="utf-8")

    def publish(self, packages: dict[str, dict[str, dict[str, object]]]) -> None:
        for role in ("timestamp", "snapshot", "targets"):
            self.registry.versions[role] += 1
        # Every release says which registry it belongs to.
        ours = {package: {version: {"registry": "primary", **changes} for version, changes in releases.items()} for package, releases in packages.items()}
        self.registry.packages = {**{package: {} for package in self.registry.packages}, **ours}
        for package in self.registry.packages:
            self.registry.versions[package] = self.registry.versions["timestamp"]
        self.folder = self.registry.publish("source")

    def run(self, description: str, status: int, text: str, *arguments: object) -> None:
        environment = {**os.environ, "ELISAPKG_TRUST_STATE": str(self.trust / "state"), "ELISAPKG_HOME": str(self.work / "home")}
        environment.pop("ELISAPKG_REGISTRY_DIR", None)
        if self.folder is not None:
            environment["ELISAPKG_REGISTRY_DIR"] = str(self.folder)
        result = subprocess.run([str(PROGRAM), *map(str, arguments)], cwd=self.project, env=environment, text=True, capture_output=True, timeout=120, check=False)
        assert result.returncode == status and text in result.stdout + result.stderr, f"{description}: exit {result.returncode}: {result.stdout}{result.stderr}"

    def refuses(self, description: str, status: int, text: str, *arguments: object) -> None:
        """The command fails, says why, and leaves the lock as it was."""
        before = self.lock.read_bytes() if self.lock.exists() else None
        self.run(description, status, text, *(arguments or ("resolve",)))
        assert before == (self.lock.read_bytes() if self.lock.exists() else None), f"{description}: the lock changed"

    def locked(self) -> list[str]:
        return [f"{entry['name']} {entry['version']}" for entry in json.loads(self.lock.read_text(encoding="utf-8"))["packages"]]


def check_resolving(client: Client) -> None:
    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary")}, "beta": {"1.0.0": {}}})
    root = client.registry.trust("enrolled", root_only=True) / "root.json"
    client.run("trust the registry", 0, "primary", "registry", "trust", "primary", root)
    client.run("a first resolution", 0, "resolved demo 0.1.0", "resolve")
    assert client.locked() == ["alpha 1.0.0", "beta 1.0.0"], client.locked()
    assert json.loads(client.lock.read_text(encoding="utf-8"))["lock-version"] == 5
    for mode in ("--locked", "--frozen", "--offline"):
        client.run(f"resolve {mode}", 0, "resolved demo", "resolve", mode)

    newer = {"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary"), "1.1.0": {}}, "beta": {"1.0.0": {}}}
    client.publish(newer)
    client.run("newer releases", 0, "resolved demo", "resolve")
    assert client.locked() == ["alpha 1.0.0", "beta 1.0.0"], "resolving again has to keep the locked releases"
    client.run("an update", 0, "", "update", "alpha")
    assert client.locked() == ["alpha 1.1.0"], client.locked()


def check_refusals(client: Client) -> None:
    good = client.lock.read_text(encoding="utf-8")
    folder = client.folder
    client.folder = None
    client.refuses("no folder", 3, "set ELISAPKG_REGISTRY_DIR")
    client.folder = folder
    client.asks_for(alpha="^2.0.0")
    client.refuses("a lock that no longer fits", 3, "no longer matches", "resolve", "--locked")
    client.refuses("no release that fits", 3, "no registry release of `alpha` satisfies ^2.0.0")
    client.asks_for(missing="^1.0.0")
    client.refuses("a package that does not exist", 3, "no package named `missing`")
    client.asks_for(alpha="^1.0.0")

    for description, old, new in (
        ("another digest", '"archive-digest":"sha256:', '"archive-digest":"sha256:0'),
        ("another registry", '"registry":"primary"', '"registry":"other"'),
        ("an older version", '"version":"1.1.0"', '"version":"0.9.0"'),
        ("another format", '"lock-version": 5', '"lock-version": 3'),
    ):
        assert good.count(old) == 1, description
        client.lock.write_text(good.replace(old, new), encoding="utf-8")
        client.refuses(f"--locked with {description}", 3, "no longer matches", "resolve", "--locked")
    digest = json.loads(good)["packages"][0]["archive-digest"]
    client.lock.write_text(good.replace(digest, "sha256:" + "0" * 64), encoding="utf-8")
    client.refuses("a changed release", 5, "is not the one that the registry has now")
    client.lock.write_text(good, encoding="utf-8")

    # Until archives are checked too, nothing is fetched or built from them.
    client.refuses("fetch", 4, "cannot fetch packages from a signed registry yet", "fetch")
    client.refuses("build", 4, "cannot fetch packages from a signed registry yet", "build")

    for metadata in folder.glob("*.package-alpha.json"):
        metadata.write_bytes(metadata.read_bytes().replace(b"1.1.0", b"1.2.0"))
    client.refuses("a changed release list", 5, "is refused")
    # A registry of the older kind in the same place does not turn the checks off.
    shutil.rmtree(folder)
    (folder / "index").mkdir(parents=True)
    client.refuses("a registry without signed files", 5, "timestamp.json")
    client.lock.unlink()
    client.refuses("the same without a lock", 5, "timestamp.json")


def check_other_computer(client: Client) -> None:
    """Someone else's lock names a signed registry that this user never trusted."""
    client.publish({"alpha": {"1.0.0": {}}})
    client.run("a lock", 0, "resolved demo", "resolve")
    shutil.rmtree(client.trust)
    client.trust.mkdir(mode=0o700)
    client.refuses("a registry that is not trusted", 7, "is not trusted yet")


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-resolve-", dir=ROOT / "build") as raw:
        client = Client(Path(raw).resolve())
        for check in (check_resolving, check_refusals, check_other_computer):
            check(client)
    print("signed registry resolve regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
