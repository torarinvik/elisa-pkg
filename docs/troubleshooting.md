# Troubleshooting

Start with `elisapkg doctor`. It shows which compiler and build sandbox
elisapkg uses, and whether installed programs are on your `PATH`.

- **Missing compiler, wrapper, or runtime:** Check that your Elisa compiler checkout has `bin/elisac-stage1` (`bin/elisac-stage1.exe` on Windows), `scripts/elisac_stage1.sh`, and `build/runtime/elisacore_runtime.o`. Bootstrap the compiler in that checkout first if its Stage1 or runtime artifacts are missing.
- **No Elisa compiler is set up:** Run `doctor` to see which compiler builds select. Link a checkout with `elisapkg toolchain link NAME PATH`, or set `ELISAPKG_COMPILER` to the absolute path of the trusted compiler wrapper.
- **Manifest or target not found:** Run the command inside the project; elisapkg looks for `elisapkg.json` in the current directory and its parents, but not past a directory other users can write to. Otherwise check the target's `name` and `kind` in `elisapkg.json`. Use [the manifest reference](manifest.md) when defining a new target.
- **Frozen lock is stale:** Review the source or dependency changes. If they're intentional, run `resolve` and review the updated `elisapkg.lock`.
- **The lockfile cannot be read:** `elisapkg.lock` is damaged, has merge conflicts, or was written by a newer elisapkg. Restore it from version control. Deleting it also works, but the next `resolve` may then select other versions.
- **A project file could not be written:** elisapkg writes `elisapkg.lock` and the `.elisapkg` directory in the project. Check that both belong to you, for example after running elisapkg with `sudo`.
- **Could not lock the project:** Commands started side by side in one project take turns, and each waits up to 10 seconds. If that was not enough, let the other command finish, then run this one again.
- **Project transaction recovery failed:** Let any active package edit finish, then retry. If recovery still fails, preserve `elisapkg.json`, `elisapkg.lock` if present, and the files named `.elisapkg/transaction.*` together for inspection. Run `elisapkg doctor` for toolchain diagnostics while recovery is blocked.
- **Sandbox unavailable:** Project builds run only inside the build sandbox: Seatbelt on macOS, Landlock on Linux, low integrity on Windows. On macOS, an installed `sandbox-exec` alone does not prove a profile can run. On Linux, `doctor` reports the Landlock version; a kernel without Landlock, or one booted without it in its `lsm=` list, cannot build projects. On Windows, a build stops if it cannot label its scratch directory or lower the compiler's integrity level.
- **Windows signature checks fail:** Install OpenSSL under `C:\Program Files\OpenSSL`, or remove other users' write access to `C:\msys64`. See [compatibility](compatibility.md#windows).
- **Destination already holds a package:** `init` also refuses a directory when a directory above it is writable by other users. A group-writable directory is accepted when its group is your own private group, as under a `umask` of `0002`.
- **Local install refused:** Installing replaces only a program elisapkg installed itself and that still matches its receipt. If another file is in the way, or the program was changed, delete that file first, or choose another private, trusted directory with `ELISAPKG_INSTALL_PREFIX`.
- **Installed program not found:** `install` warns when the prefix's `bin` directory, `~/.elisapkg/bin` by default, is not on `PATH`. Add it to `PATH` in your shell's startup file.
- **Files in the project changed during the build:** Every file in the project is a build input, so a build that writes its log inside the project, as in `elisapkg build > build.log`, changes its own inputs and is not published. Write logs outside the project.
