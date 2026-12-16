#!/usr/bin/env python3
"""`elisapkg cache gc` removes what a project no longer uses, and nothing else."""

from __future__ import annotations

from pathlib import Path
import tempfile

from fetch_regression import Fetching, library
from fixtures import ROOT
from registry_fixture import needs


def files(client: Fetching) -> set[Path]:
    """Every file below the cache."""
    return {path for path in (client.project / ".elisapkg/cache").rglob("*") if path.is_file()}


def keeps(client: Fetching, description: str, status: int, text: str, *arguments: str) -> None:
    """The command ends as described, and leaves every cached file alone."""
    before = files(client)
    client.run(description, status, text, *arguments)
    assert files(client) == before, f"{description}: the cache changed"


def check_unsafe_trust_folder(client: Fetching) -> None:
    """The message blames the folder, not the registry's name."""
    root = client.registry.trust("enrolled", root_only=True) / "root.json"
    client.trust.chmod(0o777)
    client.run("a trust folder others can change", 7, "registry `primary`: there is no safe folder for its trust files", "registry", "trust", "primary", root)
    client.trust.chmod(0o700)


def check_registry_files(client: Fetching) -> None:
    library("beta", "1.0.0", "40")
    library("alpha", "1.0.0", "Beta::answer() + 2", beta="^1.0.0")
    library("alpha", "1.1.0", "7")
    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary")}, "beta": {"1.0.0": {}}})
    client.run("trust the registry", 0, "primary", "registry", "trust", "primary", client.registry.trust("enrolled", root_only=True) / "root.json")
    client.run("no lockfile", 3, "elisapkg.lock", "cache", "gc")
    client.run("resolve", 0, "resolved demo", "resolve")
    client.run("no cache yet", 0, "the cache holds nothing unused", "cache", "gc")
    client.run("fetch", 0, "alpha 1.0.0", "fetch")
    keeps(client, "everything is in use", 0, "the cache holds nothing unused", "cache", "gc")

    client.publish({"alpha": {"1.0.0": needs("beta", "^1.0.0", "primary"), "1.1.0": {}}, "beta": {"1.0.0": {}}})
    client.run("update", 0, "", "update")
    client.run("fetch the newer release", 0, "alpha 1.1.0", "fetch")
    unused = {client.blob("alpha", "1.0.0"), client.blob("beta", "1.0.0")}
    for blob in unused:
        keeps(client, "only list", 0, str(blob.relative_to(client.project)), "cache", "gc", "--dry-run")
    keeps(client, "count", 0, "would remove 2 unused files from the cache, ", "cache", "gc", "--dry-run")
    before = files(client)
    client.run("remove", 0, "removed 2 unused files from the cache, ", "cache", "gc")
    assert before - files(client) == unused, "other files were removed"
    client.away("the project still runs", 7, "", "run", "--frozen")


def check_other_files(client: Fetching) -> None:
    """Records go with their archive; evidence and foreign files stay."""
    used = client.blob("alpha", "1.1.0")
    store, old, other = used.parent.parent, "a" * 64, "b" * 64
    stale = [store / f"aa/{old}", store / f"aa/{old}.sig", store / f"aa/{old}.{other}.receipt", Path(f"{used}.{old}.receipt")]
    foreign = [store / "aa/notes.txt", store / f"aa/{old}.txt", store / f"aa/{old}.{other}", store / f"aa/{old.upper()}", store / "other/file", store.parent / f"quarantine/{old}.invalid", store / f"cc/{other}/file"]
    for path in stale + foreign:
        path.parent.mkdir(parents=True, exist_ok=True)
        # On a disk that ignores case, two of these names are one file.
        if not path.exists():
            path.write_text("content", encoding="utf-8")
    outside = client.work / "outside"
    outside.write_text("content", encoding="utf-8")
    (store / f"cc/{old}").symlink_to(outside)
    client.run("remove records", 0, "removed 4 unused files from the cache, 1 KiB", "cache", "gc")
    assert not any(path.exists() for path in stale), "a stale record is left"
    # The upper-case name is checked only where it was a file of its own.
    assert all(path.exists() for path in foreign if path.name != old.upper()), "a foreign file was removed"
    assert outside.exists() and (store / f"cc/{old}").is_symlink(), "a link was followed or removed"


def check_refusals(client: Fetching) -> None:
    client.run("leave one to find", 0, "", "fetch")
    stale = client.blob("alpha", "1.0.0")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("content", encoding="utf-8")
    client.asks_for(alpha="^1.1.0")
    keeps(client, "the lock is out of date", 3, "elisapkg.lock", "cache", "gc")
    client.asks_for(alpha="^1.0.0")
    keeps(client, "an unknown option", 2, "unexpected argument `--all`", "cache", "gc", "--all")
    store, moved = client.project / ".elisapkg/cache/sha256", client.work / "moved"
    store.rename(moved)
    store.symlink_to(moved, target_is_directory=True)
    client.run("the cache is a link", 7, "nothing was removed", "cache", "gc")
    assert (moved / stale.parent.name / stale.name).exists(), "a file behind a link was removed"
    store.unlink()
    moved.rename(store)
    client.run("the link is gone", 0, "removed 1 unused file from the cache", "cache", "gc")


def check_package_archive(client: Fetching) -> None:
    """The archive of the last `package` stays, and the one before it goes."""
    client.run("package", 0, "", "package")
    keeps(client, "the package is in use", 0, "the cache holds nothing unused", "cache", "gc")
    (client.project / "src/main.elisa").write_text("def main() -> i64:\n    Alpha::answer() + 1\n", encoding="utf-8")
    client.run("package again", 0, "", "package")
    client.run("remove the older package", 0, "removed 1 unused file from the cache", "cache", "gc")
    client.run("the newer one is whole", 0, "archive and receipt verified", "cache", "verify")


def main() -> None:
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-cache-", dir=ROOT / "build") as temporary:
        client = Fetching(Path(temporary).resolve())
        check_unsafe_trust_folder(client)
        check_registry_files(client)
        check_other_files(client)
        check_refusals(client)
        check_package_archive(client)
    print("cache collection regression passed")


if __name__ == "__main__":
    main()
