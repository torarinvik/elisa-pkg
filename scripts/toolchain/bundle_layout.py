"""What a toolchain bundle holds on this computer, and how its commands start.

On macOS and Linux a bundle holds a compiler snapshot with its build record, and
small shell scripts start the programs. Windows has neither: its compiler is
linked from objects that another computer compiled, so it has no build record,
and programs start only as `.exe` files.
"""

import json
import os
import platform
import re
import shutil
from pathlib import Path, PurePosixPath
from shlex import quote

# The parts of a Windows compiler checkout that builds use.
WINDOWS_COMPILER_PARTS = (
    "bin/elisac-stage1.exe",
    "build/runtime/elisacore_runtime.o",
    "elisacore_std",
    "scripts",
    "LICENSE",
)


def host_tag(system=None, machine=None, shell=None):
    """This computer as bundles name it, such as `linux-x64`."""
    system = system or platform.system()
    machine = machine or platform.machine()
    shell = os.environ.get("MSYSTEM") if shell is None else shell
    # MSYS2's Python reports names such as MINGW64_NT-10.0-26100, and always
    # x86_64, as MSYS2 itself is an x86-64 program on arm64 as well.
    if "_NT" in system:
        return "windows-arm64" if shell == "CLANGARM64" else "windows-x64"
    architecture = {"aarch64": "arm64", "x86_64": "x64", "AMD64": "x64"}.get(machine, machine)
    return f"{system.lower()}-{architecture}"


def on_windows():
    return host_tag().startswith("windows-")


def required_files():
    """The files every bundle for this computer must hold."""
    if on_windows():
        return ("bin/elisapkg.exe", "compiler/bin/elisac-stage1.exe",
                "compiler/build/runtime/elisacore_runtime.o")
    return ("bin/elisapkg", "compiler/bin/elisac-stage1",
            "compiler/bin/elisac-stage1.provenance.json",
            "compiler/scripts/elisac_stage1.sh",
            "compiler/build/runtime/elisacore_runtime.o")


def manager_name():
    return "elisapkg.exe" if on_windows() else "elisapkg"


def compiler_parts(compiler):
    """Pairs of a path to pack and its name below the bundle's `compiler`.

    A macOS or Linux snapshot holds only what belongs in a bundle. On Windows
    the compiler stands in a whole checkout.
    """
    if not on_windows():
        return [(compiler, "")]
    missing = [part for part in WINDOWS_COMPILER_PARTS if not (compiler / part).exists()]
    if missing:
        raise ValueError(f"the compiler checkout {compiler} is missing {', '.join(missing)}")
    return [(compiler / part, "/" + part) for part in WINDOWS_COMPILER_PARTS]


def default_home():
    """The elisapkg home, as elisapkg itself chooses it."""
    configured = os.environ.get("ELISAPKG_HOME")
    if configured:
        return Path(configured)
    # An MSYS2 shell has a home of its own, where elisapkg keeps nothing.
    profile = os.environ.get("USERPROFILE") if on_windows() else None
    return Path(shell_path(profile) if profile else "~") / ".elisapkg"


def shell_path(path):
    """`C:\\Users\\me` as an MSYS2 program names it, `/c/Users/me`."""
    drive = re.fullmatch(r"([A-Za-z]):[\\/](.*)", path)
    return f"/{drive[1].lower()}/{drive[2]}".replace("\\", "/") if drive else path


def displayed(path):
    """`path` as the user's settings take it: `C:\\Users\\me` on Windows."""
    drive = re.fullmatch(r"/([A-Za-z])/(.*)", str(path)) if on_windows() else None
    return f"{drive[1].upper()}:/{drive[2]}".replace("/", "\\") if drive else str(path)


def command_files(commands):
    """The files an installation adds to the directory `commands`."""
    names = ["elisapkg.exe"] if on_windows() else ["elisapkg", "elisac-stage1"]
    return [commands / name for name in names]


def starts_bundle(command, prefix):
    """Whether the file `command` is one that `prepare_commands` made."""
    if on_windows():
        # The program itself, as the bundle holds it.
        original = prefix / "bin/elisapkg.exe"
        return (command.is_file() and original.is_file()
                and command.read_bytes() == original.read_bytes())
    return command.is_file() and f"root={quote(str(prefix))}\n".encode() in command.read_bytes()


def compiler_command(prefix, commands):
    return (prefix / "compiler/bin/elisac-stage1.exe" if on_windows()
            else commands / "elisac-stage1")


def prepare_commands(prefix, commands, home):
    """Make the programs of the bundle at `prefix` start from `commands`."""
    if on_windows():
        # elisapkg finds the compiler through the `bundled` toolchain, so the
        # program itself is all that `commands` needs.
        shutil.copyfile(prefix / "bin/elisapkg.exe", commands / "elisapkg.exe")
        (commands / "elisapkg.exe").chmod(0o755)
    else:
        write_launchers(prefix, commands, home)


def homebrew_stable_path(path):
    """The `opt` link that keeps a Homebrew `Cellar` path working across upgrades.

    `PREFIX/Cellar/FORMULA/VERSION/REST` becomes `PREFIX/opt/FORMULA/REST`;
    any other path gives None.
    """
    parts = PurePosixPath(path).parts
    if "Cellar" not in parts:
        return None
    cellar = parts.index("Cellar")
    if len(parts) < cellar + 4:
        return None
    return str(PurePosixPath(*parts[:cellar], "opt", parts[cellar + 1], *parts[cellar + 3:]))


def llvm_config_selection(recorded, major):
    """Shell lines that set LLVM_CONFIG unless the caller did.

    The compiler records the llvm-config it was built with. A package manager
    removes that file when it upgrades LLVM to a new patch release, which the
    compiler accepts, so the lines then try Homebrew's stable link to the same
    formula, if it reports LLVM `major`, and then `llvm-config-MAJOR` on PATH.
    """
    lines = ['if [ -z "${LLVM_CONFIG:-}" ]; then\n',
             f'  if [ -x {quote(recorded)} ]; then export LLVM_CONFIG={quote(recorded)};\n']
    stable = homebrew_stable_path(recorded)
    if stable is not None:
        lines.append(f'  elif [ -x {quote(stable)} ] && case "$({quote(stable)} --version 2>/dev/null)" in '
                     f'{major}.*) true ;; *) false ;; esac; then export LLVM_CONFIG={quote(stable)};\n')
    versioned = quote("llvm-config-" + major)
    lines += [f'  elif command -v {versioned} >/dev/null 2>&1; then\n',
              f'    export LLVM_CONFIG="$(command -v {versioned})";\n',
              '  fi\n',
              'fi\n']
    return "".join(lines)


def write_launchers(prefix, commands, home):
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
    # The compiler's freshness check compares it with its sources, which a
    # bundle does not hold; its digest was checked when it was installed.
    launcher_root += ('ELISA_ALLOW_STALE_STAGE1="${ELISA_ALLOW_STALE_STAGE1:-1}"\n'
                      'export ELISA_ALLOW_STALE_STAGE1\n')
    llvm = metadata["llvm_toolchain"]
    major = re.match(r"[0-9]+", llvm["llvm_version"])
    if major is None:
        raise ValueError("compiler receipt has no LLVM major version")
    launcher_root += llvm_config_selection(llvm["llvm_config_path"], major.group())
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
