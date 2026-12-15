#!/usr/bin/env python3
"""Run a signed registry with `elisapkg registry` alone.

A publisher's signed list becomes part of the registry through a snapshot, a
timestamp and `update`. Clients must accept every result, and a refused update
must leave every file of the registry as it was.
"""

from __future__ import annotations

from pathlib import Path
import tempfile

from publisher_regression import ROOT, Publisher


class Operator:
    def __init__(self, publisher: Publisher) -> None:
        self.publisher = publisher
        self.folder = publisher.work / "registry"

    def files(self) -> dict[str, bytes]:
        return {str(path.relative_to(self.folder)): path.read_bytes() for path in sorted(self.folder.rglob("*")) if path.is_file()}

    def signed(self, kind: str, *arguments: object) -> Path:
        """Prepare the next snapshot or timestamp, and sign it."""
        prepared, output = self.publisher.new_file(), self.publisher.new_file()
        self.publisher.run(f"prepare a {kind}", 0, f"prepared {kind} ", "registry", kind, "main", "registry", prepared, *arguments)
        signature = self.publisher.signature(prepared, role=kind)
        self.publisher.run(f"sign a {kind}", 0, f"signed {kind} ", "registry", "sign", "main", "registry", prepared, signature, output)
        return output

    def update(self, description: str, *files: Path) -> None:
        self.publisher.run(description, 0, "updated registry main", "registry", "update", "main", "registry", *files)

    def refused(self, description: str, status: int, text: str, action: str, *arguments: object) -> None:
        before = self.files()
        shown = self.publisher.run(description, status, text, "registry", action, "main", "registry", *arguments)
        assert shown == "" and self.files() == before, description

    def check(self, description: str, text: str, *packages: str) -> None:
        self.publisher.run(description, 0, text, "registry", "check", "main", "registry", *packages)


def release(publisher: Publisher, package: str, version: str) -> tuple[Path, Path]:
    """A signed list with one more release, and the release's archive."""
    archive = publisher.package(package, version)
    prepared = publisher.prepare(f"release {package} {version}", "release", archive)
    return publisher.sign(f"sign {package} {version}", "send it", package, prepared, publisher.signature(prepared)), archive


def check_updates(publisher: Publisher, operator: Operator) -> None:
    alpha, alpha_archive = release(publisher, "alpha", "0.1.0")
    beta, beta_archive = release(publisher, "beta", "0.1.0")
    snapshot = operator.signed("snapshot", alpha, beta)
    timestamp = operator.signed("timestamp", snapshot)
    operator.refused("no timestamp", 5, "`timestamp.json` is missing", "update", snapshot, alpha, beta, alpha_archive, beta_archive)
    operator.refused("no snapshot", 5, "`2.snapshot.json` is not the file", "update", timestamp, alpha, beta, alpha_archive, beta_archive)
    operator.refused("a missing list", 5, "`2.package-beta.json` is missing", "update", timestamp, snapshot, alpha, alpha_archive, beta_archive)
    operator.refused("a missing archive", 4, "the archive of beta 0.1.0 is needed too", "update", timestamp, snapshot, alpha, beta, alpha_archive)
    other = publisher.package("gamma")
    operator.refused("a file of something else", 2, f"refers to `{other}`", "update", timestamp, snapshot, alpha, beta, alpha_archive, beta_archive, other)
    operator.refused("a file that does not exist", 4, "cannot read `missing`", "update", timestamp, "missing")
    changed = publisher.new_file()
    changed.write_bytes(beta_archive.read_bytes()[:-1] + b"x")
    operator.refused("a changed archive", 4, "beta 0.1.0 is needed too", "update", timestamp, snapshot, alpha, beta, alpha_archive, changed)

    # An update may stop between two files, and is then repeated. A file with
    # the right name and other content is never replaced.
    operator.check("before the update", "checked 0 releases of 1 package", "alpha")
    stored = operator.folder / "2.package-alpha.json"
    stored.write_bytes(b"other")
    publisher.run("other content", 7, "or it exists with other content", "registry", "update", "main", "registry", timestamp, snapshot, alpha, beta, alpha_archive, beta_archive)
    assert stored.read_bytes() == b"other", "a file of the registry was replaced"
    operator.check("a stopped update", "checked 0 releases of 1 package", "alpha")
    stored.write_bytes(alpha.read_bytes())
    operator.update("two packages at once", beta_archive, alpha, timestamp, snapshot, beta, alpha_archive)
    operator.check("after the update", "checked 2 releases of 2 packages", "alpha", "beta")
    operator.refused("the same update again", 5, "`timestamp.json` does not have the version number", "update", timestamp)

    # The archive of an earlier release is in the registry already.
    newer, newer_archive = release(publisher, "alpha", "0.2.0")
    snapshot = operator.signed("snapshot", newer)
    operator.update("a second release", newer, newer_archive, snapshot, operator.signed("timestamp", snapshot))
    operator.check("two releases", "checked 2 releases of 1 package", "alpha")


def check_preparation(publisher: Publisher, operator: Operator) -> None:
    """What cannot be put in a snapshot or timestamp, or signed."""
    output = publisher.work / "refused"
    listed, _ = release(publisher, "alpha", "0.3.0")
    other, _ = release(publisher, "alpha", "0.4.0")
    operator.refused("the same package twice", 5, f"`{other}` does not have the version number", "snapshot", output, listed, other)
    unsigned = publisher.new_file()
    unsigned.write_bytes(b'{"signatures":[],"signed":' + publisher.prepare("prepare", "release", publisher.package("alpha", "0.5.0")).read_bytes() + b"}")
    operator.refused("a list without signatures", 5, "does not have enough valid signatures", "snapshot", output, unsigned)
    text = publisher.new_file()
    text.write_text("no list")
    operator.refused("a file that is no list", 5, "is not the release list of a package", "snapshot", output, text)
    operator.refused("a list as a snapshot", 5, "is malformed", "timestamp", output, listed)

    snapshot = operator.signed("snapshot", listed)
    prepared = publisher.new_file()
    publisher.run("prepare a timestamp", 0, "valid until", "registry", "timestamp", "main", "registry", prepared, snapshot)
    operator.refused("another role's key", 5, "by a key of `main`", "sign", prepared, publisher.signature(prepared, role="snapshot"), output)
    operator.refused("a list without its package", 2, "not a root, a list of packages, a snapshot or a timestamp", "sign", listed, publisher.signature(prepared, role="timestamp"), output)
    operator.refused("an output that exists", 2, "already exists", "timestamp", prepared, snapshot)
    operator.update("only a new timestamp", operator.signed("timestamp"))
    operator.refused("a timestamp from before an update", 5, "does not have the version number", "sign", prepared, publisher.signature(prepared, role="timestamp"), output)
    assert not output.exists()


def check_renewal(publisher: Publisher) -> None:
    """Files that have expired are renewed, which clients could not do."""
    registry = publisher.registry
    for role in ("timestamp", "snapshot"):
        registry.versions[role] += 10
    registry.versions.update(alpha=10, beta=10)
    registry.extra["timestamp"] = {"expires": "2020-01-01T00:00:00Z"}
    publisher.publish_registry()
    operator = Operator(publisher)
    operator.refused("an expired registry", 5, "`timestamp.json` has expired", "check")
    operator.update("a new timestamp", operator.signed("timestamp"))
    operator.check("a renewed timestamp", "is valid")

    registry.extra["snapshot"] = registry.extra["timestamp"]
    for role in ("timestamp", "snapshot"):
        registry.versions[role] += 10
    publisher.publish_registry()
    operator.refused("an expired snapshot", 5, "`snapshot.json` has expired", "timestamp", publisher.work / "refused")
    snapshot = operator.signed("snapshot")
    operator.update("a new snapshot", snapshot, operator.signed("timestamp", snapshot))
    operator.check("a renewed snapshot", "is valid")

    # The list of packages is not the operator's to renew here.
    registry.extra["targets"] = registry.extra["timestamp"]
    for role in ("timestamp", "snapshot", "targets"):
        registry.versions[role] += 10
    publisher.publish_registry()
    operator.refused("an expired list of packages", 5, "`targets.json` has expired", "timestamp", publisher.work / "refused")


def main() -> int:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-operator-", dir=ROOT / "build") as raw:
        publisher = Publisher(Path(raw).resolve())
        operator = Operator(publisher)
        check_updates(publisher, operator)
        check_preparation(publisher, operator)
        check_renewal(publisher)
    print("TUF operator regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
