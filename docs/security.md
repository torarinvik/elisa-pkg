# Security release gates

elisapkg does not download from a registry over the network yet. The one thing it
downloads is a [Git dependency](#git-dependencies), at the exact commit that a
manifest names. `elisapkg fetch` verifies local path sources against the lockfile. When `ELISAPKG_REGISTRY_DIR`
is configured, `fetch PACKAGE VERSION` also verifies detached Ed25519
metadata, expiry, archive size, and archive digest for a local registry
artifact. A project can also use a [signed registry](using-a-signed-registry.md)
in a local folder, whose whole chain of signatures is checked at every `fetch`
and build (D-031). Remote fetches, real `publish`, and remote `install NAME` fail with
security status 5 until network transport exists and the TUF verifier has passed
the official conformance suite and an independent review.
`publish --dry-run` is a local validation-only preflight and does not cross that
trust boundary.
`install --local` is a separate, offline path
that only publishes the current package's verified build output under the
user-selected prefix. This is an intentional fail-closed boundary, not a
temporary insecure mode.

The file-backed registry's signed `index` is a local test fixture only. Its
byte-for-byte Ed25519 signature binds the configured registry, package,
positive generation, expiry, and complete declared version list. The list is
bounded, sorted, unique, and limited to stable SemVer without build metadata.
Each package generation and snapshot digest are persisted in the clock-bound
trust state; a lower generation or changed bytes at the same generation fail
closed. Index files, signatures, and trust roots use the same owner, mode, ACL,
and no-follow checks as other trusted inputs. This custom index is not TUF, is
not the production format, and must not be served over a network. Its signed
completeness claim and first-use replay limitation apply only to the fixture.

The local Ed25519 verifier uses fixed OpenSSL candidates only. It resolves each
candidate, opens its directory chain without following links, and checks the
opened executable's owner, mode, ACL, and execute permission before use. The
executable must be root-owned or owned by the effective user and must not be
group- or world-writable. Directory components must be root-owned or
effective-user-owned and protected from world writes. A non-root macOS process
may use an effective-user-owned group-writable provider directory only when
the owning group is the system `admin` group; that group is treated as
privileged. A process running as root never trusts an effective-user-owned
provider tree. If no candidate meets the policy or supports Ed25519, signature
verification fails closed. Verification stages the DER key, message, and
signature in a private directory with owner-only access and removes the staged
inputs after the helper exits or setup fails. Package trust records also require
the version to appear in the currently authenticated index, and the exact generation and
snapshot digest are rechecked under the trust-state lock before package
history is written.
Individual signed release metadata must also expire within 30 days of
verification. Longer lifetimes fail as a distinct security error, bounding the
replay window even when a signing key creates an accidentally far-future
expiry.

Where the path checks below refuse group write, Linux makes one exception: a
user-private group. Distributions that give each user a group of the same name
default to a `umask` of `0002`, so the user's own directories are group-writable
by a group only that user is in. A group write bit is ignored when the group is
the owner's primary group, carries the owner's name, and lists no members.
Any other group, and every other-write bit, is still refused.

Windows has no owner IDs or mode bits, so the Windows platform layer derives
them from the owner and access list of the opened handle, and the checks
then apply unchanged. The owner reads as the effective user when it is the
current user (the token's user or its default owner), as root when it is
SYSTEM, the Administrators group or TrustedInstaller, and as nobody
otherwise. Group and other write bits stand for any write or delete right an
allow entry grants to some other account. An entry that only lets others add
new entries, as a drive root grants, reads as a sticky directory. Symbolic
links and junctions both read as links, so no-follow walks refuse them.
A directory that must be private (mode `0700` on other systems) is created with
an access list of its own, which allows only the user, SYSTEM and the
Administrators group. Otherwise it would copy its parent's, and most folders
outside the home folder let every account add or change files.

For that reason a project's folder on Windows is judged by its owner, as Git
does: it must belong to the user or the system, but others may be able to change
it ([D-033](decisions.md#d-033-a-project-folder-on-windows-is-judged-by-its-owner)).
On a computer you share, keep projects in your home folder.

Local installation checks the nearest existing prefix ancestor before creating
directories. Existing path components must be real directories owned by root or
the effective user and must have no group or other write bits. Installation
then rechecks the completed `bin` and receipt directory chains; uninstall checks
both existing chains before opening its transaction lock or reading files. This
reduces cross-user replacement risk. On macOS, every opened directory is also
checked for extended ACLs: deny-only entries are accepted, while allow entries
and unknown tags fail closed. Linux descriptor checks parse POSIX ACL xattrs,
reject named user/group entries and malformed or unreadable ACLs, and reject a
default ACL on a trusted directory unless that directory is owned by root, has
no group or other write bits, and elisapkg is not running as root. Such a caller
cannot create entries there, so the default ACL cannot reach anything elisapkg
creates, and every child on the path is checked on its own descriptor; Ubuntu
images may set one on `/home`. Filesystems without POSIX ACL xattr
support are accepted. Neither mode nor ACL checks prevent pathname races by
another process with the same user ID;
handle-relative identity-checked removal remains required before hostile shared
prefixes can be supported. A durable per-prefix transaction journal records
install or uninstall intent before the executable or receipt changes. The next
locked operation validates the journal and both artifacts, then finishes or
abandons only a state whose package identity, digest, and receipt match exactly;
malformed or mismatched state stops with its evidence intact. The regression
suite synthesizes reachable durable states and uses
`scripts/security/install_killpoint_regression.py` to kill an instrumented copy of the
Elisa binary after each install and uninstall transaction boundary. It then
checks recovery with the production binary. Test controls are inserted only in
a temporary source copy. These tests cover process death between transaction
operations, but not interruption inside an FFI filesystem helper or physical
power loss. Retirement removes the journal only after syncing the binary and
receipt directories, then syncs the prefix directory so the journal removal is
durable too.

Before enabling remote packages, the implementation must conform to the
selected TUF v1.0.36 profile in [`decisions.md`](decisions.md) and
[`tuf-profile.md`](tuf-profile.md), use an audited cryptographic provider,
bootstrap roots out of band, enforce role thresholds and package-scoped
delegation, bind exact target length and digest plus package identity, and
persist expiry/rollback state atomically. The local fixture requires
`ELISAPKG_REGISTRY_TRUST_ROOT` to point to an independently provisioned
32-byte key outside `ELISAPKG_REGISTRY_DIR`; registry contents cannot select
their own trust root. The configured registry path must canonicalize
successfully. The configured key path is checked against both the configured
registry path and their canonical identities; a key path that cannot be
resolved fails with `MissingTrustRoot`. The key and persisted trust files are
opened once through descriptor-relative, no-follow paths. Every directory in
those paths and each file must be owned by root or the effective user and must
not be group- or world-writable. Symlinks and shared writable directories such
as `/tmp` are rejected. On macOS, directory and regular-file checks also
reject extended ACL allow entries and unknown ACL tags; deny-only entries are
accepted. Linux checks parse access ACLs on opened descriptors, rejecting
named user/group entries and malformed or unreadable ACLs, and reject a
default ACL on a trusted directory that elisapkg could create entries in. Filesystems without POSIX ACL xattr support
are accepted.

`Trust::precheck_threshold`, `precheck_revocation`, and
`precheck_publisher_attestation` validate caller-supplied policy facts; they do
not count TUF role signatures, discover revoked keys, or verify build
provenance. Only `Trust::verify_detached` currently invokes the local exact-byte
Ed25519 provider, and that path is not a TUF implementation. Remote use must
reject unknown algorithms, missing thresholds, stale or mixed metadata,
invalid signatures, revoked keys, and unauthorized namespaces through the
complete selected TUF chain. Namespace authorization must cover the exact
deterministic archive target bytes.

The CI workflow now emits a GitHub provenance attestation for the tested
main-branch candidate executable, manifest, archive, and checksum. This is a
separate client-build identity record: the `Trust` module does not fetch or
verify it, it does not authorize an Elisa package namespace or publication,
and it does not replace the pending TUF and publisher-verification work.

The `Trust` module exposes metadata prechecks for expiry, rollback, namespace,
and algorithm policy plus an exact-byte detached Ed25519 verification gate.
Verified local-registry selections persist package/version/archive-
digest/metadata-digest records outside the project in a user-owned trust-state
file. Trust-state format v4 keys package history by registry-root hash and
package name, in addition to binding each version to its archive and signed
metadata digests. It also pins each registry path to the SHA-256 fingerprint
of its configured Ed25519 key in the same rollback-protected state file; key
changes fail closed instead of starting a fresh version-history namespace.
When older v2/v3 state is next updated after a signed index verifies, its
existing history is preserved and the currently configured key is recorded as
the pin. Because those legacy formats contain no signing-key fingerprint, this
first v4 enrollment is necessarily trust-on-first-use: it cannot detect that the
configured key changed before enrollment. Deployments that require continuity
across this migration must preserve and verify the expected key out of band.
An explicit override containing any unscoped v2
package rows fails closed because their registry provenance cannot be recovered.
Legacy v1 records without metadata identity fail closed rather than being
migrated. Updates hold an exclusive
kernel `flock`, waiting at most 10 seconds for it, on a persistent protected regular file at `<state>.lock`; the
inode stays in place and the kernel releases ownership after a process crash.
The complete state is published with a durable atomic rename. A pre-existing
legacy lock directory fails closed and is never removed automatically while an
older process might still be using it. Lower index generations and same-version
archive- or metadata-digest changes fail closed, while an older release that the
current index still lists is accepted; malformed or unavailable
state is a security error. The default path is
`trust/<sha256-of-registry-root>.state` in the [elisapkg home](elisapkg-home.md)
(`$ELISAPKG_HOME`, else `$HOME/.elisapkg`), with `ELISAPKG_TRUST_STATE`
available for an explicit absolute path. State that older releases kept in
`$HOME/.local/share/elisapkg/trust` moves into the home with one rename; an
untrusted legacy directory or a failed rename fails closed instead of
resetting rollback protection. Override paths
must use canonical non-empty components; `.` and `..` are rejected before any
state directory is opened. Network operations remain disabled until transport
and publisher delegation are reviewed. The sibling `.clock` file stores both
the greatest observed wall-clock timestamp and the SHA-256 of the exact state
bytes. Recording and successful verification compare that digest before using
history; successful verification advances the bound clock while holding the
same lock and rechecks evidence expiry against that clock observation. A missing
or restored state file with a retained newer clock fails closed. The sidecar is
written before changed state bytes; a crash between the
two atomic writes also fails closed. A legacy clock without a state digest is
malformed and is not migrated automatically. Restoring both user-owned files
together remains outside this local check's protection because they are not
anchored in hardware-backed monotonic storage.

Toolchain records share that home: `lang/elisac/NAME/toolchain` holds the
record of each linked compiler and `lang/settings.json` names the default.
Every directory from the home down is created with mode `0700` and must pass
the trusted-directory policy; records are read through no-follow trusted
walks, and a malformed record or settings file, a symlinked toolchain, or
another user's write access fails closed. Unlinking a symlinked toolchain
removes the link itself and never the record it points at. A record only names
files that the user already chose to trust; linking never downloads or builds
a compiler.

The TUF checkpoint store has a separate `.tuf` state file, `.tuf.lock`, and
`.tuf.clock` sidecar. It accepts only a bounded, canonical sorted batch of
role, positive 64-bit version, and lowercase SHA-256 digest records. Each
checkpoint digest covers the canonical JSON `signed` object; the TUF verifier
must separately check parent metadata's hashes and lengths over complete files.
The store merges the whole batch with per-role floors under one lock, rejects
rollback and same-version equivocation, then binds the complete replacement
bytes to the clock sidecar before atomic publication. Rows include a hash of
the configured registry identity, so sharing `ELISAPKG_TRUST_STATE` does not
merge different registry histories. The public commit entry point accepts metadata that
its caller has already authenticated; it does not establish trust in that
caller or replace the pending root rotation, signature, expiry, delegation,
and target verification pipeline. Remote operations stay disabled.

When the default location is used, `HOME` is treated as untrusted input: it
must be absolute, bounded, and free of control bytes and backslashes. Trailing
separators are collapsed (while preserving `/`), so equivalent spellings cannot
select different state paths. Invalid `HOME` values fail closed before any
trust-state directory is created.

State-directory creation and atomic file publication use descriptor-anchored
`mkdirat`/`openat`/`renameat`/`linkat` traversal. Reads, temporary files,
access checks, cleanup, and directory changes reject symlinked `.elisapkg`,
build, install, and receipt paths, including intermediate parent links.
Controlled local dependency reads may use normalized `..` path segments so
sibling packages remain supported; target and state paths are validated before
they reach this seam.

Canonical target checks use a bounded platform `realpath` wrapper. It resolves
into caller-provided storage only after checking the input and output limits;
short buffers fail instead of receiving a truncated or overflowing path.

Archive extraction is a separate boundary. The accepted subset is regular files
with parent directories created by the extractor, bounded archive and file
sizes, no links/devices/special modes, no absolute or traversal paths, no
duplicate or case-colliding names, and a private empty staging directory. Cache
pathnames and receipts are never treated as proof of verification.

Registry cache entries carry a separate immutable verification receipt. Its fields bind
the exact lock selection to the archive name, size, archive digest, authenticated
metadata digest, and expiry. The exact signed metadata bytes and detached signature
are cached by metadata digest. Frozen or offline `fetch` re-hashes and
signature-verifies that snapshot, validates its dependency edges against the lock,
then validates the receipt, content-addressed archive, and existing user-owned
trust record without contacting a provider or mutating the lockfile. Missing,
malformed, mismatched, expired, or untrusted evidence is a security failure; a
cache pathname alone is never evidence.

Registry dependency builds (D-020) cross this boundary only after the same
offline verification runs over every registry record of the lock; builds never contact
a provider. Each archive is then re-read from the cache and accepted only when
those in-memory bytes hash to the locked digest, so a cache file swapped after
verification is caught. Those bytes, not a pathname, are extracted into a
private staging directory under the archive subset above and fingerprinted;
the tree is published at `.elisapkg/sources/<archive-digest>/` by rename. A
tree already at that path is used only when its fingerprint equals the fresh
extraction's and is otherwise removed and replaced. The release manifest comes
from the verified archive bytes and must name the locked package and version.
The fresh fingerprint is what the private build snapshot must match, so an
extracted tree edited between publication and snapshotting fails the build
instead of reaching the sandboxed compiler.

Manifest bytes must be valid UTF-8 before field interpretation. The local
target validator rejects absolute, parent, dot-prefixed, and
backslash path forms, then canonicalizes both the package root and each target
entry with `realpath` and enforces a component boundary. This catches a
lexically safe path that escapes through a symlink. `Integrity::sha256` is
covered by FIPS known-answer tests and is used only as a content primitive;
`Trust` must still authenticate any digest before remote bytes are accepted.

Compiler children on macOS run under a deny-by-default Seatbelt profile. The profile denies network access and gives the child a unique private scratch directory for HOME/TMPDIR/cache data and every compiler output, including stage1's intermediate object. It does not grant write access to the build cache, artifact, or receipt. Before launch, elisapkg copies the selected package inputs into private source snapshots, verifies each copy against its locked source digest, and allows the child to read those snapshots while denying reads from the live project and dependency roots. Snapshot writes are denied. Stage1's legacy callback path is reserved by the trusted launcher with exclusive creation before sandbox entry (a file that an older process with the same number left there is removed first, without following a link); the child receives exact-path read access and data-write access to that existing inode, without create, mode, or unlink permission. The parent removes the callback path after the child exits. Compiler stdin is redirected to `/dev/null`; stdout and stderr are captured in exclusive files inside private scratch and forwarded by the parent after the compiler process group has stopped. After setting those standard streams, the launcher closes every inherited descriptor numbered 3 or higher before `exec`; failure to close them stops the child. The writable exceptions are private scratch, the pre-created callback inode, and `/dev/null`. The only sysctl the child may read is `hw.pagesize_compat`, which the macOS linker needs to align its output. Because the per-user cache folder is denied, the developer-tool shims write their `xcrun_db` lookup cache to TMPDIR; the parent removes that one file before it requires the scratch directory to be empty. Exact compiler and required system-helper paths receive execution and executable-mapping rights, as does LLVM's `wasm-ld` for a WebAssembly target; selected toolchain and runtime-library directories are read-only. When such a path passes through symbolic links, as Homebrew's `opt` paths do, its ancestor directories may also be looked up, so the links can be followed. Tool-root expansion is limited to known compiler and LLVM layouts and never grants HOME or an ancestor as an inferred tool root. Unsupported platforms, profile construction failures, and sandbox launch failures stop the build; there is no unsandboxed build fallback.

Although `/usr` is allowed as a read-only system root, `/usr/local` is denied separately because it is commonly user-writable. Only exact selected tool files and recognized Intel Homebrew LLVM library and dependency roots are reallowed below that prefix.

The compiler reads the verified snapshots, configured compiler/toolchain roots, and narrow runtime-library directories required by selected Homebrew LLVM installations. The live package roots are denied after their broad read exceptions are established. A case-insensitive path rule blocks the shared credential policy’s common store directories, Git metadata (including `.git/config` and `.git/config.worktree`), credential filenames, and private-key formats from the snapshots; package roots that are themselves named credential stores are rejected. This name-based denylist is partial: arbitrary secrets stored in otherwise eligible source files or toolchain paths remain visible. The profile also allows process creation and the selected build tools, so this is a constrained compiler boundary, not a general hostile-code sandbox or a guarantee that a compromised compiler cannot attack the invoking account through an unmodeled OS interface. `scripts/sandbox_policy_test.py` first proves Bash can connect to a loopback listener outside the sandbox, then verifies the generated profile denies that same connection. It checks representative mixed-case and nested credential paths against the generated rule, verifies sandboxed builds can read ordinary snapshot source while live project source, `.git/config`, and `.git/config.worktree` remain denied, then checks snapshot writes and callback data writes cannot escape their exact inode and path boundaries. The probes run only when a permissive control profile can be applied; release CI must set `ELISAPKG_REQUIRE_SANDBOX_TESTS=1` so an unavailable Seatbelt host fails instead of skipping the policy checks. This profile is an interim macOS adapter, not a substitute for independent sandbox review, adversarial tests, and a maintained platform isolation API.

Compiler children on Linux apply Landlock rules to themselves just before they execute the compiler, so the rules bind the compiler and every process it starts. Landlock denies every filesystem access no rule grants. The rules grant reads of the system library, header and tool directories under `/usr`, `/bin`, `/sbin` and `/lib*`, of `/etc/ld.so.cache`, CPU information and random devices, of the child's own `/proc/self`, of the selected toolchain roots, and of the verified source snapshots. They grant every right inside the unique scratch directory, data writes to the pre-created callback file, read and write of `/dev/null`, and execution of the selected compiler and clang, of `wasm-ld` for a WebAssembly target, the shells and `env` that start them, the system linker and assembler, and the dynamic loader. `/usr/local`, the rest of `/etc`, HOME, the live project and dependency trees and Git metadata stay unreadable. Snapshot and scratch directories that overlap are refused, since the snapshot would become writable. From Landlock version 4 the ruleset also denies TCP bind and connect. On every version a seccomp filter refuses `socket` and `io_uring_setup` with `EACCES`, refuses x32 system calls, and kills a process that uses another system call architecture; `no_new_privs` keeps setuid programs from gaining privileges. None of this needs privileges or user namespaces, so it works in unprivileged containers. A kernel without Landlock, or a failure to apply the rules, stops the child before it runs the compiler, and the build fails; there is no unsandboxed fallback. Before Landlock version 6 the compiler can still send signals to the user's other processes. `scripts/linux_sandbox_policy_test.py` applies the generated rules to a probe and checks 14 operations: snapshot and toolchain reads, scratch and callback writes and the selected tool succeed, while live source, Git config, HOME, `/etc/passwd`, snapshot and live-source writes, a new file beside the callback file, a loopback connection and other programs are denied.

Compiler children on Windows start at low integrity. Windows refuses a low-integrity process write access to anything labelled with a higher integrity level, which is every file and directory a user owns by default, so before it starts the compiler elisapkg labels the unique scratch directory low and the compiler can write only there and in what it creates there. The compiler starts suspended in its own job object, which limits its CPU time, terminates it on an unhandled exception instead of showing an error dialog, and stops every process in it when elisapkg ends or kills the build; only after joining the job does it run. It inherits exactly three handles: the null device as standard input and the captured output and error files. Reading is not narrowed: the low-integrity compiler can read whatever the user's access lists let any process of the user read, live sources and HOME included, and it can open network connections. Low integrity also keeps the compiler from sending window messages to, or opening, the user's ordinary processes. File-size limits have no Windows equivalent. This is a write boundary, weaker than the macOS and Linux sandboxes; a build that cannot label the scratch directory or lower the token stops before the compiler runs.

Build subprocesses receive a minimal environment through `/usr/bin/env -i`; registry credentials and unrelated variables are omitted. On macOS, elisapkg resolves the SDK and developer directory from an explicit `DEVELOPER_DIR`, the installed Command Line Tools, `SDKROOT`, or the supported Xcode location, then passes only those validated paths. It also passes this computer's macOS version, read from the system's own `SystemVersion.plist`, as the version to build for: the profile hides that version from the compiler together with the computer's name. The profile grants execution to the selected developer linker and assembler by exact path. Build receipts include the selected SDK and developer paths plus linker and assembler identities when the filesystem policy can verify them; cache reuse is disabled when any required toolchain identity is unavailable. When the selected adapter and stage1 binary resolve to the expected sibling `scripts/elisac_stage1.sh` and `bin/elisac-stage1` layout, elisapkg invokes stage1 directly because macOS refuses the wrapper's setuid `ps` RSS poll under Seatbelt. This skips the wrapper's source-freshness check as well as RSS polling; the selected binary's digest is recorded in the receipt, but it is not verified against compiler source. The package parent applies CPU, file-size, and deadline limits, disables core dumps, and kills the compiler's process group before it validates output. Memory use is not capped: this host rejects the attempted low data-segment/address-space limits for ordinary compiler processes, while the resident-size limit is not reliable. This is a material limitation for hostile builds.

`run` and `test` launch the resulting artifact as the invoking user, outside the compiler sandbox. Users should treat these commands as executing the package's code with their account's permissions. Arbitrary build scripts, plugins, and automatic native dependency installation remain disabled.

Compiler children have a ten-minute monotonic deadline; `run` and `test`
children have a two-minute deadline. Each child enters a private process group,
and refuses to execute if that group cannot be established. Build execution
kills and checks the group after normal exit as well as after timeout or wait
failure, before reading the output artifact. `run` and `test` apply the same
cleanup after their direct child exits, times out, or cannot be reaped.
Process-group cleanup does not prove that every descendant has exited: a
process can create a new session, and Seatbelt permits this for compiler
children. The compiler-owned output is therefore
copied to a fresh parent-owned inode after hashing; the old exact output path
is unlinked before publication, preventing a retained output descriptor from
changing the cached artifact. Detached descendants remain a resource/cleanup
limitation and are a release gate for hostile remote builds.

Immediately before `exec`, compiler, `run`, and `test` children close every
inherited descriptor numbered 3 or higher, preserving only standard input,
output, and error. macOS enumerates the child descriptor table. Linux requires
`close_range` for subprocess launch. A lookup or close failure stops execution. This prevents a caller's
open files, sockets, and credential-agent descriptors from becoming ambient
capabilities in package code. The compiler and shared `run`/`test` launch paths
are covered by `scripts/security/inherited_fd_regression.py`.

Build profiles deny reads from root-level `.elisapkg`, `build`, and `target`
directories inside the root package and every locked local dependency,
including ASCII case variants on case-insensitive filesystems. The
source walker excludes those directories only at the package root, so nested
source directories with the same names remain fingerprinted and readable from
the verified snapshots. Live project and dependency roots remain unreadable.
VCS metadata components (`.git`, `.hg`, `.svn`) and every file or directory
named `IMPLEMENTATION_PLAN.md` are excluded from the digest and denied to the
compiler at any depth, with ASCII case-insensitive matching. Only the unique
private scratch directory and its exact compiler output are reallowed. The
source walker also fails closed on symlinks, special files, and path-probe
failures instead of omitting them from the digest while allowing the compiler's
include reader to observe a different tree. A directory/file type change
between the descriptor-relative probes stops enumeration. The
read-only snapshot root is also explicitly reallowed after its source-state
and credential denials; writable scratch remains a separate sibling tree.

Generic local package reads, executable checks, file-size checks, chmod, and
snapshot copies now share a descriptor-relative regular-file opener. It checks
the leaf with `fstatat(AT_SYMLINK_NOFOLLOW)` before opening, requires regular
file type, and compares device/inode/type after opening. Every source parent
is opened without following links and checked through its pinned descriptor;
group/world-writable directories are rejected except root-owned sticky
directories such as `/tmp`. On macOS the descriptor check also rejects ACL
allow entries. Protected directories may be owned by the invoking user, so an
elevated local install can still read a user's private source tree. `..` stays
available for local dependencies outside the current package root. Executable
checks retain the separate toolchain-directory policy, including its narrow
euid-owned Homebrew `admin`-group exception; package-source reads do not inherit
that exception. Build receipts hash each toolchain file (compiler, stage1, runtime,
clang, SDK settings, developer tools, and `wasm-ld` for a WebAssembly target) through that same toolchain-directory
policy, still opening the file without following links and requiring a regular
file, so a Homebrew clang can be identified and cached builds can be reused.

Linux uses `openat2` with `O_NOFOLLOW` and
`RESOLVE_BENEATH|RESOLVE_NO_SYMLINKS`. If the syscall or flags are unavailable,
it pins the leaf with `O_PATH`, checks the pinned inode, then reopens that inode
through `/proc/self/fd`; it fails closed if procfs is unavailable. macOS has no
equivalent metadata-only open, so it combines the pre-open no-follow stat,
`O_NOFOLLOW|O_NONBLOCK`, and the post-open inode comparison. This closes the
stable device-node case and prevents cross-user mutation through ordinary
parents. POSIX macOS cannot make the pre-stat/open sequence atomic, so a
same-uid actor or privileged actor able to replace an entry with a device node
inside a writable sticky directory can still race the open. The local source
regression covers regular files, symlinks, FIFOs, sockets, `/dev/null`,
protected and shared-writable parents, sticky `/tmp`, and snapshot cleanup;
it does not instrument the kernel to prove which vnode open hook ran. Treat
that narrow macOS replacement race as an open hardening item for hostile
multi-user ingestion, and keep remote package acquisition disabled until an
independent review accepts the platform boundary.

Before `exec`, the compiler child also applies a platform resource profile:
600 seconds of CPU time and a 128 MiB per-file limit, with core dumps
disabled. Programs started by `run` and `test` get no such profile, as with
`cargo run`: they run as the invoking user, in the foreground, with the user's
environment and terminal and for as long as they take. Limits there would
not contain them, since they can already read and write everything the user
can, and they broke servers, long jobs and interactive programs. elisapkg
still closes every descriptor but the standard streams before `exec`, so its
own lock files and other handles do not reach the program.

The compiler profile has no memory limit: this macOS host rejects the
data-segment/address-space settings for ordinary processes and resident-size
limits are unreliable. If the operating system refuses one of the remaining
limits, the compiler child exits before it runs.

Every package build additionally sets `ELISA_STAGE1_SEMANTIC_GATE=1` in the
controlled child environment. A semantic diagnostic therefore stops the build
before an artifact can be reported as successful. It also sets
`ELISA_DIAGNOSTIC_FORMAT=human`, which asks the compiler to label each
diagnostic `error:` or `warning:` and show the source line it points at; a
compiler that predates that format ignores it.

Local installation uses a persistent regular lock file and an exclusive
kernel `flock` shared by install and uninstall. A second installer waits at most
10 seconds for it, then fails without changing anything. The lock inode is
never removed: unlinking it could let concurrent processes lock different
inodes for the same prefix. The descriptor is close-on-exec, and the kernel
releases its lock when the process exits, including after a crash. The lock file
is opened relative to a trusted prefix directory with no-follow and nonblocking
flags, then checked as a protected regular file with acceptable ownership and,
on macOS, ACL entries. Existing legacy directory lock paths and malformed lock
files fail closed; review and remove a legacy path manually only after ensuring
no old installer is still running. `scripts/security/install_lock_regression.py` checks
contending processes, crash release, persistent inode behavior, and rejection of
symlinks, FIFOs, and directories.

Local install carries the digest produced by its own successful build and
checks the artifact bytes it reads from the build path against that digest, so
a concurrent build cannot silently substitute a different output. Install and
uninstall write a durable per-prefix transaction journal before
changing a binary or receipt. The next operation recovers under the persistent
kernel lock only when the journal, package identity, digest, receipt, and
on-disk artifact agree; malformed or externally changed state fails closed
with its evidence preserved. `scripts/security/install_transaction_regression.py`
synthesizes recovery states; `scripts/security/install_killpoint_regression.py` adds
process kills after each transaction-level install/uninstall operation and
validates recovery with the production binary. Fault controls exist only in a
temporary copied source tree. The tests do not interrupt inside FFI filesystem
helpers or simulate power loss. Same-UID pathname races remain outside the
current protection.

The local package writer emits only regular files in sorted ustar order with
zero timestamps and normalized ownership, with a maximum of 512 selected files
per archive. A shared `PackagePathPolicy` rejects
unsafe or overlong names, state/VCS directories, credential-bearing directories
such as `.ssh`, `.aws`, `.kube`, and `.docker`, and credential files such as
`.npmrc`, `.pypirc`, `.env*`, and private-key formats before reading bytes;
PAX/GNU extensions and compression are not accepted. Before the archive is
written, a second parser verifies its magic, octal fields, checksum, regular
file mode, case-folded duplicate names, data padding, zeroed extension fields,
and exactly two zero end blocks. The `Archive` staged extractor repeats the
same restrictions in the private Elisa platform module, requires an empty
destination, creates parent directories with `openat`/`mkdirat` and
`O_NOFOLLOW` through FFI, and publishes each
regular file with `O_EXCL` plus `fsync`; it removes files it created if
extraction fails. Remote publication still requires signed metadata and
publisher authorization.

`cache verify` treats `.elisapkg/package.tar` and `.elisapkg/package.receipt` as
an all-or-nothing pair. The receipt records the package identity, manifest
digest, lock digest, and deterministic archive digest; verification re-reads the
archive through the no-follow platform seam, validates its strict ustar
structure, and recomputes every digest. A missing pair member, changed archive,
changed lock, or changed manifest is a
security failure rather than a cache miss. Before reporting success, it re-reads
the manifest, lock, archive, and receipt, compares the manifest, lock, and
receipt bytes with those verified earlier, and recomputes the archive digest.
Changes during the verification pass fail closed. The archive is also retained
as a local content-addressed hard-link under
`.elisapkg/cache/sha256/<prefix>/`; the
same digest is recomputed from that blob, so a corrupted cache object cannot be
consumed as a normal miss. Package publication flushes the cache directory after
linking the verified blob and before publishing the receipt. When a package
operation quarantines a corrupt active blob, it publishes the evidence with an exclusive hard link and refuses to replace
an existing `<digest>.invalid` record.

`cache gc` removes cache entries that the project no longer uses. The cache
belongs to one project, so the current `elisapkg.lock` and package archive name
everything in use. An entry is removed only when a digest in its file name is
in neither. The lockfile must match the manifest, otherwise nothing is removed,
and the project's lock is held from reading the lockfile to the last removal, so
no other command can replace the lockfile meanwhile. Files with other names,
symlinks and the quarantine directory are left alone, and a cache directory that
is itself a symlink is refused. A removed archive that turns out to be needed is
fetched and verified again. `--dry-run` removes nothing.

Review corrections: archive, manifest, lockfile, receipt, and artifact reads
use descriptor-relative no-follow opens for all components, including absolute
paths anchored at `/`; atomic writes and failure cleanup detect I/O errors and
avoid deleting destination pathnames after a concurrent replacement, while
rejecting special files.
Archive validation
also checks zero data padding and file/directory conflicts. Frozen resolution
performs no lockfile replacement. Build receipt v10 reuses only when the
complete sanitized source tree, selected target, manifest, compiler settings,
compiler/stage1/runtime/linker resolved paths and content identities, and
artifact digest all match. A WebAssembly module's receipt records one digest
over the module and the four files beside it, its loader, its two type
declarations and its export description, so a change to any of them rebuilds
all five. An unavailable linker identity disables reuse.
Identifiable toolchain files are checked again after compilation so changes
during the build cannot be recorded as the original input identity. The
source-tree digest is also checked immediately before artifact publication so
source changes during compilation cannot be recorded as the old input identity.
Package publication applies the same boundary around archive creation: it
revalidates the lock and source digest after resolution, checks the digest again
after reading the selected files, and aborts if the tree changed during that
window. This catches mixed archives caused by ordinary concurrent edits; a
hostile shared directory still requires the handle-based filesystem work noted
below.
An
unavailable toolchain identity disables reuse rather than silently trusting a
stale artifact.

These changes supply detached Ed25519 verification and persistent rollback
state for the local registry fixture. The TUF verifier and the publisher commands
for signed registries are separate, work on local folders and await independent
review; there is no remote transport. The current Seatbelt profile applies only
to compiler children on macOS; output execution and project mutation are not
sandboxed. Project mutation assumes a trusted, user-owned directory. Local
installation enforces root/effective-user ownership and no-group/other-write
permissions on its directory chain. Uninstall reads each receipt-owned file
through one trusted descriptor and compares its device/inode through that same
parent directory immediately before `unlinkat`. macOS also rejects extended
ACL allow entries and unknown tags. Linux rejects named user/group access ACL
entries and default ACLs on trusted directories that elisapkg could create
entries in. A same-UID race between
the final identity comparison and `unlinkat` remains. This narrows the pathname
window but does not make concurrent hostile same-UID mutation safe.

## Git dependencies

A package's manifest, also that of a dependency of a dependency, can name a Git
repository. `fetch`, `resolve`, `add` and `update` then download it with the
host's `git` (D-034); builds never do.

- **What is trusted.** Whoever chose the commit trusts its code. There is no
  signature that says who wrote it. The commit hash keeps the server from giving
  you anything else, and the SHA-256 digests in `elisapkg.lock` keep everybody on
  the same files.
- **What a hostile repository or manifest can do.** It can make `git` contact an
  `https` or `ssh` server of its choice, with the keys and credential helpers your
  `git` uses for that server. It cannot run hooks, filters or submodules, write
  outside its own folder, or name a server in a `file` address.
- **What is checked later.** The unpacked files are recorded and compared before
  they are locked or built, and are compiled in the same sandbox as every other
  package.
