#!/usr/bin/env python3
"""Pack, install, upgrade and remove toolchain bundles of stand-in programs.

Everything runs twice: with the layout of this system and with that of Windows.
A shell script named `.exe` starts on macOS and Linux, so the installer's own
Windows code runs here as well.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from toolchain import bundle_layout  # noqa: E402
from toolchain.bundle_archive import pack  # noqa: E402
from toolchain.installation import Installation, install, only_installer, uninstall  # noqa: E402

# Writes the program that `-emit exe -o PROGRAM SOURCE` asks for.
COMPILER = '#!/bin/sh\nprintf "#!/bin/sh\\n" > "$4" && chmod +x "$4"\n'
# Knows `--version`, and `toolchain link` and `unlink` of one name.
MANAGER = '''#!/bin/sh
record="$ELISAPKG_HOME/lang/elisac/$3/toolchain"
case "$2" in
  link) mkdir -p "$ELISAPKG_HOME/lang/elisac/$3" && echo "$4" > "$record" ;;
  unlink) rm "$record" ;;
esac
# version %s
'''
RECEIPT = {"seed_configuration": {},
           "llvm_toolchain": {"llvm_version": "23.1.7", "llvm_config_path": "/llvm-config"}}


class Killed(BaseException):
    """Stands for the end of the installer's process."""


def program(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def make_bundle(work, version, compiler=COMPILER):
    """A bundle whose files name `version`, and its SHA-256."""
    checkout = work / f"checkout-{version}"
    suffix = ".exe" if bundle_layout.on_windows() else ""
    program(checkout / f"bin/elisac-stage1{suffix}", compiler)
    program(checkout / "scripts/elisac_stage1.sh", compiler)
    for name in ("build/runtime/elisacore_runtime.o", "elisacore_std/text.elisa", "LICENSE"):
        program(checkout / name, f"{version}\n")
    program(checkout / "bin/elisac-stage1.provenance.json", json.dumps(RECEIPT))
    program(work / f"elisapkg-{version}", MANAGER % version)
    bundle = work / f"{version}.tar.gz"
    return str(bundle), pack(checkout, work / f"elisapkg-{version}", bundle)


def installed_version(home):
    """The version installed in `home`, or None; anything between is an error."""
    installation = Installation(home)
    assert not installation.previous.exists()
    if not installation.complete():
        return None
    version = (installation.prefix / "compiler/elisacore_std/text.elisa").read_text().strip()
    manager = (installation.manager if bundle_layout.on_windows()
               else installation.prefix / "libexec/elisapkg")
    assert manager.read_text() == MANAGER % version, "parts of two versions"
    return version


def refusal(action, *arguments):
    try:
        action(*arguments)
    except ValueError as error:
        return str(error)
    raise AssertionError("nothing was refused")


def check_names():
    tag = bundle_layout.host_tag
    assert tag("Linux", "x86_64", "") == "linux-x64"
    assert tag("Linux", "aarch64", "") == "linux-arm64"
    assert tag("Darwin", "arm64", "") == "darwin-arm64"
    assert tag("MINGW64_NT-10.0-26100", "x86_64", "CLANG64") == "windows-x64"
    assert tag("MINGW64_NT-10.0-26100", "x86_64", "CLANGARM64") == "windows-arm64"
    assert bundle_layout.shell_path("C:\\Users\\a name") == "/c/Users/a name"
    assert bundle_layout.shell_path("/home/user") == "/home/user"


def check_windows_names():
    assert bundle_layout.displayed(Path("/c/Users/me/.elisapkg")) == "C:\\Users\\me\\.elisapkg"
    assert bundle_layout.displayed(Path("/home/me")) == "/home/me"
    assert bundle_layout.default_home() == Path(os.environ["USERPROFILE"]) / ".elisapkg"


def check_archive(work):
    """A bundle holds what builds use, and not the name of who packed it."""
    checkout = work / "checkout-one"
    program(checkout / "test/unused.elisa", "content\n")
    pack(checkout, work / "elisapkg-one", work / "again.tar.gz")
    with tarfile.open(work / "again.tar.gz") as packed:
        entries = packed.getmembers()
    names = {entry.name for entry in entries}
    assert "compiler/elisacore_std/text.elisa" in names, names
    assert all(entry.uname == "" and entry.uid == 0 for entry in entries)
    if bundle_layout.on_windows():
        assert not any("unused" in name for name in names), names
        (checkout / "LICENSE").unlink()
        assert "missing LICENSE" in refusal(pack, checkout, work / "elisapkg-one", work / "no.tar.gz")


def check_life(work, one, two, broken):
    """Install, upgrade, fail to upgrade, and remove."""
    home = work / "home"
    install(*one, home)
    assert installed_version(home) == "one"
    link = home / "lang/elisac/bundled/toolchain"
    assert link.read_text().strip() == str(home / "lang/bundled/compiler")
    if not bundle_layout.on_windows():
        # The commands let the bundled compiler run without a setting of its own.
        for name in ("elisapkg", "elisac-stage1"):
            assert 'ELISA_ALLOW_STALE_STAGE1="${ELISA_ALLOW_STALE_STAGE1:-1}"' in (home / "bin" / name).read_text()
    neighbour = home / "bin/other-program"
    program(neighbour, "#!/bin/sh\n")
    install(*two, home)
    assert installed_version(home) == "two" and link.is_file()
    assert "needs clang, lld and LLVM" in refusal(install, *broken, home)
    assert installed_version(home) == "two"
    assert "digest" in refusal(install, two[0], "0" * 64, home).lower()
    assert installed_version(home) == "two"
    uninstall(home)
    assert installed_version(home) is None and not link.exists()
    assert neighbour.is_file() and not list((home / "lang").glob(".elisa-install-*"))
    assert "no Elisa installation" in refusal(uninstall, home)
    assert "needs clang, lld and LLVM" in refusal(install, *broken, home)
    assert installed_version(home) is None


def check_foreign_files(work, one):
    """A program the installer did not put there is never replaced."""
    home = work / "foreign"
    command = home / "bin" / bundle_layout.manager_name()
    program(command, "mine\n")
    for action, arguments in ((install, (*one, home)), (uninstall, (home,))):
        (home / "lang").mkdir(exist_ok=True)
        assert "is in the way" in refusal(action, *arguments)
        assert command.read_text() == "mine\n"


def imitated_run(command, env=None, check=True):
    """What the stand-in programs do, without starting them.

    macOS takes a while to inspect every new program before its first start.
    """
    if command[1:3] == ["toolchain", "link"]:
        program(Path(env["ELISAPKG_HOME"]) / "lang/elisac" / command[3] / "toolchain", f"{command[4]}\n")
    elif command[1:3] == ["toolchain", "unlink"]:
        (Path(env["ELISAPKG_HOME"]) / "lang/elisac" / command[3] / "toolchain").unlink()
    elif command[1:2] == ["-emit"]:
        # The source to compile is in HOME/lang/WORK.
        compiler = command[-1].parents[1] / "bundled/compiler/scripts/elisac_stage1.sh"
        if "exit 1" in compiler.read_text():
            raise subprocess.CalledProcessError(1, command)


@contextlib.contextmanager
def killed_at(step):
    """End the installer's process at its file or process operation `step`."""
    taken = [0]

    def ending(operation):
        def wrapped(*arguments, **options):
            if taken[0] >= step:
                raise Killed
            taken[0] += 1
            return operation(*arguments, **options)
        return wrapped

    with mock.patch.object(Path, "rename", ending(Path.rename)), \
            mock.patch.object(Path, "unlink", ending(Path.unlink)), \
            mock.patch.object(Path, "touch", ending(Path.touch)), \
            mock.patch.object(Path, "mkdir", ending(Path.mkdir)), \
            mock.patch.object(Path, "rmdir", ending(Path.rmdir)), \
            mock.patch.object(shutil, "rmtree", ending(shutil.rmtree)), \
            mock.patch.object(shutil, "copyfile", ending(shutil.copyfile)), \
            mock.patch.object(subprocess, "run", ending(imitated_run)):
        yield


def check_kills(work, name, before, action, allowed):
    """Kill `action` at every step; then each time one whole version is there."""
    for step in range(1000):
        home = work / f"{name}-{step}"
        if before is not None:
            with mock.patch.object(subprocess, "run", imitated_run):
                install(*before, home)
        finished = False
        with killed_at(step), contextlib.suppress(Killed):
            action(home)
            finished = True
        # A kill while the next run repairs the installation is repaired too.
        for repair_step in (0, 1, 2, 3, 5, 8, 1000):
            with killed_at(repair_step), contextlib.suppress(Killed), \
                    only_installer(Installation(home)):
                pass
        version = installed_version(home)
        assert version in allowed, (name, step, version)
        shutil.rmtree(home)
        if finished:
            assert version == allowed[-1] and step > 5
            return
    raise AssertionError(f"{name} never finished")


def check_layout(work):
    one, two = make_bundle(work, "one"), make_bundle(work, "two")
    broken = make_bundle(work, "broken", "#!/bin/sh\nexit 1\n")
    check_life(work, one, two, broken)
    check_foreign_files(work, one)
    check_kills(work, "install", None, lambda home: install(*one, home), [None, "one"])
    check_kills(work, "upgrade", one, lambda home: install(*two, home), ["one", "two"])
    check_kills(work, "failure", one, lambda home: refusal(install, *broken, home), ["one"])
    check_kills(work, "removal", one, uninstall, ["one", None])
    check_archive(work)


def check_llvm_after_upgrade(work):
    """A launcher still finds LLVM after Homebrew moves it to a new patch release."""
    assert bundle_layout.homebrew_stable_path("/brew/Cellar/llvm/23.1.7_1/bin/llvm-config") \
        == "/brew/opt/llvm/bin/llvm-config"
    assert bundle_layout.homebrew_stable_path("/usr/lib/llvm-23/bin/llvm-config") is None
    brew = work / "brew"
    recorded = brew / "Cellar/llvm/23.1.7_1/bin/llvm-config"
    stable = brew / "opt/llvm/bin/llvm-config"

    def selected(environment=None):
        snippet = bundle_layout.llvm_config_selection(str(recorded), "23")
        result = subprocess.run(["/bin/sh", "-c", snippet + 'printf %s "${LLVM_CONFIG:-}"'],
                                capture_output=True, text=True, check=True,
                                env={"PATH": "/usr/bin:/bin", **(environment or {})})
        return result.stdout

    program(recorded, "#!/bin/sh\necho 23.1.7\n")
    assert selected() == str(recorded)
    recorded.unlink()
    assert selected() == ""
    program(stable, "#!/bin/sh\necho 23.1.8\n")
    assert selected() == str(stable)
    program(stable, "#!/bin/sh\necho 24.1.0\n")
    assert selected() == "", "an LLVM of another major is not the compiler's"
    assert selected({"LLVM_CONFIG": "/chosen/llvm-config"}) == "/chosen/llvm-config"


def main():
    check_names()
    with tempfile.TemporaryDirectory(prefix="elisa-bundle-llvm-") as directory:
        check_llvm_after_upgrade(Path(directory).resolve())
    for windows in (False, True):
        with tempfile.TemporaryDirectory(prefix="elisa-bundle-") as directory:
            work = Path(directory).resolve()
            settings = {"USERPROFILE": str(work / "user"), "MSYSTEM": "CLANG64"}
            system = (mock.patch("platform.system", return_value="MINGW64_NT-10.0-26100")
                      if windows else contextlib.nullcontext())
            with mock.patch.dict(os.environ, settings if windows else {}), system, \
                    contextlib.redirect_stdout(io.StringIO()):
                os.environ.pop("ELISAPKG_HOME", None)
                if windows:
                    check_windows_names()
                check_layout(work)
    print("Toolchain bundle install, upgrade and removal checks passed")


if __name__ == "__main__":
    main()
