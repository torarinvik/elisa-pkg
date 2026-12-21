#!/usr/bin/env python3
"""Install a verified, platform-specific Elisa toolchain bundle.

`install` installs a bundle whose SHA-256 is known, or upgrades to it, and
`uninstall` removes it again. `pack` makes a bundle from an installed compiler
snapshot and an elisapkg executable, and `bootstrap` builds both from source on
a Linux or macOS host, then packs and installs them.
"""

import argparse
from http.client import HTTPException
import os
import re
import subprocess
import tarfile
import zipfile
from pathlib import Path

from toolchain import provision, source_build, stage0_revision
from toolchain.bundle_archive import pack
from toolchain.bundle_layout import default_home, host_tag
from toolchain.installation import install, uninstall

COMPILER_REPOSITORY = "https://github.com/torarinvik/Elisa-compiler.git"
STAGE0_REPOSITORY = "https://github.com/torarinvik/Elisa-core.git"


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
        "bootstrap", help="build a bundle from source on this Linux or macOS host and install it")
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
                         help="on Linux, first install the newest stable LLVM from apt.llvm.org, "
                              "unless an LLVM at least that new is installed, and pinned Go and Z3 "
                              "releases")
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
    installer = commands.add_parser("install", help="install a verified bundle, or upgrade to it")
    installer.add_argument("bundle", help="local tar.gz or HTTPS URL")
    installer.add_argument("--sha256", required=True, help="expected SHA-256 from a trusted release")
    installer.add_argument("--home", type=Path, default=default_home(),
                           help="elisapkg home to install into (default: $ELISAPKG_HOME, else ~/.elisapkg)")
    remover = commands.add_parser("uninstall", help="remove the installed bundle")
    remover.add_argument("--home", type=Path, default=default_home(),
                         help="elisapkg home to remove it from (default: $ELISAPKG_HOME, else ~/.elisapkg)")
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
        elif args.command == "uninstall":
            uninstall(args.home)
        else:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256):
                parser.error("--sha256 requires 64 hexadecimal digits")
            install(args.bundle, args.sha256.lower(), args.home)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, zipfile.BadZipFile,
            HTTPException, subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
