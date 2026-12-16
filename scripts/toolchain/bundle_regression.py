#!/usr/bin/env python3
"""Pack and install a Windows toolchain bundle, imitated with stand-in programs.

A shell script named `.exe` starts on macOS and Linux, so everything but the
programs themselves is the code that runs on Windows.
"""

import contextlib
import importlib.util
import io
import os
import sys
import tarfile
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from toolchain import bundle_layout  # noqa: E402

# Writes the program that `-emit exe -o PROGRAM SOURCE` asks for.
COMPILER = '#!/bin/sh\nprintf "#!/bin/sh\\n" > "$4" && chmod +x "$4"\n'
# Records how it was called.
MANAGER = '#!/bin/sh\nprintf "%s %s\\n" "$ELISAPKG_HOME" "$*" >> "$RECORDED_CALLS"\n'


def load_installer():
    description = importlib.util.spec_from_file_location(
        "install_toolchain", ROOT / "scripts/install-toolchain.py")
    installer = importlib.util.module_from_spec(description)
    description.loader.exec_module(installer)
    return installer


def program(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def check_names():
    tag = bundle_layout.host_tag
    assert tag("Linux", "x86_64", "") == "linux-x64"
    assert tag("Linux", "aarch64", "") == "linux-arm64"
    assert tag("Darwin", "arm64", "") == "darwin-arm64"
    assert tag("MINGW64_NT-10.0-26100", "x86_64", "CLANG64") == "windows-x64"
    assert tag("MINGW64_NT-10.0-26100", "x86_64", "CLANGARM64") == "windows-arm64"
    assert bundle_layout.shell_path("C:\\Users\\a name") == "/c/Users/a name"
    assert bundle_layout.shell_path("/home/user") == "/home/user"


def refusal(action, *arguments):
    try:
        action(*arguments)
    except ValueError as error:
        return str(error)
    raise AssertionError("nothing was refused")


def check_displayed_paths():
    assert bundle_layout.displayed(Path("/c/Users/me/.elisapkg")) == "C:\\Users\\me\\.elisapkg"
    assert bundle_layout.displayed(Path("/home/me")) == "/home/me"


def check_windows_bundle(installer, work):
    checkout = work / "checkout"
    program(checkout / "bin/elisac-stage1.exe", COMPILER)
    manager = work / "elisapkg.exe"
    program(manager, MANAGER)
    bundle = work / "elisa-windows-x64.tar.gz"
    assert "elisacore_std" in refusal(installer.pack, checkout, manager, bundle)
    for name in ("build/runtime/elisacore_runtime.o", "elisacore_std/text.elisa",
                 "scripts/helper.py", "LICENSE", "test/unused.elisa"):
        program(checkout / name, "content\n")
    digest = installer.pack(checkout, manager, bundle)
    with tarfile.open(bundle) as packed:
        entries = packed.getmembers()
    names = {entry.name for entry in entries}
    assert "compiler/elisacore_std/text.elisa" in names and "bin/elisapkg.exe" in names, names
    assert not any("unused" in name for name in names), names
    assert all(entry.uname == "" and entry.uid == 0 for entry in entries)

    home = bundle_layout.default_home()
    assert home == Path(os.environ["USERPROFILE"]) / ".elisapkg"
    installer.install(str(bundle), digest, home)
    assert (home / "bin/elisapkg.exe").read_text() == MANAGER
    assert (home / "lang/bundled/compiler/elisacore_std/text.elisa").is_file()
    calls = Path(os.environ["RECORDED_CALLS"]).read_text()
    assert calls == f"{home} toolchain link bundled {home}/lang/bundled/compiler\n", calls
    assert "already exists" in refusal(installer.install, str(bundle), digest, home)


def check_broken_compiler(installer, work):
    """A compiler that cannot start leaves nothing behind."""
    checkout = work / "checkout"
    program(checkout / "bin/elisac-stage1.exe", "#!/bin/sh\nexit 1\n")
    bundle = work / "broken.tar.gz"
    digest = installer.pack(checkout, work / "elisapkg.exe", bundle)
    home = work / "other-home"
    assert "needs clang, lld and LLVM" in refusal(installer.install, str(bundle), digest, home)
    assert not list((home / "bin").iterdir()) and not list((home / "lang").iterdir())


def main():
    check_names()
    installer = load_installer()
    with tempfile.TemporaryDirectory(prefix="elisa-bundle-") as directory:
        work = Path(directory).resolve()
        (work / "user").mkdir()
        environment = {"USERPROFILE": str(work / "user"), "MSYSTEM": "CLANG64",
                       "RECORDED_CALLS": str(work / "calls.txt")}
        with mock.patch.dict(os.environ, environment), \
                mock.patch("platform.system", return_value="MINGW64_NT-10.0-26100"), \
                contextlib.redirect_stdout(io.StringIO()):
            os.environ.pop("ELISAPKG_HOME", None)
            check_displayed_paths()
            check_windows_bundle(installer, work)
            check_broken_compiler(installer, work)
    print("Windows toolchain bundle checks passed")


if __name__ == "__main__":
    main()
