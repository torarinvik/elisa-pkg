# Troubleshooting

Start with `elisapkg doctor`. It shows which compiler and build sandbox
elisapkg uses, and whether installed programs are on your `PATH`, with the
line that adds them if they are not. It exits with status 7 when builds have
no compiler they can use, so a setup script can check it.

## Setting up

- **No Elisa compiler is set up:** Run `doctor` to see which compiler builds select. Link a checkout with `elisapkg toolchain link NAME PATH`, or set `ELISAPKG_COMPILER` to the absolute path of the trusted compiler wrapper.
- **Missing compiler, wrapper, or runtime:** A compiler checkout needs three files: `bin/elisac-stage1` (`bin/elisac-stage1.exe` on Windows), `scripts/elisac_stage1.sh`, and `build/runtime/elisacore_runtime.o`. If one is missing, build the compiler in that checkout first, as its own instructions describe.
- **"elisapkg.json is not a valid manifest: it is not valid JSON":** The message gives the line and column of the first mistake. JSON differs from Cargo's TOML in ways that are easy to miss: every key and string needs double quotes, and a comma may not come before `}` or `]`.
- **Manifest or target not found:** Run the command inside the project; elisapkg looks for `elisapkg.json` in the current directory and its parents, but not past a directory other users can write to. Otherwise check the target's `name` and `kind` in `elisapkg.json`. Use [the manifest reference](manifest.md) when defining a new target.

## The lockfile

- **Frozen lock is stale:** Review the source or dependency changes. If they're intentional, run `resolve` and review the updated `elisapkg.lock`.
- **The lockfile has merge conflicts:** run `elisapkg update`. It selects every version again, as it always does, and writes a new lock. Review the change before you commit it.
- **The lockfile cannot be read:** `elisapkg.lock` is damaged or was written by a newer elisapkg. Restore it from version control. Deleting it also works, but the next `resolve` may then select other versions.

## Project folders and files

- **A project file could not be written:** elisapkg writes `elisapkg.lock` and the `.elisapkg` directory in the project. Check that both belong to you, for example after running elisapkg with `sudo`.
- **`other users can change the folder`:** elisapkg does not create or read a package there, because someone else could replace its files. Run the `chmod` command the message shows, or use a folder only you can change. A group-writable directory is accepted when its group is your own private group, as under a `umask` of `0002`.
- **Could not lock the project:** Commands started side by side in one project take turns, and each waits up to 10 seconds. If that was not enough, let the other command finish, then run this one again.
- **Project transaction recovery failed:** Let any active package edit finish, then retry. If recovery still fails, preserve `elisapkg.json`, `elisapkg.lock` if present, and the files named `.elisapkg/transaction.*` together for inspection. Run `elisapkg doctor` for toolchain diagnostics while recovery is blocked.

## Building

- **Sandbox unavailable:** Project builds run only inside the build sandbox: Seatbelt on macOS, Landlock on Linux, low integrity on Windows. On macOS, an installed `sandbox-exec` alone does not prove a profile can run. On Linux, `doctor` reports the Landlock version; a kernel without Landlock, or one booted without it in its `lsm=` list, cannot build projects. On Windows, a build stops if it cannot label its scratch directory or lower the compiler's integrity level.
- **Files in the project changed during the build:** Every file in the project is a build input, so a build that writes its log inside the project, as in `elisapkg build > build.log`, changes its own inputs and is not published. Write logs outside the project.
- **`call to "print" requires can[Global]` when printing a number:** Printing text needs no permission, but printing a number does. Grant it at the call, as in `print(total) can Global{Read,Write}`, or around several lines with a `can Global{Read,Write}:` block. A `can[...]` clause on `main` itself does not help: it states what callers of a function must grant, not what the function's own body may do.
- **`unexpected token INDENT` in a file that looks right:** The file probably has Windows line endings, which the Elisa compiler does not accept yet. Git for Windows adds them by default. Commit your work first, as the last step discards changes that are not committed. Add a `.gitattributes` file with the line `* text=auto eol=lf`, run `git add .gitattributes` and `git add --renormalize .`, and commit. Then run `git rm -rq --cached .` and `git reset --hard`.

## Installing programs

- **Installed program not found:** `install` warns when the prefix's `bin` directory, `~/.elisapkg/bin` by default, is not on `PATH`. Add it to `PATH` in your shell's startup file.
- **Local install refused:** Installing replaces only a program elisapkg installed itself and that still matches its receipt. If another file is in the way, or the program was changed, delete that file first, or choose another private, trusted directory with `--root PATH`.

## Windows

- **A project folder on Windows belongs to another account:** elisapkg uses a project only when its folder belongs to you or the system. Copy the project to a folder you created. On a computer you share, use your home folder.
- **Windows signature checks fail:** Install OpenSSL under `C:\Program Files\OpenSSL`, or remove other users' write access to `C:\msys64`. See [compatibility](compatibility.md#windows).
