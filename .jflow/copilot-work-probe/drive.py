"""Rerun this spec's linked-worktree, argv comparison, and CLI error checks."""

import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SKILL = ".github/skills/conductor"
BASE = "b0c8bbd"
PROBE = "copilot-probe"
TESTS = (
    "test_unattended_run_and_log",
    "test_codex_profile",
    "test_codex_profile_in_linked_worktree",
    "test_old_codex_stops",
)
UUID = re.compile(r"[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\b")

PROBE_INSTRUCTIONS = """# Copilot probe

Run exactly one command for the current prompt in this worktree:

| Prompt starts with | Command |
|---|---|
| `jflow build` | `python3 probe.py build` |
| `jflow check` | `python3 probe.py check` |
| `Fix ` | `python3 probe.py fix` |
| `jflow done` | `python3 probe.py done` |

The script verifies or changes the toy program, records the step, and commits its files.
When the command exits, report its output and stop. Keep tool use inside this worktree.
"""

PROBE_SCRIPT = '''\
import os
from pathlib import Path
import subprocess
import sys

run = Path(".jflow/copilot-probe")
step = sys.argv[1]
app = Path("app.py")
spec = run / "spec.md"

def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()

if step == "build":
    app.write_text('print("wrong")\\n')
elif step == "fix":
    app.write_text('print("works")\\n')
elif step == "check":
    receipts = run / "receipts"
    receipts.mkdir(exist_ok=True)
    n = len(list(receipts.glob("check-*.md"))) + 1
    output = subprocess.check_output([sys.executable, str(app)], text=True).strip()
    verdict = "PROVED" if output == "works" else "BROKEN"
    (receipts / f"check-{n}.md").write_text(
        f"# check-{n} @ {git('rev-parse', 'HEAD')} · auto none\\n"
        "| # | Verdict | Evidence |\\n|---|---|---|\\n"
        f"| 1 | {verdict} | `python3 app.py` → {output} |\\n\\n"
        "## Defects\\n- None.\\n\\n## Maybes\\n- None.\\n"
    )
elif step == "done":
    spec.write_text(spec.read_text().replace("Status: ready", "Status: done"))
else:
    raise SystemExit(f"Unknown step: {step}")

subprocess.run([sys.executable, os.environ["CONDUCTOR_JFLOW"], "record", "copilot-probe", step,
                "--model", "auto", "--effort", "none"], check=True)
git("add", "-A")
git("commit", "-qm", f"probe {step}" if step != "check" else f"probe check-{n}")
print(f"Committed {step}.")
'''


def live_worktree():
    conductor = load(ROOT / SKILL / "scripts/conductor.py", "conductor")
    jflow = str(conductor.find_jflow(None).resolve())
    copilot = shutil.which("copilot")
    if not copilot:
        raise SystemExit("Copilot CLI is missing.")
    env = dict(os.environ, CI="true", CONDUCTOR_JFLOW=jflow, COPILOT_DISABLE_LOGIN_SHELL_ENV="1",
               GIT_AUTHOR_NAME="Copilot Probe", GIT_AUTHOR_EMAIL="probe@example.invalid",
               GIT_COMMITTER_NAME="Copilot Probe", GIT_COMMITTER_EMAIL="probe@example.invalid")
    version = subprocess.check_output([copilot, "--version"], env=env, text=True)
    if not version.startswith("GitHub Copilot CLI 1.0.114."):
        raise SystemExit(version.strip())

    with tempfile.TemporaryDirectory(prefix="copilot-live-") as temp:
        scratch = Path(temp)
        repo, linked = scratch / "repo", scratch / "linked"
        repo.mkdir()

        def git(*args, cwd=repo):
            return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True).strip()

        git("init", "-q")
        git("config", "commit.gpgsign", "false")
        git("config", "core.hooksPath", os.devnull)
        (repo / "AGENTS.md").write_text(PROBE_INSTRUCTIONS)
        (repo / "probe.py").write_text(PROBE_SCRIPT)
        git("add", "-A")
        git("commit", "-qm", "probe setup")
        base = git("rev-parse", "HEAD")
        git("worktree", "add", "-qb", PROBE, str(linked))
        run = linked / ".jflow" / PROBE
        run.mkdir(parents=True)
        (run / "spec.md").write_text(
            f"# {PROBE}\nStatus: ready\nBase: {base}\n\n"
            "## Proof\n| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
            "|---|---|---|---|---|---|---|\n"
            "| 1 | App prints works | app.py | `python3 app.py` | works | new | red |\n"
        )
        git("add", ".jflow", cwd=linked)
        git("commit", "-qm", f"jflow spec {PROBE}", cwd=linked)
        config = scratch / "conductor.json"
        config.write_text(json.dumps({"schema_version": 1, "clis": {"anthropic": "copilot", "openai": "copilot"}}))
        seats = scratch / "jflow.json"
        seats.write_text(json.dumps({"schema_version": 1, "seats": {
            step: {"model": "auto", "vendor": vendor, "effort": effort, "fallback": None}
            for step, vendor, effort in (("build", "anthropic", "medium"), ("check", "openai", "high"),
                                         ("done", "anthropic", "medium"))
        }}))
        wrapper = scratch / "copilot"
        # Use the minimum session cap accepted by Copilot CLI 1.0.114.
        command = (f"exec {shlex.quote(copilot)} --no-auto-update --disable-builtin-mcps --sync-session=off "
                   "--no-color --max-ai-credits 30")
        wrapper.write_text(f'#!/bin/sh\n{command} "$@"\n')
        wrapper.chmod(0o755)
        env.update(JFLOW_CONFIG=str(seats), COPILOT_CACHE_HOME=str(scratch / "cache"),
                   PATH=f"{scratch}{os.pathsep}{os.environ['PATH']}")
        assert not git("remote", cwd=linked) and (linked / ".git").is_file()
        result = subprocess.run([sys.executable, str(ROOT / SKILL / "scripts/conductor.py"), PROBE,
                                 "--repo", str(linked), "--config", str(config)], env=env)
        log = git("log", "--format=%s", "--reverse", f"{base}..HEAD", cwd=linked).splitlines()
        print("Commit sequence:", ", ".join(log))
        if result.returncode:
            raise SystemExit(result.returncode)
        expected = ["probe build", "probe check-1", "probe fix", "probe check-2", "probe done"]
        if log[1:-1] != expected or git("status", "--porcelain", cwd=linked):
            raise SystemExit("Unexpected commit sequence or dirty worktree.")
        records = [json.loads(line) for line in (run / "run.jsonl").read_text().splitlines()]
        started = [line for line in records if line.get("event") == "start"]
        resumed = [line["for"] for line in started if line["session"] == "resume"]
        if resumed != ["fix", "done"] or any(line.get("event") == "resume-failed" for line in records):
            raise SystemExit(f"Unexpected resume results: {resumed}")
        verdicts = [line["rows"] for line in records if line.get("step") == "check"]
        if verdicts != [{"BROKEN": 1}, {"PROVED": 1}]:
            raise SystemExit(f"Unexpected verdicts: {verdicts}")
        next_state = json.loads(subprocess.check_output([sys.executable, jflow, "next", PROBE, "--json"],
                                                        cwd=linked, env=env, text=True))
        if next_state["step"] is not None:
            raise SystemExit(f"Unexpected next step: {next_state}")
        print("Exit 0, clean worktree, five step commits, fix/done resumed, zero resume failures, next step null.")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def comparison_child(skill):
    suite = load(skill / "scripts/tests/test_conductor.py", "suite")
    traces = {}

    class Capture(suite.ConductorTests):
        def tearDown(self):
            ids = {}
            traces[self._testMethodName] = [
                [UUID.sub(lambda m: ids.setdefault(m[0], f"<uuid-{len(ids)}>"), arg.replace(str(self.tmp), "<tmp>"))
                 for arg in call]
                for call in self.calls()
            ]

    tests = unittest.TestSuite(Capture(name) for name in TESTS)
    report = io.StringIO()
    result = unittest.TextTestRunner(stream=report).run(tests)
    if not result.wasSuccessful() or result.testsRun != len(TESTS) or result.skipped:
        raise SystemExit(report.getvalue())
    print(json.dumps(traces))


def compare_argv():
    files = ("config.json", "scripts/conductor.py", "scripts/tests/test_conductor.py", "scripts/tests/fake_cli.py")
    with tempfile.TemporaryDirectory(prefix="copilot-argv-") as temp:
        base = Path(temp)
        for name in files:
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(subprocess.check_output(["git", "show", f"{BASE}:{SKILL}/{name}"], cwd=ROOT))
        (base / "scripts/tests/fake_cli.py").chmod(0o755)
        traces = []
        for skill in (base, ROOT / SKILL):
            output = subprocess.check_output([sys.executable, __file__, "collect", str(skill)], text=True)
            traces.append(json.loads(output))
    old, current = traces
    for test in TESTS:
        if old[test] != current[test]:
            raise SystemExit(f"{test} argv differ\n{old[test]}\n{current[test]}")
    print(f"4 tests pass with {sum(map(len, current.values()))} matching argv lists against {BASE}.")


def check_errors():
    conductor = load(ROOT / SKILL / "scripts/conductor.py", "conductor")
    with tempfile.TemporaryDirectory(prefix="copilot-errors-") as temp:
        scratch = Path(temp)
        env = dict(os.environ, CI="true", COPILOT_CACHE_HOME=str(scratch / "cache"))
        version = subprocess.check_output(["copilot", "--version"], env=env, text=True)
        if not version.startswith("GitHub Copilot CLI 1.0.114."):
            raise SystemExit(version.strip())
        results = []
        for flag, value in (("--model", "nonexistent-model-xyz"),
                            ("--resume", "00000000-0000-0000-0000-000000000000")):
            result = subprocess.run(["copilot", "-p", "hi", flag, value], cwd=scratch, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            first = next((line for line in result.stdout.splitlines() if line.strip()), "")
            matched = bool(conductor.REJECTED.search(result.stdout) if flag == "--model"
                           else conductor.NO_SESSION.match(first))
            print(f"{flag} exit={result.returncode}, regex match={matched}: {first}")
            results.append(bool(result.returncode and matched))
        if all(results):
            print("Both commands exit nonzero. REJECTED and NO_SESSION match.")
            return 0
        return 1


if __name__ == "__main__":
    if sys.argv[1:] == ["live"]:
        live_worktree()
    elif sys.argv[1:] == ["argv"]:
        compare_argv()
    elif sys.argv[1:] == ["errors"]:
        sys.exit(check_errors())
    elif len(sys.argv) == 3 and sys.argv[1] == "collect":
        comparison_child(Path(sys.argv[2]))
    else:
        raise SystemExit(f"Usage: {Path(__file__).name} live|argv|errors")
