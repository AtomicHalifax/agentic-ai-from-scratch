import sys
import unittest

from app import ConfigError, load_config, redacted
from main import DEPLOY, lint_compose, lint_dockerfile, lint_dockerignore, sigterm_drill

GOOD = {"AGENT_BASE_URL": "http://x/v1", "AGENT_MODEL": "m"}


class ConfigTests(unittest.TestCase):
    def test_defaults_and_types(self):
        cfg = load_config({**GOOD, "PORT": "9000"})
        self.assertEqual((cfg["PORT"], cfg["WORKERS"], cfg["AGENT_API_KEY"]), (9000, 4, ""))

    def test_all_problems_reported_at_once(self):
        with self.assertRaises(ConfigError) as e:
            load_config({"PORT": "x", "LOG_LEVEL": "loud"})
        msg = str(e.exception)
        for part in ("AGENT_BASE_URL is required", "AGENT_MODEL is required", "PORT must be int", "LOG_LEVEL"):
            self.assertIn(part, msg)

    def test_redaction(self):
        out = redacted(load_config({**GOOD, "AGENT_API_KEY": "abc"}))
        self.assertEqual(out["AGENT_API_KEY"], "***")
        self.assertEqual(redacted(load_config(GOOD))["AGENT_API_KEY"], "")


class LintTests(unittest.TestCase):
    def test_shipped_files_are_clean(self):
        self.assertEqual(lint_dockerfile((DEPLOY / "Dockerfile").read_text()), [])
        self.assertEqual(lint_dockerignore((DEPLOY / ".dockerignore").read_text()), [])
        self.assertEqual(lint_compose((DEPLOY / "compose.yaml").read_text(), 25), [])

    def test_bad_dockerfile(self):
        errors = [m for lvl, m in lint_dockerfile((DEPLOY / "Dockerfile.bad").read_text()) if lvl == "error"]
        self.assertEqual(len(errors), 4)

    def test_specific_rules(self):
        self.assertTrue(lint_dockerfile("FROM python\nUSER app\nCMD [\"x\"]\nHEALTHCHECK CMD x"))
        self.assertEqual(lint_dockerfile("FROM python:3.12\nUSER app\nHEALTHCHECK CMD x\nCMD [\"python\", \"a.py\"]"), [])
        self.assertTrue(any("non-root" in m for _, m in lint_dockerfile("FROM python:3.12\nUSER root\nCMD [\"x\"]")))
        self.assertTrue(any("isn't longer" in m for _, m in lint_compose("stop_grace_period: 20s\nread_only: true\ncap_drop\nmemory:\nimage: a:1", 25)))
        self.assertTrue(any("literal secret" in m for _, m in lint_compose("AGENT_API_KEY: abcdefghijklmnop", 1)))
        self.assertTrue(any("latest" in m for _, m in lint_compose("image: a:latest", 1)))
        self.assertEqual(len(lint_dockerignore("node_modules")), 2)


@unittest.skipIf(sys.platform == "win32", "POSIX signals")
class DrainTests(unittest.TestCase):
    def test_sigterm_finishes_in_flight_work_within_grace(self):
        r = sigterm_drill(grace=5, run_seconds=1.0)
        self.assertEqual((r["request"], r["exit_code"], r["readyz_while_draining"]), ("200 done", 0, 503))
        self.assertEqual(r["logs"][-1]["event"], "drained")

    def test_grace_expiry_exits_non_zero(self):
        r = sigterm_drill(grace=1, run_seconds=3.0)
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual(r["logs"][-1]["event"], "grace.expired")


if __name__ == "__main__":
    unittest.main()
