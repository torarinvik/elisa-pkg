# Installing elisapkg

elisapkg runs on Apple Silicon macOS, Linux x86-64 and arm64, and Windows
x86-64 and arm64. Every change is tested on all of these except arm64 Linux.
Each platform needs an Elisa compiler (a Stage1 executable and its runtime
object) and the tools the compiler links with:

| Platform | Shell | Needs | Build sandbox |
| --- | --- | --- | --- |
| macOS arm64 | any POSIX shell | Xcode Command Line Tools, Python 3, Bash | Seatbelt |
| Linux x86-64, arm64 | any POSIX shell | clang, the system linker, Python 3, Bash; a kernel with Landlock (5.13 or later, as in current Ubuntu, Debian and Fedora) | Landlock and seccomp |
| Windows x86-64, arm64 | MSYS2 CLANG64 (x86-64) or CLANGARM64 (arm64) | MSYS2's clang, lld, LLVM, git, make and Python | low integrity in a job object |

Pick the route for your platform below, then continue with
[getting started](getting-started.md). Run `elisapkg doctor` after installing: it
shows the elisapkg home, whether installed programs are on your `PATH`, which
compiler builds select and which sandbox the host provides.

## macOS

Install the Xcode Command Line Tools with `xcode-select --install`. Then
install a toolchain bundle, build one from source in one command, or build
elisapkg from a compiler checkout.

**From a toolchain bundle.** A verified bundle supplies both `elisac-stage1`
and `elisapkg`. Give the installer the archive, as a local path or HTTPS URL,
and its SHA-256 from a trusted source. The compiler needs an LLVM of the
release series the bundle was built with, such as 23.1, and accepts any patch
release of it; set `LLVM_CONFIG` if that LLVM is outside the default search
path. The installer runs a small Elisa program before it registers the
toolchain. Everything goes into [the elisapkg home](elisapkg-home.md),
`~/.elisapkg`: the bundle under `lang/bundled` and the `elisapkg` and
`elisac-stage1` commands in `bin`, where `install --local` also puts
programs, so one `PATH` entry covers them all.

```sh
python3 scripts/install-toolchain.py install elisa-darwin-arm64.tar.gz --sha256 "$ELISA_BUNDLE_SHA256"
export PATH="$HOME/.elisapkg/bin:$PATH"
elisapkg toolchain list
```

Each [release](https://github.com/torarinvik/elisa-pkg/releases) publishes
bundles, named `elisa-toolchain-DATE-PLATFORM.tar.gz`, with their SHA-256
digests. A compiler normally checks that it was built from the sources beside
it, with this computer's LLVM and linker. A bundle holds no sources, and its
digest was checked when it was installed, so the `elisapkg` and `elisac-stage1`
commands of a bundle switch that check off with `ELISA_ALLOW_STALE_STAGE1=1`.
Set it to `0` yourself to keep the check.

To make a bundle on a host that has a compiler
snapshot and a built `elisapkg`, run `pack`; it prints the SHA-256 to
distribute with the archive:

```sh
python3 scripts/install-toolchain.py pack "$HOME/.elisac/stage1" build/elisapkg elisa-darwin-arm64.tar.gz
```

**From source in one command.** This builds the newest elisapkg from this
checkout, together with the compiler revision it is
[tested with](ci.md#pinned-toolchain), and installs both as a bundle. Install
LLVM, Go and Z3 first, for example with `brew install llvm go z3`:

```sh
python3 scripts/install-toolchain.py bootstrap --compiler-revision "$ELISA_COMPILER_REVISION"
export PATH="$HOME/.elisapkg/bin:$PATH"
elisapkg doctor
```

It runs the same steps as on Linux, without `--provision`; see
[toolchains](toolchains.md#building-a-bundle-from-source). A first build takes
a while, because it builds and seeds the compiler from source.

**From a compiler checkout.** Seed the Elisa compiler as its README
describes, then [build elisapkg](#build-elisapkg-from-a-compiler-checkout).

## Linux

Bundles install as on macOS, named for the platform: `elisa-linux-x64.tar.gz`
or `elisa-linux-arm64.tar.gz`.

**From source in one command.** With no Elisa compiler on the host,
`bootstrap` builds the compiler and `elisapkg` from a pinned compiler
revision, packs them into a bundle, and installs it. `--provision` first
installs LLVM's newest stable release from apt.llvm.org on Debian or Ubuntu,
unless an LLVM at least that new is installed, and Go and Z3 releases checked
against pinned SHA-256 digests. Installing LLVM uses `sudo` unless you're
root. The compiler builds against the newest LLVM installed.

```sh
python3 scripts/install-toolchain.py bootstrap --provision --compiler-revision "$ELISA_COMPILER_REVISION"
export PATH="$HOME/.elisapkg/bin:$PATH"
elisapkg doctor
```

The revision is a full Elisa-compiler commit hash. Use the one that elisapkg is
[tested with](ci.md#pinned-toolchain), since others may not be able to
build it. The Stage0 compiler that
seeds it comes from a build record when one is available, else from the tip
of Elisa-core; `--stage0-revision` names it explicitly. Sources come from
GitHub unless `--compiler-source` and `--stage0-source` name other git
repositories, such as local clones. A rerun reuses finished steps. The bundle
it leaves in `~/.cache/elisa-bootstrap` installs on other hosts of the same
platform with `install`; they need an LLVM of the same release series, but
not Go or Z3.
See [toolchains](toolchains.md#building-a-bundle-from-source)
for each step and its options.

**From a compiler checkout.** Install clang, then
[build elisapkg](#build-elisapkg-from-a-compiler-checkout).

## Windows

elisapkg is a native Windows program. Install
[MSYS2](https://www.msys2.org/) and open the **MSYS2 CLANG64** shell, or **MSYS2
CLANGARM64** on arm64. Keep MSYS2 in its default folder, `C:\msys64`. Run every
command in that shell. Install the toolchain, using the
`mingw-w64-clang-aarch64-` prefix on arm64:

```sh
pacman -S --needed git make python mingw-w64-clang-x86_64-clang \
  mingw-w64-clang-x86_64-lld mingw-w64-clang-x86_64-llvm mingw-w64-clang-x86_64-z3
```

If you have a Windows toolchain archive and its SHA-256, install it from a
checkout of this repository:

```sh
python3 scripts/install-toolchain.py install elisa-windows-x64.tar.gz --sha256 SHA256
```

This puts elisapkg and the Elisa compiler in `%USERPROFILE%\.elisapkg`. Add
`%USERPROFILE%\.elisapkg\bin` to your `PATH` in the Windows settings, under
"Edit environment variables for your account". `elisapkg` then works in
PowerShell and `cmd.exe` too. Keep MSYS2 installed, because builds use its clang.

No release has a Windows archive yet, so for now build both programs as below.
You can then make an archive of them for other computers:

```sh
python3 scripts/install-toolchain.py pack "$ELISA_COMPILER_ROOT" build/elisapkg.exe elisa-windows-x64.tar.gz
```

### Build both programs for Windows

`bootstrap` does not support Windows. Get a Windows Stage1 compiler as the Elisa
compiler's `docs/development/windows.md` describes: compile the compiler and its
runtime for Windows on a macOS or Linux host, then link them in a checkout of the same commit on Windows with
`scripts/link_windows_stage1.sh`. That writes `bin/elisac-stage1.exe` and
`build/runtime/elisacore_runtime.o`. Such a compiler has no seed record, so
set `ELISA_ALLOW_STALE_STAGE1=1` before you build:

```sh
export ELISA_COMPILER_ROOT="/c/path/to/elisa-compiler"
export ELISA_ALLOW_STALE_STAGE1=1
./scripts/build.sh
export ELISAPKG="$(pwd)/build/elisapkg.exe"
"$ELISAPKG" toolchain link dev "$ELISA_COMPILER_ROOT"
"$ELISAPKG" doctor
```

On Windows the build writes `build/elisapkg.exe`, and `toolchain link` needs
only `bin/elisac-stage1.exe` and the runtime object. elisapkg also runs from
`cmd.exe` and PowerShell. It finds MSYS2's clang itself, so MSYS2 does not have
to be on `PATH`.

Two features need software outside MSYS2:

- **Registry signatures** are checked with OpenSSL from a location only
  administrators can change: `C:\Program Files\OpenSSL` (or `OpenSSL-Win64`,
  `OpenSSL-Win64-ARM`), or Git for Windows. Every signed-in user can modify
  `C:\msys64` by default, so MSYS2's own OpenSSL is refused until that write
  access is removed.
- **The Elisa agent** needs a native Windows Python: the python.org
  installer's, or an MSYS2 CLANG64, CLANGARM64 or UCRT64 one. MSYS2's
  `/usr/bin/python3` is a POSIX build that native programs cannot start.

The build sandbox on Windows only limits where the compiler can write; it can
still read your files and use the network. See
[compatibility](compatibility.md#windows) and
[security](security.md) for what differs from macOS and Linux.

## Upgrade or remove elisapkg

To upgrade an installation that came from a toolchain archive, install the newer
archive the same way:

```sh
python3 scripts/install-toolchain.py install NEWER_ARCHIVE --sha256 SHA256
```

The new version takes over only after it has compiled and run a small program. If
it cannot, or the upgrade is interrupted, you keep the version you had. Programs
you installed, your keys and your projects are not touched.

To remove elisapkg and its compiler:

```sh
python3 scripts/install-toolchain.py uninstall
```

Installed programs, trusted keys and the package cache stay in
[the elisapkg home](elisapkg-home.md). Delete that folder too if you want
nothing left, and take its `bin` folder off your `PATH`.

If you built elisapkg yourself, upgrade by updating your checkout and building
again.

## Build elisapkg from a compiler checkout

On macOS or Linux, start in the root of this repository with a separate Elisa
compiler checkout that has an executable Stage1 compiler, its wrapper script,
and a built runtime object. Set the first path below to your checkout. See
[compiler compatibility](compatibility.md) for the supported layout and
compiler versions.

```sh
export ELISA_COMPILER_ROOT="/absolute/path/to/elisa-compiler"
./scripts/build.sh
export ELISAPKG="$(pwd)/build/elisapkg"
"$ELISAPKG" toolchain link dev "$ELISA_COMPILER_ROOT"
"$ELISAPKG" --help
"$ELISAPKG" doctor
```

The script uses the checkout's `bin/elisac-stage1`, `scripts/elisac_stage1.sh`
and `build/runtime/elisacore_runtime.o`; set `ELISA_STAGE1_BIN`,
`ELISA_COMPILER_WRAPPER` or `ELISA_RUNTIME_OBJ` to use others. It does not
download a toolchain. A successful build creates `build/elisapkg`, and the
example saves its absolute path so it still works after you change
directories. `toolchain link` registers the checkout once as the default
toolchain, so builds find its compiler and runtime without environment
variables. To select the compiler through the environment instead, set
`ELISAPKG_COMPILER` to the wrapper together with `ELISA_STAGE1_BIN` and
`ELISA_RUNTIME_OBJ`; see [toolchains](toolchains.md) for the selection
rules.

## Trying a build from CI

The macOS workflow can produce a downloadable build candidate with an attested executable, provenance manifest, archive, and checksum. Follow the verification commands before running a downloaded binary. [CI candidate verification](ci.md#verify-a-candidate)
