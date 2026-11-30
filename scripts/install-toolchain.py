#!/usr/bin/env python3
"""Install a verified, platform-specific Elisa toolchain bundle."""

import argparse
import hashlib
import hmac
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from shlex import quote
from urllib.parse import urlsplit
from urllib.request import urlopen

REQUIRED = (
    "bin/elisapkg",
    "compiler/bin/elisac-stage1",
    "compiler/bin/elisac-stage1.provenance.json",
    "compiler/scripts/elisac_stage1.sh",
    "compiler/build/runtime/elisacore_runtime.o",
)
MAX_BYTES = 1024 ** 3


def host_tag():
    architecture = {"aarch64": "arm64", "x86_64": "x64"}.get(platform.machine(), platform.machine())
    return f"{platform.system().lower()}-{architecture}"


def copy_verified(source, archive, expected):
    url = urlsplit(source)
    if url.scheme and url.scheme != "https":
        raise ValueError("bundle URLs must use HTTPS")
    digest = hashlib.sha256()
    with (urlopen(source, timeout=30) if url.scheme else open(source, "rb")) as bundle:
        if url.scheme and urlsplit(bundle.geturl()).scheme != "https":
            raise ValueError("bundle download redirected outside HTTPS")
        with archive.open("wb") as output:
            for block in iter(lambda: bundle.read(1024 * 1024), b""):
                if output.tell() + len(block) > MAX_BYTES:
                    raise ValueError("bundle exceeds the 1 GiB size limit")
                digest.update(block)
                output.write(block)
    if not hmac.compare_digest(digest.hexdigest(), expected):
        raise ValueError("bundle SHA-256 does not match the expected digest")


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
    for relative in REQUIRED:
        path = destination / relative
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"bundle is missing {relative}")
        if not relative.endswith((".o", ".json")) and not os.access(path, os.X_OK):
            raise ValueError(f"bundle entry is not executable {relative}")


def prepare_commands(prefix):
    compiler = prefix / "compiler"
    receipt = compiler / "bin/elisac-stage1.provenance.json"
    metadata = json.loads(receipt.read_text(encoding="utf-8"))
    seed = metadata["seed_configuration"]
    for field, filename in (("bootstrap_compiler", "compiler"),
                            ("bootstrap_runtime_object", "runtime.o")):
        if seed.get(field) is not None:
            artifact = compiler / "seed-inputs" / filename
            if not artifact.is_file():
                raise ValueError(f"bundle is missing seed-inputs/{filename}")
            seed[field]["path"] = str(artifact)
    receipt.write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n",
                       encoding="utf-8")
    (compiler / "bin/elisac-stage1").touch()

    commands = prefix / "bin"
    tools = prefix / "libexec"
    tools.mkdir()
    (commands / "elisapkg").rename(tools / "elisapkg")
    launcher_root = 'root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 1\n'
    llvm = metadata["llvm_toolchain"]
    major = re.match(r"[0-9]+", llvm["llvm_version"])
    if major is None:
        raise ValueError("compiler receipt has no LLVM major version")
    recorded = quote(llvm["llvm_config_path"])
    versioned = quote("llvm-config-" + major.group())
    launcher_root += (
        'if [ -z "${LLVM_CONFIG:-}" ]; then\n'
        f'  if [ -x {recorded} ]; then export LLVM_CONFIG={recorded};\n'
        f'  elif command -v {versioned} >/dev/null 2>&1; then\n'
        f'    export LLVM_CONFIG="$(command -v {versioned})";\n'
        '  fi\n'
        'fi\n'
    )
    for name, command in (
        ("elisapkg", ('ELISAPKG_HOME="${ELISAPKG_HOME:-$root/package-home}" '
                     'exec "$root/libexec/elisapkg" "$@"\n')),
        ("elisac-stage1", 'exec "$root/compiler/scripts/elisac_stage1.sh" "$@"\n'),
    ):
        launcher = commands / name
        with launcher.open("x", encoding="utf-8") as script:
            script.write("#!/bin/sh\n" + launcher_root + command)
        launcher.chmod(0o755)


def install(source, expected, prefix):
    prefix = prefix.expanduser().absolute()
    prefix.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the destination before publishing any files. An existing
    # installation stays intact, including if another installer wins the race.
    if prefix.exists() or prefix.is_symlink():
        raise ValueError(f"installation prefix already exists: {prefix}")
    with tempfile.TemporaryDirectory(prefix=".elisa-install-", dir=prefix.parent) as work:
        work = Path(work)
        archive, staged = work / "bundle.tar.gz", work / "install"
        staged.mkdir(mode=0o700)
        copy_verified(source, archive, expected)
        extract_bundle(archive, staged)
        prefix.mkdir(mode=0o700)
        try:
            for child in staged.iterdir():
                child.rename(prefix / child.name)
            prepare_commands(prefix)
            smoke = work / "smoke.elisa"
            smoke.write_text("def main() -> i64:\n    0\n", encoding="utf-8")
            subprocess.run([prefix / "bin/elisac-stage1", "-emit", "exe",
                            "-o", work / "smoke", smoke], check=True)
            subprocess.run([work / "smoke"], check=True)
            environment = dict(os.environ, ELISAPKG_HOME=str(prefix / "package-home"))
            subprocess.run(
                [prefix / "bin/elisapkg", "toolchain", "link", "bundled", prefix / "compiler"],
                env=environment, check=True,
            )
        except BaseException:
            shutil.rmtree(prefix)
            raise
    print(f"Installed Elisa in {prefix}")
    print(f"Add {prefix / 'bin'} to PATH to use elisac-stage1 and elisapkg.")


def pack(snapshot, manager, output):
    if snapshot.resolve() in output.resolve().parents:
        raise ValueError("write the bundle outside the compiler snapshot")
    with tempfile.TemporaryDirectory(prefix=".elisa-bundle-", dir=output.parent) as work:
        archive = Path(work) / "bundle.tar.gz"
        platform_file = Path(work) / "PLATFORM"
        platform_file.write_text(host_tag() + "\n", encoding="ascii")
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(platform_file, arcname="PLATFORM")
            bundle.add(manager, arcname="bin/elisapkg")
            bundle.add(snapshot, arcname="compiler")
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


def main():
    # The toolchain trust walk checks every directory, including those created
    # implicitly while extracting an archive on a group-writable host.
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    installer = commands.add_parser("install", help="install a verified bundle")
    installer.add_argument("bundle", help="local tar.gz or HTTPS URL")
    installer.add_argument("--sha256", required=True, help="expected SHA-256 from a trusted release")
    installer.add_argument("--prefix", type=Path, default=Path("~/.elisa"))
    builder = commands.add_parser("pack", help="package an installed Stage1 snapshot and elisapkg")
    builder.add_argument("snapshot", type=Path)
    builder.add_argument("elisapkg", type=Path)
    builder.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "pack":
            pack(args.snapshot, args.elisapkg, args.output)
        else:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256):
                parser.error("--sha256 requires 64 hexadecimal digits")
            install(args.bundle, args.sha256.lower(), args.prefix)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError,
            subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
