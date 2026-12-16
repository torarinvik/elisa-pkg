"""A whole signed registry, written as a folder of files."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import shutil

from fixtures import Signer, described, root_for, signed


# The archives of releases that a test really fetches, by package and version.
ARCHIVES: dict[tuple[str, str], bytes] = {}


def digest_of(package: str, version: str) -> str:
    if (package, version) in ARCHIVES:
        return hashlib.sha256(ARCHIVES[package, version]).hexdigest()
    return hashlib.sha256(f"{package} {version}".encode()).hexdigest()


def target_path(package: str, version: str) -> str:
    return f"packages/{package}/{version}/{digest_of(package, version)}.tar"


def target(package: str, version: str, changes: dict[str, object]) -> dict[str, object]:
    details = {"schema-version": 1, "registry": "main", "package": package, "version": version, "dependencies": [], "elisa": ">=0.1.0", "archive-format": "ustar-v1", "status": "published", **changes}
    return {"length": len(ARCHIVES.get((package, version), bytes(2048))), "hashes": {"sha256": digest_of(package, version)}, "custom": {"elisapkg": details}}


def needs(package: str, requirement: str, registry: str = "main") -> dict[str, object]:
    """What a release that depends on one package declares."""
    return {"dependencies": [{"registry": registry, "package": package, "requirement": requirement}]}


class Registry:
    """A registry in memory. `publish` signs it and writes versioned files."""

    def __init__(self, work: Path) -> None:
        self.work = work
        self.signers = {name: [Signer(work, name)] for name in ("root", "timestamp", "snapshot", "targets", "alpha")}
        self.versions = {"root": 1, "timestamp": 1, "snapshot": 1, "targets": 1, "alpha": 1}
        # Versions by package, with what differs from an ordinary release.
        self.packages: dict[str, dict[str, dict[str, object]]] = {"alpha": {"1.0.0": {}}}
        self.extra: dict[str, dict[str, object]] = {}
        # Release lists that a publisher made and signed, by package.
        self.published: dict[str, bytes] = {}
        # How many of a package's keys have to sign its list.
        self.threshold = 1

    def copy(self) -> "Registry":
        return copy.deepcopy(self)

    def root(self) -> dict[str, object]:
        roles = ("root", "timestamp", "snapshot", "targets")
        content = root_for([signer for role in roles for signer in self.signers[role]], 1, self.versions["root"])
        for role in roles:
            content["roles"][role]["keyids"] = [signer.identifier for signer in self.signers[role]]
        return {**content, **self.extra.get("root", {})}

    def write(self, folder: Path, name: str, role: str, content: dict[str, object]) -> Path:
        path = folder / name
        content = {**content, **self.extra.get(role, {})}
        path.write_text(json.dumps({"signed": content, "signatures": [signer.sign(content) for signer in self.signers[role]]}), encoding="utf-8")
        return path

    def publish(self, name: str, earlier_roots: tuple[tuple[dict[str, object], list[Signer]], ...] = ()) -> Path:
        folder = self.work / name
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for content, signers in earlier_roots:
            (folder / f"{content['version']}.root.json").write_text(json.dumps({"signed": content, "signatures": [signer.sign(content) for signer in signers]}), encoding="utf-8")
        version = self.versions
        meta, roles = {}, []
        for package, releases in self.packages.items():
            number = version.get(package, 1)
            targets = {target_path(package, release): target(package, release, changes) for release, changes in releases.items()}
            # One key signs every package here; the roles are still separate.
            path = self.write(folder, f"{number}.package-{package}.json", "alpha", signed("targets", number, targets=targets))
            if package in self.published:
                path.write_bytes(self.published[package])
            meta[f"package-{package}.json"] = described(path, number)
            roles.append({"name": f"package-{package}", "keyids": [signer.identifier for signer in self.signers["alpha"]], "threshold": self.threshold, "terminating": True, "paths": [f"packages/{package}/*/*.tar"]})
        delegations = {"keys": {signer.identifier: signer.key for signer in self.signers["alpha"]}, "roles": roles}
        listed = self.write(folder, f"{version['targets']}.targets.json", "targets", signed("targets", version["targets"], targets={}, delegations=delegations))
        meta["targets.json"] = described(listed, version["targets"])
        snapshot = self.write(folder, f"{version['snapshot']}.snapshot.json", "snapshot", signed("snapshot", version["snapshot"], meta=meta))
        self.write(folder, "timestamp.json", "timestamp", signed("timestamp", version["timestamp"], meta={"snapshot.json": described(snapshot, version["snapshot"])}))
        return folder

    def trust(self, name: str, root_only: bool = False) -> Path:
        """What a client holds after refreshing from this registry."""
        source = self.publish(f"{name}-source")
        folder = self.work / name
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        self.write(folder, "root.json", "root", self.root())
        if not root_only:
            shutil.copy(source / "timestamp.json", folder / "timestamp.json")
            shutil.copy(source / f"{self.versions['snapshot']}.snapshot.json", folder / "snapshot.json")
        return folder
