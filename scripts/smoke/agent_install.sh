# Sourced by scripts/test.sh after the shared smoke setup.

# `agent install` reads a core release record from the agent package index,
# builds a Python environment in agent/core/VERSION of the elisapkg home and
# records it as the runtime. Everything here is offline: the index and the
# core are local git repositories, and uv and python3 are stand-ins that log
# their command lines. A last part runs the real tools when the host has them.
#
# A release whose record names a lock is fetched into agent/source/VERSION and
# installed from its hashed requirements file; one without a lock is installed
# by its git address, with a warning that its dependencies are not pinned.
INSTALL_TMP="$TEST_TMP/agent-install"
mkdir -p "$INSTALL_TMP"
export AGENT_TOOL_LOG="$INSTALL_TMP/tools.log"

quiet_git() {
  git -c user.name=test -c user.email=test@example.invalid -c commit.gpgsign=false "$@" >/dev/null
}

# The host's own interpreter, when the host can really build an environment:
# through uv, or a python3 of 3.11 or newer.
INSTALL_HOST_PYTHON=()
if command -v uv >/dev/null 2>&1; then
  INSTALL_HOST_PYTHON=(uv run --offline --no-project --no-python-downloads python)
elif python3 -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  INSTALL_HOST_PYTHON=(python3)
fi

# write_dependency_wheel TEXT: write the wheel of the fixture dependency, whose
# one module holds TEXT, into the directory the core's lock finds wheels in.
INSTALL_WHEELS="$INSTALL_TMP/wheels"
INSTALL_WHEEL="$INSTALL_WHEELS/agent_fixture_dependency-1.0-py3-none-any.whl"
mkdir "$INSTALL_WHEELS"
write_dependency_wheel() {
  "${INSTALL_HOST_PYTHON[@]}" - "$INSTALL_WHEEL" "$1" <<'WHEEL'
import base64
import hashlib
import sys
import zipfile

information = "agent_fixture_dependency-1.0.dist-info"
contents = {
    "agent_fixture_dependency.py": sys.argv[2].encode() + b"\n",
    f"{information}/METADATA": b"Metadata-Version: 2.1\nName: agent-fixture-dependency\nVersion: 1.0\n",
    f"{information}/WHEEL": b"Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
}
record = [
    f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}"
    for name, data in contents.items()
]
contents[f"{information}/RECORD"] = ("\n".join([*record, f"{information}/RECORD,,"]) + "\n").encode()
with zipfile.ZipFile(sys.argv[1], "w") as archive:
    for name, data in contents.items():
        archive.writestr(zipfile.ZipInfo(name), data)
WHEEL
}
file_digest() {
  shasum -a 256 "$1" | awk '{print $1}'
}

# The stand-in core, a copy of the fixture as a git repository. Its lock pins
# the fixture dependency by hash when the host can build that wheel, and is
# empty otherwise.
INSTALL_CORE="$INSTALL_TMP/core repository"
cp -R "$ROOT/scripts/fixtures/agent_core" "$INSTALL_CORE"
if [[ ${#INSTALL_HOST_PYTHON[@]} -gt 0 ]]; then
  write_dependency_wheel 'VALUE = "pinned"'
  printf -- '--find-links file://%s\nagent-fixture-dependency==1.0 --hash=sha256:%s\n' \
    "$(printf '%s' "$INSTALL_WHEELS" | sed 's/ /%20/g')" "$(file_digest "$INSTALL_WHEEL")" \
    > "$INSTALL_CORE/requirements.lock"
else
  printf '# The stand-in core has no dependencies.\n' > "$INSTALL_CORE/requirements.lock"
fi
quiet_git -C "$INSTALL_CORE" init --quiet --initial-branch main
quiet_git -C "$INSTALL_CORE" add .
quiet_git -C "$INSTALL_CORE" commit --quiet -m "Stand-in core"
INSTALL_COMMIT="$(git -C "$INSTALL_CORE" rev-parse HEAD)"

# The index. Without a lock: two valid releases and one whose commit is not a
# full digest. With a lock: two valid releases, one whose digest is not the
# lock file's, and one whose lock file lies outside the code.
INSTALL_INDEX="$INSTALL_TMP/index"
mkdir -p "$INSTALL_INDEX/core"
# write_core_record VERSION COMMIT [LOCK_DIGEST [LOCK_FILE]]
write_core_record() {
  local lock=""
  [[ $# -lt 3 ]] || lock=", \"lock\": {\"file\": \"${4:-requirements.lock}\", \"sha256\": \"$3\"}"
  printf '{"elisa-agent-core": 1, "version": "%s",\n "code": {"git": "%s", "commit": "%s", "license": "0BSD"},\n "requires": {"python": ">=3.11"}%s}\n' \
    "$1" "$INSTALL_CORE" "$2" "$lock" > "$INSTALL_INDEX/core/$1.json"
}
INSTALL_LOCK_DIGEST="$(file_digest "$INSTALL_CORE/requirements.lock")"
write_core_record 0.1.0 "$INSTALL_COMMIT"
write_core_record 0.2 "$INSTALL_COMMIT"
write_core_record 0.0.9 abc123
write_core_record 0.1.1 "$INSTALL_COMMIT" "$INSTALL_LOCK_DIGEST"
write_core_record 0.1.2 "$INSTALL_COMMIT" "$(printf '%064d' 0)"
write_core_record 0.1.3 "$INSTALL_COMMIT" "$INSTALL_LOCK_DIGEST" ../requirements.lock
write_core_record 0.1.4 "$INSTALL_COMMIT" "$INSTALL_LOCK_DIGEST"
quiet_git -C "$INSTALL_INDEX" init --quiet --initial-branch main
quiet_git -C "$INSTALL_INDEX" add .
quiet_git -C "$INSTALL_INDEX" commit --quiet -m "Index"

# An interpreter stand-in: it accepts `-m pip install`, answers the import
# check, and otherwise prints its arguments and exits 9.
INSTALL_STUB="$INSTALL_TMP/stub-python"
cat > "$INSTALL_STUB" <<'STUB'
#!/bin/sh
if [ "$1 $2" = "-m pip" ]; then
  printf 'pip %s\n' "$*" >> "$AGENT_TOOL_LOG"
  exit 0
fi
[ "$3" = "import nca.agents" ] && exit 0
printf '%s\n' "$@"
exit 9
STUB
chmod 755 "$INSTALL_STUB"
export INSTALL_STUB

# Tool directories: uv with git, python3 with git, and git with a python3
# that is too old. git is the host's.
INSTALL_UV_TOOLS="$INSTALL_TMP/tools-uv"
INSTALL_PYTHON_TOOLS="$INSTALL_TMP/tools-python"
INSTALL_NO_TOOLS="$INSTALL_TMP/tools-none"
mkdir "$INSTALL_UV_TOOLS" "$INSTALL_PYTHON_TOOLS" "$INSTALL_NO_TOOLS"
for tools in "$INSTALL_UV_TOOLS" "$INSTALL_PYTHON_TOOLS" "$INSTALL_NO_TOOLS"; do
  ln -s "$(command -v git)" "$tools/git"
done
cat > "$INSTALL_UV_TOOLS/uv" <<'UV'
#!/bin/sh
printf 'uv %s\n' "$*" >> "$AGENT_TOOL_LOG"
case "$1" in
  venv)
    for environment; do :; done
    /bin/mkdir -p "$environment/bin"
    : > "$environment/pyvenv.cfg"
    /bin/cp "$INSTALL_STUB" "$environment/bin/python"
    ;;
  pip)
    [ -z "${INSTALL_FAIL:-}" ] || exit 1
    ;;
esac
exit 0
UV
cat > "$INSTALL_PYTHON_TOOLS/python3" <<'PYTHON'
#!/bin/sh
[ "$1" = "-c" ] && exit 0
printf 'python3 %s\n' "$*" >> "$AGENT_TOOL_LOG"
for environment; do :; done
/bin/mkdir -p "$environment/bin"
: > "$environment/pyvenv.cfg"
/bin/cp "$INSTALL_STUB" "$environment/bin/python"
PYTHON
printf '#!/bin/sh\nexit 1\n' > "$INSTALL_NO_TOOLS/python3"
chmod 755 "$INSTALL_UV_TOOLS/uv" "$INSTALL_PYTHON_TOOLS/python3" "$INSTALL_NO_TOOLS/python3"

# expect_install STATUS HOME TOOLS ARGS...: run `agent ARGS` with only TOOLS on PATH.
expect_install() {
  local expected="$1" home="$2" tools="$3"
  shift 3
  if PATH="$tools" ELISAPKG_HOME="$home" ELISA_AGENT_INDEX="${INSTALL_INDEX_LOCATION:-$INSTALL_INDEX}" \
      "$BIN" agent "$@" >"$INSTALL_TMP/out" 2>&1; then
    actual=0
  else
    actual=$?
  fi
  if [[ "$actual" != "$expected" ]]; then
    echo "agent $* exited $actual, expected $expected:" >&2
    cat "$INSTALL_TMP/out" >&2
    exit 1
  fi
}
install_home() {
  mkdir -m 700 "$INSTALL_TMP/$1"
  printf '%s' "$INSTALL_TMP/$1/.elisapkg"
}

# Refusals that leave no runtime behind.
REFUSED_HOME="$(install_home refused)"
expect_install 2 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install 1..2
expect_install 2 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install 0.1.0 extra
INSTALL_INDEX_LOCATION=relative/index expect_install 2 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install
INSTALL_INDEX_LOCATION="$INSTALL_TMP/no-such-index" expect_install 4 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install
expect_install 3 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install 9.9.9
expect_install 3 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install 0.0.9
expect_install 7 "$REFUSED_HOME" "$INSTALL_NO_TOOLS" install
grep -F 'elisapkg downloads neither' "$INSTALL_TMP/out" >/dev/null
INSTALL_FAIL=1 expect_install 4 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install
expect_install 3 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install 0.1.3
# A lock file that differs from the digest in its record is never installed.
: > "$AGENT_TOOL_LOG"
expect_install 5 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install 0.1.2
grep -F 'does not match the SHA-256 in its record' "$INSTALL_TMP/out" >/dev/null
! grep -F 'uv pip' "$AGENT_TOOL_LOG" >/dev/null
test ! -e "$REFUSED_HOME/agent/runtime"

# A linked checkout is never replaced.
expect_install 0 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" link "$AGENT_CHECKOUT"
expect_install 7 "$REFUSED_HOME" "$INSTALL_UV_TOOLS" install
grep -F 'agent unlink' "$INSTALL_TMP/out" >/dev/null
grep -Fx "python=$(cd "$AGENT_CHECKOUT" && pwd -P)/.venv/bin/python" "$REFUSED_HOME/agent/runtime" >/dev/null

# With uv: the highest release is installed at its pinned commit, from a
# percent-encoded address because the core's path holds a space.
UV_HOME="$(install_home with-uv)"
: > "$AGENT_TOOL_LOG"
expect_install 0 "$UV_HOME" "$INSTALL_UV_TOOLS" install
grep -F 'installed the Elisa agent core 0.2' "$INSTALL_TMP/out" >/dev/null
grep -F 'its dependencies are not pinned' "$INSTALL_TMP/out" >/dev/null
UV_PYTHON="$UV_HOME/agent/core/0.2/bin/python"
grep -Fx "python=$UV_PYTHON" "$UV_HOME/agent/runtime" >/dev/null
grep -Fx "uv venv --quiet --clear --no-python-downloads --python >=3.11 $UV_HOME/agent/core/0.2" "$AGENT_TOOL_LOG" >/dev/null
INSTALL_ADDRESS="git+file://$(printf '%s' "$INSTALL_CORE" | sed 's/ /%20/g')@$INSTALL_COMMIT"
grep -Fx "uv pip install --no-python-downloads --python $UV_PYTHON $INSTALL_ADDRESS" "$AGENT_TOOL_LOG" >/dev/null
test "$(stat -f '%Lp' "$UV_HOME/agent/core" 2>/dev/null || stat -c '%a' "$UV_HOME/agent/core")" = 700

# The installed runtime runs the agent's command like a linked one.
expect_install 9 "$UV_HOME" "$INSTALL_UV_TOOLS" list --all
test "$(sed -n '4,$p' "$INSTALL_TMP/out" | tr '\n' ' ')" = 'list --all '

# Installing again changes nothing; a named release replaces the runtime.
cp "$AGENT_TOOL_LOG" "$INSTALL_TMP/tools.before"
expect_install 0 "$UV_HOME" "$INSTALL_UV_TOOLS" install
grep -F 'already installed' "$INSTALL_TMP/out" >/dev/null
cmp -s "$AGENT_TOOL_LOG" "$INSTALL_TMP/tools.before"
expect_install 0 "$UV_HOME" "$INSTALL_UV_TOOLS" install 0.1.0
grep -Fx "python=$UV_HOME/agent/core/0.1.0/bin/python" "$UV_HOME/agent/runtime" >/dev/null

# A release published later reaches the existing copy of the index.
write_core_record 0.3.0 "$INSTALL_COMMIT"
quiet_git -C "$INSTALL_INDEX" add .
quiet_git -C "$INSTALL_INDEX" commit --quiet -m "Publish 0.3.0"
expect_install 0 "$UV_HOME" "$INSTALL_UV_TOOLS" install
grep -Fx "python=$UV_HOME/agent/core/0.3.0/bin/python" "$UV_HOME/agent/runtime" >/dev/null

# A release with a lock is fetched at its commit, and uv installs exactly what
# the lock file pins, by hash and from wheels only, then the fetched core
# without resolving or downloading anything.
: > "$AGENT_TOOL_LOG"
expect_install 0 "$UV_HOME" "$INSTALL_UV_TOOLS" install 0.1.1
! grep -F 'not pinned' "$INSTALL_TMP/out" >/dev/null
UV_PYTHON="$UV_HOME/agent/core/0.1.1/bin/python"
UV_SOURCE="$UV_HOME/agent/source/0.1.1"
test "$(git -C "$UV_SOURCE" rev-parse HEAD)" = "$INSTALL_COMMIT"
cmp -s "$UV_SOURCE/requirements.lock" "$INSTALL_CORE/requirements.lock"
grep -Fx "uv pip install --no-python-downloads --python $UV_PYTHON --require-hashes --only-binary :all: --requirement $UV_SOURCE/requirements.lock" "$AGENT_TOOL_LOG" >/dev/null
grep -Fx "uv pip install --no-python-downloads --python $UV_PYTHON --offline --no-deps --no-build-isolation $UV_SOURCE" "$AGENT_TOOL_LOG" >/dev/null
test "$(grep -c '^uv pip' "$AGENT_TOOL_LOG")" = 2
grep -Fx "python=$UV_PYTHON" "$UV_HOME/agent/runtime" >/dev/null

# Without uv, python3 creates the environment and its pip installs.
PYTHON_HOME="$(install_home with-python)"
: > "$AGENT_TOOL_LOG"
expect_install 0 "$PYTHON_HOME" "$INSTALL_PYTHON_TOOLS" install 0.1.0
grep -Fx "python3 -m venv --clear $PYTHON_HOME/agent/core/0.1.0" "$AGENT_TOOL_LOG" >/dev/null
grep -Fx "pip -m pip install $INSTALL_ADDRESS" "$AGENT_TOOL_LOG" >/dev/null
grep -F 'its dependencies are not pinned' "$INSTALL_TMP/out" >/dev/null
# With a lock, pip is held to the same rules as uv.
: > "$AGENT_TOOL_LOG"
expect_install 0 "$PYTHON_HOME" "$INSTALL_PYTHON_TOOLS" install 0.1.1
PYTHON_SOURCE="$PYTHON_HOME/agent/source/0.1.1"
grep -Fx "pip -m pip install --require-hashes --only-binary :all: --requirement $PYTHON_SOURCE/requirements.lock" "$AGENT_TOOL_LOG" >/dev/null
grep -Fx "pip -m pip install --no-index --no-deps --no-build-isolation $PYTHON_SOURCE" "$AGENT_TOOL_LOG" >/dev/null
test "$(grep -c '^pip ' "$AGENT_TOOL_LOG")" = 2
expect_install 0 "$PYTHON_HOME" "$INSTALL_PYTHON_TOOLS" unlink
test ! -e "$PYTHON_HOME/agent/runtime"

# With the host's own uv, or a python3 of 3.11 or newer, the stand-in core and
# its pinned dependency are really installed, still without the network.
# host_install STATUS HOME VERSION: run `agent install VERSION` with the host's tools.
host_install() {
  if UV_OFFLINE=1 PIP_NO_INDEX=1 ELISAPKG_HOME="$2" ELISA_AGENT_INDEX="$INSTALL_INDEX" \
      "$BIN" agent install "$3" >"$INSTALL_TMP/out" 2>&1; then
    actual=0
  else
    actual=$?
  fi
  if [[ "$actual" != "$1" ]]; then
    echo "agent install $3 with the host's tools exited $actual, expected $1:" >&2
    cat "$INSTALL_TMP/out" >&2
    exit 1
  fi
}
if [[ ${#INSTALL_HOST_PYTHON[@]} -gt 0 ]]; then
  REAL_HOME="$(install_home with-host-tools)"
  host_install 0 "$REAL_HOME" 0.1.1
  test "$("$REAL_HOME/agent/core/0.1.1/bin/python" -P -c 'import agent_fixture_dependency; print(agent_fixture_dependency.VALUE)')" = pinned
  if ELISAPKG_HOME="$REAL_HOME" "$BIN" agent spawn demo -- host >"$INSTALL_TMP/out" 2>&1; then
    actual=0
  else
    actual=$?
  fi
  test "$actual" = 9
  test "$(tr '\n' ' ' < "$INSTALL_TMP/out")" = 'spawn demo -- host '

  # The same dependency with other bytes no longer matches the hash in the
  # lock: the installation fails and records no runtime. uv runs without its
  # cache here, because the cache still holds the bytes that match and uv
  # would rightly install those instead of reading the altered file.
  write_dependency_wheel 'VALUE = "altered"'
  ALTERED_HOME="$(install_home with-altered-dependency)"
  UV_NO_CACHE=1 host_install 4 "$ALTERED_HOME" 0.1.4
  grep -F 'a download that differs from its hash is refused' "$INSTALL_TMP/out" >/dev/null
  test ! -e "$ALTERED_HOME/agent/runtime"
fi
