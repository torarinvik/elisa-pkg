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
export PATH="$HOME/.elisapkg/bin:$PATH"
elisapkg toolchain list
```

The bundle installs into the [elisapkg home](elisapkg-home.md),
`$ELISAPKG_HOME` or `~/.elisapkg`, unless `--home` names another one. The
compiler and `elisapkg` go to `lang/bundled`, and their `elisapkg` and
`elisac-stage1` launchers to `bin`, the directory where `install --local`
puts programs, so one `PATH` entry serves both. An older bundle there is
[upgraded](installation.md#upgrade-or-remove-elisapkg), and other files are never
replaced. The installer compiles and runs a small Elisa program, then links
the compiler as the `bundled` toolchain, which becomes the default when no
other toolchain is registered. The snapshot needs an LLVM of the release
series it was compiled with, such as 23.1, and keeps working when the host
updates that LLVM's patch release, clang or the system linker. Set
`LLVM_CONFIG` if that LLVM is outside the default search path. Snapshots of
compilers before Elisa-compiler 22d4ea2fe also require the exact clang,
linker and LLVM files of the host that built them; set
`ELISA_ALLOW_STALE_STAGE1=1` to use one of those on another host.

On Windows, run the installer in an MSYS2 shell. `elisapkg.exe` itself goes to
`bin`, and there is no `elisac-stage1` command; see
[installation](installation.md#windows).

Package builders can produce a native bundle and its SHA-256 from the
compiler's installed Stage1 snapshot and a built `elisapkg` executable.

```sh
python3 scripts/install-toolchain.py pack "$HOME/.elisac/stage1" build/elisapkg elisa-linux-x64.tar.gz
```

## Building a bundle from source

`install-toolchain.py bootstrap` builds a native bundle on a Linux x64 or
arm64 host, or on an Apple Silicon Mac, and installs it like `install` does.
On Linux it needs only Python 3, git, and the tools that `--provision` can
install. On macOS, `--provision` is not available: install the Xcode Command
Line Tools and then LLVM, Go and Z3, for example with
`brew install llvm go z3`.

On some arm64 servers it stops with `Cannot implicitly convert a scalable size
to a fixed-width size`. The current compiler cannot be built on processors with
scalable vectors (SVE). Pack a bundle on an arm64 machine without them, such as
a Raspberry Pi or a Linux virtual machine on a Mac, and install that one.

```sh
python3 scripts/install-toolchain.py bootstrap --provision --compiler-revision "$ELISA_COMPILER_REVISION"
export PATH="$HOME/.elisapkg/bin:$PATH"
```

On macOS, leave out `--provision`:

```sh
python3 scripts/install-toolchain.py bootstrap --compiler-revision "$ELISA_COMPILER_REVISION"
```

The compiler revision is a full commit hash. It runs these steps:

1. Choose LLVM. The compiler builds against the newest LLVM: `LLVM_CONFIG`
   when set, else the installed `llvm-config` with the highest `--version`
   among `llvm-config` and `llvm-config-N` on `PATH`, Homebrew's formula, and
   `/usr/lib/llvm-N`. `--llvm-major N` limits the choice to LLVM N.
2. Provision tools, with `--provision` on Linux. LLVM's newest stable release comes
   from apt.llvm.org (`llvm-N-dev`, `clang-N`, `lld-N`) unless an LLVM at
   least that new is installed. The newest stable release is the newest major
   that apt.llvm.org's `llvm.sh` packages as a release branch, up to the
   newest release on LLVM's GitHub. `llvm.sh`'s own `CURRENT_LLVM_STABLE` can
   lag a release. apt installs the newest build that apt.llvm.org has of that
   major, which can trail LLVM's newest patch release. The archive key must
   have the LLVM project's published fingerprint before apt trusts it. Go
   1.27.4 and Z3 5.4.1 are release archives checked against pinned SHA-256
   digests, unpacked into the work directory. Without `--provision`, and
   always on macOS, `go` and `z3` must be on `PATH`.
3. Choose the Stage0 revision, unless `--stage0-revision` names it. See
   [Stage0 revision](#stage0-revision).
4. Check out both revisions as shallow git repositories.
5. Build Stage0 with Elisa-core's `make build`, and check that its build
   record names the chosen commit and sources that match it. Stage0 is
   compiled with LLVM's clang, because some of its packages pass the C++
   compiler clang-only flags. That needs Elisa-core 8f5e458d or later, whose
   `make build` passes `CC` and `CXX` through.
6. Seed Stage1 at `-O3` with the compiler's `scripts/elisac_stage1.sh --seed`.
7. Snapshot the seeded compiler with its `scripts/install_stage1.sh`, then
   build `elisapkg` from this checkout with `scripts/build.sh`.
8. Pack the bundle as `WORK/elisa-PLATFORM.tar.gz`, or at `--bundle`. Then
   install it with the digest that `pack` printed.

Steps 5 and 6 run under `scripts/compiler_rebuild_timeout.py`, as in
[CI](ci.md#pinned-toolchain). The compilers' own five-second limits are
meant for warm caches, so a cold build on a new host can't meet them.

| Option | Default | Meaning |
| --- | --- | --- |
| `--compiler-source`, `--stage0-source` | the GitHub repositories | Git repository path or URL that holds the revision |
| `--stage0-revision` | from a build record, else the Stage0 source's tip | Elisa-core commit of the Stage0 that seeds the compiler |
| `--stage0-record` | none | Stage1 build record, or compiler snapshot directory, that names the Stage0 commit |
| `--provision` | off | Install missing tools first. Installing LLVM uses `sudo` unless you're root. |
| `--llvm-major` | the newest | LLVM major version to build against |
| `--work` | `~/.cache/elisa-bootstrap` | Sources, tools, caches, and the bundle |
| `--seed-memory-gib` | 48, or 3/4 of RAM if less | Memory limit for the Stage1 seed |
| `--home` | `$ELISAPKG_HOME`, else `~/.elisapkg` | elisapkg home to install into; its `lang/bundled` and launchers must not exist yet |

Stage0 takes LLVM by Elisa-core's own rule, the newest installed. With
`--llvm-major` set to an older LLVM, Stage1 builds against the older one and
Stage0 still links the newest.

With a seed memory limit of at least 48 GiB, Stage0 analyzes the compiler in
a single process. With a lower limit, Stage0 analyzes in resumable steps,
which need less memory but take much longer. A rerun with the same work
directory reuses each finished step whose provenance check still passes, so
an interrupted bootstrap continues where it stopped.

The build steps run with a clean environment. Its `HOME` is a directory in
the work directory, and it keeps the caller's `LIBRARY_PATH`. Compilers
before Elisa-compiler 51e872676 record the link command that clang derives
from `LIBRARY_PATH` and refuse to run under a different one. Later compilers
leave those directories out of their record, so they run under any
`LIBRARY_PATH`.

The bundle stays in the work directory. Install it on other hosts of the same
platform with `install` and the SHA-256 that `bootstrap` printed. Those hosts
need an LLVM of the same release series, but not Go or Z3.

### Stage0 revision

A compiler is seeded by one Stage0 build. Build records name its commit:
Elisa-core 7c1c2223 and later record `source_revision` in Stage0's record,
and Elisa-compiler 51e872676 and later copy it into Stage1's record as
`stage0_source_revision`. Without `--stage0-revision`, `bootstrap` takes the
first of these:

1. The record given with `--stage0-record`. It must describe the compiler
   revision being built and name a Stage0 commit. Give it the record of an
   installed compiler, such as `~/.elisac/stage1` or `PREFIX/compiler`, to
   rebuild that compiler elsewhere.
2. The record of the snapshot an earlier bootstrap left in the work
   directory, when it describes the same compiler revision.
3. The commit at the tip of `--stage0-source`, from `git ls-remote SOURCE
   HEAD`. On a host without any record, a compiler is seeded with the newest
   Stage0, as the compiler's own remote gate does.

A record whose `matches_sources` is false names a commit that differs from
the sources that were built, so `bootstrap` refuses it. Pass
`--stage0-revision` instead. The bootstrap prints the commit it chose and
where that came from. The installed compiler's record names it, so the
build can be repeated with `--stage0-record`.

## Planned

Future distribution features, recorded in
[decisions](decisions.md#d-015-toolchain-management), add:

- Publishing signed release archives for macOS arm64, Linux x64 and arm64,
  and Windows x64 and arm64. Bundle the LLVM tools, Z3, and their libraries
  as one pinned and tested set.
- `toolchain update`, which replaces a whole set at once.
- A per-project toolchain pin in `elisapkg.json`.
