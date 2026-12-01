"""Choose the Stage0 commit that seeds a compiler when the caller names none.

Build records name it. Elisa-core's Stage0 record holds `source_revision`, and
a Stage1 record from Elisa-compiler 51e872676 or later copies the record of
the Stage0 that seeded it as `stage0_source_revision`. Both are
{"commit": ..., "matches_sources": ...}. A commit whose sources did not match
the build names no exact Stage0, so it is never used.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

FULL_REVISION = re.compile(r"[0-9a-f]{40}")
STAGE1_RECORD = Path("bin") / "elisac-stage1.provenance.json"


def default_revision(source: str, compiler_revision: str, record: Path | None,
                     earlier_snapshot: Path) -> tuple[str, str]:
    """Return the Stage0 commit for `compiler_revision` and where it came from.

    1. The Stage1 record `record`, a file or a compiler snapshot directory. It
       must describe `compiler_revision`.
    2. The record of the snapshot an earlier bootstrap left at
       `earlier_snapshot`, when it describes `compiler_revision`.
    3. The commit at the tip of the Stage0 repository `source`: a fresh
       compiler is seeded with the newest Stage0.
    """
    if record is not None:
        path = record / STAGE1_RECORD if record.is_dir() else record
        return recorded_commit(path, compiler_revision, required=True), f"recorded in {path}"
    earlier = earlier_snapshot / STAGE1_RECORD
    commit = recorded_commit(earlier, compiler_revision, required=False) if earlier.is_file() else None
    if commit is not None:
        return commit, f"recorded in {earlier}"
    return tip_commit(source), f"the tip of {source}"


def recorded_commit(path: Path, compiler_revision: str, required: bool) -> str | None:
    """The Stage0 commit in the Stage1 record at `path`, or None when it describes another compiler.

    With `required`, a record of another compiler or without a Stage0 commit
    is an error instead.
    """
    record = load_record(path)
    if record.get("source_revision") != compiler_revision:
        if required:
            raise ValueError(f"{path} describes compiler {record.get('source_revision')}, "
                             f"not {compiler_revision}")
        return None
    revision = record.get("stage0_source_revision")
    if not isinstance(revision, dict) or not FULL_REVISION.fullmatch(str(revision.get("commit", ""))):
        if required:
            raise ValueError(f"{path} names no Stage0 commit; pass --stage0-revision")
        return None
    return matching_commit(revision, path)


def require_built_from(stage0: Path, revision: str) -> None:
    """Refuse a Stage0 whose record names another commit or sources that differ from it.

    Records from Elisa-core before 7c1c2223 name no commit and are not checked.
    """
    path = Path(f"{stage0}.provenance.json")
    recorded = load_record(path).get("source_revision")
    if recorded is not None and matching_commit(recorded, path) != revision:
        raise ValueError(f"{path} records Stage0 {recorded.get('commit')}, not {revision}")


def matching_commit(revision: object, path: Path) -> str:
    if not isinstance(revision, dict) or revision.get("matches_sources") is not True:
        raise ValueError(f"{path}: the Stage0 sources did not match the recorded commit "
                         f"{revision.get('commit') if isinstance(revision, dict) else revision}; "
                         f"pass --stage0-revision")
    return str(revision.get("commit"))


def load_record(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read the build record {path}: {error}") from error
    if not isinstance(record, dict):
        raise ValueError(f"{path} is not a build record")
    return record


def tip_commit(source: str) -> str:
    """The commit that HEAD names in the git repository `source`, a path or URL."""
    listing = subprocess.run(["git", "ls-remote", source, "HEAD"], check=True,
                             capture_output=True, text=True).stdout.split()
    if not listing or not FULL_REVISION.fullmatch(listing[0]):
        raise ValueError(f"cannot read the HEAD commit of {source}")
    return listing[0]
