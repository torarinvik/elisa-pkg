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
trap 'rm -rf -- "$WORK"' EXIT
cd "$WORK"

check() {
  local description="$1"; shift
  if "$@" > "$WORK/out.txt" 2>&1; then
    echo "ok   $description"
  else
    echo "FAIL $description"; cat "$WORK/out.txt"; exit 1
  fi
}

check "init a program" "$BIN" init app --bin
check "init a library" "$BIN" init lib --lib
sed -i 's/"name": "app"/"name": "lib"/' lib/elisapkg.json
cat > lib/src/main.elisa <<'ELISA'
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
echo "windows smoke test passed"
