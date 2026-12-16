#!/usr/bin/env bash
# The Windows smoke test: run from an MSYS2 clang shell after scripts/build.sh.
#
# scripts/test.sh depends on POSIX permission bits and tools. This script covers
# what the Windows platform layer must get right: project files and
# transactions, path dependencies, source snapshots, the low-integrity build
# sandbox, and running the built program in its job.
#
# Set ELISAPKG_COMPILER to the Windows Stage1 executable (bin/elisac-stage1.exe
# of a compiler checkout) and ELISA_RUNTIME_OBJ to its runtime object.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
BIN="$ROOT/build/elisapkg.exe"
[[ -x "$BIN" ]] || { echo "error: build elisapkg first with scripts/build.sh" >&2; exit 2; }
[[ -n "${ELISAPKG_COMPILER:-}" && -n "${ELISA_RUNTIME_OBJ:-}" ]] || {
  echo "error: set ELISAPKG_COMPILER and ELISA_RUNTIME_OBJ" >&2; exit 2; }

WORK="$(mktemp -d "$ROOT/build/windows-smoke.XXXXXX")"
HOME_WORK=""
SYSTEM_WORK=""
trap 'rm -rf -- "$WORK" ${HOME_WORK:+"$HOME_WORK"} ${SYSTEM_WORK:+"$SYSTEM_WORK"}' EXIT
cd "$WORK"

# Run a check and report it. A failure does not stop the script, so that one run
# shows everything that is wrong.
failures=0
check() {
  local description="$1"; shift
  if "$@" > "$WORK/out.txt" 2>&1; then
    echo "ok   $description"
  else
    echo "FAIL $description"; cat "$WORK/out.txt"; failures=$((failures + 1))
  fi
}

# Run a command that must succeed and print TEXT.
says() {
  local text="$1" output; shift
  output="$("$@" 2>&1)" || { echo "$output"; return 1; }
  echo "$output"
  [[ "$output" == *"$text"* ]]
}

check "init a program" "$BIN" init app --bin
check "init a library" "$BIN" init lib --lib
cat > lib/src/lib.elisa <<'ELISA'
module Lib:
    public:
        def answer() -> i64:
            return 42
ELISA
cat > app/src/main.elisa <<'ELISA'
def main() -> i64:
    return 0 if Lib::answer() == 42 else 1
ELISA
cd app
check "check the manifest" "$BIN" check-manifest
check "add a path dependency" "$BIN" add lib --path ../lib
check "resolve" "$BIN" resolve
check "resolve against the lock" "$BIN" resolve --locked
check "show the tree" "$BIN" tree
check "explain a dependency" "$BIN" why lib
check "report the Windows sandbox" bash -c "'$BIN' doctor | grep -F 'low integrity'"
check "build" "$BIN" build
check "run the program" "$BIN" run
check "remove the dependency" "$BIN" remove lib
check "use Git dependencies" env ELISAPKG_BIN="$BIN" python3 "$ROOT/scripts/cli/git_dependency_regression.py"

# The program without its dependency, packaged, checked and cleaned.
printf 'def main() -> i64:\n    return 0\n' > src/main.elisa
check "check the sources" "$BIN" check
check "package" "$BIN" package
check "verify the cache" "$BIN" cache verify
check "collect the cache" says "the cache holds nothing unused" "$BIN" cache gc
check "clean" says "removed the build outputs" "$BIN" clean

# Run a command that must fail and print TEXT.
refused() {
  local text="$1" output; shift
  if output="$("$@" 2>&1)"; then echo "$output"; return 1; fi
  echo "$output"
  [[ "$output" == *"$text"* ]]
}

# Installing, below a folder that does not exist yet. It is in the home folder,
# because a drive may belong to another account, where nothing is installed.
HOME_WORK="$(mktemp -d "$(cygpath -u "$USERPROFILE")/elisapkg-smoke.XXXXXX")"
TOOLS="$HOME_WORK/tools"
check "install" says "installed app to" "$BIN" install --local --root "$TOOLS"
check "run the installed program" "$TOOLS/bin/app.exe"
check "install again" says "replaced app" "$BIN" install --local --root "$TOOLS"
check "list installed programs" says "app 0.1.0" "$BIN" install --list --root "$TOOLS"
check "install where PATH looks" env "PATH=$TOOLS/bin:$PATH" "$BIN" install --local --root "$TOOLS"
cp "$WORK/out.txt" "$WORK/installed.txt"
check "give no warning about PATH" test -z "$(grep -F 'not on your PATH' "$WORK/installed.txt")"
check "uninstall" says "uninstalled app" "$BIN" uninstall app --root "$TOOLS"
check "nothing is left" test ! -e "$TOOLS/bin/app.exe"

# The same with a path as Windows writes it, such as C:\tools.
DRIVE_ROOT="$(cygpath -w "$HOME_WORK")\\drive-tools"
check "install below a drive path" says "$DRIVE_ROOT\\bin\\app.exe" "$BIN" install --local --root "$DRIVE_ROOT"
check "run the program from there" "$HOME_WORK/drive-tools/bin/app.exe"
check "uninstall from there" "$BIN" uninstall app --root "$DRIVE_ROOT"

# What the installation guide tells a new user to do: nothing is set but the user
# folder, where the elisapkg home belongs.
NEW_USER="$HOME_WORK/user"
mkdir "$NEW_USER"
as_new_user() {
  env -u ELISAPKG_COMPILER -u ELISA_STAGE1_BIN -u ELISA_RUNTIME_OBJ -u ELISAPKG_HOME \
    "USERPROFILE=$(cygpath -w "$NEW_USER")" "$BIN" "$@"
}
COMPILER_CHECKOUT="$(dirname "$(dirname "$(cygpath -u "$ELISAPKG_COMPILER")")")"
check "link a compiler" says "linked toolchain dev" as_new_user toolchain link dev "$COMPILER_CHECKOUT"
check "use it" says "default toolchain dev" as_new_user doctor
check "build with it" as_new_user build --release
check "install in the home" says "installed app to" as_new_user install --local
check "it is in the user folder" "$NEW_USER/.elisapkg/bin/app.exe"
check "list what is in the home" says "app 0.1.0" as_new_user install --list
check "uninstall from the home" as_new_user uninstall app
cd ..

# Paths with the separator that Windows' own shells complete.
check "create a package" "$BIN" new --lib 'nested\shapes'
check "it is in that folder" test -f nested/shapes/elisapkg.json
check "check it by its manifest" "$BIN" check --manifest-path 'nested\shapes\elisapkg.json'
cd app
check "add it as a dependency" "$BIN" add --path '..\nested\shapes'
check "the manifest has a portable path" grep -F '../nested/shapes' elisapkg.json
cd ..

# A new folder on the system drive, which every account can change. It is judged
# by its owner, so a project there is usable until the folder is someone else's.
SYSTEM_WORK="$(mktemp -d /c/elisapkg-smoke.XXXXXX)"
cd "$SYSTEM_WORK"
check "create a project on the system drive" "$BIN" new project
cd project
check "build there" "$BIN" build
cd src
check "find the project from a folder in it" "$BIN" build
cd ..
check "run it there" "$BIN" run
check "create a library there" "$BIN" new library --lib
cd library
check "test it" "$BIN" test
cd ..
check "depend on it" "$BIN" add --path library
check "build with it" "$BIN" build
check "package there" "$BIN" package
MSYS2_ARG_CONV_EXCL="*" check "give the folder to another account" icacls.exe "$(cygpath -w "$SYSTEM_WORK")" /setowner "*S-1-5-20"
check "refuse it then" refused "that belongs to you" "$BIN" build
cd "$WORK"

# A workspace, and one package of it by name.
mkdir group
echo '{"schema-version": 1, "members": []}' > group/elisapkg-workspace.json
cd group
check "add a package to the workspace" "$BIN" new first
check "add another" "$BIN" new second
check "list the members" grep -F second elisapkg-workspace.json
check "build one member" "$BIN" build -p second
check "build every member" "$BIN" build --workspace
(( failures == 0 )) || { echo "windows smoke test: $failures checks failed" >&2; exit 1; }
echo "windows smoke test passed"
