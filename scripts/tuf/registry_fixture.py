"""A whole signed registry with one package, written as a folder of files."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil

from fixtures import Signer, described, root_for, signed


class Registry:
    """A registry in memory. `publish` signs it and writes versioned files."""

    def __init__(self, work: Path) -> None:
        self.work = work
        self.signers = {name: [Signer(work, name)] for name in ("root", "timestamp", "snapshot", "targets", "alpha")}
        self.versions = {"root": 1, "timestamp": 1, "snapshot": 1, "targets": 1, "alpha": 1}
        self.releases = ["1.0.0"]
        self.extra: dict[str, dict[str, object]] = {}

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
        targets = {}
        for release in self.releases:
            digest = "ab" * 32
            details = {"schema-version": 1, "registry": "main", "package": "alpha", "version": release, "dependencies": [], "elisa": ">=0.1.0", "archive-format": "ustar-v1", "status": "published"}
            targets[f"packages/alpha/{release}/{digest}.tar"] = {"length": 10, "hashes": {"sha256": digest}, "custom": {"elisapkg": details}}
        alpha = self.write(folder, f"{version['alpha']}.package-alpha.json", "alpha", signed("targets", version["alpha"], targets=targets))
        role = {"name": "package-alpha", "keyids": [signer.identifier for signer in self.signers["alpha"]], "threshold": 1, "terminating": True, "paths": ["packages/alpha/*/*.tar"]}
        delegations = {"keys": {signer.identifier: signer.key for signer in self.signers["alpha"]}, "roles": [role]}
        listed = self.write(folder, f"{version['targets']}.targets.json", "targets", signed("targets", version["targets"], targets={}, delegations=delegations))
        meta = {"targets.json": described(listed, version["targets"]), "package-alpha.json": described(alpha, version["alpha"])}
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
