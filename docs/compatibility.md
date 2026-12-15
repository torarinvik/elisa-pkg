# Compiler and platform compatibility

The package manager is bootstrapped by an explicitly selected Elisa compiler.
It never guesses a sibling checkout, downloads a compiler, or treats object
emission as semantic validation. Builds use the compiler that
`ELISAPKG_COMPILER` selects, or else a checkout registered with
`elisapkg toolchain link` (see [toolchains](toolchains.md)).

## Current seed contract

The documented local seed invocation is:

```sh
ELISA_COMPILER_ROOT=/path/to/Elisa-compiler \
ELISA_STAGE1_BIN=/path/to/elisac-stage1 \
ELISA_ALLOW_STALE_STAGE1=1 \
scripts/build.sh
```

`scripts/build.sh` invokes the compiler wrapper with the selected Elisa runtime
object and `ELISA_STAGE1_SEMANTIC_GATE=1`. It stages the executable in a
private directory and uses Python 3 to replace the previous build atomically
after a successful compile. Package builds also require the semantic gate. Filesystem traversal, archive extraction, and process
policy are compiled from Elisa; only direct libc/POSIX primitives cross the
private FFI boundary. The errno accessor is selected at compile time for the
target (`__error` on Apple and `__errno_location` on Linux), so a Linux build
does not depend on the Darwin symbol. The wrapper and stage1
executable must be explicitly present and executable.
Build the Stage1 executable from Elisa compiler `f33011410` or later, with
Elisa core `46dff6b3` or later as stage0. The source uses `if not:` guard
lists (introduced in `6aba26bcd03f`) and optional borrow parameters
(`T&?`, introduced in `f33011410`). Earlier Stage1 executables accept optional
borrows but drop writes made through them, so a newer compiler checkout with
an older Stage1 executable is not supported.

## Capability matrix

| Capability | Current implementation | Evidence | Limitation |
| --- | --- | --- | --- |
| argv, stdout, stderr | Elisa wrappers | `scripts/test.sh` | Output streaming is intentionally small |
| regular file read/write | Elisa plus direct libc FFI | Elisa probe and regression suite | Same-UID mutation can still race the final inode check before unlink |
| no-follow source read | `openat`/`O_NOFOLLOW` through the private Elisa platform module | Elisa platform probe | Explicit `..` path dependencies remain user-owned inputs |
| sorted regular-file walk | bounded `opendir`/`readdir` traversal through the private Elisa platform module | package reproducibility tests | Symlinks and inaccessible entries fail collection; case-folded package-root state and VCS paths are excluded, while nested similarly named source directories remain fingerprinted |
| atomic file replacement | `mkstemp` + file fsync + rename + parent-directory fsync | lockfile fixtures | Filesystem durability guarantees still depend on the host filesystem |
| exclusive publication | hard-link from fsynced temp | install lock regression and install fixtures | macOS/Linux advisory `flock` on a persistent prefix inode; existing legacy directory lock paths fail closed |
| compiler build isolation (macOS) | macOS Seatbelt deny-default profile with network denial, verified read-only source snapshots, live source-root denial, unique scratch subtree for all compiler outputs, pre-created callback inode with data-write only, captured stdio | `scripts/sandbox_policy_test.py` probes the generated profile, confirms loopback reachability outside the sandbox, then verifies network denial, snapshot read/write boundaries, and callback inode confinement; CI environments require enforcement automatically, or set `ELISAPKG_REQUIRE_SANDBOX_TESTS=1` explicitly | Local runs skip when the host denies Seatbelt application; hostile descendants can escape process groups; selected toolchain roots and ordinary secrets inside eligible source files remain readable |
| compiler build isolation (Linux) | Landlock deny-default filesystem rules (read-only system libraries, toolchain roots and verified snapshots; writes only inside the unique scratch subtree and the pre-created callback inode; execution only of the selected compiler, clang, shells, linker and assembler), TCP bind and connect denial from Landlock version 4, a seccomp filter that refuses socket and io_uring creation, and no-new-privileges; none of it needs privileges or user namespaces, so it works in ordinary containers | `scripts/linux_sandbox_policy_test.py` applies the generated rules to a probe and checks 14 allowed and denied operations, including live source, Git config and HOME reads, writes beside the callback file, other programs and loopback connections; CI requires enforcement, or set `ELISAPKG_REQUIRE_SANDBOX_TESTS=1` | Needs a kernel with Landlock enabled; builds fail closed without it. Before Landlock version 6 the compiler can still signal the user's other processes; selected toolchain roots and ordinary secrets inside eligible source files remain readable |
| process execution | argv array through `env -i`, private process groups, monotonic deadlines, and resource profiles | compiler environment fixture and native timeout seam | `run` and `test` execute artifacts as the invoking user, outside the build sandbox. Linux subprocess launch requires the kernel to permit `close_range`. |
| native target artifacts | `bin`/`test` targets use `-emit exe`; `lib` targets use `-emit obj` through the structured adapter; local dependency libraries and fetched registry releases are flattened into a validated, bounded aggregate in dependency-first order | library-target fixture in `scripts/test.sh`; `scripts/local_dependency_build_regression.py`; `scripts/registry/registry_dependency_build_regression.py`; `scripts/registry/mixed_dependency_build_regression.py` | Every dependency must have exactly one `lib` target; registry releases must be fetched first, and builds never contact a registry |
| semantic checking | mandatory stage1 gate | invalid-source fixture | Supported toolchain must still be pinned for release |
| SHA-256 | in-language implementation | FIPS known-answer fixture | Digest is not publisher authentication |
| JSON grammar | bounded iterative validator | manifest and regression fixtures | No decoded value tree or source locations |
| deterministic graph solver | bounded in-memory backtracking module | solver fixture in `scripts/regression_test.py` | CLI still resolves local paths through its existing graph walker |
| TLS, registry transport | disabled | fail-closed command tests | Requires reviewed transport adapter |
| signed metadata | local-only `primary` test fixture; bounded Elisa prechecks for the selected TUF v1.0.36 spec-version, SHA-256-only hash maps, and key-ID rules | TUF policy probe covers version bounds, hash algorithm/digest shape, key-ID syntax and uniqueness, threshold preconditions, and selected resource limits; Ed25519 fixtures cover the existing local trust path | Full TUF parsing, canonical signatures, metadata workflow, audited provider, namespace delegation, key operations, and release security review are not implemented; network use stays disabled |
| archive extraction | bounded staged primitive | descriptor-relative no-follow ustar extraction with exclusive regular-file creation and directory fsync | Callers must provide a private empty staging directory |
| local publish preflight | `publish --dry-run` validates and hashes deterministic archive bytes in memory | human/JSON output and repeated-archive regression fixtures | Authenticated upload and publisher signatures remain disabled |

Unsupported hosts and missing capabilities must produce an actionable error;
they must not silently fall back to an unreviewed shell or network path.

Builds run only inside the build sandbox: Seatbelt through `sandbox-exec` on
macOS, and Landlock with a seccomp socket filter on Linux. Without one, a build
returns the build error status before invoking a compiler; `elisapkg doctor`
reports which sandbox the host provides. Other package operations use the
documented native FFI target matrix above.

On Windows, `src/platform/windows` provides the private POSIX functions over
Win32 and NT calls, so the rest of elisapkg runs unchanged; see
[Windows](#windows) below.

The private POSIX FFI currently has explicit layouts for macOS arm64, Linux
x86_64, Linux arm64, and Windows x86_64 and arm64. Other host layouts remain unsupported and must be
added as reviewed target-specific Elisa branches before those hosts are used.
Run `scripts/linux_arm64_qemu_regression.sh` with an AArch64 Linux cross
compiler, matching libc sysroot, and `qemu-user` to compile the package manager
and execute the Linux source-open and ACL probes against the arm64 ABI.

## Windows

elisapkg builds and runs natively on Windows x86-64 and arm64 from an MSYS2
shell with clang (the CLANGARM64 or CLANG64 environment). Build it with
`scripts/build.sh`, which writes `build/elisapkg.exe`, from a Stage1 compiler
built for Windows (see the compiler's `docs/development/windows.md`).

The Windows platform layer keeps POSIX semantics where elisapkg depends on
them:

- **Paths.** elisapkg passes paths with `/`. An absolute path is either
  rooted at a drive (`C:/...`) or in the form `realpath` returns, `/C:/...`.
  Environment variables holding one drive path read in that rooted form, and
  `HOME` falls back to `USERPROFILE`.
- **Descriptor-relative opens.** Descriptors are C runtime descriptors over
  Win32 handles. `openat` and the other `*at` calls open names relative to
  the directory's handle with `NtCreateFile`, so a renamed or replaced parent
  path cannot redirect them. No-follow opens refuse symbolic links and
  junctions.
- **Identity, ownership and permissions.** `fstat` reports the volume serial
  number and file index as device and inode, and derives the owner and the
  group/other write bits from the handle's owner and access list, as
  [security](security.md) describes.
- **Removal, rename and links.** Removal and rename use POSIX semantics where
  the file system offers them, so a removed name disappears at once and a
  rename replaces an existing file. Hard links refuse an existing name.
- **Locks.** `flock` is a byte-range lock far beyond any file's data.
- **Processes.** There is no `fork`. Children start whole through
  `CreateProcessW` with exactly their three standard handles inherited. Each
  runs in its own job object, which stands for its process group, carries its
  CPU-time limit, and stops it if elisapkg ends. The `/usr/bin/env -i`
  prefix becomes the child's environment block, with `SystemRoot`, `ComSpec`
  and `PATHEXT` added so Windows programs can start.
- **Build sandbox.** The compiler runs at low integrity, so it can write only
  inside its scratch directory, which is labelled for it; see
  [security](security.md). File-size limits have no Windows equivalent.
- **Signatures.** Ed25519 verification uses OpenSSL from a fixed location,
  checked like the macOS and Linux candidates: first `C:/Program Files/OpenSSL`,
  `OpenSSL-Win64`, `OpenSSL-Win64-ARM` and Git for Windows, which only
  administrators can change, then the MSYS2 environments. By default every
  signed-in user can modify `C:\msys64`, so MSYS2's OpenSSL is refused until
  that write access is removed; copying `openssl.exe` and its `libcrypto` and
  `libssl` DLLs into `C:/Program Files/OpenSSL/bin` also works.
- **Agent runtime.** `agent install` and `agent link` take a native Windows
  Python: the python.org installer's, whose environments keep the interpreter
  in `Scripts`, or an MSYS2 CLANGARM64/CLANG64/UCRT64 one, which keeps it in
  `bin`. MSYS2's own `/usr/bin/python3` is a POSIX build that native programs
  cannot start. There is no `exec`, so `elisapkg agent ARGS...` runs the
  runtime with its own standard streams and exits with its status. A local
  `ELISA_AGENT_INDEX` may name code by drive path (`C:/...`).

