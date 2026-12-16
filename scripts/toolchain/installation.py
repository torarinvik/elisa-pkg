"""Install, upgrade and remove the toolchain bundle in an elisapkg home.

The bundle goes to HOME/lang/bundled and is linked as the `bundled` toolchain.
Its commands go to HOME/bin, where `elisapkg install --local` also places
programs, so one PATH entry serves both, as ~/.cargo/bin does for rustup.

A change first moves the old installation to HOME/lang/previous, and ends by
moving that directory away in one step. While it is there the change is not
finished: a failure, or the next run after an interruption, undoes it.
"""

import contextlib
import fcntl
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from toolchain.bundle_archive import MAX_BYTES, extract_bundle
from toolchain.bundle_layout import (command_files, compiler_command, default_home, displayed,
                                     manager_name, on_windows, prepare_commands, starts_bundle)
from toolchain.verified_download import copy_verified

TOOLCHAIN = "bundled"
WORK_PREFIX = ".elisa-install-"


class Installation:
    """The places an installation in the elisapkg home `home` uses."""

    def __init__(self, home):
        self.home = home.expanduser().absolute()
        self.languages = self.home / "lang"
        self.prefix = self.languages / TOOLCHAIN
        self.previous = self.languages / "previous"
        # There once every old part has been moved to `previous`.
        self.emptied = self.previous / "emptied"
        self.commands = self.home / "bin"
        self.manager = self.commands / manager_name()
        # Everything an installation consists of, besides its toolchain link.
        self.parts = [self.prefix, *command_files(self.commands)]

    def complete(self):
        """Whether an installation of this installer is here.

        Raises when files that are not such an installation are in the way.
        """
        present = [part for part in self.parts if part.exists() or part.is_symlink()]
        if not present:
            return False
        foreign = [part for part in present if not self.recognized(part)]
        if foreign or len(present) < len(self.parts):
            raise ValueError(f"{displayed((foreign or present)[0])} is in the way and was not "
                             "left by a complete installation; move it elsewhere first")
        return True

    def recognized(self, part):
        if part.is_symlink():
            return False
        return (part / "PLATFORM").is_file() if part == self.prefix else starts_bundle(part, self.prefix)

    def run_manager(self, *arguments):
        return subprocess.run([self.manager, *arguments], check=True,
                              env=dict(os.environ, ELISAPKG_HOME=str(self.home)))

    def linked(self):
        """Whether elisapkg has a record of the toolchain."""
        return (self.languages / "elisac" / TOOLCHAIN / "toolchain").is_file()

    def set_aside(self):
        """Move the installation, if there is one, to `previous`."""
        self.previous.mkdir(mode=0o700)
        for part in self.parts:
            if part.exists():
                part.rename(self.previous / part.name)
        self.emptied.touch()

    def undo(self):
        """Put back what `set_aside` moved, and remove what came after it."""
        if self.emptied.exists():
            for part in self.parts:
                remove(part)
            # From here the parts in place are old ones, so an interruption
            # must not remove them.
            self.emptied.unlink()
        for part in self.parts:
            saved = self.previous / part.name
            if saved.exists():
                saved.rename(part)
        self.previous.rmdir()


def remove(part):
    if part.is_dir():
        shutil.rmtree(part)
    else:
        part.unlink(missing_ok=True)


@contextlib.contextmanager
def only_installer(installation):
    """Keep other installers out, and finish what an interrupted one began."""
    for directory in (installation.home, installation.languages, installation.commands):
        directory.mkdir(mode=0o700, exist_ok=True)
    with open(installation.languages / "installer.lock", "w", encoding="ascii") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("another installation is running") from error
        for leftover in installation.languages.glob(WORK_PREFIX + "*"):
            shutil.rmtree(leftover, ignore_errors=True)
        if installation.previous.exists():
            installation.undo()
            print("Undid an interrupted change of the installation")
        yield


@contextlib.contextmanager
def work_directory(installation):
    """A temporary directory on the same file system as the installation.

    On Windows a program that still runs cannot be deleted. What is left of it
    goes at the next run.
    """
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=installation.languages))
    try:
        yield work
    finally:
        shutil.rmtree(work, ignore_errors=True)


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


def install(source, expected, home):
    """Install the bundle at `source`, or upgrade the installation in `home`."""
    installation = Installation(home)
    with only_installer(installation):
        upgrading = installation.complete()
        with work_directory(installation) as work:
            archive, staged = work / "bundle.tar.gz", work / "install"
            staged.mkdir(mode=0o700)
            copy_verified(source, archive, expected, MAX_BYTES)
            extract_bundle(archive, staged)
            try:
                installation.set_aside()
                place(installation, staged, work)
                installation.previous.rename(work / "previous")
            except BaseException:
                if installation.previous.exists():
                    installation.undo()
                raise
    report(installation, upgrading)


def place(installation, staged, work):
    """Move the bundle at `staged` into place, try it, and link its compiler."""
    staged.rename(installation.prefix)
    prepare_commands(installation.prefix, installation.commands, installation.home)
    try_compiler(compiler_command(installation.prefix, installation.commands), work)
    installation.run_manager("--version")
    # An upgrade keeps the link, as the compiler stays in the same place.
    if not installation.linked():
        installation.run_manager("toolchain", "link", TOOLCHAIN, installation.prefix / "compiler")


def report(installation, upgraded):
    print(f"{'Upgraded' if upgraded else 'Installed'} Elisa in {displayed(installation.prefix)}")
    searched = [Path(entry).expanduser()
                for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    if installation.commands not in searched:
        names = ", ".join(command.stem for command in command_files(installation.commands))
        print(f"Add {displayed(installation.commands)} to PATH to use {names} and the programs "
              "`elisapkg install --local` installs.")
    # The launchers of the other systems name the home themselves.
    if on_windows() and installation.home != default_home().absolute():
        print(f"Set ELISAPKG_HOME to {displayed(installation.home)}: "
              "elisapkg looks for its home elsewhere.")


def uninstall(home):
    """Remove what `install` added, and nothing else in the elisapkg home."""
    installation = Installation(home)
    if not installation.languages.is_dir():
        raise ValueError(f"no Elisa installation in {displayed(installation.home)}")
    with only_installer(installation):
        if not installation.complete():
            raise ValueError(f"no Elisa installation in {displayed(installation.home)}")
        if installation.linked():
            installation.run_manager("toolchain", "unlink", TOOLCHAIN)
        with work_directory(installation) as work:
            installation.set_aside()
            installation.previous.rename(work / "previous")
    print(f"Removed Elisa from {displayed(installation.home)}. Installed programs, keys and "
          "caches are still there.")
