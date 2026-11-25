#!/usr/bin/env python3
"""Checker proofs using fake services and the installed, real jflow implementation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / '.github/skills/conductor/scripts/tests'
sys.path.insert(0, str(TESTS))
import test_conductor as harness

RAW = Path(tempfile.mkdtemp(prefix='conductor-github-check-'))
CASES = []


def fixture(**kwargs):
    t = harness.ConductorTests()
    t.setUp()
    CASES.append(t)
    t.gh_fixture(**kwargs)
    wrapper = t.tmp / 'jflow-proxy.py'
    wrapper.write_text(
        'import json, runpy, sys\nfrom pathlib import Path\n'
        f'with open({str(t.tmp / "jflow-argv.jsonl")!r}, "a") as f: '
        'f.write(json.dumps(sys.argv[1:]) + "\\n")\n'
        f'sys.path.insert(0, {str(Path(harness.JFLOW).parent)!r})\n'
        f'runpy.run_path({harness.JFLOW!r}, run_name="__main__")\n')
    t.proxy = wrapper
    return t


def run(t, expected=0, target='#3', args=(), typed=None):
    result = t.conduct('--jflow', str(t.proxy), *args, typed=typed, target=target)
    with (RAW / 'stdout.txt').open('a') as f:
        f.write(f'CASE {t.tmp} target={target!r} args={args!r} typed={typed!r}\n')
        f.write(result.stdout + result.stderr)
    assert result.returncode == expected, (result.returncode, expected, result.stdout, result.stderr)
    return result


def clean(t, ident='3'):
    gitdir = Path(t.git('rev-parse', '--path-format=absolute', '--git-dir'))
    log = gitdir / 'jflow' / ident / 'conductor.jsonl'
    lines = t.assert_gh_clean(log)
    assert lines[-1]['event'] == 'stop'
    assert not t.git('ls-files', '*conductor.jsonl')
    return lines


def notes(t):
    path = t.tmp / 'jflow-argv.jsonl'
    return [a for a in map(json.loads, path.read_text().splitlines()) if a[0] == 'note']


def gate():
    return fixture(private=False, constraints='- Gate: deploy to staging',
                   checks=[['PROVED', 'WAITING'], ['PROVED', 'PROVED']])


def row1():
    t = gate()
    result = run(t, 2)
    assert 'posts a Yes: gate line to the pull request on GitHub' in result.stdout
    run(t, args=('--answer', 'yes'))
    assert [c[0] for c in t.calls()] == ['claude', 'codex', 'claude', 'codex', 'claude']
    assert [n for n in t.notes_posted() if n.startswith('Yes: gate')]
    assert [l['exit'] for l in clean(t) if l['event'] == 'stop'] == [2, 0]
    assert '--confirmed' in notes(t)[0]
    print('row 1 PROVED: gate exit 2; approval exit 0; build/check/live/check/done; external log; clean tree')


def row2():
    for mode in ('linked URL', 'git config', 'JFLOW_CONFIG'):
        target = '#3' if mode == 'linked URL' else 'demo'
        t = fixture(target=target, checks=harness.ALL_PROVED)
        if mode == 'linked URL':
            t.git('worktree', 'add', '-qb', 'linked', str(t.tmp / 'linked'))
            t.repo = t.tmp / 'linked'
            target = 'https://github.com/o/r/issues/3'
        elif mode == 'git config':
            t.git('config', 'jflow.mode', 'github')
        else:
            config = t.tmp / 'jflow.json'
            config.write_text(json.dumps({'schema_version': 1, 'mode': 'github'}))
            t.env['JFLOW_CONFIG'] = str(config)
        run(t, target=target)
        clean(t, '3' if mode == 'linked URL' else 'demo')
        assert len(list(t.tmp.rglob('conductor.jsonl'))) == 1
    print('row 2 PROVED: linked URL, git config slug, JFLOW_CONFIG slug all exit 0; one external log; clean tree')


def row3():
    for args, typed in ((('--answer', 'yes'), None), ((), 'y')):
        t = gate()
        run(t, 2)
        for refuse_args, refuse_typed in ((('--answer', 'no'), None), ((), 'n')):
            result = run(t, 2, args=refuse_args, typed=refuse_typed)
            assert 'Not approved' in result.stdout
            assert notes(t) == [] and t.notes_posted() == []
        run(t, args=args, typed=typed)
        approval = [a for a in notes(t) if '--confirmed' in a and a[1] == '#3']
        assert approval
        yes = [n for n in t.notes_posted() if n.startswith('Yes: gate')]
        assert len(yes) == 1
        clean(t)
    print('row 3 PROVED: public repo no/n exit 2 and zero note calls; yes/y post one Yes: gate using --confirmed')


def row4():
    for fail_resume in (False, True):
        t = fixture(checks=[['BROKEN', 'PROVED'], ['PROVED', 'PROVED']], fail_resume=fail_resume)
        run(t)
        build, _, fix, *rest = t.calls()
        build_id = build[build.index('--session-id') + 1]
        assert fix[fix.index('--resume') + 1] == build_id
        lines = clean(t)
        assert build_id == next(l['session_id'] for l in lines if l['event'] == 'end')
        if fail_resume:
            fresh = rest[0]
            assert 'could not be resumed' in fresh[2] and 'jflow.py note' in fresh[2]
            assert 'notes.md' not in fresh[2] and 'spec.md' not in fresh[2]
            assert fresh[fresh.index('--model') + 1] == build[build.index('--model') + 1]
            assert fresh[fresh.index('--session-id') + 1] != build_id
    print('row 4 PROVED: fix resumes logged builder; failed resume takes over on same model with GitHub note prompt')


def row5():
    t = fixture(checks=harness.ALL_PROVED)
    run(t)
    profile = next(a for c in t.calls() for a in c if a.startswith('permissions.conductor='))
    assert '"~/.ssh"="deny"' in profile and '~/.config/gh' not in profile
    clean(t)
    local = harness.ConductorTests()
    local.setUp()
    CASES.append(local)
    local.fixture(checks=harness.ALL_PROVED)
    result = local.conduct()
    assert result.returncode == 0, result.stderr
    profile = next(a for c in local.calls() for a in c if a.startswith('permissions.conductor='))
    assert '"~/.ssh"="deny"' in profile and '"~/.config/gh"="deny"' in profile
    print('row 5 PROVED: both modes deny ssh; only local mode denies gh')


def row6():
    for expected, scenario in ((0, {}), (2, {'checks': [['PROVED', 'BLOCKED']]}), (1, {'fail': ['build']})):
        t = fixture(**dict({'checks': harness.ALL_PROVED}, **scenario))
        run(t, expected)
        assert clean(t)[-1]['exit'] == expected
    print('row 6 PROVED: exit 0/2/1 leave clean tree, no .jflow or log commit, and external stop event')


def attack():
    for point in ('approach', 'done', 'edits'):
        t = fixture(checks=harness.ALL_PROVED, propose=point == 'edits',
                    constraints='- Ask first: schema' if point == 'approach' else '')
        state_path = t.tmp / 'gh.json'
        state = json.loads(state_path.read_text())
        if point == 'done':
            state['comments']['3'][0]['body'] += '\n## Human checks\n- check the result\n'
        if point == 'approach':
            state['pulls'] = [{'number': 7, 'head': 'jflow/3'}]
            state['comments']['7'] = [{'id': 2, 'created_at': '2026-01-01T00:01:00Z',
                'user': {'login': 'me'}, 'body': '<!-- jflow:notes v1 sha=' + t.git('rev-parse', 'HEAD')
                + ' -->\n## Approach\nAdd a column.\n'}]
        state_path.write_text(json.dumps(state))
        result = run(t, 2)
        assert f'Yes: {point}' in result.stdout
        run(t, args=('--answer', 'yes'))
        assert any(n.startswith(f'Yes: {point}') for n in t.notes_posted())
        clean(t)
        print(f'attack {point}: exit 2 then 0, correct Yes note, clean tree')
    for cli in ('codex', 'copilot'):
        t = fixture(checks=[['BROKEN', 'PROVED'], ['PROVED', 'PROVED']], fail_resume=True)
        config = t.tmp / 'jflow.json'
        config.write_text(json.dumps({'schema_version': 1, 'different_vendors': False, 'seats': {
            'build': {'model': 'gpt-6.1-sol', 'vendor': 'openai', 'effort': 'medium', 'fallback': None}}}))
        t.env['JFLOW_CONFIG'] = str(config)
        if cli == 'copilot':
            config = t.tmp / 'conductor.json'
            config.write_text(json.dumps({'schema_version': 1, 'clis': {'anthropic': cli, 'openai': cli}}))
            t.env['CONDUCTOR_CONFIG'] = str(config)
        run(t)
        clean(t)
        print(f'attack {cli}: GitHub build/check/fix/takeover/done exit 0, clean tree')
    t = fixture(checks=harness.ALL_PROVED, noop=['build'])
    run(t, 1)
    clean(t)
    print('attack noop: stops exit 1, clean tree')


def relative_config():
    t = fixture(target='demo', checks=harness.ALL_PROVED)
    (t.tmp / 'jflow.json').write_text(json.dumps({'schema_version': 1, 'mode': 'github'}))
    t.env['JFLOW_CONFIG'] = 'jflow.json'
    before = subprocess.run([sys.executable, harness.JFLOW, 'next', 'demo', '--json', '--repo', str(t.repo)],
                            cwd=t.tmp, env=t.env, capture_output=True, text=True)
    assert before.returncode == 0, before.stderr
    assert json.loads(before.stdout)['step'] == 'build'
    child = subprocess.run([sys.executable, harness.JFLOW, 'record', 'demo', 'build', '--model', 'claude-opus-5-5',
                            '--effort', 'medium', '--confirmed'], cwd=t.repo, env=t.env,
                           capture_output=True, text=True)
    assert child.returncode == 1 and 'spec.md' in child.stderr, child.stderr
    result = subprocess.run([sys.executable, str(TESTS.parent / 'conductor.py'), 'demo', '--repo', str(t.repo)],
                            cwd=t.tmp, env=t.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    (RAW / 'stdout.txt').write_text(before.stdout + child.stderr + result.stdout + result.stderr)
    assert result.returncode == 0, (result.stdout, result.stderr)
    clean(t, 'demo')
    print('relative-config PROVED: parent next=build; conductor exits 0; child steps retain GitHub mode; clean tree')


def config_paths():
    for name in ('spaces', 'parent', 'symlink-parent', 'absolute-symlink-parent', 'shadowed-symlink-parent'):
        t = fixture(target='demo', checks=harness.ALL_PROVED)
        if name == 'spaces':
            folder = t.tmp / 'config folder'
            folder.mkdir()
            config = folder / 'jflow.json'
            relative = 'config folder/jflow.json'
        elif name == 'parent':
            (t.tmp / 'config').mkdir()
            config = t.tmp / 'jflow.json'
            relative = 'config/../jflow.json'
        else:
            folder = t.tmp / 'actual'
            (folder / 'nested').mkdir(parents=True)
            (t.tmp / 'link').symlink_to(folder / 'nested', target_is_directory=True)
            config = folder / 'jflow.json'
            relative = 'link/../jflow.json'
            if name == 'absolute-symlink-parent':
                relative = str(t.tmp) + '/' + relative
            if name == 'shadowed-symlink-parent':
                # A lexical collapse would select this valid, but wrong, file.
                (t.tmp / 'jflow.json').write_text(json.dumps({'schema_version': 1, 'mode': 'jflow'}))
        config.write_text(json.dumps({'schema_version': 1, 'mode': 'github'}))
        t.env['JFLOW_CONFIG'] = relative
        before = subprocess.run([sys.executable, harness.JFLOW, 'next', 'demo', '--json', '--repo', str(t.repo)],
                                cwd=t.tmp, env=t.env, capture_output=True, text=True)
        assert before.returncode == 0, before.stderr
        assert json.loads(before.stdout)['step'] == 'build'
        result = t.conduct(target='demo', cwd=t.tmp)
        with (RAW / 'stdout.txt').open('a') as f:
            f.write(f'{name}: {before.stdout}{result.stdout}{result.stderr}')
        assert result.returncode == 0, (result.stdout, result.stderr)
        clean(t, 'demo')
        print(f'config-paths {name}: exit 0; clean GitHub-mode run')


def local_config_path():
    t = harness.ConductorTests()
    t.setUp()
    CASES.append(t)
    t.fixture(checks=harness.ALL_PROVED)
    t.git('config', 'jflow.mode', 'github')
    (t.tmp / 'actual/nested').mkdir(parents=True)
    (t.tmp / 'link').symlink_to(t.tmp / 'actual/nested', target_is_directory=True)
    (t.tmp / 'actual/jflow.json').write_text(json.dumps({
        'schema_version': 1, 'mode': 'jflow', 'different_vendors': False, 'seats': {
            'build': {'model': 'gpt-6.1-sol', 'vendor': 'openai', 'effort': 'medium', 'fallback': None}}}))
    t.env['JFLOW_CONFIG'] = 'link/../jflow.json'
    result = t.conduct(cwd=t.tmp)
    (RAW / 'stdout.txt').write_text(result.stdout + result.stderr)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert [c[0] for c in t.calls()] == ['codex', 'codex', 'codex']
    assert t.git('status', '--porcelain') == ''
    assert not list((t.repo / '.git').rglob('conductor.jsonl'))
    assert t.lines('stop')[-1]['exit'] == 0
    print('local-config PROVED: symlink-parent config overrides git github mode and selects Codex; children retain config; clean tree')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    select = parser.add_mutually_exclusive_group(required=True)
    select.add_argument('--row', type=int, choices=range(1, 7))
    select.add_argument('--attack', action='store_true')
    select.add_argument('--relative-config', action='store_true')
    select.add_argument('--config-paths', action='store_true')
    select.add_argument('--local-config-path', action='store_true')
    args = parser.parse_args()
    print(f'Raw evidence: {RAW}')
    try:
        if args.local_config_path:
            local_config_path()
        elif args.config_paths:
            config_paths()
        elif args.relative_config:
            relative_config()
        elif args.attack:
            attack()
        else:
            globals()[f'row{args.row}']()
    finally:
        for n, t in enumerate(CASES):
            for name in ('argv.jsonl', 'jflow-argv.jsonl', 'gh.json', 'scenario.json'):
                path = t.tmp / name
                if path.exists():
                    (RAW / f'{n}-{name}').write_bytes(path.read_bytes())
            t.doCleanups()
