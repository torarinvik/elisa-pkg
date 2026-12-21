"""Supply LLVM, Go and Z3 for building an Elisa compiler on a Linux or macOS host.

LLVM is chosen and installed by `toolchain.llvm`. Go and Z3 are release
archives pinned by SHA-256 and unpacked into the bootstrap work directory, so
the host's own Go and Z3 stay untouched. Only Linux hosts are provisioned.
Without provisioning, and always on macOS, the same tools are looked up on the
host.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import tarfile
import tempfile
import zipfile

from toolchain import llvm
from toolchain.verified_download import copy_verified

MAX_ARCHIVE_BYTES = 512 * 1024 ** 2
MINIMUM_Z3_MAJOR = 5


@dataclass(frozen=True)
class Release:
    """A release archive and the SHA-256 its publisher lists for it."""

    url: str
    sha256: str


# The newest Go and Z3 releases, with the digests that go.dev/dl and the Z3
# GitHub release publish. Every host builds with the same Go and Z3, so
# update both machines' archives together.
GO_RELEASES = {
    "x86_64": Release(
        "https://go.dev/dl/go1.27.4.linux-amd64.tar.gz",
        "7226736c2339719cda28fbf3a54d71aa63bcefe376e98cef00034268dab24840",
    ),
    "aarch64": Release(
        "https://go.dev/dl/go1.27.4.linux-arm64.tar.gz",
        "3392582988a273a87ab5043ee1b2c9c17a2c3c00580bf9326c47a2e0aaaeac92",
    ),
}
Z3_RELEASES = {
    "x86_64": Release(
        "https://github.com/Z3Prover/z3/releases/download/z3-5.4.1/z3-5.4.1-x64-glibc-2.39.zip",
        "b548bac48ef2452b4e09ea2945cf4b011d5f43fcf39e4799df268ee7e0769d85",
    ),
    "aarch64": Release(
        "https://github.com/Z3Prover/z3/releases/download/z3-5.4.1/z3-5.4.1-arm64-glibc-2.38.zip",
        "9e8f781f15a423ede5bd491b665966dbb607d9f9c4f9f9b502116f271d1b050f",
    ),
}


@dataclass(frozen=True)
class HostTools:
    """Absolute paths of the tools a source build runs."""

    llvm_config: Path
    llvm_bin: Path
    llvm_version: str
    go: Path
    z3: Path


def machine() -> str:
    """Name this host's CPU the way Linux does (`x86_64`, `aarch64`)."""
    name = platform.machine()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(name, name)


def can_provision() -> bool:
    """Whether `--provision` has tools for this host: only Linux x64 and arm64."""
    return platform.system() == "Linux" and machine() in GO_RELEASES


def missing_tools_hint() -> str:
    """How to get missing build tools on this host."""
    return ("rerun with --provision to install them" if can_provision()
            else "install them, for example with `brew install llvm go z3`")


def host_tools(work: Path, llvm_major: str | None, provision: bool) -> HostTools:
    """Find LLVM, Go and Z3, installing the missing ones first when `provision` is set.

    LLVM is LLVM_CONFIG when set, else the newest installed LLVM, of
    `llvm_major` when given. Provisioning installs the newest stable LLVM first
    when no LLVM that new is installed. It downloads Linux releases, so other
    hosts, such as macOS, build with the tools already installed.
    """
    if platform.system() not in ("Linux", "Darwin"):
        raise ValueError("bootstrap builds toolchains on Linux and macOS; on Windows, build both "
                         "programs as docs/installation.md describes")
    if provision and not can_provision():
        raise ValueError("--provision installs tools on Linux x64 and arm64 only; "
                         f"leave it out and {missing_tools_hint()}")
    tools = work / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    if provision:
        llvm.provision_llvm(llvm_major)
        if not (tools / "go/bin/go").is_file():
            install_go(GO_RELEASES[machine()], tools)
        if not (tools / "bin/z3").is_file():
            install_z3(Z3_RELEASES[machine()], tools)
    llvm_config = llvm.select_llvm_config(llvm_major)
    go = first_executable(tools / "go/bin/go", shutil.which("go"))
    z3 = first_executable(tools / "bin/z3", shutil.which("z3"))
    missing = [name for name, path in (
        (f"LLVM {llvm_major}" if llvm_major else "LLVM", llvm_config),
        ("Go", go),
        (f"Z3 {MINIMUM_Z3_MAJOR} or later", z3),
    ) if path is None]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}; {missing_tools_hint()}")
    require_z3_version(z3)
    return HostTools(llvm_config, Path(llvm.command_output([str(llvm_config), "--bindir"])),
                     llvm.command_output([str(llvm_config), "--version"]), go, z3)


def first_executable(*candidates: object) -> Path | None:
    return next((Path(str(candidate)).resolve() for candidate in candidates
                 if candidate and os.access(str(candidate), os.X_OK)), None)


def require_z3_version(z3: Path) -> None:
    # Z3 4.x makes contract-bearing compiles of the compiler many times slower.
    version = re.search(r"version (\d+)\.", llvm.command_output([str(z3), "--version"]))
    if version is None or int(version.group(1)) < MINIMUM_Z3_MAJOR:
        raise ValueError(f"{z3} is older than Z3 {MINIMUM_Z3_MAJOR}; "
                         + ("rerun with --provision" if can_provision() else "install a newer one"))


def install_go(release: Release, tools: Path) -> None:
    """Unpack the pinned Go release as `tools/go`."""
    with tempfile.TemporaryDirectory(prefix=".go-", dir=tools) as raw:
        archive, unpacked = Path(raw) / "go.tar.gz", Path(raw) / "unpacked"
        copy_verified(release.url, archive, release.sha256, MAX_ARCHIVE_BYTES)
        extract_plain_tar(archive, unpacked)
        (unpacked / "go").rename(tools / "go")


def extract_plain_tar(archive: Path, destination: Path) -> None:
    """Extract a gzip tar that holds only regular files and directories below one root."""
    destination.mkdir()
    with tarfile.open(archive, "r:gz") as bundle:
        for entry in bundle:
            path = PurePosixPath(entry.name)
            if path.is_absolute() or ".." in path.parts or not path.parts:
                raise ValueError(f"unsafe archive path {entry.name!r} in {archive.name}")
            target = destination.joinpath(*path.parts)
            if entry.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif entry.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(0o755 if entry.mode & 0o111 else 0o644)
            else:
                raise ValueError(f"unsupported archive entry {entry.name!r} in {archive.name}")


def install_z3(release: Release, tools: Path) -> None:
    """Install the pinned Z3 release's standalone executable as `tools/bin/z3`."""
    with tempfile.TemporaryDirectory(prefix=".z3-", dir=tools) as raw:
        archive, staged = Path(raw) / "z3.zip", Path(raw) / "z3"
        copy_verified(release.url, archive, release.sha256, MAX_ARCHIVE_BYTES)
        with zipfile.ZipFile(archive) as bundle:
            members = [name for name in bundle.namelist()
                       if PurePosixPath(name).parts[1:] == ("bin", "z3")]
            if len(members) != 1:
                raise ValueError(f"{release.url} has no single <release>/bin/z3 executable")
            with bundle.open(members[0]) as source, staged.open("xb") as output:
                shutil.copyfileobj(source, output)
        staged.chmod(0o755)
        (tools / "bin").mkdir(exist_ok=True)
        staged.rename(tools / "bin/z3")
