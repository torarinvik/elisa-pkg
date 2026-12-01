#!/usr/bin/env python3
"""Give a test directory a group that other users share.

elisapkg accepts a group-writable directory when its group is the owner's own
user-private group (as under a umask of 0002), so a test that needs group write
to be a real risk must use some other group. Run as a script, it moves each
path to such a group and makes it group-writable, or world-writable when the
user can use no shared group.
"""

from __future__ import annotations

import grp
import os
from pathlib import Path
import pwd
import sys


def is_private_group(group_id: int, user_id: int) -> bool:
    """True for the user's own user-private group: same name, primary, no members."""
    try:
        user = pwd.getpwuid(user_id)
        group = grp.getgrgid(group_id)
    except KeyError:
        return False
    return group_id == user.pw_gid and group.gr_name == user.pw_name and not group.gr_mem


def shared_group_id(user_id: int) -> int | None:
    """A group the caller may assign that is not `user_id`'s private group."""
    candidates = [entry.gr_gid for entry in grp.getgrall()] if os.geteuid() == 0 else os.getgroups()
    return next((group_id for group_id in candidates if not is_private_group(group_id, user_id)), None)


def moved_to_shared_group(path: Path) -> bool:
    """Leave `path` in a group other users share; False when none is available."""
    owner = path.stat().st_uid
    if not is_private_group(path.stat().st_gid, owner):
        return True
    group_id = shared_group_id(owner)
    if group_id is None:
        return False
    try:
        os.chown(path, -1, group_id)
    except OSError:
        return False
    return True


def make_shared_writable(path: Path) -> None:
    """Group-writable in a shared group, or world-writable when there is none."""
    path.chmod(0o770 if moved_to_shared_group(path) else 0o777)


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        make_shared_writable(Path(argument))
