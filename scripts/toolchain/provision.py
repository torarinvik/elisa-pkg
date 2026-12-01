"""Supply LLVM, Go and Z3 for building an Elisa compiler on a Linux host.

LLVM comes from apt.llvm.org. Its signing key must have the fingerprint the
LLVM project publishes before apt trusts it. Go and Z3 are release archives
pinned by SHA-256 and unpacked into the bootstrap work directory, so the
host's own Go and Z3 stay untouched. Without provisioning, the same tools are
looked up on the host.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import urlopen
import zipfile

from toolchain.verified_download import copy_verified

LLVM_MAJOR = "23"
LLVM_KEY_URL = "https://apt.llvm.org/llvm-snapshot.gpg.key"
LLVM_KEY_FINGERPRINT = "6084F3CF814B57C1CF12EFD515CF4D18AF4F7421"
LLVM_KEYRING = Path("/etc/apt/keyrings/apt.llvm.org.asc")
APT_SOURCE_FILES = (Path("/etc/apt/sources.list"), Path("/etc/apt/sources.list.d"))
BASE_PACKAGES = ("build-essential", "ca-certificates", "git", "gnupg", "python3")
MAX_ARCHIVE_BYTES = 512 * 1024 ** 2
MAX_KEY_BYTES = 64 * 1024
MINIMUM_Z3_MAJOR = 5


@dataclass(frozen=True)
class Release:
    """A release archive and the SHA-256 its publisher lists for it."""

    url: str
    sha256: str


# The versions the compiler's tools/remote/setup_host.sh installs, with the
# digests that go.dev/dl and the Z3 GitHub release publish.
GO_RELEASES = {
    "x86_64": Release(
        "https://go.dev/dl/go1.27.1.linux-amd64.tar.gz",
        "63d339f0da5ab53635a56f2490a7984dfe12dfcff22ad749f63edaf590168445",
    ),
    "aarch64": Release(
        "https://go.dev/dl/go1.27.1.linux-arm64.tar.gz",
        "3450b45a3f9ee8568792736a5c5e70a1f2e9b36c35a8f74958c03e51d7d92bec",
    ),
}
Z3_RELEASES = {
    "x86_64": Release(
        "https://github.com/Z3Prover/z3/releases/download/z3-5.1.0/z3-5.1.0-x64-glibc-2.39.zip",
        "f47be8d27d3230e823bf1eeede2fe0abaca55bb78d0b59974370e6689a92284a",
    ),
    "aarch64": Release(
        "https://github.com/Z3Prover/z3/releases/download/z3-5.1.0/z3-5.1.0-arm64-glibc-2.38.zip",
        "2832cfd43c6862fbaf78834b5f1e35d031b4a87e85456b696c1c6f609cd5609e",
    ),
}


@dataclass(frozen=True)
class HostTools:
    """Absolute paths of the tools a source build runs."""

    llvm_config: Path
    llvm_bin: Path
    go: Path
    z3: Path


def machine() -> str:
    """Name this host's CPU the way Linux does (`x86_64`, `aarch64`)."""
    name = platform.machine()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(name, name)


def host_tools(work: Path, llvm_major: str, provision: bool) -> HostTools:
    """Find LLVM, Go and Z3, installing the missing ones first when `provision` is set."""
    if platform.system() != "Linux" or machine() not in GO_RELEASES:
        raise ValueError(
            "bootstrap builds Linux x64 and arm64 toolchains; on other hosts install the "
            "compiler with its scripts/install_stage1.sh and use `pack`"
        )
    tools = work / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    if provision:
        if find_llvm_config(llvm_major) is None:
            install_llvm(llvm_major)
        if not (tools / "go/bin/go").is_file():
            install_go(GO_RELEASES[machine()], tools)
        if not (tools / "bin/z3").is_file():
            install_z3(Z3_RELEASES[machine()], tools)
    llvm_config = find_llvm_config(llvm_major)
    go = first_executable(tools / "go/bin/go", shutil.which("go"))
    z3 = first_executable(tools / "bin/z3", shutil.which("z3"))
    missing = [name for name, path in (
        (f"LLVM {llvm_major} (llvm-{llvm_major}-dev, clang-{llvm_major}, lld-{llvm_major})", llvm_config),
        ("Go", go),
        (f"Z3 {MINIMUM_Z3_MAJOR} or later", z3),
    ) if path is None]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}; rerun with --provision to install them")
    require_z3_version(z3)
    return HostTools(llvm_config, Path(run_text([str(llvm_config), "--bindir"])), go, z3)


def first_executable(*candidates: object) -> Path | None:
    return next((Path(str(candidate)).resolve() for candidate in candidates
                 if candidate and os.access(str(candidate), os.X_OK)), None)


def find_llvm_config(major: str) -> Path | None:
    """Return the llvm-config of LLVM `major`, preferring an explicit LLVM_CONFIG."""
    candidates = (os.environ.get("LLVM_CONFIG"), f"/usr/lib/llvm-{major}/bin/llvm-config",
                  shutil.which(f"llvm-config-{major}"))
    for candidate in candidates:
        if candidate and os.access(candidate, os.X_OK):
            version = run_text([candidate, "--version"])
            if version.split(".")[0] == major:
                return Path(candidate).resolve()
    return None


def require_z3_version(z3: Path) -> None:
    # Z3 4.x makes contract-bearing compiles of the compiler many times slower.
    version = re.search(r"version (\d+)\.", run_text([str(z3), "--version"]))
    if version is None or int(version.group(1)) < MINIMUM_Z3_MAJOR:
        raise ValueError(f"{z3} is older than Z3 {MINIMUM_Z3_MAJOR}; rerun with --provision")


def install_llvm(major: str) -> None:
    """Install LLVM `major` and its clang and lld from apt.llvm.org on Debian or Ubuntu."""
    release = os_release()
    if "debian" not in (release.get("ID", ""), *release.get("ID_LIKE", "").split()):
        raise ValueError(f"--provision installs LLVM with apt on Debian and Ubuntu only; "
                         f"install LLVM {major} and set LLVM_CONFIG")
    codename = release.get("VERSION_CODENAME", "")
    if not re.fullmatch(r"[a-z]+", codename):
        raise ValueError("cannot read the distribution codename from /etc/os-release")
    suite = f"llvm-toolchain-{codename}-{major}"
    run_as_administrator(["apt-get", "update"])
    run_as_administrator(["apt-get", "install", "-y", *BASE_PACKAGES])
    if not apt_source_configured(suite):
        add_llvm_apt_source(codename, suite)
        run_as_administrator(["apt-get", "update"])
    run_as_administrator(["apt-get", "install", "-y", f"llvm-{major}-dev", f"clang-{major}",
                          f"lld-{major}", f"libpolly-{major}-dev"])
    # Stage0's native shims link -lLLVM-C, which Debian's single shared LLVM serves.
    library_directory = Path(f"/usr/lib/llvm-{major}/lib")
    if (library_directory / "libLLVM.so").exists() and not (library_directory / "libLLVM-C.so").exists():
        run_as_administrator(["ln", "-s", "libLLVM.so", str(library_directory / "libLLVM-C.so")])


def os_release() -> dict[str, str]:
    fields = {}
    for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator:
            fields[key] = value.strip().strip('"')
    return fields


def apt_source_configured(suite: str) -> bool:
    """Whether some apt source already names `suite` on apt.llvm.org (llvm.sh adds one)."""
    files = [path for location in APT_SOURCE_FILES
             for path in ([location] if location.is_file() else sorted(location.glob("*")))]
    return any("apt.llvm.org" in text and suite in text
               for text in (path.read_text(encoding="utf-8", errors="replace") for path in files
                            if path.is_file()))


def add_llvm_apt_source(codename: str, suite: str) -> None:
    with tempfile.TemporaryDirectory(prefix="elisa-llvm-key-") as raw:
        work = Path(raw)
        key = work / "apt.llvm.org.asc"
        with urlopen(LLVM_KEY_URL, timeout=30) as stream:
            key.write_bytes(stream.read(MAX_KEY_BYTES + 1))
        if key.stat().st_size > MAX_KEY_BYTES:
            raise ValueError(f"{LLVM_KEY_URL} is larger than an OpenPGP key")
        primary = primary_key_fingerprints(key, work / "gnupg")
        if primary != [LLVM_KEY_FINGERPRINT]:
            raise ValueError(f"apt.llvm.org key fingerprint {primary} is not {LLVM_KEY_FINGERPRINT}")
        source = work / f"{suite}.list"
        source.write_text(f"deb [signed-by={LLVM_KEYRING}] https://apt.llvm.org/{codename}/ "
                          f"{suite} main\n", encoding="utf-8")
        run_as_administrator(["install", "-D", "-m", "0644", str(key), str(LLVM_KEYRING)])
        run_as_administrator(["install", "-m", "0644", str(source),
                              f"/etc/apt/sources.list.d/{suite}.list"])


def primary_key_fingerprints(key: Path, home: Path) -> list[str]:
    """Return the fingerprint of each primary key in an armored OpenPGP key file."""
    home.mkdir(mode=0o700)
    return primary_fingerprints(run_text(["gpg", "--homedir", str(home), "--batch",
                                          "--with-colons", "--show-keys", str(key)]))


def primary_fingerprints(listing: str) -> list[str]:
    """Read primary-key fingerprints from `gpg --with-colons` output.

    A `fpr` record names the key of the record before it, so only the ones
    that follow a `pub` record belong to primary keys rather than subkeys.
    """
    records = [line.split(":") for line in listing.splitlines()]
    return [fields[9] for previous, fields in zip([[""]] + records, records)
            if fields[0] == "fpr" and previous[0] == "pub" and len(fields) > 9]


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


def run_as_administrator(command: list[str]) -> None:
    """Run a system change as root, through sudo when needed.

    System files get the usual 022 umask rather than the installer's private 077.
    """
    administrator = [] if os.geteuid() == 0 else ["sudo"]
    subprocess.run(administrator + command, check=True, preexec_fn=lambda: os.umask(0o022),
                   env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"))


def run_text(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()
