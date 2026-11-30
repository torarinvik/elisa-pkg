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

## Planned

Future distribution features, recorded in
[decisions](decisions.md#d-015-toolchain-management), add:

- Publishing signed release archives for macOS arm64, Linux x64 and arm64,
  and Windows x64 and arm64. Bundle the LLVM tools, Z3, and their libraries
  as one pinned and tested set.
- `toolchain update`, which replaces a whole set at once.
- A per-project toolchain pin in `elisapkg.json`.
