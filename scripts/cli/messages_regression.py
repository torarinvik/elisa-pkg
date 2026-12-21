#!/usr/bin/env python3
"""Check the help pages, that every failing command says why, and colors.

Each command has a help page that `elisapkg help COMMAND` and
`elisapkg COMMAND --help` print alike. An unknown command names itself and
suggests the nearest one. Every invocation in FAILURES must exit with the
expected status and write an `error:` line to standard error: a command never
fails silently. The `error:` label is colored only when standard error is a
terminal or `--color always` asks, and never under `NO_COLOR`.
"""
import json
import os
import pty
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'
COMMANDS = ['new', 'init', 'build', 'run', 'test', 'check', 'clean', 'add', 'remove', 'update', 'tree', 'why',
            'outdated', 'resolve', 'fetch', 'search', 'info', 'package', 'publish', 'install', 'uninstall',
            'toolchain', 'registry', 'agent', 'doctor', 'completions', 'cache', 'check-manifest', 'metadata', 'help']

# (arguments, expected exit status), run in a fresh project named `app`.
FAILURES = [
    (['buidl'], 2), (['--wat'], 2), (['help', 'nothing'], 2), (['help', 'add', 'more'], 2),
    (['add'], 2), (['add', 'foo'], 3), (['add', 'foo', '--path'], 2),
    (['add', 'foo', '--registry', 'other'], 2), (['add', 'foo', '--version', '1.0.0', '--version', '2.0.0'], 2),
    (['add', 'foo', '--path', '../x', '--version', '1.0.0'], 2), (['add', '--path', 'x'], 3), (['add', '--path'], 2),
    (['add', 'Foo', '--path', '../x'], 2), (['add', 'foo', '--path', '/absolute'], 2),
    (['add', 'foo', '--version', 'nope', '--registry', 'primary'], 2),
    (['add', 'foo', '--version', '1.0.0', '--registry', 'other'], 2),
    (['add', 'foo', '--path', '../missing'], 3), (['add', 'app', '--path', '.'], 3),
    (['remove'], 2), (['remove', 'a', 'b'], 3), (['remove', 'foo', 'Bad'], 2), (['remove', 'INVALID'], 2), (['remove', 'foo'], 3),
    (['update', 'a', 'b'], 3), (['update', '--dry-run', '--dry-run'], 2), (['update', 'a', 'app'], 2), (['update', 'INVALID'], 2), (['update', 'app'], 2),
    (['update', 'foo'], 3), (['update', '--nope'], 2),
    (['why'], 2), (['why', 'INVALID'], 2), (['why', 'foo'], 3),
    (['metadata', 'extra'], 2), (['check-manifest', 'extra'], 2), (['resolve', 'extra'], 2),
    (['resolve', '--list'], 2), (['tree', '--bin', 'app'], 2),
    (['outdated', 'extra'], 2),
    (['search'], 2), (['search', 'foo', 'bar'], 2), (['search', 'foo'], 3),
    (['info'], 2), (['info', 'Bad'], 2), (['info', 'foo', 'bar'], 2), (['info', 'foo'], 3),
    (['build', 'extra'], 2), (['build', '--bin'], 2), (['build', '--profile'], 2),
    (['build', '--profile', 'fast'], 2), (['build', '--bin', 'a', '--bin', 'b'], 2),
    (['build', '--version'], 2), (['build', '--color', 'purple'], 2), (['build', '--', 'x'], 2),
    (['run', '--lib', 'app'], 2), (['run', '--bin', 'missing'], 2),
    (['test', '--test', 'missing'], 2),
    (['clean', 'extra'], 2), (['doctor', 'extra'], 2),
    (['fetch', 'a', 'b', 'c'], 2), (['fetch', 'foo'], 2), (['fetch', 'INVALID', '1.0.0'], 2),
    (['cache'], 2), (['cache', 'bogus'], 2), (['cache', 'gc', 'x'], 2),
    (['package', '--nope'], 2), (['package', 'extra'], 2),
    (['publish', 'extra'], 2),
    (['install'], 2), (['install', '--local', '--local'], 2), (['install', '--bin', 'app'], 2),
    (['uninstall'], 2), (['uninstall', 'app'], 7), (['uninstall', 'app', 'b'], 7), (['uninstall', 'app', 'INVALID'], 2), (['install', '--path'], 2), (['install', '--path', '/no/such/project'], 2), (['uninstall', '--local'], 2),
    (['uninstall', '--local', 'INVALID'], 2),
    (['init', '--wat'], 2), (['init', 'a', 'b'], 2), (['init', '--bin', '--lib'], 2),
    (['init', '--color', 'purple'], 2), (['init', '.'], 2),
    (['toolchain'], 2), (['toolchain', 'bogus'], 2), (['toolchain', 'link', 'Bad', '.'], 2),
    (['toolchain', 'link', 'dev', '/no/such/checkout'], 2),
    (['registry'], 2), (['registry', 'bogus', 'main', '.'], 2), (['registry', 'trust', 'main'], 2),
    (['registry', 'trust', 'main', 'missing.json'], 4), (['registry', 'trust', 'Main', 'elisapkg.json'], 2),
    (['registry', 'trust', 'main', 'elisapkg.json'], 5), (['registry', 'check', 'main', '.'], 7),
    (['registry', 'check', 'main', '.', 'Bad'], 2),
    (['completions'], 2), (['completions', 'tcsh'], 2), (['completions', 'bash', 'zsh'], 2),
    (['--manifest-path'], 2), (['tree', '--manifest-path', '/no/such/project'], 2),
    (['add', 'foo', '--path', '../x', '--manifest-path', '/no/such/project'], 2),
]


def elisapkg(arguments, cwd, home):
    return subprocess.run([str(BIN), *arguments], cwd=cwd, capture_output=True, text=True,
                          timeout=120, check=False,
                          env={'PATH': '/usr/bin:/bin', 'HOME': str(home),
                               'ELISAPKG_HOME': str(home / '.elisapkg')})


def check_help(work, home):
    overview = elisapkg(['--help'], work, home)
    assert overview.returncode == 0 and overview.stderr == '', overview
    listed = [line.split()[0] for line in overview.stdout.splitlines()
              if line.startswith('  ') and not line.startswith('   ')
              and not line.lstrip().startswith('-')]
    assert listed == COMMANDS, listed
    headings = [line for line in overview.stdout.splitlines() if line.endswith(':') and not line.startswith(' ')]
    assert headings == ['Start a project:', 'Build and run:', 'Dependencies:', 'Share and install:',
                        'Tools and settings:', 'Project options:', 'Output options:'], headings
    assert elisapkg(['help'], work, home).stdout == overview.stdout
    for command in COMMANDS:
        page = elisapkg(['help', command], work, home)
        assert page.returncode == 0 and 'Usage: elisapkg ' + command in page.stdout, page
        if command not in ('agent', 'help'):
            for flag in ('--help', '-h'):
                asked = elisapkg([command, flag], work, home)
                assert (asked.returncode, asked.stdout) == (0, page.stdout), (command, asked)
        # The commands people type most end with examples, each explained.
        if command in ('new', 'add', 'remove', 'run', 'test', 'install'):
            examples = page.stdout.split('\nExamples:\n')[1].splitlines()
            assert examples and all(line.startswith('  elisapkg ') and '  # ' in line for line in examples), (command, page.stdout)
    # Cargo's short flags, and output options written before the command.
    quiet = elisapkg(['check-manifest'], work / 'app', home)
    assert quiet.returncode == 0 and quiet.stdout != '', quiet
    for arguments in (['-q', 'check-manifest'], ['check-manifest', '-q'],
                      ['--color', 'never', '-q', 'check-manifest'],
                      ['-q', '--manifest-path', '.', 'check-manifest']):
        result = elisapkg(arguments, work / 'app', home)
        assert (result.returncode, result.stdout) == (0, ''), (arguments, result)
    for arguments in (['--release', 'build'], ['--nope']):
        result = elisapkg(arguments, work / 'app', home)
        assert result.returncode == 2 and f'expected a command before `{arguments[0]}`' in result.stderr, result
    result = elisapkg(['build', '--manifest-path', 'nowhere'], work / 'app', home)
    assert result.returncode == 2 and 'the project path `nowhere` is not a directory or an elisapkg.json file' in result.stderr, result
    # A typed path may climb and follow links, in both its forms.
    (work / 'linked-app').symlink_to(work / 'app')
    for path in ('../app', '../app/elisapkg.json', '../linked-app', '../linked-app/elisapkg.json', '.', 'elisapkg.json', '..//app/'):
        result = elisapkg(['check-manifest', '--manifest-path', path], work / 'app', home)
        assert (result.returncode, result.stdout) == (0, 'manifest valid: elisapkg.json\n'), (path, result)
    for path in ('..', '../elisapkg.json', '../app/src/main.elisa', '../linked-app/nothing'):
        result = elisapkg(['check-manifest', '--manifest-path', path], work / 'app', home)
        assert result.returncode == 2, (path, result)
    (work / 'linked-app').unlink()
    # Habits from other tools lead to what elisapkg does instead.
    for arguments, advice in (
            (['toolchain', 'use', 'dev'], '`elisapkg toolchain default NAME`'),
            (['toolchain', 'install', '1.0'], 'cannot download compilers yet'),
            (['toolchain', 'nonsense'], '`elisapkg toolchain` has no action `nonsense`'),
            (['toolchain', 'link', 'dev'], '`toolchain` takes `link`'),
            (['toolchain', 'link', 'dev', '/no/such/folder'], 'checkout `/no/such/folder` does not exist'),
            (['cache', 'clean'], '`elisapkg clean` removes'),
            (['add', 'https://example.invalid/x.git'], 'elisapkg add --git '),
            (['add', 'git@example.invalid:x/y'], 'elisapkg add --git '),
            (['add', 'git@1.x'], '`1.x` is not a stable version range'),
            (['add', 'some@1'], 'did you mean `^1.0.0`?'), (['add', 'some@~1.2'], 'did you mean `~1.2.0`?'),
            (['install', '--path', '.', '--force'], 'replaces an installed version without it'),
            (['install', '--path', '.', '--debug'], '`--profile debug` makes a debug build'),
            (['add', 'json@'], '`json@^1.2.0`'),
            (['add', '../app'], 'elisapkg add --path ../app'),
            (['add', '--path', '../a', '../b', '--dev'], 'elisapkg add --path ../a --path ../b --dev\n')):
        result = elisapkg(arguments, work / 'app', home)
        assert result.returncode == 2 and advice in result.stderr, (arguments, result)
    red = elisapkg(['--color', 'always', 'nothing'], work, home)
    assert '\x1b[1;31merror\x1b[0m: unknown command `nothing`' in red.stderr, red
    assert '-q, --quiet' in elisapkg(['help', 'build'], work, home).stdout
    assert '-r, --release' in elisapkg(['help', 'run'], work, home).stdout
    for spelled, meant in (('buidl', 'build'), ('instal', 'install'), ('tset', 'test')):
        result = elisapkg([spelled], work, home)
        assert f'unknown command `{spelled}`' in result.stderr, result
        assert f'did you mean `{meant}`?' in result.stderr, result
    assert 'did you mean' not in elisapkg(['frobnicate'], work, home).stderr
    # Commands known from other tools point to elisapkg's own.
    for familiar, advice in (('list', 'elisapkg install --list'), ('freeze', 'elisapkg resolve'),
                             ('rm', 'elisapkg remove NAME'), ('lint', 'elisapkg check'),
                             ('yank', 'elisapkg registry yank'), ('vendor', '`--offline` builds from there'),
                             ('fix', 'elisapkg check'), ('wheel', 'elisapkg package'), ('venv', 'elisapkg new PATH'),
                             ('self', 'install-toolchain.py'), ('audit', 'elisapkg outdated'), ('verify', 'elisapkg cache verify'),
                             ('config', 'elisapkg doctor'), ('exec', 'elisapkg run -- ARGS'), ('login', 'needs a network registry')):
        result = elisapkg([familiar], work, home)
        assert result.returncode == 2 and f'unknown command `{familiar}`' in result.stderr, result
        assert advice in result.stderr and 'did you mean' not in result.stderr, result
    # Options known from Cargo say what to do instead; a misspelled one is
    # still corrected.
    for option, advice in (('-j4', 'parallel jobs'), ('--jobs', 'parallel jobs'), ('--features=x', 'no optional features'),
                           ('--target', 'only for the computer it runs on'), ('--message-format=json', 'as text only'), ('-e', 'elisapkg add --path'), ('--all', '--all-targets'),
                           ('--nocapture', 'straight to the terminal'), ('--example', 'no examples'), ('--bench', 'cannot run benchmarks')):
        result = elisapkg(['build', option], work / 'app', home)
        assert result.returncode == 2 and f'unexpected argument `{option}`' in result.stderr, result
        assert advice in result.stderr and 'did you mean' not in result.stderr, result
    assert elisapkg(['--help', 'build'], work, home).stdout == elisapkg(['help', 'build'], work, home).stdout
    assert elisapkg(['--help', 'buidl'], work, home).returncode == 2
    assert elisapkg(['-q', '--help'], work, home).stdout == overview.stdout
    number = elisapkg(['--version'], work, home).stdout.split()[1]
    for spelling in ('version', '--version'):
        result = elisapkg([spelling, '--json'], work, home)
        assert json.loads(result.stdout) == {'schema-version': 1, 'version': number}, result
    # `pip install .` and `cargo install --path .` mean the same here.
    for folder in ('.', './src', str(work / 'app')):
        result = elisapkg(['install', folder], work / 'app', home)
        assert result.returncode == 2 and f'elisapkg install --path {folder}\n' in result.stderr, result
    for package in ('src', './missing'):
        result = elisapkg(['install', package], work / 'app', home)
        assert result.returncode == 5 and 'cannot install programs from a registry yet' in result.stderr, result
    for command in ('toolchain', 'agent'):
        result = elisapkg([command, 'link'], work, home)
        assert result.returncode == 2 and f'Usage: elisapkg {command} ' in result.stderr, result
    rejected = elisapkg(['build', '--nope'], work / 'app', home)
    assert 'unexpected argument `--nope` for `elisapkg build`' in rejected.stderr, rejected
    assert 'Usage: elisapkg build' in rejected.stderr, rejected
    assert 'did you mean' not in rejected.stderr, rejected
    for command, spelled, meant in (('build', '--relase', '--release'), ('run', '--bni', '--bin'),
                                    ('test', '--ofline', '--offline')):
        result = elisapkg([command, spelled], work / 'app', home)
        assert f'unexpected argument `{spelled}`' in result.stderr, result
        assert f'did you mean `{meant}`?' in result.stderr, (command, result)
    repeated = elisapkg(['build', '--release', '--release'], work / 'app', home)
    assert 'did you mean' not in repeated.stderr, repeated
    # An argument in the wrong place comes with the way to say it.
    for arguments, hint in (
            (['run', 'extra'], 'arguments for the program go after `--`'),
            (['test', 'extra'], 'has no test target named `extra`\nnote: it declares no test targets\n\n  to add one, list it under "targets" in elisapkg.json, for example\n    {"name": "extra", "kind": "test", "entry": "tests/extra.elisa"}\n'),
            (['build', 'extra'], 'choose a target with --bin NAME, --lib NAME, --test NAME or --wasm NAME'),
            (['build', '--workspace'], 'there is no elisapkg-workspace.json in this directory or any parent directory')):
        result = elisapkg(arguments, work / 'app', home)
        assert result.returncode == 2 and hint in result.stderr, (arguments, result)
    # An option that takes a value says what is wrong with it.
    for arguments, expected in (
            (['build', '--lib'], '`--lib` needs a value, as in `--lib NAME`'),
            (['build', '--bin', 'a', '--bin', 'b'], '`--bin` may be given only once'),
            (['build', '--bin', 'a', '--lib', 'b'], 'give only one of --bin, --lib, --test and --wasm'),
            (['build', '--profile', 'fast'], '`--profile` takes debug or release, not `fast`'),
            (['build', '--release', '--profile', 'debug'], 'give --profile or --release, not both'),
            (['build', '--color', 'purple'], '`--color` takes auto, always or never, not `purple`'),
            (['test', '--bin', 'app'], 'unexpected argument `--bin` for `elisapkg test`')):
        result = elisapkg(arguments, work / 'app', home)
        assert result.returncode == 2 and f'error: {expected}\n' in result.stderr, (arguments, result)
    # An unusable directory name comes with a usable --name when one is clear.
    for directory, suggestion in (('My App', 'did you mean `--name my-app`?'), ('Hello.World__2', 'did you mean `--name hello-world-2`?'), ('2fast', None), ('blåbær', None)):
        result = elisapkg(['new', directory], work, home)
        assert result.returncode == 2 and not (work / directory).exists(), (directory, result)
        assert (suggestion in result.stderr) if suggestion else 'did you mean' not in result.stderr, (directory, result)
    # --json is refused where it would print text, and listed only there.
    for command in ('build', 'clean', 'doctor'):
        result = elisapkg([command, '--json'], work / 'app', home)
        assert result.returncode == 2 and 'this command has no JSON output; --json works with' in result.stderr, (command, result)
    completions = elisapkg(['completions', 'bash'], work, home).stdout
    assert ' tree) flags="--help --depth --json ' in completions and '--json' not in completions.split(' clean) ')[1].split(';;')[0], completions
    for flag in ('--version', '-V', 'version'):
        assert elisapkg([flag], work, home).stdout.startswith('elisapkg '), flag


OUTSIDE_PROJECT_COMMANDS = [
    ['build'], ['check'], ['run'], ['test'], ['tree'], ['outdated'], ['metadata'],
    ['resolve'], ['update'], ['add', 'helper', '--path', '../helper'], ['remove', 'helper'],
    ['clean'], ['cache', 'verify'], ['package', '--list'], ['publish', '--dry-run'],
]


def check_failures(work, home):
    silent = []
    for arguments, expected in FAILURES:
        result = elisapkg(arguments, work / 'app', home)
        if result.returncode != expected or 'error:' not in result.stderr:
            silent.append(f'elisapkg {" ".join(arguments)}: exit {result.returncode}, '
                          f'expected {expected}; stderr {result.stderr.strip()[:200]!r}')
    # `work` is under this repository, whose own elisapkg.json a project
    # command finds from any directory below it, so use a directory
    # outside it.
    # Every project command reports a missing manifest the same way: the
    # same message and the usage status, 2.
    with tempfile.TemporaryDirectory(prefix='cli-outside-') as outside_directory:
        for arguments in OUTSIDE_PROJECT_COMMANDS:
            outside = elisapkg(arguments, Path(outside_directory), home)
            if outside.returncode != 2 or 'could not find elisapkg.json' not in outside.stderr:
                silent.append(f'elisapkg {" ".join(arguments)} outside a project: exit '
                              f'{outside.returncode}; stderr {outside.stderr.strip()[:200]!r}')
        if any(Path(outside_directory).iterdir()):
            silent.append('a command outside a project wrote into the directory')
    assert not silent, 'commands that failed without the expected reason:\n' + '\n'.join(silent)


def check_colors(work, home):
    red_error = '\x1b[1;31merror\x1b[0m: unknown command'
    assert red_error in elisapkg(['nothing', '--color', 'always'], work, home).stderr
    assert '\x1b' not in elisapkg(['nothing'], work, home).stderr
    assert '\x1b' not in elisapkg(['nothing', '--color', 'never'], work, home).stderr

    def on_terminal(extra_environment):
        environment = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'TERM': 'xterm',
                       'ELISAPKG_HOME': str(home / '.elisapkg'), **extra_environment}
        process_identifier, descriptor = pty.fork()
        if process_identifier == 0:
            os.chdir(work)
            os.execve(str(BIN), [str(BIN), 'nothing'], environment)
        output = b''
        while True:
            try:
                chunk = os.read(descriptor, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        os.waitpid(process_identifier, 0)
        return output.decode()

    assert red_error in on_terminal({}), on_terminal({})
    assert '\x1b' not in on_terminal({'NO_COLOR': '1'})
    assert '\x1b' not in on_terminal({'TERM': 'dumb'})


def check_progress(work):
    """On a terminal, a build shows what it compiles until the compiler ends."""
    project = work / 'app'
    (project / 'src' / 'main.elisa').write_text('def main() -> i64:\n    0\n# progress\n')

    def build_on_terminal(*arguments):
        process_identifier, descriptor = pty.fork()
        if process_identifier == 0:
            os.chdir(project)
            os.execve(str(BIN), [str(BIN), 'build', *arguments], {**os.environ, 'TERM': 'xterm'})
        output = b''
        while True:
            try:
                chunk = os.read(descriptor, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        os.waitpid(process_identifier, 0)
        return output.decode()

    shown = build_on_terminal()
    assert 'compiling app (bin)...\r\x1b[Kbuilt .elisapkg/build/app in ' in shown, shown
    assert 'compiling' not in build_on_terminal('--quiet')
    piped = subprocess.run([str(BIN), 'build', '--release'], cwd=project, capture_output=True, text=True, timeout=300, check=False)
    assert piped.returncode == 0 and 'compiling' not in piped.stderr, piped


def main():
    with tempfile.TemporaryDirectory(prefix='cli-messages-', dir=ROOT / 'build') as directory:
        work = Path(directory).resolve()
        home = work / 'home'
        home.mkdir(mode=0o700)
        created = elisapkg(['init', 'app'], work, home)
        assert created.returncode == 0, created
        check_help(work, home)
        check_failures(work, home)
        check_colors(work, home)
        check_progress(work)
    print('CLI messages regression passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
