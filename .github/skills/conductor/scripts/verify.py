#!/usr/bin/env python3
"""Verify Conductor with a compatible JFlow install and non-zero executed integration tests."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
TESTS_DIR = SCRIPTS_DIR / "tests"
CONDUCTOR = SCRIPTS_DIR / "conductor.py"

sys.path.insert(0, str(SCRIPTS_DIR))
import conductor  # noqa: E402

PROOF = (
    "## Proof\n"
    "| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 1 | one | s | c | p | new | red |\n"
    "| 2 | two | s | c | p | new | red |\n"
)


def _isolated_bin(root, fake_tools=False):
    """Build a minimal PATH holding only core tools plus optional fake CLIs, never slirp4netns or gh."""
    bin_dir = root / "bin"
    bin_dir.mkdir()
    shell = "/bin/sh" if os.access("/bin/sh", os.X_OK) else shutil.which("sh")
    for name, target in (("git", shutil.which("git")), ("env", shutil.which("env")),
                         ("python3", sys.executable), ("sh", shell)):
        if target:
            (bin_dir / name).symlink_to(target)
    if fake_tools:
        fake_cli = TESTS_DIR / "fake_cli.py"
        for name in ("claude", "codex", "copilot", "agy", "claude-agent-acp", "codex-acp"):
            (bin_dir / name).symlink_to(fake_cli)
        gitleaks = bin_dir / "gitleaks"
        gitleaks.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        gitleaks.chmod(0o755)
    return bin_dir


def _isolated_env(root, jflow_path, bin_dir):
    """Build an offline env with clean HOME and no user git, jflow, conductor, or account config."""
    home, temp = root / "home", root / "temp"
    home.mkdir(exist_ok=True)
    temp.mkdir(exist_ok=True)
    env = {k: os.environ[k] for k in ("LANG", "LC_ALL", "LC_CTYPE", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "SYSTEMROOT")
           if k in os.environ}
    env.update(
        PATH=str(bin_dir),
        HOME=str(home),
        XDG_STATE_HOME=str(root / "state"),
        TMPDIR=str(temp),
        CONDUCTOR_JFLOW=str(jflow_path),
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@t",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@t",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
    )
    return env


def _create_fixture_repo(root, env, slug="demo"):
    """Initialize a clean temporary git repository with a ready jflow spec."""
    repo = root / "repo"
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True, env=env)
    git("init", "-q")
    (repo / "README.md").write_text("demo\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "init")
    head = git("rev-parse", "HEAD").stdout.strip()
    run = repo / ".jflow" / slug
    run.mkdir(parents=True)
    (run / "spec.md").write_text(f"# {slug}\nStatus: ready\nBase: {head}\n\n## Constraints\n\n{PROOF}", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "spec")
    return repo


def _parse_json_cmd(cmd, env, label, jflow_path):
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
    if res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip() or f"exit {res.returncode}"
        raise ValueError(f"incompatible jflow ({jflow_path}): '{label}' failed: {detail}")
    try:
        data = json.loads(res.stdout)
    except ValueError as e:
        raise ValueError(f"incompatible jflow ({jflow_path}): '{label}' returned invalid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"incompatible jflow ({jflow_path}): '{label}' did not return a JSON object")
    return data


def check_jflow_compatibility(jflow_path):
    """Verify jflow_path supports both `seat` and `next --json --meta`."""
    with tempfile.TemporaryDirectory(prefix="conductor-jflow-probe-") as tmp:
        root = Path(tmp)
        env = _isolated_env(root, jflow_path, _isolated_bin(root, fake_tools=False))
        repo = _create_fixture_repo(root, env, slug="probe")
        seat = _parse_json_cmd(
            [sys.executable, str(jflow_path), "seat", "build", "--repo", str(repo)],
            env, "seat build", jflow_path,
        )
        for key in ("model", "vendor", "effort"):
            if not isinstance(seat.get(key), str) or not seat[key].strip():
                raise ValueError(f"incompatible jflow ({jflow_path}): 'seat build' missing {key}")
        nxt = _parse_json_cmd(
            [sys.executable, str(jflow_path), "next", "probe", "--json", "--meta", "--repo", str(repo)],
            env, "next --json --meta", jflow_path,
        )
        meta = nxt.get("meta")
        if nxt.get("step") != "build" or not isinstance(meta, dict) or not meta.get("spec_sha256"):
            raise ValueError(f"incompatible jflow ({jflow_path}): 'next --json --meta' missing step or meta.spec_sha256")


def run_standalone_fixture(jflow_path):
    """Run an offline end-to-end fixture through next --json --meta, build, and independent check."""
    with tempfile.TemporaryDirectory(prefix="conductor-standalone-") as tmp:
        root = Path(tmp)
        env = _isolated_env(root, jflow_path, _isolated_bin(root, fake_tools=True))
        if shutil.which("slirp4netns", path=env["PATH"]):
            raise RuntimeError("standalone fixture PATH unexpectedly exposes slirp4netns")
        env["FAKE_LOG"] = str(root / "argv.jsonl")
        env["FAKE_SCENARIO"] = str(root / "scenario.json")
        (root / "scenario.json").write_text(json.dumps({"checks": [["PROVED", "PROVED"]]}), encoding="utf-8")
        repo = _create_fixture_repo(root, env, slug="demo")

        before = _parse_json_cmd(
            [sys.executable, str(jflow_path), "next", "demo", "--json", "--meta", "--repo", str(repo)],
            env, "next --json --meta", jflow_path,
        )
        if before.get("step") != "build" or not isinstance(before.get("meta"), dict):
            raise RuntimeError(f"standalone fixture expected build step from next --json --meta, got {before!r}")

        res = subprocess.run(
            [sys.executable, str(CONDUCTOR), "demo", "--repo", str(repo), "--jflow", str(jflow_path)],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL,
        )
        if res.returncode != 0:
            detail = res.stderr.strip() or res.stdout.strip() or f"exit {res.returncode}"
            raise RuntimeError(f"standalone fixture conductor run failed (exit {res.returncode}): {detail}")

        run_log = repo / ".jflow" / "demo" / "run.jsonl"
        entries = [json.loads(line) for line in run_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        cond = [e for e in entries if e.get("step") == "conductor"]
        ends = {e.get("for"): e for e in cond if e.get("event") == "end" and e.get("exit") == 0}
        if not {"build", "check", "done"}.issubset(ends):
            raise RuntimeError(f"standalone fixture missing completed steps; saw {sorted(ends)}")
        ind = [e for e in cond if e.get("event") == "independence"]
        build_model, check_model = ends["build"]["model"], ends["check"]["model"]
        if not ind or build_model not in (ind[0].get("contributors") or []) or check_model == build_model:
            raise RuntimeError(
                f"standalone fixture did not verify independent check (build={build_model}, check={check_model}, ind={ind})"
            )

        after = _parse_json_cmd(
            [sys.executable, str(jflow_path), "next", "demo", "--json", "--meta", "--repo", str(repo)],
            env, "next --json --meta", jflow_path,
        )
        if after.get("step") is not None:
            raise RuntimeError(f"standalone fixture did not finish cleanly; next step is {after.get('step')!r}")
        return build_model, check_model


class IntegrationResult(unittest.TextTestResult):
    """Track executed and skipped integration tests separately from non-integration unit tests."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.executed_integration = 0
        self.skipped_integration = 0
        self.executed_non_integration = 0
        self.skipped_non_integration = 0
        self._counted = set()

    @staticmethod
    def _is_integration(test):
        return bool(getattr(test, "INTEGRATION", True))

    def _record_executed(self, test):
        if isinstance(test, (unittest.suite._ErrorHolder, unittest.loader._FailedTest)) or id(test) in self._counted:
            return
        self._counted.add(id(test))
        if self._is_integration(test):
            self.executed_integration += 1
        else:
            self.executed_non_integration += 1

    def addSuccess(self, test):
        super().addSuccess(test)
        self._record_executed(test)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record_executed(test)

    def addError(self, test, err):
        super().addError(test, err)
        self._record_executed(test)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._record_executed(test)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._record_executed(test)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._record_executed(test)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        if self._is_integration(test):
            self.skipped_integration += 1
        else:
            self.skipped_non_integration += 1


def _print_summary(executed_integration, skipped, non_integration=0):
    extra = f", non_integration={non_integration}" if non_integration else ""
    print(f"Summary: executed_integration={executed_integration}, skipped={skipped}{extra}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jflow", help="path to jflow's scripts/jflow.py")
    parser.add_argument("-k", action="append", default=[], metavar="PATTERN",
                        help="only run test methods and classes matching the pattern (repeatable)")
    parser.add_argument("--start-dir", help="directory to discover unittest suites from")
    parser.add_argument("--pattern", default="test*.py", help="filename pattern for unittest discovery")
    parser.add_argument("--standalone", action="store_true",
                        help="run only the standalone offline fixture (next --json --meta, build, independent check)")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose unittest output")
    args = parser.parse_args(argv)

    if args.standalone and (args.k or args.start_dir):
        print("Verification failed: --standalone cannot be combined with -k or --start-dir", file=sys.stderr)
        _print_summary(0, 0)
        return 1

    try:
        jflow_path = conductor.find_jflow(args.jflow)
        check_jflow_compatibility(jflow_path)
    except (conductor.Stop, ValueError) as exc:
        msg = exc.reason if isinstance(exc, conductor.Stop) else str(exc)
        print(f"Verification failed: {msg}", file=sys.stderr)
        _print_summary(0, 0)
        return 1

    run_standalone = args.standalone or (args.start_dir is None and not args.k)
    standalone_count = 0
    if run_standalone:
        try:
            build_model, check_model = run_standalone_fixture(jflow_path)
        except (RuntimeError, ValueError) as exc:
            print(f"Verification failed: {exc}", file=sys.stderr)
            _print_summary(0, 0)
            return 1
        print(f"Standalone offline fixture: PASS (next --json --meta, build={build_model}, check={check_model})")
        standalone_count = 1
        if args.standalone:
            _print_summary(1, 0)
            return 0

    os.environ["CONDUCTOR_JFLOW"] = str(jflow_path)
    start_dir = Path(os.path.join(os.getcwd(), args.start_dir)) if args.start_dir else TESTS_DIR
    loader = unittest.TestLoader()
    if args.k:
        loader.testNamePatterns = [p if "*" in p else f"*{p}*" for p in args.k]
    suite = loader.discover(start_dir=str(start_dir), pattern=args.pattern, top_level_dir=str(start_dir))
    runner = unittest.TextTestRunner(resultclass=IntegrationResult, verbosity=2 if args.verbose else 1)
    result = runner.run(suite)

    total_executed = result.executed_integration + standalone_count
    total_skipped = result.skipped_integration + result.skipped_non_integration
    _print_summary(total_executed, total_skipped, result.executed_non_integration)

    if not result.wasSuccessful():
        print("Verification failed: test failures or errors", file=sys.stderr)
        return 1
    if result.executed_integration == 0:
        print("Verification failed: zero discovered integration tests executed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
