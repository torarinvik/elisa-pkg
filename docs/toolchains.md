# Toolchains

A toolchain is the set of files a build runs: the Elisa compiler wrapper, its
Stage1 executable, and the runtime object. `elisapkg toolchain` records
toolchains per user, so builds no longer need compiler environment variables.

## Commands

| Command | Effect |
| --- | --- |
| `toolchain link NAME PATH` | Register the Elisa compiler checkout at `PATH` as `NAME`. The first toolchain becomes the default. |
| `toolchain list` | Show the registered toolchains and mark the default. |
| `toolchain default [NAME]` | Show the default toolchain, or make `NAME` the default. |
| `toolchain unlink NAME` | Remove a toolchain record. Unlinking the default leaves no default. |

A name has 1 to 64 lowercase ASCII letters, digits, `.`, `_`, or `-`, and
starts with a letter or digit. Linking requires an executable
`scripts/elisac_stage1.sh`, an executable `bin/elisac-stage1`, and
`build/runtime/elisacore_runtime.o` under the checkout, and records their
canonical paths. A linked checkout is used in place: rebuilding its Stage1
changes the compiler that builds use, and the build cache notices because it
fingerprints every toolchain file.

```sh
elisapkg toolchain link dev /absolute/path/to/Elisa-compiler
elisapkg toolchain list
elisapkg doctor
```

## How a build selects its compiler

1. If `ELISAPKG_COMPILER` is set, the environment selects the compiler, and
   `ELISA_STAGE1_BIN` and `ELISA_RUNTIME_OBJ` select its Stage1 and runtime, as
   before toolchains existed.
2. Otherwise the default toolchain supplies all three files. Setting
   `ELISA_STAGE1_BIN` or `ELISA_RUNTIME_OBJ` without `ELISAPKG_COMPILER` is an
   error, so a build never mixes files from two compilers.
3. With neither, the build looks for `elisac-stage1` on its isolated `PATH`.

`ELISA_ALLOW_STALE_STAGE1` and `ELISA_CLANG` apply in every case. `doctor`
reports which of these selects the compiler.

## Storage and trust

Toolchains live in the [elisapkg home](elisapkg-home.md), `$HOME/.elisapkg`
unless `ELISAPKG_HOME` is set. Each toolchain has its own directory,
`lang/elisac/NAME`, and a linked checkout's directory holds one `toolchain`
record file. `lang/settings.json` names the default:

```json
{
  "default-toolchain": "dev"
}
```

elisapkg creates each directory with mode `0700` and refuses the store if any
of them, or any parent directory, is a symlink or is writable by another user.
Records are published atomically with mode `0600` and read through the same
no-follow trusted walk as registry trust state. A malformed record or a
symlinked toolchain directory is never used; `toolchain list` shows it as
unreadable, and `toolchain unlink` removes it without following the link.
Malformed settings are an error for `toolchain default` and for builds, never
an implicit "no default".

## Installing a verified bundle

The standalone installer bootstraps a native compiler and package manager
from a verified platform archive without requiring an existing Elisa
installation.

```sh
python3 scripts/install-toolchain.py install elisa-linux-x64.tar.gz --sha256 "$ELISA_BUNDLE_SHA256"
export PATH="$HOME/.elisa/bin:$PATH"
elisapkg toolchain list
```

Set `--prefix` to install under a different private directory. An existing
installation is preserved. The installer compiles and runs a small Elisa
program, then registers the compiler snapshot as the default toolchain
for the installed launcher. The snapshot requires the LLVM build it was
compiled with. Set `LLVM_CONFIG` if that LLVM is outside the default search
path.

Package builders can produce a native bundle and its SHA-256 from the
compiler's installed Stage1 snapshot and a built `elisapkg` executable.

```sh
python3 scripts/install-toolchain.py pack "$HOME/.elisac/stage1" build/elisapkg elisa-linux-x64.tar.gz
```

## Building a bundle from source on Linux

`install-toolchain.py bootstrap` builds a native bundle on a Linux x64 or
arm64 host and installs it like `install` does. It needs only Python 3,
git, and the tools that `--provision` can install.

```sh
python3 scripts/install-toolchain.py bootstrap --provision \
  --compiler-revision "$ELISA_COMPILER_REVISION" --stage0-revision "$ELISA_CORE_REVISION"
export PATH="$HOME/.elisa/bin:$PATH"
```

Both revisions are full commit hashes. Use the Stage0 revision that the
compiler revision is seeded with; the compiler's Stage1 receipt records the
Stage0 binary's digest, not its revision.

It runs these steps:

1. Provision tools. With `--provision`, LLVM comes from apt.llvm.org
   (`llvm-23-dev`, `clang-23`, `lld-23`), unless that LLVM is already
   installed. The archive key must have the LLVM project's published
   fingerprint before apt trusts it. Go 1.27.1 and Z3 5.1.0 are release
   archives checked against pinned SHA-256 digests, unpacked into the work
   directory. Without `--provision`, the tools must already be installed:
   `/usr/lib/llvm-23/bin/llvm-config` or `LLVM_CONFIG`, and `go` and `z3` on
   `PATH`.
2. Check out both revisions as shallow git repositories. The Stage1 seed
   reads its source revision from git, so a plain exported tree doesn't work.
3. Build Stage0 with Elisa-core's receipt recipe, `scripts/stage0_provenance.py
   build`, and use LLVM's clang for cgo. Linux's default g++ rejects Stage0's
   clang-only debug flag.
4. Seed Stage1 at `-O3` with the compiler's `scripts/elisac_stage1.sh --seed`.
5. Snapshot the seeded compiler with its `scripts/install_stage1.sh`, then
   build `elisapkg` from this checkout with `scripts/build.sh`.
6. Pack the bundle as `WORK/elisa-PLATFORM.tar.gz`, or at `--bundle`. Then
   install it with the digest that `pack` printed.

Steps 3 and 4 run under `scripts/compiler_rebuild_timeout.py`, as in
[CI](ci.md#pinned-toolchain). The compilers' own five-second limits are
meant for warm caches, so a cold build on a new host can't meet them.

| Option | Default | Meaning |
| --- | --- | --- |
| `--compiler-source`, `--stage0-source` | the GitHub repositories | Git repository path or URL that holds the revision |
| `--provision` | off | Install missing tools first. Installing LLVM uses `sudo` unless you're root. |
| `--llvm-major` | `23` | LLVM version that the compiler links |
| `--work` | `~/.cache/elisa-bootstrap` | Sources, tools, caches, and the bundle |
| `--seed-memory-gib` | 48, or 3/4 of RAM if less | Memory limit for the Stage1 seed |
| `--prefix` | `~/.elisa` | Installation prefix, which must not exist yet |

With a seed memory limit of at least 48 GiB, Stage0 analyzes the compiler in
a single process. With a lower limit, Stage0 analyzes in resumable steps,
which need less memory but take much longer. A rerun with the same work
directory reuses each finished step whose provenance check still passes, so
an interrupted bootstrap continues where it stopped.

The build steps run with a clean environment that keeps only the caller's
`HOME` and `LIBRARY_PATH`. The compiler's receipt records the link command
that clang derives from `LIBRARY_PATH`, and the installed compiler refuses to
run when its caller's `LIBRARY_PATH` gives a different one. Run `bootstrap`
with the `LIBRARY_PATH` that you'll use the compiler with.

The bundle stays in the work directory. Install it on other hosts of the same
platform with `install` and the SHA-256 that `bootstrap` printed. Those hosts
need the same LLVM version and `LIBRARY_PATH`, but not Go or Z3.

## Planned

Future distribution features, recorded in
[decisions](decisions.md#d-015-toolchain-management), add:

- Publishing signed release archives for macOS arm64, Linux x64 and arm64,
  and Windows x64 and arm64. Bundle the LLVM tools, Z3, and their libraries
  as one pinned and tested set.
- `toolchain update`, which replaces a whole set at once.
- A per-project toolchain pin in `elisapkg.json`.
