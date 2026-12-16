# Using a signed registry

A signed registry is a folder of packages in which every release is protected by
signatures. elisapkg checks them, so a changed or replaced package is noticed.
This guide shows how to use its packages in a project.

elisapkg does not download anything yet. You need a copy of the registry in a
folder, for example on a shared drive or from a Git repository.

## Trust the registry once

Get the registry's root file from someone you trust, not from the registry
itself. It says whose signatures count:

    elisapkg registry trust primary root.json

Projects always use the name `primary`. Then tell elisapkg where the copy is:

    export ELISAPKG_REGISTRY_DIR=/path/to/registry

## Use a package

Find a package, and look at its versions:

    elisapkg search json
    elisapkg info json-tools

Add it to your project. This writes the requirement in `elisapkg.json`, and the
exact versions of it and everything it needs in `elisapkg.lock`:

    elisapkg add json-tools

Store the packages in the project, and build:

    elisapkg fetch
    elisapkg build

Commit `elisapkg.lock`. It pins every package by its SHA-256 digest, so everyone
builds the same code.

Later, `elisapkg outdated` shows newer releases, `elisapkg update` takes those
that your requirements allow, and `elisapkg why PACKAGE` says which dependency
needs a package.

## Without the registry

`fetch` keeps the packages, and a copy of the signed files, in the project's
`.elisapkg/cache`. `build`, `run`, `test`, `check` and `fetch --offline` use only
these. They check every signature again, so changing the cache does not help an
attacker.

Signed files expire, so that nobody can hide a newer release for long. When the
copy in the project has expired, builds say so. Run `elisapkg fetch` again.

## When something is refused

| Exit status | Meaning | What to do |
| --- | --- | --- |
| 3 | No release fits, the lock is out of date, or the folder is not set | Follow the message, often `elisapkg resolve` |
| 4 | A package was not fetched yet | Run `elisapkg fetch` |
| 5 | A file is forged, changed, older than one seen before, or expired | Get a fresh copy. If that does not help, ask whoever runs the registry |

## Limits

- `search` leaves out packages whose release list is expired or changed, and says
  how many.
- All packages of a project come from one registry.
- Once you trust a root for `primary`, every project uses the signed registry.
  Locks from the [older test registry](registry.md) are refused then.
- `elisapkg fetch PACKAGE VERSION` does not work. Packages are fetched for a
  project.
- `elisapkg install PACKAGE` and publishing over a network do not exist yet.
