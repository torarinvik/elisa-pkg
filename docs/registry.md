# Local-only authenticated registry fixture

This registry exists for tests. To use packages from a registry in a project,
read [using a signed registry](using-a-signed-registry.md) instead.

This document specifies the file-backed fixture used by tests and local
development. Its detached Ed25519 signatures and custom `index`/JSON formats
are not the production registry protocol and must never be exposed as a
network API. Production remote metadata uses the TUF profile in
[`tuf-profile.md`](tuf-profile.md); only generic archive verification and
content-addressed cache behavior may be reused after TUF authenticates the
target metadata and exact bytes.

`elisapkg fetch PACKAGE VERSION` accepts an exact stable version such as
`1.2.3` and reads a deterministic file-backed registry
when `ELISAPKG_REGISTRY_DIR` is set. `elisapkg fetch` with no package arguments
walks every registry record in a validated lockfile and verifies/caches the
exact locked bytes. This provider is an isolated local test seam: metadata is
read with bounded Elisa FFI file operations and verified before archive bytes
are returned. A future network provider must implement the selected TUF profile
and may reuse only generic archive and cache APIs after authentication. The exact
archive is then rechecked and published to the project content-addressed cache
at `.elisapkg/cache/sha256/<first-two-hex>/<digest>`. Existing entries are
rehash-verified; corrupt entries are quarantined before replacement. Quarantine
uses an exclusive hard-link publication, so an existing evidence record causes a
fail-closed error rather than being replaced. No cache
pathname is treated as proof of authenticity.

`elisapkg publish --dry-run` is the local release preflight for packages that
will later be published through an authenticated registry. It validates the
frozen lockfile and source snapshot, generates and verifies the deterministic
archive twice in memory, and reports its size and digest; it never writes an
archive or contacts this provider. It refuses a package with a local dependency
(`{"path": "../sibling"}`), since the archive does not contain that folder and
nobody else could build it; `package` only warns about it.

Each verified registry archive also gets an immutable receipt in the archive digest
directory at `<archive-digest>.<metadata-digest>.receipt`. Including both digests
prevents two authenticated package/version records that share archive bytes from
colliding. The receipt binds the primary registry, package and exact version, archive
filename and size, archive digest, authenticated metadata digest, and metadata expiry.
It is created with exclusive publication and read back byte-for-byte. The
signed metadata bytes are cached at the metadata digest's content-addressed blob path,
and its raw detached signature is stored in a sibling `.sig` file with no-clobber
semantics. Offline or frozen `fetch` accepts cached registry artifacts only when
the lockfile, receipt, metadata snapshot and signature, archive bytes, expiry,
dependency edges, and previously persisted trust-state record all agree; it does
not contact a provider or rewrite the lockfile.

`build`, `run`, `test`, and `check` compile registry packages from this cache
alone (D-020). They replay the existing lock without contacting a provider, and
report ``error: registry dependency NAME VERSION is not fetched; run
`elisapkg fetch` `` (exit 6) when a release's receipt, metadata, or archive is
absent. Otherwise they run the offline `fetch` verification over the whole
lock, so tampered, expired, or untrusted evidence fails the build exactly as it
fails `fetch --offline` (exit 5). Each archive is then read from the cache
again, used only when those bytes hash to the locked digest, and extracted
through the staged no-follow extractor into a private directory, which is
published as `.elisapkg/sources/<archive-digest>/`. An existing directory there
is never trusted: it is kept only when its source fingerprint equals the fresh
extraction's and is replaced otherwise. The release's manifest is read from
the verified archive bytes and must name the locked package and version and a
single `lib` target. The extracted releases then join the dependency-first
include aggregate exactly as local dependencies do, and each is copied into a
private snapshot that must match the fresh fingerprint before the sandboxed
compiler reads it. Because offline verification checks expiry, a build fails
once the cached metadata expires, until `fetch` refreshes it. A manifest that
mixes local and registry dependencies is rejected, as resolution rejects it.
`elisapkg clean` removes the extracted releases and any leftover staging
directories, keeping the verified cache, so the next build extracts them again.

The directory must be an absolute, symlink-free path. Its layout is:

```text
REGISTRY/
  PACKAGE/index          # signed snapshot payload
  PACKAGE/index.sig      # 64 raw Ed25519 signature bytes
  PACKAGE/VERSION/metadata.json
  PACKAGE/VERSION/metadata.sig
  PACKAGE/VERSION/archive.tar
```

Set `ELISAPKG_REGISTRY_TRUST_ROOT` to an independently provisioned absolute
file containing exactly 32 raw Ed25519 public-key bytes. The key must not be
stored under the mutable registry directory. The key and every directory above
it must be owned by root or the effective user and must not be group- or
world-writable; symlinks and shared writable directories are rejected. The
configured key path is compared with the registry path lexically and, when the
paths exist, by canonical identity as well. Reads use one no-follow descriptor,
so the bytes verified are the bytes from the checked file. Persisted trust-state
and clock files follow the same ownership, permission, and descriptor rules.
On macOS, trusted directory and regular-file descriptors also reject extended
ACL allow entries and unknown ACL tags while permitting deny-only entries.
Linux checks parse access ACLs on opened descriptors, reject named user/group
entries and malformed or unreadable ACLs, and reject default ACLs on trusted
directories that elisapkg could create entries in. Both `metadata.sig` and `index.sig` are
exactly 64 raw Ed25519 signature bytes. The `index` payload is signed
byte-for-byte and uses this bounded line format:

```text
elisapkg-index:1
registry:/absolute/registry/path
package:example
generation:7
expires:1780000000
versions:
1.0.0
1.2.0
yanked:
1.0.0
```

The registry and package fields must match the configured registry and
requested package. Generation and expiry are canonical unsigned decimal
integers; generation must be positive. Versions must be unique, ascending,
stable SemVer values without build metadata, with at most 4096 entries. The
optional `yanked:` section follows the version list and contains unique,
ascending stable versions that must also appear in that list. Omitting the
section means no listed version is yanked. A new resolution excludes yanked
versions; a previously locked exact version may remain selected with a warning,
and `elisapkg update`, or `elisapkg update PACKAGE`, releases that preference. This soft yank policy
is not a security revocation mechanism: emergency security blocks must be
authenticated and enforced separately, including for locked versions. The
current signed file-backed index is a local test fixture only; it does not
implement the production TUF revocation profile. The resolver picks the highest
eligible version satisfying the requested exact, caret, tilde, or comparison
requirement. The snapshot expires within 30 days, and its generation is stored
in rollback-protected trust state under an identity bound to the registry and
package. A lower generation is rejected; reusing a generation with different
signed bytes is also rejected. The resolver carries the exact generation and
snapshot digest used for candidate enumeration through final version selection.
Before it records release trust, it checks that evidence against the persisted
index high-water mark under the same trust-state lock. If another process has
advanced the index, the stale selection fails closed.

The detached signature authenticates the publisher's declared complete
version set and its freshness window. It cannot prove that a trusted publisher
did not omit a release. A first-use client also cannot distinguish an older
still-valid signed snapshot from the latest unseen generation; expiry bounds
that replay window. Once a generation has been persisted, an older signed
snapshot is rejected. A same-user writer can still delete or corrupt provider
files to cause denial of service, but cannot alter a snapshot without the
signing key. Restoring both user-owned trust state and its clock together
remains outside this local storage mechanism's protection.

`metadata.json` is signed byte-for-byte as stored, including its final newline
if present. It must be a unique-key JSON object containing only the documented
root fields (plus the optional dependency map); unknown protocol fields are
rejected before signature use. Dependency objects likewise accept only
`registry` and `version`.

```json
{
  "schema-version": 1,
  "algorithm": "ed25519",
  "registry": "/absolute/registry/path",
  "package": "example",
  "version": "1.2.3",
  "archive": "archive.tar",
  "archive-size": 1024,
  "archive-digest": "64 lowercase hexadecimal characters",
  "expires": "<Unix timestamp generated at publish time + 1 day>"
}
```

The registry identity, package, version, archive name, byte size, and SHA-256
digest are all compared with the selected path and bytes. Every registry file
must also resolve through `realpath` to the exact requested path; symlinked
metadata, trust roots, indexes, and archives are refused. Expiry is checked
against the host wall clock, and metadata more than 30 days ahead is rejected
to prevent an accidentally or maliciously long replay window. The expiry shown
above is a placeholder: publishers must write a fresh integer Unix timestamp
within that 30-day horizon before signing. A detached signature or trust root that is missing,
malformed, unavailable, or invalid fails closed. The Ed25519 provider is the
Elisa implementation in `src/platform/ed25519.elisa`. Signature policy lives in
`src/trust.elisa` and `src/registry.elisa`.

The archive reader verifies the strict deterministic ustar subset again at the
cache boundary. `Archive::extract_ustar_archive` can extract only into a private,
empty staging directory; it accepts at most 512 regular-file entries and
rejects links, unsafe path components, duplicate case-folded names, nonzero
metadata fields, oversized files, and malformed checksums, and uses
descriptor-relative no-follow operations for every parent. The entry limit
keeps the verifier's and extractor's flat duplicate-name scans bounded even
for long common prefixes.
Network/TLS transport and publisher authorization are still disabled until
the TUF verifier and independent security review gates are complete. Signed selections are
also recorded in a user-owned trust-state file after archive verification. By
default the file is
`trust/<sha256-of-registry-root>.state` in the
[elisapkg home](elisapkg-home.md); set
`ELISAPKG_TRUST_STATE` to an absolute path when an isolated state location is
needed. Trust-state operations hold an exclusive kernel `flock`
on a persistent protected regular file at `<state>.lock`; the inode is never
removed, and the kernel releases the lock after process exit or a crash. A
pre-existing legacy lock directory fails closed and requires manual removal
after confirming no older elisapkg process is still using it. The state file
is published through a temporary file, `fsync`, atomic rename, and
parent-directory `fsync`. Every
selected release is recorded with its digests, and a later digest change for the
same version is rejected. Projects may use different releases of one package, so
an older release that the current signed index still lists is accepted; replaying
an older index is what the index generation check above rejects. Format v2 binds package, version, archive digest, and signed
metadata digest together; changing either digest for an existing version is
rejected. Legacy records without metadata identity fail closed and are not
migrated. History is independent of the project lockfile, so
restoring or deleting a project cannot reset rollback protection. A stale
directory from an older release is never removed automatically because an old
process may still be active. Beside the state file, elisapkg
durably records the greatest observed wall-clock value and the SHA-256 of the
exact state bytes in `<state>.clock`, using the same exclusive temporary-file,
`fsync`, atomic-rename, and parent-directory `fsync` sequence. Both recording
and successful verification compare the state digest before using its version
history. Verification also rechecks metadata expiry against the wall-clock
value read under the trust-state lock, then advances the bound clock on success;
expired or otherwise rejected evidence cannot advance it. A missing or restored
state file with the retained clock therefore
fails closed. A malformed clock or a later observation below its value is also
rejected before trust history can advance, protecting expiry checks from a
wall-clock rollback. A clock without a state digest is malformed and is not
migrated automatically. Restoring the state and clock together remains outside
this user-owned local storage check's protection.

The TUF persistence primitive is separate from SemVer package history.
`Registry::read_tuf_checkpoint_batch` reads the saved rows for one stable TUF
registry identity under the state lock and verifies the clock-bound state
digest; an empty result means that identity has no saved checkpoints. The
caller uses those floors while verifying an update, then passes the complete
authenticated role set to `Registry::commit_authenticated_tuf_checkpoint_batch`
as a canonical batch headed by `elisapkg-tuf-batch:1`, with one sorted
`role version digest` row per role. Each digest is SHA-256 over the canonical
JSON `signed` object used by TUF signature checks. The verifier must separately
validate each parent role's length and SHA-256 over the complete downloaded
metadata file. The store validates batch shape, rejects duplicate or unsorted
roles, checks every version against the saved role floor under lock, and commits
all changed floors in one atomic replacement. Lower versions fail with rollback;
changed bytes at an equal version fail with an equivocation status. Each state
key contains the SHA-256 of the registry identity as well as the role, including
when `ELISAPKG_TRUST_STATE` shares one parent state location across registries. The
protected sibling files use `.tuf`, `.tuf.lock`, and `.tuf.clock` suffixes and
the same no-follow reads, protected-parent checks, lock, atomic-write, and
state-digest-bound wall-clock rules described above. Callers may commit only
after the complete TUF root, timestamp, snapshot, targets, delegation,
signature, expiry, and target-authorization chain has succeeded. This storage
primitive does not implement or enable that verification workflow; remote
operations remain disabled.
