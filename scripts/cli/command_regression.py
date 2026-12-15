#!/usr/bin/env python3
"""Exercise package commands and their exit and output contracts."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], timeout=120, check=True, **kwargs)


with tempfile.TemporaryDirectory(prefix='cli-review-', dir=ROOT / 'build') as directory:
    work = Path(directory)
    run([BIN, 'init', work / 'project', '--name', 'app'], stdout=subprocess.DEVNULL)
    project = work / 'project'
    conflict_init = subprocess.run([BIN, 'init', work / 'conflict', '--lib', '--bin'], capture_output=True, timeout=120, check=False)
    assert conflict_init.returncode == 2, conflict_init
    # An invalid manifest is explained by its first problem.
    broken = work / 'broken'
    run([BIN, 'init', broken, '--name', 'broken'], stdout=subprocess.DEVNULL)
    good_manifest = json.loads((broken / 'elisapkg.json').read_text())
    for change, expected in (
            (lambda m: m['targets'][0].update(entry='src/missing.elisa'),
             'target `broken` has entry `src/missing.elisa`, which does not exist'),
            (lambda m: m['targets'][0].update(kind='binary'), 'target `broken` needs a `kind` of bin, lib or test'),
            (lambda m: m['package'].update(version='1.0'), '`package.version` must be a version such as 0.1.0'),
            (lambda m: m.update(colour='red'), 'it has a key elisapkg does not know'),
            (lambda m: m.update(targets=[]), '`targets` must list at least one target')):
        manifest = json.loads(json.dumps(good_manifest))
        change(manifest)
        (broken / 'elisapkg.json').write_text(json.dumps(manifest))
        result = subprocess.run([BIN, 'check'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode != 0, result
        assert 'error: elisapkg.json is not a valid manifest: ' + expected in result.stderr, (expected, result)
    (broken / 'elisapkg.json').write_text('{"schema-version": 1,')
    result = subprocess.run([BIN, 'check'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
    assert 'is not a valid manifest: it is not valid JSON' in result.stderr, result
    # Adding a dependency exactly as declared changes nothing and succeeds;
    # a different path still has to be removed first.
    readd = work / 'readd'
    run([BIN, 'init', readd, '--name', 'readd'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', work / 'readd-lib', '--lib', '--name', 'readd-lib'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', work / 'readd-other', '--lib', '--name', 'readd-lib'], stdout=subprocess.DEVNULL)
    run([BIN, 'add', 'readd-lib', '--path', '../readd-lib'], cwd=readd, stdout=subprocess.DEVNULL)
    declared = ((readd / 'elisapkg.json').read_bytes(), (readd / 'elisapkg.lock').read_bytes())
    again = subprocess.run([BIN, 'add', 'readd-lib', '--path', '../readd-lib'], cwd=readd,
                           capture_output=True, text=True, timeout=120, check=False)
    assert again.returncode == 0, again
    assert again.stdout == '`readd-lib` is already a dependency from ../readd-lib; nothing changed\n', again
    assert ((readd / 'elisapkg.json').read_bytes(), (readd / 'elisapkg.lock').read_bytes()) == declared
    moved = subprocess.run([BIN, 'add', 'readd-lib', '--path', '../readd-other'], cwd=readd,
                           capture_output=True, text=True, timeout=120, check=False)
    assert moved.returncode == 3 and 'run `elisapkg remove readd-lib` first' in moved.stderr, moved
    # update says which locked packages changed, or that none did.
    updated = subprocess.run([BIN, 'update'], cwd=readd, capture_output=True, text=True, timeout=120, check=True)
    assert updated.stdout == 'elisapkg.lock is already up to date\n', updated
    library_manifest = work / 'readd-lib' / 'elisapkg.json'
    library_manifest.write_text(library_manifest.read_text().replace('"0.1.0"', '"0.2.0"'))
    updated = subprocess.run([BIN, 'update'], cwd=readd, capture_output=True, text=True, timeout=120, check=True)
    assert updated.stdout == 'updated readd-lib 0.1.0 -> 0.2.0\n', updated
    # tree, why and outdated resolve a missing lock themselves, as build
    # does, but --locked still refuses to write one.
    unlocked = work / 'unlocked'
    run([BIN, 'init', unlocked, '--name', 'unlocked'], stdout=subprocess.DEVNULL)
    for arguments, expected in ((['tree'], 'unlocked 0.1.0\n'), (['outdated'], 'no registry packages are locked\n')):
        result = subprocess.run([BIN, *arguments], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 0 and result.stdout == expected, (arguments, result)
        (unlocked / 'elisapkg.lock').unlink()
    result = subprocess.run([BIN, 'why', 'unlocked', '--locked'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 3 and 'elisapkg.lock does not exist, and --locked' in result.stderr, result
    assert not (unlocked / 'elisapkg.lock').exists()
    # clean says whether there was anything to remove.
    cleaned = subprocess.run([BIN, 'clean'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=True)
    assert cleaned.stdout == 'nothing to clean\n', cleaned
    run([BIN, 'check'], cwd=unlocked, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cleaned = subprocess.run([BIN, 'clean'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=True)
    assert cleaned.stdout == 'removed the build outputs in .elisapkg\n', cleaned
    assert not (unlocked / '.elisapkg/build').exists()
    run([BIN, 'resolve'], cwd=project, stdout=subprocess.DEVNULL)
    check_manifest_json = subprocess.run([BIN, 'check-manifest', '--json'], cwd=project, capture_output=True, text=True, timeout=120, check=True)
    assert json.loads(check_manifest_json.stdout) == {'schema-version': 1, 'valid': True, 'manifest': 'elisapkg.json'}
    resolved_json = subprocess.run([BIN, 'resolve', '--json'], cwd=project, capture_output=True, text=True, timeout=120, check=True)
    assert json.loads(resolved_json.stdout) == {'schema-version': 1, 'resolved': True, 'package': {'name': 'app', 'version': '0.1.0'}}
    tree_json = subprocess.run([BIN, 'tree', '--json'], cwd=project, capture_output=True, text=True, timeout=120, check=True)
    assert json.loads(tree_json.stdout) == {'schema-version': 1, 'packages': [{'name': 'app', 'version': '0.1.0'}]}
    run([BIN, 'fetch', '--offline'], cwd=project, stdout=subprocess.DEVNULL)
    lockfile = project / 'elisapkg.lock'
    local_lock = lockfile.read_bytes()
    lockfile.write_text('{"lock-version":99}\n')
    for command in (['fetch', '--offline'], ['resolve', '--locked'], ['resolve', '--frozen']):
        result = subprocess.run([BIN, *command], cwd=project,
                                capture_output=True, timeout=120, check=False)
        assert result.returncode == 3 and lockfile.read_text() == '{"lock-version":99}\n', (command, result)
        # Each refusal says what is wrong and how to update the lock.
        assert b'error: elisapkg.lock' in result.stderr and b'run `elisapkg resolve`' in result.stderr, (command, result)
    lockfile.unlink()
    for mode in ('--locked', '--frozen'):
        result = subprocess.run([BIN, 'resolve', mode], cwd=project, capture_output=True,
                                text=True, timeout=120, check=False)
        assert result.returncode == 3 and not lockfile.exists(), (mode, result)
        assert f'elisapkg.lock does not exist, and {mode} does not let elisapkg write it' in result.stderr, result
    lockfile.write_bytes(local_lock)
    for command in [['resolve', 'unexpected'], ['check-manifest', 'unexpected']]:
        result = subprocess.run([BIN, *command], cwd=project, capture_output=True, timeout=120, check=False)
        assert result.returncode == 2, (command, result)
    result = subprocess.run([BIN, 'fetch', 'foo', '1.0.0-alpha'], cwd=project, capture_output=True, timeout=120, check=False)
    assert result.returncode == 2, result
    for command in [['resolve', '--list'], ['build', '--dry-run'], ['build', '--version']]:
        result = subprocess.run([BIN, *command], cwd=project, capture_output=True, timeout=120, check=False)
        assert result.returncode == 2, (command, result)
    blocked_project = work / 'blocked'
    run([BIN, 'init', blocked_project, '--name', 'app'], stdout=subprocess.DEVNULL)
    state = blocked_project / '.elisapkg'
    state.mkdir(exist_ok=True)
    guard = state / 'transaction.guard'
    guard.write_bytes(b'not a transaction directory')
    result = subprocess.run([BIN, 'check-manifest', '--unexpected'], cwd=blocked_project,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 2 and guard.read_bytes() == b'not a transaction directory', result
    for command in (
        ['add'],
        ['add', 'foo', '--path', '/absolute'],
        ['add', 'foo', '--version', 'not-a-version', '--registry', 'primary'],
        ['remove', 'INVALID'],
        ['update', 'foo', 'extra'],
    ):
        result = subprocess.run([BIN, *command], cwd=blocked_project,
                                capture_output=True, timeout=120, check=False)
        assert result.returncode == 2, (command, result)
        assert guard.read_bytes() == b'not a transaction directory'
    result = subprocess.run([BIN, 'check-manifest'], cwd=blocked_project,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 5, result
    for arguments, expected in (
        (['foo'], 2),
        (['INVALID', '1.0.0'], 2),
        (['foo', '^1.0.0', '--offline'], 2),
        (['foo', '1.0.0', '--offline'], 3),
        (['foo', '1.0.0', '--locked'], 3),
        ([], 5),
    ):
        result = subprocess.run([BIN, 'fetch', *arguments], cwd=blocked_project,
                                capture_output=True, timeout=120, check=False)
        assert result.returncode == expected, (arguments, result)
    result = subprocess.run([BIN, 'doctor'], cwd=blocked_project,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 0 and b'elisapkg doctor\n' in result.stdout, result
    # Without a home or an install prefix, install, uninstall and
    # install --list say there is nowhere to install, and change nothing.
    homeless = {key: value for key, value in os.environ.items()
                if key not in ('HOME', 'ELISAPKG_HOME', 'ELISAPKG_INSTALL_PREFIX')}
    for arguments in (['install', '--local'], ['uninstall', '--local', 'app'], ['install', '--list']):
        result = subprocess.run([BIN, *arguments], cwd=project, env=homeless, capture_output=True,
                                text=True, timeout=120, check=False)
        assert result.returncode == 2, (arguments, result)
        assert 'error: elisapkg has no usable install directory' in result.stderr, (arguments, result)
    # doctor names the home and says whether installed programs are on PATH.
    with tempfile.TemporaryDirectory(prefix='doctor-home-') as doctor_home:
        doctor_home = os.path.realpath(doctor_home)
        programs = os.path.join(doctor_home, 'bin')
        for search_path, verdict in ((os.environ['PATH'], 'not on PATH'),
                                     (programs + os.pathsep + os.environ['PATH'], 'on PATH')):
            environment = dict(os.environ, ELISAPKG_HOME=doctor_home, PATH=search_path)
            environment.pop('ELISAPKG_INSTALL_PREFIX', None)
            doctor = subprocess.run([BIN, 'doctor'], cwd=work, env=environment, capture_output=True,
                                    text=True, timeout=120, check=True)
            assert f'home: {doctor_home}\n' in doctor.stdout, doctor
            assert f'installed programs: {programs}, {verdict}' in doctor.stdout, doctor
    result = subprocess.run([BIN, 'uninstall', '--local'], cwd=blocked_project,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 2, result
    assert guard.read_bytes() == b'not a transaction directory'
    duplicate_manifest_path = subprocess.run([BIN, 'check-manifest', '--manifest-path', project / 'elisapkg.json', '--manifest-path', project / 'elisapkg.json'], capture_output=True, timeout=120, check=False)
    assert duplicate_manifest_path.returncode == 2, duplicate_manifest_path
    run([BIN, 'init', work / '--quiet', '--name', 'app'], stdout=subprocess.DEVNULL)
    result = subprocess.run([BIN, 'check-manifest', '--manifest-path', '--quiet'], cwd=work,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 2, result
    run([BIN, 'check-manifest', '--manifest-path', './--quiet'], cwd=work, stdout=subprocess.DEVNULL)
    result = subprocess.run([BIN, 'update', 'missing'], cwd=project, capture_output=True, timeout=120, check=False)
    assert result.returncode == 3, result
    result = subprocess.run([BIN, 'test'], cwd=project, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 0 and result.stdout == 'no test targets in elisapkg.json; nothing to run\n', result
    assert '"kind": "test"' in result.stderr, result
    lock = project / 'elisapkg.lock'
    before = lock.stat()
    run([BIN, 'resolve', '--frozen'], cwd=project, stdout=subprocess.DEVNULL)
    after = lock.stat()
    assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)

    for cache_arguments in (['verify', '--quiet'], ['--quiet', 'verify']):
        quiet_cache_verify = subprocess.run(
            [BIN, 'cache', *cache_arguments], cwd=project,
            capture_output=True, text=True, timeout=120, check=False)
        assert quiet_cache_verify.returncode == 0, quiet_cache_verify
        assert quiet_cache_verify.stdout == ''
    quiet_cache_gc = subprocess.run(
        [BIN, 'cache', 'gc', '--dry-run', '--quiet'], cwd=project,
        capture_output=True, text=True, timeout=120, check=False)
    assert quiet_cache_gc.returncode == 0, quiet_cache_gc
    assert quiet_cache_gc.stdout == ''

    fetch_environment = dict(os.environ)
    fetch_environment.pop('ELISAPKG_REGISTRY_DIR', None)
    fetch_environment.pop('ELISAPKG_REGISTRY_TRUST_ROOT', None)
    lockfile = project / 'elisapkg.lock'
    saved_lock = lockfile.read_bytes()
    invalid_registry_lock = '{"lock-version":3,"packages":[]}\n'
    lockfile.write_text(invalid_registry_lock)
    invalid_fetch = subprocess.run(
        [BIN, 'fetch', '--locked'], cwd=project, env=fetch_environment,
        capture_output=True, text=True, timeout=120, check=False)
    assert invalid_fetch.returncode == 3, invalid_fetch
    assert 'elisapkg.lock is invalid or does not match the current project' in invalid_fetch.stderr
    assert lockfile.read_text() == invalid_registry_lock
    lockfile.write_bytes(saved_lock)
    colored_fetch = subprocess.run(
        [BIN, 'fetch', 'foo', '1.0.0', '--color', 'always'], cwd=project,
        env=fetch_environment, capture_output=True, text=True, timeout=120,
        check=False)
    assert colored_fetch.returncode == 3, colored_fetch
    assert 'registry is not configured' in colored_fetch.stderr
    root_manifest = project / 'elisapkg.json'
    original_manifest = root_manifest.read_bytes()
    lockfile = project / 'elisapkg.lock'
    original_lock = lockfile.read_bytes()
    original_lock_inode = lockfile.stat().st_ino
    registry_add = subprocess.run(
        [BIN, 'add', 'foo', '--version', '1.0.0', '--registry', 'primary'], cwd=project,
        env=fetch_environment, capture_output=True, text=True, timeout=120,
        check=False)
    assert registry_add.returncode == 3, registry_add
    assert 'registry is not configured' in registry_add.stderr
    # It says how to go on without a registry.
    assert 'there is no public registry yet' in registry_add.stderr, registry_add.stderr
    assert root_manifest.read_bytes() == original_manifest
    assert lockfile.read_bytes() == original_lock
    assert lockfile.stat().st_ino == original_lock_inode
    assert not (project / '.elisapkg/transaction.state').exists()
    assert not (project / '.elisapkg/transaction.guard').exists()

    library = work / 'library'
    run([BIN, 'init', library, '--lib', '--name', 'app'], stdout=subprocess.DEVNULL)
    install_environment = dict(
        os.environ, ELISAPKG_INSTALL_PREFIX=str(work / 'install-prefix'))
    quiet_library_install = subprocess.run(
        [BIN, 'install', '--local', '--quiet'], cwd=library,
        env=install_environment, capture_output=True, text=True, timeout=120,
        check=False)
    assert quiet_library_install.returncode == 7, quiet_library_install
    assert 'requires a binary target' in quiet_library_install.stderr

    external = work / 'external'
    external.mkdir()
    (external / 'src').mkdir()
    (external / 'src/main.elisa').write_text('def main() -> i64:\n    return 0\n')
    (external / 'elisapkg.json').write_text(
        '{"schema-version":1,"package":{"name":"external","version":"0.1.0"},'
        '"targets":[{"name":"external","kind":"lib","entry":"src/main.elisa"}],'
        '"dependencies":{"nested-util":{"path":"../nested-util"}}}\n')
    nested = work / 'nested-util'
    nested.mkdir()
    (nested / 'src').mkdir()
    (nested / 'src/main.elisa').write_text('def main() -> i64:\n    return 0\n')
    (nested / 'elisapkg.json').write_text(
        '{"schema-version":1,"package":{"name":"nested-util","version":"0.2.0"},'
        '"targets":[{"name":"nested-util","kind":"lib","entry":"src/main.elisa"}],'
        '"dependencies":{}}\n')
    parent = work / 'parent'
    run([BIN, 'init', parent, '--name', 'app'], stdout=subprocess.DEVNULL)
    manifest = parent / 'elisapkg.json'
    manifest.write_text(
        '{"schema-version":1,"package":{"name":"parent","version":"0.1.0"},'
        '"targets":[{"name":"parent","kind":"bin","entry":"src/main.elisa"}],'
        '"dependencies":{"external":{"path":"../external"}}}\n')
    run([BIN, 'resolve'], cwd=parent, stdout=subprocess.DEVNULL)
    assert '"name":"external"' in (parent / 'elisapkg.lock').read_text()
    why_json = subprocess.run([BIN, 'why', 'external', '--json'], cwd=parent, capture_output=True, text=True, timeout=120, check=True)
    assert json.loads(why_json.stdout) == {'schema-version': 1, 'root': 'parent', 'package': 'external',
                                           'path': ['parent', 'external']}
    root_why = subprocess.run([BIN, 'why', 'parent'], cwd=parent, capture_output=True, text=True, timeout=120, check=True)
    assert root_why.stdout == 'parent is the root package of this project\n', root_why
    # A transitive dependency is explained through the package that declares it.
    transitive_why = subprocess.run([BIN, 'why', 'nested-util'], cwd=parent, capture_output=True, text=True, timeout=120, check=True)
    assert transitive_why.stdout == 'parent -> external -> nested-util\n', transitive_why
    missing_why = subprocess.run([BIN, 'why', 'absent'], cwd=parent, capture_output=True, text=True, timeout=120, check=False)
    assert missing_why.returncode == 3 and 'is not a locked dependency' in missing_why.stderr, missing_why

    collision_root = work / 'collision-root'
    collision_dep = work / 'collision-dep'
    run([BIN, 'init', collision_root, '--name', 'app'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', collision_dep, '--name', 'app'], stdout=subprocess.DEVNULL)
    collision_manifest = collision_root / 'elisapkg.json'
    collision_manifest.write_text(
        '{"schema-version":1,"package":{"name":"collision-root","version":"0.1.0"},'
        '"targets":[{"name":"collision-root","kind":"bin","entry":"src/main.elisa"}],'
        '"dependencies":{"collision":{"path":"../collision-dep"}}}\n')
    (collision_dep / 'elisapkg.json').write_text(
        '{"schema-version":1,"package":{"name":"collision-root","version":"0.2.0"},'
        '"targets":[{"name":"collision-root","kind":"lib","entry":"src/main.elisa"}],'
        '"dependencies":{}}\n')
    result = subprocess.run([BIN, 'resolve'], cwd=collision_root, capture_output=True, timeout=120, check=False)
    assert result.returncode == 3, result

    manifest = project / 'elisapkg.json'
    valid = manifest.read_text()
    unsupported_registry = valid.replace('"dependencies": {}', '"dependencies":{"remote":{"registry":"default","version":"^1.0.0"}}')
    overlapping_dev = valid.replace('"dependencies": {}', '"dependencies":{"tools":{"path":"../tools"}}').replace('"dev-dependencies": {}', '"dev-dependencies":{"tools":{"path":"../tools"}}')
    misplaced_identity = valid.replace('"targets":', '"name":"shadow","targets":')
    misplaced_package_field = valid.replace('"version": "0.1.0"', '"version": "0.1.0", "entry":"src/main.elisa"', 1)
    misplaced_target_field = valid.replace('"kind": "bin"', '"kind": "bin", "license":"MIT"', 1)
    missing_target_entry = valid.replace(', "entry": "src/main.elisa"', '', 1)
    missing_target_kind = valid.replace(', "kind": "bin"', '', 1)
    for invalid in [valid.replace('"schema-version": 1,', '"schema-version": 1'), valid + '{}', unsupported_registry, overlapping_dev, misplaced_identity, misplaced_package_field, misplaced_target_field, missing_target_entry, missing_target_kind]:
        manifest.write_text(invalid)
        result = subprocess.run([BIN, 'check-manifest'], cwd=project, capture_output=True, timeout=120, check=False)
        assert result.returncode != 0
    manifest.write_text(valid)
    legacy_only = project / 'manifest.json'
    legacy_only.write_text(valid)
    manifest.unlink()
    result = subprocess.run([BIN, 'check-manifest'], cwd=project, capture_output=True, timeout=120, check=False)
    assert result.returncode == 2, result
    manifest.write_text(valid)
    lockfile = project / 'elisapkg.lock'
    original_lock = lockfile.read_bytes()
    for command in (
        ['add', 'other', '--version', '1.0.0', '--registry', 'primary'],
        ['remove', 'other'],
        ['update'],
    ):
        result = subprocess.run([BIN, *command], cwd=project, capture_output=True,
                                timeout=120, check=False)
        assert result.returncode == 2, (command, result)
        assert manifest.read_text() == valid and legacy_only.read_text() == valid
        assert lockfile.read_bytes() == original_lock
    legacy_only.unlink()
    artifact = project / '.elisapkg/build/app'
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(b'previous working output')
    artifact.chmod(0o755)
    compiler = work / 'empty-compiler'
    compiler.write_text('#!/bin/sh\nexit 0\n')
    compiler.chmod(0o755)
    environment = dict(os.environ, ELISAPKG_COMPILER=str(compiler))
    result = subprocess.run([BIN, 'build'], cwd=project, env=environment,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 6, result
    assert artifact.read_bytes() == b'previous working output'

    # `init` names the package and its target after the directory, or --name.
    named = subprocess.run([BIN, 'init', work / 'hello-world'], capture_output=True, text=True,
                           timeout=120, check=True)
    assert named.stdout == f"created binary package `hello-world` in {work / 'hello-world'}\n", named
    named_manifest = json.loads((work / 'hello-world/elisapkg.json').read_text())
    assert named_manifest['package']['name'] == 'hello-world', named_manifest
    assert named_manifest['targets'] == [{'name': 'hello-world', 'kind': 'bin',
                                          'entry': 'src/main.elisa'}], named_manifest
    # A binary greets through the standard library, and build outputs are
    # kept out of version control.
    greeting = (work / 'hello-world/src/main.elisa').read_text()
    assert greeting.startswith('include "std:elisacore_runtime.elisa"\n'), greeting
    assert 'print("Hello, world!")' in greeting, greeting
    assert (work / 'hello-world/.gitignore').read_text() == '/.elisapkg/\n'
    # Generated state appears only once a command needs it.
    assert not (work / 'hello-world/.elisapkg').exists()
    # `new` creates its directory, like `init`, and refuses one that exists.
    created = subprocess.run([BIN, 'new', work / 'fresh', '--lib'], capture_output=True, text=True,
                             timeout=120, check=True)
    assert created.stdout == f"created library package `fresh` in {work / 'fresh'}\n", created
    assert json.loads((work / 'fresh/elisapkg.json').read_text())['targets'] == [
        {'name': 'fresh', 'kind': 'lib', 'entry': 'src/lib.elisa'}]
    # Like `cargo new`, no license or description is chosen for the user,
    # and `publish --dry-run` warns that they are missing.
    assert 'license' not in (work / 'fresh/elisapkg.json').read_text()
    run([BIN, 'resolve'], cwd=work / 'fresh', stdout=subprocess.DEVNULL)
    preview = subprocess.run([BIN, 'publish', '--dry-run'], cwd=work / 'fresh', capture_output=True,
                             text=True, timeout=300, check=True)
    assert 'warning: manifest has no description, license\n' in preview.stderr, preview
    # A library is a module named after the package, with no `main`.
    assert (work / 'fresh/src/lib.elisa').read_text().startswith('module Fresh:\n    public:\n')
    assert not (work / 'fresh/src/main.elisa').exists()
    run([BIN, 'new', work / 'two-words', '--lib'], stdout=subprocess.DEVNULL)
    assert (work / 'two-words/src/lib.elisa').read_text().startswith('module TwoWords:\n')
    for arguments in (['new'], ['new', work / 'fresh'], ['new', work / 'hello-world']):
        refused = subprocess.run([BIN, *arguments], capture_output=True, text=True, timeout=120, check=False)
        assert refused.returncode == 2 and refused.stderr.startswith('error: '), refused
    assert 'already exists' in refused.stderr and 'elisapkg init PATH' in refused.stderr, refused
    (work / 'here').mkdir()
    (work / 'here/.gitignore').write_text('kept\n')
    run([BIN, 'init', '--lib'], cwd=work / 'here', stdout=subprocess.DEVNULL)
    assert (work / 'here/.gitignore').read_text() == 'kept\n'
    here_manifest = json.loads((work / 'here/elisapkg.json').read_text())
    assert here_manifest['package']['name'] == 'here', here_manifest
    assert here_manifest['targets'][0]['kind'] == 'lib', here_manifest
    run([BIN, 'init', work / 'Mixed_Case', '--name', 'chosen'], stdout=subprocess.DEVNULL)
    assert json.loads((work / 'Mixed_Case/elisapkg.json').read_text())['package']['name'] == 'chosen'
    for arguments in ([work / 'Bad_Name'], [work / 'other', '--name', 'Bad'],
                      [work / 'other', '--name'], [work / 'other', '--name', 'a', '--name', 'b']):
        refused = subprocess.run([BIN, 'init', *arguments], capture_output=True, text=True,
                                 timeout=120, check=False)
        assert refused.returncode == 2 and 'error:' in refused.stderr, (arguments, refused)
    assert not (work / 'Bad_Name').exists() and not (work / 'other').exists()
    # Running init again names the file that is in the way and writes nothing.
    again = subprocess.run([BIN, 'init'], cwd=work / 'here', capture_output=True, text=True,
                           timeout=120, check=False)
    assert again.returncode == 2, again
    assert 'elisapkg.json` already exists; this directory already holds a package' in again.stderr, again
    # As `cargo init` does, init keeps an existing entry file, and a
    # directory with only src/lib.elisa becomes a library.
    (work / 'adopted/src').mkdir(parents=True)
    (work / 'adopted/src/main.elisa').write_text('kept\n')
    adopted = subprocess.run([BIN, 'init', work / 'adopted'], capture_output=True, text=True,
                             timeout=120, check=True)
    assert 'keeping the existing src/main.elisa' in adopted.stdout, adopted
    assert (work / 'adopted/src/main.elisa').read_text() == 'kept\n'
    assert json.loads((work / 'adopted/elisapkg.json').read_text())['targets'][0]['kind'] == 'bin'
    (work / 'shapes/src').mkdir(parents=True)
    (work / 'shapes/src/lib.elisa').write_text('kept\n')
    run([BIN, 'init', work / 'shapes'], stdout=subprocess.DEVNULL)
    assert json.loads((work / 'shapes/elisapkg.json').read_text())['targets'][0]['kind'] == 'lib'
    assert not (work / 'shapes/src/main.elisa').exists()
    # A link at the entry path is never followed or replaced.
    (work / 'linked/src').mkdir(parents=True)
    (work / 'linked/src/main.elisa').symlink_to(work / 'adopted/src/main.elisa')
    linked = subprocess.run([BIN, 'init', work / 'linked'], capture_output=True, text=True,
                            timeout=120, check=False)
    assert linked.returncode == 2 and 'is not a regular file' in linked.stderr, linked
    assert not (work / 'linked/elisapkg.json').exists()

    # `run` keeps standard output for the program: progress messages such
    # as `built ...` go to standard error, as Cargo's do.
    greeted = subprocess.run([BIN, 'run'], cwd=work / 'hello-world', capture_output=True,
                             text=True, timeout=300, check=True)
    assert greeted.stdout == 'Hello, world!\n', greeted
    assert 'built .elisapkg/build/hello-world' in greeted.stderr, greeted
    # A successful `check` leaves out compiler messages about the standard
    # library, which the person does not edit, without a word, as Cargo does
    # for dependencies; `--verbose` shows them. This holds only while the
    # compiler emits any.
    verbose_check = subprocess.run([BIN, 'check', '--verbose'], cwd=work / 'hello-world',
                                   capture_output=True, text=True, timeout=300, check=True)
    if '/elisacore_std/' in verbose_check.stdout + verbose_check.stderr:
        quiet_check = subprocess.run([BIN, 'check'], cwd=work / 'hello-world',
                                     capture_output=True, text=True, timeout=300, check=True)
        assert '/elisacore_std/' not in quiet_check.stdout + quiet_check.stderr, quiet_check
        assert 'note:' not in quiet_check.stderr, quiet_check
        # A failed compile hides them too when the project has its own
        # message, so the error is not buried; the source is restored after.
        entry = work / 'hello-world/src/main.elisa'
        original = entry.read_text()
        entry.write_text(original.replace('    0\n', '    count: i64 = "three"\n    0\n'))
        try:
            failed_check = subprocess.run([BIN, 'check'], cwd=work / 'hello-world',
                                          capture_output=True, text=True, timeout=300, check=False)
        finally:
            entry.write_text(original)
        assert failed_check.returncode == 6, failed_check
        assert 'src/main.elisa:' in failed_check.stderr, failed_check
        assert '/elisacore_std/' not in failed_check.stdout + failed_check.stderr, failed_check
    # Project commands find the manifest in a parent directory, and `run`
    # starts the program in the directory elisapkg was started in.
    nested = work / 'hello-world/src/nested'
    nested.mkdir()
    (nested / 'marker.txt').write_text('')
    (work / 'hello-world/src/main.elisa').write_text(
        '@link_name("access")\nextern access(path: cstr, mode: i32) -> i32\n\n'
        'def main() -> i64:\n    access("marker.txt", 0).i64() + 10\n')
    from_nested = subprocess.run([BIN, 'run'], cwd=nested, capture_output=True, text=True,
                                 timeout=300, check=False)
    assert from_nested.returncode == 10, from_nested
    assert (work / 'hello-world/.elisapkg/build/hello-world').exists()
    # A manifest in a directory that others can write to is never picked up.
    shared = work / 'shared'
    (shared / 'inner').mkdir(parents=True)
    (shared / 'elisapkg.json').write_text((work / 'hello-world/elisapkg.json').read_text())
    shared.chmod(0o777)
    refused = subprocess.run([BIN, 'build'], cwd=shared / 'inner', capture_output=True,
                             text=True, timeout=120, check=False)
    shared.chmod(0o755)
    assert refused.returncode == 2 and 'or any parent directory' in refused.stderr, refused

    # `tree` nests local packages under the packages that declare them, and
    # marks a package already expanded with `(*)`.
    graph = work / 'graph'
    graph.mkdir()
    for name in ('a', 'b', 'c'):
        run([BIN, 'init', graph / name, '--lib'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', graph / 'app'], stdout=subprocess.DEVNULL)
    run([BIN, 'add', 'c', '--path', '../c'], cwd=graph / 'a', stdout=subprocess.DEVNULL)
    run([BIN, 'add', 'a', '--path', '../a'], cwd=graph / 'b', stdout=subprocess.DEVNULL)
    run([BIN, 'add', 'a', '--path', '../a'], cwd=graph / 'app', stdout=subprocess.DEVNULL)
    # Refused dependency edits say what is wrong and what to run instead.
    for arguments, expected in (
            (['add', 'other', '--path', '../a'], 'holds the package `a`; a local dependency is added under its own name:\n    elisapkg add a --path ../a\n'),
            (['add', 'a', '--path', '../b'], '`a` is already a dependency; to change it, run `elisapkg remove a` first\n'),
            (['add', 'app', '--path', '.'], 'a package cannot depend on itself'),
            (['remove', 'a', 'zed'], '`zed` is not a dependency of this package; nothing was changed\n')):
        refused = subprocess.run([BIN, *arguments], cwd=graph / 'app', capture_output=True, text=True,
                                 timeout=120, check=False)
        assert refused.returncode == 3 and expected in refused.stderr, (arguments, refused)
    run([BIN, 'add', 'b', '--path', '../b'], cwd=graph / 'app', stdout=subprocess.DEVNULL)
    tree = subprocess.run([BIN, 'tree'], cwd=graph / 'app', capture_output=True, text=True,
                          timeout=120, check=True)
    assert tree.stdout == ('app 0.1.0\n'
                           '|-- a 0.1.0 (path ../a)\n'
                           '|   `-- c 0.1.0 (path ../c)\n'
                           '`-- b 0.1.0 (path ../b)\n'
                           '    `-- a 0.1.0 (path ../a) (*)\n'), tree.stdout

    # `--workspace` runs a command in each member of elisapkg-workspace.json.
    workspace = work / 'workspace'
    workspace.mkdir()
    run([BIN, 'init', workspace / 'app'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', workspace / 'util', '--lib'], stdout=subprocess.DEVNULL)
    workspace_file = workspace / 'elisapkg-workspace.json'
    workspace_file.write_text('{"schema-version": 1, "members": ["app", "util"]}\n')
    checked = subprocess.run([BIN, 'check-manifest', '--workspace'], cwd=workspace,
                             capture_output=True, text=True, timeout=120, check=True)
    assert checked.stdout == 'manifest valid: elisapkg.json\n' * 2, checked
    assert checked.stderr == 'note: in workspace member app\nnote: in workspace member util\n', checked
    run([BIN, 'resolve', '--workspace'], cwd=workspace, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert (workspace / 'app/elisapkg.lock').exists() and (workspace / 'util/elisapkg.lock').exists()
    for arguments in (['run', '--workspace'], ['add', 'x', '--workspace'],
                      ['check-manifest', '--workspace', '--manifest-path', 'app']):
        refused = subprocess.run([BIN, *arguments], cwd=workspace, capture_output=True,
                                 text=True, timeout=120, check=False)
        assert refused.returncode == 2 and 'error:' in refused.stderr, (arguments, refused)
    for members in ('["app", "app"]', '["/absolute"]', '[]', '["app",]'):
        workspace_file.write_text('{"schema-version": 1, "members": ' + members + '}\n')
        refused = subprocess.run([BIN, 'check-manifest', '--workspace'], cwd=workspace,
                                 capture_output=True, text=True, timeout=120, check=False)
        assert refused.returncode == 2 and 'elisapkg-workspace.json' in refused.stderr, (members, refused)
    # The first failing member stops the run with its status.
    workspace_file.write_text('{"schema-version": 1, "members": ["missing", "app"]}\n')
    stopped = subprocess.run([BIN, 'check-manifest', '--workspace'], cwd=workspace,
                             capture_output=True, text=True, timeout=120, check=False)
    assert stopped.returncode == 2 and stopped.stdout == '', stopped
    assert 'workspace member app' not in stopped.stderr, stopped

print('CLI regressions passed')
