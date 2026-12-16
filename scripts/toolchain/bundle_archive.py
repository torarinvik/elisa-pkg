"""Write and read the archives that toolchain bundles are distributed as."""

import hashlib
import os
import shutil
import tarfile
import tempfile
from pathlib import Path

from toolchain.bundle_layout import compiler_parts, host_tag, manager_name, required_files

MAX_BYTES = 1024 ** 3


def extract_bundle(archive, destination):
    seen = set()
    total = 0
    with tarfile.open(archive, "r:gz") as bundle:
        for entry in bundle:
            path = Path(entry.name)
            if path.is_absolute() or not path.parts or ".." in path.parts or path in seen:
                raise ValueError(f"invalid or duplicate bundle path {entry.name!r}")
            seen.add(path)
            target = destination / path
            if entry.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not entry.isfile():
                raise ValueError(f"unsupported bundle entry {entry.name!r}")
            total += entry.size
            if total > MAX_BYTES:
                raise ValueError("unpacked bundle exceeds the 1 GiB size limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(entry) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
            target.chmod(0o755 if entry.mode & 0o111 else 0o644)

    tag = (destination / "PLATFORM").read_text(encoding="ascii").strip()
    if tag != host_tag():
        raise ValueError(f"bundle targets {tag!r}, this host is {host_tag()!r}")
    for relative in required_files():
        path = destination / relative
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"bundle is missing {relative}")
        if not relative.endswith((".o", ".json")) and not os.access(path, os.X_OK):
            raise ValueError(f"bundle entry is not executable {relative}")


def without_owner(entry):
    """Leave the name of whoever packs a bundle out of it."""
    entry.uid = entry.gid = 0
    entry.uname = entry.gname = ""
    return entry


def pack(snapshot, manager, output):
    if snapshot.resolve() in output.resolve().parents:
        raise ValueError("write the bundle outside the compiler snapshot")
    with tempfile.TemporaryDirectory(prefix=".elisa-bundle-", dir=output.parent) as work:
        archive = Path(work) / "bundle.tar.gz"
        platform_file = Path(work) / "PLATFORM"
        platform_file.write_text(host_tag() + "\n", encoding="ascii")
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(platform_file, arcname="PLATFORM", filter=without_owner)
            bundle.add(manager, arcname=f"bin/{manager_name()}", filter=without_owner)
            for part, name in compiler_parts(snapshot):
                bundle.add(part, arcname=f"compiler{name}", filter=without_owner)
        # Check the same artifact format and limits consumers use.
        validation = Path(work) / "validation"
        validation.mkdir()
        extract_bundle(archive, validation)
        digest = hashlib.sha256()
        with archive.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        os.link(archive, output)
    print(f"{digest.hexdigest()}  {output}")
    return digest.hexdigest()
