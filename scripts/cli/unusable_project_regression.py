#!/usr/bin/env python3
"""A project elisapkg cannot read or write is explained and left as it was."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BIN = os.environ.get('ELISAPKG_BIN', str(ROOT / 'build' / 'elisapkg'))
WINDOWS = os.name == 'nt' or sys.platform in ('msys', 'cygwin')


def elisapkg(directory, *arguments):
    return subprocess.run([BIN, *arguments], cwd=directory, capture_output=True, text=True, timeout=300, check=False)


def expect_failure(directory, arguments, status, *expected):
    """The command fails with `status` and one error that says `expected`."""
    result = elisapkg(directory, *arguments)
    assert result.returncode == status, (arguments, result)
    assert result.stderr.startswith('error: ') and result.stderr.count('error: ') == 1, (arguments, result)
    for text in expected:
        assert text in result.stderr, (text, arguments, result)


def check_unusable_lock(app):
    """A damaged lock is refused, because replacing it would lose its versions."""
    lock = app / 'elisapkg.lock'
    good = lock.read_text()
    unreadable = 'is not a lockfile this version of elisapkg can read'
    conflicts = 'holds unresolved merge conflicts'
    newer = good.replace('"lock-version": 2', '"lock-version": 99')
    assert newer != good
    conflicted = '<<<<<<< HEAD\n' + good
    for damaged, problem, advice in (('garbage\n', unreadable, 'or delete it'), (good[:60], unreadable, 'or delete it'),
                                     (newer, unreadable, 'or delete it'), (conflicted, conflicts, 'run `elisapkg update`')):
        lock.write_text(damaged)
        commands = (['build'], ['tree'], ['resolve'], ['resolve', '--locked'], ['resolve', '--offline'], ['update', 'util'], ['remove', 'util'], ['fetch'])
        for command in commands + ((['update'],) if damaged != conflicted else ()):
            expect_failure(app, command, 3, 'error: elisapkg.lock ' + problem, advice)
            assert lock.read_text() == damaged, command
    assert '"util"' in (app / 'elisapkg.json').read_text()
    # `update` selects every version again, so it replaces a conflicted lock.
    lock.write_text(conflicted)
    updated = elisapkg(app, 'update')
    assert updated.returncode == 0 and 'holds unresolved merge conflicts; selecting every version again' in updated.stderr, updated
    assert lock.read_text() == good
    lock.unlink()
    assert elisapkg(app, 'resolve').returncode == 0 and lock.read_text() == good


def check_unreadable_manifest(app):
    """An unreadable manifest is not missing, and no project above is used."""
    inner = app / 'inner'
    assert elisapkg(app, 'new', 'inner').returncode == 0
    manifest = inner / 'elisapkg.json'
    manifest.chmod(0)
    for directory in (inner, inner / 'src'):
        for command in (['build'], ['tree'], ['metadata'], ['add', '--path', str(app.parent / 'util')]):
            expect_failure(directory, command, 2, 'elisapkg.json cannot be read')
    manifest.chmod(0o644)


def check_unwritable_project(app):
    """Nothing fails silently, and the files to change stay as they were."""
    state = app / '.elisapkg'
    names = ('elisapkg.json', 'elisapkg.lock')
    before = [(app / name).read_bytes() for name in names]
    edits = (['remove', 'util'], ['update'], ['resolve'])
    # A lock that is up to date needs no writing.
    try:
        app.chmod(0o555)
        assert elisapkg(app, 'resolve').returncode == 0 and elisapkg(app, 'tree').returncode == 0
    finally:
        app.chmod(0o755)
    # Change the dependency, so that every command has something to write.
    with (app.parent / 'util/src/lib.elisa').open('a') as library:
        library.write('# changed\n')
    try:
        app.chmod(0o555)
        expect_failure(app, edits[0], 4, 'could not write elisapkg.json; check that the project directory is writable')
        for command in edits[1:]:
            expect_failure(app, command, 3, 'could not write elisapkg.lock; check that the project directory is writable')
        app.chmod(0o755)
        state.chmod(0o555)
        for command in edits:
            expect_failure(app, command, 5, 'could not write in .elisapkg')
        state.chmod(0)
        for command in edits:
            expect_failure(app, command, 5, "cannot read the project's state in .elisapkg")
        state.chmod(0o755)
        state.rename(app.parent / 'state')
        app.chmod(0o555)
        for command in edits:
            expect_failure(app, command, 5, 'could not create .elisapkg')
    finally:
        app.chmod(0o755)
        if state.exists():
            state.chmod(0o755)
    assert [(app / name).read_bytes() for name in names] == before
    assert elisapkg(app, 'remove', 'util').returncode == 0


def check_shared_folder(work):
    """A folder that others can change is named, with the command to fix it."""
    assert elisapkg(work, 'new', 'shared/app').returncode == 0
    app = work / 'shared/app'
    assert elisapkg(app, 'resolve').returncode == 0
    for folder, status in ((app / 'src', 2), (app, 5), (app.parent, 3)):
        folder.chmod(0o777)
        try:
            expect_failure(app, ['tree'], status, f'other users can change the folder\n  {folder}\n', f"chmod go-w '{folder}'\n")
        finally:
            folder.chmod(0o755)
        assert elisapkg(app, 'tree').returncode == 0, folder


def check_unusable_lock_file(work):
    """A lock file nobody holds is not blamed on another command."""
    assert elisapkg(work, 'new', 'locked').returncode == 0
    app = work / 'locked'
    assert elisapkg(app, 'resolve').returncode == 0
    lock_file = app / '.elisapkg/transaction.flock'
    lock_file.chmod(0o666)
    try:
        result = elisapkg(app, 'add', '--path', '../util')
        assert result.returncode != 0 and "could not open the project's lock file" in result.stderr, result
        assert 'another elisapkg command' not in result.stderr, result
    finally:
        lock_file.chmod(0o600)
    assert elisapkg(app, 'add', '--path', '../util').returncode == 0


def check_failed_test(library):
    """A failed test says what it returned, or that it did not build, once."""
    (library / 'tests/main.elisa').write_text('def main() -> i64:\n    3\n')
    result = elisapkg(library, 'test')
    assert result.returncode == 3 and 'test tests ... FAILED (exit status 3)\n' in result.stdout, result
    assert result.stderr.count('error:') == 1 and 'error: test target tests failed\n' in result.stderr, result
    (library / 'tests/main.elisa').write_text('def main() -> i64:\n    missing_name\n')
    result = elisapkg(library, 'test')
    assert result.returncode == 6 and 'test tests ... FAILED (did not build)\n' in result.stdout, result


with tempfile.TemporaryDirectory(prefix='unusable-', dir=ROOT / 'build') as directory:
    work = Path(directory)
    for arguments in (['new', 'util', '--lib'], ['new', 'app']):
        assert elisapkg(work, *arguments).returncode == 0
    app = work / 'app'
    assert elisapkg(app, 'add', '--path', '../util').returncode == 0
    check_unusable_lock(app)
    # Permissions do not stop the superuser, and Windows has none of this kind.
    if not WINDOWS and os.geteuid() != 0:
        check_unreadable_manifest(app)
        check_unwritable_project(app)
        check_unusable_lock_file(work)
        check_shared_folder(work.resolve())
    check_failed_test(work / 'util')
print('unusable project regression passed')
