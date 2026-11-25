import json
import os
import pty
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import conductor  # noqa: E402

try:
    JFLOW = str(conductor.find_jflow(None))
except conductor.Stop:
    JFLOW = None

# The default Claude seat model, read from jflow so the tests follow its config.
CLAUDE = json.loads((Path(JFLOW).parents[1] / "config.json").read_text())["seats"]["build"]["model"] if JFLOW else None
SLUG = "demo"
PROOF = ("## Proof\n| # | Claim | Surface | Check | Pass signal | Kind | Base |\n|---|---|---|---|---|---|---|\n"
         "| 1 | one | s | c | p | new | red |\n| 2 | two | s | c | p | new | red |\n")
ALL_PROVED = [["PROVED", "PROVED"]]


@unittest.skipUnless(JFLOW, "jflow skill not installed")
class ConductorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.bin = self.tmp / "repo", self.tmp / "bin"
        self.bin.mkdir()
        for name in ("claude", "codex", "copilot"):
            (self.bin / name).symlink_to(HERE / "fake_cli.py")
        (self.bin / "gh").symlink_to(HERE / "fake_gh.py")
        self.env = {k: v for k, v in os.environ.items() if k not in ("JFLOW_CONFIG", "CONDUCTOR_CONFIG")}
        self.env.update(PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", CONDUCTOR_JFLOW=JFLOW,
                        FAKE_LOG=str(self.tmp / "argv.jsonl"), FAKE_SCENARIO=str(self.tmp / "scenario.json"),
                        GH_STATE=str(self.tmp / "gh.json"),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True,
                              env=self.env).stdout.strip()

    def fixture(self, status="ready", constraints="", extra="", **scenario):
        (self.tmp / "scenario.json").write_text(json.dumps(scenario))
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "README.md").write_text("demo\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        run = self.repo / ".jflow" / SLUG
        run.mkdir(parents=True)
        (run / "spec.md").write_text(f"# {SLUG}\nStatus: {status}\nBase: {self.git('rev-parse', 'HEAD')}\n\n"
                                     f"## Constraints\n{constraints}\n{PROOF}{extra}")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "spec")

    def conduct(self, *args, typed=None, target=SLUG, cwd=None):
        """Run conductor; with typed, its stdin is a terminal that already holds that line."""
        command = [sys.executable, str(HERE.parent / "conductor.py"), target, "--repo", str(self.repo), *args]
        if typed is None:
            return subprocess.run(command, capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL,
                                  cwd=cwd)
        master, slave = pty.openpty()
        try:
            os.write(master, (typed + "\n").encode())
            # A prompt with no typed line left would wait forever; 60 s is far above a fake run's time.
            return subprocess.run(command, capture_output=True, text=True, env=self.env, stdin=slave, timeout=60)
        finally:
            os.close(slave)
            os.close(master)

    def calls(self):
        path = self.tmp / "argv.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def lines(self, event=None, path=None):
        text = (path or self.repo / ".jflow" / SLUG / "run.jsonl").read_text()
        return [l for l in map(json.loads, text.splitlines())
                if l.get("step") == "conductor" and (event is None or l["event"] == event)]

    def next_step(self):
        out = subprocess.run([sys.executable, JFLOW, "next", SLUG, "--json", "--repo", str(self.repo)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def summary(self):
        return subprocess.run([sys.executable, JFLOW, "summary", SLUG, "--json", "--repo", str(self.repo)],
                              capture_output=True, text=True, check=True).stdout

    def test_unattended_run_and_log(self):
        self.fixture(checks=ALL_PROVED)
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        build, check, done = self.calls()
        self.assertEqual(build[:2], ["claude", "-p"])
        self.assertEqual(build[3:7], ["--model", CLAUDE, "--effort", "medium"])
        self.assertEqual(check[:2], ["codex", "exec"])
        self.assertIn("gpt-6.1-sol", check)
        self.assertIn('model_reasoning_effort="high"', check)
        self.assertEqual(done[done.index("--resume") + 1], build[build.index("--session-id") + 1])
        # Only done is told it runs unattended.
        self.assertTrue(done[2].startswith(f"jflow done {SLUG}\n"))
        self.assertIn("unattended", done[2])
        self.assertEqual([c for c in (build[2], check[-1]) if "unattended" in c], [])
        self.assertIsNone(self.next_step()["step"])
        self.assertEqual([l["for"] for l in self.lines("start")], ["build", "check", "done"])
        self.assertEqual(self.lines("stop")[-1]["exit"], 0)
        self.assertEqual(self.git("status", "--porcelain"), "")
        # jflow's summary ignores conductor lines.
        path = self.repo / ".jflow" / SLUG / "run.jsonl"
        with_lines = self.summary()
        path.write_text("".join(l + "\n" for l in path.read_text().splitlines() if '"conductor"' not in l))
        self.assertEqual(self.summary(), with_lines)

    def test_fix_resumes_builder(self):
        for fail_resume in (False, True):
            with self.subTest(fail_resume=fail_resume):
                self.setUp()
                self.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]], fail_resume=fail_resume)
                result = self.conduct()
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.calls()
                build_id = calls[0][calls[0].index("--session-id") + 1]
                fix = calls[2]
                self.assertEqual(fix[fix.index("--resume") + 1], build_id)
                if fail_resume:
                    fresh = calls[3]
                    self.assertEqual(fresh[:2], ["claude", "-p"])
                    self.assertIn("could not be resumed", fresh[2])
                    self.assertEqual(fresh[fresh.index("--model") + 1], CLAUDE)
                    self.assertNotEqual(fresh[fresh.index("--session-id") + 1], build_id)
                    # Every resume fails here, so done tries the new session, then starts fresh too.
                    done = calls[-2]
                    self.assertEqual(done[done.index("--resume") + 1], fresh[fresh.index("--session-id") + 1])
                    self.assertEqual(len(self.lines("resume-failed")), 2)
                else:
                    self.assertEqual(self.lines("resume-failed"), [])

    def test_human_stops(self):
        gate = "- Gate: deploy to staging"
        cases = [
            ("spec not ready", dict(status="draft"), "Write the spec first", 0),
            ("gate", dict(constraints=gate, checks=[["PROVED", "WAITING"]]), "Yes: gate", 2),
            ("blocked row", dict(checks=[["PROVED", "BLOCKED"]]), "Row 2, BLOCKED", 2),
            ("check cap", dict(checks=[["BROKEN", "PROVED"]] * 3), "3 checks used of 3", 6),
        ]
        for name, fixture, message, cli_calls in cases:
            with self.subTest(name):
                self.setUp()
                self.fixture(**fixture)
                for _ in range(2):  # a rerun at the stop starts no CLI either
                    result = self.conduct()
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(message, result.stdout)
                    self.assertEqual(len(self.calls()), cli_calls)
                self.assertEqual(self.lines("stop")[-1]["exit"], 2)

    def gate_fixture(self):
        self.fixture(constraints="- Gate: deploy to staging", extra="\n## Human checks\n- does it feel right\n",
                     checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
        self.assertEqual(self.conduct().returncode, 2)

    def test_answer_clears_only_its_point(self):
        for args, typed, recorded in ((("--answer", "  YES \n"), None, "YES"), ((), " y\n", "y")):
            with self.subTest(typed=typed):
                self.setUp()
                self.gate_fixture()
                result = self.conduct(*args, typed=typed)
                self.assertEqual(result.returncode, 2, result.stderr)
                sha = self.git("log", "--format=%H", "--grep", "Yes: gate")
                self.assertEqual(self.git("show", "--format=", "--name-only", sha), f".jflow/{SLUG}/notes.md")
                self.assertRegex(self.git("show", "--format=", sha),
                                 rf'\n\+Yes: gate · "{recorded}" · \d{{4}}-\d\d-\d\d$')
                live, check = self.calls()[2:]
                self.assertTrue(live[2].startswith("Run the live steps"))
                self.assertEqual(check[-1], f"jflow check {SLUG}")
                # The run stops at the next point: --answer clears one point only, and the terminal's second
                # line is empty, which refuses.
                self.assertIn("Yes: done", result.stdout)
                self.assertEqual([l["point"] for l in self.lines("answer")], ["gate"])

    def edits_fixture(self):
        self.fixture(checks=ALL_PROVED, propose=True)
        self.assertEqual(self.conduct().returncode, 2)

    def notes(self):
        path = self.repo / ".jflow" / SLUG / "notes.md"
        return path.read_text() if path.exists() else ""

    def test_refusal_records_nothing(self):
        for point, setup in (("gate", self.gate_fixture), ("edits", self.edits_fixture)):
            for answer in ("No, do not run", "go ahead", "yes please", "n", "", "\x04"):  # \x04: Ctrl-D
                for terminal in (False, True):
                    with self.subTest(point=point, answer=answer, terminal=terminal):
                        self.setUp()
                        setup()
                        head, calls = self.git("rev-parse", "HEAD"), self.calls()
                        result = self.conduct(typed=answer) if terminal else self.conduct("--answer", answer)
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertIn("Not approved", result.stdout)
                        self.assertEqual(self.calls(), calls)
                        # Only conductor's own log commit follows; no Yes: line anywhere.
                        self.assertEqual(self.git("diff", "--name-only", head, "HEAD"), f".jflow/{SLUG}/run.jsonl")
                        self.assertNotIn("Yes:", self.notes())
                        self.assertEqual(self.lines("answer"), [])

    def test_proposed_edits(self):
        for args, typed in ((("--answer", "yes"), None), ((), "y")):
            with self.subTest(typed=typed):
                self.setUp()
                self.edits_fixture()
                self.assertIn("approve the proposed edits", self.lines("stop")[-1]["reason"].lower())
                self.assertIn("Status: ready", (self.repo / ".jflow" / SLUG / "spec.md").read_text())
                result = self.conduct(*args, typed=typed)
                self.assertEqual(result.returncode, 0, result.stderr)
                sha = self.git("log", "--format=%H", "--grep", "Yes: edits")
                self.assertEqual(self.git("show", "--format=", "--name-only", sha), f".jflow/{SLUG}/notes.md")
                self.assertRegex(self.git("show", "--format=", sha), r'\n\+Yes: edits · "(yes|y)" · \d{4}-\d\d-\d\d$')
                build, _, first_done, done = self.calls()
                self.assertEqual(done[done.index("--resume") + 1], build[build.index("--session-id") + 1])
                self.assertIn("Status: done", (self.repo / ".jflow" / SLUG / "spec.md").read_text())

    def test_approach(self):
        self.fixture(constraints="- Ask first: schema", checks=ALL_PROVED)
        (self.repo / ".jflow" / SLUG / "notes.md").write_text("## Approach\nAdd a column.\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "approach")
        result = self.conduct()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("approve the approach", result.stdout.lower())
        result = self.conduct("--answer", "yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        sha = self.git("log", "--format=%H", "--grep", "Yes: approach")
        self.assertEqual(self.git("show", "--format=", "--name-only", sha), f".jflow/{SLUG}/notes.md")
        self.assertEqual([c[2].split("\n")[0] for c in self.calls()][::2], [f"jflow build {SLUG}", f"jflow done {SLUG}"])

    def test_answer_without_wait_point(self):
        for checks, stopped in ((ALL_PROVED, False), ([["PROVED", "BLOCKED"]], True)):
            with self.subTest(stopped=stopped):
                self.setUp()
                self.fixture(checks=checks)
                if stopped:
                    self.assertEqual(self.conduct().returncode, 2)
                calls = self.calls()
                result = self.conduct("--answer", "yes")
                self.assertEqual(result.returncode, 1)
                self.assertIn("nothing waits for a Yes: line", result.stderr)
                self.assertEqual(self.calls(), calls)
                self.assertEqual(self.git("log", "--format=%H", "--", f".jflow/{SLUG}/notes.md"), "")

    def test_fallback(self):
        null = {"schema_version": 1, "seats": {"check": {"model": "gpt-6.1-sol", "vendor": "openai",
                                                         "effort": "high", "fallback": None}}}
        for config in (False, True):
            with self.subTest(null_fallback=config):
                self.setUp()
                if config:
                    (self.tmp / "jflow.json").write_text(json.dumps(null))
                    self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                self.fixture(checks=ALL_PROVED, reject=["gpt-6.1-sol"])
                result = self.conduct()
                checks = [c for c in self.calls() if c[0] == "codex"]
                if config:
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("check seat will not start", result.stderr)
                    self.assertEqual(len(checks), 1)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual([c[c.index("-m") + 1] for c in checks], ["gpt-6.1-sol", "gpt-6-astra"])
                    (line,) = self.lines("fallback")
                    self.assertEqual((line["from"], line["to"]), ("gpt-6.1-sol", "gpt-6-astra"))

    def test_builder_on_fallback(self):
        def model(call):
            return call[call.index("-m" if call[0] == "codex" else "--model") + 1]

        fallbacks = ({"model": "gpt-6.1-sol", "vendor": "openai", "effort": "medium", "fallback": None},
                     {"model": "claude-sonnet-5.5", "vendor": "anthropic", "effort": "medium", "fallback": None})
        for fallback in fallbacks:
            for fail_resume in (False, True):
                with self.subTest(fallback=fallback["model"], fail_resume=fail_resume):
                    self.setUp()
                    (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                        "model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": fallback}},
                        "other_vendor": {"model": "claude-sonnet-5.5", "vendor": "anthropic", "effort": "high",
                                         "fallback": None}}))
                    self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                    self.fixture(checks=ALL_PROVED, reject=[CLAUDE], fail_resume=fail_resume)
                    result = self.conduct()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    _, build, check, done, *fresh = self.calls()
                    self.assertEqual(model(build), fallback["model"])
                    # The checker runs on the vendor the builder did not use.
                    self.assertNotEqual(check[0], build[0])
                    # Done resumes the builder on its own model; a failed resume restarts on it too.
                    self.assertTrue("resume" in done[:3] or "--resume" in done)
                    self.assertEqual((done[0], model(done)), (build[0], fallback["model"]))
                    self.assertEqual([(c[0], model(c)) for c in fresh],
                                     [(build[0], fallback["model"])] if fail_resume else [])

    def test_failed_step_stops(self):
        broken = [["BROKEN", "PROVED"], ["PROVED", "PROVED"]]
        cases = ((dict(fail=["build"]), "boom", 1), (dict(noop=["build"]), "no progress", 1),
                 # A running session quoting the unknown-session words, one that committed first, and one that
                 # edited without committing.
                 (dict(checks=broken, exit={"fix": {"commit": False, "text": json.dumps(
                     {"type": "item.completed", "text": "No conversation found with session ID: x"})}}),
                  "failed in the resumed builder session", 3),
                 (dict(checks=broken, exit={"fix": {"commit": True, "text": "No conversation found with session ID: x"}}),
                  "failed in the resumed builder session", 3),
                 (dict(checks=broken, exit={"fix": {"commit": False, "edit": True,
                                                    "text": "No conversation found with session ID: x"}}),
                  "failed in the resumed builder session", 3),
                 # The tree was already dirty, so the session's own edit cannot be told apart from it.
                 (dict(checks=broken, dirty=["check"], exit={"fix": {"commit": False, "edit": True,
                                                                     "text": "No conversation found with session ID: x"}}),
                  "failed in the resumed builder session", 3))
        for scenario, message, cli_calls in cases:
            with self.subTest(scenario=scenario):
                self.setUp()
                self.fixture(**{"checks": ALL_PROVED, **scenario})
                result = self.conduct()
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(len(self.calls()), cli_calls)

    def test_copilot_for_both_vendors(self):
        opus, sonnet, haiku = ("claude-opus-5.5", "medium"), ("claude-sonnet-5.5", "medium"), ("claude-haiku-4.5", "medium")
        sol, astra = ("gpt-6.1-sol", "high"), ("gpt-6-astra", "high")
        # Build seat model, scenario, then each call's (model, effort, resumed).
        cases = [
            ("claude-opus-5-5", {}, [(*opus, False), (*sol, False), (*opus, True)]),
            ("claude-sonnet-5.5", {}, [(*sonnet, False), (*sol, False), (*sonnet, True)]),
            # Copilot refuses the flag for haiku, so build and done run again without it.
            ("claude-haiku-4.5", {"no_effort": ["claude-haiku-4.5"]},
             [(*haiku, False), (haiku[0], None, False), (*sol, False), (*haiku, True), (haiku[0], None, True)]),
            # Unavailable-model fallback and failed-resume takeover.
            ("claude-opus-5-5", {"reject": ["gpt-6.1-sol"], "fail_resume": True},
             [(*opus, False), (*sol, False), (*astra, False), (*opus, True), (*opus, False)]),
        ]
        for build, scenario, expected in cases:
            with self.subTest(build=build, scenario=scenario):
                self.setUp()
                (self.tmp / "conductor.json").write_text(json.dumps(
                    {"schema_version": 1, "clis": {"anthropic": "copilot", "openai": "copilot"}}))
                self.env["CONDUCTOR_CONFIG"] = str(self.tmp / "conductor.json")
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {seat: {
                    "model": build, "vendor": "anthropic", "effort": "medium", "fallback": None}
                    for seat in ("build", "done")}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                self.fixture(checks=ALL_PROVED, **scenario)
                result = self.conduct()
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.calls()
                self.assertEqual([c[:2] for c in calls], [["copilot", "-p"]] * len(expected))
                self.assertEqual([(c[c.index("--model") + 1], c[c.index("--reasoning-effort") + 1]
                                   if "--reasoning-effort" in c else None, "--resume" in c) for c in calls], expected)
                build_id = calls[0][calls[0].index("--session-id") + 1]
                for call, (*_, resumed) in zip(calls, expected):
                    if resumed:
                        self.assertEqual(call[call.index("--resume") + 1], build_id)
                self.assertEqual([l["to"] for l in self.lines("fallback")], ["gpt-6-astra"] * ("reject" in scenario))
                self.assertEqual(len(self.lines("resume-failed")), int("fail_resume" in scenario))

    def test_done_seat_on_other_vendor(self):
        (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"done": {
            "model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None}}}))
        self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
        self.fixture(checks=ALL_PROVED)
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        # The builder's claude session cannot take an openai model, so done resumes it on its own model.
        done = self.calls()[-1]
        self.assertEqual((done[0], done[done.index("--model") + 1]), ("claude", CLAUDE))
        self.assertIn("--resume", done)

    def test_antigravity(self):
        flash = {"model": "gemini-3.8-flash", "vendor": "google", "effort": "low", "fallback": None}
        broken = [["BROKEN", "PROVED"], ["PROVED", "PROVED"]]
        cases = (("resume", dict(checks=broken), flash), ("gone session", dict(checks=broken, fail_resume=True), flash),
                 ("rejected model", dict(checks=ALL_PROVED, reject=["gemini-4-neon"]), flash),
                 ("missing agy", dict(checks=ALL_PROVED),
                  {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": None}))
        for case, scenario, fallback in cases:
            with self.subTest(case):
                self.setUp()
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                    "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": fallback}}}))
                (self.tmp / "conductor.json").write_text(json.dumps({"schema_version": 1, "clis": {"google": "antigravity"}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                if case == "missing agy":
                    # Leave out every PATH folder with an agy in it, the machine's real one included.
                    self.env["PATH"] = os.pathsep.join(d for d in self.env["PATH"].split(os.pathsep)
                                                       if not (Path(d) / "agy").exists())
                else:
                    (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                self.fixture(**scenario)
                result = self.conduct("--config", str(self.tmp / "conductor.json"))
                self.assertEqual(result.returncode, 0, result.stderr)
                calls, ends = self.calls(), self.lines("end")
                if case in ("resume", "gone session"):
                    build, fix = calls[0], calls[2]
                    self.assertEqual(build[:2] + build[3:], ["agy", "-p", "--model", "gemini-4-neon", "--effort", "high",
                                                             "--output-format", "json", "--mode", "auto"])
                    self.assertEqual((ends[0]["cli"], ends[0]["exit"]), ("antigravity", 0))
                    self.assertEqual(fix[-2:], ["--conversation", ends[0]["session_id"]])
                    fixes = self.git("log", "--format=%s").splitlines().count("fake fix")
                    if case == "gone session":
                        # Every resume fails here, so done takes over too.
                        self.assertEqual([l["for"] for l in self.lines("resume-failed")], ["fix", "done"])
                        takeover = calls[3]
                        self.assertNotIn("--conversation", takeover)
                        self.assertIn("could not be resumed", takeover[2])
                        # The killed session made no commit: only the takeover's fix landed.
                        self.assertEqual(fixes, 1)
                    else:
                        self.assertEqual(self.lines("resume-failed"), [])
                else:
                    (line,) = self.lines("fallback")
                    why = "antigravity is not installed" if case == "missing agy" else "antigravity rejected gemini-4-neon"
                    self.assertEqual((line["reason"], line["to"]), (why, fallback["model"]))
                    self.assertEqual(ends[1]["model"], fallback["model"])
                    self.assertEqual(ends[1]["exit"], 0)

    def test_unknown_cli_refused(self):
        self.fixture(checks=ALL_PROVED)
        (self.tmp / "conductor.json").write_text(json.dumps({"schema_version": 1, "clis": {"google": "gemini"}}))
        result = self.conduct("--config", str(self.tmp / "conductor.json"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown CLI gemini; use one of claude, codex, copilot, antigravity", result.stderr)

    def test_codex_profile(self):
        # Builder and checker both on Codex: a fresh build and checks, a resumed fix and done.
        (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "different_vendors": False, "seats": {
            "build": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "medium", "fallback": None}}}))
        self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
        self.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertEqual([("resume" in c[:3], c[0]) for c in calls],
                         [(False, "codex"), (False, "codex"), (True, "codex"), (False, "codex"), (True, "codex")])
        for call in calls:
            self.assertIn('default_permissions="conductor"', call)
            profile = next(a for a in call if a.startswith("permissions.conductor="))
            git_dir = json.dumps(str(self.repo.resolve() / ".git"))
            for rule in (f'{git_dir}="write"', '"~/.ssh"="deny"', '"~/.config/gh"="deny"', "enabled=true"):
                self.assertIn(rule, profile)
            self.assertFalse(any("sandbox_mode" in a for a in call))

    def test_codex_profile_in_linked_worktree(self):
        # A character above U+FFFF in the path must reach Codex as itself, not as a surrogate pair TOML rejects.
        self.repo = self.tmp / "repo-🚀"
        self.fixture(checks=ALL_PROVED)
        main = self.repo
        self.git("worktree", "add", "-qb", "linked", str(self.tmp / "linked"))
        self.repo = self.tmp / "linked"
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        (profile,) = [a for c in self.calls() for a in c if a.startswith("permissions.conductor=")]
        git = main.resolve() / ".git"
        for path in (git, git / "worktrees" / "linked"):
            self.assertIn(f'"{path}"="write"', profile)

    def test_old_codex_stops(self):
        self.fixture(checks=ALL_PROVED, codex_version="0.168.0")
        result = self.conduct()
        self.assertEqual(result.returncode, 1)
        self.assertIn("0.169", result.stderr)
        self.assertEqual([c[0] for c in self.calls()], ["claude"])
        self.assertEqual([l["for"] for l in self.lines("start")], ["build"])
        self.assertIn("0.169", self.lines("stop")[-1]["reason"])

    def gh_fixture(self, target="#3", private=True, constraints="", **scenario):
        """A GitHub-mode run on issue 3: its spec is a comment, and nothing of the run is on the branch."""
        (self.tmp / "scenario.json").write_text(json.dumps(dict(scenario, target=target)))
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "README.md").write_text("demo\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        base = self.git("rev-parse", "HEAD")
        spec = f"# {SLUG}\nStatus: ready\nBase: {base}\n\n## Constraints\n{constraints}\n{PROOF}"
        (self.tmp / "gh.json").write_text(json.dumps({
            "nwo": "o/r", "private": private, "pulls": [], "issues": {"3": {"title": f"jflow: {SLUG}"}},
            "comments": {"3": [{"id": 1, "created_at": "2026-01-01T00:00:00Z", "user": {"login": "me"},
                                "body": f"<!-- jflow:spec v1 sha={base} -->\n{spec}"}]}}))

    def notes_posted(self):
        comments = json.loads((self.tmp / "gh.json").read_text())["comments"].get("7", [])
        return [c["body"].split("\n", 1)[1] for c in comments if c["body"].startswith("<!-- jflow:notes")]

    def assert_gh_clean(self, log):
        """GitHub mode leaves no .jflow/, no log commit and a clean tree; returns conductor's log lines."""
        self.assertFalse((self.repo / ".jflow").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("log", "--format=%s", "--grep", "^conductor"), "")
        return self.lines(path=log)

    def test_github_gate_and_approval(self):
        gate = dict(constraints="- Gate: deploy to staging", checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
        for args, typed in ((("--answer", "yes"), None), ((), "y")):
            with self.subTest(typed=typed):
                self.setUp()
                self.gh_fixture(private=False, **gate)
                log = self.repo / ".git/jflow/3/conductor.jsonl"
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("posts a Yes: gate line to the pull request on GitHub", result.stdout)
                # A refusal posts nothing, on the flag or at the terminal.
                for refusal in ((("--answer", "no"), None), ((), "n")):
                    result = self.conduct(*refusal[0], typed=refusal[1], target="#3")
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("Not approved", result.stdout)
                    self.assertFalse(any("Yes:" in n for n in self.notes_posted()))
                result = self.conduct(*args, typed=typed, target="#3")
                self.assertEqual(result.returncode, 0, result.stderr)
                yes = [n for n in self.notes_posted() if n.startswith("Yes:")]
                self.assertEqual(len(yes), 1)
                self.assertRegex(yes[0], r'^Yes: gate · "(yes|y)" · \d{4}-\d\d-\d\d\n$')
                calls = self.calls()
                self.assertEqual([c[0] for c in calls], ["claude", "codex", "claude", "codex", "claude"])
                # Codex reads ~/.config/gh in GitHub mode and still cannot read ~/.ssh.
                for call in (c for c in calls if c[0] == "codex"):
                    profile = next(a for a in call if a.startswith("permissions.conductor="))
                    self.assertIn('"~/.ssh"="deny"', profile)
                    self.assertNotIn("~/.config/gh", profile)
                lines = self.assert_gh_clean(log)
                self.assertEqual([l["point"] for l in lines if l["event"] == "answer"], ["gate"])
                self.assertEqual([l["exit"] for l in lines if l["event"] == "stop"], [2, 2, 2, 0])

    def test_github_targets(self):
        url = "https://github.com/o/r/issues/3"
        for name in ("url in linked worktree", "git config", "JFLOW_CONFIG"):
            with self.subTest(name):
                self.setUp()
                self.gh_fixture(target="#3" if name.startswith("url") else SLUG, checks=ALL_PROVED)
                target, log = SLUG, self.repo / f".git/jflow/{SLUG}/conductor.jsonl"
                if name.startswith("url"):
                    self.git("worktree", "add", "-qb", "linked", str(self.tmp / "linked"))
                    self.repo, target = self.tmp / "linked", url
                    log = self.tmp / "repo/.git/worktrees/linked/jflow/3/conductor.jsonl"
                elif name == "git config":
                    self.git("config", "jflow.mode", "github")
                else:
                    # Relative to conductor's folder, not the repo the steps run in, and through a symlink whose
                    # .. leaves the folder it points to: link/.. is actual/, not the folder holding link.
                    (self.tmp / "actual/nested").mkdir(parents=True)
                    (self.tmp / "actual/jflow.json").write_text(json.dumps({"schema_version": 1, "mode": "github"}))
                    (self.tmp / "link").symlink_to(self.tmp / "actual/nested")
                    self.env["JFLOW_CONFIG"] = "link/../jflow.json"
                result = self.conduct(target=target, cwd=self.tmp)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([l["for"] for l in self.assert_gh_clean(log) if l["event"] == "start"],
                                 ["build", "check", "done"])
                self.assertEqual(list((self.tmp / "repo/.git").rglob("conductor.jsonl")), [log])

    def test_github_resume_and_takeover(self):
        for fail_resume in (False, True):
            with self.subTest(fail_resume=fail_resume):
                self.setUp()
                self.gh_fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]], fail_resume=fail_resume)
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 0, result.stderr)
                build, _, fix, *rest = self.calls()
                self.assertEqual(fix[fix.index("--resume") + 1], build[build.index("--session-id") + 1])
                if fail_resume:
                    fresh = rest[0]
                    self.assertIn("could not be resumed", fresh[2])
                    self.assertNotIn("notes.md", fresh[2])
                    self.assertNotIn("spec.md", fresh[2])
                    self.assertEqual(fresh[fresh.index("--model") + 1], CLAUDE)
                    self.assertNotEqual(fresh[fresh.index("--session-id") + 1], build[build.index("--session-id") + 1])
                lines = self.assert_gh_clean(self.repo / ".git/jflow/3/conductor.jsonl")
                self.assertEqual(len([l for l in lines if l["event"] == "resume-failed"]), 2 * fail_resume)

    def test_github_failed_step(self):
        self.gh_fixture(checks=ALL_PROVED, fail=["build"])
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("boom", result.stderr)
        self.assertEqual(self.assert_gh_clean(self.repo / ".git/jflow/3/conductor.jsonl")[-1]["event"], "stop")


if __name__ == "__main__":
    unittest.main()
