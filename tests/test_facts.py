"""Run: python3 -m unittest discover -s tests"""
import datetime as dt
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "gemba" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import facts  # noqa: E402

TODAY = dt.date(2026, 11, 9)


def run(*args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(SCRIPTS / "facts.py"), *args],
                          cwd=cwd, env=env, capture_output=True, text=True)


class ValidateTest(unittest.TestCase):
    def test_every_project_card_is_valid(self):
        # cards live in GEMBA_HOME (private, outside this repo); skip where there is none
        cards = sorted((facts.gemba_home() / "projects").glob("*.toml"))
        if not cards:
            self.skipTest(f"no cards under {facts.gemba_home()}")
        for p in cards:
            with p.open("rb") as fh:
                errors, _ = facts.validate(tomllib.load(fh), TODAY)
            self.assertEqual(errors, [], p.name)

    def test_missing_fields_are_errors(self):
        errors, _ = facts.validate({"schema": 1, "project": {"name": "x"},
                                    "facts": [{"claim": "c"}]}, TODAY)
        self.assertIn("project.decision_owner is required (string)", errors)
        self.assertTrue(any("facts[0].source" in e for e in errors))
        self.assertTrue(any("facts[0].as_of" in e for e in errors))

    def test_stale_and_conflict_facts_warn(self):
        card = {"schema": 1, "project": {"name": "x", "decision_owner": "y"},
                "facts": [{"claim": "old", "source": "s", "as_of": dt.date(2026, 9, 1)},
                          {"claim": "c", "source": "s", "as_of": TODAY, "status": "conflict"}]}
        errors, warnings = facts.validate(card, TODAY)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 2)

    def test_unknown_dimension_is_error(self):
        card = {"schema": 1, "project": {"name": "x", "decision_owner": "y"},
                "facts": [{"claim": "c", "source": "s", "as_of": TODAY, "dimension": "nope"}]}
        errors, _ = facts.validate(card, TODAY)
        self.assertTrue(any("nope" in e for e in errors))


class CliTest(unittest.TestCase):
    def test_repo_local_card_wins_and_no_card_exits_3(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "proj"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            env = {"PATH": "/usr/bin:/bin", "GEMBA_HOME": str(Path(d) / "home"), "HOME": d}
            self.assertEqual(run("locate", cwd=repo, env=env).returncode, 3)
            (repo / ".claude").mkdir()
            (repo / ".claude" / "gemba.toml").write_text(
                'schema = 1\n[project]\nname = "proj"\ndecision_owner = "me"\n')
            r = run("show", cwd=repo, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(".gemba", r.stdout)

    def test_invalid_card_exits_4(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.toml"
            p.write_text("schema = 2\n")
            self.assertEqual(run("check", str(p)).returncode, 4)


if __name__ == "__main__":
    unittest.main()
