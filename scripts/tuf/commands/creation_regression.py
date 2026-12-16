#!/usr/bin/env python3
"""Make a signed registry from nothing with `elisapkg registry`, and publish to it.

No file of the registry is written by this test: elisapkg prepares every one,
and OpenSSL only makes keys and signatures.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile

from publisher_regression import OPENSSL, ROOT, Publisher
from fixtures import Signer


class Creator(Publisher):
    """Someone with the keys of a registry that does not exist yet."""

    def __init__(self, work: Path) -> None:
        self.work, self.files = work, 0
        home = work / "home"
        home.mkdir(mode=0o700)
        self.environment = {"PATH": "/usr/bin:/bin", "HOME": str(home), "ELISAPKG_TRUST_STATE": str(home / "state")}
        self.keys = {role: Signer(work, role) for role in ("root", "targets", "snapshot", "timestamp", "alpha", "beta")}
        self.folder = work / "registry"
        self.archives: dict[str, bytes] = {}

    def public(self, role: str) -> Path:
        output = self.work / f"{role}.public"
        subprocess.run([OPENSSL, "pkey", "-in", str(self.keys[role].private), "-pubout", "-out", str(output)], check=True, capture_output=True, timeout=10)
        return output

    def signature(self, prepared: Path, key: int = 0, role: str = "alpha") -> Path:
        output = self.new_file()
        subprocess.run([OPENSSL, "pkeyutl", "-sign", "-rawin", "-inkey", str(self.keys[role].private), "-in", str(prepared), "-out", str(output)], check=True, capture_output=True, timeout=10)
        return output

    def signed(self, kind: str, *arguments: object) -> Path:
        prepared, output = self.new_file(), self.new_file()
        self.run(f"prepare {kind}", 0, f"prepared {kind} ", "registry", kind, "main", "registry", prepared, *arguments)
        self.run(f"sign {kind}", 0, f"signed {kind} ", "registry", "sign", "main", "registry", prepared, self.signature(prepared, role=kind), output)
        return output

    def update(self, description: str, *files: Path) -> None:
        """Put new files in the registry, below a new snapshot and timestamp."""
        metadata = [file for file in files if file.read_bytes().startswith(b"{")]
        snapshot = self.signed("snapshot", *metadata)
        self.run(description, 0, "updated registry main", "registry", "update", "main", "registry", *files, snapshot, self.signed("timestamp", snapshot))

    def release(self, package: str, version: str) -> tuple[Path, Path]:
        archive = self.package(package, version)
        prepared = self.prepare(f"release {package} {version}", "release", archive)
        return self.sign(f"sign {package} {version}", "send it", package, prepared, self.signature(prepared, role=package)), archive

    def check(self, description: str, status: int, text: str, *packages: str) -> None:
        self.run(description, status, text, "registry", "check", "main", "registry", *packages)


def create_root(creator: Creator) -> None:
    publics = [creator.public(role) for role in ("root", "targets", "snapshot", "timestamp")]
    prepared, root = creator.new_file(), creator.work / "root.json"
    creator.run("create", 0, "prepared root 1, valid until", "registry", "create", prepared, *publics)
    creator.run("a private key", 2, "is not an Ed25519 public key in PEM form", "registry", "create", root, creator.keys["root"].private, *publics[1:])
    for name, content in (("text", b"text"), ("a short key", publics[0].read_bytes().replace(b"=", b"")), ("another kind of key", publics[0].read_bytes().replace(b"MCowBQYDK2Vw", b"MCowBQYDK2Vu")), ("a changed character", publics[0].read_bytes().replace(b"MCow", b"MC!w")), ("two keys", publics[0].read_bytes() + publics[1].read_bytes())):
        bad = creator.new_file()
        bad.write_bytes(content)
        creator.run(name, 2, "is not an Ed25519 public key in PEM form", "registry", "create", root, bad, *publics[1:])
    creator.run("another key's signature", 5, "is not a signature of this file", "registry", "sign-root", prepared, creator.signature(prepared, role="targets"), root)
    creator.run("a file that is no root", 2, "is not the first root file", "registry", "sign-root", publics[0], creator.signature(prepared, role="root"), root)
    assert not root.exists()
    creator.run("sign the root", 0, "signed root 1", "registry", "sign-root", prepared, creator.signature(prepared, role="root"), root)
    signed = json.loads(root.read_bytes())["signed"]
    for role, details in signed["roles"].items():
        assert details == {"keyids": [creator.keys[role].identifier], "threshold": 1}, (role, details)
    assert signed["keys"] == {creator.keys[role].identifier: creator.keys[role].key for role in ("root", "targets", "snapshot", "timestamp")}
    creator.run("trust the root", 0, "trusted registry main", "registry", "trust", "main", root)


def create_registry(creator: Creator) -> None:
    output = creator.work / "refused"
    creator.run("a folder that does not exist", 5, "`timestamp.json` is missing", "registry", "targets", "main", "registry", output)
    creator.folder.mkdir()
    creator.check("a registry without files", 5, "`timestamp.json` is missing")
    creator.run("a snapshot of nothing", 5, "`targets.json` is missing", "registry", "snapshot", "main", "registry", output)
    creator.run("a timestamp of nothing", 5, "`snapshot.json` is missing", "registry", "timestamp", "main", "registry", output)
    creator.run("a package without a key", 2, "registry targets NAME FOLDER OUTPUT [PACKAGE KEY...]", "registry", "targets", "main", "registry", output, "alpha")
    creator.run("a key given twice", 2, "the same key is given twice for `alpha`", "registry", "targets", "main", "registry", output, "alpha", creator.public("alpha"), creator.public("alpha"))
    creator.run("a package name that is none", 2, "`Alpha`", "registry", "targets", "main", "registry", output, "Alpha", creator.public("alpha"))
    assert not output.exists()
    creator.update("the first update", creator.signed("targets"))
    creator.check("an empty registry", 0, "registry main is valid")


def add_packages(creator: Creator) -> None:
    creator.refused("a package that is not listed", 3, "no package named `alpha`", "release", creator.package("alpha"))
    stale = creator.signed("targets", "beta", creator.public("beta"))
    creator.update("add alpha", creator.signed("targets", "alpha", creator.public("alpha")))
    creator.run("a list of packages from before an update", 5, f"`{stale}` does not have the version number", "registry", "snapshot", "main", "registry", creator.work / "refused", stale)
    creator.check("no releases yet", 3, "the package `alpha` has no releases yet", "alpha")
    creator.refused("withdraw what was never released", 3, "has no releases yet", "yank", "alpha", "0.1.0")
    creator.run("a package that is there", 2, "already has a package named `alpha`", "registry", "targets", "main", "registry", creator.work / "refused", "alpha", creator.public("beta"))
    creator.update("the first release", *creator.release("alpha", "0.1.0"))
    creator.check("one release", 0, "checked 1 release of 1 package", "alpha")

    # Two keys for a package, of which one is another package's too. The new
    # package and a release of the first one come in the same update.
    targets = creator.signed("targets", "beta", creator.public("beta"), creator.public("alpha"))
    creator.update("a package and a release", targets, *creator.release("alpha", "0.2.0"))
    creator.update("a release of beta", *creator.release("beta", "0.1.0"))
    creator.check("both packages", 0, "checked 3 releases of 2 packages", "alpha", "beta")

    # A list of packages is renewed without any change but its dates.
    before = json.loads((creator.folder / "3.targets.json").read_bytes())["signed"]
    creator.update("renew the list of packages", creator.signed("targets"))
    after = json.loads((creator.folder / "4.targets.json").read_bytes())["signed"]
    assert {**after, "version": 3, "expires": before["expires"]} == before, (before, after)
    creator.check("a renewed list", 0, "checked 3 releases of 2 packages", "alpha", "beta")

    # Once a registry was seen, its files cannot be gone and start over.
    (creator.work / "empty").mkdir()
    creator.run("an empty folder for a known registry", 5, "`timestamp.json` is missing", "registry", "targets", "main", "empty", creator.work / "refused")


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-creation-", dir=ROOT / "build") as raw:
        creator = Creator(Path(raw).resolve())
        create_root(creator)
        create_registry(creator)
        add_packages(creator)
    print("TUF creation regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
