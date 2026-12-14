#!/usr/bin/env python3
"""Install a verified, platform-specific Elisa toolchain bundle.

`install` installs a bundle whose SHA-256 is known, `pack` makes a bundle from
an installed compiler snapshot and an elisapkg executable, and `bootstrap`
builds both from source on a Linux host, then packs and installs them.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path
from shlex import quote

from toolchain import provision, source_build, stage0_revision
from toolchain.verified_download import copy_verified

REQUIRED = (
    "bin/elisapkg",
    "compiler/bin/elisac-stage1",
    "compiler/bin/elisac-stage1.provenance.json",
    "compiler/scripts/elisac_stage1.sh",
    "compiler/build/runtime/elisacore_runtime.o",
)
MAX_BYTES = 1024 ** 3
COMPILER_REPOSITORY = "https://github.com/torarinvik/Elisa-compiler.git"
STAGE0_REPOSITORY = "https://github.com/torarinvik/Elisa-core.git"


def host_tag():
    architecture = {"aarch64": "arm64", "x86_64": "x64"}.get(platform.machine(), platform.machine())
    return f"{platform.system().lower()}-{architecture}"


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


def default_home():
    """The elisapkg home, as elisapkg itself chooses it."""
    configured = os.environ.get("ELISAPKG_HOME")
    return Path(configured) if configured else Path("~/.elisapkg")


def prepare_commands(prefix, commands, home):
    """Write `elisapkg` and `elisac-stage1` launchers into `commands`.

    They name the bundle at `prefix` by its absolute path, so they can live in
    the home's `bin` directory beside the programs `install --local` places.
    """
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

    tools = prefix / "libexec"
    tools.mkdir()
    (prefix / "bin/elisapkg").rename(tools / "elisapkg")
    (prefix / "bin").rmdir()
    launcher_root = f"root={quote(str(prefix))}\n"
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
        ("elisapkg", (f'ELISAPKG_HOME="${{ELISAPKG_HOME:-{quote(str(home))}}}" '
                     'export ELISAPKG_HOME\n'
                     'exec "$root/libexec/elisapkg" "$@"\n')),
        ("elisac-stage1", 'exec "$root/compiler/scripts/elisac_stage1.sh" "$@"\n'),
    ):
        launcher = commands / name
        with launcher.open("x", encoding="utf-8") as script:
            script.write("#!/bin/sh\n" + launcher_root + command)
        launcher.chmod(0o755)


def install(source, expected, home):
    """Install a bundle into the elisapkg home.

    The bundle goes to HOME/lang/bundled and is linked as the `bundled`
    toolchain. The `elisapkg` and `elisac-stage1` launchers go to HOME/bin,
    where `elisapkg install --local` also places programs, so one PATH entry
    serves both, as ~/.cargo/bin does for rustup.
    """
    home = home.expanduser().absolute()
    prefix = home / "lang" / "bundled"
    commands = home / "bin"
    launchers = [commands / "elisapkg", commands / "elisac-stage1"]
    for directory in (home, home / "lang", commands):
        directory.mkdir(mode=0o700, exist_ok=True)
    # An existing installation stays intact, including if another installer
    # wins the race to reserve the bundle directory.
    for existing in (prefix, *launchers):
        if existing.exists() or existing.is_symlink():
            raise ValueError(f"an Elisa installation already exists: {existing}")
    with tempfile.TemporaryDirectory(prefix=".elisa-install-", dir=prefix.parent) as work:
        work = Path(work)
        archive, staged = work / "bundle.tar.gz", work / "install"
        staged.mkdir(mode=0o700)
        copy_verified(source, archive, expected, MAX_BYTES)
        extract_bundle(archive, staged)
        prefix.mkdir(mode=0o700)
        linked = False
        try:
            for child in staged.iterdir():
                child.rename(prefix / child.name)
            prepare_commands(prefix, commands, home)
            smoke = work / "smoke.elisa"
            smoke.write_text("def main() -> i64:\n    0\n", encoding="utf-8")
            subprocess.run([commands / "elisac-stage1", "-emit", "exe",
                            "-o", work / "smoke", smoke], check=True)
            subprocess.run([work / "smoke"], check=True)
            environment = dict(os.environ, ELISAPKG_HOME=str(home))
            subprocess.run([commands / "elisapkg", "toolchain", "link", "bundled",
                            prefix / "compiler"], env=environment, check=True)
            linked = True
        except BaseException:
            if linked:
                subprocess.run([commands / "elisapkg", "toolchain", "unlink", "bundled"],
                               env=dict(os.environ, ELISAPKG_HOME=str(home)), check=False)
            for launcher in launchers:
                launcher.unlink(missing_ok=True)
            shutil.rmtree(prefix)
            raise
    print(f"Installed Elisa in {prefix}")
    searched = [Path(entry).expanduser() for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    if commands not in searched:
        print(f"Add {commands} to PATH to use elisapkg, elisac-stage1 and the programs "
              "`elisapkg install --local` installs.")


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
    return digest.hexdigest()


def bootstrap(arguments):
    """Build a bundle for this host from pinned source revisions, then install it."""
    work = arguments.work.expanduser().absolute()
    compiler = source_build.SourceRevision(arguments.compiler_source, arguments.compiler_revision)
    if arguments.stage0_revision is not None:
        source_build.SourceRevision(arguments.stage0_source, arguments.stage0_revision)
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    tools = provision.host_tools(work, arguments.llvm_major, arguments.provision)
    print(f"LLVM {tools.llvm_version}: {tools.llvm_config}")
    stage0, origin = ((arguments.stage0_revision, "given") if arguments.stage0_revision else
                      stage0_revision.default_revision(
                          arguments.stage0_source, compiler.revision, arguments.stage0_record,
                          source_build.snapshot_directory(work)))
    print(f"Stage0 {stage0}: {origin}")
    plan = source_build.BootstrapPlan(
        compiler=compiler,
        stage0=source_build.SourceRevision(arguments.stage0_source, stage0),
        work=work,
        package_manager_root=Path(__file__).resolve().parents[1],
        seed_memory_gib=arguments.seed_memory_gib or source_build.default_seed_memory_gib(),
    )
    snapshot, manager = source_build.build_toolchain(plan, tools)
    bundle = work / f"elisa-{host_tag()}.tar.gz"
    if arguments.bundle is None:
        bundle.unlink(missing_ok=True)
    else:
        bundle = arguments.bundle.expanduser().absolute()
    digest = pack(snapshot, manager, bundle)
    install(str(bundle), digest, arguments.home)


def add_bootstrap_parser(commands):
    builder = commands.add_parser(
        "bootstrap", help="build a bundle from source on this Linux host and install it")
    builder.add_argument("--compiler-revision", required=True,
                         help="full commit hash of the Elisa compiler to build")
    stage0 = builder.add_mutually_exclusive_group()
    stage0.add_argument("--stage0-revision",
                        help="full commit hash of the Elisa-core Stage0 compiler that seeds it "
                             "(default: from a build record, else the tip of --stage0-source)")
    stage0.add_argument("--stage0-record", type=Path,
                        help="Stage1 build record, or compiler snapshot directory, of the same "
                             "compiler revision that names its Stage0 commit")
    builder.add_argument("--compiler-source", default=COMPILER_REPOSITORY,
                         help="git repository path or URL holding the compiler revision")
    builder.add_argument("--stage0-source", default=STAGE0_REPOSITORY,
                         help="git repository path or URL holding the Stage0 revision")
    builder.add_argument("--provision", action="store_true",
                         help="first install the newest stable LLVM from apt.llvm.org, unless an "
                              "LLVM at least that new is installed, and pinned Go and Z3 releases")
    builder.add_argument("--llvm-major",
                         help="LLVM major version to build against (default: the newest installed)")
    builder.add_argument("--work", type=Path, default=Path("~/.cache/elisa-bootstrap"),
                         help="directory for sources, tools and build products (default %(default)s)")
    builder.add_argument("--bundle", type=Path,
                         help="write the bundle here instead of WORK/elisa-PLATFORM.tar.gz")
    builder.add_argument("--seed-memory-gib", type=int, default=None,
                         help=f"memory limit for seeding Stage1 (default the smaller of "
                              f"{source_build.SINGLE_PASS_SEED_MEMORY_GIB} GiB and 3/4 of RAM)")
    builder.add_argument("--home", type=Path, default=default_home(),
                         help="elisapkg home to install into (default: $ELISAPKG_HOME, else ~/.elisapkg)")


def main():
    # The toolchain trust walk checks every directory, including those created
    # implicitly while extracting an archive on a group-writable host.
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    installer = commands.add_parser("install", help="install a verified bundle")
    installer.add_argument("bundle", help="local tar.gz or HTTPS URL")
    installer.add_argument("--sha256", required=True, help="expected SHA-256 from a trusted release")
    installer.add_argument("--home", type=Path, default=default_home(),
                           help="elisapkg home to install into (default: $ELISAPKG_HOME, else ~/.elisapkg)")
    builder = commands.add_parser("pack", help="package an installed Stage1 snapshot and elisapkg")
    builder.add_argument("snapshot", type=Path)
    builder.add_argument("elisapkg", type=Path)
    builder.add_argument("output", type=Path)
    add_bootstrap_parser(commands)
    args = parser.parse_args()
    try:
        if args.command == "pack":
            pack(args.snapshot, args.elisapkg, args.output)
        elif args.command == "bootstrap":
            bootstrap(args)
        else:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256):
                parser.error("--sha256 requires 64 hexadecimal digits")
            install(args.bundle, args.sha256.lower(), args.home)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, zipfile.BadZipFile,
            subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
