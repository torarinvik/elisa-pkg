#!/usr/bin/env python3
"""Check `--package NAME` (`-p`) and that new packages join their workspace.

`-p` runs a command on one package of a workspace, from anywhere inside it, as
if it were chosen with --manifest-path. Without it, `run` in the workspace's own
directory uses the one member that has a program. `new` and `init` inside a workspace list
the package in elisapkg-workspace.json and keep the rest of the file as it is.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'
FILE = 'elisapkg-workspace.json'


def elisapkg(directory: Path, *arguments: object, status: int = 0) -> subprocess.CompletedProcess[str]:
    result = subprocess.run([str(BIN), *map(str, arguments)], cwd=directory, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == status, (arguments, result)
    return result


def listed(workspace: Path) -> list[str]:
    return json.loads((workspace / FILE).read_text())['members']


def check_new_members(workspace: Path) -> None:
    (workspace / FILE).write_text('{"schema-version": 1, "members": []}\n')
    created = elisapkg(workspace, 'new', 'app')
    assert 'added `app` to the workspace in ' in created.stdout, created
    elisapkg(workspace / 'app', 'new', '../util', '--lib')
    assert (workspace / FILE).read_text() == '{"schema-version": 1, "members": ["app", "util"]}\n'
    # One member on each line stays one member on each line.
    (workspace / FILE).write_text('{\n\t"members": [\n\t\t"app",\n\t\t"util"\n\t],\n\t"schema-version": 1\n}')
    (workspace / 'tools/lint').mkdir(parents=True)
    elisapkg(workspace / 'tools/lint', 'init')
    assert (workspace / FILE).read_text() == '{\n\t"members": [\n\t\t"app",\n\t\t"util",\n\t\t"tools/lint"\n\t],\n\t"schema-version": 1\n}'
    # A member whose package is created later is not listed twice.
    (workspace / FILE).write_text('{"schema-version": 1, "members": ["app", "util", "tools/lint", "later"]}')
    assert 'workspace' not in elisapkg(workspace, 'new', 'later').stdout
    assert listed(workspace) == ['app', 'util', 'tools/lint', 'later']
    # The package is created even when the list cannot be changed.
    # The note says what is wrong with the workspace file.
    for content, problem in (('{"schema-version": 2, "members": ["app"]}', '`schema-version` must be 1'), ('{"schema-version": 1}', 'it has no `members` list'),
                             ('text', 'it is not valid JSON'), ('{"schema-version": 1, "members": ["app", 1]}', '`members` holds something other than a plain path')):
        (workspace / FILE).write_text(content)
        name = f'extra-{len(list(workspace.iterdir()))}'
        refused = elisapkg(workspace, 'new', name)
        assert f'note: `{name}` could not be added to the workspace: {problem}' in refused.stderr and (workspace / name / 'elisapkg.json').exists(), refused
        assert 'fix it, then list it under "members"' in refused.stderr, refused
        assert (workspace / FILE).read_text() == content
    # In a folder that other users can change, the message names the folder.
    workspace.chmod(0o777)
    for command in ('new', 'init'):
        refused = elisapkg(workspace, command, 'exposed', status=2).stderr
        assert 'other users can change the folder\n' in refused and 'already exists' not in refused, refused
        assert f"chmod go-w '{os.path.realpath(workspace)}'" in refused and not (workspace / 'exposed').exists(), refused
    workspace.chmod(0o755)
    assert 'workspace' not in elisapkg(workspace.parent, 'new', 'alone').stdout


def check_selection(workspace: Path) -> None:
    (workspace / FILE).write_text('{"schema-version": 1, "members": ["app", "util", "tools/lint"]}\n')
    for directory in (workspace, workspace / 'util/src', workspace / 'tools'):
        for option in (['-p', 'lint'], ['--package', 'lint'], ['--package=lint']):
            found = json.loads(elisapkg(directory, 'metadata', *option).stdout)
            assert found['package']['name'] == 'lint' and found['root'] == os.path.realpath(workspace / 'tools/lint'), found
    # In the workspace's own directory, `metadata` describes every member,
    # and writes nothing when one of them cannot be read.
    whole = json.loads(elisapkg(workspace, 'metadata').stdout)['workspace']
    assert [member['package']['name'] for member in whole['members']] == ['app', 'util', 'lint'], whole
    manifest = workspace / 'util/elisapkg.json'
    kept = manifest.read_text()
    manifest.write_text('{')
    broken = elisapkg(workspace, 'metadata', status=2)
    assert broken.stdout == '' and 'workspace member `util` has no valid elisapkg.json' in broken.stderr, broken
    manifest.write_text(kept)
    # A path belongs to the directory it is typed in, not to the package.
    elisapkg(workspace / 'tools', 'add', '-p', 'app', '--path', '../util')
    assert json.loads((workspace / 'app/elisapkg.json').read_text())['dependencies'] == {'util': {'path': '../util'}}
    elisapkg(workspace, 'remove', 'util', '-p', 'app')
    ran = elisapkg(workspace, 'run', '-p', 'app', '--', '-p', 'nothing')
    assert ran.stdout == 'Hello, world!\n', ran
    for arguments, text in (
            (['build', '-p', 'nope'], 'the workspace has no package named `nope`\n\n  its packages: app, util, lint\n'),
            (['build', '-p'], '--package takes the name of a package'),
            (['build', '-p', '--release'], '--package takes the name of a package'),
            (['build', '-p', 'app', '-p', 'util'], '--package takes one package'),
            (['build', '-p', 'app', '--workspace'], 'give only one of the two'),
            (['build', '-p', 'app', '--manifest-path', 'app'], '--package and --manifest-path cannot be given together'),
            (['update', '-p', 'app'], '`update NAME` updates one dependency'),
            (['new', '-p', 'x'], 'unexpected argument `--package`')):
        refused = elisapkg(workspace, *arguments, status=2)
        assert text in refused.stderr, (arguments, refused)
    # A package that cannot be read is named by its directory.
    (workspace / 'util/elisapkg.json').write_text('{}')
    damaged = elisapkg(workspace, 'build', '-p', 'util', status=2)
    assert 'its packages: app, util (no usable elisapkg.json), lint' in damaged.stderr, damaged
    # A link could lead out of the workspace.
    (workspace / 'link').symlink_to(workspace / 'app')
    (workspace / FILE).write_text('{"schema-version": 1, "members": ["link"]}\n')
    assert 'link (no usable elisapkg.json)' in elisapkg(workspace, 'build', '-p', 'app', status=2).stderr
    assert 'there is no elisapkg-workspace.json' in elisapkg(workspace.parent, 'build', '-p', 'app', status=2).stderr


def check_sole_program(workspace: Path) -> None:
    # In the workspace's own directory, `run` uses the one member with a
    # program, or the one whose program --bin names, as `cargo run` does.
    (workspace / FILE).write_text('{"schema-version": 1, "members": []}\n')
    elisapkg(workspace, 'new', 'shapes', '--lib')
    assert 'has a bin target to run' in elisapkg(workspace, 'run', status=2).stderr
    elisapkg(workspace, 'new', 'app')
    (workspace / 'app/src/main.elisa').write_text('def main() -> i64:\n    7\n')
    for arguments in (['run'], ['run', '--release', '--', 'x'], ['run', '--bin', 'app']):
        # The program's status passes through, and is named, as Cargo does.
        assert 'error: the program exited with status 7\n' in elisapkg(workspace, *arguments, status=7).stderr
    elisapkg(workspace, 'new', 'tool')
    several = elisapkg(workspace, 'run', status=2)
    assert 'several packages of this workspace have a program: app, tool' in several.stderr, several
    assert 'Hello, world!' in elisapkg(workspace, 'run', '--bin', 'tool').stdout
    assert 'bin target named `nope`' in elisapkg(workspace, 'run', '--bin', 'nope', status=2).stderr


def main() -> int:
    (ROOT / 'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='workspace-members-', dir=ROOT / 'build') as directory:
        workspace = Path(directory) / 'group'
        workspace.mkdir()
        check_new_members(workspace)
        check_selection(workspace)
        shutil.rmtree(workspace)
        workspace.mkdir()
        check_sole_program(workspace)
    print('workspace members regression passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
