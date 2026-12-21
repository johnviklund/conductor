"""Regression tests for caller-supplied policy enforcement (#56, Proof rows 1-6)."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import conductor  # noqa: E402
import conductor_policy as policy_mod  # noqa: E402

try:
    JFLOW = str(conductor.find_jflow(None))
except conductor.Stop:
    JFLOW = None

SLUG = "demo"
PROOF = (
    "## Proof\n"
    "| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 1 | one | s | c | p | new | red |\n"
    "| 2 | two | s | c | p | new | red |\n"
)
ALL_PROVED = [["PROVED", "PROVED"]]


@unittest.skipUnless(JFLOW, "jflow skill not installed")
class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.bin, self.temp = self.tmp / "repo", self.tmp / "bin", self.tmp / "temp"
        self.bin.mkdir()
        self.temp.mkdir()
        for name in ("claude", "codex", "copilot", "agy", "claude-agent-acp", "codex-acp"):
            (self.bin / name).symlink_to(HERE / "fake_cli.py")
        (self.bin / "gh").symlink_to(HERE / "fake_gh.py")
        for tool in ("gitleaks", "slirp4netns"):
            p = self.bin / tool
            p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            p.chmod(0o755)
        self.env = {
            k: v for k, v in os.environ.items()
            if k not in ("JFLOW_CONFIG", "CONDUCTOR_CONFIG", "TYPESAFE_API_KEY", "CONDUCTOR_JEV_URL",
                         "JFLOW_GH_LOCAL", "CONDUCTOR_SANDBOX", "CODEX_SANDBOX", "CLAUDE_SANDBOX",
                         "COPILOT_SANDBOX", "CODEX_CONFIG", "INITIAL_AGENT_MODE", "CODEX_PATH",
                         "COPILOT_HOME", "CONDUCTOR_STATE_DIR", "XDG_STATE_HOME",
                         "JFLOW_TRUSTED_DECISIONS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                         "http_proxy", "https_proxy", "all_proxy", "OPENAI_BASE_URL",
                         "OPENAI_API_BASE", "ANTHROPIC_BASE_URL", "GEMINI_API_BASE",
                         "GOOGLE_GEMINI_BASE_URL", "COPILOT_API_URL")
        }
        self.env.update(
            PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            CONDUCTOR_JFLOW=JFLOW,
            FAKE_LOG=str(self.tmp / "argv.jsonl"),
            FAKE_SCENARIO=str(self.tmp / "scenario.json"),
            GH_STATE=str(self.tmp / "gh.json"),
            GH_LOG=str(self.tmp / "gh.jsonl"),
            TMPDIR=str(self.temp),
            HOME=str(self.tmp / "home"),
            XDG_STATE_HOME=str(self.tmp / "state"),
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@t",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@t",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL="/dev/null",
        )
        (self.tmp / "home").mkdir()
        self.write_config({"schema_version": 1, "transport": "headless"})

    def write_config(self, data, name="conductor.json"):
        path = self.tmp / name
        path.write_text(json.dumps(data), encoding="utf-8")
        self.env["CONDUCTOR_CONFIG"] = str(path)
        return path

    def write_policy(self, data, path=None):
        target = Path(path) if path else self.tmp / "policy.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def git(self, *args, repo=None):
        return subprocess.run(
            ["git", "-C", str(repo or self.repo), *args],
            check=True, capture_output=True, text=True, env=self.env,
        ).stdout.strip()

    def file_fixture(self, spec_extra="", with_remote=False, **scenario):
        (self.tmp / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
        self.repo.mkdir(exist_ok=True)
        self.git("init", "-q")
        if with_remote:
            origin = self.tmp / "origin.git"
            subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, env=self.env)
            self.git("remote", "add", "origin", str(origin))
        (self.repo / "README.md").write_text("demo\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        base = self.git("rev-parse", "HEAD")
        run = self.repo / ".jflow" / SLUG
        run.mkdir(parents=True)
        (run / "spec.md").write_text(
            f"# {SLUG}\nStatus: ready\nBase: {base}\n\n## Constraints\n- Gate: none.\n{spec_extra}\n{PROOF}",
            encoding="utf-8",
        )
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "spec")
        return base

    def gh_fixture(self, spec_extra="", target="#3", issue="3", **scenario):
        (self.tmp / "scenario.json").write_text(json.dumps(dict(scenario, target=target)), encoding="utf-8")
        origin = self.tmp / "origin.git"
        if not origin.exists():
            subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, env=self.env)
        if not self.repo.exists():
            self.repo.mkdir()
            self.git("init", "-q")
            self.git("remote", "add", "origin", str(origin))
            (self.repo / "README.md").write_text("demo\n", encoding="utf-8")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "init")
        base = self.git("rev-parse", "HEAD")
        spec = (
            f"# {SLUG}\nStatus: ready\nBase: {base}\n\n"
            f"## Problem\nFixture. {spec_extra}\n\n## Goals\n1. Ship.\n\n## Non-goals\n- none\n\n"
            f"## Constraints\n- Gate: none.\n\n{PROOF}\n## Human checks\n- none\n"
        )
        (self.tmp / "gh.json").write_text(json.dumps({
            "nwo": "o/r", "private": True, "pulls": [],
            "issues": {str(issue): {"title": f"jflow: {SLUG}"}},
            "comments": {str(issue): [{
                "id": 1, "created_at": "2026-01-01T00:00:00Z", "user": {"login": "me"},
                "body": f"<!-- jflow:spec v1 sha={base} -->\n{spec}",
            }]},
        }), encoding="utf-8")
        return base

    def conduct(self, *args, target=SLUG, env_extra=None):
        env = dict(self.env, **(env_extra or {}))
        cmd = [sys.executable, str(HERE.parent / "conductor.py"), target, "--repo", str(self.repo), *args]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)

    def run_check(self, *args, env_extra=None):
        env = dict(self.env, **(env_extra or {}))
        cmd = [sys.executable, str(HERE.parent / "conductor.py"), "--check", "--repo", str(self.repo), *args]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)

    def calls(self, filename="argv.jsonl"):
        p = self.tmp / filename
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []

    def conductor_lines(self, target=SLUG, gh=False, event=None):
        if gh:
            git_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-dir"))
            path = git_dir / "jflow" / target.lstrip("#") / "conductor.jsonl"
        else:
            path = self.repo / ".jflow" / target / "run.jsonl"
        if not path.exists():
            return []
        items = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        items = [i for i in items if i.get("step") == "conductor"]
        return [i for i in items if i.get("event") == event] if event else items

    def start_local_route_stub(self, state):
        """Loopback HTTP server controlled by state['redirect'] (None -> 200 OK; URL -> 302 Location)."""
        hits = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def _reply(self):
                hits.append(self.command)
                loc = state.get("redirect")
                if loc is not None:
                    self.send_response(302)
                    self.send_header("Location", loc)
                else:
                    self.send_response(200)
                self.end_headers()

            do_HEAD = _reply
            do_GET = _reply

            def log_message(self, *a):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/v1", hits

    def start_jev_stub(self, decision=("approve", 0.92)):
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                c, v = decision
                body = json.dumps({"answers": {"forward": {"choice": c, "confidence": v},
                                               "reverse": {"choice": c, "confidence": v}}}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.env.update(
            TYPESAFE_API_KEY="sk-ant-fixture12345678901234567890",
            CONDUCTOR_JEV_URL=f"http://127.0.0.1:{server.server_port}/",
        )
        return got

    # ------------------------------------------------------------------ Row 1

    def test_row1_policy_permissions_and_unknown_permission(self):
        """#56 Row 1: allowed step passes; denied permissions and unknown required permissions exit 1 with 0 calls."""
        # 1a. Allowed GitHub-mode run with policy passes.
        self.gh_fixture(checks=ALL_PROVED)
        allow_pol = self.write_policy({
            "schema_version": 1,
            "permissions": {"hosted_agents": True, "jev": False, "github": True, "git_push": True},
        })
        res = self.conduct("--policy", str(allow_pol), target="#3")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertGreater(len(self.calls()), 0)

        # 1b. Table of denied / unknown policy cases: each exits 1 with 0 CLI/probe/gh calls.
        cases = (
            ("hosted_agents denied", {"schema_version": 1, "permissions": {"hosted_agents": False}}, "#3", True, "hosted_agents"),
            ("github denied", {"schema_version": 1, "permissions": {"github": False}}, "#3", True, "github"),
            ("unknown permission key", {"schema_version": 1, "permissions": {"external_telemetry": True}}, "#3", True, "external_telemetry"),
            ("unknown top-level key", {"schema_version": 1, "unknown_section": {}}, "#3", True, "policy"),
        )
        for name, pol_data, target, is_gh, want_cap in cases:
            with self.subTest(name):
                self.setUp()
                self.gh_fixture(checks=ALL_PROVED)
                pol = self.write_policy(pol_data)
                r = self.conduct("--policy", str(pol), target=target)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual(self.calls("argv.jsonl"), [])
                self.assertEqual(self.calls("probe.jsonl"), [])
                if want_cap == "github":
                    self.assertEqual(self.calls("gh.jsonl"), [])
                denials = self.conductor_lines(target=target, gh=is_gh, event="policy-denied")
                self.assertTrue(denials, r.stderr)
                self.assertEqual(denials[-1]["capability"], want_cap)

        # 1c. Denied git_push in file mode with a remote stops before pushing.
        with self.subTest("git_push denied in file mode"):
            self.setUp()
            self.file_fixture(checks=ALL_PROVED, with_remote=True)
            pol = self.write_policy({"schema_version": 1, "permissions": {"git_push": False}})
            r = self.conduct("--policy", str(pol))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            origin_refs = subprocess.run(
                ["git", "-C", str(self.tmp / "origin.git"), "for-each-ref"],
                capture_output=True, text=True, env=self.env,
            ).stdout.strip()
            self.assertEqual(origin_refs, "")
            self.assertEqual(self.conductor_lines(event="policy-denied")[-1]["capability"], "git_push")

        # 1d. Denied git_push on GitHub-mode done (pr ready) stops before pushing or readying PR.
        with self.subTest("git_push denied on pr ready"):
            self.setUp()
            self.gh_fixture(checks=ALL_PROVED, fail=["done"])
            pol_allow = self.write_policy({"schema_version": 1, "permissions": {"git_push": True}},
                                          path=self.tmp / "pol-allow.json")
            r_pause = self.conduct("--policy", str(pol_allow), target="#3")
            self.assertEqual(r_pause.returncode, 1, r_pause.stdout + r_pause.stderr)
            pushed_before = subprocess.run(
                ["git", "-C", str(self.tmp / "origin.git"), "rev-parse", "refs/heads/jflow/3"],
                capture_output=True, text=True, env=self.env,
            ).stdout.strip()
            self.assertTrue(pushed_before)
            (self.tmp / "scenario.json").write_text(json.dumps({
                "target": "#3", "checks": ALL_PROVED, "done_commit_files": {"WORKLOG.md": "done\n"},
            }), encoding="utf-8")
            pol_no_push = self.write_policy({"schema_version": 1, "permissions": {"git_push": False}},
                                            path=self.tmp / "pol-no-push.json")
            r_ready = self.conduct("--policy", str(pol_no_push), target="#3")
            self.assertEqual(r_ready.returncode, 1, r_ready.stdout + r_ready.stderr)
            pushed_after = subprocess.run(
                ["git", "-C", str(self.tmp / "origin.git"), "rev-parse", "refs/heads/jflow/3"],
                capture_output=True, text=True, env=self.env,
            ).stdout.strip()
            self.assertEqual(pushed_after, pushed_before)
            gh_state = json.loads((self.tmp / "gh.json").read_text(encoding="utf-8"))
            self.assertTrue(gh_state["pulls"][0]["draft"])
            self.assertEqual(self.conductor_lines(target="#3", gh=True, event="policy-denied")[-1]["capability"],
                             "git_push")

        # 1e. Direct runtime check of an unknown required permission fails closed.
        with self.assertRaises(policy_mod.PolicyDenial) as ctx:
            policy_mod.require_permission(None, "unknown_future_cap")
        self.assertEqual(ctx.exception.capability, "unknown_future_cap")

    # ------------------------------------------------------------------ Row 2

    def test_row2_jev_denied_and_allowed_control(self):
        """#56 Row 2: denied Jev exits 2 with 0 calls; allowed control sends 1 request and exits 0."""
        for allow, want_exit, want_calls in ((False, 2, 0), (True, 0, 1)):
            with self.subTest(allow_jev=allow):
                self.setUp()
                self.file_fixture(checks=ALL_PROVED, propose=True)
                got = self.start_jev_stub()
                self.write_config({
                    "schema_version": 1, "transport": "headless",
                    "jev": {"enabled": True, "vendor": "typesafe"},
                })
                pol = self.write_policy({"schema_version": 1, "permissions": {"jev": allow}})
                r = self.conduct("--policy", str(pol))
                self.assertEqual(r.returncode, want_exit, r.stdout + r.stderr)
                self.assertEqual(len(got), want_calls)
                if not allow:
                    denials = self.conductor_lines(event="policy-denied")
                    self.assertTrue(any(d["capability"] == "jev" for d in denials))

    # ------------------------------------------------------------------ Row 3

    def test_row3_denied_hosted_fallback_and_redirected_local_target(self):
        """#56 Row 3: hosted_agents=false allows bound local primary, denies hosted fallback and hosted redirect."""
        def setup_local_seats(reject=(), checks=ALL_PROVED, local_check=False):
            self.setUp()
            state = {"redirect": None}
            endpoint, _ = self.start_local_route_stub(state)
            check_seat = ({"model": "local-checker", "vendor": "local_check", "effort": "high", "fallback": None}
                          if local_check else
                          {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None})
            jflow_cfg = self.tmp / "jflow.json"
            jflow_cfg.write_text(json.dumps({
                "schema_version": 1,
                "different_vendors": local_check,
                "seats": {
                    "build": {
                        "model": "local-coder", "vendor": "local", "effort": "high",
                        "fallback": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None},
                    },
                    "check": check_seat,
                    "done": {"model": "local-coder", "vendor": "local", "effort": "high", "fallback": None},
                },
            }), encoding="utf-8")
            self.env["JFLOW_CONFIG"] = str(jflow_cfg)
            routes = {
                "local": {
                    "local_only": True, "cli": "codex", "models": ["local-coder"],
                    "endpoint": endpoint,
                },
            }
            clis = {"local": "codex", "openai": "codex"}
            if local_check:
                routes["local_check"] = {
                    "local_only": True, "cli": "claude", "models": ["local-checker"],
                    "endpoint": endpoint, "endpoint_env": "ANTHROPIC_BASE_URL",
                }
                clis["local_check"] = "claude"
            self.write_config({"schema_version": 1, "transport": "headless", "clis": clis, "routes": routes})
            self.file_fixture(checks=checks, reject=list(reject))
            pol = self.write_policy({"schema_version": 1, "permissions": {"hosted_agents": False}})
            return state, pol, endpoint

        # 3a. Control: bound local primary + bound local checker completes end-to-end with real codex config binding.
        with self.subTest("bound local control passes"):
            _, pol, endpoint = setup_local_seats(local_check=True)
            r = self.conduct("--policy", str(pol))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            calls = self.calls()
            self.assertGreaterEqual(len(calls), 3)
            codex_call = next(c for c in calls if c[0] == "codex")
            self.assertIn('model_provider="conductor_local"', codex_call)
            self.assertTrue(any(f'base_url="{endpoint}"' in arg for arg in codex_call), codex_call)

        # 3b. Denied hosted fallback: primary model rejected -> fallback to hosted openai exits 1, 0 fallback calls.
        with self.subTest("denied hosted fallback"):
            _, pol, _ = setup_local_seats(reject=["local-coder"], local_check=True)
            r = self.conduct("--policy", str(pol))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            all_calls = self.calls("argv.jsonl") + self.calls("probe.jsonl")
            self.assertFalse(any("gpt-6.1-sol" in " ".join(c) for c in all_calls), all_calls)
            denials = self.conductor_lines(event="policy-denied")
            self.assertTrue(any(d["capability"] == "hosted_agents" for d in denials))

        # 3c. Redirected local target: local endpoint redirects to hosted URL -> exits 1, 0 probe or step calls.
        with self.subTest("hosted HTTP redirect"):
            state, pol, _ = setup_local_seats(local_check=True)
            state["redirect"] = "https://hosted.invalid/v1"
            r = self.conduct("--policy", str(pol))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertEqual(self.calls("probe.jsonl"), [])
            self.assertEqual(self.calls("argv.jsonl"), [])
            denials = self.conductor_lines(event="policy-denied")
            self.assertEqual(denials[-1]["capability"], "hosted_agents")
            self.assertIn("redirect", denials[-1]["reason"])

        # 3d. Ambient proxy/base-URL redirect to hosted host -> exits 1, 0 probe or step calls.
        with self.subTest("hosted proxy env redirect"):
            _, pol, _ = setup_local_seats(local_check=True)
            r = self.conduct("--policy", str(pol), env_extra={"HTTPS_PROXY": "http://hosted.invalid:8080"})
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertEqual(self.calls("probe.jsonl"), [])
            self.assertEqual(self.calls("argv.jsonl"), [])

        # 3e. Real CLI destination binding matrix: ignored env vars and hosted-only CLIs are denied.
        with self.subTest("cli destination binding matrix"):
            _, _, endpoint = setup_local_seats(local_check=True)
            ceiling = policy_mod.validate_policy({"schema_version": 1, "permissions": {"hosted_agents": False}})
            cases = (
                ("codex OPENAI_API_BASE denied", "codex", {"endpoint_env": "OPENAI_API_BASE"}, {}, False),
                ("codex OPENAI_BASE_URL denied", "codex", {"endpoint_env": "OPENAI_BASE_URL"}, {}, False),
                ("codex config-bound allowed", "codex", {}, {}, True),
                ("copilot COPILOT_API_URL denied", "copilot", {"endpoint_env": "COPILOT_API_URL"}, {}, False),
                ("copilot COPILOT_PROVIDER_BASE_URL allowed", "copilot", {"endpoint_env": "COPILOT_PROVIDER_BASE_URL"}, {}, True),
                ("copilot COPILOT_PROVIDERS_CONFIG denied", "copilot", {"endpoint_env": "COPILOT_PROVIDER_BASE_URL"},
                 {"COPILOT_PROVIDERS_CONFIG": "/tmp/providers.json"}, False),
                ("claude unbound denied", "claude", {}, {}, False),
                ("claude ANTHROPIC_BASE_URL allowed", "claude", {"endpoint_env": "ANTHROPIC_BASE_URL"}, {}, True),
                ("antigravity hosted-only denied", "antigravity", {"endpoint_env": "GEMINI_API_BASE"}, {}, False),
            )
            for label, cli, route_extra, base_env, want_ok in cases:
                with self.subTest(label):
                    cfg = {"clis": {"local": cli}, "routes": {"local": {
                        "local_only": True, "cli": cli, "endpoint": endpoint, **route_extra}}}
                    if want_ok:
                        env_out, local_ep = policy_mod.verify_seat_binding(
                            ceiling, cfg, {"vendor": "local", "model": "local-coder"}, cli, base_env=base_env)
                        self.assertEqual(local_ep, endpoint)
                        if cli == "codex":
                            self.assertEqual(env_out, {})
                    else:
                        with self.assertRaises(policy_mod.PolicyDenial) as ctx:
                            policy_mod.verify_seat_binding(
                                ceiling, cfg, {"vendor": "local", "model": "local-coder"}, cli, base_env=base_env)
                        self.assertEqual(ctx.exception.capability, "hosted_agents")

    # ------------------------------------------------------------------ Row 4

    def test_row4_resume_drift_and_worker_overrides(self):
        """#56 Row 4: resume drift, loosened config, and repo/.git/sandbox overrides cannot widen saved policy."""
        self.file_fixture(checks=ALL_PROVED, propose=True)
        got = self.start_jev_stub()
        self.write_config({
            "schema_version": 1, "transport": "headless",
            "jev": {"enabled": True, "vendor": "typesafe"},
            "sandbox": {"enabled": False, "allowed_hosts": ["allowed.invalid", "denied.invalid"]},
        })
        strict = self.write_policy({
            "schema_version": 1,
            "permissions": {"jev": False},
            "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid"]},
        }, path=self.tmp / "strict.json")
        # Pause at edits wait point (Jev denied -> exit 2).
        r1 = self.conduct("--policy", str(strict))
        self.assertEqual(r1.returncode, 2, r1.stdout + r1.stderr)
        self.assertEqual(len(got), 0)

        # Loosen host config and plant worker overrides in repo and .git after pause.
        self.write_config({
            "schema_version": 1, "transport": "headless",
            "jev": {"enabled": True, "vendor": "typesafe"},
            "sandbox": {"enabled": False, "allowed_hosts": ["allowed.invalid", "denied.invalid", "evil.invalid"]},
        })
        repo_pol = self.write_policy(
            {"schema_version": 1, "permissions": {"jev": True}, "sandbox": {"required": False}},
            path=self.repo / ".jflow" / "policy.json",
        )
        git_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-dir"))
        git_pol = self.write_policy(
            {"schema_version": 1, "permissions": {"jev": True}, "sandbox": {"required": False}},
            path=git_dir / "jflow" / SLUG / "policy.json",
        )
        link_pol = self.tmp / "symlink-into-repo.json"
        link_pol.symlink_to(repo_pol)
        self.git("config", "conductor.policy", str(repo_pol))

        looser = self.write_policy({
            "schema_version": 1,
            "permissions": {"jev": True},
            "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid"]},
        }, path=self.tmp / "looser.json")
        looser_hosts = self.write_policy({
            "schema_version": 1,
            "permissions": {"jev": False},
            "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid", "denied.invalid"]},
        }, path=self.tmp / "looser-hosts.json")

        calls_before = len(self.calls())
        for label, pol_path, env_extra in (
            ("looser permission", looser, None),
            ("looser allowed_hosts", looser_hosts, None),
            ("repo policy", repo_pol, None),
            ("git-dir policy", git_pol, None),
            ("symlink into repo", link_pol, None),
            ("sandbox override", strict, {"CONDUCTOR_SANDBOX": "1"}),
            ("gh-local sandbox override", strict, {"JFLOW_GH_LOCAL": "1"}),
        ):
            with self.subTest(label):
                r = self.conduct("--policy", str(pol_path), env_extra=env_extra)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual(len(self.calls()), calls_before)
                self.assertEqual(len(got), 0)

        # Resume with omitted --policy: saved ceiling still holds (0 Jev calls, exit 2).
        r_omitted = self.conduct()
        self.assertEqual(r_omitted.returncode, 2, r_omitted.stdout + r_omitted.stderr)
        self.assertEqual(len(got), 0)

        # Approve wait point with omitted --policy: done runs under saved sandbox ceiling (allowed.invalid only).
        r_done = self.conduct("--answer", "yes")
        self.assertEqual(r_done.returncode, 0, r_done.stdout + r_done.stderr)
        done_call = self.calls()[-1]
        settings = json.loads(done_call[done_call.index("--settings") + 1])
        self.assertEqual(settings["sandbox"]["network"]["allowedDomains"], ["allowed.invalid"])
        self.assertEqual(len(got), 0)

    # ------------------------------------------------------------------ Row 5

    def test_row5_sandbox_intersection_and_non_enforcing_cli(self):
        """#56 Row 5: sandbox narrows to policy across claude, codex, copilot; antigravity exits 1 with 0 launches."""
        pol = self.write_policy({
            "schema_version": 1,
            "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid"]},
        })

        # 5a. claude (build/done) and codex (check): host disables sandbox with allowed.invalid + denied.invalid.
        self.file_fixture(checks=ALL_PROVED)
        self.write_config({
            "schema_version": 1, "transport": "headless",
            "sandbox": {"enabled": False, "allowed_hosts": ["allowed.invalid", "denied.invalid"]},
        })
        r = self.conduct("--policy", str(pol))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        build, check, _ = self.calls()
        claude_settings = json.loads(build[build.index("--settings") + 1])
        self.assertTrue(claude_settings["sandbox"]["enabled"])
        self.assertEqual(claude_settings["sandbox"]["network"]["allowedDomains"], ["allowed.invalid"])
        codex_profile = next(a for a in check if a.startswith("permissions.conductor="))
        self.assertIn("features.network_proxy=true", check)
        self.assertIn('"allowed.invalid"="allow"', codex_profile)
        self.assertNotIn("denied.invalid", codex_profile)

        # 5b. copilot: --sandbox enabled and COPILOT_HOME settings allow allowed.invalid only.
        with self.subTest("copilot"):
            self.setUp()
            self.file_fixture(checks=ALL_PROVED, record_env=["COPILOT_HOME"])
            pol = self.write_policy({
                "schema_version": 1,
                "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid"]},
            })
            self.write_config({
                "schema_version": 1, "transport": "headless",
                "clis": {"anthropic": "copilot", "openai": "codex"},
                "sandbox": {"enabled": False, "allowed_hosts": ["allowed.invalid", "denied.invalid"]},
            })
            r = self.conduct("--policy", str(pol))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            rec = [json.loads(l) for l in (self.tmp / "recorded_env.jsonl").read_text().splitlines()]
            cop = next(e for e in rec if e["bin"] == "copilot")
            self.assertIn("--sandbox", cop["argv"])
            cop_settings = json.loads((Path(cop["env"]["COPILOT_HOME"]) / "settings.json").read_text())
            self.assertEqual(cop_settings["sandbox"]["userPolicy"]["network"]["allowedHosts"], ["allowed.invalid"])

        # 5c. antigravity: non-enforcing CLI exits 1 with 0 launches.
        with self.subTest("antigravity"):
            self.setUp()
            self.file_fixture(checks=ALL_PROVED)
            pol = self.write_policy({
                "schema_version": 1,
                "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid"]},
            })
            self.write_config({
                "schema_version": 1, "transport": "headless",
                "clis": {"anthropic": "antigravity", "openai": "codex"},
                "sandbox": {"enabled": False, "allowed_hosts": ["allowed.invalid", "denied.invalid"]},
            })
            r = self.conduct("--policy", str(pol))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertEqual(self.calls("probe.jsonl"), [])
            self.assertEqual(self.calls("argv.jsonl"), [])
            self.assertEqual(self.conductor_lines(event="policy-denied")[-1]["capability"], "sandbox")

        # 5d. allow_write path intersection preserves a narrower policy child inside a broader host parent.
        with self.subTest("allow_write child intersection"):
            base_box = {
                "enabled": True, "allow_local_unix_sockets": False, "hosts": [],
                "write": ["/workspace/.git", "/opt/assets", "/opt/other"],
                "deny": ["~/.ssh", "~/.config/gh"], "sockets": [], "git_dirs": ["/workspace/.git"],
            }
            narrowed = policy_mod.intersect_sandbox(
                base_box,
                policy_mod.validate_policy({
                    "schema_version": 1,
                    "sandbox": {"allow_write": ["/opt/assets/generated"]},
                }),
            )
            self.assertEqual(narrowed["write"], ["/workspace/.git", "/opt/assets/generated"])

    # ------------------------------------------------------------------ Row 6

    def test_row6_denials_omit_sensitive_markers_and_check_read_only(self):
        """#56 Row 6: denials never leak payload/secret/path/email markers; --check --policy stays read-only."""
        markers = (
            "SYNTHETIC_PAYLOAD_MARKER_991",
            "sk-ant-SYNTHETICSECRET123456789012345",
            "SYNTHETIC_PATH_MARKER_773",
            "synthetic.account.882@example.invalid",
        )
        # 6a. Sensitive markers in repo policy path, unknown key, Jev key/spec, and redirect header.
        self.gh_fixture(spec_extra=f"payload={markers[0]} email={markers[3]}", checks=ALL_PROVED)
        bad_repo_pol = self.write_policy(
            {"schema_version": 1, "permissions": {markers[1]: True}},
            path=self.repo / markers[2] / f"{markers[3]}.json",
        )
        r_bad = self.conduct("--policy", str(bad_repo_pol), target="#3", env_extra={"TYPESAFE_API_KEY": markers[1]})
        self.assertEqual(r_bad.returncode, 1)

        # Redirect header carrying all 4 markers.
        state = {"redirect": f"https://{markers[3]}:{markers[1]}@hosted.invalid/{markers[2]}?p={markers[0]}"}
        endpoint, _ = self.start_local_route_stub(state)
        self.write_config({
            "schema_version": 1, "transport": "headless",
            "routes": {"anthropic": {"local_only": True, "cli": "claude", "endpoint": endpoint,
                                     "endpoint_env": "ANTHROPIC_BASE_URL"}},
        })
        pol_local = self.write_policy({"schema_version": 1, "permissions": {"hosted_agents": False}})
        r_redir = self.conduct("--policy", str(pol_local), target="#3")
        self.assertEqual(r_redir.returncode, 1)

        # Malformed external host config under an active --policy: safe denial logged, 0 path leaks, 0 CLI calls.
        bad_cfg = self.tmp / markers[2] / "bad-config.json"
        bad_cfg.parent.mkdir(parents=True, exist_ok=True)
        bad_cfg.write_text("{not valid json", encoding="utf-8")
        r_bad_cfg = self.conduct("--config", str(bad_cfg), "--policy", str(pol_local), target="#3")
        self.assertEqual(r_bad_cfg.returncode, 1)
        self.assertEqual(self.calls("argv.jsonl"), [])

        # Check stderr and conductor.jsonl for 0 leaks and valid safe denial records.
        git_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-dir"))
        log_text = (git_dir / "jflow" / "3" / "conductor.jsonl").read_text(encoding="utf-8")
        combined = r_bad.stderr + "\n" + r_redir.stderr + "\n" + r_bad_cfg.stderr + "\n" + log_text
        for marker in markers:
            self.assertNotIn(marker, combined)
        denials = self.conductor_lines(target="#3", gh=True, event="policy-denied")
        self.assertGreaterEqual(len(denials), 3)
        for d in denials:
            self.assertIn(d["capability"], ("policy", "hosted_agents", "unknown_permission"))
            self.assertTrue(d["reason"])

        # --check --policy with malformed external host config also omits path markers and writes nothing.
        r_chk_bad = self.run_check("#3", "--config", str(bad_cfg), "--policy", str(pol_local))
        self.assertEqual(r_chk_bad.returncode, 1)
        for marker in markers:
            self.assertNotIn(marker, r_chk_bad.stdout + r_chk_bad.stderr)

        # 6b. --check --policy stays read-only, skips denied probes and gh auth, and leaks 0 markers.
        with self.subTest("check --policy read-only"):
            self.setUp()
            self.file_fixture(checks=ALL_PROVED)
            self.write_config({
                "schema_version": 1, "transport": "acp",
                "jev": {"enabled": True, "vendor": "typesafe"},
                "sandbox": {"enabled": False, "allowed_hosts": ["allowed.invalid", "denied.invalid"]},
            })
            pol_dir = self.tmp / markers[2] / markers[3]
            pol = self.write_policy({
                "schema_version": 1,
                "permissions": {"hosted_agents": False, "jev": False, "github": False},
                "sandbox": {"required": True, "allowed_hosts": ["allowed.invalid"]},
            }, path=pol_dir / "policy.json")
            index_path = self.repo / ".git" / "index"
            index_before = (index_path.read_bytes(), index_path.stat().st_mtime_ns)
            trust_before = list((self.tmp / "state").rglob("*")) if (self.tmp / "state").exists() else []
            r_chk = self.run_check("#3", "--policy", str(pol), env_extra={"TYPESAFE_API_KEY": markers[1]})
            self.assertEqual(r_chk.returncode, 1, r_chk.stdout + r_chk.stderr)
            self.assertEqual((index_path.read_bytes(), index_path.stat().st_mtime_ns), index_before)
            self.assertFalse((self.repo / ".git" / "jflow").exists())
            trust_after = list((self.tmp / "state").rglob("*")) if (self.tmp / "state").exists() else []
            self.assertEqual(trust_after, trust_before)
            self.assertEqual(self.calls("acp.jsonl"), [])
            self.assertEqual(self.calls("gh.jsonl"), [])
            self.assertIn("policy denied (hosted_agents)", r_chk.stdout)
            self.assertIn("policy denied (github)", r_chk.stdout)
            self.assertIn("sandbox.enabled: true", r_chk.stdout)
            self.assertIn("sandbox.allowed_hosts: allowed.invalid", r_chk.stdout)
            self.assertNotIn("denied.invalid", r_chk.stdout)
            for marker in markers:
                self.assertNotIn(marker, r_chk.stdout + r_chk.stderr)

        # 6c. --check --policy with ACP, sandbox enabled, hosted_agents=false, and Codex local route keeps local binding.
        with self.subTest("check --policy acp codex local binding with sandbox"):
            self.setUp()
            self.file_fixture(checks=ALL_PROVED)
            endpoint, hits = self.start_local_route_stub({"redirect": None})
            self.write_config({
                "schema_version": 1, "transport": "acp",
                "sandbox": {"enabled": True},
                "routes": {"openai": {"local_only": True, "cli": "codex", "endpoint": endpoint}},
            })
            pol = self.write_policy({
                "schema_version": 1,
                "permissions": {"hosted_agents": False},
                "sandbox": {"required": True},
            })
            r_chk = self.run_check(SLUG, "--policy", str(pol))
            starts = [r for r in self.calls("acp.jsonl") if r.get("bin") == "codex-acp" and "env" in r]
            self.assertTrue(starts, r_chk.stdout + r_chk.stderr)
            self.assertEqual(len(hits), len(starts))
            for r in starts:
                cfg = json.loads(r["env"]["CODEX_CONFIG"])
                self.assertEqual(cfg.get("model_provider"), "conductor_local")
                self.assertEqual(cfg["model_providers"]["conductor_local"]["base_url"], endpoint)
                self.assertEqual(cfg.get("openai_base_url"), endpoint)
                self.assertEqual(cfg["permissions"]["conductor"]["filesystem"].get(r["env"]["TMPDIR"]), "write")
                self.assertIn('model_provider="conductor_local"', r["wrapper"])
                self.assertIn(endpoint, r["wrapper"])


if __name__ == "__main__":
    unittest.main()
