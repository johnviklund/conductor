"""Tests for Conductor's verification CLI, find_jflow error handling, and CI workflow."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS_DIR = HERE.parent
REPO_ROOT = SCRIPTS_DIR.parents[3]
VERIFY = SCRIPTS_DIR / "verify.py"
CONDUCTOR = SCRIPTS_DIR / "conductor.py"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "verify.yml"

sys.path.insert(0, str(SCRIPTS_DIR))
import conductor  # noqa: E402

try:
    JFLOW = str(conductor.find_jflow(None))
except conductor.Stop:
    JFLOW = None

STRIP_ENV = (
    "CONDUCTOR_JFLOW", "CONDUCTOR_CONFIG", "JFLOW_CONFIG", "JFLOW_GH_LOCAL",
    "JFLOW_TRUSTED_DECISIONS", "TYPESAFE_API_KEY", "CONDUCTOR_JEV_URL",
    "CODEX_CONFIG", "INITIAL_AGENT_MODE", "CODEX_PATH", "COPILOT_HOME",
    "CONDUCTOR_STATE_DIR", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "CONDUCTOR_STEP_COMMITS",
    "GH_TOKEN", "GITHUB_TOKEN",
)


def _clean_env(tmp, **extra):
    home, temp = tmp / "home", tmp / "temp"
    home.mkdir(exist_ok=True)
    temp.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV}
    env.update(
        HOME=str(home),
        TMPDIR=str(temp),
        XDG_STATE_HOME=str(tmp / "state"),
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@t",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@t",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
    )
    env.update(extra)
    return env


def _write_script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


class VerificationUnitTests(unittest.TestCase):
    INTEGRATION = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="conductor-verify-unit-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _run_verify(self, *args, env=None, cwd=None):
        return subprocess.run(
            [sys.executable, str(VERIFY), *args],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, cwd=cwd,
        )

    def test_missing_and_incompatible_jflow(self):
        """Proof row 1: missing JFlow and incompatible JFlow lacking seat or next --json --meta fail with 0 executed."""
        env = _clean_env(self.tmp)
        no_seat = _write_script(self.tmp / "no_seat.py", "#!/usr/bin/env python3\nimport sys\nsys.exit(2)\n")
        no_meta_flag = _write_script(
            self.tmp / "no_meta_flag.py",
            "#!/usr/bin/env python3\nimport json, sys\n"
            "if sys.argv[1] == 'seat':\n"
            "    print(json.dumps({'model': 'm', 'vendor': 'anthropic', 'effort': 'high', 'fallback': None}))\n"
            "    sys.exit(0)\n"
            "if '--meta' in sys.argv:\n"
            "    print('unrecognized arguments: --meta', file=sys.stderr)\n"
            "    sys.exit(2)\n"
            "print(json.dumps({'step': 'build'}))\n",
        )
        no_meta_field = _write_script(
            self.tmp / "no_meta_field.py",
            "#!/usr/bin/env python3\nimport json, sys\n"
            "if sys.argv[1] == 'seat':\n"
            "    print(json.dumps({'model': 'm', 'vendor': 'anthropic', 'effort': 'high', 'fallback': None}))\n"
            "    sys.exit(0)\n"
            "print(json.dumps({'step': 'build'}))\n",
        )
        cases = (
            ("missing jflow", (), "cannot find jflow"),
            ("lacking seat", ("--jflow", str(no_seat)), "seat build"),
            ("rejecting next --meta", ("--jflow", str(no_meta_flag)), "next --json --meta"),
            ("omitting meta payload", ("--jflow", str(no_meta_field)), "next --json --meta"),
        )
        for label, args, want_cause in cases:
            with self.subTest(label):
                res = self._run_verify(*args, env=env)
                self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn(want_cause, res.stderr)
                self.assertIn("executed_integration=0", res.stdout)

    def test_broken_jflow_no_home_fallback(self):
        """Proof row 2: broken --jflow or CONDUCTOR_JFLOW fails naming the broken path even with JFlow in HOME."""
        env = _clean_env(self.tmp)
        home_jflow = Path(env["HOME"]) / ".agents" / "skills" / "jflow" / "scripts" / "jflow.py"
        _write_script(home_jflow, "#!/usr/bin/env python3\nprint('home fallback')\n")
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, env=env)

        bad_path = str(self.tmp / "missing" / "jflow.py")
        bad_dir = str(self.tmp / "is-a-dir")
        Path(bad_dir).mkdir()
        cases = (
            ("verify bad --jflow", VERIFY, ("--jflow", bad_path), env, bad_path),
            ("verify dir --jflow", VERIFY, ("--jflow", bad_dir), env, bad_dir),
            ("verify bad CONDUCTOR_JFLOW", VERIFY, (), dict(env, CONDUCTOR_JFLOW=bad_path), bad_path),
            ("check bad --jflow", CONDUCTOR, ("--check", "--repo", str(repo), "--jflow", bad_path), env, bad_path),
            ("check bad CONDUCTOR_JFLOW", CONDUCTOR, ("--check", "--repo", str(repo)),
             dict(env, CONDUCTOR_JFLOW=bad_path), bad_path),
        )
        for label, script, args, run_env, want_path in cases:
            with self.subTest(label):
                res = subprocess.run(
                    [sys.executable, str(script), *args],
                    capture_output=True, text=True, env=run_env, stdin=subprocess.DEVNULL,
                )
                self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn(want_path, res.stderr)
                self.assertNotIn("home fallback", res.stdout + res.stderr)

        # Relative explicit path with symlink/.. is anchored without collapsing symlink before resolution.
        real_dir = self.tmp / "real" / "nested"
        real_dir.mkdir(parents=True)
        real_jflow = _write_script(self.tmp / "real" / "jflow.py", "#!/usr/bin/env python3\n")
        (self.tmp / "link").symlink_to(real_dir)
        old_cwd = os.getcwd()
        try:
            os.chdir(self.tmp)
            found = conductor.find_jflow("link/../jflow.py")
            self.assertEqual(found.resolve(), real_jflow.resolve())
            self.assertTrue(found.is_absolute())
        finally:
            os.chdir(old_cwd)

    def test_ci_verify_workflow(self):
        """Proof row 6: CI workflow triggers on PR and main, checks out pinned j-skills beside conductor, requires exit 0."""
        self.assertTrue(WORKFLOW.is_file(), f"missing workflow: {WORKFLOW}")
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^\s+pull_request:")
        self.assertRegex(text, r"(?m)^\s+push:\s*\n\s+branches:\s*\n\s+-\s+main\b")
        self.assertIn("path: conductor", text)
        self.assertIn("repository: johnviklund/j-skills", text)
        self.assertIn("ref: 6c49497c863fea6f4cf75afa465ca648e7f5ea60", text)
        self.assertIn("path: j-skills", text)
        self.assertRegex(text, r"sparse-checkout:\s*\|\s*\n\s+\.github/skills/jflow\b")
        self.assertNotIn("skills/jflow\n", re.sub(r"\.github/skills/jflow", "", text))
        self.assertIn("verify.py", text)
        self.assertIn("../j-skills/.github/skills/jflow/scripts/jflow.py", text)
        self.assertNotIn("continue-on-error: true", text)


@unittest.skipUnless(JFLOW, "jflow skill not installed")
class VerificationIntegrationTests(unittest.TestCase):
    INTEGRATION = True

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="conductor-verify-int-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _run_verify(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(VERIFY), *args],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL,
        )

    def test_valid_jflow_zero_executed_and_optional_skip(self):
        """Proof rows 1 and 4: valid --jflow passes with counts; 0 executed integration fails; optional skip beside executed passes."""
        env = _clean_env(self.tmp)

        only_skip = self.tmp / "only_skip"
        only_skip.mkdir()
        (only_skip / "test_only_skip.py").write_text(
            "import unittest\n"
            "class OnlySkip(unittest.TestCase):\n"
            "    @unittest.skip('optional')\n"
            "    def test_skipped(self):\n"
            "        pass\n",
            encoding="utf-8",
        )
        mixed = self.tmp / "mixed"
        mixed.mkdir()
        (mixed / "test_mixed.py").write_text(
            "import unittest\n"
            "class Mixed(unittest.TestCase):\n"
            "    @unittest.skip('optional')\n"
            "    def test_skipped(self):\n"
            "        pass\n"
            "    def test_ok(self):\n"
            "        self.assertTrue(True)\n",
            encoding="utf-8",
        )

        cases = (
            ("valid explicit --jflow", ("--jflow", JFLOW, "-k", "test_unattended_run_and_log"), 0,
             "executed_integration=1, skipped=0"),
            ("match 0 tests", ("--jflow", JFLOW, "-k", "no_such_test_name_ever"), 1,
             "executed_integration=0, skipped=0"),
            ("non-integration only", ("--jflow", JFLOW, "-k", "test_ci_verify_workflow"), 1,
             "executed_integration=0, skipped=0"),
            ("all skipped", ("--jflow", JFLOW, "--start-dir", str(only_skip)), 1,
             "executed_integration=0, skipped=1"),
            ("optional skip beside passing test", ("--jflow", JFLOW, "--start-dir", str(mixed)), 0,
             "executed_integration=1, skipped=1"),
        )
        for label, args, want_code, want_summary in cases:
            with self.subTest(label):
                res = self._run_verify(*args, env=env)
                self.assertEqual(res.returncode, want_code, res.stdout + res.stderr)
                self.assertIn(want_summary, res.stdout)

    def test_standalone_offline_fixture(self):
        """Proof row 3: standalone offline fixture runs next --json --meta, build, and independent check cleanly."""
        env = _clean_env(self.tmp)
        # Strip any host directory containing slirp4netns by building a minimal PATH without it.
        iso = self.tmp / "host-bin"
        iso.mkdir()
        shell = "/bin/sh" if os.access("/bin/sh", os.X_OK) else shutil.which("sh")
        for name, target in (("git", shutil.which("git")), ("env", shutil.which("env")),
                             ("python3", sys.executable), ("sh", shell)):
            if target:
                (iso / name).symlink_to(target)
        env["PATH"] = str(iso)
        self.assertIsNone(shutil.which("slirp4netns", path=env["PATH"]))

        res = self._run_verify("--standalone", "--jflow", JFLOW, env=env)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Standalone offline fixture: PASS", res.stdout)
        self.assertIn("next --json --meta", res.stdout)
        self.assertIn("executed_integration=1, skipped=0", res.stdout)
