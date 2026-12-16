# `elisapkg.lock` schemas version 2, 3 and 4

The lockfile records the exact resolution policy and selected package bytes. It is generated but intended to be committed. `--locked` and `--frozen` never edit it; a missing or byte-different lock is an error. Normal `resolve` writes the file only after validation succeeds. No command replaces a lock it cannot read, such as a damaged one or one with merge conflicts, because that would lose the versions it records: restore it from version control, or delete it to select versions again. `fetch` validates the root manifest fingerprint first; for a lock with registry packages (v3 and v4) it then checks every exact record against freshly authenticated metadata before caching the archive.

Use `fetch --locked` without package arguments to select releases from
`elisapkg.lock`. A named `fetch PACKAGE VERSION` selects a release independently
and cannot be combined with `--locked`, `--frozen`, or `--offline`.

Package version strings in both local and registry lock records use the same
128-byte SemVer limit as package manifests. Lock records are still untrusted
input and are rejected when their version text is malformed or exceeds that
bound.

The version says which kinds of dependency the project has, counting those of
its local packages:

| Version | `packages` holds | `local-packages` holds |
| --- | --- | --- |
| 2 | local packages | not present |
| 3 | registry packages | not present |
| 4 | registry packages | local packages |

`resolve` picks the version, so adding the first dependency of the other kind
changes it. An older elisapkg refuses a version 4 lock as one it cannot read.

A lock without registry packages looks like this:

```json
{
  "lock-version": 2,
  "resolver": "elisapkg-v2",
  "package": {"name": "elisapkg", "version": "0.2.0", "manifest-digest": "sha256:<hex>"},
  "packages": []
}
```

Registry-only graphs use lockfile version 3 and the resolver identifier
`elisapkg-registry-v1`. Each selected record includes the canonical registry
identity, exact package/version, archive filename, byte size, archive SHA-256,
and metadata SHA-256. The resolver verifies the signed metadata and archive
before emitting these records. The lockfile remains untrusted input. `resolve`
with `--locked` or `--frozen` validates its structure, root fingerprints, and
direct version constraints without contacting a registry. `fetch` revalidates
registry records against freshly authenticated metadata and can cache their
signed metadata and archives. Offline and frozen `fetch` operations can
validate matching cached signature and archive evidence. `build`, `run`,
`test`, and `check` compile registry packages only from that cached evidence, after
running the same offline verification (D-020); they never contact a registry,
so a release that has not been fetched fails the build.

A version 4 lock uses the resolver identifier `elisapkg-mixed-v1`. Its
`packages` records are those of version 3 and its `local-packages` records
those of version 2. One solution covers the registry requirements of the
project and of every local package, so they share one release of each registry
package. Package names are unique across both lists and the project itself: a
registry package with the name of a local one is refused, since source code
could not tell them apart.

Offline commands, including builds, may update a lock that has registry
packages when only `elisapkg.json` or a local package changed. The registry
records are kept as they are, and the update happens only if the cached,
signed metadata shows they are still exactly the releases the project needs.
Otherwise the lock is left alone and the command asks for `elisapkg resolve`.
`--locked` and `--frozen` never update it.

During a normal registry refresh, versions in the previous lock are soft
candidate-order preferences: a still-valid locked version is tried first, but
the preference never adds a package constraint. The new lock contains only
packages reachable from the current root requirements and the dependencies of
the selected versions. `fetch` applies the same preferences while
reconstructing the lock, then checks the exact authenticated records and graph.

Offline and frozen validation also checks every direct registry requirement
against its locked SemVer. A structurally valid record with an out-of-range
version is rejected before cached bytes are used.

After a registry archive is fetched, the content-addressed cache stores an immutable
receipt beside the blob, keyed by both archive and metadata digest. The exact signed metadata bytes are cached under their
metadata digest, with the detached signature stored beside that snapshot. The receipt
repeats the exact package, version, archive, sizes, archive and metadata digests, and
expiry. Offline or frozen `fetch` re-hashes the snapshot, verifies its signature
and dependency edges against the lock, then verifies the archive and the
pre-existing trust-state record. Missing, changed, expired, or untrusted evidence
fails closed and the lockfile is never rewritten. A build reads each verified
archive from the cache once more, requires its bytes to hash to the locked
digest, and extracts it into `.elisapkg/sources/<archive-digest>/`; the build
receipt binds the lock digest, so a changed lock never reuses an artifact built
from other releases.

Lock replacement uses an exclusive `mkstemp` file in the project directory, writes all bytes with short-write handling, calls `fsync`, closes the descriptor, and atomically renames the temporary file into place. A failed write or durability step leaves the previous lock untouched; the owner-only temporary evidence is retained for a later recovery or cleanup pass instead of unlinking a pathname that could have been replaced concurrently.

Dependency edits and normal lockfile refreshes journal the original manifest
and, when present, the original lock under `.elisapkg/transaction.*`. New lock
bytes are staged before the lockfile is atomically replaced. Startup recovery
claims the exclusive guard before replaying a stale journal and removes the
journal after a completed transaction. An existing guard blocks recovery, so a
second process cannot restore the old pair during a live edit. A leftover guard
after interruption remains fail-closed and requires explicit operator recovery.

Lock version 5 is for projects that use a
[signed registry](using-a-signed-registry.md). Each record under
`packages` names the registry, the exact version, the archive's size and
SHA-256 digest, and the release's dependencies. `local-packages` is always
present and may be empty. D-025 says what the records leave out and why.
Commands accept the lock only when it fits `elisapkg.json` and is exactly what
elisapkg would write. Builds then check its releases against the signed files
that `fetch` stored (D-031).

Absolute paths, credentials, host-specific temporary locations, and mutable branch names do not belong in a lockfile.

A [Git dependency](manifest.md#git-dependencies) is recorded like a local package
whose path is `.elisapkg/git/COMMIT`, the folder its sources are unpacked to,
or a folder in it. The
commit is in the path, and the address is in the manifest that names it, whose
digest is locked.

Local path resolution walks reachable local dependencies transitively, starting from the root's `dependencies` and `dev-dependencies`; queued packages contribute only their own `dependencies`. Paths are normalized relative to the project root (`a/../b` is recorded as `b`), duplicate package names must resolve to the same path and version, and package records are sorted by canonical package name before serialization.
The active parent chain is tracked separately from the queue, so a cycle is a
resolution error while a shared diamond dependency remains valid.

The root package record and each local record carry `manifest-digest`, a SHA-256
digest of the exact validated manifest bytes. Each local record also carries
`source-digest`, a SHA-256 digest of the complete sanitized source tree under
that package root. The root record has none: editing a project's own sources
does not make its lock out of date, and build receipts record those sources
instead. Locks written before 0.2.0 have a root `source-digest`. The tree
fingerprint sorts logical relative paths and combines each path with its raw
SHA-256 content digest; manifest and lock bytes have dedicated fields and are
excluded from this fingerprint to avoid a self-reference. These fields detect
changes to the root manifest and to dependency sources in frozen resolution.

Local graph fingerprinting is bounded to 256 MiB of source file bytes across
the root and all reachable path dependencies, with the existing 64 MiB per-file
limit. Larger graphs fail resolution before generating a lockfile; build
snapshots enforce the same 256 MiB aggregate cap during copying, and the same
limit of 4096 files in each package.

Canonical bytes are UTF-8, two-space indentation, LF endings, deterministic member ordering, sorted package and edge arrays, and exactly one terminal newline. The resolver version is part of the format so changing candidate ordering or trust policy cannot silently reuse an old result.
