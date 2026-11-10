"""Run: python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "gemba" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import git_guard as gg  # noqa: E402

CARD = """schema = 1
[project]
name = "demo"
decision_owner = "me"
[git]
release_branch = "main"
integration_branch = "dev"
twin_suffixes = ["-dev", "-uat"]
area_prefixes = ["fe/", "be/", "exp/", "docs/", "chore/"]
release_prefix = "chore/release-"
"""


def sh(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "demo"
        self.repo.mkdir()
        sh(self.repo, "git", "init", "-q", "-b", "main")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "gemba.toml").write_text(CARD)
        sh(self.repo, "git", "add", "-A")
        sh(self.repo, "git", "commit", "-qm", "init")
        sh(self.repo, "git", "branch", "dev")

    def tearDown(self):
        self.tmp.cleanup()

    def bash(self, cmd, cwd=None):
        return gg.decide("Bash", {"command": cmd}, cwd or self.repo, gg.rules_for)

    def on(self, branch, create_from=None):
        if create_from:
            sh(self.repo, "git", "switch", "-q", "-c", branch, create_from)
        else:
            sh(self.repo, "git", "switch", "-q", branch)

    # --- commits
    def test_commit_needs_scope_tag(self):
        self.on("be/x", "main")
        self.assertEqual(self.bash('git commit -m "fix stuff"')[0], "deny")
        self.assertIsNone(self.bash('git commit -m "[go][backend] fix stuff"'))
        self.assertIsNone(self.bash('cd . && git add -A && git commit -m "[repo] notes"'))

    def test_no_commit_on_twin_or_trunk(self):
        self.on("be/x-dev", "dev")
        self.assertEqual(self.bash('git commit -m "[go] x"')[0], "deny")
        self.on("be/y-uat", "dev")
        self.assertEqual(self.bash('git commit -m "[go] x"')[0], "deny")
        self.on("main")
        self.assertEqual(self.bash('git commit -m "[go] x"')[0], "deny")

    def test_commit_finishing_a_merge_on_twin_is_allowed(self):
        self.on("be/x-dev", "dev")
        gitdir = self.repo / ".git"
        (gitdir / "MERGE_HEAD").write_text("0" * 40 + "\n")
        self.assertIsNone(self.bash("git commit --no-edit"))

    # --- branch creation
    def test_branch_bases(self):
        self.on("main")
        self.assertIsNone(self.bash("git switch -c be/new"))
        self.assertEqual(self.bash("git switch -c be/new-dev")[0], "deny")
        self.assertIsNone(self.bash("git switch -c be/new-dev origin/dev"))
        self.assertIsNone(self.bash("git checkout -b be/new-uat dev"))
        self.assertEqual(self.bash("git checkout -b be/new dev")[0], "deny")
        self.assertIsNone(self.bash("git checkout -b tmp/whatever dev"))  # outside the area prefixes

    # --- push
    def test_push(self):
        self.on("main")
        self.assertEqual(self.bash("git push")[0], "deny")
        self.on("be/x", "main")
        self.assertIsNone(self.bash("git push -u origin be/x"))
        self.assertEqual(self.bash("git push origin HEAD:dev")[0], "deny")
        self.assertEqual(self.bash("git push --force origin be/x")[0], "ask")

    # --- PRs
    def test_pr_rules(self):
        self.on("be/x", "main")
        self.assertEqual(self.bash("gh pr create --base dev --title t --body b")[0], "deny")
        with mock.patch.object(gg, "merged_twin_pr", return_value=(None, None)):
            self.assertEqual(self.bash("gh pr create --base main -t t -b b")[0], "deny")
            self.assertEqual(self.bash("gh pr create -t t -b b")[0], "deny")  # default base = main
        with mock.patch.object(gg, "merged_twin_pr", return_value=(166, None)):
            d, reason = self.bash("gh pr create --base main -t t -b b")
            self.assertEqual(d, "ask")
            self.assertIn("#166", reason)
        self.assertEqual(self.bash("gh pr create --base main --head be/x-dev -t t -b b")[0], "deny")
        self.assertIsNone(self.bash("gh pr create --base dev --head be/x-dev -t t -b b"))
        self.assertIsNone(self.bash("gh pr create --base main --head chore/release-2.9.0 -t t -b b"))

    def test_mcp_pr_tool(self):
        with mock.patch.object(gg, "merged_twin_pr", return_value=(None, None)):
            d = gg.decide("mcp__github__create_pull_request", {"head": "be/x", "base": "main"},
                          self.repo, gg.rules_for)
        self.assertEqual(d[0], "deny")

    # --- scope
    def test_silent_without_git_table(self):
        (self.repo / ".claude" / "gemba.toml").write_text('schema = 1\n[project]\nname = "d"\ndecision_owner = "m"\n')
        self.on("main")
        self.assertIsNone(self.bash("git push"))

    def test_hook_io_and_fail_open(self):
        self.on("main")
        inp = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": str(self.repo)})
        out = subprocess.run([sys.executable, str(SCRIPTS / "git_guard.py")], input=inp,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        bad = subprocess.run([sys.executable, str(SCRIPTS / "git_guard.py")], input="not json",
                             capture_output=True, text=True)
        self.assertEqual((bad.returncode, bad.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
