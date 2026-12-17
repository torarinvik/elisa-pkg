# Publishing to a signed registry

A signed registry is a set of files in which every release is listed by its
publisher and protected by signatures. This guide shows how to add a release to
one, and how to withdraw a release again.

elisapkg works only with a copy of the registry in a local folder. It does not
download or upload anything. [The TUF profile](tuf-profile.md) lists what is
still missing. To use packages from a registry, read
[using a signed registry](using-a-signed-registry.md).

## What you need

- A copy of the registry in a folder, called `registry` below.
- The registry's root file, `root.json`. It says whose signatures count, so get
  it from someone you trust rather than from the registry itself.
- An Ed25519 key. Whoever runs the registry must have listed its public half
  for your package.

elisapkg never asks for your private key. It writes the bytes to sign, you sign
them with a tool of your own, and elisapkg checks the result.

## Publish a release

Trust the registry once. Projects always look for it under the name `primary`:

    elisapkg registry trust primary root.json

In the package, write the archive:

    elisapkg package

Prepare the next release list. elisapkg checks the whole copy of the registry
first, and takes everything about the release from the archive:

    elisapkg registry release primary ../registry .elisapkg/package.tar to-sign.json

Sign exactly the bytes of that file. With OpenSSL 3 (on macOS, not the
system's LibreSSL; see [the operator guide](running-a-signed-registry.md#the-files)):

    openssl pkeyutl -sign -rawin -inkey key.pem -in to-sign.json -out signature

Add the signature. elisapkg refuses one that does not belong to this list or to
a key of the package:

    elisapkg registry sign primary ../registry PACKAGE to-sign.json signature signed.json

If the package needs signatures by several keys, the command says so. Pass
`signed.json` to the next person, who signs the same `to-sign.json` and runs
`registry sign` with `signed.json` as the list and a new name for the output.

Send the signed list and the archive to whoever runs the registry. They add both
as [their own guide](running-a-signed-registry.md) describes. You can then check a fresh copy as a client would:

    elisapkg registry check primary ../registry PACKAGE

## Withdraw a release

    elisapkg registry yank primary ../registry PACKAGE VERSION to-sign.json

Then sign as above. There are three such actions:

| Action | Effect |
| --- | --- |
| `yank` | New projects no longer get the release. Projects that already lock it keep it. |
| `unyank` | Offers a yanked release again. |
| `revoke` | Nobody gets the release, not even a project that locks it. This cannot be undone. |

A release itself never changes: a version that was published once cannot be
published again, even after it was revoked.

## Renew a list or change your key

    elisapkg registry renew primary ../registry PACKAGE to-sign.json

This keeps every release as it is. Sign the new list as above. Use it before a
list expires, or when you have a new key: first send its public half to whoever
runs the registry, and renew the list with the new key once they have added it.

## Good to know

- A list is valid for one year from when it was prepared. Any new list starts a
  new year. A package without changes needs `renew` before the year ends, and
  can still be renewed later.
- Every list has a number one higher than the last. If someone else publishes
  between preparing and signing, `registry sign` refuses yours; prepare it again
  from a new copy of the registry.
- Existing files are never replaced. Give each output a new name.
