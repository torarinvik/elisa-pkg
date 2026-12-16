#!/usr/bin/env python3
"""Install a verified, platform-specific Elisa toolchain bundle.

`install` installs a bundle whose SHA-256 is known, `pack` makes a bundle from
an installed compiler snapshot and an elisapkg executable, and `bootstrap`
builds both from source on a Linux host, then packs and installs them.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from toolchain import provision, source_build, stage0_revision
from toolchain.bundle_layout import (command_files, compiler_command, compiler_parts, default_home,
                                     displayed, host_tag, manager_name, on_windows, prepare_commands,
                                     required_files)
from toolchain.verified_download import copy_verified

MAX_BYTES = 1024 ** 3
COMPILER_REPOSITORY = "https://github.com/torarinvik/Elisa-compiler.git"
STAGE0_REPOSITORY = "https://github.com/torarinvik/Elisa-core.git"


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


def try_compiler(compiler, work):
    """Compile and run a small program in the directory `work`."""
    source = work / "smoke.elisa"
    program = work / ("smoke.exe" if on_windows() else "smoke")
    source.write_text("def main() -> i64:\n    0\n", encoding="utf-8")
    try:
        subprocess.run([compiler, "-emit", "exe", "-o", program, source], check=True)
    except subprocess.CalledProcessError as error:
        raise ValueError("the bundle's compiler could not build a small program; it needs clang, "
                         "lld and LLVM of the release series it was built with, as the "
                         "installation guide says") from error
    subprocess.run([program], check=True)


def without_owner(entry):
    """Leave the name of whoever packs a bundle out of it."""
    entry.uid = entry.gid = 0
    entry.uname = entry.gname = ""
    return entry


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
    launchers = command_files(commands)
    manager = commands / manager_name()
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
            try_compiler(compiler_command(prefix, commands), work)
            environment = dict(os.environ, ELISAPKG_HOME=str(home))
            subprocess.run([manager, "toolchain", "link", "bundled",
                            prefix / "compiler"], env=environment, check=True)
            linked = True
        except BaseException:
            if linked:
                subprocess.run([manager, "toolchain", "unlink", "bundled"],
                               env=dict(os.environ, ELISAPKG_HOME=str(home)), check=False)
            for launcher in launchers:
                launcher.unlink(missing_ok=True)
            shutil.rmtree(prefix)
            raise
    print(f"Installed Elisa in {displayed(prefix)}")
    searched = [Path(entry).expanduser() for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    if commands not in searched:
        names = ", ".join(launcher.stem for launcher in launchers)
        print(f"Add {displayed(commands)} to PATH to use {names} and the programs "
              "`elisapkg install --local` installs.")
    # The launchers of the other systems name the home themselves.
    if on_windows() and home != default_home().absolute():
        print(f"Set ELISAPKG_HOME to {displayed(home)}: elisapkg looks for its home elsewhere.")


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
    builder = commands.add_parser("pack", help="package an installed Stage1 snapshot, or on Windows a compiler "
                                  "checkout, and elisapkg")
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
