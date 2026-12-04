#!/usr/bin/env python3
"""Stand in for Elisa-core's Stage0 timeout script under a rebuild supervisor.

Elisa-core's `make build` runs `python3 $(ELISA_STAGE0_TIMEOUT_SCRIPT) 5
--grace-seconds 0 -- COMMAND ...`. CI passes this script as that hook so the
Stage0 build runs under `compiler_rebuild_timeout.py`'s limit instead of the
fixed five seconds. The command runs as a child in the supervisor's process
group, so it is killed with it at the supervisor's deadline.

A cold Stage0 build asks its parent for a longer limit by sending it
SIGUSR1. Elisa-core's own timeout script grants that; here the supervisor's
limit already governs, so this script receives the request and lets it
pass. It stays the command's parent for that reason: a command that
replaced it would send the signal to `make`, which would stop the build.

Outside that supervisor this script would run the build with no limit at all,
so it refuses to run unless ELISA_REBUILD_SUPERVISOR is set.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys


def main() -> int:
    arguments = sys.argv[1:]
    if os.environ.get("ELISA_REBUILD_SUPERVISOR") != "1":
        print("error: stage0_rebuild_hook.py only runs under compiler_rebuild_timeout.py", file=sys.stderr)
        return 2
    if "--" not in arguments or arguments.index("--") + 1 >= len(arguments):
        print("usage: stage0_rebuild_hook.py SECONDS [OPTION ...] -- COMMAND [ARG ...]", file=sys.stderr)
        return 2
    command = arguments[arguments.index("--") + 1:]
    # A handler, unlike ignoring the signal, is not inherited by the command.
    signal.signal(signal.SIGUSR1, lambda number, frame: None)
    try:
        status = subprocess.call(command)
    except OSError as error:
        print(f"error: unable to start Stage0 build: {error}", file=sys.stderr)
        return 127
    # A command a signal ended reports it as the shell does.
    return 128 - status if status < 0 else status


if __name__ == "__main__":
    raise SystemExit(main())
