#!/usr/bin/env python3
"""Check that project commands say what they found and what they changed:
invalid manifests name their first problem, `add` says why a local path
holds no package, `add` and `update` report what changed, `tree`, `why`
and `outdated` resolve a missing lock, and `clean` says whether it
removed anything."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], timeout=120, check=True, **kwargs)


def check_manifest_problems(work):
    # An invalid manifest is explained by its first problem.
    broken = work / 'broken'
    run([BIN, 'init', broken, '--name', 'broken'], stdout=subprocess.DEVNULL)
    good_manifest = json.loads((broken / 'elisapkg.json').read_text())
    for change, expected in (
            (lambda m: m['targets'][0].update(entry='src/missing.elisa'),
             'target `broken` has entry `src/missing.elisa`, which does not exist'),
            (lambda m: m['targets'][0].update(kind='binary'), 'target `broken` needs a `kind` of bin, lib, test or wasm'),
            (lambda m: m['package'].update(version='1.0'), '`package.version` must be a version such as 0.1.0'),
            (lambda m: m.update(colour='red'), 'elisapkg does not know the key `colour` at line 1, column '),
            (lambda m: m.update(targets=[]), '`targets` must list at least one target')):
        manifest = json.loads(json.dumps(good_manifest))
        change(manifest)
        (broken / 'elisapkg.json').write_text(json.dumps(manifest))
        result = subprocess.run([BIN, 'check'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 2, result
        assert 'error: elisapkg.json is not a valid manifest: ' + expected in result.stderr, (expected, result)
    # A misspelled key names the one that fits in its place, if any does.
    for part, key, meant in (('', 'dependecies', 'dependencies'), ('package', 'licence', 'license'),
                             ('', 'nme', None), ('package', 'versions', None)):
        manifest = json.loads(json.dumps(good_manifest))
        if meant in manifest:
            del manifest[meant]
        (manifest[part] if part else manifest)[key] = {}
        (broken / 'elisapkg.json').write_text(json.dumps(manifest))
        result = subprocess.run([BIN, 'check'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
        assert f'does not know the key `{key}`' in result.stderr, result
        assert (f'; did you mean `{meant}`?\n' if meant else '\n\n') in result.stderr and ('did you mean' in result.stderr) == bool(meant), result
    (broken / 'elisapkg.json').write_text('{"schema-version": 1,')
    result = subprocess.run([BIN, 'check'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
    assert 'is not a valid manifest: it is not valid JSON' in result.stderr, result
    # A JSON mistake is located, counting characters rather than bytes. An
    # empty file, a file that ends early, a trailing comma, single quotes and
    # comments are named.
    for text, problem in (('', ': the file is empty'), (' \n', ': the file is empty'),
                          ('{"schema-version": 1,\n', ': it ends early, at line 2, column 1; a closing `}` or `]` may be missing'),
                          ('{\n  "a": 1\n  "b": 2\n}', ', starting at line 3, column 3'), ('{"a": "æøå" x}', ', starting at line 1, column 13'),
                          ('{"a": 1,}', ': the comma at line 1, column 8 has nothing after it; JSON does not allow a comma before `}` or `]`'),
                          ('{"a": [1,\n  ]}', ': the comma at line 1, column 9 has nothing'),
                          ("{'a': 1}", ': the single quote at line 1, column 2 has to be a double quote; JSON writes text as "text"'),
                          ('{\n  // note\n}', ': the comment at line 2, column 3 is not allowed; JSON has no comments'),
                          ('{\n  # note\n}', ': the comment at line 2, column 3 is not allowed'),
                          ('{"a": /* note */ 1}', ': the comment at line 1, column 7 is not allowed'),
                          ('{"a": / 1}', ', starting at line 1, column 7'),
                          ('{"a": "open', ', starting at line 1, column 7'), ('{} x', ', starting at line 1, column 4')):
        (broken / 'elisapkg.json').write_text(text, encoding='utf-8')
        result = subprocess.run([BIN, 'check-manifest'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 2 and f'it is not valid JSON{problem}' in result.stderr, (text, result)
    (broken / 'elisapkg.json').write_text('{}', encoding='utf-8-sig')
    marked = subprocess.run([BIN, 'check-manifest'], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
    assert marked.returncode == 2 and 'it starts with a byte order mark' in marked.stderr, marked
    (broken / 'elisapkg.json').write_text('{"schema-version": 1,')
    # Every command that reads the manifest explains why it stopped, with one status.
    for command in (['check-manifest'], ['build'], ['tree'], ['why', 'x'], ['outdated'], ['run'], ['test'], ['fetch'], ['cache', 'verify'], ['package'], ['package', '--list'], ['publish', '--dry-run']):
        result = subprocess.run([BIN, *command], cwd=broken, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 2 and 'is not a valid manifest: it is not valid JSON' in result.stderr, (command, result)


def check_metadata(work):
    """`metadata` prints the manifest's sections unchanged, and the folder."""
    # Windows file names hold neither quotes nor backslashes.
    project = work / ('meta data' if os.name == 'nt' else 'meta "data" \\ x')
    (project / 'src').mkdir(parents=True)
    (project / 'src' / 'main.elisa').write_text('')
    manifest = {'schema-version': 1,
                'package': {'name': 'meta', 'version': '1.2.3', 'description': 'two  spaces, a \\ and "quotes: {[" é'},
                'targets': [{'name': 'meta', 'kind': 'bin', 'entry': 'src/main.elisa'}]}
    expected = {'root': os.path.realpath(project), 'dependencies': {}, 'dev-dependencies': {}, **manifest}
    for indent in (None, 4):
        (project / 'elisapkg.json').write_text(json.dumps(manifest, indent=indent, ensure_ascii=False), encoding='utf-8')
        result = subprocess.run([BIN, 'metadata'], cwd=project / 'src', capture_output=True, encoding='utf-8', timeout=120, check=False)
        assert result.returncode == 0 and result.stdout.count('\n') == 1, result
        assert json.loads(result.stdout) == expected, (result.stdout, expected)
    manifest['dependencies'] = expected['dependencies'] = {'near': {'path': '../near'}}
    (project / 'elisapkg.json').write_text(json.dumps(manifest), encoding='utf-8')
    result = subprocess.run([BIN, 'metadata'], cwd=project, capture_output=True, encoding='utf-8', timeout=120, check=False)
    assert json.loads(result.stdout) == expected, (result, expected)


def check_quiet_build(work):
    """A successful build says one thing: what it built."""
    project = work / 'quiet'
    run([BIN, 'new', project], stdout=subprocess.DEVNULL)
    for arguments, output in ((['build'], 'built .elisapkg/build/quiet'), (['build', '--release'], 'built .elisapkg/build/release/quiet')):
        result = subprocess.run([BIN, *arguments], cwd=project, capture_output=True, text=True, timeout=300, check=True)
        lines = (result.stdout + result.stderr).splitlines()
        assert len(lines) == 1 and lines[0].startswith(output), result


def check_dependency_changes(work):
    # Adding a dependency exactly as declared changes nothing and succeeds;
    # a different path still has to be removed first.
    readd = work / 'readd'
    run([BIN, 'init', readd, '--name', 'readd'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', work / 'readd-lib', '--lib', '--name', 'readd-lib'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', work / 'readd-other', '--lib', '--name', 'readd-lib'], stdout=subprocess.DEVNULL)
    # A bare path is not a name, and the message gives the command to run.
    bare = subprocess.run([BIN, 'add', '../readd-lib'], cwd=readd, capture_output=True, text=True,
                          timeout=120, check=False)
    assert bare.returncode == 2 and 'elisapkg add --path ../readd-lib\n' in bare.stderr, bare
    # With --path alone, the name comes from the manifest there.
    named = subprocess.run([BIN, 'add', '--path', '../readd-lib'], cwd=readd, capture_output=True,
                           text=True, timeout=120, check=True)
    assert named.stdout == 'added local dependency readd-lib from ../readd-lib\n', named
    # A path starts where the command runs and is written relative to the project.
    (readd / 'src/deep').mkdir()
    for arguments, directory in (
            (['--path', '../../../readd-lib'], readd / 'src/deep'),
            (['--path', work / 'readd-lib'], readd / 'src'),
            (['--path', 'readd-lib', '--manifest-path', 'readd'], work),
            (['--path', '../readd-lib', '--manifest-path', 'readd'], work)):
        run([BIN, 'remove', 'readd-lib'], cwd=readd, stdout=subprocess.DEVNULL)
        run([BIN, 'add', *arguments], cwd=directory, stdout=subprocess.DEVNULL)
        assert '"readd-lib": {"path": "../readd-lib"}' in (readd / 'elisapkg.json').read_text(), arguments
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
    # A dry run reports the same and leaves the project, even one without a lock, as it was.
    lock = readd / 'elisapkg.lock'
    before = lock.read_bytes()
    for arguments in (['--dry-run'], ['readd-lib', '--dry-run'], ['--dry-run', 'readd-lib']):
        dry = subprocess.run([BIN, 'update', *arguments], cwd=readd, capture_output=True, text=True, timeout=120, check=True)
        assert dry.stdout == 'updated readd-lib 0.1.0 -> 0.2.0\n', (arguments, dry)
        assert dry.stderr == 'note: this was a dry run; nothing was changed\n', (arguments, dry)
        assert lock.read_bytes() == before, arguments
    lock.unlink()
    run([BIN, 'update', '--dry-run'], cwd=readd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert not lock.exists()
    lock.write_bytes(before)
    updated = subprocess.run([BIN, 'update'], cwd=readd, capture_output=True, text=True, timeout=120, check=True)
    assert updated.stdout == 'updated readd-lib 0.1.0 -> 0.2.0\n', updated
    # Editing or adding the project's own sources keeps its lock current; a
    # changed dependency does not.
    (readd / 'NOTES.txt').write_text('a new file\n')
    with (readd / 'src/main.elisa').open('a') as source:
        source.write('# edited\n')
    for mode in ('--locked', '--frozen'):
        run([BIN, 'resolve', mode], cwd=readd, stdout=subprocess.DEVNULL)
    with (work / 'readd-lib/src/lib.elisa').open('a') as source:
        source.write('# edited\n')
    changed = subprocess.run([BIN, 'resolve', '--locked'], cwd=readd, capture_output=True, text=True, timeout=120, check=False)
    assert changed.returncode == 3 and 'no longer matches' in changed.stderr, changed


def check_removal_report(work):
    # remove names the section each dependency was declared in.
    project = work / 'removal'
    run([BIN, 'init', project, '--name', 'removal'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', work / 'removal-lib', '--lib', '--name', 'removal-lib'], stdout=subprocess.DEVNULL)
    run([BIN, 'init', work / 'removal-probe', '--lib', '--name', 'removal-probe'], stdout=subprocess.DEVNULL)
    run([BIN, 'add', 'removal-lib', '--path', '../removal-lib'], cwd=project, stdout=subprocess.DEVNULL)
    run([BIN, 'add', 'removal-probe', '--path', '../removal-probe', '--dev'], cwd=project, stdout=subprocess.DEVNULL)
    # Adding a dev-dependency again as a normal one says which kind it is.
    again = subprocess.run([BIN, 'add', '--path', '../removal-probe'], cwd=project, capture_output=True, text=True, timeout=120, check=False)
    assert again.returncode == 3 and '`removal-probe` is already a dev-dependency' in again.stderr, again
    # `remove --dev`, as in Cargo, removes only dev-dependencies.
    before = (project / 'elisapkg.json').read_bytes()
    refused = subprocess.run([BIN, 'remove', '--dev', 'removal-lib', 'removal-probe'], cwd=project, capture_output=True, text=True, timeout=120, check=False)
    assert refused.returncode == 3 and '`removal-lib` is a dependency, not a dev-dependency; nothing was changed' in refused.stderr, refused
    assert (project / 'elisapkg.json').read_bytes() == before
    development = subprocess.run([BIN, 'remove', 'removal-probe', '--dev'], cwd=project, capture_output=True, text=True, timeout=120, check=True)
    assert development.stdout == 'removed dev-dependency removal-probe\n', development
    run([BIN, 'add', 'removal-probe', '--path', '../removal-probe', '--dev'], cwd=project, stdout=subprocess.DEVNULL)
    removed = subprocess.run([BIN, 'remove', 'removal-lib', 'removal-probe'], cwd=project, capture_output=True, text=True, timeout=120, check=True)
    assert removed.stdout == 'removed dependency removal-lib\nremoved dev-dependency removal-probe\n', removed


def check_unusable_dependency_paths(work):
    # A local dependency path that holds no package says why.
    project = work / 'paths'
    run([BIN, 'init', project, '--name', 'paths'], stdout=subprocess.DEVNULL)
    (work / 'paths-empty').mkdir()
    (work / 'paths-file').write_text('')
    run([BIN, 'init', work / 'paths-broken', '--lib', '--name', 'paths-broken'], stdout=subprocess.DEVNULL)
    broken = work / 'paths-broken' / 'elisapkg.json'
    broken.write_text(broken.read_text().replace('"0.1.0"', '"one"'))
    before = (project / 'elisapkg.json').read_bytes()
    for path, expected in (
            ('../paths-missing', '`../paths-missing` does not exist'),
            ('../paths-file', '`../paths-file` is not a directory'),
            ('../paths-empty', '`../paths-empty` has no elisapkg.json; to make it a library package, run `elisapkg init --lib` in it'),
            ('../paths-broken', '`../paths-broken/elisapkg.json` is not a valid manifest: `package.version` must be a version')):
        result = subprocess.run([BIN, 'add', 'x', '--path', path], cwd=project, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 3 and f'error: {expected}' in result.stderr, (path, result)
    assert (project / 'elisapkg.json').read_bytes() == before


def check_lock_and_clean(work):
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
    # fetch writes a missing lock, as build does, but not with --locked.
    fetched = subprocess.run([BIN, 'fetch', '--locked'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
    assert fetched.returncode == 3 and 'error: elisapkg.lock does not exist or cannot be read' in fetched.stderr, fetched
    assert not (unlocked / 'elisapkg.lock').exists()
    fetched = subprocess.run([BIN, 'fetch'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
    assert fetched.returncode == 0 and (unlocked / 'elisapkg.lock').exists(), fetched
    (unlocked / 'elisapkg.lock').write_text('not a lock\n')
    fetched = subprocess.run([BIN, 'fetch'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
    assert fetched.returncode == 3 and 'error: elisapkg.lock is not a lockfile this version of elisapkg can read' in fetched.stderr, fetched
    (unlocked / 'elisapkg.lock').unlink()
    # `package --locked` and `publish --dry-run` name a missing lock without
    # blaming --frozen; plain `package` writes it, as `cargo package` does.
    for command in (['package', '--locked'], ['publish', '--dry-run']):
        result = subprocess.run([BIN, *command], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 3 and 'elisapkg.lock is missing or no longer matches' in result.stderr and '--frozen' not in result.stderr, (command, result)
    assert not (unlocked / 'elisapkg.lock').exists()
    packaged = subprocess.run([BIN, 'package'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=False)
    assert packaged.returncode == 0 and (unlocked / 'elisapkg.lock').exists() and 'packaged unlocked 0.1.0' in packaged.stdout + packaged.stderr, packaged
    run([BIN, 'clean'], cwd=unlocked, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Nobody else has a dependency that is a folder here: packaging warns, publishing refuses.
    run([BIN, 'new', '--lib', 'neighbour'], cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run([BIN, 'new', 'sharing'], cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run([BIN, 'add', '--path', '../neighbour'], cwd=work / 'sharing', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for command, status, label in ((['package'], 0, 'warning'), (['publish', '--dry-run'], 2, 'error')):
        result = subprocess.run([BIN, *command], cwd=work / 'sharing', capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == status and f'{label}: the dependency `neighbour` is a folder on this machine' in result.stderr, (command, result)
    # Nothing is created, so a project that cannot be written to is clean too.
    run([BIN, 'new', 'untouched'], cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (work / 'untouched').chmod(0o555)
    cleaned = subprocess.run([BIN, 'clean'], cwd=work / 'untouched', capture_output=True, text=True, timeout=120, check=False)
    (work / 'untouched').chmod(0o755)
    assert cleaned.returncode == 0 and cleaned.stdout == 'nothing to clean\n' and not (work / 'untouched/.elisapkg').exists(), cleaned
    # clean says whether there was anything to remove.
    cleaned = subprocess.run([BIN, 'clean'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=True)
    assert cleaned.stdout == 'nothing to clean\n', cleaned
    run([BIN, 'check'], cwd=unlocked, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cleaned = subprocess.run([BIN, 'clean'], cwd=unlocked, capture_output=True, text=True, timeout=120, check=True)
    assert cleaned.stdout == 'removed the build outputs in .elisapkg\n', cleaned
    assert not (unlocked / '.elisapkg/build').exists()


def check_missing_modules(work):
    # A module the project has but the target cannot see comes with the reason.
    home = work / 'modules'
    home.mkdir()
    for name in ('test-kit', 'my-lib'):
        run([BIN, 'new', name, '--lib'], cwd=home, stdout=subprocess.DEVNULL)
    library = home / 'my-lib'
    run([BIN, 'add', '--path', '../test-kit', '--dev'], cwd=library, stdout=subprocess.DEVNULL)
    (library / 'tests/deep').mkdir()
    (library / 'tests/deep/one.elisa').write_text('def main() -> i64:\n    MyLib::add(0, 0)\n')
    manifest = json.loads((library / 'elisapkg.json').read_text())
    manifest['targets'] += [{'name': 'deep', 'kind': 'test', 'entry': 'tests/deep/one.elisa'},
                            {'name': 'tool', 'kind': 'bin', 'entry': 'src/tool.elisa'}]
    (library / 'src/tool.elisa').write_text('def main() -> i64:\n    MyLib::add(0, 0) + TestKit::add(0, 0)\n')
    (library / 'elisapkg.json').write_text(json.dumps(manifest))

    def checked(*target):
        return subprocess.run([BIN, 'check', *target], cwd=library, capture_output=True, text=True, timeout=120, check=False)

    own = "note: `MyLib` is this package's own library; to use it here, add this line\n    include \"%s\"\n"
    testing = 'note: only tests can use `test-kit`, which is a dev-dependency'
    deep = checked('--test', 'deep')
    assert deep.returncode == 6 and own % '../../src/lib.elisa' in deep.stderr and testing not in deep.stderr, deep
    tool = checked('--bin', 'tool')
    assert tool.returncode == 6 and own % 'lib.elisa' in tool.stderr and testing in tool.stderr, tool
    # Doing what the notes say works, and tests see the dev-dependency.
    (library / 'tests/deep/one.elisa').write_text('include "../../src/lib.elisa"\n\ndef main() -> i64:\n    MyLib::add(0, 0) + TestKit::add(0, 0)\n')
    deep = checked('--test', 'deep')
    assert deep.returncode == 0 and 'note: ' not in deep.stderr, deep
    # Any other unknown name gets no note.
    (library / 'src/lib.elisa').write_text('def f() -> i64:\n    Elsewhere::g()\n')
    unknown = checked('--lib', 'my-lib')
    assert unknown.returncode == 6 and 'note: ' not in unknown.stderr, unknown


def main():
    with tempfile.TemporaryDirectory(prefix='cli-feedback-', dir=ROOT / 'build') as directory:
        work = Path(directory)
        check_manifest_problems(work)
        check_dependency_changes(work)
        check_metadata(work)
        check_missing_modules(work)
        check_quiet_build(work)
        check_removal_report(work)
        check_unusable_dependency_paths(work)
        check_lock_and_clean(work)
    print('project feedback regression passed')


if __name__ == '__main__':
    main()
