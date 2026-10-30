import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "route.py"


class RouteTests(unittest.TestCase):
    def run_step(self, step):
        return subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(step),
                              capture_output=True, text=True)

    def test_plan_order(self):
        step = json.loads(Path(__file__).with_name("plan-step.json").read_text())
        result = self.run_step(step)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5", "options": {"effort": "high"}},
            {"providerInstanceId": "claudeAgent", "model": "claude-sonnet-5-5", "options": {"effort": "xhigh"}},
            {"providerInstanceId": "codex", "model": "gpt-6-sol", "options": {"reasoningEffort": "xhigh"}},
        ])

    def test_workhorse_and_unknown_vendor(self):
        fallback = {"vendor": "OpenAI", "name": "GPT-6.1 Sol", "effort": "medium"}
        for primary in (fallback, {"vendor": "Google", "name": "Gemini", "effort": "high"}):
            with self.subTest(primary=primary):
                result = self.run_step({"key": "execute:logic", "model": primary, "fallback": [fallback]})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)[0], {"providerInstanceId": "codex",
                    "model": "gpt-6.1-sol", "options": {"reasoningEffort": "medium"}})

    def test_unmapped_step(self):
        for model in (None, {"vendor": "Google", "name": "Gemini", "effort": "high"}):
            with self.subTest(model=model):
                result = self.run_step({"key": "execute:logic", "model": model, "fallback": []})
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn("execute:logic", result.stderr)
