#!/usr/bin/env python3
"""Remove a package from a signed registry, and protect its name afterwards."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from creation_regression import Creator, create_registry, create_root
from publisher_regression import ROOT
from fixtures import Signer


def newest(creator: Creator, name: str) -> dict[str, object]:
    path = max(creator.folder.glob(f"*.{name}.json"), key=lambda found: int(found.name.split(".")[0]))
    return json.loads(path.read_bytes())["signed"]


def sign_targets(creator: Creator, prepared: Path) -> Path:
    output = creator.new_file()
    creator.run("sign the list", 0, "signed targets ", "registry", "sign", "main", "registry", prepared, creator.signature(prepared, role="targets"), output)
    return output


def removed(creator: Creator, package: str) -> Path:
    prepared = creator.new_file()
    creator.run(f"remove {package}", 0, "prepared targets ", "registry", "remove", "main", "registry", prepared, package)
    return sign_targets(creator, prepared)


def remove_package(creator: Creator) -> None:
    refused = creator.work / "refused"
    creator.run("a package that is not listed", 3, "no package named `gamma`", "registry", "remove", "main", "registry", refused, "gamma")
    creator.run("a package name that is none", 2, "`Alpha`", "registry", "remove", "main", "registry", refused, "Alpha")
    creator.run("no package", 2, "registry remove NAME FOLDER OUTPUT PACKAGE", "registry", "remove", "main", "registry", refused)
    assert not refused.exists()
    before = newest(creator, "targets")["delegations"]
    creator.update("remove alpha", removed(creator, "alpha"))
    creator.check("the removed package", 3, "no package named `alpha`", "alpha")
    creator.check("the other package", 0, "checked 1 release of 1 package", "beta")
    after = newest(creator, "targets")["delegations"]
    # Beta keeps its role as it was. The key that only alpha had is gone, and
    # the one that both had is not.
    assert after["roles"] == [role for role in before["roles"] if role["name"] == "package-beta"], after
    assert set(after["keys"]) == {creator.keys["beta"].identifier, creator.keys["shared"].identifier}, after
    assert "package-alpha.json" in newest(creator, "snapshot")["meta"], "clients refuse a snapshot without it"
    creator.run("remove it again", 3, "no package named `alpha`", "registry", "remove", "main", "registry", refused, "alpha")
    creator.run("a release of a removed package", 3, "no package named `alpha`", "registry", "release", "main", "registry", creator.package("alpha", "0.2.0"), refused)
    assert not refused.exists()


def protect_name(creator: Creator) -> None:
    """Only a key that signed the last releases may bring a name back."""
    creator.run("a stranger takes the name", 5, "none of these keys signed its releases", "registry", "targets", "main", "registry", creator.work / "refused", "alpha", creator.public("stranger"))
    assert not (creator.work / "refused").exists()

    # `update` decides by itself, also when another tool made the list, and
    # when the stranger's first release comes with it.
    content = newest(creator, "targets")
    stranger = creator.keys["stranger"]
    content["version"] += 1
    content["delegations"]["keys"][stranger.identifier] = stranger.key
    content["delegations"]["roles"].append({"keyids": [stranger.identifier], "name": "package-alpha", "paths": ["packages/alpha/*/*.tar"], "terminating": True, "threshold": 1})
    targets = creator.new_file()
    targets.write_text(json.dumps({"signed": content, "signatures": [creator.keys["targets"].sign(content)]}))
    releases = newest(creator, "package-alpha")
    releases["version"] += 1
    release = creator.new_file()
    release.write_text(json.dumps({"signed": releases, "signatures": [stranger.sign(releases)]}))
    for description, files in (("the stranger's key", [targets]), ("the stranger's key and release", [targets, release])):
        snapshot = creator.signed("snapshot", *files)
        creator.run(description, 5, "`1.package-alpha.json` does not have enough valid signatures", "registry", "update", "main", "registry", *files, snapshot, creator.signed("timestamp", snapshot))
    creator.check("nothing was changed", 3, "no package named `alpha`", "alpha")

    # Its file in the folder is no proof either once someone has changed it.
    path = creator.folder / "1.package-alpha.json"
    original = path.read_bytes()
    path.write_bytes(release.read_bytes())
    creator.run("a forged old list", 5, "none of these keys signed its releases", "registry", "targets", "main", "registry", creator.work / "refused", "alpha", creator.public("stranger"))
    path.write_bytes(original)

    creator.update("bring alpha back", creator.signed("targets", "alpha", creator.public("alpha")))
    creator.check("the same releases", 0, "checked 1 release", "alpha")
    creator.update("the next release", *creator.release("alpha", "0.2.0"))
    creator.check("a later release", 0, "checked 2 releases", "alpha")


def remove_all(creator: Creator) -> None:
    """A package without releases has nobody to protect, and the last can go too."""
    creator.update("add gamma", creator.signed("targets", "gamma", creator.public("beta")))
    creator.update("remove gamma", removed(creator, "gamma"))
    creator.update("gamma for someone else", creator.signed("targets", "gamma", creator.public("stranger")))
    # A damaged release list does not keep its package in the registry.
    (creator.folder / "1.package-beta.json").write_bytes(b"damaged")
    for package in ("gamma", "beta", "alpha"):
        creator.update(f"remove {package}", removed(creator, package))
    assert newest(creator, "targets")["delegations"] == {"keys": {}, "roles": []}
    creator.check("a registry without packages", 0, "registry main is valid")
    creator.update("alpha in an empty registry", creator.signed("targets", "alpha", creator.public("alpha")))
    creator.check("alpha once more", 0, "checked 2 releases", "alpha")


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-removal-", dir=ROOT / "build") as raw:
        creator = Creator(Path(raw).resolve())
        for role in ("shared", "stranger"):
            creator.keys[role] = Signer(creator.work, role)
        create_root(creator)
        create_registry(creator)
        for package in ("alpha", "beta"):
            creator.update(f"add {package}", creator.signed("targets", package, creator.public(package), creator.public("shared")))
            creator.update(f"release {package}", *creator.release(package, "0.1.0"))
        remove_package(creator)
        protect_name(creator)
        remove_all(creator)
    print("TUF removal regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
