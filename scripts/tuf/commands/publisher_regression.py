#!/usr/bin/env python3
"""Publish with `elisapkg registry` alone, from `elisapkg package` to a client's check.

OpenSSL signs, as a publisher's own tool would. The only thing done here by hand
is what the registry does: it stores the signed list and signs its new snapshot.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixtures import OPENSSL, ROOT, Signer
from registry_fixture import Registry


BIN = str(ROOT / "build/elisapkg")


class Publisher:
    def __init__(self, work: Path) -> None:
        self.work, self.files = work, 0
        home = work / "home"
        home.mkdir(mode=0o700)
        self.environment = {"PATH": "/usr/bin:/bin", "HOME": str(home), "ELISAPKG_TRUST_STATE": str(home / "state")}
        self.registry = Registry(work)
        self.registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in ("root", "timestamp", "snapshot", "targets", "alpha")}
        self.registry.packages = {"alpha": {}, "beta": {}}
        self.registry.versions["beta"] = 1
        self.registry.signers["alpha"].append(Signer(work, "alpha-second"))
        self.archives: dict[str, bytes] = {}
        self.publish_registry()
        root = self.registry.trust("enrolled", root_only=True) / "root.json"
        self.run("trust the registry", 0, "trusted registry main", "registry", "trust", "main", root)

    def publish_registry(self) -> None:
        folder = self.registry.publish("registry")
        for path, archive in self.archives.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(archive)

    def run(self, description: str, status: int, text: str, *arguments: object, folder: Path | None = None) -> str:
        result = subprocess.run([BIN, *map(str, arguments)], cwd=folder or self.work, env=self.environment, capture_output=True, text=True, timeout=120, check=False)
        shown = result.stdout if status == 0 else result.stderr
        assert result.returncode == status and text in shown, f"{description}: exit {result.returncode}: {result.stdout}{result.stderr}"
        return result.stdout

    def new_file(self) -> Path:
        self.files += 1
        return self.work / f"file-{self.files}"

    def refused(self, description: str, status: int, text: str, action: str, *arguments: object) -> None:
        """The action fails, says why, and writes nothing."""
        output = self.new_file()
        shown = self.run(description, status, text, "registry", action, "main", "registry", *arguments, output)
        assert shown == "" and not output.exists(), f"{description}: {shown}"

    def prepare(self, description: str, action: str, *arguments: object) -> Path:
        output = self.new_file()
        self.run(description, 0, "openssl pkeyutl -sign", "registry", action, "main", "registry", *arguments, output)
        return output

    def signature(self, prepared: Path, key: int = 0, role: str = "alpha") -> Path:
        output = self.new_file()
        subprocess.run([OPENSSL, "pkeyutl", "-sign", "-rawin", "-inkey", str(self.registry.signers[role][key].private), "-in", str(prepared), "-out", str(output)], check=True, capture_output=True, timeout=10)
        return output

    def sign(self, description: str, text: str, package: str, listed: Path, signature: Path) -> Path:
        output = self.new_file()
        self.run(description, 0, text, "registry", "sign", "main", "registry", package, listed, signature, output)
        return output

    def accept(self, package: str, listed: Path) -> None:
        """What the registry does with a signed list."""
        self.registry.published[package] = listed.read_bytes()
        self.registry.versions[package] = json.loads(listed.read_bytes())["signed"]["version"]
        for role in ("timestamp", "snapshot"):
            self.registry.versions[role] += 1
        self.publish_registry()

    def change(self, package: str, action: str, *arguments: object) -> None:
        prepared = self.prepare(f"{action} {package}", action, *arguments)
        self.accept(package, self.sign(f"sign the {action}", "send it", package, prepared, self.signature(prepared)))

    def details(self, package: str) -> dict[str, dict[str, object]]:
        """What the signed list says of each release, by version."""
        targets = json.loads(self.registry.published[package])["signed"]["targets"].values()
        return {details["version"]: details for details in (target["custom"]["elisapkg"] for target in targets)}

    def statuses(self, package: str) -> dict[str, str]:
        return {version: str(details["status"]) for version, details in self.details(package).items()}

    def package(self, name: str, version: str = "0.1.0", description: str | None = None) -> Path:
        """Make a library and its archive with elisapkg."""
        folder = self.work / name
        if not folder.exists():
            self.run(f"new {name}", 0, "", "new", "--lib", name)
        manifest = json.loads((folder / "elisapkg.json").read_text())
        manifest["package"]["version"] = version
        if description is not None:
            manifest["package"]["description"] = description
        (folder / "elisapkg.json").write_text(json.dumps(manifest))
        self.run(f"lock {name}", 0, "", "resolve", folder=folder)
        self.run(f"package {name}", 0, "packaged", "package", folder=folder)
        content = (folder / ".elisapkg/package.tar").read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        self.archives[f"packages/{name}/{version}/{digest}.{digest}.tar"] = content
        archive = self.new_file()
        archive.write_bytes(content)
        return archive


def check_releases(publisher: Publisher) -> None:
    first, second = publisher.package("alpha"), publisher.package("alpha", "0.2.0", ' Two\nlines\twith "quotes" \u0085and   spaces ')
    publisher.change("alpha", "release", first)
    publisher.run("a first release", 0, "checked 1 release of 1 package", "registry", "check", "main", "registry", "alpha")
    publisher.change("alpha", "release", second)
    publisher.run("a second release", 0, "checked 2 releases of 1 package", "registry", "check", "main", "registry", "alpha")
    publisher.refused("a release again", 2, "already published", "release", first)
    for action, status in (("yank", "yanked"), ("unyank", "published"), ("revoke", "revoked")):
        publisher.change("alpha", action, "alpha", "0.1.0")
        assert publisher.statuses("alpha") == {"0.1.0": status, "0.2.0": "published"}, publisher.statuses("alpha")
    # A release says what its package is for, on one line of printable text.
    described = {version: (details["schema-version"], details["description"]) for version, details in publisher.details("alpha").items()}
    assert described == {"0.1.0": (2, ""), "0.2.0": (2, 'Two lines with "quotes" and spaces')}, described
    publisher.change("alpha", "release", publisher.package("alpha", "0.3.0", "\u00e9" * 300))
    assert publisher.details("alpha")["0.3.0"]["description"] == "\u00e9" * 256, "a long description is cut after a whole character"
    publisher.refused("a revoked release", 2, "is revoked, and stays so", "unyank", "alpha", "0.1.0")
    publisher.refused("a version that does not exist", 3, "`alpha` has no release 9.0.0", "yank", "alpha", "9.0.0")
    publisher.refused("a package of no registry", 3, "no package named `gamma`", "release", publisher.package("gamma"))


def check_refusals(publisher: Publisher) -> None:
    beta = publisher.package("beta")
    prepared = publisher.prepare("prepare beta", "release", beta)
    good = publisher.signature(prepared)
    text = publisher.new_file()
    text.write_text("no archive")
    publisher.refused("a file that is no archive", 2, "is not a package archive", "release", text)
    publisher.refused("an archive that does not exist", 4, "cannot read `missing.tar`", "release", "missing.tar")
    publisher.refused("a signature by another key", 5, "is not a signature of this file by a key of `beta`", "sign", "beta", prepared, publisher.signature(prepared, role="root"))
    publisher.refused("a signature that is none", 5, "64 raw Ed25519 bytes", "sign", "beta", prepared, text)
    publisher.refused("the list of another package", 5, "is not the next release list of `alpha`", "sign", "alpha", prepared, good)
    publisher.refused("a list that is none", 5, "is not the next release list of `beta`", "sign", "beta", text, good)
    changed = publisher.new_file()
    changed.write_bytes(prepared.read_bytes().replace(b'"length":', b'"length":1'))
    publisher.refused("a list that was changed", 5, "is not a signature of this file", "sign", "beta", changed, good)

    # An existing file is never replaced, and an older copy of a list is noticed.
    before = prepared.read_bytes()
    publisher.run("an output that exists", 2, "already exists", "registry", "release", "main", "registry", beta, prepared)
    assert prepared.read_bytes() == before
    publisher.run("an output in no folder", 7, "cannot write", "registry", "release", "main", "registry", beta, "nowhere/list")
    publisher.accept("beta", publisher.sign("sign beta", "2.package-beta.json", "beta", prepared, good))
    publisher.refused("a list that the registry already has", 5, "prepare it again", "sign", "beta", prepared, good)
    publisher.run("too few arguments", 2, "registry release NAME FOLDER ARCHIVE OUTPUT", "registry", "release", "main", "registry", beta)


def check_several_signatures(publisher: Publisher) -> None:
    """A list that two keys have to sign is passed from one to the other."""
    publisher.registry.threshold = 2
    publisher.registry.versions["targets"] += 1
    # The lists so far have one signature, so the registry starts new ones.
    publisher.registry.published.clear()
    for package in ("alpha", "beta"):
        publisher.registry.versions[package] += 1
    for role in ("timestamp", "snapshot"):
        publisher.registry.versions[role] += 1
    publisher.publish_registry()
    prepared = publisher.prepare("prepare for two keys", "release", publisher.package("alpha", "0.3.0"))
    once = publisher.sign("the first signature", "needs signatures by more keys", "alpha", prepared, publisher.signature(prepared))
    publisher.refused("the same key again", 5, "already has a signature by this key", "sign", "alpha", once, publisher.signature(prepared))
    twice = publisher.sign("the second signature", "send it", "alpha", once, publisher.signature(prepared, key=1))
    publisher.accept("alpha", twice)
    publisher.run("a release with two signatures", 0, "checked 1 release of 1 package", "registry", "check", "main", "registry", "alpha")


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-publisher-", dir=ROOT / "build") as raw:
        publisher = Publisher(Path(raw).resolve())
        check_releases(publisher)
        check_refusals(publisher)
        check_several_signatures(publisher)
    print("TUF publisher regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
