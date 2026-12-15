# Running a signed registry

This guide is for whoever keeps the files of a signed registry. It shows how to
accept releases from publishers and how to keep the registry from expiring.
Publishers have [a guide of their own](publishing-to-a-signed-registry.md).

elisapkg works here only with a registry in a local folder. It does not download
or upload anything, and no other command uses signed registries yet.

## The files

| File | What it says | Who signs it |
| --- | --- | --- |
| `N.root.json` | Which keys count for the files below | The root keys |
| `N.targets.json` | Which packages exist, and who may publish each | The targets key |
| `N.package-NAME.json` | The releases of one package | Its publisher |
| `N.snapshot.json` | The current version of every list | The snapshot key |
| `timestamp.json` | The current snapshot | The timestamp key |

`N` is the version of the file. Files with a number never change. A client reads
`timestamp.json` first, so an update becomes visible when that file is replaced.

elisapkg has no command yet that creates a registry, adds a package or changes
keys. The first two rows have to be made with another TUF tool.

## Before you start

Trust your own registry once, with its root file:

    elisapkg registry trust main root.json

The commands below check the registry before they prepare anything. elisapkg
never asks for a private key: it writes the bytes to sign, and you sign them
with a tool of your own.

## Accept releases

A publisher sends a signed list, and the archive of each new release.

Prepare the next snapshot. You can name the lists of several packages:

    elisapkg registry snapshot main registry snapshot-to-sign alpha.json beta.json

Sign those bytes with the snapshot key, and add the signature:

    openssl pkeyutl -sign -rawin -inkey snapshot.pem -in snapshot-to-sign -out signature
    elisapkg registry sign main registry snapshot-to-sign signature snapshot.json

Do the same for the timestamp, which names the new snapshot:

    elisapkg registry timestamp main registry timestamp-to-sign snapshot.json
    openssl pkeyutl -sign -rawin -inkey timestamp.pem -in timestamp-to-sign -out signature-2
    elisapkg registry sign main registry timestamp-to-sign signature-2 timestamp.json

Store everything, in any order:

    elisapkg registry update main registry timestamp.json snapshot.json alpha.json beta.json alpha.tar beta.tar

`update` first checks all the files together, as a client would. If one is
missing, wrong or not needed, it says which, and changes nothing. The timestamp
is written last. If the command is interrupted, clients still see the registry
as it was, and you can run the same command again.

## Renew a registry

A timestamp is valid for 7 days and a snapshot for 90. Clients refuse a registry
whose files have expired, even if nothing changed, because someone could be
hiding a newer version from them. You can renew both after they have expired.

To renew the timestamp, leave out the snapshot. Then sign it as above, and pass
it alone to `update`:

    elisapkg registry timestamp main registry timestamp-to-sign

To renew the snapshot, leave out the lists. It needs a new timestamp too:

    elisapkg registry snapshot main registry snapshot-to-sign
