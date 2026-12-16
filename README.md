# Elisa Packaging System

**elisapkg** manages Elisa projects. Use it to create a project, declare dependencies, record the exact inputs in a lockfile, and build or package the result. The package manager itself is written in Elisa.

**Project status:** Local projects and local path dependencies are supported, and registry dependencies build once `fetch` has verified them. Projects build on Apple Silicon macOS inside a Seatbelt sandbox, and on Linux x86-64 and arm64 inside a Landlock and seccomp sandbox. On Windows x86-64 and arm64, projects build natively from an MSYS2 clang shell, with the compiler at low integrity inside a job object; see [compatibility](docs/compatibility.md#windows). The registry implementation is a signed, file-backed fixture for development. Network downloads, remote installation, and publication are disabled.

## Install

elisapkg runs on Apple Silicon macOS, Linux x86-64 and arm64, and Windows
x86-64 and arm64. Each platform needs an Elisa compiler (a Stage1 executable
and its runtime object) and the tools the compiler links with:

| Platform | Shell | Needs | Build sandbox |
| --- | --- | --- | --- |
| macOS arm64 | any POSIX shell | Xcode Command Line Tools, Python 3, Bash | Seatbelt |
| Linux x86-64, arm64 | any POSIX shell | clang, the system linker, Python 3, Bash; a kernel with Landlock (5.13 or later, as in current Ubuntu, Debian and Fedora) | Landlock and seccomp |
| Windows x86-64, arm64 | MSYS2 CLANG64 (x86-64) or CLANGARM64 (arm64) | MSYS2's clang, lld, LLVM, git, make and Python | low integrity in a job object |

Pick the route for your platform below, then continue with
[using elisapkg](#use-elisapkg). Run `elisapkg doctor` after installing: it
shows the elisapkg home, whether installed programs are on your `PATH`, which
compiler builds select and which sandbox the host provides.

### macOS

Install the Xcode Command Line Tools with `xcode-select --install`. Then
either install a toolchain bundle or build elisapkg from a compiler checkout.

**From a toolchain bundle.** A verified bundle supplies both `elisac-stage1`
and `elisapkg`. Give the installer the archive, as a local path or HTTPS URL,
and its SHA-256 from a trusted source. The compiler needs an LLVM of the
release series the bundle was built with, such as 23.1, and accepts any patch
release of it; set `LLVM_CONFIG` if that LLVM is outside the default search
path. The installer runs a small Elisa program before it registers the
toolchain. Everything goes into [the elisapkg home](docs/elisapkg-home.md),
`~/.elisapkg`: the bundle under `lang/bundled` and the `elisapkg` and
`elisac-stage1` commands in `bin`, where `install --local` also puts
programs, so one `PATH` entry covers them all.

```sh
python3 scripts/install-toolchain.py install elisa-darwin-arm64.tar.gz --sha256 "$ELISA_BUNDLE_SHA256"
export PATH="$HOME/.elisapkg/bin:$PATH"
elisapkg toolchain list
```

Each [release](https://github.com/torarinvik/elisa-pkg/releases) publishes
bundles with their SHA-256 digests. To make one on a host that has a compiler
snapshot and a built `elisapkg`, run `pack`; it prints the SHA-256 to
distribute with the archive:

```sh
python3 scripts/install-toolchain.py pack "$HOME/.elisac/stage1" build/elisapkg elisa-darwin-arm64.tar.gz
```

**From a compiler checkout.** Seed the Elisa compiler as its README
describes, then [build elisapkg](#build-elisapkg-from-a-compiler-checkout).

### Linux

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
[tested with](docs/ci.md#pinned-toolchain), since others may not be able to
build it. The Stage0 compiler that
seeds it comes from a build record when one is available, else from the tip
of Elisa-core; `--stage0-revision` names it explicitly. Sources come from
GitHub unless `--compiler-source` and `--stage0-source` name other git
repositories, such as local clones. A rerun reuses finished steps. The bundle
it leaves in `~/.cache/elisa-bootstrap` installs on other hosts of the same
platform with `install`; they need an LLVM of the same release series, but
not Go or Z3.
See [toolchains](docs/toolchains.md#building-a-bundle-from-source-on-linux)
for each step and its options.

**From a compiler checkout.** Install clang, then
[build elisapkg](#build-elisapkg-from-a-compiler-checkout).

### Windows

elisapkg is a native Windows program. Install
[MSYS2](https://www.msys2.org/) and open the **MSYS2 CLANGARM64** shell on
arm64 or **MSYS2 CLANG64** on x86-64. Run every command in that shell. Install
the toolchain, using the `mingw-w64-clang-x86_64-` prefix under CLANG64:

```sh
pacman -S --needed git make python mingw-w64-clang-aarch64-clang \
  mingw-w64-clang-aarch64-lld mingw-w64-clang-aarch64-llvm mingw-w64-clang-aarch64-z3
```

The bundle installer and `bootstrap` do not support Windows. Get a Windows
Stage1 compiler as the Elisa compiler's `docs/development/windows.md`
describes: compile the compiler and its runtime for Windows on a macOS or
Linux host, then link them in a checkout of the same commit on Windows with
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
only `bin/elisac-stage1.exe` and the runtime object. To run elisapkg from
`cmd.exe` or PowerShell instead, put the toolchain's `bin` directory, such as
`C:\msys64\clangarm64\bin`, on `PATH` first, since builds link with its
clang.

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
[compatibility](docs/compatibility.md#windows) and
[security](docs/security.md) for what differs from macOS and Linux.

### Build elisapkg from a compiler checkout

On macOS or Linux, start in the root of this repository with a separate Elisa
compiler checkout that has an executable Stage1 compiler, its wrapper script,
and a built runtime object. Set the first path below to your checkout. See
[compiler compatibility](docs/compatibility.md) for the supported layout and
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
`ELISA_RUNTIME_OBJ`; see [toolchains](docs/toolchains.md) for the selection
rules.

## Use elisapkg

The examples below call `"$ELISAPKG"`. After a bundle install, set
`ELISAPKG=elisapkg`, since the launcher is on your `PATH`.

### 1. Create and inspect a project

Pick an unused directory name. Run these commands from a directory where you want to create the project.

```sh
"$ELISAPKG" new hello
cd hello
"$ELISAPKG" check-manifest
"$ELISAPKG" resolve
"$ELISAPKG" resolve --frozen
"$ELISAPKG" tree
```

- `src/main.elisa` is the starter program. `"$ELISAPKG" run` builds it and prints `Hello, world!` through the standard library's `print`, which its first line, `include "std:elisacore_runtime.elisa"`, brings in.
- `elisapkg.json` is the **manifest**. It describes the package, targets, and dependencies you want. Add a `description` and a `license` under `package` before you publish; `package` and `publish --dry-run` warn when they are missing.
- `elisapkg.lock` is the **lockfile**. It records the resolved inputs. Commit it alongside the manifest. After an intentional input change, run `resolve` and review the lockfile diff.
- `.elisapkg/` holds generated state and artifacts. `new` and `init` write a `.gitignore` that excludes it, unless the directory already has one.

`new` creates the directory, and `init` creates a package in a directory that already exists, the current one by default. The package and its binary target are named after the directory, `hello`; `--name NAME` chooses another name, and `--lib` creates a library in `src/lib.elisa` instead, with a first test in `tests/main.elisa` that `elisapkg test` runs. Like `cargo init`, `init` keeps an existing `src/main.elisa` or `src/lib.elisa` as the package's entry, and makes a library of a directory that has only `src/lib.elisa`. A name starts with a lowercase letter and has lowercase letters, digits and single hyphens.

### 2. Build and run

```sh
"$ELISAPKG" build --bin hello
"$ELISAPKG" run --bin hello --
```

The default build produces `.elisapkg/build/hello`, or `hello.exe` on Windows. Put program arguments after `--`. Run `elisapkg doctor` to see which build sandbox this host provides.

Like Cargo, elisapkg finds the project from any directory inside it: it looks for `elisapkg.json` in the current directory, then in each parent. It stops at a directory that another user owns or can write to, such as `/tmp`, so a manifest placed there by someone else is never used. `run` starts the program in the directory you ran it from.

### 3. Use a library

A library is a package whose `src/lib.elisa` holds a module named after the package, in CamelCase: `greeting` becomes `Greeting`. Create one next to `hello` and add it as a local dependency:

```sh
cd ..
"$ELISAPKG" new greeting --lib
cd hello
"$ELISAPKG" add --path ../greeting
```

A dependency's public functions are available in your code without an `include` line. Change `src/main.elisa` to call the library's `add`:

```elisa
include "std:elisacore_runtime.elisa"

def main() -> i64:
    print("Hello, world!")
    Greeting::add(2, 3) - 5
```

`"$ELISAPKG" run` prints the greeting and exits with status 0, the value `main` returns. `include "std:..."` names a file of the Elisa standard library, here the core runtime with `print`.

### 4. Preview and create a package archive

```sh
"$ELISAPKG" package --list
"$ELISAPKG" package
"$ELISAPKG" cache verify
```

The preview shows which source files will ship. Packaging writes `.elisapkg/package.tar` and a verification receipt. Creating the archive does not compile or upload it.

### 5. Install and remove a local binary

From the example project directory, use a dedicated prefix under your home directory.

```sh
export ELISAPKG_INSTALL_PREFIX="$HOME/.elisapkg-example"
"$ELISAPKG" install --local --bin hello
"$ELISAPKG_INSTALL_PREFIX/bin/hello"
"$ELISAPKG" uninstall hello
unset ELISAPKG_INSTALL_PREFIX
```

A program is installed under the name of its `bin` target, so a package with several programs can have them all installed. Without a custom prefix, the binary goes under `$HOME/.elisapkg/bin` in the [elisapkg home](docs/elisapkg-home.md). On Windows, `HOME` falls back to `USERPROFILE`. Use the full path to run it if that directory is missing from your `PATH`. Keep the same prefix for uninstall so it can find the receipt and check that the installed file still matches.

### 6. Work on several packages at once

A workspace groups packages that are developed together. Put an `elisapkg-workspace.json` next to them:

```json
{"schema-version": 1, "members": ["app", "util"]}
```

Add `--workspace` to a project command to run it in every member, in the listed order. It works from that directory and from anywhere inside it:

```sh
"$ELISAPKG" check-manifest --workspace
"$ELISAPKG" build --workspace
"$ELISAPKG" test --workspace
```

Each member is an ordinary package with its own `elisapkg.json` and `elisapkg.lock`. A note on standard error names each member before its output. The command stops at the first member that fails and exits with that member's status. `run`, `install`, `uninstall` and `publish` name one package, so they don't accept `--workspace`; `add` and `remove` edit one manifest, so run those in the member's directory, and `update` accepts `--workspace` only without package names.

## Verifying a CI build candidate

The macOS workflow can produce a downloadable build candidate with an attested executable, provenance manifest, archive, and checksum. Follow the verification commands before running a downloaded binary. [CI candidate verification](docs/ci.md#verify-a-candidate)

## Command reference

Run project commands from anywhere inside the project; elisapkg finds `elisapkg.json` in the current directory or a parent. Where supported, `--manifest-path PATH` selects a different project directory or its `elisapkg.json`. Run `elisapkg --help` for the full command list, and `elisapkg help COMMAND` or `elisapkg COMMAND --help` for one command's usage and options. A misspelled command gets a suggestion, and every failure prints an `error:` line that says why. The `error:`, `warning:` and `note:` labels are colored when standard error is a terminal; `--color always|never` overrides that, and `NO_COLOR` turns colors off. `build --verbose` also reports the target, compiler files and sandbox it uses. Compiler messages about the Elisa standard library and other code outside your project are hidden, as Cargo hides warnings from code you do not edit, unless a failed compile has no message about your own code; `--verbose` shows them. Progress lines such as `built …` go to standard error, so standard output holds only a command's result or, for `run`, the program's own output.

| I want to… | Command | What it does |
| --- | --- | --- |
| Add a registry package | `add json-lite` | Adds the newest stable release that is not yanked as `^VERSION`. Give `--version RANGE` to choose the range yourself. `add json-lite text-tools@^2.0.0` adds several at once, or none if one fails. |
| Add a sibling library | `add --path ../my-lib` | Adds a local dependency under the name in its manifest; `add my-lib --path ../my-lib` also checks that name. The path starts where you run the command; `elisapkg.json` stores it relative to the project. Local dependency builds require exactly one library target per dependency. |
| Use a library only in tests | `add --path ../my-probe --dev` | Adds it to `dev-dependencies`, locks it with the other dependencies, compiles it into `test` targets, and leaves it out of `bin` and `lib` builds. A package with dev-dependencies cannot be packaged yet. |
| Remove a dependency | `remove my-lib` | Removes it from `dependencies` or `dev-dependencies` and resolves the lockfile again. |
| Update the lockfile | `update`, or `update json-lite` for one package | Resolves every locked dependency again, or only the named one and what it needs, then lists each package it updated, added or removed. `update --dry-run` only shows what would change. |
| Review dependency selections | `tree` or `why my-lib` | Updates `elisapkg.lock` if needed, as `build` does, then draws the locked packages as a tree, each under the packages that declare it, with its source; or prints the chain of dependencies that brings a package in, such as `app -> http -> url`. Registry packages are nested once `fetch` has cached their metadata; until then they are listed under the root as `indirect`. Dev-dependencies are marked `dev`. |
| Find a registry package | `search json` | Lists the registry packages whose names contain `json`, each with its newest stable release, as `name = "1.2.0"`. A name is listed only when its signed index verifies; a note counts the ones left out. It needs no project. |
| See a package's releases | `info json-lite` | Lists the versions in its signed index, newest first, and marks yanked releases and prereleases. It needs no project. |
| Find newer releases | `outdated` | Lists locked registry packages whose signed index has a newer stable release that is not yanked. It changes nothing. `update NAME` moves to the newest release your version requirement allows; for a newer one, change the requirement in `elisapkg.json` first. |
| Check a committed lockfile | `resolve --frozen` | Verifies the lockfile without rewriting it. |
| Verify locked dependencies | `fetch --locked` | Checks local sources and verifies signed releases from the configured file-backed registry. Use `fetch --offline` to check cached registry releases. Builds use only fetched releases and never contact the registry. |
| Describe the project to a tool | `metadata` | Prints the project's folder, package fields, targets and dependencies as one line of JSON. |
| Build everything | `build`, or `build --all-targets` to include tests | Builds every `bin` and `lib` target in manifest order, stopping at the first failure. Name one target with `--bin`, `--lib` or `--test`. |
| Check without building | `check`, or `check --all-targets` to include tests | Type-checks and verifies the same targets `build` would compile, in the build sandbox. It writes no artifact. |
| Build and run a program | `run`, or `run --bin app -- ARGS` | Builds the default binary target, then runs it in the directory you ran `elisapkg` from, passing the arguments after `--`. The command exits with the program's status. |
| Build a release binary | `build --bin app --release` | Places the binary under `.elisapkg/build/release/`. |
| Run the tests | `test`, or `test --test app-tests` for one | Builds and runs every test target declared in the manifest, printing `test NAME ... ok` or `FAILED` for each, then `test result: ok. 2 passed; 0 failed`. A failing target does not stop the others, and the command exits with the first failure's status. |
| Install a local binary | `install --local`, or `install --local --bin app` for one of several | Builds the first `bin` target, or the named one, and installs it under `$HOME/.elisapkg/bin` by default. The program gets the target's name. `install --path PATH` installs the project at PATH. Installing again replaces the earlier version. |
| List installed binaries | `install --list` | Shows each installed program with its version and path. |
| Remove that installation | `uninstall app` | Removes the binary only if it matches its installation receipt. |
| Use the Elisa agent | `agent install`, then `agent ARGS` | Installs a released Elisa agent core, or with `agent link PATH` uses a local checkout, and runs its `elisa-agent` command. See [the elisapkg home](docs/elisapkg-home.md#the-elisa-agent). |
| Manage compilers | `toolchain link NAME PATH`, `toolchain list`, `toolchain default NAME` | Registers Elisa compiler checkouts and picks the one builds use, like `rustup`. See [toolchains](docs/toolchains.md). |
| Check a signed registry | `registry trust NAME ROOT`, `registry check NAME FOLDER [PACKAGE...]` | Verifies a copy of a signed registry in a folder, with its packages. Nothing is downloaded. See [the TUF profile](docs/tuf-profile.md). |
| Use packages from a signed registry | `registry trust primary ROOT`, then `add`, `fetch` and `build` | Reads the copy in the folder that `ELISAPKG_REGISTRY_DIR` names, and checks every signature, also in each later build. See [the guide](docs/using-a-signed-registry.md). |
| Prepare a signed release | `registry release NAME FOLDER ARCHIVE OUTPUT`, then `registry sign` | Writes the exact bytes that a publisher signs, and adds the signature. `registry yank`, `unyank` and `revoke` change an earlier release. elisapkg never sees the private key and uploads nothing. See [the guide](docs/publishing-to-a-signed-registry.md). |
| Create a signed registry | `registry create`, `registry targets NAME FOLDER OUTPUT PACKAGE KEY` | Prepares a root file from the public keys of its roles, and lists packages with the keys that may publish them. See [the guide](docs/running-a-signed-registry.md). |
| Change the keys of a signed registry | `registry add-key`, `registry remove-key`, `registry root` | Replaces the key of a role or a package without a moment in which clients refuse the registry, and renews the root file. |
| Remove a package from a signed registry | `registry remove NAME FOLDER OUTPUT PACKAGE` | Hides every release of the package. The name stays protected: only a key that signed its releases can bring it back. |
| Run a signed registry | `registry snapshot`, `registry timestamp`, then `registry update` | Accepts signed releases into a registry in a folder, and renews its files before they expire. An update is checked as a whole before anything is stored. See [the guide](docs/running-a-signed-registry.md). |
| Diagnose the setup | `doctor` | Shows the elisapkg home and whether its installed programs are on `PATH`, which compiler builds select, and which build sandbox this host provides. |
| Check the verification cache | `cache verify`, or `cache gc --dry-run` | Checks the cached verification records, or lists the entries no lockfile uses anymore without removing them. |
| Remove generated build outputs | `clean` | Removes known local build and package outputs and extracted registry releases, or says there is nothing to clean; the verified download cache is kept. |
| Complete commands in the shell | `completions bash` | Prints a completion script for bash, zsh or fish; `elisapkg help completions` says where each shell loads it from. |
| Check release inputs | `publish --dry-run` | Validates release inputs and deterministic archive contents without uploading. |

For scripts, `--json` prints one JSON document with a `"schema-version"`
field instead of text. It works with `check-manifest`, `info`, `metadata`,
`outdated`, `publish --dry-run`, `resolve`, `search`, `tree` and `why`; other
commands reject it rather than print text a script would fail to parse.

For scripts, elisapkg uses exit status `0` for success, `2` for usage errors
(including a project command run outside any project, and an invalid
`elisapkg.json`),
`3` for resolution failures, `4` for source failures, `5` for verification or
security failures, `6` for build failures, `7` for operation failures, and
`130` for cancellation. Once a program starts through `run` or `test`, a
normal exit returns the program's status, and a program stopped by a signal
returns 128 plus the signal number, such as `139` for a segmentation fault.

## Troubleshooting

- **Missing compiler, wrapper, or runtime:** Check that your Elisa compiler checkout has `bin/elisac-stage1` (`bin/elisac-stage1.exe` on Windows), `scripts/elisac_stage1.sh`, and `build/runtime/elisacore_runtime.o`. Bootstrap the compiler in that checkout first if its Stage1 or runtime artifacts are missing.
- **No Elisa compiler is set up:** Run `doctor` to see which compiler builds select. Link a checkout with `elisapkg toolchain link NAME PATH`, or set `ELISAPKG_COMPILER` to the absolute path of the trusted compiler wrapper.
- **Manifest or target not found:** Run the command inside the project; elisapkg looks for `elisapkg.json` in the current directory and its parents, but not past a directory other users can write to. Otherwise check the target's `name` and `kind` in `elisapkg.json`. Use [the manifest reference](docs/manifest.md) when defining a new target.
- **Frozen lock is stale:** Review the source or dependency changes. If they're intentional, run `resolve` and review the updated `elisapkg.lock`.
- **The lockfile cannot be read:** `elisapkg.lock` is damaged, has merge conflicts, or was written by a newer elisapkg. Restore it from version control. Deleting it also works, but the next `resolve` may then select other versions.
- **A project file could not be written:** elisapkg writes `elisapkg.lock` and the `.elisapkg` directory in the project. Check that both belong to you, for example after running elisapkg with `sudo`.
- **Could not lock the project:** Commands started side by side in one project take turns, and each waits up to 10 seconds. If that was not enough, let the other command finish, then run this one again.
- **Project transaction recovery failed:** Let any active package edit finish, then retry. If recovery still fails, preserve `elisapkg.json`, `elisapkg.lock` if present, and the files named `.elisapkg/transaction.*` together for inspection. Run `elisapkg doctor` for toolchain diagnostics while recovery is blocked.
- **Sandbox unavailable:** Project builds run only inside the build sandbox: Seatbelt on macOS, Landlock on Linux, low integrity on Windows. On macOS, an installed `sandbox-exec` alone does not prove a profile can run. On Linux, `doctor` reports the Landlock version; a kernel without Landlock, or one booted without it in its `lsm=` list, cannot build projects. On Windows, a build stops if it cannot label its scratch directory or lower the compiler's integrity level.
- **Windows signature checks fail:** Install OpenSSL under `C:\Program Files\OpenSSL`, or remove other users' write access to `C:\msys64`. See [compatibility](docs/compatibility.md#windows).
- **Destination already holds a package:** `init` also refuses a directory when a directory above it is writable by other users. A group-writable directory is accepted when its group is your own private group, as under a `umask` of `0002`.
- **Local install refused:** Installing replaces only a program elisapkg installed itself and that still matches its receipt. If another file is in the way, or the program was changed, delete that file first, or choose another private, trusted directory with `ELISAPKG_INSTALL_PREFIX`.
- **Installed program not found:** `install` warns when the prefix's `bin` directory, `~/.elisapkg/bin` by default, is not on `PATH`. Add it to `PATH` in your shell's startup file.
- **Files in the project changed during the build:** Every file in the project is a build input, so a build that writes its log inside the project, as in `elisapkg build > build.log`, changes its own inputs and is not published. Write logs outside the project.

## How it works

Local resolution records dependencies in a deterministic lockfile with SHA-256 identities for manifests and source trees. Local library targets are compiled in dependency order. Builds compile verified source snapshots and require the Stage1 semantic gate. They reuse a previous artifact only when its receipt and verified inputs match, including the source, lockfile, and selected toolchain identities. Packaging writes a bounded, deterministic ustar archive with normalized metadata.

The build sandbox restricts compiler file access and denies network access. **`run` and `test` execute package code with your user account's permissions.** Only run code you trust. The [security model](docs/security.md) describes the sandbox's limits.

The local registry fixture verifies detached Ed25519 signatures, expiry, cached evidence, and persisted rollback state. It can resolve and cache fixture packages, and `build`, `run`, `test` and `check` compile them once `fetch` has verified them: a build re-verifies the cache offline, never contacts the registry, and extracts each release from its verified archive bytes. The production TUF profile is documented separately and is not implemented. See [the registry guide](docs/registry.md), [threat model](docs/threat-model.md), and [security reporting policy](SECURITY.md). [The changelog](CHANGELOG.md) lists what changed in each version.

## Documentation and development

| Reference | Covers |
| --- | --- |
| [Manifest](docs/manifest.md) and [lockfile](docs/lockfile.md) | JSON schemas, targets, dependencies, and lockfile formats |
| [Architecture](docs/architecture.md) and [decisions](docs/decisions.md) | Elisa modules, public interfaces, and the private POSIX FFI boundary |
| [Compiler compatibility](docs/compatibility.md) | Bootstrap paths, host support, and toolchain constraints |
| [Coming from Cargo or pip](docs/coming-from-cargo-and-pip.md) | The Cargo and pip commands you know, mapped to elisapkg, and what is not available yet |
| [Toolchains](docs/toolchains.md) | Linking compiler checkouts, how builds select a compiler, and planned toolchain installs |
| [The elisapkg home](docs/elisapkg-home.md) | What elisapkg keeps in `~/.elisapkg`, its overrides, and moving from older releases |
| [CI and regression checks](docs/ci.md) | Development checks and host requirements |
| [Using a signed registry](docs/using-a-signed-registry.md) | Trusting one, and using its packages in a project |
| [Publishing to a signed registry](docs/publishing-to-a-signed-registry.md) | Adding and withdrawing releases, step by step |
| [Running a signed registry](docs/running-a-signed-registry.md) | Creating one, adding packages, accepting releases, and renewing its files |
| [TUF profile](docs/tuf-profile.md) | Requirements for future production registry support |

Source lives in `src/`. Build and regression tooling lives in `scripts/`. With the toolchain configured, `make build` builds the CLI, `make lint` checks layout and Elisa semantics, and `make test` runs the regression suite on macOS or Linux. On Windows, `scripts/windows_smoke.sh` covers the platform layer from an MSYS2 clang shell.

See [LICENSE](LICENSE) for license terms.
