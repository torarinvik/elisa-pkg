# Elisa Packaging System decisions

This file records implementation decisions that are part of the supported
`elisapkg` contract. Each entry names the evidence and the fixture that keeps
the decision from drifting silently.

## D-001: package and lock filenames

`elisapkg.json` is the package manifest and `elisapkg.lock` is the generated
lockfile. An existing compiler `manifest.json` is treated as a separate
configuration file; a project containing both package manifests is rejected as
ambiguous. Fixture: the duplicate-manifest case in `scripts/test.sh`.

## D-002: local graph identity

Local packages are identified by their canonical manifest location, declared
package name, and declared version. A dependency alias must equal the package
name. Serialized paths remain relative to the declaring project where possible;
absolute paths are never emitted. Fixture: the transitive local graph in the
smoke suite and the external sibling dependency in
`scripts/cli/command_regression.py`.

## D-003: one stable version per package identity

The initial resolver selects one stable version for each registry/name identity.
Prerelease requirements and candidates remain rejected until the requirement
model stores complete prerelease identity. Conflicts must be reported rather
than silently selecting multiple copies. The current in-memory selector is a
pure provider-free primitive; the backtracking provider contract is tracked in
`src/resolution/resolve.elisa` before registry support is enabled.

## D-004: canonical bytes

Manifest and lock fingerprints use exact validated UTF-8 bytes. Lock output uses
fixed member order, two-space indentation, LF endings, sorted package records,
and one terminal newline. Atomic writes use an exclusive temporary file,
`fsync`, and same-directory replacement. Fixture: repeated resolve and frozen
inode/mtime checks in `scripts/test.sh`.

## D-005: trust boundary

Remote operations remain fail-closed until the TUF profile in D-013,
trusted-root bootstrap, namespace-scoped publisher authorization,
expiry/rollback state, and audited cryptographic binding are implemented
together. The local fixture's signed version index is not part of the
production protocol. SHA-256 is an integrity primitive only. No URL, checksum,
or lockfile entry enables a remote source by itself.

## D-006: source and archive policy

Package archives contain bounded regular files with normalized metadata. Source
reads use descriptor-relative no-follow opens for every component. Archive
headers, checksums, padding, path collisions, and end markers are verified
again before publication. `package` revalidates the lock and captures the
complete sanitized source-tree digest before reading files, then compares a
second digest before publishing the archive. A mutation during that read window
fails packaging instead of producing a mixed source release. Directory entries
that cannot be opened as a directory or regular file fail collection; a type
change between those probes is never silently omitted from the digest. Fixture:
archive corruption and native symlink tests in `scripts/regression_test.py`.

## D-007: build reuse

Receipt version 9 fingerprints the complete sanitized source tree, selected
target source and kind, manifest bytes, resolved-lock bytes, compiler
configuration, content identities for the selected compiler/stage1/runtime
inputs, artifact name, and output artifact. The source-tree digest is rechecked
before publication so a concurrent source mutation cannot be paired with the
pre-build receipt. A matching receipt and verified artifact may be reused only
when all three toolchain identities were captured.
If an identity cannot be resolved or read, the build still proceeds but cache
reuse is disabled for that invocation. A failed child or invalid output never
replaces the last known-good artifact.
Fixture: compiler-failure and artifact-preservation cases in the regression
suite.

## D-008: trusted-source execution

Compiler children run under a deny-by-default sandbox: a Seatbelt profile on
macOS, and Landlock rules with a seccomp socket filter on Linux. It denies
network access, gives each build a private scratch directory, and
permits compiler writes only inside it plus data writes to one exclusively
pre-created stage1 callback inode. The compiler cannot create, chmod, or unlink
that host path. Compiler output and adjacent linker intermediates stay in
scratch. Compiler stdin is detached, and stdout/stderr are
captured privately until the compiler process group is stopped. Since a child
can create a new session, process-group cleanup is best effort; the compiler's
output is copied to a new parent-owned inode before publication so retained
descriptors cannot alter the cached artifact. Builds fail closed when the
profile is unavailable or rejected.
Project and local dependency trees plus selected toolchain directories remain
readable, and a name-based secret denylist is incomplete. Direct stage1
execution skips wrapper freshness/RSS polling; resource limits are best effort.
The policy does not cover run/test artifact execution; those commands execute
as the invoking user. The Linux adapter needs no privileges, so it also works
inside unprivileged containers; before Landlock version 6 it cannot stop the
compiler from signalling the user's other processes. These are interim
platform adapters, not a claim that hostile build code is fully contained.

## D-009: project transaction ownership

Manifest and lock edits hold a persistent `.elisapkg/transaction.flock`
advisory lock and acquire an exclusive `.elisapkg/transaction.guard` directory
before journaling state. Normal lockfile publication uses the same journal and
lock, and records the replacement bytes before publishing them. A command waits
up to 10 seconds for a lock another one holds, so commands started side by side
in one project take turns; a lockfile that already has the wanted bytes is not
written again. An edit is still refused when the manifest or lockfile changed
after it read them.

Because commands overlap, the state in `.elisapkg` is judged only while holding
the lock, except in a project that has no lock file yet. The temporary files that
replace `elisapkg.json` and `elisapkg.lock` (`elisapkg.lock.tmp.*`) are never part
of a package's sources. Creating a lock file is tried again when macOS reports it
missing, which happens when several processes create it at the same moment.

Recovery must
acquire the advisory lock before replaying a journal; the kernel releases it if
the process exits, allowing a later invocation to recover a stale guard. The
guard remains as a compatibility boundary for concurrent older invocations.
Guards from versions predating the advisory lock still require explicit
operator recovery because they cannot be distinguished safely from a live old
process.

## D-010: local archive cache identity

Every successfully packaged archive is hard-linked into the local
`.elisapkg/cache/sha256/<prefix>/<digest>` store after deterministic archive
verification, and the containing directory is flushed before the package
receipt is published. `cache verify` rehashes both the visible archive and its receipt
backing blob; a missing or corrupted blob is a security failure. A subsequent
package operation moves a corrupted active blob to the quarantine directory
before publishing a replacement. The move uses exclusive hard-link publication
and fails closed if the deterministic quarantine record already exists, preserving
the first failure for forensic review. `cache gc` removes the entries that
neither the lockfile nor the current package archive names, while it holds the
project's lock; it never touches the quarantine directory. Shared leases and
remote cache exchange remain disabled until their concurrency policy is
implemented. Fixture: package receipt and corrupted-blob cases in
`scripts/test.sh`.

## D-011: registry verification before use

The local-only registry test fixture uses a detached Ed25519 signature over
the exact metadata bytes. Its custom index and metadata wire formats are not
TUF, are not the production protocol, and must not be exposed through a network
transport. The trust root is an independently provisioned 32-byte file
selected through `ELISAPKG_REGISTRY_TRUST_ROOT`, outside the mutable registry
directory; metadata binds the
registry path, package, selected SemVer, archive relative path, byte size, and
SHA-256 digest. The resolver validates the archive as deterministic ustar and
recomputes its digest before returning success. Registry file reads reject
symlinked descendants by requiring `realpath` equality, and a no-argument
locked fetch reauthenticates every v3 record before caching it. Each verified
selection is persisted outside the project in a per-user trust-state
file protected by a persistent regular-file `flock` and durable atomic
replacement. The lock inode is never unlinked, and the kernel releases its
ownership after process exit; pre-existing legacy lock directories fail closed
for manual recovery. On macOS,
ACL allow entries and unknown ACL tags on both trust directories and regular
trust files are rejected; deny-only entries are accepted. A network transport
and the TUF verifier/delegation implementation remain release gates. The local
version index is an exact-byte Ed25519-signed snapshot binding the registry,
package, generation, expiry, and complete declared stable-version list. Its
generation and payload digest are persisted in the same checksum-bound trust
state as package history; lower generations and same-generation equivocation
fail closed. Owner, mode, no-follow, and supported ACL checks apply to the
snapshot, signature, and trust root. The authorized signer asserts that the
list is complete; a first-use client cannot know about a newer unseen signed
generation, so expiry bounds replay. Same-user deletion or corruption can
still deny service. Trust history format v4 keys package history by
registry-root hash and package name, and binds version, archive digest, and
metadata digest. It also pins each registry path to the SHA-256 fingerprint of
the configured Ed25519 key. Default per-registry paths migrate v2/v3 history on
the next state update; because these formats contain no key fingerprint, the
first v4 pin is trust-on-first-use. Deployments that require signer continuity
across this migration must preserve and verify the expected key out of band.
Ambiguous unscoped rows in an explicit override fail closed. Legacy v1 history
without metadata identity remains rejected.
Successful offline verification advances the state-bound clock only after
signed metadata and archive checks, and rechecks expiry using the time sampled
while holding the trust-state lock. This fixture tests local trust-boundary
behavior only; it does not implement TUF roles, threshold signatures, namespace
delegation, production key rotation, or publisher build provenance.

## D-012: local installation directory trust

Local install checks the nearest existing prefix ancestor before creating
directories and rechecks the final `bin` and receipt directory chains. Uninstall
requires both existing chains to pass the same check before it reads or removes
files. Every checked directory must be owned by root or the effective user and
must not have group or other write bits; symlinks are rejected by the
descriptor-relative walker. On macOS it rejects extended ACL allow entries and
unknown tags while accepting deny-only entries. Linux checks parse access ACLs
on opened descriptors, reject named user/group entries and malformed or
unreadable ACLs, and reject default ACLs on trusted directories that elisapkg
could create entries in. A durable
per-prefix journal records install or uninstall intent
before changing the executable or receipt, and the next operation validates
the journaled identity while holding the persistent prefix lock. Mismatched or
malformed states fail closed and preserve their evidence. Uninstall reads each
verified file through one trusted descriptor and removes it through the same
opened parent directory only when a final device/inode comparison still
matches. A same-UID process can still race between that comparison and
`unlinkat`, so hostile same-UID mutation remains a release limitation. Fixtures
cover swapped inodes, writable prefixes and ancestors, symlinked components,
writable binary or receipt directories, journal recovery states, and macOS ACL
cases in `scripts/test.sh`.

A program is installed under the name of its `bin` target, as with Cargo, so one
package can have several programs installed. `install --list` and `uninstall` use
the same name. Earlier versions used the package's name; where the two differ,
`uninstall PACKAGE` removes the old copy.

Installing a program again replaces it, as Cargo and pip do, by running the
verified removal above and then a new installation under the same lock. A file
without a receipt, or one that no longer matches its receipt, is never
replaced. The new binary is built and verified before the old one is removed,
but the two steps are separate transactions: if elisapkg stops between them,
neither version is installed, and running the command again installs the new
one. When the binary was deleted by hand, its receipt describes nothing that is
left and is removed alone.

## D-013: production registry metadata protocol

Production registry metadata will use The Update Framework (TUF), pinned to
[Specification v1.0.36](https://theupdateframework.github.io/specification/v1.0.36/)
and its required TAP 6, TAP 9, TAP 10, and TAP 11 behavior. The elisapkg wire
and role profile is recorded in
[`tuf-profile.md`](tuf-profile.md). This decision selects a protocol and trust
model; it does not enable network access or approve a cryptographic provider.
The specification version is the normative baseline. Metadata `spec_version`
acceptance is limited to stable `1.0.P` values where `0 <= P <= 36`; role
thresholds must be positive integers, and impossible thresholds are rejected.

Every configured registry has a trusted root provisioned with the client or
through an authenticated out-of-band enrollment process. Root updates follow
TUF's sequential root-rotation procedure and its old-root/new-root signature
requirements. Persist each validated intermediate root; intermediate root
expiry alone does not stop the chain, but the final trusted root must be valid
at the fixed update start time. Registry and mirror responses cannot introduce
or replace a trust root. Each registry is an independent TUF repository; package metadata
from separate repositories is never merged into one authority.

Root, top-level Targets, package-scoped delegated Targets, Snapshot, and
Timestamp metadata form the trust chain. Top-level Targets cannot directly
list package targets. A terminating delegation for each disjoint package path
restricts release authority to the corresponding Targets role; a valid
signature from any other key does not authorize that package. TUF target length
and SHA-256 bind the exact deterministic archive bytes; SHA-256 values use
exactly 64 lowercase hexadecimal characters. An authenticated elisapkg custom target
object binds registry identity, normalized package name, exact version,
dependency declarations, compiler requirements, and archive format to that
target. Role thresholds, expiry bounds, key custody, recovery operators, and
publication identities must be explicitly configured and reviewed before
production deployment.

The production client must use a TUF-conformant implementation for metadata
parsing, canonical signed bytes, threshold counting, delegation traversal,
role updates, and target verification. No hand-rolled detached-signature or
index format may substitute for this chain. Algorithm policy is pinned by the
elisapkg profile and cannot be negotiated or downgraded using repository input.
Trusted metadata versions and hashes are persisted atomically outside project
state. Expired active metadata, rolled-back, mixed, malformed, under-threshold,
unsupported-algorithm, revoked, or unauthorized metadata fails closed, subject
to TUF's rule allowing an expired intermediate root during a valid sequential
rotation. Signatures by unknown or unauthorized keys never count toward a
role's threshold.

The initial engine review evaluated
[`sigstore-rust` commit `79d8597006987309930ed3b286f58668adee43cd`](https://github.com/sigstore/sigstore-rust/tree/79d8597006987309930ed3b286f58668adee43cd),
whose `sigstore-tuf` crate is version 0.14.0. On Rust 1.99, its library and
integration targets passed 34 tests with default features disabled. The
repository's release `conformance_client` also passed all 119 tests from the
official [`tuf-conformance` v2.5.0 harness](https://github.com/theupdateframework/tuf-conformance/tree/1bc18916ee35f753b6eb8ee19dabb98449ca7326)
on x86_64 Linux with Rust 1.99.0; the candidate's xfail list contained no
active entries. This exercises general TUF behavior, including expiry,
rollback, root rotation, threshold signatures, delegation, and target hash
verification. The unqualified no-default-features test command failed to
compile an example that imports the feature-gated `HttpRepository`. This
baseline is not a profile approval: the reviewed parser accepted duplicate
JSON members, accepted `spec_version` values outside this profile's stable
`1.0.P` range, and accepted SHA-512 target digests. The reviewed update paths
also log and swallow metadata-store write failures, while the default file
store does not fsync the metadata file and parent directory. Its Rust API has
no stable C ABI for the Elisa FFI boundary. The general conformance suite does not establish
that elisapkg's stricter profile rejects duplicate JSON members or unsupported
algorithms, that trusted-state writes are durable and failure-propagating, or
that the Elisa FFI boundary is safe. Each of these gaps must be resolved and
verified against the exact pinned build before this candidate can be approved;
remote registry operations remain disabled in the meantime.

The pinned [`Role::is_expired`](https://github.com/sigstore/sigstore-rust/blob/79d8597006987309930ed3b286f58668adee43cd/crates/sigstore-tuf/src/metadata/mod.rs)
helper compares `expires_at() < now`, while the [TUF workflow](https://theupdateframework.github.io/specification/v1.0.36/)
requires every active metadata expiry to be later than the fixed refresh start
time. Equality is therefore accepted by that helper even though the profile
must reject it. The root-expiry ABI applies its own `<=` comparison; future
timestamp, snapshot, and targets operations must enforce the same rule,
including subsecond timestamps.

The candidate review is version-specific. On 2026-11-10, the latest published
[`sigstore-tuf` release](https://github.com/sigstore/sigstore-rust/releases)
was 0.15.1 (signed release commit `fc308a2`); its release notes include API
stabilization work ahead of 1.0, crypto agility, and a switch to
`sigstore-crypto` for hashing. The reviewed crate archive
([`sigstore-tuf` 0.15.1](https://docs.rs/crate/sigstore-tuf/0.15.1)) had SHA-256
`fb4ea7f5d83c3d2d06397d153de059ff5b6f594fb04c3d8dc1912d127cf105db`. Reviewing
its source confirmed that several profile gaps remain: metadata parsing accepts any
`1.x` `spec_version`; integrity checking supports SHA-512 and skips unknown
algorithms when another supported hash exists; updater cache-store failures are
logged and ignored; and the filesystem store atomically renames a temporary
file without syncing the file and parent directory. Its JSON parser first
materializes a `serde_json::Value`, so duplicate-member rejection still needs
to happen before the foreign parser, as it does in Elisa. The 0.15.1 release
therefore is not approved for the package profile or durable trust-state
ownership. The official [TUF conformance dashboard](https://theupdateframework.github.io/tuf-conformance/)
was updated 2026-11-09 and
reports `sigstore-rust` at 119/119; that is general conformance evidence, not a
result for the previously pinned 0.14.0 build or the 0.15.1 source/profile/ABI
combination. Re-pin and rerun the exact release before reconsidering it.

An exploratory Rust FFI prototype linked an Elisa-emitted object on Linux
x86-64 and exercised bounded TUF root verification and rotation. The
prototype remains in Git history under `spikes/tuf_ffi`. That experiment
did not establish durable rollback protection, complete metadata refresh,
delegation, or compatibility across supported platforms. The package manager
does not use the prototype.

The fixture in D-011 remains a local implementation test only. Its custom
single-key index and signed metadata are not a compatible TUF implementation
or a network protocol. TUF authenticates release authorization and exact
target bytes; it does not prove that package code is safe or independently
attest how a build was produced. Build provenance, operational key custody,
provider approval, and all D-005/M0/M5 security gates remain separate release
requirements.

## D-014: local dependency compilation

The build adapter compiles only version 2 local-path graphs. It reconstructs
the canonical local roots from the lock, revalidates each package identity,
manifest digest, source-tree digest, and unique library target, then emits one
bounded aggregate Elisa source in private scratch. A deterministic
dependency-first walk uses reverse-edge counters, binary-searched package
identities, and package-name ordering. The graph is capped at 65,536 edges and
the aggregate at 32 MiB. An absent or ambiguous library target, missing edge,
cycle, registry record, or mixed source graph fails closed. The receipt binds
the ordered logical dependency target paths along with the lock and source
digests. The separately emitted aggregate of verified snapshot paths is
compared byte-for-byte after the compiler exits and before publication.
Version 3 registry graphs reach the same adapter through D-020, and version 4
graphs with both kinds through D-022. Fixture:
`scripts/local_dependency_build_regression.py`.

## D-015: toolchain management

`elisapkg toolchain` manages compilers the way rustup manages Rust toolchains.
The first phase links local compiler checkouts: a per-user record names the
canonical wrapper, Stage1, and runtime paths, and builds use the default record
when `ELISAPKG_COMPILER` is unset. Environment selection stays all-or-nothing,
so `ELISA_STAGE1_BIN` or `ELISA_RUNTIME_OBJ` without `ELISAPKG_COMPILER` is an
error rather than a mix of two compilers. Records live in `lang/elisac` of the
elisapkg home (D-016), are read through no-follow trusted walks, and fail
closed when malformed. Linking never
downloads or builds anything.

Later phases install prebuilt toolchain archives, one per target triple
(macOS arm64, Linux x64 and arm64, Windows x64 and arm64). Each archive pins
the compiler together with the LLVM tools it was built against, z3, and their
libraries, and `toolchain update` replaces the whole set. LLVM comes from the
official llvm-project release builds, which are self-contained and
relocatable. Those builds ship static LLVM libraries but no shared `libLLVM`,
so Stage1 and Stage0 must link LLVM statically, and only LLVM versions with a
release build for every target are eligible (23.1.6 has no macOS build, for
example). The macOS SDK and the MSVC SDK cannot be redistributed and remain
host requirements checked by `doctor`. Toolchain archives will be distributed
through the TUF registry under a delegated role separate from package
publishers. Fixture: `scripts/smoke/toolchain_store.sh`.

## D-016: one per-user elisapkg home

Everything elisapkg keeps for a user lives in one directory, `$ELISAPKG_HOME`
or else `$HOME/.elisapkg`, the way `~/.cargo` and `~/.rustup` hold Rust's
per-user files. One root is easy to find, back up, and remove, and one trust
check covers everything below it. `bin/` and `receipts/` hold local installs
and the home is the default install prefix; `lang/elisac/NAME/` holds one
toolchain each, so an installed toolchain can later keep its files beside its
record; `lang/settings.json` holds the default toolchain; `trust/` holds
registry rollback state; `lang/packages/` and `agent/` are reserved. A custom
`ELISAPKG_INSTALL_PREFIX` keeps receipts under `share/elisapkg/receipts`, so a
shared prefix gains no top-level elisapkg directory. Trust state from older
releases moves from `$HOME/.local/share/elisapkg/trust` with one rename and
fails closed when that is unsafe, because silently starting empty would reset
rollback protection. Fixtures: `scripts/smoke/toolchain_store.sh`,
`scripts/smoke/registry_trust_state.sh`, and
`scripts/security/trust_state_registry_isolation_regression.py`.

## D-017: agents and expert packages

The Elisa agent is a Python system whose expert packages are ordinary Python
distributions, so elisapkg does not resolve or build them. The agent's own
`elisa-agent` command owns `agent/` in the elisapkg home (D-016): a shared
content-addressed object store and, per named agent, a lock of package
versions and object references plus one state directory per spawned
instance. elisapkg's part is to choose the agent runtime and launch that
command. `agent/runtime` records the interpreter of one Python environment,
and every other `agent` command line replaces the elisapkg process with that
interpreter running the agent's command. `elisapkg agent link PATH` records
the environment of a local checkout and downloads nothing. Fixture:
`scripts/smoke/agent_runtime.sh`.

`elisapkg agent install [VERSION]` installs a released agent core, the one
Python environment elisapkg creates. The index pins each core release in
`core/VERSION.json` to a git location and an exact commit (`elisa-agent-core`,
`version`, `code` with `git`, `commit` and `license`, `requires.python`, and
an optional `lock`).
`install` clones the index into `agent/index`, or fast-forwards its copy from
the configured location, chooses the named or the highest version, creates an
environment in `agent/core/VERSION`, installs the core at the pinned commit
with its Python dependencies, checks that the agent's command imports, and
only then writes `agent/runtime`. An interrupted installation is therefore
never used, and the next one replaces what it left. elisapkg still resolves
and builds no Python itself: it runs `uv` from `PATH`, or without uv a
`python3` of 3.11 or newer and its pip, and downloads neither; uv is told not
to fetch an interpreter. A record's `lock` names a requirements file inside
the core, generated from the core's own lock, that pins every dependency and
the build backend to a version and SHA-256 hashes, together with the SHA-256
of that file. For such a release `install` fetches the commit into
`agent/source/VERSION`, refuses a lock file whose digest differs from the
record, has the installer install exactly what the file pins, with hashes
required and from wheels only so that no build tool is fetched unpinned, and
then builds and installs the core from the fetched files with dependency
resolution, build isolation and the network all switched off. The commit and
the digests are therefore the identity of everything installed; the Python
package index only supplies bytes that must match. A release without a lock
is installed by its git address as before, the installer resolving its
dependencies, and `install` says that they are not pinned. A linked
checkout is never replaced: `install` refuses until `agent unlink`. The index
location is `ELISA_AGENT_INDEX`, else the public index; a local index may name
the code by absolute path. Fixture: `scripts/smoke/agent_install.sh`.

Expert packages will be distributed through an index that hosts metadata
only. A package version is an immutable record naming a git location with an
exact commit for code and, for learned weights, a model location such as a
Hugging Face repository with an exact revision and a SHA-256 per file.
Commits and digests are the identity; locations only say where to fetch, so
bytes can move to a mirror and a download that does not match is refused.
Branches and tags are never recorded. A record carries the package name and
version, `code` (`git`, `commit`, `license`), `requires` (core and Python
versions), the entry-point names it `contributes`, and `blobs`, each with a
`name`, `sha256`, `bytes`, a list of `sources`, an SPDX `license`, the
`attribution` its licence obliges, and whether it is `optional`, and it may
carry a `lock` like a core record's. Until an
index exists, `git` may be a local path. Weights may ride inside a
distribution when each file is at most 16 MiB and all together at most
32 MiB; larger files are blobs, kept by digest in `agent/blobs/sha256/` and
named in the expert's stored object so that its reference pins them. Data
sets never ride in a distribution, whatever their size: a package names the
digest of the published data and reads it as a blob. A blob source is either
`huggingface` with `revision` and `file`, or a plain `url` with an optional
`doi`. The index is the trust root and will be
signed under the TUF profile; it can start as a git repository where adding a
package is a reviewed change. The index is a git repository with one file per published version,
`packages/NAME/VERSION.json`. A package keeps its record, without the commit,
at the root of its own repository; publishing adds the commit and is refused
when the code has no licence, a required blob has no source, or a published
blob lacks a licence or attribution. Published versions are never changed.
The agent's `elisa-agent add` keeps a copy of the index in `agent/index` that
only fast-forwards, installs the code at the recorded commit, and admits each
required blob only when its size and SHA-256 match. Dependencies of expert
packages are pinned the way the core's are. A package's `lock` names a
requirements file in the package at that commit, with the SHA-256 of the
file, that pins by hash every dependency the package adds to those the core's
lock pins. For such a release `add` fetches the commit, refuses a lock file
whose digest differs from the record, has the installer install exactly what
the file pins, with hashes required and from wheels only, and then builds and
installs the package from the fetched files with dependency resolution, build
isolation and the network switched off. Every distribution the environment
already holds is given to the installer as a constraint at its version, so a
lock that would change what the core's lock pins, or what an earlier package
installed, is refused before anything is installed. The package is recorded
as added only after all of this and its blobs succeeded. A release without a
lock is installed by its git address, the installer resolving its
dependencies, and `add` says that they are not pinned; cores before 0.1.5
install every package that way. elisapkg forwards
`agent add` to the agent's command and downloads no expert package itself.
Installing an expert runs its code, so shared
weights must use formats that cannot execute code on load, and running
third-party agents inside the build sandbox is a prerequisite for a public
index.

## D-018: workspaces

A workspace is a directory with an `elisapkg-workspace.json` holding
`"schema-version": 1` and a `members` list of distinct relative package
directories, at most 256. It is a separate file so that `elisapkg.json` keeps
one schema. Each member stays an ordinary package with its own manifest and
lockfile; there is no shared lock or shared dependency resolution, so a
member behaves the same inside and outside the workspace. `--workspace` runs a
project command in every member, in the listed order, from the member's own
directory, exactly as if it were run there, and stops at the first failure
with that member's exit status. The workspace file is looked for in the current
directory and then in its parents, under the same trust rule as a manifest.
Without `--workspace`, the search for a project ends at a workspace file, so an
unrelated project further up is never used by mistake.
There, outside every member, the commands that make sense for each package
(`build`, `check`, `test`, `clean`, `check-manifest`, `resolve`, `update`,
`fetch`, `tree`, `outdated` and `package`) act as if `--workspace` were given,
as in Cargo, unless an argument names a package or target or asks for JSON.
Commands that name one package (`run`,
`install`, `uninstall`, `publish`) and the dependency edits (`add`, `remove`,
`update`) do not accept it, and it cannot be combined with `--manifest-path`.
`--package NAME`, or `-p NAME`, runs a command on the one member whose manifest
has that name, from anywhere in the workspace, as if its directory were given
with `--manifest-path`. `update` does not accept it: in Cargo, `update -p` names a
dependency. `new` and `init` list a new package in the nearest workspace above it,
as Cargo does, and change nothing else in the file.
A shared lock and workspace-wide resolution remain possible later; they would
need a lock format that records several roots. Fixtures:
`scripts/cli/command_regression.py` and
`scripts/cli/workspace_members_regression.py`.

## D-019: dev-dependencies

`dev-dependencies` declares packages that only the root package's test
targets use, as in Cargo. They take part in resolution and appear in the same
lockfile as normal dependencies, so one frozen lock covers every target and a
test build verifies exactly the graph that `resolve` recorded. A package used
as a dependency contributes only its `dependencies`; its dev-dependencies are
never resolved. An alias may appear in only one of the two maps.

Builds verify every locked package, then compile a subset. A `test` target
compiles the whole graph. A `bin` or `lib` target compiles only the packages
reachable from the root's `dependencies`, so a test-only library can never be
linked into a shipped binary, even when its module names clash with the
root's own code.

A release archive keeps `dev-dependencies` as the author wrote them. Signed
release metadata lists only normal dependencies, and whoever uses the release
never resolves the test-only ones, so they may even name folders that others do
not have. A registry and `fetch` check only that the section is well-formed and
repeats no normal dependency. Fixtures: `scripts/dev_dependency_build_regression.py`,
`scripts/tuf/publication_regression.py` and `scripts/tuf/commands/fetch_regression.py`.

## D-020: registry dependency builds

`build`, `run`, `test`, and `check` compile a version 3 registry graph using
only what `elisapkg fetch` verified and cached. A build never contacts a
registry provider: resolution runs in offline mode, so a registry graph must
replay its existing lock, and a missing or stale lock fails with a request to
run `resolve` and `fetch`. D-022 extends this to projects that also have local
dependencies.

Before any cached byte is used, the build checks that every locked release
has a receipt, a signed metadata snapshot, and an archive in the cache; the
first that does not is reported as ``registry dependency NAME VERSION is not
fetched; run `elisapkg fetch` ``, with the ordinary build failure status. Their
presence proves nothing, so the build then runs the offline `fetch`
verification over the whole lock: the signed graph closure and acyclicity, and
each receipt, metadata signature and expiry, archive digest and embedded
manifest, and trust-state record. Any failure stops the build with that
verification's security status.

Each release is then extracted from bytes, never from a path. The archive is
read from the cache again and used only when those in-memory bytes hash to the
locked digest. The bytes are extracted by the staged no-follow extractor into
a fresh private directory below `.elisapkg/sources/` and fingerprinted, and the
tree is published at `.elisapkg/sources/<archive-digest>/` by rename. A tree
already at that path is kept only when its fingerprint equals the fresh one;
otherwise it is removed and replaced. Extracting every time keeps the design
free of a second trusted record, and the content-addressed path keeps the
dependency aggregate, and so the receipt, stable between builds. `clean` removes
the extracted trees and leftover staging directories, and only those: other
entries keep `.elisapkg/sources/` in place. The release
manifest is read from the verified archive, must validate at the extracted
root, must name the locked package and version, must have exactly one `lib`
target, and may name only registry dependencies.

From there a release is a package rooted at its extracted directory, and the
D-014 machinery applies unchanged: D-019 selection of the packages a target
compiles, the dependency-first aggregate, private snapshots that must match the
fresh fingerprint before the sandboxed compiler reads them, and the receipt.
The receipt binds the lock digest, and with it every archive and metadata
digest, so a changed lock never reuses an artifact. Expired cached metadata
fails the build until `fetch` refreshes it. Fixture:
`scripts/registry/registry_dependency_build_regression.py`.

## D-021: projects may use different releases of one package

Trust state used to keep only the newest release of each package it had seen
and rejected anything older as a rollback. The state is shared by every project
of a user, so one project on `base` 2.0.0 stopped all others from resolving or
fetching `base` 1.1.0, although the signed index listed both.

Trust state now records each release separately. What it still rejects:

- An index with a lower generation, or other bytes at the same generation. A
  release is recorded only under the index generation that selected it, so an
  attacker cannot offer old releases by replaying an old index.
- A recorded release whose archive or metadata digest changed, however many
  newer releases were recorded since. Before, only the newest was checked.

A project's own version requirements and lockfile decide whether it may move to
an older release. To withdraw a release, publishers yank it. The state
format stays version 4; an elisapkg from before this change rejects a state
that records an older release after a newer one, rather than misreading it.
Fixtures: `scripts/smoke/registry_trust_state.sh` and
`scripts/registry/registry_messages_regression.py`.

## D-022: local and registry dependencies in one project

A project could depend on local packages or on registry packages, not both, and
a local package could not use a registry one. That ruled out an ordinary
project: an application with its own library beside it and a few published ones.

Lock version 4 holds both. Registry records stay under `packages`, where every
check of signed evidence already looks, and local records go under
`local-packages`. Projects with one kind of dependency keep versions 2 and 3,
byte for byte, so their locks do not change.

- **One solution.** The registry requirements of the project and of all its
  local packages are solved together, so a build never holds two releases of a
  package.
- **One name, one source.** A registry package may not have the name of the
  project or of a local package. This is checked against the requirements
  before a registry is read, against the solution before the lock is written,
  and whenever a lock is validated. Letting a local package silently replace a
  registry one would hide which code a build uses.
- **Neither check is weaker.** The local section must equal a fresh reading of
  the local packages, as in version 2. The registry section goes through the
  offline verification of D-020, whose starting points now include the local
  packages' requirements.
- **Local edits work offline.** A local package's digest is in the lock, so each
  edit to one changes the lock. Builds never contact a registry and would have
  had to stop at every such edit. They may instead rewrite the manifest digest
  and the local section while keeping the registry records, provided the cached,
  signed metadata shows those records are exactly what the project still needs.

Fixture: `scripts/registry/mixed_dependency_build_regression.py`.

## D-023: an `ignore` list in the manifest

Every file below a package's root is build input, so a `node_modules` folder or
a large data set beside the sources could stop every build: by its links, its
size or its number of files. `ignore` in `elisapkg.json` names what is not part
of the package.

- **Not `.gitignore`.** Generated sources are often kept out of Git and still
  needed by the build. Following `.gitignore` would break those projects, and
  the result of a build would depend on a file that is not about builds.
- **Nothing is hidden from a build.** The compiler only sees the private copy,
  which lacks the ignored files. A source that uses one fails to compile, rather
  than building from a file that the lock and the build receipt do not cover.
- **Exact paths, no wildcards.** An entry is compared while the tree is walked,
  so an ignored folder is never opened. The list is short and its effect is easy
  to see. A `*` is refused, since it would otherwise match nothing.

Fixture: `scripts/cli/ignore_regression.py`.

## D-024: what interrupted builds leave

A build copies its sources into a private directory below `.elisapkg/build` and
removes it when it ends.

While the compiler runs, elisapkg holds back the signals that ask it to stop,
such as Ctrl-C. When one is waiting, elisapkg kills the compiler and everything
it started, removes the private files, and then lets the signal end it as usual.
Without this the compiler, which has a process group of its own, would keep
running and writing to the project. Signals that elisapkg was started to ignore,
as with `nohup`, are still ignored.

That does not cover a crash, `kill -9`, or a signal that arrives while the
sources are still being copied. Each copy can be as large as the project, so the
next build removes what is left, as `clean` does.

A directory may also belong to a build that is still running. Every build
therefore holds a shared `flock` on `.elisapkg/build.flock` until its process
ends, and directories are removed only by a process that gets the lock
exclusively without waiting. Only the directories' own names are removed, below
`.elisapkg/build`, and links are not followed. A failure to lock or remove is
ignored, since a build does not depend on it. Fixture:
`scripts/cli/interrupted_build_regression.py`.

## D-025: what a lock records about a signed registry

An earlier plan was to record the version of the signed file that lists each
release, and who signed it. Both are left out.

- **They say nothing about the release.** A package's signed file gets a new
  version whenever the package publishes or withdraws anything. Recording it
  would make every lock out of date although the locked releases are the same.
- **They could not be trusted there.** A lock is an ordinary project file that
  anyone with access to the project can change. Signatures, versions and rollback
  are checked against the protected trust state, never against the lock.
- **The release itself is pinned.** The archive's digest and the dependencies
  are recorded. If the registry later gives the same version another archive or
  other dependencies, `TufLock::changed_release` reports it.

A lock is accepted only when its registry records are byte for byte what
elisapkg writes for them, so an added member or other spacing is refused.
Fixture: `scripts/tuf/lock_regression.py`.

## D-026: signing a release list takes two commands and no key

`elisapkg registry release` writes the bytes to sign, and `registry sign` takes
the signature. One command that reads a private key would be shorter, but then
every publisher's key would pass through elisapkg. Two steps also work with a
hardware key, and for a package that several people have to sign for.

- **The copy of the registry is checked first**, with the same refresh as any
  client, so a list is never based on forged or older files.
- **`sign` accepts only the next list of that package.** A list prepared before
  someone else published would undo their change.
- **A list expires after one year.** A shorter time would make publishers sign
  often without any change. Hiding a newer list is limited by the registry's
  own timestamp, which should expire much sooner.

Fixture: `scripts/tuf/commands/publisher_regression.py`.

## D-027: how a registry in a folder is updated and renewed

- **`registry update` takes every file of an update at once.** Storing them one
  by one would be simpler, but a forgotten archive or list would then leave a
  registry that clients refuse.
- **Only the timestamp is ever replaced, and it is written last.** Nothing
  refers to the other files until then.
- **Expired timestamps and snapshots can still be renewed.** `TufClient::inspect`
  checks everything that a client checks except the expiry of these two files.
  An expired root or list of packages is refused, since a renewal would not help.
- **A timestamp is valid for 7 days and a snapshot for 90.** Whoever can withhold
  files from a client can hide an update until the timestamp expires. A day would
  be safer, but is too short for someone who signs by hand.

Fixture: `scripts/tuf/commands/operator_regression.py`.

## D-028: a package is listed before it has releases

A new package needs keys before anyone can sign its first release list, and a
list needs a signature before a snapshot can name it. elisapkg therefore lets
the list of packages name a package that the snapshot does not.

- **Clients say that such a package has no releases yet.** A release that
  depends on it cannot be chosen, as with a package that does not exist.
- **It hides nothing.** Once a snapshot has named a package's list, a later one
  without it is refused.
- **An empty folder counts as a new registry only if this user never saw the
  registry before.** Otherwise a wrong path would start its versions over.

Fixture: `scripts/tuf/commands/creation_regression.py`.

## D-029: keys are added before others are removed

A client refuses a file that is not signed by the keys its root names. If one
root swapped a key, every file signed with the old key would be refused until
new ones were in place. elisapkg therefore changes one key at a time: add the
new one, sign with it, then remove the old one.

- **`update` checks the files in use.** It refuses a root or a list of packages
  under which a current file would lack signatures, whatever tool made it.
- **A root is stored by itself.** The files that depend on it can then be
  checked against a root that clients already see.
- **The number of signatures that a role needs stays the same.** A key cannot
  be removed if too few would remain.
- **Publishers can replace an expired list.** Only they can sign it, and the
  files above it are still checked as for any client.

Fixture: `scripts/tuf/commands/keys_regression.py`.

## D-030: a removed package keeps its name

A removed name that anyone could register again would let a stranger send code
to every project that still asks for the old package. Such takeovers have
happened in other registries.

- **The snapshot keeps naming a removed package.** The TUF rules demand it: a
  list that was named once may not disappear. It also remembers the name.
- **The package comes back only with a key that signed its last release list.**
  `registry targets` refuses other keys, and so does `update`, whatever tool
  made the files. The old list counts only as the snapshot describes it.
- **A package without releases is not protected.** Nobody can depend on it yet.
- **Whoever runs the registry can still hand a package over.** It takes the old
  key to list it, and then `add-key` and `remove-key` in the open.

Fixture: `scripts/tuf/commands/removal_regression.py`.

## D-031: how a project uses a signed registry

- **Trust decides, not the folder.** A signed registry is required once a root
  is trusted for `primary`, or when the lock has version 5. If the files in the
  folder decided, an attacker could remove the signatures and have elisapkg fall
  back to the older test registry.
- **Builds check the signatures again.** `fetch` stores the signed files next to
  the archives. A build starts from the trusted root and checks everything, so
  neither the cache nor the lock has to be trusted.
- **A build does not compare the stored files with newer ones.** Another project
  may have fetched later, and that must not break this one. A release revoked
  since then is noticed at the next `fetch`, or when the stored files expire.
- **There is one registry, called `primary`.** Manifests have only this name.
  A release that depends on another registry is not offered.

Fixtures: `scripts/tuf/project_regression.py`,
`scripts/tuf/commands/resolve_regression.py` and
`scripts/tuf/commands/fetch_regression.py`.

## D-032: registry files are downloaded with the host's curl

macOS, Windows and most Linux systems come with curl. It brings TLS, proxies and
the system's certificates, and it runs as a process of its own. A TLS library
inside elisapkg would have to be updated with every security fix.

- **A server is only a source of bytes.** Each file takes the same path through
  the signature checks as one from a folder.
- **HTTPS only, and no redirects.** The user's curl settings file is not read,
  since it could allow either or skip the check of the server's certificate.
- **Only 404 means that a file is absent.** The search for newer root files ends
  at the first absent one. If any error ended it, a server could hide that a
  stolen key was replaced.
- **Nothing can switch it on yet.** A location is a folder or a server by its
  type, not by how its text looks. Commands create only folders, so an address in
  `ELISAPKG_REGISTRY_DIR` is just a folder that does not exist.

Fixture: `scripts/tuf/downloads/download_regression.py`.

## D-033: a project folder on Windows is judged by its owner

On macOS and Linux a project is refused when other users can change its folder or
one above it. Windows gives every account that signs in write access to most
folders outside the home folder: all of a data drive, and every new folder
directly on `C:`. The same rule there would refuse nearly every project outside
the home folder, and the cure would be to change the access to a whole drive.

- **Project folders must belong to the user or the system.** Git applies the same
  test before it trusts a repository. The same goes for the files elisapkg
  replaces in them, such as `elisapkg.json`.
- **A project found in a folder above must be the user's own.** Another account
  can add an `elisapkg.json` to `D:\`, so the file's owner is checked as well
  before elisapkg uses a project nobody named.
- **Everything else stays strict.** Installed programs, the compiler and other
  tools, trusted keys and the elisapkg home still have to be out of reach of other
  accounts, and so are the private folders a build works in.
- **What this leaves open.** Another account on the same computer can change the
  sources of such a project, as it can for every other tool there. Keep projects
  in the home folder on a computer you share.

Fixture: `scripts/windows_smoke.sh`.

## D-034: a Git dependency is one commit, unpacked into the project

Without a public registry, Git is how most people share a package. A dependency
on a repository must not weaken what the lockfile promises: that everybody
builds the same bytes.

- **The manifest names the commit.** Cargo writes the branch or tag there and the
  commit in the lockfile. Go writes the commit, as here. A reader then sees what
  is used, nothing moves without an edit, and a dependency's own Git dependencies
  are fixed too. The price is that `update` does not move it; `add --git` does.
- **The lock keeps its format.** The sources are unpacked to
  `.elisapkg/git/COMMIT` and are from there on a local package, with the same
  digests, checks and sandbox. The SHA-256 digests in the lock also mean that
  nothing rests on Git's older SHA-1.
- **The host's `git` does the downloading.** It knows the user's keys, proxies and
  credential helpers, as curl does in D-032.
- **The repository decides nothing.** Hooks and filters could run programs, and
  `.gitattributes` could give each system other line endings. The first are
  switched off and the second is overruled, so every computer gets the same
  bytes. Links and submodules are not followed. Only `https`, `ssh` and
  `file` addresses are used; plain `http` and `git://` protect nothing. A `file`
  address cannot name a server, because Windows would sign in to it.
- **An unpacked commit is recorded.** People edit a dependency to try something
  and forget it. Without the record, the next `resolve` would lock that edit
  under the commit's name.
- **No passwords in addresses.** `elisapkg.json` is committed, so an address with
  one is refused.
- **`install --git` uses the same code**, in a folder of the elisapkg home. The
  sources are removed once the program is installed.
- **Packages are found through the workspace file.** Searching every folder, as
  Cargo does, would also find examples and test data. A package that the file does
  not list can still be named with `path`. The whole commit is unpacked and
  recorded, so a package may use its neighbours, and a change to one is noticed.

Fixture: `scripts/cli/git_dependency_regression.py`.
