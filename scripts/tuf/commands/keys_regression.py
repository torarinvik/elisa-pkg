#!/usr/bin/env python3
"""Change the keys of a signed registry in use, and renew what has expired.

After every step the registry is checked as a client checks it, since a key
change must never leave clients with a registry that they refuse.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from creation_regression import Creator, create_registry, create_root
from publisher_regression import ROOT, Publisher
from fixtures import Signer


def next_root(creator: Creator, kind: str, *arguments: object) -> Path:
    """Prepare a root file and sign it with the root key in use."""
    prepared, output = creator.new_file(), creator.new_file()
    creator.run(f"prepare {kind}", 0, "prepared root ", "registry", kind, "main", "registry", prepared, *arguments)
    creator.run(f"sign {kind}", 0, "signed root ", "registry", "sign", "main", "registry", prepared, creator.signature(prepared, role="root"), output)
    return output


def store_root(creator: Creator, kind: str, *arguments: object) -> None:
    creator.run(f"store {kind}", 0, "updated registry main", "registry", "update", "main", "registry", next_root(creator, kind, *arguments))
    creator.check(f"after {kind} {arguments[:1]}", 0, "checked 1 release", "alpha")


def change_key(creator: Creator, kind: str, owner: str, key: object) -> Path:
    """Prepare and sign a list of packages with one key more or less."""
    prepared, output = creator.new_file(), creator.new_file()
    creator.run(f"{kind} {owner}", 0, "prepared targets ", "registry", kind, "main", "registry", prepared, owner, key)
    creator.run(f"sign {kind}", 0, "signed targets ", "registry", "sign", "main", "registry", prepared, creator.signature(prepared, role="targets"), output)
    return output


def refuse(creator: Creator, description: str, status: int, text: str, kind: str, *arguments: object) -> None:
    output = creator.work / "refused"
    creator.run(description, status, text, "registry", kind, "main", "registry", output, *arguments)
    assert not output.exists(), description


def new_key(creator: Creator, role: str) -> tuple[Path, str]:
    """Make another key for a role. Returns its public half and the old key's ID."""
    old = creator.keys[role].identifier
    creator.keys[role] = Signer(creator.work, f"{role}-next")
    return creator.public(role), old


def renew_files(creator: Creator, role: str) -> None:
    """Sign a new file of `role`, and what lies above it."""
    if role == "timestamp":
        creator.run("renew the timestamp", 0, "updated registry main", "registry", "update", "main", "registry", creator.signed("timestamp"))
    elif role == "snapshot":
        creator.update("renew the snapshot")
    elif role == "targets":
        creator.update("renew the list of packages", creator.signed("targets"))


def change_registry_keys(creator: Creator) -> None:
    store_root(creator, "root")
    root = creator.public("root")
    refuse(creator, "a key that is there", 2, "`root` has this key already", "add-key", "root", root)
    refuse(creator, "the only key", 2, "too few keys left", "remove-key", "root", root)
    refuse(creator, "a key of another role", 2, "`root` does not have this key", "remove-key", "root", creator.public("targets"))
    refuse(creator, "an owner that is none", 2, "name `root`, `targets`", "add-key", "alpha", root)
    refuse(creator, "a private key", 2, "is not an Ed25519 public key", "add-key", "root", creator.keys["root"].private)
    for role in ("timestamp", "snapshot", "targets", "root"):
        signer = creator.keys[role]
        public, old = new_key(creator, role)
        following, creator.keys[role] = creator.keys[role], signer
        store_root(creator, "add-key", role, public)
        creator.keys[role] = following
        if role != "root":
            refuse(creator, f"the {role} key in use", 2, f"without this key, `{role}.json` would not have enough", "remove-key", role, old)
            renew_files(creator, role)
        store_root(creator, "remove-key", role, old)
        shown = creator.run("list the keys", 0, f"{role} needs 1 signature by one of:\n  {following.identifier}\n", "registry", "keys", "main", "registry")
        assert old not in shown, shown
        refuse(creator, f"a {role} key that is gone", 2, "does not have this key", "remove-key", role, old)


def change_package_keys(creator: Creator) -> None:
    """Replace the key of a package whose publisher has lost the old one."""
    other = creator.keys["alpha"]
    public, old = new_key(creator, "alpha")
    refuse(creator, "a package that is not listed", 3, "no package named `gamma`", "add-key", "package-gamma", public)
    creator.update("add the package key", change_key(creator, "add-key", "package-alpha", public))
    refuse(creator, "a package key in use", 2, "without this key, `package-alpha.json` would not have enough", "remove-key", "package-alpha", old)
    prepared = creator.prepare("renew the releases", "renew", "alpha")
    before = json.loads((creator.folder / "1.package-alpha.json").read_bytes())["signed"]["targets"]
    assert json.loads(prepared.read_bytes())["targets"] == before
    creator.update("the renewed releases", creator.sign("sign the renewed list", "send it", "alpha", prepared, creator.signature(prepared, role="alpha")))
    creator.update("remove the package key", change_key(creator, "remove-key", "package-alpha", old))
    creator.check("the package after the change", 0, "checked 1 release", "alpha")
    prepared = creator.prepare("a list for the old key", "renew", "alpha")
    following, creator.keys["alpha"] = creator.keys["alpha"], other
    creator.run("the old key", 5, "is not a signature of this file", "registry", "sign", "main", "registry", "alpha", prepared, creator.signature(prepared, role="alpha"), creator.new_file())
    creator.keys["alpha"] = following


def refuse_updates(creator: Creator) -> None:
    """`update` decides by itself, whatever was prepared before."""
    root = next_root(creator, "root")
    creator.run("a root with other files", 2, "has to be stored by itself", "registry", "update", "main", "registry", root, creator.signed("timestamp"))
    creator.run("store the root", 0, "updated registry main", "registry", "update", "main", "registry", root)
    creator.run("a root again", 5, "does not have the version number", "registry", "update", "main", "registry", root)

    # Roots and lists that are signed as they should be, but whose new keys
    # did not sign the files in use. Only another tool would make them.
    def signed_by(role: str, content: dict[str, object]) -> Path:
        output = creator.new_file()
        output.write_text(json.dumps({"signed": content, "signatures": [creator.keys[role].sign(content)]}))
        return output

    stranger = Signer(creator.work, "stranger")
    number = max(int(path.name.split(".")[0]) for path in creator.folder.glob("*.root.json"))
    content = json.loads((creator.folder / f"{number}.root.json").read_bytes())["signed"]
    content["version"] += 1
    content["keys"][stranger.identifier] = stranger.key
    content["roles"]["snapshot"]["keyids"] = [stranger.identifier]
    creator.run("a root that drops a key in use", 5, "`snapshot.json` does not have enough valid signatures", "registry", "update", "main", "registry", signed_by("root", content))
    number = max(int(path.name.split(".")[0]) for path in creator.folder.glob("*.targets.json"))
    content = json.loads((creator.folder / f"{number}.targets.json").read_bytes())["signed"]
    content["version"] += 1
    content["delegations"]["keys"][stranger.identifier] = stranger.key
    content["delegations"]["roles"][0]["keyids"] = [stranger.identifier]
    targets = signed_by("targets", content)
    snapshot = creator.signed("snapshot", targets)
    creator.run("a list that drops a key in use", 5, "package-alpha.json` does not have enough valid signatures", "registry", "update", "main", "registry", targets, snapshot, creator.signed("timestamp", snapshot))
    creator.check("nothing was changed", 0, "checked 1 release", "alpha")


def renew_expired(publisher: Publisher) -> None:
    """Expired files can still be replaced by those who sign them."""
    registry, work = publisher.registry, publisher.work
    past = {"expires": "2020-01-01T00:00:00Z"}
    publisher.change("alpha", "release", publisher.package("alpha"))
    registry.extra["root"] = past
    publisher.environment["ELISAPKG_TRUST_STATE"] = str(work / "home" / "other-state")
    publisher.publish_registry()
    publisher.run("trust an old root", 0, "trusted registry main", "registry", "trust", "main", registry.trust("old", root_only=True) / "root.json")
    publisher.run("an expired root", 5, "`root.json` has expired", "registry", "snapshot", "main", "registry", work / "refused")
    prepared, root = publisher.new_file(), publisher.new_file()
    publisher.run("renew an expired root", 0, "prepared root 2", "registry", "root", "main", "registry", prepared)
    publisher.run("sign the renewed root", 0, "signed root 2", "registry", "sign", "main", "registry", prepared, publisher.signature(prepared, role="root"), root)
    publisher.run("store the renewed root", 0, "2.root.json", "registry", "update", "main", "registry", root)
    publisher.run("the renewed registry", 0, "checked 1 release", "registry", "check", "main", "registry", "alpha")

    # The fixture writes no second root, but the client has kept it by now.
    content = json.loads(registry.published["alpha"])["signed"] | past
    registry.published["alpha"] = json.dumps({"signed": content, "signatures": [registry.signers["alpha"][0].sign(content)]}).encode()
    for role in ("timestamp", "snapshot"):
        registry.versions[role] += 1
    publisher.publish_registry()
    publisher.run("an expired list", 5, ".package-alpha.json` has expired", "registry", "check", "main", "registry", "alpha")
    third = Signer(work, "alpha-third")
    registry.signers["alpha"].append(third)
    prepared = publisher.prepare("renew an expired list", "renew", "alpha")
    publisher.accept("alpha", publisher.sign("sign the renewed list", "send it", "alpha", prepared, publisher.signature(prepared)))
    publisher.run("a renewed list", 0, "checked 1 release", "registry", "check", "main", "registry", "alpha")

    # A role that needs two signatures still does after its keys change.
    registry.threshold = 2
    registry.published.clear()
    registry.packages["alpha"] = {}
    registry.versions.update(alpha=20, beta=20, targets=20, snapshot=20, timestamp=20)
    publisher.publish_registry()
    prepared = publisher.new_file()
    publisher.run("one key of three", 0, "prepared targets 21", "registry", "remove-key", "main", "registry", prepared, "package-alpha", third.identifier)
    role = json.loads(prepared.read_bytes())["delegations"]["roles"][0]
    assert role["threshold"] == 2 and role["keyids"] == [signer.identifier for signer in registry.signers["alpha"][:2]], role
    registry.signers["alpha"].pop()
    registry.versions.update(targets=30, snapshot=30, timestamp=30)
    publisher.publish_registry()
    publisher.run("one key of two", 2, "too few keys left", "registry", "remove-key", "main", "registry", work / "refused", "package-alpha", registry.signers["alpha"][0].identifier)


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-keys-", dir=ROOT / "build") as raw:
        creator = Creator(Path(raw).resolve())
        create_root(creator)
        create_registry(creator)
        creator.update("add alpha", creator.signed("targets", "alpha", creator.public("alpha")))
        creator.update("the first release", *creator.release("alpha", "0.1.0"))
        change_registry_keys(creator)
        change_package_keys(creator)
        refuse_updates(creator)
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-keys-", dir=ROOT / "build") as raw:
        renew_expired(Publisher(Path(raw).resolve()))
    print("TUF keys regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
