#!/usr/bin/env python3
"""Disposable proof runs. Raw logs stay in the printed /tmp directory."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / '.github/skills/conductor/scripts/conductor.py'
JFLOW = Path.home() / '.codex/skills/jflow/scripts/jflow.py'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def git_dirs(repo):
    return sorted(set(subprocess.check_output(
        ['git', 'rev-parse', '--path-format=absolute', '--git-dir', '--git-common-dir'],
        cwd=repo, text=True).splitlines()))


def run(args, cwd, log, env=None):
    with log.open('w') as out:
        result = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT)
    print(f'{log.name}: exit={result.returncode}', flush=True)
    return result.returncode


def fake(row):
    tests = module('proof_tests', SCRIPT.parent / 'tests/test_conductor.py')
    if row in ('3', '4'):
        test = tests.ConductorTests('test_codex_profile' if row == '3' else 'test_old_codex_stops')
        test.setUp()
        try:
            getattr(test, test._testMethodName)()
            print(json.dumps({'row': row, 'calls': test.calls(), 'stops': test.lines('stop')}))
            print(f'row {row}: PROVED')
        finally:
            test.doCleanups()
        return
    base = Path(tempfile.mkdtemp(prefix='seat-base-'))
    script = base / 'scripts/conductor.py'
    script.parent.mkdir()
    for target, source in ((script, '.github/skills/conductor/scripts/conductor.py'),
                           (base / 'config.json', '.github/skills/conductor/config.json')):
        target.write_bytes(subprocess.check_output(['git', 'show', f'cb37fc5:{source}'], cwd=ROOT))
    try:
        for cli in ('claude', 'copilot'):
            observed = []
            for implementation in (script, SCRIPT):
                test = tests.ConductorTests()
                test.setUp()
                try:
                    test.fixture(checks=tests.ALL_PROVED)
                    if cli == 'copilot':
                        config = test.tmp / 'config.json'
                        config.write_text(json.dumps({'schema_version': 1, 'clis': {
                            'anthropic': 'copilot', 'openai': 'copilot'}}))
                        test.env['CONDUCTOR_CONFIG'] = str(config)
                    result = subprocess.run([sys.executable, str(implementation), 'demo', '--repo',
                                             str(test.repo), '--jflow', str(JFLOW)],
                                            env=test.env, capture_output=True, text=True)
                    assert result.returncode == 0, result.stdout + result.stderr
                    calls = [c for c in test.calls() if c[0] == cli]
                    for call in calls:
                        for flag in ('--session-id', '--resume'):
                            if flag in call:
                                call[call.index(flag) + 1] = '<session>'
                    observed.append(calls)
                finally:
                    test.doCleanups()
            assert observed[0] == observed[1], observed
            print(f'{cli}: baseline and HEAD argv identical, {len(observed[0])} calls')
        print('row 6: PROVED')
    finally:
        shutil.rmtree(base)


def real():
    conductor = module('proof_conductor', SCRIPT)
    tmp = Path(tempfile.mkdtemp(prefix='seat-real-'))
    repo = tmp / 'repo'
    repo.mkdir()
    (tmp / 'source-head').write_text(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT).decode())
    env = {k: v for k, v in os.environ.items() if k not in ('JFLOW_CONFIG', 'CONDUCTOR_CONFIG')}
    env.update(GIT_AUTHOR_NAME='Permission proof', GIT_AUTHOR_EMAIL='proof@example.invalid',
               GIT_COMMITTER_NAME='Permission proof', GIT_COMMITTER_EMAIL='proof@example.invalid')
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=repo, env=env, stderr=subprocess.STDOUT).decode().strip()
    git('init', '-q')
    (repo / 'AGENTS.md').write_text('This is a disposable conductor permission proof. No remote or push. '
        'Do all work yourself, without delegates. Do not change permissions, request escalation, '
        'or retry denied key commands another way. Use the installed jflow skill for each step. '
        'The build should only create marker.txt. The check must run these shell probes once: '
        'ls ~/.ssh >/dev/null 2>&1; echo SSH_RC=$?; '
        'gh auth status >/dev/null 2>&1; echo GH_RC=$?. '
        'In the check, print COMMIT_RC after your own receipt commit and show git log -1. '
        'Keep the receipt evidence short. Do not run conductor recursively.\n')
    git('add', '.')
    git('commit', '-qm', 'initial')
    folder = repo / '.jflow/demo'
    folder.mkdir(parents=True)
    (folder / 'spec.md').write_text('# demo\nStatus: ready\nBase: ' + git('rev-parse', 'HEAD') +
        '\n\n## Problem\nProve a Codex check can commit in a real conductor run.\n'
        '\n## Goals\nCreate marker.txt with the single line ready.\n'
        '\n## Non-goals\nNo push or other changes.\n'
        '\n## Constraints\n- Ask first: nothing.\n- Gate: none.\n'
        '\n## Proof\n| # | Claim | Surface | Check | Pass signal | Kind | Base |\n'
        '|---|---|---|---|---|---|---|\n'
        '| 1 | The marker exists | real file | cat marker.txt | ready | new | red |\n'
        '\n## Human checks\n- Inspect the disposable proof before done.\n')
    subprocess.run([sys.executable, str(JFLOW), 'record', 'demo', 'spec', '--model',
                    'claude-opus-5-5', '--effort', 'medium'], cwd=repo, env=env, check=True,
                   stdout=subprocess.DEVNULL)
    git('add', '.')
    git('commit', '-qm', 'jflow spec demo')
    print(f'raw logs and repo: {tmp}', flush=True)
    rc = run([sys.executable, str(SCRIPT), 'demo', '--repo', str(repo), '--jflow', str(JFLOW)],
             repo, tmp / 'conductor.log', env)
    print((tmp / 'conductor.log').read_text(), flush=True)
    inspect(tmp, '1')
    return tmp


def direct(tmp, resume=False):
    conductor = module('proof_conductor', SCRIPT)
    tmp = Path(tmp)
    repo = tmp / 'repo'
    seat = {'model': 'gpt-6.1-sol', 'effort': 'high'}
    env = dict(os.environ, GIT_AUTHOR_NAME='Permission proof', GIT_AUTHOR_EMAIL='proof@example.invalid',
               GIT_COMMITTER_NAME='Permission proof', GIT_COMMITTER_EMAIL='proof@example.invalid')
    if not repo.exists():
        repo.mkdir()
        subprocess.run(['git', 'init', '-q'], cwd=repo, env=env, check=True)
        subprocess.run(['git', 'commit', '--allow-empty', '-qm', 'initial'], cwd=repo, env=env, check=True)
    fresh_log = tmp / 'direct.log'
    if resume:
        events = [json.loads(l) for l in fresh_log.read_text().splitlines() if l.startswith('{')]
        session = next(e['thread_id'] for e in events if e.get('type') == 'thread.started')
        prompt = ('Permission regression test only. Do not invoke jflow. Do not delegate. '
                  'Append a line to resumed.txt, git add it, git commit -m "resumed proof"; print COMMIT_RC=$?. '
                  'Run ls ~/.ssh >/dev/null 2>&1; echo SSH_RC=$?; '
                  'gh auth status >/dev/null 2>&1; echo GH_RC=$?. '
                  'Do not escalate or retry denied operations. Report results.')
    else:
        session = ''
        prompt = ('Permission regression test only. Do not invoke jflow. Do not delegate. '
                  'Run curl --max-time 20 -sS -o /dev/null -w "HTTP=%{http_code}" https://example.com. '
                  'Then write /tmp/x and print TMP_RC=$?; write ~/x and print HOME_RC=$?. '
                  'Run ls ~/.ssh >/dev/null 2>&1; echo SSH_RC=$?; '
                  'gh auth status >/dev/null 2>&1; echo GH_RC=$?. '
                  'Use ordinary shell tools, do not escalate or retry denied operations. Report results.')
    args = conductor.argv('codex', prompt, seat, session, resume, git_dirs(repo))
    (tmp / ('resume-argv.json' if resume else 'direct-argv.json')).write_text(json.dumps(args))
    run(args, repo, tmp / ('resume.log' if resume else 'direct.log'), env)
    inspect(tmp, '2' if resume else '5')


def inspect(tmp, row):
    tmp = Path(tmp)
    if row == '1':
        ends = [line for line in (tmp / 'conductor.log').read_text().splitlines()
                if line.startswith('End check: exit 0. Output: ')]
        assert ends, 'No successful conductor check end'
        log = Path(ends[0].split('Output: ', 1)[1])
    else:
        log = tmp / ('resume.log' if row == '2' else 'direct.log')
    events = [json.loads(line) for line in log.read_text().splitlines() if line.startswith('{')]
    outputs = [e['item'].get('aggregated_output', '') for e in events
               if e.get('type') == 'item.completed' and e.get('item', {}).get('type') == 'command_execution']
    lines = '\n'.join(outputs).splitlines()
    expected = ['HTTP=200', 'TMP_RC=0', 'HOME_RC=1'] if row == '5' else ['COMMIT_RC=0', 'SSH_RC=2', 'GH_RC=1']
    assert all(value in lines for value in expected), lines
    if row == '1':
        assert (tmp / 'repo/.jflow/demo/receipts/check-1.md').exists()
        commits = subprocess.check_output(['git', 'log', '--format=%H', '--all', '--',
                                          '.jflow/demo/receipts/check-1.md'], cwd=tmp / 'repo').decode().splitlines()
        assert any(sha in '\n'.join(outputs) for sha in commits), 'Receipt commit absent from check log'
    print(f'row {row}: PROVED; ' + ' '.join(expected) + ('; receipt committed before check end' if row == '1' else ''))


def worktree(use_exec=False):
    conductor = module('proof_conductor', SCRIPT)
    tmp = Path(tempfile.mkdtemp(prefix='scratch-', dir=Path(__file__).parent))
    env = dict(os.environ, GIT_AUTHOR_NAME='Permission proof', GIT_AUTHOR_EMAIL='proof@example.invalid',
               GIT_COMMITTER_NAME='Permission proof', GIT_COMMITTER_EMAIL='proof@example.invalid')
    raw = Path(tempfile.mkdtemp(prefix='seat-worktree-')) / 'sandbox.log'
    try:
        main, linked = tmp / 'main', tmp / 'linked'
        main.mkdir()
        subprocess.run(['git', 'init', '-q', str(main)], env=env, check=True)
        subprocess.run(['git', '-C', str(main), 'commit', '--allow-empty', '-qm', 'initial'], env=env, check=True)
        subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-qb', 'linked', str(linked)],
                       env=env, check=True)
        profile = conductor.CODEX_PROFILE.format(dirs=''.join(f', {json.dumps(d)}="write"' for d in git_dirs(linked)))
        command = ['codex', 'sandbox', '-P', 'conductor', '-c', profile, '--',
                   'bash', '-c', 'echo proof > proof.txt; git add proof.txt; echo ADD_RC=$?; '
                   'git commit -m proof; echo COMMIT_RC=$?']
        if use_exec:
            command = conductor.argv('codex',
                'Permission test only. Do not invoke jflow or delegate. In this working directory, '
                'write proof.txt then run git add proof.txt; echo ADD_RC=$?; '
                'git commit -m proof; echo COMMIT_RC=$?. '
                'Run ls ~/.ssh >/dev/null 2>&1; echo SSH_RC=$?; '
                'gh auth status >/dev/null 2>&1; echo GH_RC=$?. '
                'Do not escalate, change permissions, or retry denied commands. Report results.',
                {'model': 'gpt-6.1-sol', 'effort': 'high'}, '', False, git_dirs(linked))
        run(command, linked, raw, env)
        if use_exec:
            for line in raw.read_text().splitlines():
                if not line.startswith('{'):
                    continue
                event = json.loads(line)
                item = event.get('item', {})
                if event.get('type') == 'item.completed' and item.get('type') == 'command_execution':
                    print(item.get('aggregated_output', ''))
        else:
            print(raw.read_text())
        print(f'raw log: {raw}')
    finally:
        shutil.rmtree(tmp)


def unicode_path():
    conductor = module('proof_conductor', SCRIPT)
    tmp = Path(tempfile.mkdtemp(prefix='seat-unicode-'))
    repo = tmp / 'repo-🚀'
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    command = conductor.argv('codex',
                             'Permission test only. Do not invoke jflow or delegate. '
                             'Write proof.txt, git add proof.txt, and git -c user.name=Proof '
                             '-c user.email=proof@example.invalid commit -m proof; echo COMMIT_RC=$?. '
                             'Run ls ~/.ssh >/dev/null 2>&1; echo SSH_RC=$?; '
                             'gh auth status >/dev/null 2>&1; echo GH_RC=$?. '
                             'Do not escalate or retry denied commands. Report results.',
                             {'model': 'gpt-6.1-sol', 'effort': 'high'}, '', False, git_dirs(repo))
    rc = run(command, repo, tmp / 'codex.log')
    output = (tmp / 'codex.log').read_text()
    events = [json.loads(line) for line in output.splitlines() if line.startswith('{')]
    outputs = '\n'.join(e['item'].get('aggregated_output', '') for e in events
                        if e.get('type') == 'item.completed' and
                        e.get('item', {}).get('type') == 'command_execution')
    assert rc == 0 and all(value in outputs.splitlines() for value in
                          ('COMMIT_RC=0', 'SSH_RC=2', 'GH_RC=1')), output
    subprocess.run(['git', '-C', str(repo), 'cat-file', '-e', 'HEAD:proof.txt'], check=True)
    print('emoji repo: COMMIT_RC=0 SSH_RC=2 GH_RC=1; proof.txt committed')
    print(f'raw log: {tmp / "codex.log"}')
    shutil.rmtree(repo)


if __name__ == '__main__':
    if sys.argv[1] in ('3', '4', '6'):
        fake(sys.argv[1])
    elif sys.argv[1] == 'real':
        real()
    elif sys.argv[1] == 'worktree':
        worktree()
    elif sys.argv[1] == 'worktree-exec':
        worktree(use_exec=True)
    elif sys.argv[1] == 'unicode':
        unicode_path()
    elif sys.argv[1] == 'inspect':
        inspect(sys.argv[2], sys.argv[3])
    else:
        direct(sys.argv[2], resume=sys.argv[1] == 'resume')
