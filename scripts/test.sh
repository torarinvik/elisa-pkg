#!/usr/bin/env bash
set -euo pipefail
# Fixtures that the application consumes must have a predictable, non-shared
# writable mode even on hosts whose default umask is group-friendly (for
# example 0002). The package path policy intentionally rejects group-writable
# source roots.
umask 022

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# A file's permission bits in octal. GNU stat takes -c; BSD and macOS stat
# take -f, which GNU stat accepts too but reads as a filesystem query.
file_mode() { stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1"; }
# The digest of every source file of the project in the current directory.
source_digest() {
  "$BIN" publish --dry-run --json 2>/dev/null |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["source-tree-digest"])'
}
python3 "$ROOT/scripts/check_source_layout.py"
"$ROOT/scripts/build.sh"
BIN="$ROOT/build/elisapkg"
# Keep every fixture and probe under one private directory so interrupted or
# successful runs cannot leave stale test files in the shared build tree.
TEST_TMP="$(mktemp -d "$ROOT/build/test.XXXXXX")"
# Say where a failed suite stopped. A step may also fail on purpose, as `grep`
# does when nothing should match, so note each one and show the last notes only
# when the suite itself fails. Most steps send their output to a file in
# TEST_TMP, so show the ends of the newest ones before the folder is removed.
finish_suite() {
  local status="$1" file
  if [[ "$status" -ne 0 && -s "$TEST_TMP/failed-steps" ]]; then
    echo "error: the suite stopped with status $status; the last steps that failed:" >&2
    tail -n 3 "$TEST_TMP/failed-steps" >&2
    while IFS= read -r file; do
      if [[ -s "$file" ]]; then
        echo "--- the end of $(basename "$file"):" >&2
        tail -n 20 "$file" >&2
      fi
    done < <(ls -t "$TEST_TMP"/*.err "$TEST_TMP"/*.out 2>/dev/null | head -n 2)
  fi
  rm -rf -- "$TEST_TMP"
}
set -E
trap 'echo "  ${BASH_SOURCE[0]}:$LINENO: $BASH_COMMAND" >>"$TEST_TMP/failed-steps"' ERR
trap 'finish_suite "$?"' EXIT
# The Elisa binary uses this same wrapper through execvp. Keep the smoke test
# independent of whatever compiler happens to be first on the developer's PATH.
if [[ -n "${ELISA_COMPILER_ROOT:-}" ]]; then
  export ELISAPKG_COMPILER="${ELISAPKG_COMPILER:-$ELISA_COMPILER_ROOT/scripts/elisac_stage1.sh}"
  export ELISA_RUNTIME_OBJ="${ELISA_RUNTIME_OBJ:-$ELISA_COMPILER_ROOT/build/runtime/elisacore_runtime.o}"
  export ELISA_STAGE1_BIN="${ELISA_STAGE1_BIN:-$ELISA_COMPILER_ROOT/bin/elisac-stage1}"
fi
export ELISA_ALLOW_STALE_STAGE1="${ELISA_ALLOW_STALE_STAGE1:-0}"
# The program, its manifest and the changelog name the same version.
ELISAPKG_VERSION="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["package"]["version"])' "$ROOT/elisapkg.json")"
test "$("$BIN" --version)" = "elisapkg $ELISAPKG_VERSION"
grep -F "## $ELISAPKG_VERSION" "$ROOT/CHANGELOG.md" >/dev/null
"$BIN" doctor | grep -F 'build sandbox: ' >/dev/null
"$BIN" doctor | grep -F 'wasm linker: ' >/dev/null
python3 "$ROOT/scripts/ffi_boundary_test.py"
python3 "$ROOT/scripts/tuf/policy_regression.py"
python3 "$ROOT/scripts/tuf/signature_regression.py"
python3 "$ROOT/scripts/tuf/root_regression.py"
python3 "$ROOT/scripts/tuf/chain_regression.py"
python3 "$ROOT/scripts/tuf/delegation_regression.py"
python3 "$ROOT/scripts/tuf/release_regression.py"
python3 "$ROOT/scripts/tuf/refresh_regression.py"
python3 "$ROOT/scripts/tuf/store_regression.py"
python3 "$ROOT/scripts/tuf/catalog_regression.py"
python3 "$ROOT/scripts/tuf/resolution_regression.py"
python3 "$ROOT/scripts/tuf/lock_regression.py"
python3 "$ROOT/scripts/tuf/project_regression.py"
python3 "$ROOT/scripts/tuf/archive_regression.py"
python3 "$ROOT/scripts/tuf/publication_regression.py"
python3 "$ROOT/scripts/tuf/signing_regression.py"
python3 "$ROOT/scripts/tuf/roundtrip_regression.py"
python3 "$ROOT/scripts/tuf/commands/publisher_regression.py"
python3 "$ROOT/scripts/tuf/commands/operator_regression.py"
python3 "$ROOT/scripts/tuf/commands/creation_regression.py"
python3 "$ROOT/scripts/tuf/commands/keys_regression.py"
python3 "$ROOT/scripts/tuf/commands/removal_regression.py"
python3 "$ROOT/scripts/tuf/commands/resolve_regression.py"
python3 "$ROOT/scripts/tuf/commands/fetch_regression.py"
python3 "$ROOT/scripts/tuf/commands/cache_regression.py"
python3 "$ROOT/scripts/tuf/downloads/download_regression.py"
python3 "$ROOT/scripts/tuf/fuzzing/registry_files_regression.py"
python3 "$ROOT/scripts/security/linux_acl_regression.py"
python3 "$ROOT/scripts/macos_toolchain_path_regression.py"
python3 "$ROOT/scripts/toolchain/bootstrap_regression.py"
python3 "$ROOT/scripts/toolchain/selection_regression.py"
python3 "$ROOT/scripts/toolchain/bundle_regression.py"
python3 "$ROOT/scripts/security/collect_files_budget_regression.py"
python3 "$ROOT/scripts/build_include_regression.py"
python3 "$ROOT/scripts/build_provenance_regression.py"
python3 "$ROOT/scripts/local_dependency_build_regression.py"
python3 "$ROOT/scripts/dev_dependency_build_regression.py"
python3 "$ROOT/scripts/registry/registry_dependency_build_regression.py"
python3 "$ROOT/scripts/registry/mixed_dependency_build_regression.py"
python3 "$ROOT/scripts/registry/registry_messages_regression.py"
python3 "$ROOT/scripts/security/package_path_policy_regression.py"
python3 "$ROOT/scripts/security/ffi_fifo_regression.py"
python3 "$ROOT/scripts/security/ffi_source_open_regression.py"
python3 "$ROOT/scripts/security/access_regression.py"
python3 "$ROOT/scripts/security/crypto_provider_trust_regression.py"
python3 "$ROOT/scripts/security/inherited_fd_regression.py"
python3 "$ROOT/scripts/security/process_group_regression.py"
python3 "$ROOT/scripts/security/install_lock_regression.py"
python3 "$ROOT/scripts/security/install_transaction_regression.py"
python3 "$ROOT/scripts/security/install_killpoint_regression.py"
python3 "$ROOT/scripts/security/install_identity_regression.py"
python3 "$ROOT/scripts/transaction_guard_regression.py"
python3 "$ROOT/scripts/sandbox_policy_test.py"
python3 "$ROOT/scripts/linux_sandbox_policy_test.py"
python3 "$ROOT/scripts/security/archive_extract_regression.py"
python3 "$ROOT/scripts/security/index_generation_race_regression.py"
python3 "$ROOT/scripts/security/trust_state_registry_isolation_regression.py"

source "$ROOT/scripts/smoke/cli_output_and_source_policy.sh"

source "$ROOT/scripts/smoke/resolution_and_signatures.sh"

source "$ROOT/scripts/smoke/registry_trust_roots.sh"

source "$ROOT/scripts/smoke/registry_expiry_and_offline.sh"
source "$ROOT/scripts/smoke/registry_selection_and_path_security.sh"
source "$ROOT/scripts/smoke/registry_trust_state.sh"
source "$ROOT/scripts/smoke/archive_integrity_and_graphs.sh"

CASE="$TEST_TMP/test-package-$(date +%s%N)"
mkdir -p "$CASE"
(
  cd "$CASE"
  source "$ROOT/scripts/smoke/binary_build_and_package_selection.sh"
  source "$ROOT/scripts/smoke/package_cache_and_release_preflight.sh"
)

source "$ROOT/scripts/smoke/targets_and_invalid_projects.sh"
source "$ROOT/scripts/smoke/toolchain_store.sh"
source "$ROOT/scripts/smoke/agent_runtime.sh"
source "$ROOT/scripts/smoke/agent_install.sh"
python3 "$ROOT/scripts/regression_test.py"
python3 "$ROOT/scripts/cli/command_regression.py"
python3 "$ROOT/scripts/cli/init_regression.py"
python3 "$ROOT/scripts/cli/project_feedback_regression.py"
python3 "$ROOT/scripts/cli/local_dependency_failure_regression.py"
python3 "$ROOT/scripts/cli/unusable_project_regression.py"
python3 "$ROOT/scripts/cli/file_names_regression.py"
python3 "$ROOT/scripts/cli/ignore_regression.py"
python3 "$ROOT/scripts/cli/git_dependency_regression.py"
python3 "$ROOT/scripts/cli/interrupted_build_regression.py"
python3 "$ROOT/scripts/cli/compiler_start_regression.py"
python3 "$ROOT/scripts/cli/messages_regression.py"
python3 "$ROOT/scripts/cli/completions_regression.py"
python3 "$ROOT/scripts/cli/run_regression.py"
python3 "$ROOT/scripts/cli/wasm_build_regression.py"
python3 "$ROOT/scripts/cli/workspace_members_regression.py"
python3 "$ROOT/scripts/cli/install_root_regression.py"
echo "elisapkg smoke tests passed"
