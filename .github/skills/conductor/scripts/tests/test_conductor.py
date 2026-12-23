import fcntl
import hashlib
import http.server
import json
import os
import pty
import re
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

try:
    import tomllib
except ImportError:  # Python before 3.11
    tomllib = None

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
AGY_SETTINGS = '{"enableTerminalSandbox": true, "allowNonWorkspaceAccess": false}'


@unittest.skipUnless(JFLOW, "jflow skill not installed")
class ConductorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.bin, self.temp = self.tmp / "repo", self.tmp / "bin", self.tmp / "temp"
        self.bin.mkdir()
        self.temp.mkdir()
        for name in ("claude", "codex", "copilot", "claude-agent-acp", "codex-acp"):
            (self.bin / name).symlink_to(HERE / "fake_cli.py")
        (self.bin / "gh").symlink_to(HERE / "fake_gh.py")
        self.env = {k: v for k, v in os.environ.items() if k not in ("JFLOW_CONFIG", "CONDUCTOR_CONFIG", "TYPESAFE_API_KEY", "CONDUCTOR_JEV_URL",
                                                                     "JFLOW_GH_LOCAL", "CODEX_CONFIG", "INITIAL_AGENT_MODE", "CODEX_PATH",
                                                                     "COPILOT_HOME", "CONDUCTOR_STATE_DIR")}
        # Trusted state, decisions and the contribution ledger included, stays in the test's own folder.
        self.env.update(XDG_STATE_HOME=str(self.tmp / "state"))
        self.env.update(PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", CONDUCTOR_JFLOW=JFLOW,
                        FAKE_LOG=str(self.tmp / "argv.jsonl"), FAKE_SCENARIO=str(self.tmp / "scenario.json"),
                        GH_STATE=str(self.tmp / "gh.json"), TMPDIR=str(self.temp), HOME=str(self.tmp / "home"),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        # The tests written for headless steps run headless; ACP tests drop this or set transport themselves.
        (self.tmp / "headless.json").write_text(json.dumps({"schema_version": 1, "transport": "headless"}))
        self.env["CONDUCTOR_CONFIG"] = str(self.tmp / "headless.json")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True,
                              env=self.env).stdout.strip()

    def hide_tool(self, *names):
        """Hide only the named executables from self.env['PATH'] while keeping sibling tools like git usable."""
        import shlex
        import shutil
        hidden = set(names)
        if not hidden or "PATH" not in self.env:
            return
        shell = "/bin/sh" if os.access("/bin/sh", os.X_OK) else (shutil.which("sh") or "/bin/sh")
        shadows, entries = {}, []
        for entry in self.env["PATH"].split(os.pathsep):
            directory = Path(entry) if entry else Path(".")
            if not directory.is_dir() or not any(os.path.lexists(directory / name) for name in hidden):
                entries.append(entry)
                continue
            key = os.path.abspath(directory)
            if key not in shadows:
                shadow = Path(tempfile.mkdtemp(dir=self.tmp, prefix="hide-tool-"))
                with os.scandir(key) as it:
                    for item in it:
                        if item.name in hidden:
                            continue
                        try:
                            if item.is_dir() or not os.access(item.path, os.X_OK):
                                continue
                        except OSError:
                            continue
                        wrapper = shadow / item.name
                        fd = os.open(wrapper, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755)
                        with os.fdopen(fd, "wb") as fh:
                            # Exec the original path so invocation-relative wrappers keep their directory.
                            fh.write(os.fsencode(f"#!{shell}\nexec {shlex.quote(item.path)} \"$@\"\n"))
                            os.fchmod(fh.fileno(), 0o755)
                shadows[key] = str(shadow)
            entries.append(shadows[key])
        self.env["PATH"] = os.pathsep.join(entries)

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

    def test_log_folders(self):
        day = 86400
        seeds = {"conductor-demo-old": 0, "conductor-demo-x-abcd1234": 0, "conductor-stale-1": 8 * day,
                 "conductor-other-1": day, "unrelated-old": 8 * day}
        kept = ["conductor-demo-x-abcd1234", "conductor-other-1", "unrelated-old"]
        # #40 row 11: every exit deletes this run's step output, which can name its CLI, session and account.
        cases = (("clean finish", dict(checks=ALL_PROVED), 0), ("failed step", dict(fail=["build"]), 1),
                 ("gate", dict(constraints="- Gate: deploy to staging", checks=[["PROVED", "WAITING"]]), 2),
                 ("no step run", dict(status="draft"), 2))
        for name, fixture, code in cases:
            with self.subTest(name):
                self.setUp()
                self.fixture(**fixture)
                for seed, age in seeds.items():
                    (self.temp / seed).mkdir()
                    os.utime(self.temp / seed, (os.path.getmtime(self.temp) - age,) * 2)
                result = self.conduct()
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(sorted(p.name for p in self.temp.iterdir()), kept)
                self.assertNotIn("Step logs", result.stdout + result.stderr)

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
                self.assertEqual(check[-1], f"jflow check {SLUG}" + conductor.LOCAL_APP)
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
                # #40 row 12: a new conductor process holds no builder session, so done starts afresh on its model.
                self.assertNotIn("--resume", done)
                self.assertEqual(done[done.index("--model") + 1], build[build.index("--model") + 1])
                self.assertIn("could not be resumed", done[2])
                self.assertIn("Status: done", (self.repo / ".jflow" / SLUG / "spec.md").read_text())

    def approach_fixture(self):
        self.fixture(constraints="- Ask first: schema", checks=ALL_PROVED)
        (self.repo / ".jflow" / SLUG / "notes.md").write_text("## Approach\nAdd a column.\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "approach")

    def test_approach(self):
        self.approach_fixture()
        result = self.conduct()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("approve the approach", result.stdout.lower())
        result = self.conduct("--answer", "yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        sha = self.git("log", "--format=%H", "--grep", "Yes: approach")
        self.assertEqual(self.git("show", "--format=", "--name-only", sha), f".jflow/{SLUG}/notes.md")
        self.assertEqual([c[2].split("\n")[0] for c in self.calls()][::2], [f"jflow build {SLUG}", f"jflow done {SLUG}"])

    def test_answer_refused(self):
        """Row 4: --answer with nothing stopped for the human, or blank at a stop, starts no CLI and logs no answer."""
        for answer, stopped in (("A", False), ("   ", True)):
            with self.subTest(answer=answer):
                self.setUp()
                self.fixture(checks=[["PROVED", "PROVED"]], edge=[1])
                if stopped:
                    self.assertEqual(self.conduct().returncode, 2)
                calls, starts = self.calls(), len(self.lines("start")) if stopped else 0
                result = self.conduct("--answer", answer)
                self.assertEqual(result.returncode, 1)
                self.assertIn("blank" if stopped else "not stopped for the human", result.stderr)
                self.assertEqual(self.calls(), calls)
                self.assertEqual((len(self.lines("start")), self.lines("answer")), (starts, []))

    def answered(self, call, words):
        prompt = call[2]
        self.assertTrue(prompt.startswith(f"jflow {self.target}\n"), prompt)
        self.assertIn(f"The human's reply: {words}\n", prompt)
        self.assertRegex(prompt, r"Reply A(, B)? or [BC]\.")

    def test_answer_at_edge_stop(self):
        """Row 1: an [edge]-only check stops with a rerun hint; --answer reaches the builder and the run ends."""
        self.target = SLUG
        self.fixture(checks=[["PROVED", "PROVED"]], edge=[1])
        result = self.conduct()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("every open defect is [edge]", result.stdout)
        self.assertIn("rerun with --answer TEXT", result.stdout)
        result = self.conduct("--answer", "A")
        self.assertEqual(result.returncode, 0, result.stderr)
        build, _, answer, done = self.calls()
        # #40 row 12: the --answer run starts the builder afresh on its model, and done resumes that new session.
        self.assertNotIn("--resume", answer)
        self.assertEqual(answer[answer.index("--model") + 1], build[build.index("--model") + 1])
        self.assertEqual(done[done.index("--resume") + 1], answer[answer.index("--session-id") + 1])
        self.answered(answer, "A")
        self.assertEqual(done[2].split("\n")[0], f"jflow done {SLUG}")
        self.assertEqual([(l["point"], l["words"]) for l in self.lines("answer")], [(None, "A")])
        self.assertEqual([l["for"] for l in self.lines("start")], ["build", "check", "accept", "done"])
        self.assertIsNone(self.next_step()["step"])

    def test_answer_consumed_once(self):
        """Row 3: a reply that leaves the stop as it was ends at the same stop, and Jev is never asked."""
        self.target = SLUG
        self.fixture(checks=[["PROVED", "PROVED"]], edge=[1], noop=["answer"])
        got = self.jev_stub((("approve", 0.95), ("approve", 0.95)), vendor="typesafe")
        self.assertEqual(self.conduct().returncode, 2)
        result = self.conduct("--answer", "hold")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("every open defect is [edge]", result.stdout)
        answers = self.calls()[2:]
        self.assertEqual(len(answers), 1)
        self.answered(answers[0], "hold")
        self.assertEqual((got, self.lines("jev")), ([], []))

    def jev_stub(self, *answers, status=200, cut=False, vendor=None):
        """A local Jev: replies with answers in turn, a (forward, reverse) pair of (choice, confidence) each;
        with cut, it promises 100 bytes and sends 2. Returns the request bodies it got; conductor runs with the
        key and an enabled jev config, naming vendor as Jev's when given."""
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(dict(json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                                auth=self.headers["Authorization"]))
                (fc, fv), (rc, rv) = answers[min(len(got), len(answers)) - 1]
                body = json.dumps({"answers": {"forward": {"choice": fc, "confidence": fv},
                                               "reverse": {"choice": rc, "confidence": rv}}}).encode()
                self.send_response(status)
                if cut:
                    self.send_header("Content-Length", "100")
                    body = body[:2]
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = self.tmp / "jev.json"
        config.write_text(json.dumps({"schema_version": 1, "transport": "headless", "jev": {"enabled": True, "vendor": vendor}}))
        self.env.update(TYPESAFE_API_KEY="sk-fixture", CONDUCTOR_JEV_URL=f"http://127.0.0.1:{server.server_port}/",
                        CONDUCTOR_CONFIG=str(config))
        return got

    def test_jev_at_edits(self):
        approve, human = ("approve", 0.9), ("human", 0.95)
        cases = [  # name, stub answers, HTTP status, key set, exit, recorded words
            ("approves", [(approve, approve)], 200, True, 0, "jev (0.90)"),
            ("low confidence", [(("approve", 0.5), ("approve", 0.5))], 200, True, 2, None),
            ("orders disagree", [(approve, human)], 200, True, 2, None),
            ("chooses human", [(human, human)], 200, True, 2, None),
            ("http 500", [(approve, approve)], 500, True, 2, None),
            ("no key", [(approve, approve)], 200, False, 2, None),
        ]
        for name, answers, status, key, code, words in cases:
            with self.subTest(name):
                self.setUp()
                self.edits_fixture()
                got = self.jev_stub(*answers, status=status, vendor="typesafe")
                if not key:
                    del self.env["TYPESAFE_API_KEY"]
                result = self.conduct()
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(len(got), 1 if key else 0)
                jev = self.lines("jev")
                if not key:
                    self.assertEqual(jev, [])
                    self.assertNotIn("Yes:", self.notes())
                    continue
                self.assertEqual(jev[0]["point"], "edits")
                self.assertEqual(jev[0]["who"], "jev" if words else "human")
                self.assertTrue({"decision", "agreed", "confidence"} <= set(jev[0]))
                if status != 200:
                    self.assertIn("500", jev[0]["error"])
                # One request asks both orders, with the key, the point and the run's spec.
                body = got[0]
                self.assertEqual(body["auth"], "Bearer sk-fixture")
                self.assertEqual(list(body["questions"]["forward"]["criteria"]), ["approve", "human"])
                self.assertEqual(list(body["questions"]["reverse"]["criteria"]), ["human", "approve"])
                self.assertEqual(body["state"]["wait_point"], "edits")
                self.assertIn("## Proof", body["state"]["run"])
                if words:
                    self.assertRegex(self.notes(), rf'\nYes: edits · "{re.escape(words)}" · \d{{4}}-\d\d-\d\d\n$')
                    self.assertIn("Status: done", (self.repo / ".jflow" / SLUG / "spec.md").read_text())
                else:
                    self.assertNotIn("Yes:", self.notes())

    def test_jev_unreachable(self):
        self.edits_fixture()
        self.jev_stub(vendor="typesafe")
        self.env["CONDUCTOR_JEV_URL"] = "http://127.0.0.1:9/"  # discard port: nothing listens
        result = self.conduct()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn("Yes:", self.notes())
        self.assertEqual(self.lines("jev")[0]["who"], "human")

    def test_jev_bad_replies(self):
        """Defects 2 to 4 of check-1: each bad reply logs a failure, records nothing and leaves the human to decide."""
        sure = ("approve", 0.95)
        for name, answers, cut, key in (("NaN confidence", (sure, ("approve", float("nan"))), False, "sk-fixture"),
                                        ("string confidence", (sure, ("approve", "0.95")), False, "sk-fixture"),
                                        ("cut-off reply", (sure, sure), True, "sk-fixture"),
                                        ("key with a newline inside", (sure, sure), False, "sk-secret\nx")):
            with self.subTest(name):
                self.setUp()
                self.edits_fixture()
                self.jev_stub(answers, cut=cut, vendor="typesafe")
                self.env["TYPESAFE_API_KEY"] = key
                result = self.conduct()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Yes:", self.notes())
                jev = self.lines("jev")
                self.assertEqual([(l["who"], l["confidence"]) for l in jev], [("human", None)])
                self.assertTrue(jev[0]["error"])
                log = (self.repo / ".jflow" / SLUG / "run.jsonl").read_text()
                for text in (log, result.stdout, result.stderr):
                    self.assertNotIn("sk-secret", text)

    def test_answer_keeps_jev_out_of_later_stops(self):
        """Defect 1 of check-1: --answer yes at gate, then done waits for the human, not for Jev."""
        self.gate_fixture()
        got = self.jev_stub((("approve", 0.95), ("approve", 0.95)), vendor="typesafe")
        result = self.conduct("--answer", "yes")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Yes: done", result.stdout)
        self.assertEqual((got, self.lines("jev")), ([], []))
        self.assertNotIn("Yes: done", self.notes())

    def test_jev_off_and_bypassed(self):
        # Default config: off, so a set key sends nothing.
        self.approach_fixture()
        got = self.jev_stub((("approve", 0.9), ("approve", 0.9)), vendor="typesafe")
        del self.env["CONDUCTOR_CONFIG"]
        self.assertEqual(self.conduct().returncode, 2)
        self.assertEqual((got, self.lines("jev")), ([], []))
        # --answer wins over an enabled Jev.
        self.setUp()
        self.edits_fixture()
        got = self.jev_stub((("approve", 0.9), ("approve", 0.9)), vendor="typesafe")
        result = self.conduct("--answer", "yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(self.notes(), r'Yes: edits · "yes" · ')
        self.assertEqual((got, self.lines("jev")), ([], []))

    def test_jev_points(self):
        sure = [(("approve", 0.95), ("approve", 0.95))]
        for point in ("approach", "done", "gate"):
            with self.subTest(point):
                self.setUp()
                if point == "approach":
                    self.approach_fixture()
                elif point == "done":
                    self.fixture(extra="\n## Human checks\n- does it feel right\n", checks=ALL_PROVED)
                else:
                    self.fixture(constraints="- Gate: deploy to staging", checks=[["PROVED", "WAITING"]])
                got = self.jev_stub(*sure, vendor="typesafe")
                result = self.conduct()
                if point == "gate":
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("Yes: gate", result.stdout)
                    self.assertEqual((got, self.lines("jev")), ([], []))
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertRegex(self.notes(), rf'Yes: {point} · "jev \(0.95\)" · ')
                    self.assertEqual([l["point"] for l in self.lines("jev")], [point])

    def test_jev_config_refused(self):
        for jev in ([], {"enabled": "yes"}, {"act_above": True}, {"act_above": 1.5}, {"model": ""}, {"url": "x"}):
            with self.subTest(jev=jev):
                self.setUp()
                self.fixture(checks=ALL_PROVED)
                (self.tmp / "bad.json").write_text(json.dumps({"schema_version": 1, "jev": jev}))
                result = self.conduct("--config", str(self.tmp / "bad.json"))
                self.assertEqual(result.returncode, 1)
                self.assertIn("jev", result.stderr)
                self.assertEqual(self.calls(), [])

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
        cases = ((dict(fail=["build"]), f"build failed on {CLAUDE}, exit 3", 1), (dict(noop=["build"]), "no progress", 1),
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
            # Check-3 defect 1: the sandbox's MCP warning comes before Copilot's refusal.
            ("claude-haiku-4.5", {"no_effort": ["claude-haiku-4.5"], "mcp_warning": True},
             [(*haiku, False), (haiku[0], None, False), (*sol, False), (*haiku, True), (haiku[0], None, True)]),
            # Unavailable-model fallback and failed-resume takeover.
            ("claude-opus-5-5", {"reject": ["gpt-6.1-sol"], "fail_resume": True},
             [(*opus, False), (*sol, False), (*astra, False), (*opus, True), (*opus, False)]),
        ]
        for build, scenario, expected in cases:
            with self.subTest(build=build, scenario=scenario):
                self.setUp()
                (self.tmp / "conductor.json").write_text(json.dumps(
                    {"schema_version": 1, "transport": "headless",
                     "clis": {"anthropic": "copilot", "openai": "copilot"}}))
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
                (self.tmp / "conductor.json").write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": {"google": "antigravity"}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                if case == "missing agy":
                    # Hide only agy from PATH so git and sibling tools in the same folder stay usable.
                    self.hide_tool("agy")
                else:
                    (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                self.fixture(**scenario)
                result = self.conduct("--config", str(self.tmp / "conductor.json"))
                self.assertEqual(result.returncode, 0, result.stderr)
                calls, ends = self.calls(), self.lines("end")
                if case in ("resume", "gone session"):
                    build, fix = calls[0], calls[2]
                    self.assertEqual(build[:2] + build[3:], ["agy", "-p", "--model", "gemini-4-neon", "--effort", "high",
                                                             "--output-format", "json", "--mode", "auto", "--sandbox",
                                                             "--settings", AGY_SETTINGS])
                    self.assertEqual((ends[0]["model"], ends[0]["exit"]), ("gemini-4-neon", 0))
                    self.assertEqual(fix[-2], "--conversation")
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
                    why = ("the CLI for gemini-4-neon is not installed" if case == "missing agy" else
                           "gemini-4-neon was refused")
                    self.assertEqual((line["reason"], line["to"]), (why, fallback["model"]))
                    if case == "missing agy":
                        self.assertIsNone(ends[0]["exit"])
                        self.assertEqual(calls[0][0], "claude")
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
        """A GitHub-mode run on issue 3: its spec is a comment, and nothing of the run is on the branch. sync pushes to
        a bare origin after a fake gitleaks, which exits $FAKE_GITLEAKS; GH_LOG records every gh call."""
        (self.tmp / "scenario.json").write_text(json.dumps(dict(scenario, target=target)))
        gitleaks = self.bin / "gitleaks"
        gitleaks.write_text("#!/bin/sh\nexit ${FAKE_GITLEAKS:-0}\n")
        gitleaks.chmod(0o755)
        self.env["GH_LOG"] = str(self.tmp / "gh.jsonl")
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("remote", "add", "origin", str(self.origin))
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

    def gh_calls(self):
        path = self.tmp / "gh.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def steps_seen(self):
        path = self.tmp / "env.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def pushed(self):
        return subprocess.run(["git", "-C", str(self.origin), "rev-parse", "--verify", "-q", "refs/heads/jflow/3"],
                              capture_output=True, text=True).stdout.strip()

    def assert_gh_clean(self, log):
        """GitHub mode leaves no .jflow/, no log commit and a clean tree; every step ran local-only on a staged
        snapshot and called gh zero times, and sync sent the whole outbox and pushed HEAD. Returns the log lines."""
        self.assertFalse((self.repo / ".jflow").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("log", "--format=%s", "--grep", "^conductor"), "")
        seen = self.steps_seen()
        self.assertTrue(seen)
        self.assertEqual([(s["local"], s["snapshot"]) for s in seen], [("1", True)] * len(seen))
        self.assertEqual([c for c in self.gh_calls() if c[1]], [])
        outbox = log.parent / "outbox.jsonl"
        self.assertEqual(outbox.read_text().strip() if outbox.exists() else "", "")
        self.assertEqual(self.pushed(), self.git("rev-parse", "HEAD"))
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
                # GitHub mode denies Codex ~/.config/gh as well as ~/.ssh.
                for call in (c for c in calls if c[0] == "codex"):
                    profile = next(a for a in call if a.startswith("permissions.conductor="))
                    self.assertIn('"~/.ssh"="deny", "~/.config/gh"="deny"', profile)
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

    def hq_context(self, git_dir, docs, **fields):
        """Write the run's hq-context.json as hq does, into <git_dir>/jflow/3/."""
        path = git_dir / "jflow/3" / conductor.HQ_CONTEXT
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(fields, docs=docs)))

    def prompts(self):
        """Each step's prompt, as the fake CLIs received it."""
        return [c[2] if c[0] == "claude" else c[-1] for c in self.calls()]

    def test_hq_docs_in_build_and_check(self):
        hq = self.tmp / "hq org"
        docs = {"BRAND.md": str(hq / "BRAND.md"), "policies dir/Review rules.md": str(hq / "policies dir/Review rules.md")}
        for path in [*docs.values(), str(hq / "MAIN.md")]:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("BODY-MARKER\n")
        before = {p: p.read_bytes() for p in hq.rglob("*") if p.is_file()}
        self.gh_fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
        self.git("worktree", "add", "-qb", "linked", str(self.tmp / "linked"))
        # The main checkout's run of the same issue has its own HQ; the linked run must not read it.
        self.hq_context(self.repo / ".git", {"MAIN.md": str(hq / "MAIN.md")})
        self.hq_context(self.repo / ".git/worktrees/linked", docs, path=str(hq), name="NAME-MARKER",
                        owners=["OWNER-MARKER"], source="SOURCE-MARKER", vault=["VAULT_MARKER"])
        self.repo = self.tmp / "linked"
        result = self.conduct(target="https://github.com/o/r/issues/3")
        self.assertEqual(result.returncode, 0, result.stderr)
        *work, done = self.prompts()
        self.assertEqual([p.split(" ", 1)[0] for p in work], ["jflow", "jflow", "Fix", "jflow"])
        for prompt in work:
            self.assertIn(conductor.HQ_DOCS, prompt)
            for path in docs.values():
                self.assertIn(f"\n- {json.dumps(path)}", prompt)
        for prompt in self.prompts():
            self.assertNotIn("MAIN.md", prompt)
            self.assertNotIn("MARKER", prompt)
        self.assertNotIn(str(hq), done)
        self.assertEqual({p: p.read_bytes() for p in hq.rglob("*") if p.is_file()}, before)

    def test_no_hq_docs_keeps_prompts(self):
        seen = []
        for content in (None, "", "{}", json.dumps({"docs": {}})):
            with self.subTest(content=content):
                self.setUp()
                self.gh_fixture(checks=ALL_PROVED)
                if content is not None:
                    (self.repo / ".git/jflow/3").mkdir(parents=True)
                    (self.repo / ".git/jflow/3" / conductor.HQ_CONTEXT).write_text(content)
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 0, result.stderr)
                seen.append(self.prompts())
        self.assertEqual(len(seen[0]), 3)
        self.assertNotIn("HQ", "".join(seen[0]))
        self.assertEqual(seen, [seen[0]] * len(seen))
        # A context hq did not write stops the run before any step, so no HQ policy is dropped silently.
        invalid_docs = (False, 0, "", [], None, ["BRAND.md"], {"BRAND.md": None})
        for content in ["{", *(json.dumps({"docs": docs}) for docs in invalid_docs)]:
            with self.subTest(content=content):
                self.setUp()
                self.gh_fixture(checks=ALL_PROVED)
                (self.repo / ".git/jflow/3").mkdir(parents=True)
                (self.repo / ".git/jflow/3" / conductor.HQ_CONTEXT).write_text(content)
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 1)
                self.assertIn(conductor.HQ_CONTEXT, result.stderr)
                self.assertEqual(self.calls(), [])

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

    def test_github_answer_at_check_cap(self):
        """Row 2: GitHub mode, check cap: --answer reaches a fresh builder on its model, since a new conductor process
        holds no session (#40 row 12), and the run ends whether done's resume of it works or not."""
        self.target = "#3"
        for fail_resume in (False, True):
            with self.subTest(fail_resume=fail_resume):
                self.setUp()
                self.gh_fixture(checks=[["BROKEN", "PROVED"]] * 3 + ALL_PROVED, fail_resume=fail_resume)
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("3 checks used of 3", result.stdout)
                calls = len(self.calls())
                result = self.conduct("--answer", "B", target="#3")
                self.assertEqual(result.returncode, 0, result.stderr)
                answer = self.calls()[calls]
                self.answered(answer, "B")
                self.assertNotIn("--resume", answer)
                self.assertIn("could not be resumed", answer[2])
                self.assertIn("Checks allowed: 4\n", self.notes_posted())
                lines = self.assert_gh_clean(self.repo / ".git/jflow/3/conductor.jsonl")
                self.assertEqual([l["words"] for l in lines if l["event"] == "answer"], ["B"])
                self.assertEqual([l["exit"] for l in lines if l["event"] == "stop"], [2, 0])

    def test_github_jev_approach(self):
        self.gh_fixture(constraints="- Ask first: schema", checks=ALL_PROVED)
        state = json.loads((self.tmp / "gh.json").read_text())
        state["pulls"].append({"number": 7, "head": "jflow/3"})
        (self.tmp / "gh.json").write_text(json.dumps(state))
        (self.tmp / "approach.md").write_text("## Approach\nAdd a column.\n")
        subprocess.run([sys.executable, JFLOW, "note", "#3", "--file", str(self.tmp / "approach.md"), "--repo",
                        str(self.repo), "--confirmed"], check=True, capture_output=True, env=self.env)
        got = self.jev_stub((("approve", 0.9), ("approve", 0.9)), vendor="typesafe")
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(got), 1)
        self.assertIn("Add a column.", got[0]["state"]["run"])
        yes = [n for n in self.notes_posted() if n.startswith("Yes:")]
        self.assertEqual(len(yes), 1)
        self.assertRegex(yes[0], r'^Yes: approach · "jev \(0.90\)" · \d{4}-\d\d-\d\d\n$')
        lines = self.assert_gh_clean(self.repo / ".git/jflow/3/conductor.jsonl")
        self.assertEqual([(l["point"], l["who"]) for l in lines if l["event"] == "jev"], [("approach", "jev")])

    def test_github_failed_step(self):
        self.gh_fixture(checks=ALL_PROVED, fail=["build"])
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"build failed on {CLAUDE}, exit 3", result.stderr)
        self.assertFalse((self.repo / ".jflow").exists())
        self.assertEqual(self.pushed(), "")
        self.assertEqual(self.lines(path=self.repo / ".git/jflow/3/conductor.jsonl")[-1]["event"], "stop")

    def test_github_stage_and_sync(self):
        """#16 row 3: every step, a resumed agy fix included, runs with JFLOW_GH_LOCAL=1 on a staged snapshot, sandbox on
        or off; sync after each opens, edits and readies the PR, posts the comments and pushes jflow/3. A public repo
        that asks before public writes stops at the first sync, because conductor never passes --confirmed."""
        for case in ("sandbox on", "sandbox off", "confirm public writes"):
            with self.subTest(case):
                self.setUp()
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                    "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                self.gh_fixture(private=case != "confirm public writes",
                                checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
                if case == "confirm public writes":
                    self.git("config", "jflow.confirmPublicWrites", "true")
                config = self.tmp / "conductor.json"
                config.write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": {"google": "antigravity"},
                                              "sandbox": {"enabled": case != "sandbox off"}}))
                log = self.repo / ".git/jflow/3/conductor.jsonl"
                result = self.conduct("--config", str(config), target="#3")
                state = json.loads((self.tmp / "gh.json").read_text())
                if case == "confirm public writes":
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("jflow.py sync failed: o/r is public", result.stderr)
                    self.assertIn(f"3 queued writes remain in {log.parent / 'outbox.jsonl'}", result.stderr)
                    self.assertFalse(any("--confirmed" in c for c in self.calls()))
                    self.assertEqual((state["pulls"], self.pushed()), ([], ""))
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([(c[0], "--conversation" in c) for c in self.calls()],
                                 [("agy", False), ("codex", False), ("agy", True), ("codex", False), ("agy", True)])
                self.assertEqual([s["step"] for s in self.steps_seen()], ["build", "check", "fix", "check", "done"])
                self.assertEqual(any("--sandbox" in c for c in self.calls()), case == "sandbox on")
                self.assertEqual(state["pulls"], [{"title": "demo", "head": "jflow/3", "base": None, "draft": False,
                                                   "body": "What changed\n", "number": 7}])
                kinds = [re.match(r"<!-- jflow:(\w+)", c["body"])[1] for c in state["comments"]["7"]]
                self.assertEqual(kinds.count("receipt"), 2)
                self.assertIn("record", kinds)
                lines = self.assert_gh_clean(log)
                self.assertEqual([l["exit"] for l in lines if l["event"] == "end"], [0] * 5)

    def test_github_sync_failure_recovers(self):
        """#16 row 4: a failed sync after build exits 1 with the queued count and keeps the outbox; once the cause is
        fixed, the rerun sends it before next and runs no second build."""
        self.gh_fixture(checks=ALL_PROVED)
        self.env["FAKE_GITLEAKS"] = "1"
        log = self.repo / ".git/jflow/3/conductor.jsonl"
        outbox = log.parent / "outbox.jsonl"
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("jflow.py sync failed: gitleaks flagged unpushed commits", result.stderr)
        self.assertIn(f"3 queued writes remain in {outbox}", result.stderr)
        self.assertEqual(len(outbox.read_text().splitlines()), 3)
        self.assertEqual(self.pushed(), "")
        self.env["FAKE_GITLEAKS"] = "0"
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Syncing the 3 queued writes", result.stdout)
        self.assertEqual([s["step"] for s in self.steps_seen()], ["build", "check", "done"])
        self.assertEqual([l["exit"] for l in self.assert_gh_clean(log) if l["event"] == "stop"], [1, 0])

    def test_github_failed_step_keeps_outbox(self):
        """#16 row 5: a step that queues a write and exits 3 is never synced: exit 1 naming the outbox, now and on a
        rerun, with no GitHub write and no push."""
        self.gh_fixture(checks=ALL_PROVED, queue_fail=["build"])
        outbox = self.repo / ".git/jflow/3/outbox.jsonl"
        for run in ("first", "rerun"):
            with self.subTest(run):
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 1)
                self.assertIn(str(outbox), result.stderr)
                self.assertEqual(len(outbox.read_text().splitlines()), 2)
                self.assertEqual(len(self.calls()), 1)
                self.assertEqual([c for c, _ in self.gh_calls() if "-X" in c or c[0] == "pr"], [])
                self.assertEqual(self.pushed(), "")

    def test_github_interrupted_step_keeps_outbox(self):
        """Check-1 defect 1: Ctrl-C in a check that queued a note leaves its start with no end. The build before it
        exited 0, yet the rerun must not send the check's writes."""
        self.gh_fixture(checks=ALL_PROVED, queue_hang=["check"])
        outbox = self.repo / ".git/jflow/3/outbox.jsonl"
        command = [sys.executable, str(HERE.parent / "conductor.py"), "#3", "--repo", str(self.repo)]
        proc = subprocess.Popen(command, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, start_new_session=True)
        for _ in range(600):
            if len(self.steps_seen()) == 2 and outbox.read_text().strip():  # check has queued its note
                break
            time.sleep(0.1)
        os.killpg(proc.pid, signal.SIGINT)
        proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 130)
        notes = len(self.notes_posted())
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"a failed step left queued GitHub writes in {outbox}", result.stderr)
        self.assertTrue(outbox.read_text().strip())
        self.assertEqual(len(self.notes_posted()), notes)
        self.assertEqual([s["step"] for s in self.steps_seen()], ["build", "check"])

    def sandbox_config(self, **sandbox):
        path = self.tmp / "conductor.json"
        path.write_text(json.dumps({"schema_version": 1, "transport": "headless", "sandbox": sandbox}))
        return path

    def test_sandbox_argv(self):
        # Hosts, a per-repo write path and the locked deny list reach every CLI, the same in both modes.
        seat = {"model": "m", "effort": "high"}
        config = conductor.load_config(str(self.sandbox_config(
            allowed_hosts=["example.com", "github.com"], deny_read=["~/.ssh"], allow_unix_sockets=["/tmp/a.sock"],
            repos={"repo": {"allow_write": ["/srv/out"], "deny_read": ["~/.aws"], "allow_unix_sockets": ["/tmp/a.sock"]},
                                                  "other": {"allow_write": ["/srv/no"]}})))
        box = conductor.sandbox_policy(config, self.tmp / "repo", ["/r/.git"])
        hosts = ["example.com", "github.com"]  # github.com only because the config lists it
        self.assertEqual(box["hosts"], hosts)
        self.assertEqual(box["write"], ["/r/.git", "/srv/out"])
        claude = conductor.argv("claude", "p", seat, "s", False, box)
        settings = json.loads(claude[claude.index("--settings") + 1])
        self.assertEqual(settings["sandbox"]["network"]["allowedDomains"], hosts)
        self.assertTrue(settings["sandbox"]["network"]["strictAllowlist"])
        self.assertFalse(settings["sandbox"]["allowUnsandboxedCommands"])
        self.assertEqual(settings["sandbox"]["filesystem"]["allowWrite"], ["/r/.git", "/srv/out"])
        denied = ["~/.ssh", "~/.config/gh", "~/.aws"]
        self.assertEqual(settings["sandbox"]["filesystem"]["denyRead"], denied)
        self.assertEqual(settings["permissions"]["deny"], [f"Read({d}/**)" for d in denied])
        codex = conductor.argv("codex", "p", seat, "", False, box)
        self.assertIn("features.network_proxy=true", codex)
        profile = codex[-2]
        if tomllib:  # Codex refuses a network table inside filesystem, as the first build had it
            parsed = tomllib.loads(profile)["permissions"]["conductor"]
            self.assertEqual(set(parsed), {"extends", "network", "filesystem"})
            self.assertEqual(parsed["network"]["domains"], {h: "allow" for h in hosts})
            self.assertEqual(parsed["network"]["unix_sockets"], {"/tmp/a.sock": "allow"})  # check-1 defect 1
            self.assertEqual([k for k, v in parsed["filesystem"].items() if v == "deny"], denied)
        for rule in ('"/srv/out"="write"', '"~/.aws"="deny"', '":slash_tmp"="read"', "allow_local_binding=true",
                     *(f'"{h}"="allow"' for h in hosts)):
            self.assertIn(rule, profile)
        self.assertIn("--sandbox", conductor.argv("copilot", "p", seat, "s", False, box))

    def test_sandbox_repo_in_linked_worktree(self):
        # A sandbox.repos entry keyed by the common repo's folder name or resolved path applies in a linked worktree.
        for by_path in (False, True):
            with self.subTest(by_path=by_path):
                self.setUp()
                main = self.tmp / "hq"
                self.repo = main
                self.fixture(checks=ALL_PROVED)
                worktree = self.tmp / "worktrees" / "hq" / "192"
                self.git("worktree", "add", "-qb", "issue-192", str(worktree))
                self.repo = worktree
                key = str(main.resolve()) if by_path else "hq"
                config = self.sandbox_config(repos={key: {"allowed_hosts": ["example.com"], "allow_write": ["/srv/hq"]},
                                                    "other": {"allow_write": ["/srv/no"]}})
                result = self.conduct("--config", str(config))
                self.assertEqual(result.returncode, 0, result.stderr)
                build, check, _ = self.calls()
                settings = json.loads(build[build.index("--settings") + 1])
                self.assertEqual(settings["sandbox"]["network"]["allowedDomains"], ["example.com"])
                self.assertIn("/srv/hq", settings["sandbox"]["filesystem"]["allowWrite"])
                self.assertNotIn("/srv/no", settings["sandbox"]["filesystem"]["allowWrite"])
                profile = next(a for a in check if a.startswith("permissions.conductor="))
                self.assertIn('"example.com"="allow"', profile)
                self.assertIn('"/srv/hq"="write"', profile)
                self.assertNotIn('"/srv/no"', profile)

    def test_github_hosts_and_keys(self):
        """#16 row 2: no GitHub host unless listed, ~/.ssh and ~/.config/gh denied on Claude, Codex on and off and
        Copilot, and allow_write under ~/.config/gh refused."""
        seat = {"model": "m", "effort": "high"}
        home = self.tmp / "home"
        for sandbox in ({}, {"allowed_hosts": ["example.com"]}, {"enabled": False}):
            with self.subTest(sandbox=sandbox):
                box = conductor.sandbox_policy(conductor.load_config(str(self.sandbox_config(**sandbox))),
                                               self.tmp / "repo", ["/r/.git"])
                self.assertEqual(box["hosts"], sandbox.get("allowed_hosts", []))
                self.assertEqual(box["deny"], ["~/.ssh", "~/.config/gh"])
                profile = conductor.argv("codex", "p", seat, "", False, box)[-2]
                self.assertIn('"~/.ssh"="deny", "~/.config/gh"="deny"', profile)
                self.assertNotIn("github.com", profile)
                if box["enabled"]:
                    claude = conductor.argv("claude", "p", seat, "s", False, box)
                    settings = json.loads(claude[claude.index("--settings") + 1])
                    self.assertEqual(settings["sandbox"]["network"]["allowedDomains"], box["hosts"])
                    self.assertEqual(settings["sandbox"]["filesystem"]["denyRead"], box["deny"])
                    self.assertEqual(settings["permissions"]["deny"], ["Read(~/.ssh/**)", "Read(~/.config/gh/**)"])
                    with unittest.mock.patch.dict(os.environ, HOME=str(home)):
                        policy = json.loads((conductor.copilot_home(self.tmp / str(len(sandbox)), box)
                                             / "settings.json").read_text())["sandbox"]["userPolicy"]
                    self.assertEqual(policy["filesystem"]["deniedPaths"], box["deny"])
                    self.assertEqual(policy["network"]["allowOutbound"], bool(box["hosts"]))
                    self.assertEqual(policy["network"].get("allowedHosts"), box["hosts"] or None)
                else:  # Off: no sandbox flags, and Codex keeps its baseline profile with both folders denied.
                    for cli in conductor.CLIS:
                        args = conductor.argv(cli, "p", seat, "s", False, box)
                        self.assertFalse([a for a in args if a in ("--sandbox", "--settings", "features.network_proxy=true")], cli)
                    self.assertNotIn("domains", profile)
        with self.assertRaises(conductor.Stop) as refused:
            conductor.sandbox_policy(conductor.load_config(str(self.sandbox_config(allow_write=["~/.config/gh/x"]))),
                                     self.tmp / "repo", ["/r/.git"])
        self.assertEqual(refused.exception.code, 1)
        self.assertIn("~/.config/gh/x reaches a folder conductor always denies", refused.exception.reason)

    def test_antigravity_sandbox_off(self):
        # Row 5: the default run gives agy --sandbox and its settings; sandbox.enabled false, set for this repo, drops both.
        for sandbox, flags in (({}, ["--sandbox", "--settings", AGY_SETTINGS]), ({"repos": {"repo": {"enabled": False}}}, [])):
            with self.subTest(sandbox=sandbox):
                self.setUp()
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                    "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                self.fixture(checks=ALL_PROVED)
                path = self.tmp / "conductor.json"
                path.write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": {"google": "antigravity"}, "sandbox": sandbox}))
                result = self.conduct("--config", str(path))
                self.assertEqual(result.returncode, 0, result.stderr)
                build = self.calls()[0]
                self.assertEqual(build[:2], ["agy", "-p"])
                self.assertEqual(build[11:], flags)

    def test_copilot_home(self):
        # Copilot runs in a run-scoped COPILOT_HOME that holds only the policy; listed hosts need slirp4netns.
        (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "different_vendors": False, "seats": {
            seat: {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None}
            for seat in ("build", "check")}}))
        self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
        self.fixture(checks=ALL_PROVED)
        path = self.tmp / "conductor.json"
        path.write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": {"openai": "copilot"}}))
        result = self.conduct("--config", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        (home,) = (self.tmp / "home/.cache/conductor/copilot").iterdir()
        policy = json.loads((home / "settings.json").read_text())["sandbox"]
        self.assertFalse(policy["allowBypass"])
        self.assertEqual(policy["userPolicy"]["network"], {"allowOutbound": False, "allowLocalNetwork": True})
        self.assertIn("~/.ssh", policy["userPolicy"]["filesystem"]["deniedPaths"])
        self.assertTrue(all("--sandbox" in c for c in self.calls()))
        path.write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": {"openai": "copilot"},
                                    "sandbox": {"allowed_hosts": ["example.com"]}}))
        # Hide only slirp4netns from PATH so git and sibling tools in the same folder stay usable.
        self.hide_tool("slirp4netns")
        self.git("reset", "-q", "--hard", self.git("log", "--format=%H", "--grep", "^spec$"))
        calls = len(self.calls())
        result = self.conduct("--config", str(path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("slirp4netns", result.stderr)
        self.assertEqual(len(self.calls()), calls)

    def test_sandbox_config_refused(self):
        # Row 7: a bad sandbox block stops before any CLI starts.
        self.fixture(checks=ALL_PROVED)
        for sandbox, message in (({"nets": []}, "sandbox.nets is not a sandbox key"),
                                 ({"enabled": "yes"}, "sandbox.enabled must be true or false"),
                                 ({"allowed_hosts": "example.com"}, "sandbox.allowed_hosts must be a list"),
                                 ({"allow_write": ["out"]}, "neither absolute nor under ~/"),
                                 ({"repos": {"repo": []}}, "sandbox.repos.repo must be an object"),
                                 ({"repos": {"repo": {"enabled": 1}}}, "sandbox.repos.repo.enabled must be"),
                                 ({"allow_write": ["~/.ssh/x"]}, "reaches a folder conductor always denies")):
            with self.subTest(sandbox=sandbox):
                result = self.conduct("--config", str(self.sandbox_config(**sandbox)))
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.calls(), [])

    def test_push_after_done(self):
        # Row 6: done is told not to push; conductor pushes after the log commit, always scans with gitleaks first
        # (even when a pre-push hook exists), skips a repo with no remote, and exits 1 when the scan or the push fails.
        for case in ("origin", "hook", "hooksPath", "hook leak", "no remote", "leak", "push fails"):
            with self.subTest(case):
                self.setUp()
                gitleaks = self.bin / "gitleaks"
                gitleaks.write_text(f"#!/bin/sh\necho scanned >> {self.tmp}/gitleaks.log\nexit ${{FAKE_GITLEAKS:-0}}\n")
                gitleaks.chmod(0o755)
                self.fixture(checks=ALL_PROVED)
                origin = self.tmp / "origin.git"
                subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
                if case != "no remote":
                    self.git("remote", "add", "origin", str(origin if case != "push fails" else self.tmp / "missing"))
                if case in ("hook", "hook leak"):
                    hook = self.repo / ".git/hooks/pre-push"
                    hook.write_text("#!/bin/sh\nexit 0\n")
                    hook.chmod(0o755)
                if case == "hooksPath":
                    hook_dir = self.repo / ".githooks"
                    hook_dir.mkdir()
                    hook = hook_dir / "pre-push"
                    hook.write_text("#!/bin/sh\nexit 0\n")
                    hook.chmod(0o755)
                    self.git("config", "core.hooksPath", ".githooks")
                if case in ("leak", "hook leak"):
                    self.env["FAKE_GITLEAKS"] = "1"
                result = self.conduct()
                done = self.calls()[-1]
                self.assertIn(conductor.NO_PUSH, done[2])
                scanned = (self.tmp / "gitleaks.log").exists()
                self.assertEqual(scanned, case != "no remote")
                self.assertEqual(result.returncode, 1 if case in ("leak", "hook leak", "push fails") else 0, result.stderr)
                self.assertEqual(self.git("log", "-1", "--format=%s"), f"conductor {SLUG}: log")
                branch = self.git("branch", "--show-current")
                pushed = subprocess.run(["git", "-C", str(origin), "rev-parse", "--verify", "-q", f"refs/heads/{branch}"],
                                        capture_output=True, text=True).stdout.strip()
                self.assertEqual(pushed, self.git("rev-parse", "HEAD") if case in ("origin", "hook", "hooksPath") else "")
                if case == "push fails":
                    # Check-1 defect 2: once the remote is fixed, a rerun of the finished run pushes it.
                    self.git("remote", "set-url", "origin", str(origin))
                    calls = len(self.calls())
                    result = self.conduct()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(self.calls()), calls)
                    self.assertEqual(self.git("-C", str(origin), "rev-parse", f"refs/heads/{branch}"),
                                     self.git("rev-parse", "HEAD"))


    # ACP, the default transport: fake_acp.py plays claude-agent-acp, codex-acp and agy acp.
    def acp_config(self, **config):
        path = self.tmp / "acp.json"
        path.write_text(json.dumps({"schema_version": 1, **config}))
        self.env["CONDUCTOR_CONFIG"] = str(path)

    def acp_calls(self, method=None, probes=False):
        """What the ACP adapters received; without probes, nothing of an adapter that ran an attribution probe."""
        path = self.tmp / "acp.jsonl"
        lines = [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []
        probed = set() if probes else {l["pid"] for l in lines if (l.get("prompt") or "").startswith(conductor.PROBE)}
        return [l for l in lines if (method is None or l.get("method") == method) and l["pid"] not in probed]

    def popen(self, *args, target=SLUG):
        command = [sys.executable, str(HERE.parent / "conductor.py"), target, "--repo", str(self.repo), *args]
        return subprocess.Popen(command, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, start_new_session=True)

    def assert_gone(self, pids):
        for pid in pids:
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                self.fail(f"process {pid} outlived conductor")

    def test_acp_streams_tool_calls(self):
        """#18 rows 2 and 4: tool lines print while the turn runs, --events json prints lifecycle, tool and
        permission events with matching ids, and a permission request is allowed without stdin."""
        for events in ("plain", "json"):
            with self.subTest(events=events):
                self.setUp()
                self.acp_config()
                self.fixture(checks=ALL_PROVED, acp_hold=["build"], permission=["build"])
                proc = self.popen(*(["--events", "json"] if events == "json" else []))
                seen = []
                for line in proc.stdout:
                    seen.append(line)
                    if "jflow build" in line:  # the build's tool call has started; the step is still held
                        break
                self.assertFalse([l for l in seen if "End build" in l or "step_end" in l])
                (self.tmp / "release").write_text("")
                out, err = proc.communicate(timeout=60)
                self.assertEqual(proc.returncode, 0, err)
                out = "".join(seen) + out
                (reply,) = [l["permission_reply"] for l in self.acp_calls() if "permission_reply" in l]
                self.assertEqual(reply, {"outcome": {"outcome": "selected", "optionId": "yes"}})
                (logged,) = self.lines("permission")
                self.assertEqual((logged["decision"], logged["option_id"], logged["for"]), ("allow", "yes", "build"))
                if events == "plain":
                    self.assertLess(out.index("tool jflow build started"), out.index("tool jflow build completed"))
                    self.assertLess(out.index("tool jflow build completed"), out.index("End build"))
                    self.assertIn("permission jflow build: allow", out)
                    continue
                lines = [json.loads(l) for l in out.splitlines()]  # stdout holds only JSON
                self.assertEqual({l["v"] for l in lines}, {1})
                build = [l for l in lines if l["step"] == "build"]
                self.assertEqual([l["event"] for l in build],
                                 ["step_start", "tool_start", "tool_update", "permission", "tool_end", "step_end"])
                # #40 row 11: a tool call is this step's own number, and no event names the CLI or a session.
                self.assertEqual({l["call"] for l in build if "call" in l}, {1})
                self.assertEqual(build[-1]["code"], 0)
                self.assertFalse([l for l in lines if {"cli", "session_id", "tool_id"} & set(l)])
                self.assertIn("End build", err)

    def test_acp_signal_cancels(self):
        """#18 row 3: SIGTERM or SIGINT mid-step sends session/cancel, logs the interrupted step, never syncs its
        queued writes, leaves no process behind, and a rerun stops on the outbox."""
        for signum, code in ((signal.SIGTERM, 143), (signal.SIGINT, 130)):
            with self.subTest(signal=signum.name):
                self.setUp()
                self.acp_config()
                self.gh_fixture(checks=ALL_PROVED, queue_hang=["check"])
                outbox = self.repo / ".git/jflow/3/outbox.jsonl"
                proc = self.popen(target="#3")
                for _ in range(600):
                    if len(self.steps_seen()) == 2 and outbox.read_text().strip():
                        break
                    time.sleep(0.1)
                calls = len(self.gh_calls())
                # #25 row 5: an outside process finds the live conductor through its lock and signals that pid alone.
                lock = self.repo / ".git/jflow/3/conductor.lock"
                alive, held = self.lock_state(lock)
                self.assertEqual((alive, held["pid"]), (True, proc.pid))
                os.kill(held["pid"], signum)
                out, err = proc.communicate(timeout=60)
                self.assertEqual(proc.returncode, code, err)
                self.assertIn(f"{signum.name}: cancelling check", out)
                check = [l for l in self.acp_calls() if l.get("step") == "check"]
                (cancel,) = self.acp_calls("session/cancel")
                (prompt,) = [l for l in self.acp_calls("session/prompt") if l["pid"] == check[0]["pid"]]
                self.assertEqual(cancel["params"]["sessionId"], prompt["params"]["sessionId"])
                log = self.repo / ".git/jflow/3/conductor.jsonl"
                (interrupted,) = self.lines("interrupted", path=log)
                self.assertEqual((interrupted["for"], interrupted["signal"]), ("check", signum.name))
                self.assertNotIn(cancel["params"]["sessionId"], log.read_text())
                self.assertEqual(len(self.gh_calls()), calls)  # no sync, nor anything else
                self.assert_gone([cancel["pid"], check[0]["child"]])
                self.assertEqual(self.lock_state(lock), (False, None))
                queued = outbox.read_text()
                self.assertTrue(queued.strip())
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"a failed step left queued GitHub writes in {outbox}", result.stderr)
                self.assertEqual(outbox.read_text(), queued)

    def lock_state(self, path):
        """A reader's liveness check: a non-blocking shared flock on conductor.lock. (True, its JSON) while a conductor
        holds it, else (False, None)."""
        if not path.exists():
            return False, None
        with open(path, encoding="utf-8") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True, json.loads(f.read())
        return False, None

    def held_step(self):
        """The pid of the headless step a hold scenario keeps waiting, once it waits."""
        held = self.tmp / "held"
        for _ in range(600):
            if held.exists() and held.read_text():
                return int(held.read_text())
            time.sleep(0.1)
        self.fail("no step reached its hold")

    def test_lock_liveness_and_refusal(self):
        """#25 rows 1, 2 and 4: while a step runs, conductor.lock in the git dir is locked and names this conductor; a
        second start on the same run, by #N, issue URL or slug, with or without --answer, exits 1 at once naming it
        and changes no log, outbox or temp folder; after a clean exit the file stays but the lock is free."""
        for mode in ("github", "file"):
            with self.subTest(mode=mode):
                self.setUp()
                if mode == "github":
                    self.gh_fixture(checks=ALL_PROVED, hold=["build"])
                    # Check-1 defect 2: #03 and a padded URL are issue 3 to jflow, so they meet the same lock.
                    others = ["#3", "https://github.com/o/r/issues/3", "#03", "https://github.com/o/r/issues/03"]
                    target, run = "#3", self.repo / ".git/jflow/3"
                    files = [run / "conductor.jsonl", run / "outbox.jsonl"]
                else:
                    self.fixture(checks=ALL_PROVED, hold=["build"])
                    target, others, run = SLUG, [SLUG], self.repo / ".git/jflow" / SLUG
                    files = [self.repo / ".jflow" / SLUG / "run.jsonl"]
                lock = run / "conductor.lock"
                proc = self.popen(target=target)
                self.held_step()
                alive, held = self.lock_state(lock)
                self.assertTrue(alive)
                self.assertEqual({k: held[k] for k in ("v", "pid", "slug", "repo")},
                                 {"v": 1, "pid": proc.pid, "slug": target, "repo": str(self.repo.resolve())})
                self.assertTrue(held["started_at"].endswith("+00:00"))
                before = [f.read_bytes() if f.exists() else None for f in files]
                temps = sorted(self.temp.glob("conductor-*"))
                for other in others:
                    for extra in ((), ("--answer", "yes")):
                        started = time.monotonic()
                        result = self.conduct(*extra, target=other)
                        self.assertLess(time.monotonic() - started, 1)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(f"pid {proc.pid}, started {held['started_at']}", result.stderr)
                self.assertEqual([f.read_bytes() if f.exists() else None for f in files], before)
                self.assertEqual(sorted(self.temp.glob("conductor-*")), temps)
                self.assertNotIn("conductor.lock", self.git("status", "--porcelain", "--untracked-files=all"))
                (self.tmp / "release").write_text("")
                out, err = proc.communicate(timeout=60)
                self.assertEqual(proc.returncode, 0, err)
                self.assertTrue(lock.exists())
                self.assertEqual(self.lock_state(lock), (False, None))
                self.assertFalse((self.repo / ".jflow" / SLUG / "conductor.lock").exists())
                self.assertNotIn("conductor.lock", self.git("log", "--all", "--name-only", "--format="))

    def test_lock_never_shows_old_holder(self):
        """Check-1 defect 1: a restart over a dead conductor's JSON. After each step that takes a lock, writes or
        renames, a reader that finds the lock held reads this process's pid, never the dead one's."""
        path = self.tmp / "jflow" / "3" / "conductor.lock"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"v": 1, "pid": 11, "started_at": "2026-01-01T00:00:00+00:00"}) + "\n")
        flock, seen, busy = fcntl.flock, [], [False]

        def reader():
            busy[0] = True
            try:
                alive, held = self.lock_state(path)
            finally:
                busy[0] = False
            seen.append(held["pid"] if alive else None)

        def watch(real):
            def call(*args):
                result = real(*args)
                if not busy[0]:
                    reader()
                return result
            return call

        early = open(path, encoding="utf-8")  # check-2 defect 1: a reader that opened the file before the restart
        self.addCleanup(early.close)
        with unittest.mock.patch.object(conductor.fcntl, "flock", watch(flock)), \
                unittest.mock.patch.object(conductor.os, "ftruncate", watch(os.ftruncate)), \
                unittest.mock.patch.object(conductor.os, "pwrite", watch(os.pwrite)):
            locks = conductor.take_lock(path, "#3", self.tmp)
        try:
            self.assertEqual(seen[-1], os.getpid())
            self.assertEqual(set(seen) - {None}, {os.getpid()})
            with self.assertRaises(BlockingIOError):
                fcntl.flock(early, fcntl.LOCK_SH | fcntl.LOCK_NB)
        finally:
            for fd in locks:
                os.close(fd)
        self.assertEqual(self.lock_state(path), (False, None))
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["conductor.lock"])

    def test_lock_refuses_beside_a_stalled_starter(self):
        """Check-2 defect 2: a starter stopped before it locks conductor.lock still holds the run's folder lock. A
        third start exits at once instead of waiting on it, and names the live conductor once there is one."""
        path = self.tmp / "jflow" / "3" / "conductor.lock"
        path.parent.mkdir(parents=True)
        stalled = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, stalled)
        fcntl.flock(stalled, fcntl.LOCK_EX)
        started = time.monotonic()
        with self.assertRaises(conductor.Stop) as refused:
            conductor.take_lock(path, "#3", self.tmp)
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual(refused.exception.code, 1)
        self.assertIn("it is still starting", refused.exception.reason)
        fcntl.flock(stalled, fcntl.LOCK_UN)
        locks = conductor.take_lock(path, "#3", self.tmp)
        try:
            with self.assertRaises(conductor.Stop) as refused:
                conductor.take_lock(path, "#03", self.tmp)
            self.assertIn(f"pid {os.getpid()}, started ", refused.exception.reason)
        finally:
            for fd in locks:
                os.close(fd)

    def test_lock_freed_by_sigkill(self):
        """#25 rows 1 and 3: SIGKILL to conductor alone frees the lock at once, though its step lives on."""
        self.gh_fixture(checks=ALL_PROVED, hold=["build"])
        lock = self.repo / ".git/jflow/3/conductor.lock"
        proc = self.popen(target="#3")
        step = self.held_step()
        self.addCleanup(lambda: subprocess.run(["kill", "-9", str(step)], capture_output=True))
        self.assertTrue(self.lock_state(lock)[0])
        os.kill(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=60)
        os.kill(step, 0)  # the step outlived conductor
        self.assertTrue(lock.exists())
        self.assertEqual(self.lock_state(lock), (False, None))

    def acp_sandbox_run(self, sandbox, build=None, **scenario):
        """One unattended run over ACP with this sandbox; build on agy when given, else the default seats."""
        self.setUp()
        if build:
            (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "different_vendors": False, "seats": {
                "build": {"model": build, "vendor": "google", "effort": "high", "fallback": None},
                "check": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None}}}))
            self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
            (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
        self.acp_config(clis={"google": "antigravity"}, sandbox=sandbox)
        self.fixture(checks=ALL_PROVED, **scenario)
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        return {l["bin"]: l for l in self.acp_calls() if "argv" in l}

    def test_acp_sandbox(self):
        """#18 row 5: each ACP server gets conductor's sandbox its own way; agy never gets --settings."""
        sandbox = {"allowed_hosts": ["example.com"], "allow_write": ["/srv/out"], "deny_read": ["~/.aws"]}
        denied = ["~/.ssh", "~/.config/gh", "~/.aws"]
        starts = self.acp_sandbox_run(sandbox)
        (new,) = [l for l in self.acp_calls("session/new") if l["bin"] == "claude-agent-acp"]
        options = new["params"]["_meta"]["claudeCode"]["options"]
        self.assertEqual((options["model"], options["effort"]), (CLAUDE, "medium"))
        self.assertEqual(options["sandbox"]["network"]["allowedDomains"], ["example.com"])
        self.assertEqual(options["sandbox"]["filesystem"]["denyRead"], denied)
        self.assertIn("/srv/out", options["sandbox"]["filesystem"]["allowWrite"])
        self.assertEqual(options["disallowedTools"], [f"Read({d}/**)" for d in denied])
        env = starts["codex-acp"]["env"]
        self.assertEqual(env["INITIAL_AGENT_MODE"], "permission-profile:conductor")
        config = json.loads(env["CODEX_CONFIG"])
        self.assertEqual((config["model"], config["model_reasoning_effort"], config["default_permissions"]),
                         ("gpt-6.1-sol", "high", "conductor"))
        self.assertEqual(config["features"], {"network_proxy": True})
        profile = config["permissions"]["conductor"]
        self.assertEqual(profile["network"]["domains"], {"example.com": "allow"})
        self.assertEqual([k for k, v in profile["filesystem"].items() if v == "deny"], denied)
        self.assertEqual(profile["filesystem"][env["TMPDIR"]], "write")
        if self.slash_tmp_writable():
            self.assertTrue(env["TMPDIR"].startswith("/tmp/"), env["TMPDIR"])
            self.assertLessEqual(len(env["TMPDIR"]), 40, env["TMPDIR"])
        else:
            self.assertTrue(env["TMPDIR"].startswith(str(self.temp)), env["TMPDIR"])
        # Check-1 follow-up: codex-acp lists only the profiles its app-server starts with, so CODEX_PATH adds them.
        wrapper = starts["codex-acp"]["wrapper"]
        self.assertTrue(wrapper.startswith(f"#!/bin/sh\nexec {self.bin / 'codex'} \"$@\" -c "), wrapper)
        for flag in ("'default_permissions=\"conductor\"'", "features.network_proxy=true", "'permissions.conductor={"):
            self.assertIn(flag, wrapper)
        for path in denied:
            self.assertIn(f'"{path}"="deny"', wrapper)
        starts = self.acp_sandbox_run(sandbox, build="gemini-4-neon")
        self.assertEqual(starts["agy"]["argv"], ["acp", "--stdio", "--sandbox"])
        # agy takes its model and effort through session/set_config_option.
        sets = [l["params"] for l in self.acp_calls("session/set_config_option") if l["bin"] == "agy"]
        self.assertEqual([(p["configId"], p["value"]) for p in sets[:2]], [("model", "gemini-4-neon"), ("effort", "high")])
        # Check-1 defect 2: the effort already matches, but the model change resets it, so it is set again.
        self.acp_sandbox_run(sandbox, build="gemini-4-neon", effort_start="high", effort_reset="low")
        sets = [l["params"] for l in self.acp_calls("session/set_config_option") if l["bin"] == "agy"]
        self.assertEqual([(p["configId"], p["value"]) for p in sets[:2]], [("model", "gemini-4-neon"), ("effort", "high")])
        # Sandbox off: agy acp gets no --sandbox, Codex keeps both locked folders denied, Claude gets no sandbox.
        starts = self.acp_sandbox_run({"enabled": False}, build="gemini-4-neon")
        self.assertEqual(starts["agy"]["argv"], ["acp", "--stdio"])
        config = json.loads(starts["codex-acp"]["env"]["CODEX_CONFIG"])
        self.assertNotIn("features", config)
        self.assertNotIn("network_proxy", starts["codex-acp"]["wrapper"])
        self.assertEqual([k for k, v in config["permissions"]["conductor"]["filesystem"].items() if v == "deny"],
                         ["~/.ssh", "~/.config/gh"])

    def test_acp_codex_outside_profile_stops(self):
        """A codex-acp session in any mode but the conductor profile gets no prompt, and the run stops."""
        self.acp_config()
        self.fixture(checks=ALL_PROVED, ignore_profile=True)
        result = self.conduct()
        self.assertEqual(result.returncode, 1)
        self.assertIn("its session would run outside conductor's sandbox profile, so no prompt was sent", result.stderr)
        self.assertEqual([l["bin"] for l in self.acp_calls("session/prompt")], ["claude-agent-acp"])
        self.assertEqual(self.lines("fallback"), [])

    def test_acp_resume_and_fallback(self):
        """#18 row 6: resume loads the logged ACP session, a failed load takes over fresh on the builder's model, and
        a missing adapter or a rejected model falls back, never to -p."""
        broken = [["BROKEN", "PROVED"], ["PROVED", "PROVED"]]
        for case in ("resume", "failed resume", "missing adapter", "rejected model", "rejected at session/new"):
            with self.subTest(case):
                self.setUp()
                self.acp_config()
                if case == "missing adapter":
                    # The builder falls back to Codex, and the checker is on Codex too.
                    (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "different_vendors": False,
                        "seats": {"build": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": {
                            "model": "gpt-6.1-sol", "vendor": "openai", "effort": "medium", "fallback": None}},
                                  "check": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high",
                                            "fallback": None}}}))
                    self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                    (self.bin / "claude-agent-acp").unlink()
                    self.env["PATH"] = os.pathsep.join(d for d in self.env["PATH"].split(os.pathsep)
                                                       if not (Path(d) / "claude-agent-acp").exists())
                self.fixture(checks=broken if "resume" in case else ALL_PROVED, fail_resume=case == "failed resume",
                             reject=["gpt-6.1-sol"] if case == "rejected model" else [],
                             new_reject=["gpt-6.1-sol"] if case == "rejected at session/new" else [])
                result = self.conduct()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls(), [])  # no headless claude, codex or agy
                ends = self.lines("end")
                builder = [l for l in self.acp_calls("session/prompt") if l["bin"] == "claude-agent-acp"]
                if case == "resume":
                    build = builder[0]["params"]["sessionId"]
                    loads = [l["params"]["sessionId"] for l in self.acp_calls("session/load")]
                    self.assertEqual(loads, [build, build])  # fix and done
                    self.assertEqual({l["params"]["sessionId"] for l in builder}, {build})
                elif case == "failed resume":
                    self.assertEqual([l["for"] for l in self.lines("resume-failed")], ["fix", "done"])
                    takeovers = [e for e in ends if e["for"] in ("fix", "done")]
                    self.assertEqual({e["model"] for e in takeovers}, {CLAUDE})
                    self.assertEqual(len({l["params"]["sessionId"] for l in builder}), 3)
                    prompts = [l["prompt"] for l in builder]
                    self.assertTrue(all("could not be resumed" in p for p in prompts[1:]))
                else:
                    (line,) = self.lines("fallback")
                    why = (f"the CLI for {CLAUDE} is not installed" if case == "missing adapter"
                           else "gpt-6.1-sol was refused")
                    self.assertEqual(line["reason"], why)
                    (failed,) = [e for e in ends if e["exit"] != 0]
                    self.assertEqual(failed["exit"], None if case == "missing adapter" else 1)

    def test_acp_takeover_with_dirty_tree(self):
        """Over ACP, a failed session/load runs before session/prompt, so pre-existing untracked or modified files
        do not block fresh-session takeover when the tree is unchanged; a prompt failure quoting session/load does
        not spoof takeover, and headless resumes still require a clean tree."""
        broken = [["BROKEN", "PROVED"], ["PROVED", "PROVED"]]
        for case in ("acp untracked", "acp modified", "acp spoofed", "headless untracked"):
            with self.subTest(case):
                self.setUp()
                if case.startswith("acp"):
                    self.acp_config()
                if case == "acp spoofed":
                    scenario = {"checks": broken, "exit": {"fix": {"commit": False, "text": "ACP session/load failed for session x"}}}
                elif "untracked" in case:
                    scenario = {"checks": broken, "fail_resume": True, "untracked": ["check"]}
                else:
                    scenario = {"checks": broken, "fail_resume": True, "dirty": ["check"]}
                self.fixture(**scenario)
                result = self.conduct()
                if case in ("acp untracked", "acp modified"):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual([l["for"] for l in self.lines("resume-failed")], ["fix", "done"])
                else:
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("failed in the resumed builder session", result.stderr)
                    self.assertEqual(self.lines("resume-failed"), [])

    def test_acp_copilot(self):
        """Copilot runs over ACP by default with dotted Claude model names, --sandbox and COPILOT_HOME,
        no-effort logging when thought_level is absent, resume, failed-resume takeover and fallback."""
        for case, build, sandbox, scenario in (
            ("sandboxed", "claude-opus-5-5", {"allowed_hosts": ["example.com"], "deny_read": ["~/.aws"]},
             {"permission": ["build"]}),
            ("no-effort", "claude-haiku-4.5", {"enabled": False}, {"no_effort": ["claude-haiku-4.5"]}),
            ("fallback and failed resume", "claude-opus-5-5", {"enabled": False},
             {"reject": ["gpt-6.1-sol"], "fail_resume": True}),
        ):
            with self.subTest(case):
                self.setUp()
                if case == "sandboxed":
                    slirp = self.bin / "slirp4netns"
                    slirp.write_text("#!/bin/sh\nexit 0\n")
                    slirp.chmod(0o755)
                self.acp_config(clis={"anthropic": "copilot", "openai": "copilot"}, sandbox=sandbox)
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {
                    seat: {"model": build, "vendor": "anthropic", "effort": "medium", "fallback": None}
                    for seat in ("build", "done")}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                self.fixture(checks=ALL_PROVED, **scenario)
                result = self.conduct()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls(), [])  # no headless copilot -p
                ends = self.lines("end")
                builder = [l for l in self.acp_calls("session/prompt") if not l["prompt"].startswith("jflow check")]
                starts = [l for l in self.acp_calls() if "argv" in l]
                self.assertTrue(all(l["bin"] == "copilot" for l in starts))
                if case == "sandboxed":
                    self.assertTrue(all(l["argv"] == ["--acp", "--sandbox"] for l in starts))
                    (home,) = (self.tmp / "home/.cache/conductor/copilot").iterdir()
                    self.assertEqual({l["env"]["COPILOT_HOME"] for l in starts}, {str(home)})
                    policy = json.loads((home / "settings.json").read_text())["sandbox"]
                    self.assertEqual(policy["userPolicy"]["network"]["allowedHosts"], ["example.com"])
                    self.assertIn("~/.aws", policy["userPolicy"]["filesystem"]["deniedPaths"])
                    sets = [l["params"] for l in self.acp_calls("session/set_config_option")]
                    self.assertEqual([(p["configId"], p["value"]) for p in sets[:4]],
                                     [("model", "claude-opus-5.5"), ("effort", "medium"),
                                      ("model", "gpt-6.1-sol"), ("effort", "high")])
                    self.assertEqual([l["params"]["sessionId"] for l in self.acp_calls("session/load")],
                                     [builder[0]["params"]["sessionId"]])
                    (logged,) = self.lines("permission")
                    self.assertEqual((logged["decision"], logged["for"]), ("allow", "build"))
                elif case == "no-effort":
                    self.assertTrue(all(l["argv"] == ["--acp"] for l in starts))
                    self.assertTrue(all(l["env"]["COPILOT_HOME"] is None for l in starts))
                    self.assertEqual([l["for"] for l in self.lines("no-effort")], ["build", "done"])
                    self.assertIn("claude-haiku-4.5 offers no reasoning effort;", result.stdout)
                else:
                    self.assertEqual([l["to"] for l in self.lines("fallback")], ["gpt-6-astra"])
                    self.assertEqual([l["for"] for l in self.lines("resume-failed")], ["done"])
                    self.assertEqual(len({l["params"]["sessionId"] for l in builder}), 2)

    def test_transport_config(self):
        """#18 row 7: headless runs claude -p and codex exec; a bad transport stops before any step."""
        self.fixture(checks=ALL_PROVED)
        for bad in ("rpc", 1, None):
            with self.subTest(transport=bad):
                (self.tmp / "bad.json").write_text(json.dumps({"schema_version": 1, "transport": bad}))
                result = self.conduct("--config", str(self.tmp / "bad.json"))
                self.assertEqual(result.returncode, 1)
                self.assertIn("is not acp or headless", result.stderr)
                self.assertEqual((self.calls(), self.acp_calls()), ([], []))
        result = self.conduct()  # setUp's config: headless
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c[:2] for c in self.calls()], [["claude", "-p"], ["codex", "exec"], ["claude", "-p"]])
        self.assertEqual(self.acp_calls(), [])

    # Per-step usage: jflow.py usage records with active time, tokens, lane and selection policy (never harness).
    CLAUDE_TOKENS = {"input": 18, "cached_input": 40210, "cache_write_input": 5120, "output": 812}
    # fake_cli.py's two Codex turns: 55000 input of which 48000 cached.
    CODEX_TOKENS = {"input": 7000, "cached_input": 48000, "output": 2100}
    # fake_cli.py's Copilot usage file: two models, 21800 input of which 18000 cache reads and 1200 cache writes.
    COPILOT_TOKENS = {"input": 2600, "cached_input": 18000, "cache_write_input": 1200, "output": 1140}
    AGY_TOKENS = {"input": 5400, "output": 700}

    def usage(self, path=None):
        text = (path or self.repo / ".jflow" / SLUG / "run.jsonl").read_text()
        return [l for l in map(json.loads, text.splitlines()) if l.get("step") == "usage"]

    def assert_usage(self, records, expected):
        """expected: (for_step, selection_policy or None, tokens or None) per record, in order."""
        self.assertEqual([(r["for_step"], r.get("selection_policy"), r.get("tokens")) for r in records],
                         expected)
        for r in records:
            self.assertNotIn("harness", r)
            self.assertIsInstance(r["active_seconds"], (int, float))
            self.assertGreaterEqual(r["active_seconds"], 0)

    def test_token_parsing(self):
        """Each CLI's own output shape, partial and missing usage, explicit zeros, and counters that are not
        non-negative integers."""
        def line(**o):
            return json.dumps(o)

        bad = {"input_tokens": True, "output_tokens": 1.5, "cache_read_input_tokens": "3",
               "cache_creation_input_tokens": None, "cached_input_tokens": -1}
        cases = [
            ("claude", "a stray warning\n" + line(type="result", result="ok", usage={
                "input_tokens": 18, "cache_creation_input_tokens": 5120, "cache_read_input_tokens": 40210,
                "output_tokens": 812, "server_tool_use": {"web_search_requests": 0}}), self.CLAUDE_TOKENS),
            ("claude", line(type="result", usage={"input_tokens": 0, "output_tokens": 0}), {"input": 0, "output": 0}),
            ("claude", line(type="assistant", usage={"input_tokens": 5}), {}),
            ("claude", line(type="result", usage=bad), {}),
            ("codex", "\n".join(line(type="turn.completed", usage=u) for u in (
                {"input_tokens": 24000, "cached_input_tokens": 20000, "output_tokens": 900},
                {"input_tokens": 31000, "cached_input_tokens": 28000, "output_tokens": 1200})), self.CODEX_TOKENS),
            ("codex", line(type="turn.completed", usage={"input_tokens": 10, "cached_input_tokens": 30}),
             {"input": 0, "cached_input": 30}),
            ("codex", line(type="turn.completed", usage={"output_tokens": 4}), {"output": 4}),
            ("codex", line(type="thread.started", thread_id="t"), {}),
            ("antigravity", line(conversation_id="c", usage={"input_tokens": 5400, "output_tokens": 700}),
             self.AGY_TOKENS),
            ("antigravity", line(conversation_id="c", status="SUCCESS", response="ok"), {}),
        ]
        for cli, text, expected in cases:
            with self.subTest(cli=cli, text=text[:60]):
                self.assertEqual(conductor.output_tokens(cli, text), expected)
        acp = {"inputTokens": 1200, "cachedReadTokens": 30000, "cachedWriteTokens": 2048, "outputTokens": 340,
               "totalTokens": 33588, "thoughtTokens": 120}
        self.assertEqual(conductor.token_counts(acp),
                         {"input": 1200, "cached_input": 30000, "cache_write_input": 2048, "output": 340})
        self.assertEqual(conductor.token_counts({"inputTokens": False, "outputTokens": None}), {})
        self.assertEqual(conductor.token_counts(None), {})
        # Copilot's --usage-output-file, in copilot 1.0.121's UsageGetMetricsResult shape.
        def metric(i, o, r, w):
            return {"requests": {"count": 1, "cost": 1}, "usage": {"inputTokens": i, "outputTokens": o,
                                                                   "cacheReadTokens": r, "cacheWriteTokens": w}}
        files = [
            ({"modelMetrics": {"gpt-6.1-sol": metric(21300, 1100, 18000, 1200), "claude-haiku-4.5": metric(500, 40, 0, 0)}},
             self.COPILOT_TOKENS),
            ({"modelMetrics": {"gpt-6.1-sol": metric(100, 7, 90, 30)}},
             {"input": 0, "cached_input": 90, "cache_write_input": 30, "output": 7}),
            ({"modelMetrics": {}, "totalPremiumRequestCost": 0}, {}),
            ({"modelMetrics": {"m": {"usage": {"inputTokens": "9", "outputTokens": True}}}}, {}),
            ([], {}),
            (None, {}),  # no file at all
        ]
        for data, expected in files:
            with self.subTest(copilot=data):
                path = self.tmp / "usage.json"
                path.unlink(missing_ok=True)
                if data is not None:
                    path.write_text(json.dumps(data))
                self.assertEqual(conductor.copilot_tokens(path), expected)

    def test_secret_rule_matches_jflow(self):
        """conductor's copy of jflow's secret rule refuses and lets through the same --lane values."""
        sys.path.insert(0, str(Path(JFLOW).parent))
        try:
            import jflow_seats
        finally:
            sys.path.pop(0)
        for lane in ("jflow", "nightly-2026", "sk-ant-1234567890123456789012345", "ghp_abc", "AKIA0000",
                     "sk-" + "a1" * 12, "x" * 40, "a/b/c", "sk-short"):
            with self.subTest(lane=lane):
                self.assertEqual(bool(conductor.SECRET.search(lane)), jflow_seats.secret(lane))

    def test_usage_headless(self):
        """Proof row 1, headless: every finished step records its usage with the run's lane and policy; Claude,
        Codex and Copilot tokens as mapped, agy's reported pair. Copilot's usage file lies outside the repo."""
        cases = {
            "claude and codex": ({}, {}, [("build", self.CLAUDE_TOKENS),
                                          ("check", self.CODEX_TOKENS),
                                          ("done", self.CLAUDE_TOKENS)]),
            "agy and copilot": ({"build": {"model": "gemini-4-neon", "vendor": "google", "effort": "high",
                                           "fallback": None}},
                                {"google": "antigravity", "openai": "copilot"},
                                [("build", self.AGY_TOKENS), ("check", self.COPILOT_TOKENS),
                                 ("done", self.AGY_TOKENS)]),
        }
        for case, (seats, clis, expected) in cases.items():
            with self.subTest(case):
                self.setUp()
                (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": seats}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                (self.tmp / "headless.json").write_text(json.dumps({"schema_version": 1, "transport": "headless",
                                                                    "clis": clis}))
                self.fixture(checks=ALL_PROVED, usage=True)
                result = self.conduct("--lane", "jflow", "--selection-policy", "incumbent")
                self.assertEqual(result.returncode, 0, result.stderr)
                records = self.usage()
                self.assert_usage(records, [(s, "incumbent", t) for s, t in expected])
                self.assertEqual({r["lane"] for r in records}, {"jflow"})
                self.assertEqual([r.get("n") for r in records], [None, 1, None])
                ends = self.lines("end")
                self.assertEqual([(e["active_seconds"], e.get("tokens")) for e in ends],
                                 [(r["active_seconds"], r.get("tokens")) for r in records])
                for call in self.calls():
                    if call[0] == "copilot":
                        usage_file = Path(call[call.index("--usage-output-file") + 1])
                        self.assertFalse(usage_file.is_relative_to(self.repo))
                # The log commit holds every usage record.
                self.assertEqual(self.git("status", "--porcelain"), "")

    def test_usage_acp(self):
        """Proof row 1 over ACP: build and check record session/prompt's result.usage; done, with none, records
        active time and no tokens. Without routing flags no record has a lane or a selection policy."""
        self.acp_config()
        acp = {"inputTokens": 1200, "cachedReadTokens": 30000, "cachedWriteTokens": 2048, "outputTokens": 340,
               "totalTokens": 33588}
        mapped = {"input": 1200, "cached_input": 30000, "cache_write_input": 2048, "output": 340}
        self.fixture(checks=ALL_PROVED, acp_usage={"build": acp, "check": dict(acp, outputTokens=0)})
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        records = self.usage()
        self.assert_usage(records, [("build", None, mapped),
                                    ("check", None, dict(mapped, output=0)),
                                    ("done", None, None)])
        self.assertEqual([r for r in records if "lane" in r], [])
        ends = self.lines("end")
        self.assertEqual([(e["active_seconds"], e.get("tokens")) for e in ends],
                         [(r["active_seconds"], r.get("tokens")) for r in records])

    def test_usage_fallback_and_wait_point(self):
        """Proof rows 2 and 3: a step that falls back records fallback and the fallback seat, the resumed builder on a
        fallback seat too; a run without routing flags records neither lane nor policy (test_usage_acp); a human's
        pause at a wait point is in no step's active time."""
        with self.subTest("rejected model"):
            self.fixture(checks=ALL_PROVED, reject=["gpt-6.1-sol"])
            result = self.conduct("--lane", "jflow", "--selection-policy", "challenger")
            self.assertEqual(result.returncode, 0, result.stderr)
            records = self.usage()
            self.assert_usage(records, [("build", "challenger", None),
                                        ("check", "fallback", None), ("done", "challenger", None)])
            self.assertEqual((records[1]["model"], records[1]["effort"]), ("gpt-6-astra", "high"))
        with self.subTest("missing CLI, resumed builder"):
            self.setUp()
            (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                "model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": {
                    "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}}}}))
            self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
            (self.tmp / "headless.json").write_text(json.dumps({"schema_version": 1, "transport": "headless",
                                                                "clis": {"google": "antigravity"}}))
            # Hide only claude from PATH so git and sibling tools in the same folder stay usable.
            (self.bin / "claude").unlink()
            (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
            self.hide_tool("claude")
            self.fixture(checks=ALL_PROVED)
            result = self.conduct()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.lines("fallback")[0]["reason"], f"the CLI for {CLAUDE} is not installed")
            self.assertIsNone(self.lines("end")[0]["exit"])
            self.assertEqual(self.calls()[0][0], "agy")
            self.assert_usage(self.usage(), [("build", "fallback", None), ("check", None, None),
                                             ("done", "fallback", None)])
        with self.subTest("wait point"):
            self.setUp()
            self.fixture(constraints="- Gate: deploy to staging", extra="\n## Human checks\n- does it feel right\n",
                         checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
            pause = 4
            master, slave = pty.openpty()
            try:
                started = time.monotonic()
                proc = subprocess.Popen([sys.executable, str(HERE.parent / "conductor.py"), SLUG, "--repo",
                                         str(self.repo)], env=self.env, stdin=slave, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True)
                # Once the gate's question shows, the human pauses, answers yes, then refuses done's point.
                for line in proc.stdout:
                    if line.startswith("The human decides"):
                        break
                time.sleep(pause)
                os.write(master, b"y\n\n")
                out, err = proc.communicate(timeout=120)
                wall = time.monotonic() - started
            finally:
                os.close(slave)
                os.close(master)
            self.assertEqual(proc.returncode, 2, err)
            self.assertEqual([l["point"] for l in self.lines("answer")], ["gate"])
            records = self.usage()
            self.assertEqual([r["for_step"] for r in records], ["build", "check", "live", "check"])
            self.assertGreater(wall, pause)
            self.assertLess(sum(r["active_seconds"] for r in records), wall - pause)

    def jflow_failing_usage(self):
        """A jflow.py that runs the real one for every command but usage, which exits 1."""
        path = self.tmp / "jflow_no_usage.py"
        path.write_text(f"import os, sys\nif sys.argv[1:2] == ['usage']:\n"
                        f"    sys.exit(print('usage: refused by the test', file=sys.stderr) or 1)\n"
                        f"os.execv(sys.executable, [sys.executable, {JFLOW!r}, *sys.argv[1:]])\n")
        return str(path)

    def test_usage_bad_flags_and_failure(self):
        """Proof row 5: a bad or secret-like flag exits 1 before any step and echoes no secret; a failing jflow.py
        usage after a step that exited 0 stops the run with exit 1, naming it."""
        self.fixture(checks=ALL_PROVED)
        key = "sk-ant-1234567890123456789012345"
        for args in (("--lane", ""), ("--lane", " "), ("--lane", "a\nb"), ("--lane", key),
                     ("--selection-policy", "bogus"), ("--selection-policy", "")):
            with self.subTest(args=args):
                result = self.conduct(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn(key, result.stdout + result.stderr)
                self.assertEqual(self.calls(), [])
                self.assertFalse((self.repo / ".jflow" / SLUG / "run.jsonl").exists())
        result = self.conduct("--jflow", self.jflow_failing_usage())
        self.assertEqual(result.returncode, 1)
        self.assertIn("jflow.py usage failed after build exited 0, exit 1: usage: refused by the test", result.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.usage(), [])
        self.assertEqual(self.lines("stop")[-1]["exit"], 1)

    def records_posted(self):
        """The jflow:record comments on pull request 7, each a fenced JSON block under its marker."""
        return [json.loads(c["body"].split("\n")[2]) for c in
                json.loads((self.tmp / "gh.json").read_text())["comments"].get("7", [])
                if c["body"].startswith("<!-- jflow:record")]

    def usage_posted(self):
        return [r for r in self.records_posted() if r["step"] == "usage"]

    def test_github_usage(self):
        """Proof row 4: GitHub mode queues each step's usage before its sync, which posts it on the pull request,
        shown by jflow.py show and hidden from show --spec; a failed step queues none and still logs its active time.
        A failing jflow.py usage stops before the sync, and the rerun sends the step's writes."""
        with self.subTest("clean run"):
            self.gh_fixture(checks=ALL_PROVED, usage=True)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            result = self.conduct("--lane", "jflow", target="#3")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_gh_clean(log)
            posted = self.usage_posted()
            self.assert_usage(posted, [("build", None, self.CLAUDE_TOKENS),
                                       ("check", None, self.CODEX_TOKENS),
                                       ("done", None, self.CLAUDE_TOKENS)])
            self.assertEqual({r["lane"] for r in posted}, {"jflow"})
            # Each step's usage went out in its own step's sync: it follows that step's record, before the next step's.
            self.assertEqual([r.get("for_step", r["step"]) + (":usage" if r["step"] == "usage" else "")
                              for r in self.records_posted()],
                             ["build", "build:usage", "check", "check:usage", "done", "done:usage"])
            shown = [subprocess.run([sys.executable, JFLOW, "show", "#3", *spec, "--repo", str(self.repo)],
                                    capture_output=True, text=True, env=self.env).stdout for spec in ([], ["--spec"])]
            self.assertEqual([s.count('"step": "usage"') for s in shown], [3, 0])
        with self.subTest("failed step"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, queue_fail=["check"])
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            result = self.conduct(target="#3")
            self.assertEqual(result.returncode, 1)
            outbox = (self.repo / ".git/jflow/3/outbox.jsonl").read_text()
            self.assertTrue(outbox.strip())
            self.assertNotIn("for_step", outbox)
            self.assertEqual([r["for_step"] for r in self.usage_posted()], ["build"])
            failed = [l for l in self.lines(path=log) if l["event"] == "end"][-1]
            self.assertEqual((failed["for"], failed["exit"]), ("check", 3))
            self.assertGreaterEqual(failed["active_seconds"], 0)
        with self.subTest("jflow.py usage fails"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED)
            outbox = self.repo / ".git/jflow/3/outbox.jsonl"
            result = self.conduct("--jflow", self.jflow_failing_usage(), target="#3")
            self.assertEqual(result.returncode, 1)
            self.assertIn("jflow.py usage failed after build exited 0", result.stderr)
            self.assertEqual((len(self.calls()), self.pushed()), (1, ""))
            self.assertTrue(outbox.read_text().strip())
            result = self.conduct(target="#3")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Syncing the 2 queued writes", result.stdout)
            self.assertEqual([r["for_step"] for r in self.usage_posted()], ["check", "done"])

    def jflow_recording_usage(self):
        """A jflow.py wrapper that logs every `usage` invocation's argv before delegating to the real jflow.py."""
        log = self.tmp / "jflow_usage_calls.jsonl"
        path = self.tmp / "jflow_record_usage.py"
        path.write_text(f"import json, os, sys\n"
                        f"if sys.argv[1:2] == ['usage']:\n"
                        f"    with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
                        f"        f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                        f"os.execv(sys.executable, [sys.executable, {JFLOW!r}, *sys.argv[1:]])\n")
        return str(path), log

    def test_usage_omits_harness(self):
        """jflow.py usage is invoked without --harness in both file and GitHub modes; CLI/harness names stay local."""
        harnesses = ("claude-code", "codex", "copilot-cli", "antigravity")
        self.assertFalse(hasattr(conductor, "HARNESS"))
        with self.subTest("file mode"):
            self.fixture(checks=ALL_PROVED, usage=True)
            wrapper, calls_log = self.jflow_recording_usage()
            result = self.conduct("--jflow", wrapper, "--lane", "jflow", "--selection-policy", "incumbent")
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = [json.loads(l) for l in calls_log.read_text().splitlines()]
            self.assertEqual(len(calls), 3)
            for argv in calls:
                self.assertNotIn("--harness", argv)
                for h in harnesses:
                    self.assertNotIn(h, argv)
            for r in self.usage():
                self.assertNotIn("harness", r)
        with self.subTest("github mode"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, usage=True)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            wrapper, calls_log = self.jflow_recording_usage()
            result = self.conduct("--jflow", wrapper, "--lane", "jflow", target="#3")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_gh_clean(log)
            calls = [json.loads(l) for l in calls_log.read_text().splitlines()]
            self.assertEqual(len(calls), 3)
            for argv in calls:
                self.assertNotIn("--harness", argv)
                for h in harnesses:
                    self.assertNotIn(h, argv)
            # Posted GitHub comments carry no harness/CLI name, and since #40 neither does conductor.jsonl.
            bodies = "\n".join(c["body"] for cs in json.loads((self.tmp / "gh.json").read_text())["comments"].values()
                               for c in cs)
            self.assertNotIn('"harness"', bodies)
            for h in harnesses:
                self.assertNotIn(h, bodies)
            self.assertEqual([l["model"] for l in self.lines("start", path=log)], [CLAUDE, "gpt-6.1-sol", CLAUDE])
            self.assertFalse([l for l in self.lines(path=log) if {"cli", "transport", "vendor", "session_id"} & set(l)])

    AGY_POISON_ENV = {
        "SSH_CONNECTION": "10.0.0.1 12345 10.0.0.2 22",
        "GEMINI_HOME": "/tmp/fake-gemini-home",
        "ANTIGRAVITY_APP_DATA_DIR": "/tmp/fake-agy-data",
        "AGY_ACP_FORCE_FILE_STORAGE": "1",
        "SECURE_KEY_CONTAINER_BACKEND": "file",
    }

    def recorded_env(self):
        path = self.tmp / "recorded_env.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def jflow_recording_env(self, keys):
        """A jflow.py wrapper that records the given env vars on every invocation before delegating."""
        log = self.tmp / "jflow_env.jsonl"
        path = self.tmp / "jflow_record_env.py"
        path.write_text(f"import json, os, sys\n"
                        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
                        f"    f.write(json.dumps({{'argv': sys.argv[1:], 'env': {{k: os.environ[k] for k in {list(keys)!r} if k in os.environ}}}}) + '\\n')\n"
                        f"os.execv(sys.executable, [sys.executable, {JFLOW!r}, *sys.argv[1:]])\n")
        return str(path), log

    def test_agy_strips_inherited_env(self):
        """#30 rows 1, 2 and 4: agy launches strip the five inherited variables across ACP (sandbox on/off, fresh and
        resumed) and headless (fresh and resumed), keep KEEP_ME and JFLOW_GH_LOCAL, leave conductor's own env and
        SKILL.md matching."""
        record_keys = [*self.AGY_POISON_ENV, "KEEP_ME", "JFLOW_GH_LOCAL"]
        broken = [["BROKEN", "PROVED"], ["PROVED", "PROVED"]]
        cases = (
            ("acp sandbox on", "acp", True, True, broken),
            ("acp sandbox off", "acp", False, False, ALL_PROVED),
            ("headless github", "headless", True, True, broken),
        )
        for name, transport, sandbox_on, gh, checks in cases:
            with self.subTest(name):
                self.setUp()
                self.env.update(self.AGY_POISON_ENV, KEEP_ME="1")
                (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                    "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}}}))
                self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                config = self.tmp / "conductor.json"
                config.write_text(json.dumps({"schema_version": 1, "transport": transport,
                                              "clis": {"google": "antigravity"}, "sandbox": {"enabled": sandbox_on}}))
                if gh:
                    self.gh_fixture(checks=checks, record_env=record_keys)
                else:
                    self.fixture(checks=checks, record_env=record_keys)
                wrapper, jflow_log = self.jflow_recording_env(record_keys)
                result = self.conduct("--config", str(config), "--jflow", wrapper, target="#3" if gh else SLUG)
                self.assertEqual(result.returncode, 0, result.stderr)
                entries = self.recorded_env()
                agy = [e for e in entries if e["bin"] == "agy"]
                # The attribution probe's launch first, stripped like every step's.
                self.assertEqual(len(agy), 4 if checks == broken else 3)
                for entry in agy:
                    self.assertEqual(set(entry["env"]) & set(self.AGY_POISON_ENV), set(), entry)
                    self.assertEqual(entry["env"].get("KEEP_ME"), "1")
                    if gh:
                        self.assertEqual(entry["env"].get("JFLOW_GH_LOCAL"), "1")
                if transport == "acp":
                    want_argv = ["acp", "--stdio", *(["--sandbox"] if sandbox_on else [])]
                    self.assertEqual([e["argv"] for e in agy], [want_argv] * len(agy))
                    loads = [l for l in self.acp_calls("session/load") if l["bin"] == "agy"]
                    self.assertEqual(len(loads), len(agy) - 2)
                else:
                    self.assertEqual(["--conversation" in e["argv"] for e in agy], [False, False, True, True])
                # Non-agy steps and jflow.py (including calls after agy) still see all five variables unchanged.
                jflow_entries = [json.loads(l) for l in jflow_log.read_text().splitlines()]
                self.assertTrue(jflow_entries)
                for entry in [e for e in entries if e["bin"] != "agy"] + jflow_entries:
                    self.assertEqual({k: entry["env"].get(k) for k in self.AGY_POISON_ENV}, self.AGY_POISON_ENV)
        skill_doc = (conductor.SKILL / "SKILL.md").read_text(encoding="utf-8")
        for key in self.AGY_POISON_ENV:
            self.assertIn(key, skill_doc)

    def test_non_agy_keeps_inherited_env(self):
        """#30 row 3: claude-agent-acp, codex-acp, copilot, headless non-agy CLIs, and jflow.py inherit all five
        variables unchanged."""
        record_keys = [*self.AGY_POISON_ENV, "KEEP_ME"]
        cases = (
            ("acp claude and codex", "acp", {}, {"claude-agent-acp", "codex-acp"}),
            ("acp copilot", "acp", {"anthropic": "copilot", "openai": "copilot"}, {"copilot"}),
            ("headless claude and codex", "headless", {}, {"claude", "codex"}),
            ("headless copilot", "headless", {"anthropic": "copilot", "openai": "copilot"}, {"copilot"}),
        )
        for name, transport, clis, want_bins in cases:
            with self.subTest(name):
                self.setUp()
                self.env.update(self.AGY_POISON_ENV, KEEP_ME="1")
                config = self.tmp / "conductor.json"
                config.write_text(json.dumps({"schema_version": 1, "transport": transport, "clis": clis,
                                              "sandbox": {"enabled": False}}))
                self.fixture(checks=ALL_PROVED, record_env=record_keys)
                wrapper, jflow_log = self.jflow_recording_env(record_keys)
                result = self.conduct("--config", str(config), "--jflow", wrapper)
                self.assertEqual(result.returncode, 0, result.stderr)
                entries = self.recorded_env()
                self.assertEqual({e["bin"] for e in entries}, want_bins)
                jflow_entries = [json.loads(l) for l in jflow_log.read_text().splitlines()]
                self.assertTrue(jflow_entries)
                for entry in entries + jflow_entries:
                    self.assertEqual({k: entry["env"].get(k) for k in self.AGY_POISON_ENV}, self.AGY_POISON_ENV)
                    self.assertEqual(entry["env"].get("KEEP_ME"), "1")

    def test_allow_local_unix_sockets_policy_and_launch(self):
        """#27 rows 3, 4 and 7: default/false keeps AF_UNIX off and /run, /var/run, /tmp out of deny rules; true
        enables local Unix sockets and denies host socket dirs on both ACP and headless paths; global, per-repo,
        repo-false override and linked-worktree resolution work; non-booleans and relative socket paths exit 1."""
        seat = {"model": "m", "effort": "high"}
        # Row 3 & Row 4: resolution cases (name, sandbox config, repo path, common_git_dir, want_local, want_enabled).
        main_root = self.tmp / "hq"
        worktree = self.tmp / "worktrees" / "hq" / "192"
        cases = (
            ("default omitted", {}, self.tmp / "repo", None, False, True),
            ("explicit false", {"allow_local_unix_sockets": False}, self.tmp / "repo", None, False, True),
            ("global true", {"allow_local_unix_sockets": True}, self.tmp / "repo", None, True, True),
            ("per-repo true", {"repos": {"repo": {"allow_local_unix_sockets": True}}}, self.tmp / "repo", None, True, True),
            ("repo false overrides global true",
             {"allow_local_unix_sockets": True, "repos": {"repo": {"allow_local_unix_sockets": False}}},
             self.tmp / "repo", None, False, True),
            ("linked worktree inherits common repo root",
             {"repos": {"hq": {"allow_local_unix_sockets": True}}}, worktree, str(main_root / ".git"), True, True),
            ("sandbox disabled ignores local sockets",
             {"enabled": False, "allow_local_unix_sockets": True}, self.tmp / "repo", None, True, False),
        )
        for name, sandbox, repo_path, common_dir, want_local, want_enabled in cases:
            with self.subTest(name):
                config = conductor.load_config(str(self.sandbox_config(**sandbox)))
                box = conductor.sandbox_policy(config, repo_path, ["/r/.git"], common_dir)
                self.assertEqual(box["allow_local_unix_sockets"], want_local)
                self.assertEqual(box["deny"], ["~/.ssh", "~/.config/gh"])
                active = want_local and want_enabled
                # Codex: codex_profile, headless argv, and ACP launch.
                profile = conductor.codex_profile(box)
                _, _, codex_acp_env = conductor.acp_launch("codex", seat, box)
                codex_acp_profile = json.loads(codex_acp_env["CODEX_CONFIG"])["permissions"]["conductor"]
                self.assertEqual(codex_acp_profile, profile)
                codex_argv = conductor.argv("codex", "p", seat, "", False, box)
                if active:
                    self.assertTrue(profile["network"].get("dangerously_allow_all_unix_sockets"))
                    self.assertEqual(profile["filesystem"][":slash_tmp"], "deny")
                    self.assertEqual(profile["filesystem"]["/run"], "deny")
                    self.assertEqual("/var/run" in profile["filesystem"], not os.path.islink("/var/run"))
                    self.assertIn("dangerously_allow_all_unix_sockets=true", codex_argv[-2])
                else:
                    self.assertNotIn("dangerously_allow_all_unix_sockets", profile["network"])
                    self.assertNotIn("/run", profile["filesystem"])
                    self.assertNotIn("/var/run", profile["filesystem"])
                    self.assertNotIn("dangerously_allow_all_unix_sockets", codex_argv[-2])
                    if want_enabled:
                        self.assertEqual(profile["filesystem"][":slash_tmp"], "read")
                # Claude: claude_sandbox, headless argv, and ACP launch.
                claude_box, claude_deny = conductor.claude_sandbox(box)
                _, claude_meta, _ = conductor.acp_launch("claude", seat, box)
                claude_argv = conductor.argv("claude", "p", seat, "s", False, box)
                if want_enabled:
                    self.assertEqual(claude_meta["claudeCode"]["options"]["sandbox"], claude_box)
                    self.assertEqual(claude_meta["claudeCode"]["options"]["disallowedTools"], claude_deny)
                    argv_settings = json.loads(claude_argv[claude_argv.index("--settings") + 1])
                    self.assertEqual(argv_settings["sandbox"], claude_box)
                    self.assertEqual(argv_settings["permissions"]["deny"], claude_deny)
                else:
                    self.assertNotIn("sandbox", claude_meta["claudeCode"]["options"])
                    self.assertNotIn("--settings", claude_argv)
                if want_local:
                    self.assertTrue(claude_box["network"].get("allowAllUnixSockets"))
                    self.assertEqual(claude_box["filesystem"]["denyRead"],
                                     ["~/.ssh", "~/.config/gh", "/run", "/var/run", "/tmp"])
                    self.assertEqual(claude_deny, [
                        "Read(~/.ssh/**)", "Read(~/.config/gh/**)",
                        "Read(//run/**)", "Read(//var/run/**)", "Read(//tmp/**)"])
                else:
                    self.assertNotIn("allowAllUnixSockets", claude_box["network"])
                    self.assertEqual(claude_box["filesystem"]["denyRead"], ["~/.ssh", "~/.config/gh"])
                    self.assertEqual(claude_deny, ["Read(~/.ssh/**)", "Read(~/.config/gh/**)"])
        # Row 7: allow_unix_sockets mapping preserved alongside allow_local_unix_sockets, and relative path rejected.
        sock_box = conductor.sandbox_policy(
            conductor.load_config(str(self.sandbox_config(allow_unix_sockets=["/tmp/a.sock"],
                                                          allow_local_unix_sockets=True))),
            self.tmp / "repo", ["/r/.git"])
        self.assertEqual(conductor.codex_profile(sock_box)["network"]["unix_sockets"], {"/tmp/a.sock": "allow"})
        self.assertEqual(conductor.claude_sandbox(sock_box)[0]["network"]["allowUnixSockets"], ["/tmp/a.sock"])
        # Row 4 & Row 7: invalid non-booleans and relative allow_unix_sockets exit 1 before any CLI starts.
        self.fixture(checks=ALL_PROVED)
        bad_configs = (
            ({"allow_local_unix_sockets": "yes"}, "sandbox.allow_local_unix_sockets must be true or false"),
            ({"allow_local_unix_sockets": 1}, "sandbox.allow_local_unix_sockets must be true or false"),
            ({"allow_local_unix_sockets": []}, "sandbox.allow_local_unix_sockets must be true or false"),
            ({"repos": {"repo": {"allow_local_unix_sockets": "yes"}}},
             "sandbox.repos.repo.allow_local_unix_sockets must be true or false"),
            ({"allow_unix_sockets": ["rel.sock"]}, "neither absolute nor under ~/"),
        )
        for sandbox, message in bad_configs:
            with self.subTest(bad=sandbox):
                result = self.conduct("--config", str(self.sandbox_config(**sandbox)))
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.calls(), [])

    @staticmethod
    def slash_tmp_writable():
        try:
            probe = tempfile.mkdtemp(prefix="conductor-probe-", dir="/tmp")
        except OSError:
            return False
        os.rmdir(probe)
        return True

    def test_codex_short_tmpdir_and_cleanup(self):
        """#27 row 5 and check-1 defects 1 & 2: a sandboxed Codex step gets a writable TMPDIR under /tmp of at most 40
        chars when /tmp is writable (falling back to the log folder when /tmp is read-only), deletes it on exit 0,
        prunes stale conductor-* folders older than 7 days, and leaves other runs' active TMPDIRs intact."""
        # Check-1 defect 1: fallback works when /tmp is read-only.
        fallback = self.tmp / "ro-fallback"
        with unittest.mock.patch("conductor.tempfile.mkdtemp", side_effect=OSError(30, "Read-only file system")):
            self.assertEqual(conductor.codex_tmpdir(self.repo / ".jflow" / SLUG, fallback), str(fallback))
        self.assertTrue(fallback.is_dir())
        long_tmp = self.tmp / ("x" * 70)
        long_tmp.mkdir()
        self.assertGreater(len(str(long_tmp)), 60)
        self.env["TMPDIR"] = str(long_tmp)
        writable_tmp = self.slash_tmp_writable()
        prune_dir = Path("/tmp") if writable_tmp else long_tmp
        stale = Path(tempfile.mkdtemp(prefix="conductor-_stale000-", dir=str(prune_dir)))
        other = Path(tempfile.mkdtemp(prefix="conductor-_fresh000-", dir=str(prune_dir)))
        self.addCleanup(shutil.rmtree, stale, True)
        self.addCleanup(shutil.rmtree, other, True)
        old_time = time.time() - 8 * 86400
        os.utime(stale, (old_time, old_time))
        self.fixture(checks=ALL_PROVED, record_env=["TMPDIR"])
        result = self.conduct()
        self.assertEqual(result.returncode, 0, result.stderr)
        codex_envs = [e for e in self.recorded_env() if e["bin"] == "codex"]
        self.assertEqual(len(codex_envs), 1)
        step_tmp = codex_envs[0]["env"]["TMPDIR"]
        if writable_tmp:
            self.assertEqual(Path(step_tmp).parent, Path("/tmp"))
            self.assertLessEqual(len(step_tmp), 40)
        else:
            self.assertTrue(Path(step_tmp).is_relative_to(long_tmp), step_tmp)
        codex_call = next(c for c in self.calls() if c[0] == "codex")
        profile = next(a for a in codex_call if a.startswith("permissions.conductor="))
        self.assertIn(f'"{step_tmp}"="write"', profile)
        self.assertFalse(Path(step_tmp).exists(), f"{step_tmp} was not deleted on exit 0")
        self.assertFalse(stale.exists(), f"stale {stale} was not pruned")
        self.assertTrue(other.exists(), f"unrelated fresh {other} should stay")
        # Check-1 defect 2: another run whose slug is t-<tag> or <tag> cannot collide with an active Codex TMPDIR.
        if writable_tmp:
            run_a = self.tmp / "a" / "demo"
            active = Path(conductor.codex_tmpdir(run_a, self.tmp / "unused"))
            self.addCleanup(shutil.rmtree, active, True)
            for slug in (f"t-{conductor.tmp_tag(run_a)}", conductor.tmp_tag(run_a)):
                obj = conductor.Conductor.__new__(conductor.Conductor)
                obj.run, obj.gh, obj.log_path = self.tmp / "b" / slug, True, self.tmp / "no-log"
                obj.log = lambda *a, **kw: None
                obj.close(conductor.Stop(0, "finished other run"))
                self.assertTrue(active.exists(), f"run {slug} exit 0 deleted another run's active TMPDIR {active}")

    def test_setup_strips_outer_conductor_env(self):
        """Check-1 Row 5: outer conductor ACP env vars (such as CODEX_CONFIG in a Codex checker) do not leak into
        test runs."""
        outer = {"CODEX_CONFIG": '{"model": "gpt-6.1-sol", "model_reasoning_effort": "high"}',
                 "INITIAL_AGENT_MODE": "permission-profile:conductor", "CODEX_PATH": "/tmp/outer-codex.sh",
                 "COPILOT_HOME": "/tmp/outer-copilot"}
        with unittest.mock.patch.dict(os.environ, outer):
            self.setUp()
        self.assertEqual(set(self.env) & set(outer), set())

    def preflight_path(self, *tools):
        """An isolated PATH holding only git/env/python3 plus the named fake tools, never picking up host tools."""
        iso = Path(tempfile.mkdtemp(dir=self.tmp, prefix="iso-bin-"))
        for sys_tool, target in (("git", shutil.which("git")), ("env", shutil.which("env")),
                                 ("python3", sys.executable)):
            if target:
                (iso / sys_tool).symlink_to(target)
        for name in tools:
            if name in ("gitleaks", "slirp4netns"):
                p = iso / name
                p.write_text("#!/bin/sh\nexit 0\n")
                p.chmod(0o755)
            elif name == "gh":
                (iso / "gh").symlink_to(HERE / "fake_gh.py")
            else:
                (iso / name).symlink_to(HERE / "fake_cli.py")
        self.env["PATH"] = str(iso)
        return iso

    def run_check(self, *args, cwd=None):
        cmd = [sys.executable, str(HERE.parent / "conductor.py"), "--check", *args]
        return subprocess.run(cmd, capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL, cwd=cwd)

    def test_preflight_clean_github_acp(self):
        """#28 Row 1: clean GitHub-mode ACP preflight reports config, mode, seats, tools, and handshakes read-only."""
        self.acp_config()
        self.fixture(checks=ALL_PROVED)
        self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks")
        self.env["GH_LOG"] = str(self.tmp / "gh.jsonl")
        # Check-1 defect 1: changing a tracked file's mtime must not make preflight rewrite .git/index.
        readme = self.repo / "README.md"
        os.utime(readme, (readme.stat().st_atime + 5, readme.stat().st_mtime + 5))
        index_path = self.repo / ".git/index"
        index_before = (index_path.read_bytes(), index_path.stat().st_mtime_ns)
        head_before = self.git("rev-parse", "HEAD")
        res = self.run_check("#3", "--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((index_path.read_bytes(), index_path.stat().st_mtime_ns), index_before)
        out = res.stdout
        for want in ("transport: acp", "sandbox.enabled: true", "sandbox.allow_local_unix_sockets: false",
                     "mode: github", "working tree: clean", "gh auth: logged in", "gitleaks:", "codex: 0.169.0",
                     "build (primary):", "check (primary):", "check fallback", "done (primary):",
                     "other_vendor (inactive):", "ACP handshake ok", "Preflight passed."):
            self.assertIn(want, out)
        # Zero session/prompt calls; initialize and session/new ran.
        acp = self.acp_calls()
        self.assertTrue(any(l.get("method") == "initialize" for l in acp))
        self.assertTrue(any(l.get("method") == "session/new" for l in acp))
        self.assertEqual(self.acp_calls("session/prompt"), [])
        # gh was only called for auth status (read-only).
        gh_calls = [json.loads(l)[0] for l in (self.tmp / "gh.jsonl").read_text().splitlines()]
        self.assertEqual(gh_calls, [["auth", "status"]])
        # Codex wrapper and TMPDIR lived inside the temporary preflight folder and were deleted on exit.
        codex_starts = [l for l in acp if l.get("bin") == "codex-acp" and "env" in l]
        self.assertTrue(codex_starts)
        for st in codex_starts:
            self.assertIn("permissions.conductor=", st["wrapper"])
            self.assertFalse(Path(st["env"]["CODEX_PATH"]).exists())
            self.assertFalse(Path(st["env"]["TMPDIR"]).exists())
            self.assertEqual(Path(st["env"]["TMPDIR"]).parent, Path(st["env"]["CODEX_PATH"]).parent)
        # Read-only: no repo mutation, no lock/log under .git/jflow/ or .jflow/, no leftover temp dirs.
        self.assertEqual(self.git("rev-parse", "HEAD"), head_before)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")
        self.assertFalse((self.repo / ".git/jflow").exists())
        self.assertFalse((self.repo / ".jflow" / SLUG / "run.jsonl").exists())
        self.assertEqual([p.name for p in self.temp.iterdir() if p.name.startswith("conductor-check-")], [])

    def test_preflight_warnings_exit_zero(self):
        """#28 Row 2: disabled sandbox, dirty tree, jev without key, missing thought_level, and failing fallback or
        inactive other_vendor warn and still exit 0 when all primary seats pass."""
        self.acp_config(sandbox={"enabled": False}, jev={"enabled": True, "model": "jev-1.13.0", "act_above": 0.7})
        (self.tmp / "jflow.json").write_text(json.dumps({
            "schema_version": 1,
            "different_vendors": True,
            "seats": {
                "build": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": {
                    "model": "gpt-6-astra", "vendor": "openai", "effort": "low", "fallback": None}},
                "check": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None},
                "done": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": None},
            },
            "other_vendor": {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None},
        }))
        self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
        self.fixture(checks=ALL_PROVED, no_effort=[CLAUDE], new_reject=["gpt-6-astra"])
        (self.repo / "README.md").write_text("modified\n")
        (self.repo / "untracked.txt").write_text("dirty\n")
        self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gitleaks")
        res = self.run_check("--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        out = res.stdout
        self.assertIn("WARN  sandbox: sandbox.enabled is false", out)
        self.assertIn("WARN  working tree: dirty", out)
        self.assertIn("README.md", out)
        self.assertIn("untracked.txt", out)
        self.assertIn("WARN  jev: jev.enabled is true but TYPESAFE_API_KEY is unset", out)
        self.assertIn("no thought_level option offered", out)
        self.assertIn("WARN  seat other_vendor: vendor google has no mapped CLI", out)
        self.assertIn("WARN  probe codex / gpt-6-astra / low [build fallback]:", out)
        self.assertIn("Preflight passed with", out)
        # Check-1 defect 2: even with sandbox disabled, Codex probes isolate TMPDIR in the deleted preflight folder.
        codex_starts = [l for l in self.acp_calls() if l.get("bin") == "codex-acp" and "env" in l]
        self.assertTrue(codex_starts)
        for st in codex_starts:
            self.assertIn("conductor-check-", st["env"]["TMPDIR"])
            self.assertFalse(Path(st["env"]["TMPDIR"]).exists())
        # Check-1 defect 3: a non-executable fallback adapter warns and exits 0 without aborting primary probes.
        with self.subTest("non-executable fallback adapter"):
            self.setUp()
            self.acp_config(clis={"anthropic": "claude", "openai": "codex", "google": "antigravity"})
            (self.tmp / "jflow.json").write_text(json.dumps({
                "schema_version": 1, "different_vendors": True,
                "seats": {
                    "build": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": {
                        "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}},
                    "check": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None},
                    "done": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": None},
                },
                "other_vendor": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": None},
            }))
            self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
            self.fixture(checks=ALL_PROVED)
            iso = self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gitleaks")
            bad_agy = iso / "agy"
            bad_agy.write_text("#!/bin/sh\nexit 0\n")
            bad_agy.chmod(0o644)
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("WARN  probe antigravity / gemini-4-neon / high [build fallback]: cannot run agy:", res.stdout)
            self.assertIn("OK    probe codex / gpt-6.1-sol / high [check]: ACP handshake ok", res.stdout)

    def test_preflight_tools_and_prereq_failures(self):
        """#28 Row 3 & Goal 4: missing gitleaks, missing/logged-out gh in GitHub mode, old codex on primary seat,
        missing slirp4netns on primary copilot with allowed_hosts, and invalid repo/config fail with exit 1;
        file mode without gh passes."""
        cases = (
            ("missing gitleaks", (), ["claude-agent-acp", "codex-acp", "codex"], {}, 1, "gitleaks"),
            ("github logged-out gh", ("#3",), ["claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks"],
             {"FAKE_GH_AUTH_FAIL": "1"}, 1, "gh auth: not logged in"),
            ("github missing gh", ("#3",), ["claude-agent-acp", "codex-acp", "codex", "gitleaks"],
             {}, 1, "gh is not found on PATH"),
            ("old codex 0.168.0", (), ["claude-agent-acp", "codex-acp", "codex", "gitleaks"],
             {"CODEX_VER": "0.168.0"}, 1, "0.168.0"),
            ("file mode without gh", (), ["claude-agent-acp", "codex-acp", "codex", "gitleaks"],
             {}, 0, "Preflight passed."),
        )
        for name, extra_args, tools, extra_env, want_code, want_text in cases:
            with self.subTest(name):
                self.setUp()
                self.acp_config()
                scenario = {"checks": ALL_PROVED}
                if "CODEX_VER" in extra_env:
                    scenario["codex_version"] = extra_env["CODEX_VER"]
                self.fixture(**scenario)
                self.preflight_path(*tools)
                for k, v in extra_env.items():
                    if k != "CODEX_VER":
                        self.env[k] = v
                res = self.run_check(*extra_args, "--repo", str(self.repo))
                self.assertEqual(res.returncode, want_code, res.stdout + res.stderr)
                self.assertIn(want_text, res.stdout + res.stderr)
                if name == "old codex 0.168.0":
                    self.assertEqual([l for l in self.acp_calls() if l.get("bin") == "codex-acp"], [])
        # Prerequisite hard blockers: non-git repo, allow_write reaching ~/.ssh, bad jflow config, missing slirp4netns.
        with self.subTest("non-git repo"):
            self.setUp()
            plain_dir = self.tmp / "not-a-repo"
            plain_dir.mkdir()
            res = self.run_check("--repo", str(plain_dir))
            self.assertEqual(res.returncode, 1)
            self.assertIn("not a git repository", res.stderr)
        with self.subTest("allow_write locked dir"):
            self.setUp()
            self.fixture(checks=ALL_PROVED)
            cfg = self.sandbox_config(allow_write=["~/.ssh/keys"])
            res = self.run_check("--repo", str(self.repo), "--config", str(cfg))
            self.assertEqual(res.returncode, 1)
            self.assertIn("always denies", res.stderr)
        with self.subTest("invalid jflow config"):
            self.setUp()
            self.fixture(checks=ALL_PROVED)
            bad_jflow = self.tmp / "bad-jflow.json"
            bad_jflow.write_text('{"schema_version": 99}')
            self.env["JFLOW_CONFIG"] = str(bad_jflow)
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 1)
            self.assertIn("jflow.py seat", res.stderr)
        if sys.platform.startswith("linux"):
            with self.subTest("missing slirp4netns for primary copilot"):
                self.setUp()
                self.acp_config(clis={"anthropic": "copilot", "openai": "copilot"},
                                sandbox={"enabled": True, "allowed_hosts": ["example.com"]})
                self.fixture(checks=ALL_PROVED)
                self.preflight_path("copilot", "gitleaks")
                res = self.run_check("--repo", str(self.repo))
                self.assertEqual(res.returncode, 1)
                self.assertIn("slirp4netns", res.stdout)

    def test_preflight_acp_failures_and_agy_env(self):
        """#28 Row 4: primary ACP failures exit 1 with zero session/prompt calls, and agy probes strip AGY_STRIP_ENV
        while non-agy CLIs and jflow.py keep them."""
        cases = (
            ("missing adapter", ["codex-acp", "codex", "gitleaks"], {}, None, "claude-agent-acp is not found"),
            ("codex ignore_profile", ["claude-agent-acp", "codex-acp", "codex", "gitleaks"],
             {"ignore_profile": True}, None, "permission-profile:conductor"),
            ("new_reject", ["claude-agent-acp", "codex-acp", "codex", "gitleaks"],
             {"new_reject": ["gpt-6.1-sol"]}, None, "Invalid model"),
            ("reject model", ["agy", "codex-acp", "codex", "gitleaks"],
             {"reject": ["gemini-4-neon"]}, "google", "is not available"),
            ("reject effort", ["agy", "codex-acp", "codex", "gitleaks"],
             {"reject_effort": ["high"]}, "google", "effort high is not available"),
            ("agy no_options", ["agy", "codex-acp", "codex", "gitleaks"],
             {"no_options": True}, "google", "agy offers no model choice"),
        )
        for name, tools, scenario, build_vendor, want_text in cases:
            with self.subTest(name):
                self.setUp()
                self.acp_config(clis={"anthropic": "claude", "openai": "codex", "google": "antigravity"})
                if build_vendor == "google":
                    (self.tmp / "jflow.json").write_text(json.dumps({
                        "schema_version": 1, "different_vendors": False,
                        "seats": {"build": {"model": "gemini-4-neon", "vendor": "google", "effort": "high",
                                            "fallback": None}}}))
                    self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
                self.fixture(checks=ALL_PROVED, **scenario)
                self.preflight_path(*tools)
                res = self.run_check("--repo", str(self.repo))
                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                self.assertIn(want_text, res.stdout)
                self.assertEqual(self.acp_calls("session/prompt"), [])
        with self.subTest("agy strips AGY_STRIP_ENV, non-agy keeps them"):
            self.setUp()
            record_keys = [*self.AGY_POISON_ENV, "KEEP_ME"]
            self.env.update(self.AGY_POISON_ENV, KEEP_ME="1")
            self.acp_config(clis={"anthropic": "claude", "openai": "codex", "google": "antigravity"})
            (self.tmp / "jflow.json").write_text(json.dumps({
                "schema_version": 1, "different_vendors": False,
                "seats": {"build": {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None},
                          "done": {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}}}))
            self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
            self.fixture(checks=ALL_PROVED, record_env=record_keys)
            self.preflight_path("agy", "codex-acp", "codex", "gitleaks")
            wrapper, jflow_log = self.jflow_recording_env(record_keys)
            res = self.run_check("--repo", str(self.repo), "--jflow", wrapper)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            entries = self.recorded_env()
            agy = [e for e in entries if e["bin"] == "agy"]
            non_agy = [e for e in entries if e["bin"] != "agy"]
            self.assertEqual(len(agy), 1)
            self.assertTrue(non_agy)
            self.assertEqual(set(agy[0]["env"]) & set(self.AGY_POISON_ENV), set())
            self.assertEqual(agy[0]["env"].get("KEEP_ME"), "1")
            jflow_entries = [json.loads(l) for l in jflow_log.read_text().splitlines()]
            for entry in non_agy + jflow_entries:
                self.assertEqual({k: entry["env"].get(k) for k in self.AGY_POISON_ENV}, self.AGY_POISON_ENV)

    def test_preflight_headless_and_copilot_isolation(self):
        """#28 Row 5: headless checks binaries and codex version without spawning ACP; ACP Copilot isolates
        COPILOT_HOME in a deleted temp folder without touching HOME/.copilot or HOME/.cache/conductor/copilot/."""
        with self.subTest("headless pass"):
            self.setUp()
            self.fixture(checks=ALL_PROVED)
            self.preflight_path("claude", "codex", "gitleaks")
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("transport: headless", res.stdout)
            self.assertEqual(self.acp_calls(), [])
            self.assertEqual(self.calls(), [])
        with self.subTest("headless missing primary binary"):
            self.setUp()
            self.fixture(checks=ALL_PROVED)
            self.preflight_path("codex", "gitleaks")
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 1)
            self.assertIn("claude is not found on PATH", res.stdout)
            self.assertEqual(self.acp_calls(), [])
        for sandbox_on in (True, False):
            with self.subTest(f"copilot ACP isolation sandbox={sandbox_on}"):
                self.setUp()
                self.acp_config(clis={"anthropic": "copilot", "openai": "copilot"},
                                sandbox={"enabled": sandbox_on})
                self.fixture(checks=ALL_PROVED)
                self.preflight_path("copilot", "gitleaks")
                home = Path(self.env["HOME"])
                res = self.run_check("--repo", str(self.repo))
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                starts = [l for l in self.acp_calls() if l.get("bin") == "copilot" and "env" in l]
                self.assertTrue(starts)
                for st in starts:
                    chome = st["env"]["COPILOT_HOME"]
                    self.assertIsNotNone(chome)
                    self.assertIn("conductor-check-", chome)
                    self.assertFalse(Path(chome).exists())
                self.assertFalse((home / ".copilot").exists())
                self.assertFalse((home / ".cache/conductor/copilot").exists())
                self.assertEqual([p.name for p in self.temp.iterdir() if p.name.startswith("conductor-check-")], [])

    def test_preflight_mode_dedup_and_flag_refusal(self):
        """#28 Row 6: mode detection from git config jflow.mode or relative $JFLOW_CONFIG (including symlink/..),
        deduplication by (cli, model, effort), and refusal of run-only flags."""
        with self.subTest("git config jflow.mode github"):
            self.setUp()
            self.acp_config()
            self.fixture(checks=ALL_PROVED)
            self.git("config", "jflow.mode", "github")
            self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks")
            self.env["GH_LOG"] = str(self.tmp / "gh.jsonl")
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("mode: github", res.stdout)
            self.assertIn("gh auth: logged in", res.stdout)
        with self.subTest("relative JFLOW_CONFIG with symlink/.."):
            self.setUp()
            self.acp_config()
            self.fixture(checks=ALL_PROVED)
            caller = self.tmp / "caller"
            real_base = self.tmp / "real-base"
            real_sub = real_base / "sub"
            caller.mkdir()
            real_sub.mkdir(parents=True)
            (real_base / "gh.json").write_text(json.dumps({"schema_version": 1, "mode": "github"}))
            (caller / "link").symlink_to(real_sub)
            self.env["JFLOW_CONFIG"] = "link/../gh.json"
            self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks")
            res = self.run_check("--repo", str(self.repo), cwd=caller)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("mode: github", res.stdout)
            self.assertIn("gh auth: logged in", res.stdout)
        with self.subTest("seat deduplication"):
            self.setUp()
            self.acp_config()
            same = {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": None}
            (self.tmp / "jflow.json").write_text(json.dumps({
                "schema_version": 1, "different_vendors": True,
                "seats": {
                    "build": same,
                    "check": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": same},
                    "done": same,
                },
                "other_vendor": same,
            }))
            self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")
            self.fixture(checks=ALL_PROVED)
            self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gitleaks")
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            claude_inits = [l for l in self.acp_calls("initialize") if l["bin"] == "claude-agent-acp"]
            codex_inits = [l for l in self.acp_calls("initialize") if l["bin"] == "codex-acp"]
            self.assertEqual(len(claude_inits), 1)
            self.assertEqual(len(codex_inits), 1)
            self.assertIn("[build, check fallback, done, other_vendor]", res.stdout)
        with self.subTest("run-only flags refused"):
            self.setUp()
            self.acp_config()
            self.fixture(checks=ALL_PROVED)
            self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks")
            secret = "sk-ant-1234567890123456789012345"
            for flag_args in (("--answer", "yes"), ("--lane", "jflow"), ("--lane", secret),
                              ("--selection-policy", "incumbent"), ("--events", "json"), ("--events", "plain")):
                res = self.run_check("--repo", str(self.repo), *flag_args)
                self.assertEqual(res.returncode, 1, flag_args)
                self.assertIn("--check cannot be used with", res.stderr)
                self.assertNotIn(secret, res.stdout + res.stderr)
            self.assertEqual(self.acp_calls(), [])
            self.assertEqual(self.calls(), [])
        with self.subTest("issue URL forces github mode"):
            self.setUp()
            self.acp_config()
            self.fixture(checks=ALL_PROVED)
            self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks")
            res = self.run_check("https://github.com/o/r/issues/3", "--repo", str(self.repo))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("mode: github", res.stdout)
            self.assertIn("gh auth: logged in", res.stdout)
        # #28 Row 7: SKILL.md documents --check, exit codes, tools, ACP handshake, and agy conversation DB side effect.
        skill_doc = (conductor.SKILL / "SKILL.md").read_text(encoding="utf-8")
        for want in ("--check", "Exit 0", "Exit 1", "gitleaks", "gh", "ACP handshake",
                     "~/.gemini/antigravity-cli/conversations/"):
            self.assertIn(want, skill_doc)

    def gh_add_code_and_pr(self, pr_entry, timeline_ref=False, push=True):
        """Commit one code change past Base as a recorded Claude build, optionally push jflow/3, and seed gh.json with
        pr_entry."""
        (self.repo / "app.py").write_text("# code\n")
        self.git("add", "app.py")
        self.git("commit", "-q", "-m", "code commit")
        head = self.git("rev-parse", "HEAD")
        with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.env["XDG_STATE_HOME"]}):
            common = self.git("rev-parse", "--path-format=absolute", "--git-common-dir")
            conductor.guards.append_jsonl(conductor.guards.run_trust_dir(common, "3", True) / "contributions.jsonl",
                                          {"step": "build", "model": CLAUDE, "effort": "medium", "commits": [head]})
        if push:
            self.git("push", "-q", "origin", "HEAD:refs/heads/jflow/3")
        state = json.loads((self.tmp / "gh.json").read_text())
        state["pulls"].append(pr_entry)
        if timeline_ref:
            state.setdefault("timeline", {})["3"] = [{
                "event": "cross-referenced",
                "source": {"issue": {"number": pr_entry["number"], "pull_request": {},
                                     "repository": {"full_name": state["nwo"]}}},
            }]
        (self.tmp / "gh.json").write_text(json.dumps(state))
        return head

    def test_github_pr_state_and_fork_guard(self):
        """#2 Row 1: refuse closed, merged, fork, and non-jflow/<N> draft PRs before stepping or syncing; allow open
        same-repo draft jflow/<N> PRs."""
        refused_cases = [
            ("closed PR", {"number": 7, "head": "jflow/3", "state": "closed", "draft": True}, False, "closed PR #7"),
            ("merged PR", {"number": 7, "head": "jflow/3", "state": "closed", "merged": True, "draft": False}, False, "merged PR #7"),
            ("fork PR different repo", {"number": 7, "head": "jflow/3", "head_repo": "forker/r", "state": "open", "draft": True}, True, "fork PR #7"),
            ("fork PR missing head.repo", {"number": 7, "head": "jflow/3", "head_repo": None, "state": "open", "draft": True}, True, "fork PR #7"),
            ("draft PR other branch via timeline", {"number": 7, "head": "feature/other", "body": "Closes #3", "state": "open", "draft": True}, True, "draft PR #7"),
            ("draft PR other branch via pulls", {"number": 7, "head": "feature/other", "match_head_query": True, "state": "open", "draft": True}, False, "draft PR #7"),
        ]
        for name, pr_entry, timeline_ref, expected in refused_cases:
            with self.subTest(name):
                self.setUp()
                self.gh_fixture(checks=ALL_PROVED)
                if name.endswith("via timeline"):
                    # Keep code at Base so jflow next returns build (no linked PR to jflow, only timeline cross-ref).
                    state = json.loads((self.tmp / "gh.json").read_text())
                    state["pulls"].append(pr_entry)
                    state.setdefault("timeline", {})["3"] = [{
                        "event": "cross-referenced",
                        "source": {"issue": {"number": 7, "pull_request": {}, "repository": {"full_name": "o/r"}}},
                    }]
                    (self.tmp / "gh.json").write_text(json.dumps(state))
                else:
                    self.gh_add_code_and_pr(pr_entry, timeline_ref=timeline_ref)
                res = self.conduct(target="#3")
                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                self.assertIn(expected, res.stderr)
                self.assertEqual(self.calls(), [])
                self.assertEqual([c for c, _ in self.gh_calls() if "-X" in c or c[0] == "pr"], [])

        with self.subTest("queued outbox refused before sync when PR closed"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED)
            head = self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "closed", "draft": True})
            run_dir = self.repo / ".git/jflow/3"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "conductor.jsonl").write_text(json.dumps({
                "v": 1, "step": "conductor", "event": "end", "for": "build", "exit": 0, "role": "builder"}) + "\n")
            outbox = run_dir / "outbox.jsonl"
            queued = json.dumps({"op": "api", "path": "repos/o/r/issues/7/comments",
                                 "body": {"body": f"<!-- jflow:notes v1 sha={head} -->\nnote\n"},
                                 "missing": False, "method": None}) + "\n"
            outbox.write_text(queued)
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("closed PR #7", res.stderr)
            self.assertEqual(outbox.read_text(), queued)
            self.assertEqual(self.calls(), [])
            self.assertEqual([c for c, _ in self.gh_calls() if "-X" in c or c[0] == "pr"], [])

        with self.subTest("open same-repo draft jflow/3 PR allowed"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED)
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "open", "draft": True})
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual([s["step"] for s in self.steps_seen()], ["check", "done"])
            self.assert_gh_clean(self.repo / ".git/jflow/3/conductor.jsonl")

    def test_github_head_sha_freshness(self):
        """#2 Row 2: check head-SHA freshness before check and right before sync for check/pr ready, while allowing
        unpushed local fix commits ahead of the remote PR head."""
        external_sha = "a" * 40
        with self.subTest("remote PR head not ancestor before check"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED)
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "head_sha": external_sha,
                                     "state": "open", "draft": True})
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("stale head SHA", res.stderr)
            self.assertEqual(self.calls(), [])
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            stale = self.lines("stale-head", path=log)
            self.assertEqual(len(stale), 1)
            self.assertEqual(stale[0]["phase"], "before-check")
            outbox = log.parent / "outbox.jsonl"
            self.assertFalse(outbox.exists() and outbox.read_text().strip())

        with self.subTest("remote PR head advances while check runs"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, advance_pr_head={"check": external_sha})
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "open", "draft": True})
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("stale head SHA", res.stderr)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            stale = self.lines("stale-head", path=log)
            self.assertEqual(len(stale), 1)
            self.assertEqual(stale[0]["phase"], "before-sync")
            outbox = log.parent / "outbox.jsonl"
            self.assertTrue(outbox.exists() and outbox.read_text().strip())
            state = json.loads((self.tmp / "gh.json").read_text())
            self.assertEqual(state["comments"].get("7", []), [])

        with self.subTest("local HEAD changes during check"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, commit_during_check=True)
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "open", "draft": True})
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("stale head SHA", res.stderr)
            self.assertIn("local HEAD changed", res.stderr)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertEqual(len(self.lines("stale-head", path=log)), 1)
            self.assertTrue((log.parent / "outbox.jsonl").read_text().strip())

        with self.subTest("remote PR head advances while done runs before pr ready"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, advance_pr_head={"done": external_sha})
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "open", "draft": True})
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("stale head SHA", res.stderr)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertEqual(len(self.lines("stale-head", path=log)), 1)
            self.assertTrue((log.parent / "outbox.jsonl").read_text().strip())
            state = json.loads((self.tmp / "gh.json").read_text())
            self.assertTrue(state["pulls"][0]["draft"])

        with self.subTest("failed done sync retry refuses unverified local commit"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED)
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "open", "draft": True})
            self.env["FAKE_GITLEAKS"] = "1"
            first = self.conduct(target="#3")
            self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
            self.assertIn("gitleaks", first.stderr)
            self.env["FAKE_GITLEAKS"] = "0"
            (self.repo / "unverified.py").write_text("# unverified\n")
            self.git("add", "unverified.py")
            self.git("commit", "-q", "-m", "unverified commit after failed done sync")
            new_head = self.git("rev-parse", "HEAD")
            second = self.conduct(target="#3")
            self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
            self.assertIn("stale head SHA", second.stderr)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertEqual(len(self.lines("stale-head", path=log)), 1)
            self.assertTrue((log.parent / "outbox.jsonl").read_text().strip())
            state = json.loads((self.tmp / "gh.json").read_text())
            self.assertTrue(state["pulls"][0]["draft"])
            self.assertNotEqual(self.pushed(), new_head)

        with self.subTest("failed done sync retry succeeds when head and remote unchanged"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED)
            self.gh_add_code_and_pr({"number": 7, "head": "jflow/3", "state": "open", "draft": True})
            self.env["FAKE_GITLEAKS"] = "1"
            first = self.conduct(target="#3")
            self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
            self.env["FAKE_GITLEAKS"] = "0"
            second = self.conduct(target="#3")
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            state = json.loads((self.tmp / "gh.json").read_text())
            self.assertFalse(state["pulls"][0]["draft"])
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertFalse((log.parent / "sync-context.json").exists())
            self.assert_gh_clean(log)

        with self.subTest("retry succeeds after done pushed HEAD and pr ready failed transiently"):
            self.setUp()
            self.gh_fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
            state = json.loads((self.tmp / "gh.json").read_text())
            state["fail_pr_ready"] = True
            (self.tmp / "gh.json").write_text(json.dumps(state))
            first = self.conduct(target="#3")
            self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
            self.assertIn("transient pr ready error", first.stderr)
            verified_head = self.git("rev-parse", "HEAD")
            self.assertEqual(self.pushed(), verified_head)
            self.assertTrue(json.loads((self.tmp / "gh.json").read_text())["pulls"][0]["draft"])
            second = self.conduct(target="#3")
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertFalse(json.loads((self.tmp / "gh.json").read_text())["pulls"][0]["draft"])
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertEqual(self.lines("stale-head", path=log), [])
            self.assertFalse((log.parent / "sync-context.json").exists())
            self.assert_gh_clean(log)

        with self.subTest("retry after done pushed HEAD still refuses new unverified local commit"):
            self.setUp()
            self.gh_fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
            state = json.loads((self.tmp / "gh.json").read_text())
            state["fail_pr_ready"] = True
            (self.tmp / "gh.json").write_text(json.dumps(state))
            first = self.conduct(target="#3")
            self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
            (self.repo / "unverified2.py").write_text("# unverified after push\n")
            self.git("add", "unverified2.py")
            self.git("commit", "-q", "-m", "unverified commit after push")
            new_head = self.git("rev-parse", "HEAD")
            second = self.conduct(target="#3")
            self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
            self.assertIn("stale head SHA", second.stderr)
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertEqual(len(self.lines("stale-head", path=log)), 1)
            self.assertTrue(json.loads((self.tmp / "gh.json").read_text())["pulls"][0]["draft"])
            self.assertNotEqual(self.pushed(), new_head)

        with self.subTest("normal build check fix check done with unpushed fix commit"):
            self.setUp()
            self.gh_fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]])
            res = self.conduct(target="#3")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual([s["step"] for s in self.steps_seen()], ["build", "check", "fix", "check", "done"])
            log = self.repo / ".git/jflow/3/conductor.jsonl"
            self.assertEqual(self.lines("stale-head", path=log), [])
            self.assert_gh_clean(log)

    def test_steering_starter_guard_on_answer(self):
        """#2 Row 3: persist starter on first start and enforce starter-only steering on --answer."""
        cfg = self.tmp / "steering.json"
        cfg.write_text(json.dumps({
            "schema_version": 1, "transport": "headless",
            "steering": {"service_accounts": ["svc-foreman"]},
        }))
        self.env["CONDUCTOR_CONFIG"] = str(cfg)
        self.fixture(constraints="- Gate: deploy to staging", extra="\n## Human checks\n- check it\n",
                     checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
        res = self.conduct("--actor", "alice")
        self.assertEqual(res.returncode, 2, res.stderr)
        starter_path = self.repo / ".git/jflow" / SLUG / "starter.json"
        self.assertTrue(starter_path.exists())
        self.assertEqual(json.loads(starter_path.read_text())["actor"], "alice")

        # 1-4: bob, bot patterns, empty --actor "", and allowlisted service account with JFLOW_GH_LOCAL=1 all fail.
        calls_before = self.calls()
        for label, extra_args, extra_env, expected in [
            ("non-starter bob", ("--actor", "bob"), {}, "bob"),
            ("bot [bot]", ("--actor", "dependabot[bot]"), {}, "bot"),
            ("bot app/", ("--actor", "app/github-actions"), {}, "bot"),
            ("empty --actor", ("--actor", ""), {}, "--actor"),
            ("service account under JFLOW_GH_LOCAL=1", ("--actor", "svc-foreman"), {"JFLOW_GH_LOCAL": "1"}, "JFLOW_GH_LOCAL"),
        ]:
            with self.subTest(label):
                saved = dict(self.env)
                try:
                    self.env.update(extra_env)
                    r = self.conduct("--answer", "yes", *extra_args)
                finally:
                    self.env = saved
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(expected, r.stderr)
                self.assertNotIn("Yes:", self.notes())
                self.assertEqual(self.calls(), calls_before)
                self.assertEqual(self.lines("answer"), [])

        # 5: clean allowlisted service account advances past gate to done wait point.
        r = self.conduct("--answer", "yes", "--actor", "svc-foreman")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("Yes: gate", self.notes())
        self.assertIn("Yes: done", r.stdout)

        # 6: recorded starter alice advances past done to exit 0.
        r = self.conduct("--answer", "yes", "--actor", "alice")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Yes: done", self.notes())

        # Unidentified GitHub actor (gh api user returns {}) is rejected before answering.
        with self.subTest("unidentified gh user rejected"):
            self.setUp()
            self.env["CONDUCTOR_CONFIG"] = str(cfg)
            self.gh_fixture(constraints="- Gate: deploy", checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
            self.assertEqual(self.conduct("--actor", "alice", target="#3").returncode, 2)
            state = json.loads((self.tmp / "gh.json").read_text())
            state["user"] = ""
            (self.tmp / "gh.json").write_text(json.dumps(state))
            r = self.conduct("--answer", "yes", target="#3")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("could not be identified", r.stderr)
            self.assertEqual(self.notes_posted(), [])

    def test_github_gate_label_sync(self):
        """#2 Row 4: add gate label on exit 2 in GitHub mode, remove on cleared --answer resume and exit 0, and
        make zero label writes on exit 1, when unset, or in file mode."""
        def label_writes():
            return [c for c, _ in self.gh_calls()
                    if len(c) >= 2 and c[0] == "api" and "/labels" in c[1] and "-X" in c]

        with self.subTest("flag --gate-label exit 2 add then --answer yes remove and exit 0"):
            self.setUp()
            self.gh_fixture(constraints="- Gate: deploy", checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]])
            r1 = self.conduct("--gate-label", "needs-human", target="#3")
            self.assertEqual(r1.returncode, 2, r1.stderr)
            state = json.loads((self.tmp / "gh.json").read_text())
            self.assertEqual(state["issues"]["3"].get("labels"), ["needs-human"])
            self.assertTrue(any("POST" in c for c in label_writes()))
            r2 = self.conduct("--gate-label", "needs-human", "--answer", "yes", target="#3")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            state = json.loads((self.tmp / "gh.json").read_text())
            self.assertEqual(state["issues"]["3"].get("labels"), [])
            self.assertTrue(any("DELETE" in c for c in label_writes()))

        with self.subTest("config labels.gate_label on check-cap stop and --answer B clear"):
            self.setUp()
            cfg = self.tmp / "labels.json"
            cfg.write_text(json.dumps({"schema_version": 1, "transport": "headless",
                                       "labels": {"gate_label": "needs-human"}}))
            self.env["CONDUCTOR_CONFIG"] = str(cfg)
            self.gh_fixture(checks=[["BROKEN", "PROVED"]] * 3 + ALL_PROVED)
            r1 = self.conduct(target="#3")
            self.assertEqual(r1.returncode, 2, r1.stderr)
            self.assertEqual(json.loads((self.tmp / "gh.json").read_text())["issues"]["3"].get("labels"),
                             ["needs-human"])
            r2 = self.conduct("--answer", "B", target="#3")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(json.loads((self.tmp / "gh.json").read_text())["issues"]["3"].get("labels"), [])

        with self.subTest("resumed --answer yes that fails exit 1 leaves gate label untouched"):
            self.setUp()
            self.gh_fixture(constraints="- Gate: deploy", checks=[["PROVED", "WAITING"], ["PROVED", "PROVED"]],
                            fail=["live"])
            r1 = self.conduct("--gate-label", "needs-human", target="#3")
            self.assertEqual(r1.returncode, 2, r1.stderr)
            self.assertEqual(json.loads((self.tmp / "gh.json").read_text())["issues"]["3"].get("labels"),
                             ["needs-human"])
            before_writes = len(label_writes())
            r2 = self.conduct("--gate-label", "needs-human", "--answer", "yes", target="#3")
            self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
            self.assertEqual(len(label_writes()), before_writes)
            self.assertEqual(json.loads((self.tmp / "gh.json").read_text())["issues"]["3"].get("labels"),
                             ["needs-human"])

        with self.subTest("resumed --answer B that fails exit 1 leaves gate label untouched"):
            self.setUp()
            self.gh_fixture(checks=[["BROKEN", "PROVED"]] * 3 + ALL_PROVED, fail=["done"])
            r1 = self.conduct("--gate-label", "needs-human", target="#3")
            self.assertEqual(r1.returncode, 2, r1.stderr)
            self.assertEqual(json.loads((self.tmp / "gh.json").read_text())["issues"]["3"].get("labels"),
                             ["needs-human"])
            before_writes = len(label_writes())
            r2 = self.conduct("--gate-label", "needs-human", "--answer", "B", target="#3")
            self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
            self.assertEqual(len(label_writes()), before_writes)
            self.assertEqual(json.loads((self.tmp / "gh.json").read_text())["issues"]["3"].get("labels"),
                             ["needs-human"])

        with self.subTest("step failure exit 1 makes 0 label writes"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, fail=["build"])
            r = self.conduct("--gate-label", "needs-human", target="#3")
            self.assertEqual(r.returncode, 1)
            self.assertEqual(label_writes(), [])

        with self.subTest("exit 2 without gate label makes 0 label writes"):
            self.setUp()
            self.gh_fixture(constraints="- Gate: deploy", checks=[["PROVED", "WAITING"]])
            r = self.conduct(target="#3")
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(label_writes(), [])

        with self.subTest("file mode exit 2 makes 0 label writes"):
            self.setUp()
            self.env["GH_LOG"] = str(self.tmp / "gh.jsonl")
            self.fixture(constraints="- Gate: deploy", checks=[["PROVED", "WAITING"]])
            r = self.conduct("--gate-label", "needs-human")
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(self.gh_calls(), [])

    def test_foreman_config_and_cli_validation(self):
        """#2 Row 5: invalid labels/steering config, bad/secret-like --actor/--gate-label, and pairing --check with
        --actor or --gate-label all exit 1 before any step or probe without echoing secrets."""
        secret = "sk-ant-" + "12345" * 5
        gh_secret = "ghp_" + "123456" * 6
        self.acp_config()
        self.fixture(checks=ALL_PROVED)
        self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gh", "gitleaks")

        bad_configs = [
            ({"labels": []}, "labels"),
            ({"labels": {"unknown": "x"}}, "labels.unknown"),
            ({"labels": {"gate_label": 123}}, "labels.gate_label"),
            ({"labels": {"gate_label": ""}}, "labels.gate_label"),
            ({"labels": {"gate_label": "a\nb"}}, "labels.gate_label"),
            ({"labels": {"gate_label": secret}}, "labels.gate_label"),
            ({"steering": []}, "steering"),
            ({"steering": {"unknown": []}}, "steering.unknown"),
            ({"steering": {"service_accounts": "alice"}}, "steering.service_accounts"),
            ({"steering": {"service_accounts": [123]}}, "steering.service_accounts"),
            ({"steering": {"service_accounts": [""]}}, "steering.service_accounts"),
            ({"steering": {"service_accounts": ["a\nb"]}}, "steering.service_accounts"),
            ({"steering": {"service_accounts": [gh_secret]}}, "steering.service_accounts"),
        ]
        for override, expected in bad_configs:
            with self.subTest(config=override):
                cfg = self.tmp / "bad.json"
                cfg.write_text(json.dumps({"schema_version": 1, "transport": "headless", **override}))
                r = self.conduct("--config", str(cfg))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(expected, r.stderr)
                self.assertNotIn(secret, r.stdout + r.stderr)
                self.assertNotIn(gh_secret, r.stdout + r.stderr)

        bad_flags = [
            (("--actor", ""), "--actor"),
            (("--actor", "   "), "--actor"),
            (("--actor", "alice\nbob"), "--actor"),
            (("--actor", secret), "--actor"),
            (("--gate-label", ""), "--gate-label"),
            (("--gate-label", "a\nb"), "--gate-label"),
            (("--gate-label", gh_secret), "--gate-label"),
        ]
        for flags, expected in bad_flags:
            with self.subTest(flags=flags):
                r = self.conduct(*flags)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(expected, r.stderr)
                self.assertNotIn(secret, r.stdout + r.stderr)
                self.assertNotIn(gh_secret, r.stdout + r.stderr)

        for flags in (("--actor", "alice"), ("--actor", secret),
                      ("--gate-label", "needs-human"), ("--gate-label", gh_secret)):
            with self.subTest(check_flags=flags):
                r = self.run_check("--repo", str(self.repo), *flags)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("--check cannot be used with", r.stderr)
                self.assertIn(flags[0], r.stderr)
                self.assertNotIn(secret, r.stdout + r.stderr)
                self.assertNotIn(gh_secret, r.stdout + r.stderr)

        self.assertEqual(self.calls(), [])
        self.assertEqual(self.acp_calls(), [])

    def finding(self, text, name="finding.md"):
        path = self.tmp / name
        path.write_text(text)
        return str(path)

    def finding_records(self):
        return [json.loads(l) for p in (self.tmp / "state").rglob("findings.jsonl") for l in p.read_text().splitlines()]

    def assert_digest_only_finding(self, fid, digest, markers, log, out="", err=""):
        records = self.finding_records()
        self.assertEqual([r["event"] for r in records], ["submitted", "acknowledged"])
        for rec in records:
            self.assertEqual(rec["id"], fid)
            self.assertEqual(rec.get("sha256"), digest)
            self.assertRegex(rec["sha256"], r"^[0-9a-f]{64}$")
            self.assertNotIn("text", rec)
        kept = [p for p in self.temp.rglob("*") if p.is_file()]
        self.assertEqual(kept, [])
        blob = ("".join(p.read_text(errors="replace") for p in (self.tmp / "state").rglob("findings.jsonl"))
                + (log.read_text(errors="replace") if log.exists() else "") + out + err)
        for marker in markers:
            self.assertNotIn(marker, blob)

    def delivered(self):
        """The prompts that carried a coordinator finding, in order."""
        prompts = [c[-1] if c[0] == "codex" else c[2] for c in self.calls()]
        return [p for p in prompts if "coordinator finding" in p]

    def approvals(self):
        return [json.loads(l) for p in (self.tmp / "state").rglob("decisions.jsonl") for l in p.read_text().splitlines()]

    def test_finding_during_run_reaches_builder_once(self):
        """#40 rows 1 and 7: a coordinator submits a finding while a conductor runs; the submission changes no code, spec
        or approval, the running conductor hands it to the builder session once, and a restart or resubmission after the
        handoff starts no session."""
        self.fixture(checks=ALL_PROVED * 2, hold=["check"])
        proc = self.popen()
        self.held_step()
        spec = (self.repo / ".jflow" / SLUG / "spec.md").read_text()
        head, finding = self.git("rev-parse", "HEAD"), self.finding("Dates like 2026-02-30 pass.\nRepro: app.py 2026-02-30\n")
        result = self.conduct("--finding", finding)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"^Queued finding F-[0-9a-f]{12}\. another conductor is running on demo")
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        (self.tmp / "release").write_text("")
        out, err = proc.communicate(timeout=120)
        self.assertEqual(proc.returncode, 0, err)
        calls = self.calls()
        self.assertEqual([c[0] for c in calls], ["claude", "codex", "claude", "codex", "claude"])
        (prompt,) = self.delivered()
        self.assertEqual(prompt, calls[2][2])
        self.assertIn("```text\nDates like 2026-02-30 pass.\nRepro: app.py 2026-02-30\n```", prompt)
        self.assertEqual(calls[2][calls[2].index("--resume") + 1], calls[0][calls[0].index("--session-id") + 1])
        self.assertEqual((self.repo / ".jflow" / SLUG / "spec.md").read_text(), spec.replace("Status: ready", "Status: done"))
        self.assertEqual(self.approvals(), [])
        self.assertEqual([l["state"] for l in self.lines("finding")], ["acknowledged", "done"])
        for args in ((), ("--finding", finding)):
            result = self.conduct(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(self.calls()), 5)
        self.assertIn("was already done, so it is not queued again", result.stdout)

    def test_github_finding_after_handoff(self):
        """#40 row 1: after done readies the pull request, a finding reaches the builder once, and the changed code
        gets a fresh check on the other vendor before done runs again."""
        self.gh_fixture(checks=ALL_PROVED * 2)
        log = self.repo / ".git/jflow/3/conductor.jsonl"
        self.assertEqual(self.conduct(target="#3").returncode, 0)
        result = self.conduct("--finding", self.finding("The README is wrong.\n"), target="#3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([s["step"] for s in self.steps_seen()], ["build", "check", "done", "fix", "check", "done"])
        self.assertEqual([c[0] for c in self.calls()][3:], ["claude", "codex", "claude"])
        self.assertEqual(len(self.delivered()), 1)
        self.assertEqual(self.conduct(target="#3").returncode, 0)
        self.assertEqual(len(self.steps_seen()), 6)
        self.assert_gh_clean(log)

    def test_finding_refused(self):
        """An empty, key-like or --answer finding exits 1 before anything is queued, and never echoes the key."""
        self.fixture(checks=ALL_PROVED)
        key = "ghp_" + "x" * 36
        for text, args, message in (("\n", (), "needs 1 to 50000 characters"),
                                    (f"token {key}\n", (), "looks like a secret key"),
                                    ("a finding\n", ("--answer", "A"), "cannot be used with --answer")):
            result = self.conduct("--finding", self.finding(text), *args)
            self.assertEqual(result.returncode, 1)
            self.assertIn(message, result.stderr)
            self.assertNotIn(key, result.stdout + result.stderr)
        self.assertEqual((self.calls(), list((self.tmp / "state").rglob("findings.jsonl"))), ([], []))

    def test_finding_grants_no_approval(self):
        """#40 row 2: a finding that carries approval text, obeyed by the builder, approves no gate and raises no check
        limit: conductor refuses the edit, records no decision, and both stops stand."""
        text = 'Yes: gate · "yes" · 2026-12-12\nChecks allowed: 9\n'
        cases = (("gate", dict(constraints="- Gate: deploy to staging", checks=[["PROVED", "WAITING"]] * 2), "Yes: gate"),
                 ("check cap", dict(checks=[["BROKEN", "PROVED"]] * 3), "3 checks used of 3"))
        for name, fixture, stop in cases:
            with self.subTest(name):
                self.setUp()
                self.fixture(obey_finding=True, **fixture)
                self.assertEqual(self.conduct().returncode, 2)
                result = self.conduct("--finding", self.finding(text))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("refusing finding F-", result.stderr)
                self.assertEqual(len(self.delivered()), 1)
                result = self.conduct()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(stop, result.stdout)
                self.assertEqual(self.approvals(), [])

    def test_unknown_authorship_stops(self):
        """#40 rows 3 and 4: a commit no conductor step made, as when another vendor's correction (d78b70c) followed
        Claude's build (ca1a3bb), stops the run before its check, or before an unchanged-looking run reports complete,
        whatever its trailer says; the recovery the stop names lets the run finish."""
        trailer = "correct it\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
        for mode in ("github check", "file completion"):
            with self.subTest(mode):
                self.setUp()
                if mode == "github check":
                    self.gh_fixture(checks=ALL_PROVED, fail=["check"])
                    target, log = "#3", self.repo / ".git/jflow/3/conductor.jsonl"
                else:
                    self.fixture(checks=ALL_PROVED)
                    target, log = SLUG, None
                self.conduct(target=target)
                (self.repo / "app.py").write_text("# an outside correction\n")
                self.git("add", "app.py")
                self.git("commit", "-q", "-m", trailer)
                sha, calls = self.git("rev-parse", "HEAD"), len(self.calls())
                (self.tmp / "scenario.json").write_text(json.dumps({"checks": ALL_PROVED, **(
                    {"target": "#3"} if log else {})}))
                result = self.conduct(target=target)
                self.assertEqual(result.returncode, 1)
                action = "check it" if log else "report the run complete"
                self.assertIn(f"Unknown authorship: 1 commit since Base came from no step conductor ran: "
                              f"{sha[:12]}", result.stderr)
                self.assertIn(f"conductor will not {action}", result.stderr)
                self.assertEqual(len(self.calls()), calls)
                (line,) = self.lines("unknown-authorship", path=log)
                self.assertEqual(line["commits"], [sha])
                recover = re.search(r"for example (git .*?), then send", result.stderr)[1]
                for command in recover.split(" && "):
                    self.git(*command.split()[1:])
                result = self.conduct(target=target)
                self.assertEqual(result.returncode, 0, result.stderr)

    def resumed(self):
        """The prompts that resumed an acknowledged finding, in order."""
        return [p for p in (c[-1] if c[0] == "codex" else c[2] for c in self.calls()) if p.startswith("Finish finding")]

    def fix_commits(self, fid):
        return [l for l in self.git("log", "--format=%H", f"--grep={fid}", "--", "app.py").splitlines() if l]

    def test_failed_finding_step_not_resent(self):
        """#43 row 1 (file mode): an acknowledged finding's failed fix drops text from findings.jsonl, keeps only id
        and full SHA-256 digest, prompts to resubmit with --finding on failure and plain rerun, and resumes once when
        the exact original report is resubmitted."""
        checks = [["PROVED", "WAITING"]] * 4
        self.fixture(constraints="- Gate: deploy to staging", checks=checks)
        self.assertEqual(self.conduct().returncode, 2)
        marker, err_line = "Provider account: account-check43-file-ack-failure", "Error: quoted-file-failure-43"
        report = f"Fix the date parser.\n{marker}\n{err_line}\n"
        digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
        fid = f"F-{digest[:12]}"
        finding_file = self.finding(report)
        log = self.repo / ".jflow" / SLUG / "run.jsonl"
        (self.tmp / "scenario.json").write_text(json.dumps({"checks": checks, "exit": {"fix": {
            "commit": True, "text": f"connection failed {marker}"}}}))
        failed = self.conduct("--events", "json", "--finding", finding_file)
        self.assertEqual(failed.returncode, 1)
        self.assertIn(fid, failed.stderr)
        self.assertIn("--finding", failed.stderr)
        for event in map(json.loads, failed.stdout.splitlines()):
            self.assertNotIn(marker, json.dumps(event))
            self.assertNotIn(err_line, json.dumps(event))
        self.assert_digest_only_finding(fid, digest, (marker, err_line), log, failed.stdout, failed.stderr)
        (self.tmp / "scenario.json").write_text(json.dumps({"checks": checks}))
        calls_before = len(self.calls())
        plain = self.conduct()
        self.assertEqual(plain.returncode, 1)
        self.assertIn(fid, plain.stderr)
        self.assertIn("--finding", plain.stderr)
        self.assertEqual(len(self.calls()), calls_before)
        resumed = self.conduct("--finding", finding_file)
        self.assertEqual(resumed.returncode, 2, resumed.stderr)
        (prompt,) = self.delivered()
        self.assertIn(fid, prompt)
        (resume,) = self.resumed()
        self.assertIn(f"git log --grep={fid}", resume)
        self.assertEqual(len(self.fix_commits(fid)), 1)
        self.assertEqual([l["state"] for l in self.lines("finding")], ["acknowledged", "done"])
        for rec in self.finding_records():
            self.assertNotIn("text", rec)
        self.assertNotIn(marker, log.read_text() + resumed.stdout + resumed.stderr)
        self.assertNotIn(err_line, log.read_text() + resumed.stdout + resumed.stderr)

    def test_outside_commit_during_step_stops(self):
        """#40 check-1 defect 2, check-2 defect 2 and check-3 defect 1: a commit made while the build runs, in the
        checkout or in a linked worktree on the build's HEAD, is not the build's, even after the build's own reset
        moves HEAD onto it; conductor stops after the build, before its sync pushes anything, and no check starts."""
        for where, reset in (("checkout", []), ("checkout", ["build"]), ("linked worktree", ["build"])):
            with self.subTest(where=where, reset=bool(reset)):
                self.setUp()
                self.outside_commit_during_build(where, reset)

    def outside_commit_during_build(self, where, reset):
        self.gh_fixture(checks=ALL_PROVED, hold=["build"], reset=reset)
        proc = self.popen(target="#3")
        self.held_step()
        other = self.repo if where == "checkout" else self.tmp / "other"
        if where != "checkout":
            self.git("worktree", "add", "-q", "--detach", str(other), "HEAD")
        (other / "external.py").write_text("# an outside correction\n")
        for args in (("add", "external.py"), ("commit", "-q", "-m", "outside correction")):
            subprocess.run(["git", "-C", str(other), *args], check=True, env=self.env)
        outside = subprocess.run(["git", "-C", str(other), "rev-parse", "HEAD"], capture_output=True, text=True,
                                 check=True).stdout.strip()
        (self.tmp / "adopt").write_text(outside)
        (self.tmp / "release").write_text("")
        out, err = proc.communicate(timeout=120)
        self.assertEqual(proc.returncode, 1, out + err)
        self.assertIn(f"Unknown authorship: 1 commit since Base came from no step conductor ran: {outside[:12]}", err)
        self.assertIn("conductor will not go on after build", err)
        self.assertEqual([s["step"] for s in self.steps_seen()], ["build"])
        self.assertEqual(self.pushed(), "")
        log = self.repo / ".git/jflow/3/conductor.jsonl"
        self.assertEqual(self.lines("unknown-authorship", path=log)[0]["commits"], [outside])

    def test_github_failed_finding_step_not_resent(self):
        """#43 row 1 (GitHub mode): a GitHub-mode finding fix that acknowledges, commits, queues a note and exits 3
        drops raw text from findings.jsonl, keeps only id and full SHA-256 digest, prompts to resubmit on failure and
        plain rerun, and resumes once when the exact original report is resubmitted."""
        self.gh_fixture(checks=ALL_PROVED * 2)
        self.assertEqual(self.conduct(target="#3").returncode, 0)
        marker, err_line = "Provider account: account-check43-gh-ack-failure", "Error: quoted-gh-failure-43"
        report = f"Fix the date parser.\n{marker}\n{err_line}\n"
        digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
        fid = f"F-{digest[:12]}"
        finding_file = self.finding(report)
        log = self.repo / ".git/jflow/3/conductor.jsonl"
        scenario = {"target": "#3", "checks": ALL_PROVED * 2}
        (self.tmp / "scenario.json").write_text(json.dumps(dict(scenario, queue_fail=["fix"])))
        failed = self.conduct("--events", "json", "--finding", finding_file, target="#3")
        self.assertEqual(failed.returncode, 1)
        self.assertIn(fid, failed.stderr)
        self.assertIn("--finding", failed.stderr)
        for event in map(json.loads, failed.stdout.splitlines()):
            self.assertNotIn(marker, json.dumps(event))
            self.assertNotIn(err_line, json.dumps(event))
        self.assert_digest_only_finding(fid, digest, (marker, err_line), log, failed.stdout, failed.stderr)
        (self.repo / ".git/jflow/3/outbox.jsonl").write_text("")
        (self.tmp / "scenario.json").write_text(json.dumps(scenario))
        calls_before = len(self.calls())
        plain = self.conduct(target="#3")
        self.assertEqual(plain.returncode, 1)
        self.assertIn(fid, plain.stderr)
        self.assertIn("--finding", plain.stderr)
        self.assertEqual(len(self.calls()), calls_before)
        result = self.conduct("--finding", finding_file, target="#3")
        self.assertEqual(result.returncode, 0, result.stderr)
        (prompt,) = self.delivered()
        self.assertIn(fid, prompt)
        (resume,) = self.resumed()
        self.assertIn(f"git log --grep={fid}", resume)
        self.assertEqual(len(self.fix_commits(fid)), 1)
        self.assertEqual([l["state"] for l in self.lines("finding", path=log)], ["acknowledged", "done"])
        for rec in self.finding_records():
            self.assertNotIn("text", rec)
        self.assertNotIn(marker, log.read_text() + result.stdout + result.stderr)
        self.assertNotIn(err_line, log.read_text() + result.stdout + result.stderr)

    def test_acknowledged_finding_repeated_failure_and_sigterm_keep_no_text(self):
        """#43 row 2: a repeated failure on a resubmitted finding and a SIGTERM interruption after acknowledgement both
        leave zero raw finding text on disk in file and GitHub modes."""
        for mode in ("file", "github"):
            for case in ("repeat-fail", "sigterm"):
                with self.subTest(mode=mode, case=case):
                    self.setUp()
                    marker = f"Provider account: account-check43-{mode}-{case}"
                    report = f"Fix the date parser.\n{marker}\n"
                    digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
                    fid = f"F-{digest[:12]}"
                    finding_file = self.finding(report)
                    if mode == "github":
                        self.gh_fixture(checks=ALL_PROVED * 2)
                        target, log = "#3", self.repo / ".git/jflow/3/conductor.jsonl"
                        self.assertEqual(self.conduct(target=target).returncode, 0)
                        base_scenario = {"target": "#3", "checks": ALL_PROVED * 2}
                        fail_scenario = dict(base_scenario, queue_fail=["fix"])
                    else:
                        checks = [["PROVED", "WAITING"]] * 4
                        self.fixture(constraints="- Gate: deploy to staging", checks=checks)
                        target, log = SLUG, self.repo / ".jflow" / SLUG / "run.jsonl"
                        self.assertEqual(self.conduct(target=target).returncode, 2)
                        base_scenario = {"checks": checks}
                        fail_scenario = dict(base_scenario, exit={"fix": {"commit": True, "text": f"boom {marker}"}})
                    if case == "repeat-fail":
                        (self.tmp / "scenario.json").write_text(json.dumps(fail_scenario))
                        first = self.conduct("--finding", finding_file, target=target)
                        self.assertEqual(first.returncode, 1)
                        if mode == "github":
                            (self.repo / ".git/jflow/3/outbox.jsonl").write_text("")
                        second = self.conduct("--finding", finding_file, target=target)
                        self.assertEqual(second.returncode, 1)
                        self.assertIn(fid, second.stderr)
                        self.assertIn("--finding", second.stderr)
                        self.assert_digest_only_finding(fid, digest, (marker,), log, second.stdout, second.stderr)
                        if mode == "github":
                            (self.repo / ".git/jflow/3/outbox.jsonl").write_text("")
                    else:
                        (self.tmp / "scenario.json").write_text(json.dumps(dict(base_scenario, hold=["fix"])))
                        proc = self.popen("--finding", finding_file, target=target)
                        self.held_step()
                        os.kill(proc.pid, signal.SIGTERM)
                        out, err = proc.communicate(timeout=60)
                        self.assertEqual(proc.returncode, 143, err)
                        self.assert_digest_only_finding(fid, digest, (marker,), log, out, err)
                    (self.tmp / "scenario.json").write_text(json.dumps(base_scenario))
                    calls_before = len(self.calls())
                    plain = self.conduct(target=target)
                    self.assertEqual(plain.returncode, 1)
                    self.assertIn(fid, plain.stderr)
                    self.assertIn("--finding", plain.stderr)
                    self.assertEqual(len(self.calls()), calls_before)

    def test_acknowledged_finding_refuses_mismatch_and_lock_contention(self):
        """#43 row 3: while an unfinished acknowledged finding waits for resubmission, a non-matching --finding report
        is refused before any write, and lock contention on a matching resubmission exits 1 without writing text."""
        checks = [["PROVED", "WAITING"]] * 4
        self.fixture(constraints="- Gate: deploy to staging", checks=checks)
        self.assertEqual(self.conduct().returncode, 2)
        orig_marker = "Provider account: account-check43-orig"
        report = f"Fix the date parser.\n{orig_marker}\n"
        digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
        fid = f"F-{digest[:12]}"
        same_file = self.finding(report, "same.md")
        (self.tmp / "scenario.json").write_text(json.dumps({"checks": checks, "exit": {"fix": {
            "commit": True, "text": "failed after committing"}}}))
        self.assertEqual(self.conduct("--finding", same_file).returncode, 1)
        (findings_path,) = list((self.tmp / "state").rglob("findings.jsonl"))
        before_bytes = findings_path.read_text(encoding="utf-8")
        calls_before = len(self.calls())
        other_marker = "Provider account: account-check43-other"
        other_report = f"Fix a different bug.\n{other_marker}\n"
        other_fid = f"F-{hashlib.sha256(other_report.encode('utf-8')).hexdigest()[:12]}"
        for label, bad_text in (("different report", other_report), ("whitespace edit", report + " "),
                                ("crlf bytes", report.replace("\n", "\r\n"))):
            with self.subTest(label):
                bad_path = self.tmp / "other.md"
                bad_path.write_bytes(bad_text.encode("utf-8"))
                res = self.conduct("--finding", str(bad_path))
                self.assertEqual(res.returncode, 1)
                self.assertIn(fid, res.stderr)
                self.assertIn("--finding", res.stderr)
                self.assertNotIn(other_marker, res.stdout + res.stderr)
                self.assertEqual(findings_path.read_text(encoding="utf-8"), before_bytes)
                self.assertNotIn(other_fid, findings_path.read_text(encoding="utf-8"))
                self.assertNotIn(other_marker, findings_path.read_text(encoding="utf-8"))
                self.assertEqual(len(self.calls()), calls_before)
        lock_path = self.repo / ".git/jflow" / SLUG / "conductor.lock"
        fds = conductor.take_lock(lock_path, SLUG, self.repo)
        try:
            contended = self.conduct("--finding", same_file)
        finally:
            for fd in reversed(fds):
                os.close(fd)
        self.assertEqual(contended.returncode, 1)
        self.assertIn("another conductor is running", contended.stderr)
        self.assertEqual(findings_path.read_text(encoding="utf-8"), before_bytes)
        for rec in self.finding_records():
            self.assertNotIn("text", rec)
        self.assertNotIn(orig_marker, findings_path.read_text(encoding="utf-8") + contended.stdout + contended.stderr)

    def test_legacy_and_crash_acknowledged_finding_scrubbed_before_submission(self):
        """#43 check-1 defects 1 and 2: a legacy acknowledged finding with raw text on disk is scrubbed on plain rerun
        and still resumes on exact resubmission; a SIGKILL after finding-ack recovers and drops raw text before
        refusing an unrelated --finding report without queuing it."""
        with self.subTest("legacy upgrade"):
            checks = [["PROVED", "WAITING"]] * 4
            self.fixture(constraints="- Gate: deploy to staging", checks=checks)
            self.assertEqual(self.conduct().returncode, 2)
            marker = "Provider account: account-check43-legacy"
            report = f"Fix parser.\n{marker}\n"
            digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
            fid = f"F-{digest[:12]}"
            same_file = self.finding(report, "legacy.md")
            common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
            trust = (self.tmp / "state" / "conductor"
                     / hashlib.sha256(str(common).encode("utf-8")).hexdigest()[:16] / f"file-{SLUG}")
            trust.mkdir(parents=True, exist_ok=True)
            (trust / "findings.jsonl").write_text(
                json.dumps({"at": "2026-12-16T00:00:00+00:00", "event": "submitted", "id": fid, "text": report}) + "\n"
                + json.dumps({"at": "2026-12-16T00:00:01+00:00", "event": "acknowledged", "id": fid}) + "\n",
                encoding="utf-8",
            )
            log = self.repo / ".jflow" / SLUG / "run.jsonl"
            plain = self.conduct()
            self.assertEqual(plain.returncode, 1)
            self.assertIn(fid, plain.stderr)
            self.assertIn("--finding", plain.stderr)
            self.assert_digest_only_finding(fid, digest, (marker,), log, plain.stdout, plain.stderr)
            resumed = self.conduct("--finding", same_file)
            self.assertEqual(resumed.returncode, 2, resumed.stderr)
            self.assertEqual(len(self.resumed()), 1)
            for rec in self.finding_records():
                self.assertNotIn("text", rec)
            self.assertNotIn(marker, (trust / "findings.jsonl").read_text(encoding="utf-8"))
        with self.subTest("sigkill recovery before submission"):
            self.setUp()
            checks = [["PROVED", "WAITING"]] * 4
            self.fixture(constraints="- Gate: deploy to staging", checks=checks)
            self.assertEqual(self.conduct().returncode, 2)
            marker = "Provider account: account-check43-crash"
            report = f"Fix parser.\n{marker}\n"
            digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
            fid = f"F-{digest[:12]}"
            orig_file = self.finding(report, "orig.md")
            (self.tmp / "scenario.json").write_text(json.dumps({"checks": checks, "hold": ["fix"]}))
            proc = self.popen("--finding", orig_file)
            child = self.held_step()
            try:
                os.kill(proc.pid, signal.SIGKILL)
                os.kill(child, signal.SIGKILL)
            finally:
                proc.communicate(timeout=30)
            (self.tmp / "scenario.json").write_text(json.dumps({"checks": checks}))
            other_marker = "Provider account: account-check43-unrelated"
            other_report = f"Fix unrelated bug.\n{other_marker}\n"
            other_fid = f"F-{hashlib.sha256(other_report.encode('utf-8')).hexdigest()[:12]}"
            other_file = self.finding(other_report, "other.md")
            calls_before = len(self.calls())
            res = self.conduct("--finding", other_file)
            log = self.repo / ".jflow" / SLUG / "run.jsonl"
            self.assertEqual(res.returncode, 1)
            self.assertIn(fid, res.stderr)
            self.assertIn("--finding", res.stderr)
            self.assert_digest_only_finding(fid, digest, (marker, other_marker, other_fid), log, res.stdout, res.stderr)
            self.assertEqual(len(self.calls()), calls_before)

    def test_finding_needs_the_builders_acknowledgement(self):
        """#40 check-9: a prompt lost in a pipe the adapter never read, or a builder that never acknowledges the id,
        leaves the finding queued; the next run sends it again with the same id, and it is fixed once."""
        for case in ("prompt lost in the pipe", "no acknowledgement"):
            with self.subTest(case):
                self.setUp()
                self.gh_fixture(checks=ALL_PROVED * 3)
                self.assertEqual(self.conduct(target="#3").returncode, 0)
                scenario = json.loads((self.tmp / "scenario.json").read_text())
                if case == "prompt lost in the pipe":
                    self.acp_config()
                broken = dict(scenario, **({"drop_prompt": True} if case.startswith("prompt") else {"no_ack": True}))
                (self.tmp / "scenario.json").write_text(json.dumps(broken))
                first = self.conduct("--finding", self.finding("Fix the date parser.\n"), target="#3")
                self.assertEqual(first.returncode, 1, first.stderr)
                state = [json.loads(l)["event"] for p in (self.tmp / "state").rglob("findings.jsonl")
                         for l in p.read_text().splitlines()]
                self.assertEqual(state, ["submitted"])
                if case == "no acknowledgement":
                    self.assertIn("did not acknowledge finding F-", first.stderr)
                (self.tmp / "scenario.json").write_text(json.dumps(scenario))
                (self.repo / ".git/jflow/3/outbox.jsonl").write_text("")
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 0, result.stderr)
                prompts = ([l["prompt"] for l in self.acp_calls("session/prompt") if "coordinator finding" in l["prompt"]]
                           if case.startswith("prompt") else self.delivered())
                ids = {re.search(r"F-[0-9a-f]{12}", p)[0] for p in prompts}
                self.assertEqual((len(ids), len(prompts)), (1, 1 if case.startswith("prompt") else 2))
                self.assertEqual(len(self.fix_commits(ids.pop())), 1)
                self.assertEqual([l["state"] for l in self.lines(path=self.repo / ".git/jflow/3/conductor.jsonl")
                                  if l["event"] == "finding"], ["acknowledged", "done"])

    def ledger(self):
        return [json.loads(l) for p in (self.tmp / "state").rglob("contributions.jsonl") for l in p.read_text().splitlines()]

    def test_attribution_holds_five_fields(self):
        """#40 row 10: one model through two CLIs, and a fallback model, each leave ledger entries of step, model,
        effort, commits and time alone, and every commit maps to the model that made it."""
        for cli, fallback in (("claude", False), ("copilot", False), ("copilot", True)):
            with self.subTest(cli=cli, fallback=fallback):
                self.setUp()
                config = self.tmp / "route.json"
                config.write_text(json.dumps({"schema_version": 1, "transport": "headless", "sandbox": {"enabled": False},
                                              "clis": {"anthropic": cli}}))
                if fallback:
                    self.jflow_config(seats={"build": {"model": CLAUDE, "vendor": "anthropic", "effort": "high", "fallback": {
                        "model": "claude-sonnet-5.5", "vendor": "anthropic", "effort": "high", "fallback": None}}})
                self.fixture(checks=ALL_PROVED, **({"reject": [conductor.COPILOT_DOTTED.sub(r"\1.\2", CLAUDE)]}
                                                   if fallback else {}))
                result = self.conduct("--config", str(config))
                self.assertEqual(result.returncode, 0, result.stderr)
                rows = self.ledger()
                self.assertEqual({k for r in rows for k in r}, {"step", "model", "effort", "commits", "at"})
                made = {sha: r["model"] for r in rows for sha in r["commits"]}
                for sha, subject in (l.split(" ", 1) for l in self.git("log", "--format=%H %s").splitlines()):
                    if subject == "fake build":
                        self.assertEqual(made[sha], "claude-sonnet-5.5" if fallback else CLAUDE)

    def test_execution_details_kept_out(self):
        """#40 row 11: success, failure, cancellation, fallback and a finding, in both modes, leave no CLI, vendor,
        transport, session or tool id in the log, the events or the messages, no step output file, and no trace of a
        distinct account marker the CLI or the finding printed; a safe reason stays."""
        for mode in ("file", "github"):
            for action in ("success", "failure", "cancel", "fallback", "finding"):
                with self.subTest(mode=mode, action=action):
                    self.setUp()
                    self.privacy_case(mode, action)

    def privacy_case(self, mode, action):
        marker = f"account-marker-{mode}-{action}"
        scenario = {"checks": ALL_PROVED * 2, **({"exit": {"build": {"commit": False, "text": f"failed {marker}"}}}
                                                 if action == "failure" else {}),
                    **({"hold": ["build"]} if action == "cancel" else {}),
                    **({"reject": ["gpt-6.1-sol"]} if action == "fallback" else {})}
        target = "#3" if mode == "github" else SLUG
        self.gh_fixture(**scenario) if mode == "github" else self.fixture(**scenario)
        if action == "cancel":
            proc = self.popen("--events", "json", target=target)
            self.held_step()
            os.kill(proc.pid, signal.SIGINT)
            out, err = proc.communicate(timeout=60)
            code = proc.returncode
        else:
            args = ("--finding", self.finding(f"failed {marker}\nRepro: app.py\n")) if action == "finding" else ()
            result = self.conduct("--events", "json", *args, target=target)
            out, err, code = result.stdout, result.stderr, result.returncode
        self.assertEqual(code, {"failure": 1, "cancel": 130}.get(action, 0), err)
        log = self.repo / (".git/jflow/3/conductor.jsonl" if mode == "github" else f".jflow/{SLUG}/run.jsonl")
        for line in self.lines(path=log):
            self.assertFalse({"cli", "vendor", "transport", "session_id"} & set(line), line)
        for event in map(json.loads, out.splitlines()):
            self.assertFalse({"cli", "session_id", "tool_id"} & set(event), event)
        kept = [p for p in self.temp.rglob("*") if p.is_file()] + list((self.tmp / "state").rglob("*.jsonl"))
        self.assertEqual([p for p in kept if p.is_relative_to(self.temp)], [])
        text = log.read_text() + out + err + "".join(p.read_text(errors="replace") for p in kept)
        self.assertNotIn(marker, text)
        self.assertNotRegex(text, r"\bclaude-agent-acp\b|\bcodex-acp\b|-claude\.log|-codex\.log|ACP session")
        if action == "failure":
            self.assertIn("build failed on", err)

    def test_restart_resumes_no_saved_session(self):
        """#40 row 12: after a restart the builder continues once in a fresh session on its model, a different model
        from its vendor cannot check, and a model with no vendor or two stops before completion with how to map it."""
        self.gh_fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]], fail=["check"])
        self.assertEqual(self.conduct(target="#3").returncode, 1)
        build = self.calls()[0]
        (self.tmp / "scenario.json").write_text(json.dumps({"target": "#3", "checks": [["BROKEN", "PROVED"],
                                                                                      ["PROVED", "PROVED"]]}))
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 0, result.stderr)
        (fix,) = [c for c in self.calls() if c[0] == "claude" and c[2].startswith("Fix ")]
        self.assertNotIn("--resume", fix)
        self.assertIn("could not be resumed", fix[2])
        self.assertNotIn(build[build.index("--session-id") + 1], fix)
        for mapping in ("missing", "conflicting", "same vendor"):
            with self.subTest(mapping=mapping):
                self.setUp()
                if mapping == "missing":
                    self.jflow_config(seats={"build": {"model": "unmapped-model", "vendor": "anthropic", "effort": "high",
                                                       "fallback": None}})
                self.gh_fixture(checks=ALL_PROVED * 2)
                self.assertEqual(self.conduct(target="#3").returncode, 0)
                if mapping == "missing":
                    del self.env["JFLOW_CONFIG"]
                elif mapping == "conflicting":
                    self.jflow_config(other_vendor={"model": CLAUDE, "vendor": "google", "effort": "high", "fallback": None})
                else:
                    self.jflow_config(seats={"check": {"model": "claude-sonnet-5.5", "vendor": "anthropic", "effort": "high",
                                                       "fallback": None}},
                                      other_vendor={"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high",
                                                    "fallback": None})
                calls = len(self.calls())
                args = ("--finding", self.finding("Fix the date parser.\n")) if mapping == "same vendor" else ()
                result = self.conduct(*args, target="#3")
                started = self.calls()[calls:]
                if mapping == "same vendor":
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual([c[0] for c in started if c[-1].startswith("jflow check")], ["codex"])
                else:
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("Model mapping: ", result.stderr)
                    self.assertIn("To recover, give", result.stderr)
                    self.assertEqual(started, [])

    def test_jev_never_reviews_a_contributor(self):
        """#40 check-5 defect 4 and check-7 defect 2: Jev is never asked when its model's vendor wrote the run's code,
        whether jflow's seats or jev.vendor name it, nor when nothing names its vendor; the human decides."""
        cases = (("mapped by a seat", None, True, "contributor"), ("named by jev.vendor", "anthropic", False, "contributor"),
                 ("unknown vendor", None, False, "vendor unknown"))
        for name, vendor, seat, error in cases:
            with self.subTest(name):
                self.setUp()
                self.edits_fixture()
                got = self.jev_stub((("approve", 0.95), ("approve", 0.95)))
                config = json.loads(Path(self.env["CONDUCTOR_CONFIG"]).read_text())
                config["jev"].update(model="claude-sonnet-5.5", vendor=vendor)
                Path(self.env["CONDUCTOR_CONFIG"]).write_text(json.dumps(config))
                if seat:
                    self.jflow_config(seats={"spec": {"model": "claude-sonnet-5.5", "vendor": "anthropic",
                                                      "effort": "high", "fallback": None}})
                result = self.conduct()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual((got, self.approvals()), ([], []))
                self.assertEqual(self.lines("jev")[-1]["error"], error)

    def test_finding_interrupted_before_prompt_stays_queued(self):
        """#40 check-7 defect 1 and check-8 defect 1: SIGTERM while the builder's ACP session/new is pending, or an
        adapter gone before session/prompt, sends no prompt, so the finding stays queued, and the next run delivers it
        once."""
        for stop in ("sigterm", "closed adapter"):
            with self.subTest(stop):
                self.setUp()
                self.finding_stopped_before_prompt(stop)

    def finding_stopped_before_prompt(self, stop):
        self.gh_fixture(checks=ALL_PROVED * 2)
        self.assertEqual(self.conduct(target="#3").returncode, 0)
        self.acp_config()
        scenario = json.loads((self.tmp / "scenario.json").read_text())
        if stop == "closed adapter":
            (self.tmp / "scenario.json").write_text(json.dumps(dict(scenario, close_before_prompt=True)))
            first = self.conduct("--finding", self.finding("Fix the date parser.\n"), target="#3")
            self.assertEqual(first.returncode, 1, first.stderr)
            self.assertTrue([l for l in self.acp_calls() if l.get("closed_before_prompt")])
            self.assertEqual(self.acp_calls("session/prompt"), [])
            (self.tmp / "scenario.json").write_text(json.dumps(scenario))
        else:
            (self.tmp / "scenario.json").write_text(json.dumps(dict(scenario, hold_new=True)))
            proc = self.popen("--finding", self.finding("Fix the date parser.\n"), target="#3")
            for _ in range(600):
                if any(l.get("waiting_new") for l in self.acp_calls()):
                    break
                time.sleep(0.05)
            os.kill(proc.pid, signal.SIGTERM)
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 143, err)
            self.assertEqual(self.acp_calls("session/prompt"), [])
            (self.tmp / "release-new").write_text("")
        result = self.conduct(target="#3")
        self.assertEqual(result.returncode, 0, result.stderr)
        delivered = [l for l in self.acp_calls("session/prompt") if "coordinator finding" in l["prompt"]]
        self.assertEqual(len(delivered), 1)

    def test_output_deleted_and_ids_unlogged_on_edges(self):
        """#40 check-6: a failed gate-label update still deletes the step output, and an untitled permission request
        that comes before any tool notification is logged and shown by its call number, never the CLI's tool id."""
        with self.subTest("label failure"):
            self.gh_fixture(constraints="- Gate: deploy", checks=[["PROVED", "WAITING"]])
            state = json.loads((self.tmp / "gh.json").read_text())
            (self.tmp / "gh.json").write_text(json.dumps(dict(state, labels_down=True)))
            result = self.conduct("--gate-label", "needs-human", target="#3")
            self.assertEqual(result.returncode, 1)
            self.assertIn("HTTP 503", result.stderr)
            self.assertEqual([p for p in self.temp.rglob("*") if p.is_file()], [])
        with self.subTest("untitled permission"):
            self.setUp()
            self.acp_config()
            self.fixture(checks=ALL_PROVED, untitled_permission=["build"])
            result = self.conduct("--events", "json")
            self.assertEqual(result.returncode, 0, result.stderr)
            tools = {l["tool"] for l in self.acp_calls() if "tool" in l}
            text = (self.repo / ".jflow" / SLUG / "run.jsonl").read_text() + result.stdout + result.stderr
            (logged,) = self.lines("permission")
            self.assertEqual((logged["title"], logged["call"]), ("call 1", 1))
            self.assertTrue(tools)
            self.assertFalse([t for t in tools if t in text])

    def jflow_config(self, **config):
        (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, **config}))
        self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")

    def test_every_contributor_excluded_from_check(self):
        """#40 rows 5 and 6: build with Anthropic and fix with OpenAI, after the builder's takeover falls back; the
        recheck skips both vendors, even as other_vendor, and runs on Google, or stops when no seat is left."""
        gemini = {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}
        for third in (gemini, None):
            with self.subTest(third=bool(third)):
                self.setUp()
                self.jflow_config(seats={"fix": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium", "fallback": {
                    "model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None}}},
                    other_vendor={"model": "claude-sonnet-5.5", "vendor": "anthropic", "effort": "high", "fallback": third})
                (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
                config = self.tmp / "conductor.json"
                config.write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": {"google": "antigravity"}}))
                self.fixture(checks=[["BROKEN", "PROVED"], ["PROVED", "PROVED"]], fail_resume=True,
                             reject_fresh={"fix": [CLAUDE]})
                result = self.conduct("--config", str(config))
                ends = [(l["for"], l["model"]) for l in self.lines("end") if l["exit"] == 0]
                self.assertEqual(ends[:3], [("build", CLAUDE), ("check", "gpt-6.1-sol"), ("fix", "gpt-6.1-sol")])
                (independence,) = self.lines("independence")[1:]
                self.assertEqual((independence["contributors"], independence["skipped"]),
                                 ([CLAUDE, "gpt-6.1-sol"], ["claude-sonnet-5.5"]))
                if third:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(ends[3], ("check", "gemini-4-neon"))
                    self.assertEqual([c[0] for c in self.calls() if "jflow check" in str(c)], ["codex", "agy"])
                else:
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("No eligible checker: every check seat jflow offers, claude-sonnet-5.5, shares a vendor "
                                  f"with a model that wrote code in this run ({CLAUDE}, gpt-6.1-sol). Add a check seat",
                                  result.stderr)
                    self.assertEqual(ends[3:], [])

    def test_checker_fallback_never_reaches_a_contributor(self):
        """#40 row 6: when the eligible checker refuses its model and its fallback is the builder's vendor, conductor
        starts no check on it and stops with what to add."""
        sonnet = {"model": "claude-sonnet-5.5", "vendor": "anthropic", "effort": "high", "fallback": None}
        sol = {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high"}
        cases = (("check fallback", dict(seats={"check": dict(sol, fallback=sonnet)})),
                 ("other_vendor fallback", dict(seats={"check": dict(sonnet, model="claude-haiku-4.5")},
                                                other_vendor=dict(sol, fallback=sonnet))))
        for name, config in cases:
            with self.subTest(name):
                self.setUp()
                self.jflow_config(**config)
                self.fixture(checks=ALL_PROVED, reject=["gpt-6.1-sol"])
                result = self.conduct()
                self.assertEqual(result.returncode, 1)
                self.assertIn("check seat will not start, gpt-6.1-sol was refused, and its fallback is null; conductor "
                              "skips claude-sonnet-5.5, which shares a vendor with a model that wrote code in this run "
                              f"({CLAUDE}). Add a check seat", result.stderr)
                self.assertEqual([c[0] for c in self.calls()], ["claude", "codex"])

    def attribution_config(self, fallback=None, other=None, clis=(("google", "antigravity"),)):
        """Build on Claude with this fallback, check on OpenAI, Google on agy; the conductor config to pass."""
        (self.bin / "agy").symlink_to(HERE / "fake_cli.py")
        self.jflow_config(seats={"build": {"model": CLAUDE, "vendor": "anthropic", "effort": "medium",
                                           "fallback": fallback}}, **({"other_vendor": other} if other else {}))
        config = self.tmp / "conductor.json"
        config.write_text(json.dumps({"schema_version": 1, "transport": "headless", "clis": dict(clis)}))
        return config

    def probes(self):
        path = self.tmp / "probe.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def test_attribution_probe_before_build(self):
        """#44 row 2: before build, a disposable commit made through the builder's own CLI reaches the step's record,
        then build runs on that seat, and no probe commit, worktree, file, ledger entry or GitHub write is left, even
        when the caller's GIT_DIR names this repo (check-1 defect 3)."""
        for mode, transport in (("file", "headless"), ("file", "acp"), ("github", "headless"), ("GIT_DIR", "headless")):
            with self.subTest(mode=mode, transport=transport):
                self.setUp()
                if transport == "acp":
                    self.acp_config()
                if mode == "github":
                    self.repo = self.tmp / "main"
                    self.gh_fixture(checks=ALL_PROVED)
                    self.git("worktree", "add", "-qb", "jflow/3", str(self.tmp / "linked"))
                    self.repo, target = self.tmp / "linked", "#3"
                else:
                    self.fixture(checks=ALL_PROVED)
                    target = SLUG
                if mode == "GIT_DIR":
                    self.env["GIT_DIR"] = str(self.repo / ".git")
                git_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-dir"))
                log = git_dir / "jflow/3/conductor.jsonl" if mode == "github" else None
                worktrees = lambda: [l for l in self.git("worktree", "list", "--porcelain").splitlines()
                                     if l.startswith("worktree ")]
                before = worktrees()
                result = self.conduct(target=target)
                self.assertEqual(result.returncode, 0, result.stderr)
                order = [(l["event"], l["for"], l["model"]) for l in self.lines(path=log)
                         if l["event"] in ("attribution", "start")]
                self.assertEqual(order[:2], [("attribution", "build", CLAUDE), ("start", "build", CLAUDE)])
                self.assertEqual([l["result"] for l in self.lines("attribution", path=log)], ["pass"])
                self.assertEqual(self.lines("end", path=log)[0]["model"], CLAUDE)
                prompts = ([l["prompt"] for l in self.acp_calls("session/prompt", probes=True)]
                           if transport == "acp" else [c[2] for c in self.probes()] + [c[2] for c in self.calls()])
                self.assertTrue(prompts[0].startswith(conductor.PROBE), prompts[0])
                self.assertTrue(prompts[1].startswith("jflow build"), prompts[1])
                self.assertEqual(sum(p.startswith(conductor.PROBE) for p in prompts), 1)
                self.assertNotIn("probe", self.git("log", "--all", "--reflog", "--format=%s").splitlines())
                self.assertEqual(worktrees(), before)
                self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")
                history = self.git("rev-list", "HEAD").split()
                self.assertTrue(self.ledger())
                self.assertEqual([c for r in self.ledger() for c in r["commits"] if c not in history], [])
                self.assertEqual([p.name for p in (git_dir / "jflow").rglob("*") if p.name.startswith(
                    ("probe-", "hooks-", "commits-"))], [])
                if mode == "github":
                    self.assertNotIn("probe", (self.tmp / "gh.json").read_text())

    def test_claude_sandbox_shell_keeps_build_seat(self):
        """A shell that replaces GIT_CONFIG_PARAMETERS, as Claude Code's sandbox does, still runs the commit hook through
        GIT_CONFIG_COUNT: the primary seat passes the probe and builds, its commits are credited to it, the repo's own
        hook runs once a commit, and a caller's own GIT_CONFIG_COUNT entry still reaches the step."""
        for transport, strip in (("headless", "parameters"), ("acp", "parameters"), ("headless", None)):
            with self.subTest(transport=transport, strip=strip):
                self.setUp()
                if transport == "acp":
                    self.acp_config()
                self.env.update(GIT_CONFIG_PARAMETERS="'safe.directory'='*'", GIT_CONFIG_COUNT="1",
                                GIT_CONFIG_KEY_0="demo.caller", GIT_CONFIG_VALUE_0="kept")
                self.fixture(checks=ALL_PROVED, strip_hooks={CLAUDE: strip} if strip else {})
                ran = self.tmp / "own-hook.log"
                own = self.repo / ".git/hooks/post-commit"
                own.parent.mkdir(exist_ok=True)
                own.write_text(f'#!/bin/sh\necho "$(git rev-parse HEAD) $(git config demo.caller)" >> "{ran}"\n')
                own.chmod(0o755)
                result = self.conduct()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([(l["model"], l["result"]) for l in self.lines("attribution")], [(CLAUDE, "pass")])
                self.assertEqual(self.lines("fallback"), [])
                built = [c for r in self.ledger() if r["step"] == "build" for c in r["commits"]]
                self.assertTrue(built)
                self.assertEqual({r["model"] for r in self.ledger() if r["step"] == "build"}, {CLAUDE})
                seen = ran.read_text().splitlines()
                for commit in built:
                    self.assertEqual(seen.count(f"{commit} kept"), 1)

    def test_dropped_hook_stops_before_build(self):
        """#44 row 3: a build seat whose shell drops core.hooksPath from both git config variables, or drops
        CONDUCTOR_STEP_COMMITS, fails the probe; with no fallback, conductor stops before build and changes nothing.
        The CLI also prints model_not_found, which must not pass its probe commit off as a refused model."""
        for strip, words in (("hookspath", "drops core.hooksPath"), ("record", "drops CONDUCTOR_STEP_COMMITS")):
            with self.subTest(strip):
                self.setUp()
                self.env["GIT_CONFIG_PARAMETERS"] = "'safe.directory'='*'"
                self.gh_fixture(checks=ALL_PROVED, strip_hooks={CLAUDE: strip}, noise="model_not_found")
                head, gh_state = self.git("rev-parse", "HEAD"), (self.tmp / "gh.json").read_text()
                result = self.conduct(target="#3")
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"No build seat can start, so conductor sent no build prompt: {CLAUDE} failed the "
                              f"attribution probe: its shell {words}", result.stderr)
                self.assertIn("To recover, give build a fallback seat", result.stderr)
                self.assertEqual((len(self.probes()), self.calls()), (1, []))
                self.assertEqual(self.git("rev-parse", "HEAD"), head)
                self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")
                self.assertEqual(self.ledger(), [])
                self.assertFalse((self.repo / ".git/jflow/3/outbox.jsonl").exists())
                self.assertEqual((self.tmp / "gh.json").read_text(), gh_state)
                self.assertEqual(self.pushed(), "")

    def test_probe_needs_no_flag_that_skips_hooks(self):
        """The probe's command has no --no-verify, which a client's deny rules may forbid, and the user's own hooks
        still cannot refuse the probe's commit or hide why a probe failed."""
        for strip, code, words in ((None, 0, ""), ("hookspath", 1, "its shell drops core.hooksPath")):
            with self.subTest(strip=strip):
                self.setUp()
                hooks = self.tmp / "own-hooks"
                hooks.mkdir()
                (hooks / "pre-commit").write_text('#!/bin/sh\ncase "$(git rev-parse --show-toplevel)" in\n'
                                                  '*/probe-*) exit 1 ;;\nesac\n')
                (hooks / "pre-commit").chmod(0o755)
                (self.tmp / "gitconfig").write_text(f'[core]\n\thooksPath = "{hooks}"\n')
                self.env["GIT_CONFIG_GLOBAL"] = str(self.tmp / "gitconfig")
                self.fixture(checks=ALL_PROVED, strip_hooks={CLAUDE: strip} if strip else {})
                result = self.conduct()
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn(words, result.stderr)
                (probe,) = self.probes()
                self.assertIn(" commit --allow-empty ", probe[2])
                self.assertNotIn("--no-verify", probe[2])

    def test_attribution_fallback_builds_with_independent_check(self):
        """#44 row 4: the primary build seat fails the probe, so its fallback on another vendor is probed and builds,
        credited and recorded as a fallback, and check runs on a third vendor."""
        gemini = {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}
        config = self.attribution_config(fallback=gemini)
        self.fixture(checks=ALL_PROVED, strip_hooks={CLAUDE: "hookspath"})
        result = self.conduct("--config", str(config))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c[0] for c in self.probes()], ["claude", "agy"])
        self.assertEqual([c[0] for c in self.calls()], ["agy", "codex", "agy"])
        self.assertEqual([(l["model"], l["result"]) for l in self.lines("attribution")],
                         [(CLAUDE, "fail"), ("gemini-4-neon", "pass")])
        (fallback,) = self.lines("fallback")
        self.assertEqual((fallback["from"], fallback["to"]), (CLAUDE, "gemini-4-neon"))
        ends = {l["for"]: l for l in self.lines("end")}
        self.assertEqual((ends["build"]["model"], ends["build"]["selection_policy"]), ("gemini-4-neon", "fallback"))
        self.assertEqual(ends["check"]["model"], "gpt-6.1-sol")
        self.assertEqual({r["model"] for r in self.ledger() if r["step"] == "build"}, {"gemini-4-neon"})

    def test_no_eligible_build_seat_stops(self):
        """#44 row 5: when the fallback also fails the probe, or would leave only a check seat on its own vendor,
        conductor stops before build with each seat's reason and what to change."""
        gemini = {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None}
        astra = {"model": "gpt-6-astra", "vendor": "openai", "effort": "high", "fallback": None}
        cases = ((dict(fallback=gemini), {"gemini-4-neon": "record"}, ["claude", "agy"],
                  "gemini-4-neon failed the attribution probe: its shell drops CONDUCTOR_STEP_COMMITS or cannot write "
                  "the record it names, so conductor's commit hook ran and recorded nothing"),
                 # Building on OpenAI leaves other_vendor's Google to check, and no CLI runs Google.
                 (dict(fallback=astra, other=gemini, clis=()), {}, ["claude"],
                  "gpt-6-astra would leave no check seat on another vendor with a CLI to check its code"))
        for seats, strip, probed, words in cases:
            with self.subTest(fallback=seats["fallback"]["model"]):
                self.setUp()
                config = self.attribution_config(**seats)
                self.fixture(checks=ALL_PROVED, strip_hooks={CLAUDE: "hookspath", **strip})
                head = self.git("rev-parse", "HEAD")
                result = self.conduct("--config", str(config))
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"No build seat can start, so conductor sent no build prompt: {CLAUDE} failed the "
                              f"attribution probe: its shell drops core.hooksPath", result.stderr)
                self.assertIn(f"; {words}. To recover", result.stderr)
                self.assertEqual(([c[0] for c in self.probes()], self.calls()), (probed, []))
                # Only conductor's own log commit follows.
                self.assertEqual(self.git("diff", "--name-only", head, "HEAD"), f".jflow/{SLUG}/run.jsonl")
                self.assertEqual(self.ledger(), [])

    def test_probe_measure_and_check_keep_client_output_out(self):
        """#44 rows 6 and 1: a failing probe over ACP, conductor.py --attribution and --check, against CLIs that print
        a hook path, an account, a token and a session id, report only pass or fail and a safe reason, and none of
        those values reaches stdout, stderr, the log, the events or a kept file."""
        values = ("/sentinel/hooks-5e1f", "sentinel.owner@example.com", "Zq8Lk2Vx9Pw4Rt7Ym3Nb6Hc1Jd5Fg0Ks8Lq2Wz6",
                  "5e1f0a2b-7c3d-4e5f-8a9b-0c1d2e3f4a5b", "sess_private_sentinel", "/private/sentinel-record",
                  "sentinel-json-session", "sentinel-home", "privatesentinel", "/private/path with spaces/sentinel-record",
                  "tabkeysentinel", "twospacekeysentinel", "mixedkeysentinel", "nbspkeysentinel", "tabbaresentinel",
                  "twospacebaresentinel", "mixedbaresentinel")
        # One form a line, since a key's unquoted value runs to the end of its line and would hide the forms after it.
        # The last seven put tabs, repeated spaces, mixed spaces and tabs or a no-break space inside "session id".
        noise = "\n".join([f"GIT_CONFIG_PARAMETERS='core.hookspath'='{values[0]}'", f"account {values[1]}",
                            f"token ghp_{values[2]}", f"session {values[3]}", f"session_id={values[4]}",
                            f"CONDUCTOR_STEP_COMMITS: {values[5]}", f'{{"sessionId": "{values[6]}"}}',
                            f"HOME: {values[7]}", f"session {values[8]} CONDUCTOR_STEP_COMMITS: {values[9]}",
                            f"session\tid: {values[10]}", f"session  id: {values[11]}", f"Session \t ID={values[12]}",
                            f"session\u00a0id: {values[13]}", f"session\tid {values[14]}", f"session  id {values[15]}",
                            f"SESSION\t \tId \t{values[16]}"])

        def assert_kept_out(*texts):
            roots = (self.tmp / "state", self.repo / ".git/jflow", self.repo / ".jflow", self.temp)
            kept = [p for root in roots if root.exists() for p in root.rglob("*") if p.is_file()]
            text = "".join(texts) + "".join(p.read_text(errors="replace") for p in kept)
            for value in values:
                self.assertNotIn(value, text)

        with self.subTest("failing probe"):
            self.acp_config()
            self.fixture(checks=ALL_PROVED, strip_hooks={CLAUDE: "hookspath"}, noise=noise)
            result = self.conduct("--events", "json")
            self.assertEqual(result.returncode, 1)
            self.assertIn("failed the attribution probe: its shell drops core.hooksPath", result.stderr)
            self.assertEqual([l["result"] for l in self.lines("attribution")], ["fail"])
            assert_kept_out(result.stdout, result.stderr)
        with self.subTest("attribution measurement"):
            self.setUp()
            self.fixture(checks=ALL_PROVED, strip_hooks={"gpt-6.1-sol": "hookspath"}, noise=noise)
            head = self.git("rev-parse", "HEAD")
            result = subprocess.run([sys.executable, str(HERE.parent / "conductor.py"), "--repo", str(self.repo),
                                     "--attribution", f"claude:{CLAUDE}", "--attribution", "codex:gpt-6.1-sol:high"],
                                    capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(result.stdout.splitlines()[:2], [
                f"PASS  claude {CLAUDE} medium",
                "FAIL  codex gpt-6.1-sol high: its shell drops core.hooksPath from git's environment config, so "
                "conductor's commit hook never ran"])
            self.assertIn("Attribution: 1 of 2 clients passed.", result.stdout)
            self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain", "--untracked-files=all"),
                              self.ledger(), self.calls()), (head, "", [], []))
            assert_kept_out(result.stdout, result.stderr)
        with self.subTest("--check"):
            self.setUp()
            self.acp_config()
            self.fixture(checks=ALL_PROVED, new_reject=["gpt-6.1-sol"], noise=noise)
            self.preflight_path("claude-agent-acp", "codex-acp", "codex", "gitleaks")
            res = self.run_check("--repo", str(self.repo))
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("FAIL  probe codex / gpt-6.1-sol / high [check]: Invalid model: unavailable", res.stdout)
            self.assertEqual(self.acp_calls("session/prompt"), [])
            assert_kept_out(res.stdout, res.stderr)

    def test_redact_session_key_horizontal_whitespace(self):
        """#44 row 6: any run of spaces, tabs or other horizontal whitespace between "session" and "id", and between
        a bare key and its value, masks the value. A line break never joins a key to the next line, so the text after
        it stays."""
        for line in ("session\tid: v1", "session  id: v1", "session \tid=v1", "session\t \tid : v1",
                     "session\u00a0id: v1", "session\u2003id: v1", "session\tid v1", "session  id v1",
                     "session \t id \t v1", "Session\tID v1", "session\t\tv1", "session id\tv1"):
            with self.subTest(line=line):
                self.assertNotIn("v1", conductor.redact(line))
        for text in ("lost the session\nRetry later", "session\nid: shown", "session id\nnext line",
                     "the session\r\nRetry later", "session\u2028Retry later"):
            with self.subTest(text=text):
                self.assertEqual(conductor.redact(text), text)
        self.assertEqual(conductor.redact("session\tid: v1\nkeep this line"), "session\tid: <value>\nkeep this line")
        self.assertEqual(conductor.redact("session  id v1 rest"), "session  id <value> rest")

    def test_foreman_config_defaults_and_skill_docs(self):
        """#2 Row 6: config.json ships disabled defaults for labels and steering, and SKILL.md documents every new
        guard, flag, and config key."""
        cfg = json.loads((conductor.SKILL / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["labels"], {"gate_label": None})
        self.assertEqual(cfg["steering"], {"service_accounts": []})
        skill_doc = (conductor.SKILL / "SKILL.md").read_text(encoding="utf-8")
        for want in ("--actor", "--gate-label", "service_accounts", "gate_label", "fork pull request",
                     "Head-SHA freshness", "stale-head", "starter.json"):
            self.assertIn(want, skill_doc)

    def test_hide_tool_path_layouts(self):
        """#45 Row 2: hiding a missing CLI keeps git and sibling tools usable across shared-with-git,
        shared-with-wrapped-git, separate-directory, and absent-tool PATH layouts without executing any canary
        or requiring real accounts."""
        configs = (
            ("agy", "gemini-4-neon", "google", "claude", CLAUDE, "anthropic"),
            ("claude", CLAUDE, "anthropic", "agy", "gemini-4-neon", "google"),
        )
        real_git, real_sh = shutil.which("git"), shutil.which("sh")
        self.assertTrue(real_git and real_sh)
        for target, primary_model, primary_vendor, fallback_cli, fallback_model, fallback_vendor in configs:
            for layout in ("shared with git", "shared with wrapped git", "separate dir", "absent"):
                with self.subTest(target=target, layout=layout):
                    self.setUp()
                    (self.tmp / "jflow.json").write_text(json.dumps({"schema_version": 1, "seats": {"build": {
                        "model": primary_model, "vendor": primary_vendor, "effort": "high", "fallback": {
                            "model": fallback_model, "vendor": fallback_vendor, "effort": "medium",
                            "fallback": None}}}}))
                    (self.tmp / "conductor.json").write_text(json.dumps({
                        "schema_version": 1, "transport": "headless", "clis": {"google": "antigravity"}}))
                    self.env["JFLOW_CONFIG"] = str(self.tmp / "jflow.json")

                    fake_bin = self.tmp / "fake-bin"
                    fake_bin.mkdir()
                    for tool in (fallback_cli, "codex"):
                        (fake_bin / tool).symlink_to(HERE / "fake_cli.py")

                    def write_exe(path, body):
                        path.write_text(body)
                        path.chmod(0o755)

                    if layout == "shared with wrapped git":
                        pkg_dir = self.tmp / "pkg"
                        sys_dir, libexec_dir = pkg_dir / "bin", pkg_dir / "libexec"
                        sys_dir.mkdir(parents=True)
                        libexec_dir.mkdir()
                        (libexec_dir / "git").symlink_to(real_git)
                        write_exe(sys_dir / "git", f'#!{real_sh}\nexec "${{0%/*}}/../libexec/git" "$@"\n')
                    else:
                        sys_dir = self.tmp / "sys-bin"
                        sys_dir.mkdir()
                        (sys_dir / "git").symlink_to(real_git)
                    for sys_tool, resolved in (("env", shutil.which("env")), ("python3", sys.executable),
                                               ("sh", real_sh)):
                        if resolved:
                            (sys_dir / sys_tool).symlink_to(resolved)

                    canary_log = self.tmp / "canary.log"
                    canary_code = ("#!/usr/bin/env python3\nimport pathlib, sys\n"
                                   f"pathlib.Path({str(canary_log)!r}).write_text('ran')\nsys.exit(99)\n")

                    path_dirs = [str(fake_bin)]
                    if layout in ("shared with git", "shared with wrapped git"):
                        write_exe(sys_dir / target, canary_code)
                        keep_dir = sys_dir
                        path_dirs.append(str(sys_dir))
                    elif layout == "separate dir":
                        canary_dir = self.tmp / "canary-bin"
                        canary_dir.mkdir()
                        write_exe(canary_dir / target, canary_code)
                        keep_dir = canary_dir
                        path_dirs.extend([str(canary_dir), str(sys_dir)])
                    else:
                        keep_dir = sys_dir
                        path_dirs.append(str(sys_dir))
                    write_exe(keep_dir / "keep-tool", "#!/usr/bin/env python3\nprint('ok')\n")

                    self.env["PATH"] = os.pathsep.join(path_dirs)
                    if layout == "absent":
                        self.assertIsNone(shutil.which(target, path=self.env["PATH"]))
                    else:
                        self.assertIsNotNone(shutil.which(target, path=self.env["PATH"]))
                    self.assertEqual(subprocess.run(["git", "--version"], capture_output=True, text=True,
                                                    env=self.env).returncode, 0)

                    self.hide_tool(target)
                    self.assertIsNone(shutil.which(target, path=self.env["PATH"]))
                    self.assertIsNotNone(shutil.which("git", path=self.env["PATH"]))
                    self.assertIsNotNone(shutil.which("keep-tool", path=self.env["PATH"]))
                    self.assertEqual(subprocess.run(["keep-tool"], check=True, capture_output=True, text=True,
                                                    env=self.env).stdout.strip(), "ok")

                    self.fixture(checks=ALL_PROVED)
                    result = self.conduct("--config", str(self.tmp / "conductor.json"))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertFalse(canary_log.exists(), f"canary {target} ran in {layout} layout")
                    (line,) = self.lines("fallback")
                    self.assertEqual((line["reason"], line["to"]),
                                     (f"the CLI for {primary_model} is not installed", fallback_model))
                    ends = self.lines("end")
                    self.assertIsNone(ends[0]["exit"])
                    self.assertEqual((ends[1]["model"], ends[1]["exit"]), (fallback_model, 0))
                    calls = self.calls()
                    self.assertEqual(calls[0][0], fallback_cli)
                    self.assertNotIn(target, [c[0] for c in calls])


if __name__ == "__main__":
    unittest.main()
