#!/usr/bin/env python3
"""Check the approved proof rows using real conductor/jflow in disposable repos."""
import argparse
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / '.github/skills/conductor/scripts/tests'
spec = importlib.util.spec_from_file_location('conductor_proof_tests', TESTS / 'test_conductor.py')
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
ARTIFACTS = Path(tempfile.mkdtemp(prefix='headless-proof-'))


class Case(t.ConductorTests):
    def conduct(self, *args, typed=None):
        result = super().conduct(*args, typed=typed)
        record = {'args': args, 'typed': typed, 'exit': result.returncode,
                  'stdout': result.stdout, 'stderr': result.stderr, 'calls': self.calls()}
        with (ARTIFACTS / 'runs.jsonl').open('a') as stream:
            stream.write(json.dumps(record) + '\n')
        return result


@contextmanager
def case():
    c = Case()
    c.setUp()
    try:
        yield c
    finally:
        c.doCleanups()


def row1():
    with case() as c:
        c.test_answer_clears_only_its_point()
    print('PROVED row 1: flag YES and terminal y clear only gate; live/check-2 run; exit 2 at done')


def row2():
    with case() as c:
        c.test_unattended_run_and_log()
    # Exercise fix and live prompts too, beyond the straight build/check/done run.
    for scenario in ('fix', 'live'):
        with case() as c:
            if scenario == 'fix':
                c.fixture(checks=[['BROKEN', 'PROVED'], ['PROVED', 'PROVED']])
                c.assertEqual(c.conduct().returncode, 0)
            else:
                c.gate_fixture()
                c.assertEqual(c.conduct('--answer', 'yes').returncode, 2)
            for call in c.calls():
                prompt = call[-1] if call[0] == 'codex' else call[2]
                if prompt.startswith('jflow done demo'):
                    notice = [line for line in prompt.splitlines()[1:] if line.strip()]
                    c.assertEqual(len(notice), 1)
                    c.assertIn('unattended', notice[0])
                else:
                    c.assertNotIn('unattended', prompt)
    print('PROVED row 2: done alone receives the one-line unattended notice, including fix/live flows')


def row3():
    for args, typed in ((('--answer', 'yes'), None), ((), 'y')):
        with case() as c:
            c.fixture(checks=t.ALL_PROVED, propose=True)
            first = c.conduct()
            c.assertEqual(first.returncode, 2, first.stderr)
            c.assertIn('approve the proposed edits', first.stdout.lower())
            c.assertIn('Status: ready', (c.repo / '.jflow/demo/spec.md').read_text())
            c.assertIn('## Proposed edits', c.notes())
            c.assertEqual(c.next_step()['wait_point'], 'edits')
            second = c.conduct(*args, typed=typed)
            c.assertEqual(second.returncode, 0, second.stderr)
            sha = c.git('log', '--format=%H', '--grep', 'Yes: edits')
            c.assertEqual(c.git('show', '--format=', '--name-only', sha), '.jflow/demo/notes.md')
            c.assertRegex(c.git('show', '--format=', sha), r'\n\+Yes: edits · "(yes|y)" · \d{4}-\d\d-\d\d$')
            build, _, first_done, done = c.calls()
            c.assertEqual(done[done.index('--resume') + 1], build[build.index('--session-id') + 1])
            c.assertIn('Status: done', (c.repo / '.jflow/demo/spec.md').read_text())
    print('PROVED row 3: proposals stop ready at edits; flag yes and terminal y resume done to exit 0')


def row4():
    with case() as c:
        c.test_refusal_records_nothing()
    print('PROVED row 4: 24 refusal cases exit 2; no new CLI calls, Yes lines or answer events')


def row5():
    with case() as c:
        c.test_answer_without_wait_point()
    print('PROVED row 5: ready and BLOCKED runs reject --answer yes with exit 1 and no writes/calls')


def row6():
    with case() as c:
        c.test_approach()
    print('PROVED row 6: approach stops at exit 2; approval commits notes alone and finishes at exit 0')


def row7():
    text = (ROOT / '.github/skills/conductor/SKILL.md').read_text()
    section = text.split('## Answer a wait point\n', 1)[1].split('\n## ', 1)[0]
    assert 'add a `Yes: POINT' not in section
    assert all('`' + point + '`' in section for point in ('approach', 'gate', 'done', 'edits'))
    print('PROVED row 7: wait-point instructions list approach/gate/done/edits and omit stale wording')


def row8():
    names = ('unattended_run_and_log', 'fix_resumes_builder', 'fallback', 'builder_on_fallback',
             'failed_step_stops', 'copilot_for_both_vendors', 'done_seat_on_other_vendor',
             'codex_profile', 'codex_profile_in_linked_worktree', 'old_codex_stops')
    suite = unittest.TestSuite(Case('test_' + name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.wasSuccessful() and result.testsRun == 10 and not result.skipped
    print('PROVED row 8: all 10 non-wait-point methods pass with 0 failures and 0 errors')


def eof():
    for point in ('approach', 'gate', 'done', 'edits'):
        with case() as c:
            if point == 'approach':
                c.fixture(constraints='- Ask first: schema', checks=t.ALL_PROVED)
                (c.repo / '.jflow/demo/notes.md').write_text('## Approach\nAdd a column.\n')
                c.git('add', '-A')
                c.git('commit', '-q', '-m', 'approach')
                c.assertEqual(c.conduct().returncode, 2)
            elif point == 'edits':
                c.edits_fixture()
            else:
                c.gate_fixture()
                if point == 'done':
                    c.assertEqual(c.conduct('--answer', 'yes').returncode, 2)
            c.assertEqual(c.next_step()['wait_point'], point)
            head, calls, notes = c.git('rev-parse', 'HEAD'), c.calls(), c.notes()
            answers, stops = c.lines('answer'), c.lines('stop')
            result = c.conduct(typed='\x04')
            c.assertEqual(result.returncode, 2, result.stderr)
            c.assertIn('Not approved', result.stdout)
            c.assertEqual(result.stderr, '')
            c.assertEqual(c.calls(), calls)
            c.assertEqual(c.notes(), notes)
            c.assertEqual(c.lines('answer'), answers)
            c.assertEqual(len(c.lines('stop')), len(stops) + 1)
            c.assertEqual(c.lines('stop')[-1]['exit'], 2)
            c.assertEqual(c.git('diff', '--name-only', head, 'HEAD'), '.jflow/demo/run.jsonl')
    print('PROVED EOF: Ctrl-D at all four wait points exits 2, logs refusal, and preserves notes and CLI calls')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('row', choices=[str(n) for n in range(1, 9)] + ['eof'])
    args = parser.parse_args()
    print('Artifacts:', ARTIFACTS, flush=True)
    (eof if args.row == 'eof' else globals()['row' + args.row])()
