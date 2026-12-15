# Publishing to a signed registry

A signed registry is a set of files in which every release is listed by its
publisher and protected by signatures. This guide shows how to add a release to
one, and how to withdraw a release again.

elisapkg works here only with a copy of the registry in a local folder. It does
not download or upload anything, and no other command uses signed registries
yet. [The TUF profile](tuf-profile.md) lists what is still missing.

## What you need

- A copy of the registry in a folder, called `registry` below.
- The registry's root file, `root.json`. It says whose signatures count, so get
  it from someone you trust rather than from the registry itself.
- An Ed25519 key. Whoever runs the registry must have listed its public half
  for your package, and must have given the package a first, empty release list.

elisapkg never asks for your private key. It writes the bytes to sign, you sign
them with a tool of your own, and elisapkg checks the result.

## Publish a release

Trust the registry once, under the name that its packages use for it:

    elisapkg registry trust main root.json

In the package, write the archive:

    elisapkg package

Prepare the next release list. elisapkg checks the whole copy of the registry
first, and takes everything about the release from the archive:

    elisapkg registry release main ../registry .elisapkg/package.tar to-sign.json

Sign exactly the bytes of that file. With OpenSSL 3:

    openssl pkeyutl -sign -rawin -inkey key.pem -in to-sign.json -out signature

Add the signature. elisapkg refuses one that does not belong to this list or to
a key of the package:

    elisapkg registry sign main ../registry PACKAGE to-sign.json signature signed.json

If the package needs signatures by several keys, the command says so. Pass
`signed.json` to the next person, who signs the same `to-sign.json` and runs
`registry sign` with `signed.json` as the list and a new name for the output.

Send the signed list and the archive to whoever runs the registry. They store
both and sign the registry's new `snapshot.json` and `timestamp.json`, which
elisapkg has no command for. You can then check a fresh copy as a client would:

    elisapkg registry check main ../registry PACKAGE

## Withdraw a release

    elisapkg registry yank main ../registry PACKAGE VERSION to-sign.json

Then sign as above. There are three such actions:

| Action | Effect |
| --- | --- |
| `yank` | New projects no longer get the release. Projects that already lock it keep it. |
| `unyank` | Offers a yanked release again. |
| `revoke` | Nobody gets the release, not even a project that locks it. This cannot be undone. |

A release itself never changes: a version that was published once cannot be
published again, even after it was revoked.

## Good to know

- A list is valid for one year from when it was prepared. Any new list starts a
  new year, so a package without changes needs a new list before the year ends.
- Every list has a number one higher than the last. If someone else publishes
  between preparing and signing, `registry sign` refuses yours; prepare it again
  from a new copy of the registry.
- Existing files are never replaced. Give each output a new name.
