# Sourced by scripts/test.sh after the shared smoke setup.

# `agent install` reads a core release record from the agent package index,
# builds a Python environment in agent/core/VERSION of the elisapkg home and
# records it as the runtime. Everything here is offline: the index and the
# core are local git repositories, and uv and python3 are stand-ins that log
# their command lines. A last part runs the real tools when the host has them.
INSTALL_TMP="$TEST_TMP/agent-install"
mkdir -p "$INSTALL_TMP"
export AGENT_TOOL_LOG="$INSTALL_TMP/tools.log"

quiet_git() {
  git -c user.name=test -c user.email=test@example.invalid -c commit.gpgsign=false "$@" >/dev/null
}

# The stand-in core, a copy of the fixture as a git repository.
INSTALL_CORE="$INSTALL_TMP/core repository"
cp -R "$ROOT/scripts/fixtures/agent_core" "$INSTALL_CORE"
quiet_git -C "$INSTALL_CORE" init --quiet --initial-branch main
quiet_git -C "$INSTALL_CORE" add .
quiet_git -C "$INSTALL_CORE" commit --quiet -m "Stand-in core"
INSTALL_COMMIT="$(git -C "$INSTALL_CORE" rev-parse HEAD)"

# The index: two valid releases and one whose commit is not a full digest.
INSTALL_INDEX="$INSTALL_TMP/index"
mkdir -p "$INSTALL_INDEX/core"
write_core_record() {
  printf '{"elisa-agent-core": 1, "version": "%s",\n "code": {"git": "%s", "commit": "%s", "license": "0BSD"},\n "requires": {"python": ">=3.11"}}\n' \
    "$1" "$INSTALL_CORE" "$2" > "$INSTALL_INDEX/core/$1.json"
}
write_core_record 0.1.0 "$INSTALL_COMMIT"
write_core_record 0.2 "$INSTALL_COMMIT"
write_core_record 0.0.9 abc123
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

# Without uv, python3 creates the environment and its pip installs.
PYTHON_HOME="$(install_home with-python)"
: > "$AGENT_TOOL_LOG"
expect_install 0 "$PYTHON_HOME" "$INSTALL_PYTHON_TOOLS" install 0.1.0
grep -Fx "python3 -m venv --clear $PYTHON_HOME/agent/core/0.1.0" "$AGENT_TOOL_LOG" >/dev/null
grep -Fx "pip -m pip install $INSTALL_ADDRESS" "$AGENT_TOOL_LOG" >/dev/null
expect_install 0 "$PYTHON_HOME" "$INSTALL_PYTHON_TOOLS" unlink
test ! -e "$PYTHON_HOME/agent/runtime"

# With the host's own uv, or a python3 of 3.11 or newer, the stand-in core is
# really built and installed, still without the network.
if command -v uv >/dev/null 2>&1 ||
    python3 -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  REAL_HOME="$(install_home with-host-tools)"
  if UV_OFFLINE=1 PIP_NO_INDEX=1 ELISAPKG_HOME="$REAL_HOME" ELISA_AGENT_INDEX="$INSTALL_INDEX" \
      "$BIN" agent install 0.1.0 >"$INSTALL_TMP/out" 2>&1; then
    actual=0
  else
    actual=$?
  fi
  if [[ "$actual" != 0 ]]; then
    echo "agent install with the host's tools exited $actual:" >&2
    cat "$INSTALL_TMP/out" >&2
    exit 1
  fi
  if ELISAPKG_HOME="$REAL_HOME" "$BIN" agent spawn demo -- host >"$INSTALL_TMP/out" 2>&1; then
    actual=0
  else
    actual=$?
  fi
  test "$actual" = 9
  test "$(tr '\n' ' ' < "$INSTALL_TMP/out")" = 'spawn demo -- host '
fi
