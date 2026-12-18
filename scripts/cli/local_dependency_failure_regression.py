#!/usr/bin/env python3
"""Resolution names the local package that stopped it, and why."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BIN = os.environ.get('ELISAPKG_BIN', str(ROOT / 'build' / 'elisapkg'))
WINDOWS = os.name == 'nt' or sys.platform in ('msys', 'cygwin')
LINKS = 'links are not followed'


def elisapkg(directory, *arguments):
    return subprocess.run([BIN, *arguments], cwd=directory, capture_output=True, text=True, timeout=120, check=False)


def expect_failure(app, *expected):
    """`resolve` fails, says each expected text and leaves no lock behind."""
    lock = app / 'elisapkg.lock'
    lock.unlink(missing_ok=True)
    result = elisapkg(app, 'resolve')
    assert result.returncode == 3 and not lock.exists(), result
    assert result.stderr.startswith('error: ') and result.stderr.count('error: ') == 1, result
    for text in expected:
        assert text in result.stderr, (text, result)


def depend(package, **paths):
    """Give `package` exactly these local dependencies."""
    manifest = json.loads((package / 'elisapkg.json').read_text())
    manifest['dependencies'] = {name: {'path': path} for name, path in paths.items()}
    # Both dependency sections are optional; `new` writes them.
    manifest.pop('dev-dependencies', None)
    (package / 'elisapkg.json').write_text(json.dumps(manifest, indent=2) + '\n')


def check_folders(app, util, deep):
    away = util.parent / 'away'
    deep.rename(away)
    expect_failure(app, '`deep` was not found at ../deep', 'correct its `path` in ../util/elisapkg.json')
    away.rename(deep)
    util.rename(away)
    expect_failure(app, '`util` was not found at ../util', 'correct its `path` in elisapkg.json')
    away.rename(util)


def check_manifests(app, util):
    manifest = util / 'elisapkg.json'
    good = manifest.read_text()
    manifest.unlink()
    expect_failure(app, 'the folder of `util`, ../util, has no elisapkg.json')
    manifest.write_text('{')
    expect_failure(app, '../util/elisapkg.json is not a valid manifest: it is not valid JSON')
    manifest.write_text(good.replace('"util"', '"other"', 1))
    expect_failure(app, 'the package in ../util is named `other`, not `util`\n\n  if it was renamed, run `elisapkg remove util` and `elisapkg add --path ../util` where it is\n  declared, and call its module by the new name')
    content = json.loads(good)
    library = next(target for target in content['targets'] if target['kind'] == 'lib')
    content['targets'].append({**library, 'name': 'second'})
    manifest.write_text(json.dumps(content))
    expect_failure(app, 'the package in ../util has several libraries', 'keep one target')
    content['targets'] = [{**library, 'kind': 'bin'}]
    manifest.write_text(json.dumps(content))
    expect_failure(app, 'the package in ../util has no library', '"kind": "lib"')
    manifest.write_text(good)
    entry = util / 'src' / 'lib.elisa'
    source = entry.read_text()
    entry.unlink()
    expect_failure(app, '../util/elisapkg.json is not a valid manifest', '`src/lib.elisa`')
    entry.write_text(source)


def check_files(app, util):
    """A refused file is named. Windows has neither modes nor plain links."""
    if WINDOWS:
        return
    for package, shown in ((util, '../util/link'), (app, 'link')):
        link = package / 'link'
        link.symlink_to('/etc/hosts')
        expect_failure(app, f'error: {shown} cannot be used', LINKS)
        link.unlink()
    if os.geteuid() != 0:
        secret = util / 'src' / 'secret.elisa'
        secret.write_text('')
        secret.chmod(0)
        expect_failure(app, 'error: ../util/src/secret.elisa cannot be used', LINKS)
        secret.unlink()
    # A credential file is never build input, so it stops nothing.
    ignored = util / '.env'
    ignored.symlink_to('/etc/hosts')
    assert elisapkg(app, 'resolve').returncode == 0
    ignored.unlink()


def check_sections(app, util):
    """Either dependency section can be missing from any manifest."""
    manifest = app / 'elisapkg.json'
    before = manifest.read_text()
    content = json.loads(before)
    content['dev-dependencies'] = content.pop('dependencies')
    manifest.write_text(json.dumps(content))
    away = util.parent / 'away'
    util.rename(away)
    expect_failure(app, '`util` was not found at ../util')
    away.rename(util)
    del content['dev-dependencies']
    manifest.write_text(json.dumps(content))
    if not WINDOWS:
        link = app / 'link'
        link.symlink_to('/etc/hosts')
        expect_failure(app, 'error: link cannot be used')
        link.unlink()
    manifest.write_text(before)


def check_graphs(app, util, deep):
    depend(deep, util='../util')
    expect_failure(app, 'these packages depend on each other in a circle: util, deep')
    depend(deep, app='../app')
    expect_failure(app, 'these packages depend on each other in a circle: app, util, deep')
    depend(deep)
    copy = app.parent / 'copy'
    shutil.copytree(deep, copy)
    depend(app, util='../util', deep='../copy')
    expect_failure(app, 'two packages are named `deep`: one in ../copy and one in ../deep')
    depend(app, util='../util')
    shutil.rmtree(copy)


def main():
    with tempfile.TemporaryDirectory(prefix='local-failure-') as directory:
        work = Path(os.path.realpath(directory))
        app, util, deep = work / 'app', work / 'util', work / 'deep'
        for arguments in (('app',), ('util', '--lib'), ('deep', '--lib')):
            assert elisapkg(work, 'new', *arguments).returncode == 0
        depend(util, deep='../deep')
        depend(app, util='../util')
        assert elisapkg(app, 'resolve').returncode == 0
        check_folders(app, util, deep)
        check_manifests(app, util)
        check_files(app, util)
        check_sections(app, util)
        check_graphs(app, util, deep)
        # Naming a dependency twice removes it once.
        assert elisapkg(app, 'remove', 'util', 'util').returncode == 0
        assert json.loads((app / 'elisapkg.json').read_text())['dependencies'] == {}
        depend(app, util='../util')
        # With every problem undone, the same project resolves again.
        assert elisapkg(app, 'resolve').returncode == 0
    print('local dependency failure regression passed')


if __name__ == '__main__':
    main()
