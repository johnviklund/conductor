#!/usr/bin/env python3
"""Check-only fixtures. Raw evidence is kept outside the repository."""
import argparse
import ast
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / ".github/skills/conductor/scripts/tests"
OUT = Path("/tmp/conductor-drives-jflow-check-6")
OUT.mkdir(exist_ok=True)
spec = importlib.util.spec_from_file_location("conductor_tests", TESTS / "test_conductor.py")
tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tests)


def save(name, result):
    (OUT / (name + ".log")).write_text(result.stdout + result.stderr)


def proof():
    assert tests.JFLOW, "jflow must be installed; skips are not proof"
    assert tests.CLAUDE == "claude-opus-5.5", tests.CLAUDE
    rows = [
        ("1,7", "test_unattended_run_and_log"),
        ("2", "test_fix_resumes_builder"),
        ("3", "test_human_stops"),
        ("4", "test_answer_clears_only_its_point"),
        ("5", "test_fallback"),
        ("6", "test_failed_step_stops"),
        ("8", "test_copilot_for_both_vendors"),
    ]
    for row, name in rows:
        case = tests.ConductorTests(name)
        result = case.run()
        assert result.wasSuccessful(), (name, result.errors, result.failures)
        print("Rows " + row + ": PASS " + name, flush=True)
    for path in [TESTS.parent / "conductor.py", *TESTS.glob("*.py")]:
        tree = ast.parse(path.read_text())
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
        allowed = {"argparse", "datetime", "json", "os", "re", "subprocess", "sys", "tempfile",
                   "uuid", "pathlib", "pty", "shutil", "unittest", "conductor"}
        assert imports <= allowed, (path, imports - allowed)
    assert sys.version_info[:2] == (3, 9), sys.version
    print("Row 9: PASS Python " + sys.version.split()[0] + "; driver/tests import only stdlib and local conductor")


def old_router():
    result = subprocess.run(["rg", "-n", "workflow|next-step\\.py", str(TESTS.parent.parent / "SKILL.md"),
                             str(TESTS.parent), "-g", "*.py"], capture_output=True, text=True)
    save("row10", result)
    assert result.returncode == 1 and not result.stdout, result.stdout
    text = (TESTS.parent.parent / "SKILL.md").read_text()
    assert "jflow.py next SLUG --json" in text
    print("Row 10: PASS no workflow/next-step.py hits; skill describes jflow loop")


def fixture(**scenario):
    case = tests.ConductorTests()
    case.setUp()
    case.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]], **scenario)
    return case


def failed_fix():
    case = fixture(fail=["fix"])
    try:
        result = case.conduct()
        save("failed-fix", result)
        calls = case.calls()
        fixes = [c for c in calls if c[0] == "claude" and c[2].startswith("Fix ")]
        assert result.returncode == 1 and len(fixes) == 1, (result.returncode, calls)
        assert "boom" in result.stderr and "Resume failed" not in result.stdout
        print("FAILED-FIX: PASS exit=3 stops; fix starts=1; no fresh retry")
    finally:
        case.doCleanups()


def fallback_resume(same_vendor=False):
    case = tests.ConductorTests()
    case.setUp()
    primary = tests.CLAUDE
    fallback = {"model": "claude-sonnet-5.5" if same_vendor else "gpt-6.1-sol",
                "vendor": "anthropic" if same_vendor else "openai", "effort": "medium", "fallback": None}
    config = {"schema_version": 1, "seats": {"build": {
        "model": primary, "vendor": "anthropic", "effort": "medium", "fallback": fallback}},
        "other_vendor": {"model": "claude-opus-5.5", "vendor": "anthropic", "effort": "high", "fallback": None}}
    if same_vendor:
        config.pop("other_vendor")
    (case.tmp / "jflow.json").write_text(json.dumps(config))
    case.env["JFLOW_CONFIG"] = str(case.tmp / "jflow.json")
    case.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]], reject=[primary], fail_resume=True)
    # Reject the primary only for build. It becomes available by the time fix starts.
    fake = (TESTS / "fake_cli.py").read_text()
    fake = fake.replace('if model in scenario.get("reject", []):',
                        'if model in scenario.get("reject", []) and prompt.startswith("jflow build"):' )
    stub = case.tmp / "fake_cli.py"
    stub.write_text(fake)
    stub.chmod(0o755)
    for name in ("claude", "codex", "copilot"):
        (case.bin / name).unlink()
        (case.bin / name).symlink_to(stub)
    try:
        result = case.conduct()
        save("same-vendor-resume" if same_vendor else "fallback-resume", result)
        calls = case.calls()
        if same_vendor:
            resumed = next(i for i, call in enumerate(calls) if call[0] == "claude" and "--resume" in call)
            resume, fresh = calls[resumed:resumed + 2]
            resumed_model = resume[resume.index("--model") + 1]
            fresh_model = fresh[fresh.index("--model") + 1]
            assert resumed_model == fresh_model == fallback["model"], calls
            assert result.returncode == 0, result
            print("SAME-VENDOR: PASS builder=claude-sonnet-5.5; resume/fresh=claude-sonnet-5.5")
            return
        resumed = next(i for i, call in enumerate(calls) if call[:3] == ["codex", "exec", "resume"])
        fresh = calls[resumed + 1]
        assert fresh[:2] == ["codex", "exec"] and fresh[fresh.index("-m") + 1] == "gpt-6.1-sol", calls
        assert "could not be resumed" in fresh[-1], fresh
        print("FALLBACK-RESUME: PASS builder=gpt-6.1-sol; failed resume restarts gpt-6.1-sol")
    finally:
        case.doCleanups()


def no_answer():
    case = tests.ConductorTests()
    case.setUp()
    case.fixture(constraints="- Gate: deploy to staging", extra="\n## Human checks\n- confirm done\n",
                 checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
    try:
        assert case.conduct().returncode == 2
        result = case.conduct("--answer", "No, do not run the live steps")
        save("negative-answer", result)
        notes = (case.repo / ".jflow/demo/notes.md").read_text()
        live = [c for c in case.calls() if c[0] == "claude" and c[2].startswith("Run the live")]
        assert 'Yes: gate · "No, do not run the live steps"' in notes and len(live) == 1, (notes, live)
        print("NEGATIVE-ANSWER: explicit refusal committed as Yes: gate; live step started=1, expected=0")
    finally:
        case.doCleanups()


def answers():
    """Attack all wait points through both input paths, beyond the gate proof row."""
    total = 0
    for point in ("approach", "gate", "done"):
        for terminal in (False, True):
            for words in ("yes, but wait", " yes please ", "YES\u200b", "n", "\t", " \tYeS\t ", " Y "):
                case = tests.ConductorTests()
                case.setUp()
                approved = words.strip().lower() in ("yes", "y")
                try:
                    constraints = {"approach": "- Ask first: choose an approach",
                                   "gate": "- Gate: local live step", "done": ""}[point]
                    checks = [["PROVED", "WAITING"], ["PROVED", "PROVED"]] if point == "gate" else [["PROVED", "PROVED"]]
                    case.fixture(constraints=constraints, checks=checks,
                                 extra="\n## Human checks\n- human checks the result\n")
                    notes = case.repo / ".jflow/demo/notes.md"
                    if point == "approach":
                        notes.write_text("## Approach\nUse a local fixture.\n")
                        case.git("add", str(notes))
                        case.git("commit", "-qm", "posted approach")
                    stopped = case.conduct()
                    assert stopped.returncode == 2 and "Yes: " + point in stopped.stdout, stopped
                    before = case.git("rev-parse", "HEAD")
                    calls = case.calls()
                    old_notes = notes.read_text() if notes.exists() else ""
                    # A second empty line refuses any later wait point instead of leaving the pseudo-terminal waiting.
                    typed = words + "\n" if approved else words
                    result = case.conduct(typed=typed) if terminal else case.conduct("--answer", words)
                    save("answer-" + str(total), result)
                    if approved:
                        assert result.returncode == (0 if point == "done" else 2), result
                        assert [r["point"] for r in case.lines("answer")] == [point]
                        approval = case.git("log", "--format=%H", "--grep", "Yes: " + point).splitlines()
                        assert len(approval) == 1, approval
                        assert case.git("show", "--format=", "--name-only", approval[0]) == ".jflow/demo/notes.md"
                        assert ('Yes: ' + point + ' · "' + words.strip() + '"') in notes.read_text()
                        assert len(case.calls()) > len(calls)
                        if point != "done":
                            assert "Yes: done" in result.stdout and "Yes: done" not in notes.read_text()
                    else:
                        assert result.returncode == 2 and "Not approved" in result.stdout, result
                        assert case.calls() == calls and case.lines("answer") == []
                        assert (notes.read_text() if notes.exists() else "") == old_notes
                        assert case.git("diff", "--name-only", before, "HEAD") == ".jflow/demo/run.jsonl"
                    total += 1
                finally:
                    case.doCleanups()
        print("ANSWERS: PASS " + point + "; CLI and terminal; refusals start no step; only yes/y approves", flush=True)
    print("ANSWERS: PASS " + str(total) + " cases; approvals commit notes alone and clear only their point")


def logged_session_text():
    """A Codex tool event quotes an expected missing-session error, then the running step fails."""
    case = tests.ConductorTests()
    case.setUp()
    config = {"schema_version": 1, "seats": {"build": {
        "model": "gpt-6.1-sol", "vendor": "openai", "effort": "medium", "fallback": None}}}
    (case.tmp / "jflow.json").write_text(json.dumps(config))
    case.env["JFLOW_CONFIG"] = str(case.tmp / "jflow.json")
    case.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
    fake = (TESTS / "fake_cli.py").read_text()
    marker = 'if name == "codex":\n    print(json.dumps({"type": "thread.started", "thread_id": session}))'
    replacement = '''if step == "fix" and resume:
    print(json.dumps({"type": "item.completed", "item": {"type": "command_execution",
          "command": "python3 test_resume_errors.py", "aggregated_output": "No conversation found with session ID: fixture-id", "exit_code": 0}}))
    print(json.dumps({"type": "error", "message": "transport disconnected after the commit"}))
    sys.exit(3)
''' + marker
    assert marker in fake
    stub = case.tmp / "fake_cli.py"
    stub.write_text(fake.replace(marker, replacement))
    stub.chmod(0o755)
    for name in ("claude", "codex", "copilot"):
        (case.bin / name).unlink()
        (case.bin / name).symlink_to(stub)
    try:
        result = case.conduct()
        save("logged-session-text", result)
        fixes = [c for c in case.calls() if c[0] == "codex" and c[-1].startswith("Fix ")]
        commits = case.git("log", "--format=%s").splitlines().count("fake fix")
        assert len(fixes) == commits == 1 and result.returncode == 1, (result, fixes, commits)
        print("LOGGED-TEXT: PASS tool output quotes No conversation found; exit=3 after commit; fix commits=1; stopped")
    finally:
        case.doCleanups()


def plain_session_text():
    """Copilot's default text output can quote a missing-session line before a step fails."""
    case = tests.ConductorTests()
    case.setUp()
    (case.tmp / "conductor.json").write_text(json.dumps({"schema_version": 1, "clis": {
        "anthropic": "copilot", "openai": "copilot"}}))
    case.env["CONDUCTOR_CONFIG"] = str(case.tmp / "conductor.json")
    case.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
    fake = (TESTS / "fake_cli.py").read_text()
    marker = 'run = Path(".jflow") / slug'
    replacement = '''if step == "fix" and resume:
    Path("partial-fix.txt").write_text("uncommitted edit before transport failure\\n")
    print("The resume rejection test returned this expected error:")
    print("Error: No session, task, or name matched 'fixture-id'.")
    print("Error: transport disconnected before committing")
    sys.exit(3)
''' + marker
    assert marker in fake
    stub = case.tmp / "fake_cli.py"
    stub.write_text(fake.replace(marker, replacement))
    stub.chmod(0o755)
    for name in ("claude", "codex", "copilot"):
        (case.bin / name).unlink()
        (case.bin / name).symlink_to(stub)
    try:
        result = case.conduct()
        save("plain-session-text", result)
        fixes = [c for c in case.calls() if c[0] == "copilot" and c[2].startswith("Fix ")]
        commits = case.git("log", "--format=%s").splitlines().count("fake fix")
        assert result.returncode == 1 and len(fixes) == 1 and commits == 0, (result, fixes, commits)
        assert "Resume failed" not in result.stdout and (case.repo / "partial-fix.txt").exists()
        print("PLAIN-TEXT: PASS Copilot fix exits 3 after an edit and quoted session error; starts=1; exit=1; no fresh retry")
    finally:
        case.doCleanups()


def dirty_session_text():
    """A user resumes a stopped run with a tracked file already modified."""
    case = fixture(fail=["fix"])
    try:
        (case.tmp / "conductor.json").write_text(json.dumps({"schema_version": 1, "clis": {
            "anthropic": "copilot", "openai": "copilot"}}))
        case.env["CONDUCTOR_CONFIG"] = str(case.tmp / "conductor.json")
        assert case.conduct().returncode == 1
        before_calls = len(case.calls())
        (case.repo / "app.py").write_text("# user's uncommitted draft\n")
        scenario = {"checks": [["BROKEN", "PROVED"], ["PROVED", "PROVED"]], "exit": {"fix": {
            "commit": False, "edit": True,
            "text": "Error: No session, task, or name matched 'fixture-id'.\nTransport disconnected after test output"}}}
        (case.tmp / "scenario.json").write_text(json.dumps(scenario))
        result = case.conduct()
        save("dirty-session-text", result)
        fixes = [call for call in case.calls()[before_calls:] if call[0] == "copilot" and call[2].startswith("Fix ")]
        assert result.returncode == 1 and len(fixes) == 1, (result, fixes)
        assert "Resume failed" not in result.stdout
        assert (case.repo / "app.py").read_text() == "# half done\n"
        print("DIRTY-TEXT: PASS fix changes already-dirty app.py and exits 3; starts=1; exit=1; no fresh retry")
    finally:
        case.doCleanups()


def dirty_resume_states():
    """Vary the dirty starting state around the new resume guard."""
    for cli in ("claude", "codex", "copilot"):
        for state in ("clean", "unstaged", "staged", "untracked"):
            case = fixture(fail=["fix"])
            try:
                (case.tmp / "conductor.json").write_text(json.dumps({"schema_version": 1, "clis": {
                    "anthropic": cli, "openai": cli}}))
                case.env["CONDUCTOR_CONFIG"] = str(case.tmp / "conductor.json")
                assert case.conduct().returncode == 1
                before_calls = len(case.calls())
                if state in ("unstaged", "staged"):
                    (case.repo / "app.py").write_text("# user's draft\n")
                    if state == "staged":
                        case.git("add", "app.py")
                elif state == "untracked":
                    (case.repo / "draft.txt").write_text("user's draft\n")
                (case.tmp / "scenario.json").write_text(json.dumps({
                    "checks": [["BROKEN", "PROVED"], ["PROVED", "PROVED"]], "fail_resume": True}))
                result = case.conduct()
                save("resume-" + cli + "-" + state, result)
                calls = case.calls()[before_calls:]
                if state == "clean":
                    assert result.returncode == 0 and "Resume failed" in result.stdout, (result, calls)
                else:
                    assert result.returncode == 1 and len(calls) == 1, (result, calls)
                    assert "Resume failed" not in result.stdout
                    path = case.repo / ("draft.txt" if state == "untracked" else "app.py")
                    assert "user's draft" in path.read_text()
                print("RESUME-STATE: PASS " + cli + " " + state, flush=True)
            finally:
                case.doCleanups()


def live():
    """Real sessions; invoke only with the human's authorization."""
    trial = Path(tempfile.mkdtemp(prefix="real-trial-", dir=str(OUT)))
    repo = trial / "repo"
    repo.mkdir()
    real_bin = trial / "bin"
    real_bin.mkdir()
    for name, binary in {
        "claude": "/home/john/.local/share/mise/installs/claude/2.1.321/claude",
        "codex": "/home/john/.local/share/mise/installs/codex/0.167.0/bin/codex",
    }.items():
        (real_bin / name).symlink_to(binary)
    env = dict(os.environ, PATH=str(real_bin) + os.pathsep + os.environ["PATH"],
               GIT_AUTHOR_NAME="Conductor trial", GIT_AUTHOR_EMAIL="trial@example.invalid",
               GIT_COMMITTER_NAME="Conductor trial", GIT_COMMITTER_EMAIL="trial@example.invalid")
    env.pop("JFLOW_CONFIG", None)
    env.pop("CONDUCTOR_CONFIG", None)

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, env=env,
                              capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    (repo / "README.md").write_text("Disposable conductor trial. No remote.\n")
    (repo / "AGENTS.md").write_text(
        "# Local trial\nThis is a disposable trial with no remote. Keep all work local. "
        "For jflow done, finish after local verification and commit; skip the push and remote scan. "
        "Use the installed jflow skill for each step.\n\n"
        "## Verification\nRun `python3 hello.py` and expect exactly `hello` on stdout.\n")
    git("add", "-A")
    git("commit", "-q", "-m", "trial base")
    base = git("rev-parse", "HEAD")
    run = repo / ".jflow/trial"
    run.mkdir(parents=True)
    (run / "spec.md").write_text(
        "# trial\nStatus: ready\nBase: " + base + "\n\n"
        "## Problem\nThe repo has no greeting program.\n\n"
        "## Goals\nCreate hello.py that prints hello followed by one newline.\n\n"
        "## Constraints\n- Ask first: none\n- Gate: none\n\n"
        "## Proof\n| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | Greeting works | terminal | python3 hello.py | stdout is exactly hello and one newline; exit 0 | new | red |\n")
    seats = {step: {"model": "claude-opus-5-5", "vendor": "anthropic", "effort": "medium", "fallback": None}
             for step in ("build", "done")}
    (repo / ".jflow/config.json").write_text(json.dumps({"schema_version": 1, "seats": seats}) + "\n")
    git("add", "-A")
    git("commit", "-q", "-m", "trial spec")
    assert git("remote") == ""
    print("Real trial: " + str(repo), flush=True)
    result = subprocess.run([sys.executable, str(TESTS.parent / "conductor.py"), "trial", "--repo", str(repo),
                             "--jflow", tests.JFLOW], env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True)
    save("row11", result)
    print(result.stdout, end="", flush=True)
    print(result.stderr, end="", file=sys.stderr, flush=True)
    if result.returncode:
        print("Row 11: trial stopped with exit " + str(result.returncode), flush=True)
        raise SystemExit(result.returncode)
    next_result = subprocess.run([sys.executable, tests.JFLOW, "next", "trial", "--json", "--repo", str(repo)],
                                 check=True, capture_output=True, text=True, env=env)
    assert json.loads(next_result.stdout)["step"] is None, next_result.stdout
    assert list((run / "receipts").glob("check-*.md"))
    records = [json.loads(line) for line in (run / "run.jsonl").read_text().splitlines()]
    starts = [r for r in records if r.get("step") == "conductor" and r.get("event") == "start"]
    assert {r["cli"] for r in starts} == {"claude", "codex"}, starts
    assert git("remote") == "" and git("status", "--porcelain") == ""
    print("Row 11: PASS real claude/codex; next.step=null; receipt and conductor records exist; clean repo; no remote")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=["proof", "router", "failed-fix", "fallback-resume", "same-vendor-resume", "logged-session-text", "plain-session-text", "dirty-session-text", "dirty-resume-states", "negative-answer", "answers", "live"])
    args = parser.parse_args()
    {"proof": proof, "router": old_router, "failed-fix": failed_fix,
     "fallback-resume": fallback_resume, "same-vendor-resume": lambda: fallback_resume(True),
     "logged-session-text": logged_session_text, "plain-session-text": plain_session_text,
     "dirty-session-text": dirty_session_text, "dirty-resume-states": dirty_resume_states,
     "negative-answer": no_answer, "answers": answers, "live": live}[args.case]()
