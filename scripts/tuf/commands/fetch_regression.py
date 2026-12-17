#!/usr/bin/env python3
"""Fetch packages from a signed registry, and build and run a project with them."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from archive_fixture import ustar
from fixtures import ROOT
from registry_fixture import ARCHIVES, digest_of, needs
from resolve_regression import Client


def library(name: str, version: str, body: str, **dependencies: str) -> None:
    """Make the archive of a library with one public function."""
    manifest = {"schema-version": 1, "package": {"name": name, "version": version}, "targets": [{"name": name, "kind": "lib", "entry": "src/lib.elisa"}], "dependencies": {package: {"registry": "primary", "version": requirement} for package, requirement in dependencies.items()}}
    # Whoever uses a release never looks at these: the packages do not exist.
    manifest["dev-dependencies"] = {"nowhere": {"registry": "primary", "version": "^9.0.0"}, "elsewhere": {"path": "../elsewhere"}}
    source = f"module {name.capitalize()}:\n    public:\n        def answer() -> i64:\n            {body}\n"
    ARCHIVES[name, version] = ustar({"elisapkg.json": json.dumps(manifest).encode(), "src/lib.elisa": source.encode()})


class Fetching(Client):
    def __init__(self, work: Path) -> None:
        super().__init__(work)
        (self.project / "src/main.elisa").write_text("def main() -> i64:\n    Alpha::answer()\n", encoding="utf-8")
        self.copy = self.project / ".elisapkg/cache/signed-registry"

    def publish(self, packages: dict[str, dict[str, dict[str, object]]]) -> None:
        super().publish(packages)
        for package, releases in self.registry.packages.items():
            for version in releases:
                digest = digest_of(package, version)
                path = self.folder / f"packages/{package}/{version}/{digest}.{digest}.tar"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(ARCHIVES[package, version])

    def blob(self, package: str, version: str) -> Path:
        digest = digest_of(package, version)
        return self.project / f".elisapkg/cache/sha256/{digest[:2]}/{digest}"

    def away(self, description: str, status: int, text: str, *arguments: str) -> None:
        """Run a command while the registry cannot be reached."""
        folder, self.folder = self.folder, None
        self.run(description, status, text, *arguments)
        self.folder = folder


def check_fetching(client: Fetching) -> None:
    library("beta", "1.0.0", "40")
    library("alpha", "1.0.0", "Beta::answer() + 2", beta="^1.0.0")
    library("alpha", "1.1.0", "7")
    library("alpha", "1.10.0", "9")
    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary")}, "beta": {"1.0.0": {}}})
    client.run("trust the registry", 0, "primary", "registry", "trust", "primary", client.registry.trust("enrolled", root_only=True) / "root.json")
    client.run("resolve", 0, "resolved demo", "resolve")
    client.away("a build before a fetch", 4, "run `elisapkg fetch`", "build")
    client.run("fetch", 0, f"verified locked registry artifact alpha 1.0.0 sha256:{digest_of('alpha', '1.0.0')} (cached)", "fetch")
    client.away("fetch without the registry", 0, "verified cached registry artifact beta 1.0.0", "fetch", "--offline")
    client.away("run", 42, "", "run")
    client.away("run again", 42, "", "run", "--frozen")


def check_other_projects(client: Fetching) -> None:
    """A newer registry that another project saw does not stop this one."""
    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary"), "1.1.0": {}}, "beta": {"1.0.0": {}}})
    client.run("another project sees a newer registry", 0, "is valid", "registry", "check", "primary", client.folder)
    client.away("the fetched copy is older", 42, "", "run")
    client.run("an update", 0, "", "update")
    client.away("a lock that was not fetched", 4, "run `elisapkg fetch`", "build")
    client.run("fetch the update", 0, "alpha 1.1.0", "fetch")
    client.away("run the update", 7, "", "run")


def check_questions(client: Fetching) -> None:
    """The commands that only answer questions read the signed registry too."""
    described = {"schema-version": 2, "description": 'Answers "nine", in one call'}
    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary"), "1.10.0": described, "1.1.0": {"status": "yanked"}}, "beta": {"1.0.0": {}}, "empty": {}})
    client.away("tree", 0, "`-- alpha 1.0.0 (registry)\n    `-- beta 1.0.0 (registry)\n", "tree")
    client.away("tree as JSON", 0, '{"name":"alpha","version":"1.0.0","source":{"type":"registry"},"dependencies":["beta"]}', "tree", "--json")
    client.away("why", 0, "demo -> alpha -> beta\n", "why", "beta")
    client.run("outdated", 0, "alpha 1.0.0 -> 1.10.0\n", "outdated")
    client.run("info", 0, 'alpha\ndescription: Answers "nine", in one call\nlatest: 1.10.0\nversions:\n  1.10.0\n  1.1.0 (yanked)\n  1.0.0\n', "info", "alpha")
    client.run("info as JSON", 0, '{"schema-version":1,"name":"alpha","description":"Answers \\"nine\\", in one call","latest":"1.10.0"', "info", "alpha", "--json")
    client.run("info without a description", 0, '"name":"beta","description":null', "info", "beta", "--json")
    client.run("info about a package without releases", 0, "latest: none", "info", "empty")
    client.run("info about no package", 3, "no package named `missing`", "info", "missing")
    client.run("search", 0, 'alpha = "1.10.0"    # Answers "nine", in one call\nbeta = "1.0.0"\n', "search", "a")
    client.run("search for part of a name", 0, '"packages":[{"name":"beta","latest":"1.0.0","description":null}]', "search", "ET", "--json")
    client.run("search without a match", 0, "no packages match\n", "search", "zz")
    client.run("add", 0, "requirement ^1.0.0", "add", "beta")
    client.run("remove", 0, "removed dependency beta", "remove", "beta")
    client.run("add a package without releases", 3, "`empty` has no stable release", "add", "empty")
    client.run("fetch one package", 2, "elisapkg add", "fetch", "alpha", "1.0.0")
    client.away("no folder", 3, "set ELISAPKG_REGISTRY_DIR", "info", "alpha")
    # Nothing is downloaded yet, so an address is a folder that does not exist.
    folder, client.folder = client.folder, "https://localhost:1/registry"
    client.run("an address instead of a folder", 5, "timestamp.json", "info", "alpha")
    client.folder = folder
    # One bad release list hides its own package and no other.
    listed = max(client.folder.glob("*.package-beta.json"), key=lambda path: int(path.name.split(".")[0]))
    good = listed.read_bytes()
    listed.write_bytes(good.replace(b"2099", b"2098"))
    client.run("search with a changed list", 0, 'alpha = "1.10.0"    # Answers "nine", in one call\nnote: 1 matching name(s) were left out', "search", "a")
    client.run("info with a changed list", 5, "is refused", "info", "beta")
    client.run("info about the package that needs it", 0, "latest: 1.10.0", "info", "alpha")
    client.run("outdated with a changed list", 5, "is refused", "outdated")
    listed.write_bytes(good)
    client.run("search as before", 0, 'beta = "1.0.0"\n', "search", "a")
    # A description must be printable, and only schema version 2 has one.
    for package, details in (("gamma", {"schema-version": 2, "description": "red \x1b[31m"}), ("delta", {"schema-version": 2}), ("epsilon", {"description": "one"})):
        library(package, "1.0.0", "1")
        client.publish({"alpha": {"1.10.0": described}, package: {"1.0.0": details}})
        client.run(f"a release list of {package} with a wrong description", 5, "is refused", "info", package)


def check_tampering(client: Fetching) -> None:
    blob = client.blob("alpha", "1.1.0")
    content = blob.read_bytes()
    blob.chmod(0o600)
    blob.write_bytes(content.replace(b"            7", b"            8"))
    client.away("a changed archive in the cache", 4, "run `elisapkg fetch`", "run")
    client.run("fetch it again", 0, "alpha 1.1.0", "fetch")
    client.away("run it again", 7, "", "run")

    for path in sorted(client.copy.iterdir()):
        good = path.read_bytes()
        if path.name.startswith(tuple("0123456789")) and int(path.name.split(".")[0]) < client.registry.versions["timestamp"]:
            continue
        path.write_bytes(good.replace(b"2099", b"2098"))
        client.away(f"a changed {path.name}", 5, "that is this project's copy", "build")
        path.write_bytes(good)
    client.away("the copy as it was", 7, "", "run")

    # An attacker who can change the lock and the cache still cannot sign.
    lock, other = client.lock.read_text(encoding="utf-8"), content.replace(b"            7", b"            8")
    digest = hashlib.sha256(other).hexdigest()
    forged = client.project / f".elisapkg/cache/sha256/{digest[:2]}/{digest}"
    forged.parent.mkdir(exist_ok=True)
    forged.write_bytes(other)
    client.lock.write_text(lock.replace(digest_of("alpha", "1.1.0"), digest), encoding="utf-8")
    client.away("another archive in the lock and the cache", 5, "is not the one that the registry has now", "build")
    client.run("fetch with that lock", 5, "is not the one that the registry has now", "fetch")
    client.lock.write_text(lock, encoding="utf-8")


def check_registry_problems(client: Fetching) -> None:
    digest = digest_of("alpha", "1.1.0")
    stored = client.folder / f"packages/alpha/1.1.0/{digest}.{digest}.tar"
    stored.write_bytes(stored.read_bytes().replace(b"            7", b"            8"))
    client.run("a changed archive in the registry", 5, "is not the one that the registry signed", "fetch")
    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary"), "1.1.0": {"status": "revoked"}}, "beta": {"1.0.0": {}}})
    client.run("a revoked release", 3, "no longer offers exactly the releases", "fetch")
    client.registry.extra["timestamp"] = {"expires": "2020-01-01T00:00:00Z"}
    client.publish({"alpha": {"1.1.0": {}}, "beta": {"1.0.0": {}}})
    client.run("an expired registry", 5, "`timestamp.json` has expired", "fetch")
    client.registry.extra["timestamp"] = {"expires": "2099-01-01T00:00:00Z"}


def check_local_packages(client: Fetching) -> None:
    """A local package beside registry ones can change without the registry."""
    client.publish({"alpha": {"1.1.0": {}}, "beta": {"1.0.0": {}}})
    shared = client.work / "shared"
    (shared / "src").mkdir(parents=True)
    (shared / "elisapkg.json").write_text(json.dumps({"schema-version": 1, "package": {"name": "shared", "version": "0.1.0"}, "targets": [{"name": "shared", "kind": "lib", "entry": "src/lib.elisa"}], "dependencies": {"beta": {"registry": "primary", "version": "^1.0.0"}}}), encoding="utf-8")
    source = "module Shared:\n    public:\n        def answer() -> i64:\n            Beta::answer() + {}\n"
    (shared / "src/lib.elisa").write_text(source.format(1), encoding="utf-8")
    manifest = json.loads((client.project / "elisapkg.json").read_text(encoding="utf-8"))
    manifest["dependencies"]["shared"] = {"path": "../shared"}
    (client.project / "elisapkg.json").write_text(json.dumps(manifest), encoding="utf-8")
    (client.project / "src/main.elisa").write_text("def main() -> i64:\n    Alpha::answer() + Shared::answer()\n", encoding="utf-8")
    client.run("resolve with a local package", 0, "resolved demo", "resolve")
    client.run("fetch with a local package", 0, "beta 1.0.0", "fetch")
    client.away("run with a local package", 48, "", "run")
    (shared / "src/lib.elisa").write_text(source.format(2), encoding="utf-8")
    client.away("run a changed local package", 49, "", "run")


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-fetch-", dir=ROOT / "build") as raw:
        client = Fetching(Path(raw).resolve())
        for check in (check_fetching, check_questions, check_other_projects, check_tampering, check_registry_problems, check_local_packages):
            check(client)
    print("signed registry fetch regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
