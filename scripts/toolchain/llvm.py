"""Choose the LLVM an Elisa compiler builds against, and install it from apt.llvm.org.

The compiler always builds against the newest LLVM. Among installed LLVMs the
newest `--version` wins, the rule of the compiler's scripts/newest_llvm_config.sh.
Provisioning installs LLVM's newest stable release unless an LLVM at least that
new is installed already. apt.llvm.org's key must have the LLVM project's
published fingerprint before apt trusts it.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import urlopen

KEY_URL = "https://apt.llvm.org/llvm-snapshot.gpg.key"
KEY_FINGERPRINT = "6084F3CF814B57C1CF12EFD515CF4D18AF4F7421"
KEYRING = Path("/etc/apt/keyrings/apt.llvm.org.asc")
INSTALL_SCRIPT_URL = "https://apt.llvm.org/llvm.sh"
LATEST_RELEASE_URL = "https://api.github.com/repos/llvm/llvm-project/releases/latest"
APT_SOURCE_FILES = (Path("/etc/apt/sources.list"), Path("/etc/apt/sources.list.d"))
BASE_PACKAGES = ("build-essential", "ca-certificates", "git", "gnupg", "python3")
FIXED_LOCATIONS = ("/opt/homebrew/opt/llvm/bin/llvm-config", "/usr/local/opt/llvm/bin/llvm-config",
                   "/usr/lib/llvm-*/bin/llvm-config")
MAX_DOWNLOAD_BYTES = 1024 * 1024


def version_numbers(text: str) -> tuple[int, ...]:
    """`23.1.6` or `24.0.0git` as (23, 1, 6) or (24, 0, 0); () when it has no version."""
    leading = re.match(r"[0-9]+(?:\.[0-9]+)*", text.strip())
    return tuple(int(part) for part in leading.group().split(".")) if leading else ()


def installed_llvm_configs() -> list[tuple[tuple[int, ...], Path]]:
    """Every installed llvm-config with its version, newest first.

    The candidates are `llvm-config` and each `llvm-config-<major>` on PATH,
    Homebrew's llvm formula, and Debian and Ubuntu's /usr/lib/llvm-<major>.
    """
    path_directories = [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    names = ([os.path.join(entry, "llvm-config") for entry in path_directories]
             + [match for entry in path_directories for match in glob.glob(os.path.join(entry, "llvm-config-[0-9]*"))]
             + [match for pattern in FIXED_LOCATIONS for match in glob.glob(pattern)])
    found: dict[Path, tuple[int, ...]] = {}
    for name in names:
        if os.access(name, os.X_OK) and Path(name).resolve() not in found:
            result = subprocess.run([name, "--version"], capture_output=True, text=True)
            version = version_numbers(result.stdout) if result.returncode == 0 else ()
            if version:
                found[Path(name).resolve()] = version
    return sorted(((version, path) for path, version in found.items()), reverse=True)


def select_llvm_config(major: str | None) -> Path | None:
    """The llvm-config to build with: LLVM_CONFIG, else the newest installed (of `major`)."""
    explicit = os.environ.get("LLVM_CONFIG")
    if explicit:
        version = version_numbers(command_output([explicit, "--version"]))
        if major and version[:1] != (int(major),):
            raise ValueError(f"LLVM_CONFIG={explicit} is LLVM {version}, not LLVM {major}")
        return Path(explicit).resolve()
    return next((path for version, path in installed_llvm_configs()
                 if major is None or version[0] == int(major)), None)


def provision_llvm(major: str | None) -> None:
    """Install LLVM `major`, or the newest stable release when no LLVM that new is installed."""
    wanted = int(major) if major else newest_stable_major()
    installed = [version[0] for version, _ in installed_llvm_configs()]
    satisfied = wanted in installed if major else any(found >= wanted for found in installed)
    if not satisfied:
        install_llvm(str(wanted))


def newest_stable_major() -> int:
    """The major of LLVM's newest release that apt.llvm.org packages as a release branch."""
    with urlopen(INSTALL_SCRIPT_URL, timeout=30) as stream:
        script = stream.read(MAX_DOWNLOAD_BYTES).decode("utf-8", errors="replace")
    try:
        with urlopen(LATEST_RELEASE_URL, timeout=30) as stream:
            released = version_numbers(json.loads(stream.read(MAX_DOWNLOAD_BYTES))["tag_name"]
                                       .removeprefix("llvmorg-"))[:1]
    except (OSError, ValueError, KeyError, TypeError):
        released = ()
    return stable_major(script, released[0] if released else None)


def stable_major(install_script: str, released_major: int | None) -> int:
    """Read the newest packaged stable major from apt.llvm.org's llvm.sh.

    llvm.sh names its stable branch in CURRENT_LLVM_STABLE, which can trail a
    release by months. A release branch it lists (`LLVM_VERSION_PATTERNS[N]="-N"`)
    at or below LLVM's newest released major counts as stable too.
    """
    declared = re.search(r"^CURRENT_LLVM_STABLE=([0-9]+)$", install_script, re.MULTILINE)
    if declared is None:
        raise ValueError(f"{INSTALL_SCRIPT_URL} declares no CURRENT_LLVM_STABLE")
    branches = {int(number) for number in re.findall(
        r'^LLVM_VERSION_PATTERNS\[([0-9]+)\]="-\1"$', install_script, re.MULTILINE)}
    released = {branch for branch in branches if released_major is not None and branch <= released_major}
    return max({int(declared.group(1))} | released)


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
        add_apt_source(codename, suite)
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


def add_apt_source(codename: str, suite: str) -> None:
    with tempfile.TemporaryDirectory(prefix="elisa-llvm-key-") as raw:
        work = Path(raw)
        key = work / "apt.llvm.org.asc"
        with urlopen(KEY_URL, timeout=30) as stream:
            key.write_bytes(stream.read(MAX_DOWNLOAD_BYTES + 1))
        if key.stat().st_size > MAX_DOWNLOAD_BYTES:
            raise ValueError(f"{KEY_URL} is larger than an OpenPGP key")
        primary = primary_key_fingerprints(key, work / "gnupg")
        if primary != [KEY_FINGERPRINT]:
            raise ValueError(f"apt.llvm.org key fingerprint {primary} is not {KEY_FINGERPRINT}")
        source = work / f"{suite}.list"
        source.write_text(f"deb [signed-by={KEYRING}] https://apt.llvm.org/{codename}/ "
                          f"{suite} main\n", encoding="utf-8")
        run_as_administrator(["install", "-D", "-m", "0644", str(key), str(KEYRING)])
        run_as_administrator(["install", "-m", "0644", str(source),
                              f"/etc/apt/sources.list.d/{suite}.list"])


def primary_key_fingerprints(key: Path, home: Path) -> list[str]:
    """Return the fingerprint of each primary key in an armored OpenPGP key file."""
    home.mkdir(mode=0o700)
    return primary_fingerprints(command_output(["gpg", "--homedir", str(home), "--batch",
                                                "--with-colons", "--show-keys", str(key)]))


def primary_fingerprints(listing: str) -> list[str]:
    """Read primary-key fingerprints from `gpg --with-colons` output.

    A `fpr` record names the key of the record before it, so only the ones
    that follow a `pub` record belong to primary keys rather than subkeys.
    """
    records = [line.split(":") for line in listing.splitlines()]
    return [fields[9] for previous, fields in zip([[""]] + records, records)
            if fields[0] == "fpr" and previous[0] == "pub" and len(fields) > 9]


def run_as_administrator(command: list[str]) -> None:
    """Run a system change as root, through sudo when needed.

    System files get the usual 022 umask rather than the installer's private 077.
    """
    administrator = [] if os.geteuid() == 0 else ["sudo"]
    subprocess.run(administrator + command, check=True, preexec_fn=lambda: os.umask(0o022),
                   env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"))


def command_output(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()
