# Running a signed registry

This guide is for whoever keeps the files of a signed registry. It shows how to
create one, accept releases from publishers, change its keys and keep the
registry from expiring.
There are separate guides for [publishers](publishing-to-a-signed-registry.md)
and for [people who use its packages](using-a-signed-registry.md).

elisapkg works only with a registry in a local folder. It does not download or
upload anything.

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

elisapkg never asks for a private key. It writes the bytes to sign, and you sign
them with a tool of your own. These examples use OpenSSL 3.

On macOS, the `openssl` that comes with the system is LibreSSL, which cannot make
Ed25519 keys. Install OpenSSL 3 or newer, for example with `brew install openssl`,
and use the `openssl` in `$(brew --prefix openssl)/bin`.

## Create a registry

Make a key for each of the four roles, and write its public half:

    openssl genpkey -algorithm ED25519 -out root.pem
    openssl pkey -in root.pem -pubout -out root.public

Do the same for `targets`, `snapshot` and `timestamp`. The root key is the one
that everything else depends on. Keep it offline, and keep a copy: without it,
nobody can replace any key of the registry.

Prepare the root file and sign it:

    elisapkg registry create root-to-sign root.public targets.public snapshot.public timestamp.public
    openssl pkeyutl -sign -rawin -inkey root.pem -in root-to-sign -out signature
    elisapkg registry sign-root root-to-sign signature root.json

Give `root.json` to everyone who is to use the registry, in a way that they
trust. Trust it yourself, under the name `primary`. Releases carry this name, and
projects look for it:

    elisapkg registry trust primary root.json

Make an empty folder for the files, and prepare the first list of packages:

    mkdir registry
    elisapkg registry targets primary registry targets-to-sign

## Sign and store an update

Every change follows the same steps. Sign the new list with its key, here
`targets.pem`, and add the signature:

    openssl pkeyutl -sign -rawin -inkey targets.pem -in targets-to-sign -out signature
    elisapkg registry sign primary registry targets-to-sign signature targets.json

Prepare a snapshot that names the new list, and sign it with the snapshot key:

    elisapkg registry snapshot primary registry snapshot-to-sign targets.json
    openssl pkeyutl -sign -rawin -inkey snapshot.pem -in snapshot-to-sign -out signature
    elisapkg registry sign primary registry snapshot-to-sign signature snapshot.json

Do the same for the timestamp, which names the new snapshot:

    elisapkg registry timestamp primary registry timestamp-to-sign snapshot.json
    openssl pkeyutl -sign -rawin -inkey timestamp.pem -in timestamp-to-sign -out signature
    elisapkg registry sign primary registry timestamp-to-sign signature timestamp.json

Store everything, in any order:

    elisapkg registry update primary registry targets.json snapshot.json timestamp.json

elisapkg never replaces a file that you name as output, so remove these files or
use new names for the next update.

`update` first checks all the files together, as a client would. If one is
missing, wrong or not needed, it says which, and changes nothing. The timestamp
is written last. If the command is interrupted, clients still see the registry
as it was, and you can run the same command again.

## Add a package

A publisher sends you the public half of their key. List the package with it:

    elisapkg registry targets primary registry targets-to-sign PACKAGE publisher.public

You can name several keys. Each of them may then publish the package alone.
Sign and store this as above. The package has no releases until its publisher
sends the first one.

## Remove a package

Removing a package hides all its releases at once, also from projects that
already use it: they can no longer download it. To withdraw single releases, ask
the publisher to yank or revoke them instead.

    elisapkg registry remove primary registry targets-to-sign PACKAGE

Sign and store this as above. The snapshot still names the package, because
clients refuse a registry that takes back what it listed before. The files of
the package stay in the folder, and elisapkg needs its last `N.package-NAME.json`
to protect the name. You may delete the archives in `packages/PACKAGE`, unless
the package might come back.

A removed name cannot go to somebody else, who could then send their own code to
everyone who still asks for it. To bring a package back, list it again with one
of the keys that signed its last releases. If there were never any, any key will
do.

## Accept releases

A publisher sends a signed list, and the archive of each new release.

The list is signed already, so begin with the snapshot. You can name the lists
of several packages:

    elisapkg registry snapshot primary registry snapshot-to-sign alpha.json beta.json

Sign it, then the timestamp, as above. Store the lists and the archives too:

    elisapkg registry update primary registry timestamp.json snapshot.json alpha.json beta.json alpha.tar beta.tar

## Renew a registry

A timestamp is valid for 7 days, a snapshot for 90, and the root and the list of
packages for one year. Clients refuse a registry whose files have expired, even
if nothing changed, because someone could be hiding a newer version from them.
You can renew every file, also after it has expired.

To renew the timestamp, leave out the snapshot. Then sign it as above, and pass
it alone to `update`:

    elisapkg registry timestamp primary registry timestamp-to-sign

To renew the snapshot, leave out the lists. It needs a new timestamp too:

    elisapkg registry snapshot primary registry snapshot-to-sign

To renew the list of packages, name no package. It needs a new snapshot and
timestamp:

    elisapkg registry targets primary registry targets-to-sign

To renew the root, sign the next one with the root key, and store it by itself:

    elisapkg registry root primary registry root-to-sign
    openssl pkeyutl -sign -rawin -inkey root.pem -in root-to-sign -out signature
    elisapkg registry sign primary registry root-to-sign signature root-2.json
    elisapkg registry update primary registry root-2.json

A release list is valid for one year too. Its publisher renews it with
`elisapkg registry renew`.

## Change a key

Replace a key in three steps. Clients accept the registry after each of them.

1. Add the new key. This makes a new root file. Sign and store it as above:

        elisapkg registry add-key primary registry root-to-sign snapshot new-snapshot.public

2. Renew the file of that role, here the snapshot, and sign it with the new key.
   For the root key there is nothing to do in this step.
3. Remove the old key, and sign and store the root again. You can name the key
   by its file or by its ID:

        elisapkg registry remove-key primary registry root-to-sign snapshot snapshot.public

elisapkg refuses to remove a key while a file in use still needs its signature.
If a key was stolen, take all three steps at once. `elisapkg registry keys primary
registry` lists the IDs of all keys.

The keys of a package work the same way. Name the package as `package-NAME`:

    elisapkg registry add-key primary registry targets-to-sign package-hello new-publisher.public

This makes a new list of packages instead of a root. Sign it with the targets
key, and store it with a new snapshot and timestamp. In the second step, the
publisher runs `elisapkg registry renew` and signs with the new key. That also
works when the publisher has lost the old one.
