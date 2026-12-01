# Elisa Packaging System

**elisapkg** manages Elisa projects. Use it to create a project, declare dependencies, record the exact inputs in a lockfile, and build or package the result. The package manager itself is written in Elisa.

**Project status:** Local projects and local path dependencies are supported. Projects build on Apple Silicon macOS inside a Seatbelt sandbox, and on Linux x86-64 and arm64 inside a Landlock and seccomp sandbox. On Windows x86-64 and arm64, projects build natively from an MSYS2 clang shell, with the compiler at low integrity inside a job object; see [compatibility](docs/compatibility.md#windows). The registry implementation is a signed, file-backed fixture for development. Network downloads, remote installation, and publication are disabled.

## Quick start

### Install a prebuilt toolchain bundle

A verified toolchain bundle supplies both `elisac-stage1` and `elisapkg`.
Give the installer a matching local archive or HTTPS URL, and its SHA-256
from a trusted source. The compiler also needs the LLVM version used to
build the bundle. The installer runs a small Elisa program before it
registers the toolchain.

```sh
python3 scripts/install-toolchain.py install elisa-linux-x64.tar.gz --sha256 "$ELISA_BUNDLE_SHA256"
export PATH="$HOME/.elisa/bin:$PATH"
elisapkg toolchain list
```

For now, build bundles from a working compiler snapshot and a native
`elisapkg` binary on the target platform. The bundle command prints the
SHA-256 to distribute with the archive.

```sh
python3 scripts/install-toolchain.py pack "$HOME/.elisac/stage1" build/elisapkg elisa-linux-x64.tar.gz
```

### Build the toolchain from source on Linux

On Linux x64 or arm64 with no Elisa compiler, one command builds the
compiler and `elisapkg` from a pinned compiler revision, packs them into a
bundle, and installs it. `--provision` first installs LLVM's newest stable
release from apt.llvm.org on Debian or Ubuntu, unless an LLVM at least that
new is installed, and Go and Z3 releases checked against pinned SHA-256
digests. The compiler builds against the newest LLVM installed.

```sh
python3 scripts/install-toolchain.py bootstrap --provision --compiler-revision "$ELISA_COMPILER_REVISION"
export PATH="$HOME/.elisa/bin:$PATH"
```

The revision is a full Elisa-compiler commit hash. The Stage0 compiler that
seeds it comes from a build record when one is available, else from the tip
of Elisa-core; `--stage0-revision` names it explicitly. Sources come from
GitHub unless `--compiler-source` and `--stage0-source` name other git
repositories, such as local clones. See
[toolchains](docs/toolchains.md#building-a-bundle-from-source-on-linux) for
what each step does and what it needs.

### 1. Build elisapkg

Start in the root of this repository. You'll need Bash, Python 3, and a separate Elisa compiler checkout with an executable Stage1 compiler, its wrapper script, and a built runtime object. Set the first path below to your actual compiler checkout. See [compiler compatibility](docs/compatibility.md) for the supported toolchain layout.

```sh
export ELISA_COMPILER_ROOT="/absolute/path/to/elisa-compiler"
export ELISA_STAGE1_BIN="$ELISA_COMPILER_ROOT/bin/elisac-stage1"
export ELISA_RUNTIME_OBJ="$ELISA_COMPILER_ROOT/build/runtime/elisacore_runtime.o"

./scripts/build.sh
export ELISAPKG="$(pwd)/build/elisapkg"
"$ELISAPKG" --help
"$ELISAPKG" doctor
```

A successful build creates `build/elisapkg`. The example saves its absolute path so it still works after you change directories. If your checkout uses a different wrapper location, set `ELISA_COMPILER_WRAPPER` to that executable before running the script. The script uses your existing compiler checkout and does not download a toolchain.

### 2. Create and inspect a project

Pick an unused directory name. Run these commands from a directory where you want to create the project.

```sh
"$ELISAPKG" init hello-elisa
cd hello-elisa
"$ELISAPKG" check-manifest
"$ELISAPKG" resolve
"$ELISAPKG" resolve --frozen
"$ELISAPKG" tree
```

- `src/main.elisa` is the starter program. It exits successfully without printing anything.
- `elisapkg.json` is the **manifest**. It describes the package, targets, and dependencies you want.
- `elisapkg.lock` is the **lockfile**. It records the resolved inputs. Commit it alongside the manifest. After an intentional input change, run `resolve` and review the lockfile diff.
- `.elisapkg/` holds generated state and artifacts. Add it to your project's Git ignore rules.

The generated package and binary target are named `app`, even though the example directory is named `hello-elisa`. The manifest controls those names.

### 3. Build and run

Register your trusted compiler checkout once as the default toolchain. Builds then find its wrapper, Stage1, and runtime without environment variables. macOS also needs the Xcode Command Line Tools or a supported Xcode installation. Linux needs clang, the system linker, and a kernel with Landlock (5.13 or later with Landlock enabled, as in current Ubuntu, Debian and Fedora releases).

```sh
unset ELISA_STAGE1_BIN ELISA_RUNTIME_OBJ
"$ELISAPKG" toolchain link dev "$ELISA_COMPILER_ROOT"
"$ELISAPKG" build --bin app
"$ELISAPKG" run --bin app --
```

To select the compiler through the environment instead, set `ELISAPKG_COMPILER` to the wrapper and keep `ELISA_STAGE1_BIN` and `ELISA_RUNTIME_OBJ` from step 1. See [toolchains](docs/toolchains.md) for the selection rules.

The default build produces `.elisapkg/build/app`. Put program arguments after `--`. Run `elisapkg doctor` to see which build sandbox this host provides.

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
"$ELISAPKG" install --local --bin app
"$ELISAPKG_INSTALL_PREFIX/bin/app"
"$ELISAPKG" uninstall --local app
unset ELISAPKG_INSTALL_PREFIX
```

The install destination uses the manifest's package name. Without a custom prefix, the binary goes under `$HOME/.elisapkg/bin` in the [elisapkg home](docs/elisapkg-home.md). Use the full path to run it if that directory is missing from your `PATH`. Keep the same prefix for uninstall so it can find the receipt and check that the installed file still matches.

## Verifying a CI build candidate

The macOS workflow can produce a downloadable build candidate with an attested executable, provenance manifest, archive, and checksum. Follow the verification commands before running a downloaded binary. [CI candidate verification](docs/ci.md#verify-a-candidate)

## Command reference

Run project commands from the project directory. Where supported, `--manifest-path PATH` selects a different project directory or its `elisapkg.json`. Use `elisapkg --help` for the full command list.

| I want to… | Command | What it does |
| --- | --- | --- |
| Add a sibling library | `add my-lib --path ../my-lib` | Adds a local dependency whose manifest name is `my-lib`. Local dependency builds require exactly one library target per dependency. |
| Review dependency selections | `tree` or `why my-lib` | Displays the locked graph or explains why a package is present. |
| Check a committed lockfile | `resolve --frozen` | Verifies the lockfile without rewriting it. |
| Verify locked dependencies | `fetch --locked` | Checks local sources and verifies signed releases from the configured file-backed registry. Use `fetch --offline` to check cached registry releases. |
| Inspect normalized metadata | `metadata --json` | Prints machine-readable package metadata. |
| Build a release binary | `build --bin app --profile release` | Places the binary under `.elisapkg/build/release/`. |
| Run a test target | `test --test app-tests` | Builds and runs a test target you have declared in the manifest. |
| Install a local binary | `install --local --bin app` | Installs under `$HOME/.elisapkg/bin` by default. The destination uses the package name. |
| Remove that installation | `uninstall --local app` | Removes the binary only if it matches its installation receipt. |
| Use the Elisa agent | `agent install`, then `agent ARGS` | Installs a released Elisa agent core, or with `agent link PATH` uses a local checkout, and runs its `elisa-agent` command. See [the elisapkg home](docs/elisapkg-home.md#the-elisa-agent). |
| Remove generated build outputs | `clean` | Removes known local build and package outputs. |
| Check release inputs | `publish --dry-run` | Validates release inputs and deterministic archive contents without uploading. |

For scripts, elisapkg uses exit status `0` for success, `2` for usage errors,
`3` for resolution failures, `4` for source failures, `5` for verification or
security failures, `6` for build failures, `7` for operation failures, and
`130` for cancellation. Once a program starts through `run` or `test`, a
normal exit returns the program's status.

## Troubleshooting

- **Missing compiler, wrapper, or runtime:** Check the three paths in step 1 against your Elisa compiler checkout. Bootstrap the compiler in that checkout first if its Stage1 or runtime artifacts are missing.
- **Cannot find the build compiler:** Run `doctor` to see which compiler builds select. Link a checkout with `elisapkg toolchain link NAME PATH`, or set `ELISAPKG_COMPILER` to the absolute path of the trusted compiler wrapper.
- **Manifest or target not found:** Check your working directory and the target's `name` and `kind` in `elisapkg.json`. Use [the manifest reference](docs/manifest.md) when defining a new target.
- **Frozen lock is stale:** Review the source or dependency changes. If they're intentional, run `resolve` and review the updated `elisapkg.lock`.
- **Project transaction recovery failed:** Let any active package edit finish, then retry. If recovery still fails, preserve `elisapkg.json`, `elisapkg.lock` if present, and the files named `.elisapkg/transaction.*` together for inspection. Run `elisapkg doctor` for toolchain diagnostics while recovery is blocked.
- **Sandbox unavailable:** Project builds run only inside the build sandbox: Seatbelt on macOS, Landlock on Linux. On macOS, an installed `sandbox-exec` alone does not prove a profile can run. On Linux, `doctor` reports the Landlock version; a kernel without Landlock, or one booted without it in its `lsm=` list, cannot build projects.
- **Destination already holds a package:** `init` also refuses a directory when a directory above it is writable by other users. A group-writable directory is accepted when its group is your own private group, as under a `umask` of `0002`.
- **Local install refused:** Check for an existing destination and use a private, trusted prefix. You can choose another absolute directory with `ELISAPKG_INSTALL_PREFIX`. The installer will not replace an existing binary.

## How it works

Local resolution records dependencies in a deterministic lockfile with SHA-256 identities for manifests and source trees. Local library targets are compiled in dependency order. Builds compile verified source snapshots and require the Stage1 semantic gate. They reuse a previous artifact only when its receipt and verified inputs match, including the source, lockfile, and selected toolchain identities. Packaging writes a bounded, deterministic ustar archive with normalized metadata.

The build sandbox restricts compiler file access and denies network access. **`run` and `test` execute package code with your user account's permissions.** Only run code you trust. The [security model](docs/security.md) describes the sandbox's limits.

The local registry fixture verifies detached Ed25519 signatures, expiry, cached evidence, and persisted rollback state. It can resolve and cache fixture packages, but those dependencies cannot be built. The production TUF profile is documented separately and is not implemented. See [the registry guide](docs/registry.md), [threat model](docs/threat-model.md), and [security reporting policy](SECURITY.md).

## Documentation and development

| Reference | Covers |
| --- | --- |
| [Manifest](docs/manifest.md) and [lockfile](docs/lockfile.md) | JSON schemas, targets, dependencies, and lockfile formats |
| [Architecture](docs/architecture.md) and [decisions](docs/decisions.md) | Elisa modules, public interfaces, and the private POSIX FFI boundary |
| [Compiler compatibility](docs/compatibility.md) | Bootstrap paths, host support, and toolchain constraints |
| [Toolchains](docs/toolchains.md) | Linking compiler checkouts, how builds select a compiler, and planned toolchain installs |
| [The elisapkg home](docs/elisapkg-home.md) | What elisapkg keeps in `~/.elisapkg`, its overrides, and moving from older releases |
| [CI and regression checks](docs/ci.md) | Development checks and host requirements |
| [TUF profile](docs/tuf-profile.md) | Requirements for future production registry support |

Source lives in `src/`. Build and regression tooling lives in `scripts/`. With the toolchain configured, `make build` builds the CLI, `make lint` checks layout and Elisa semantics, and `make test` runs the regression suite on a supported build host.

See [LICENSE](LICENSE) for license terms.
