"""Run: python3 -m unittest discover -s tests"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "gemba" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import learning  # noqa: E402

BACKLOG = """# 学习清单

## 待学

<!-- 格式：
### [日期] 概念名 — 来自哪个任务
-->

### [2026-10-26] SIFT + RANSAC — 来自 demo 项目 开关 H
- 当时怎么用的：数内点
- 想深挖的层面：原理

### [2026-11-09] pre-mortem — 来自 gemba:analyze
- 当时怎么用的：先查致命条件

## 已学

<!-- ### 概念名 — 学完日期
- 我的一句话总结：
-->
"""


def transcript(path: Path, uses):
    with path.open("w") as fh:
        for name, inp in uses:
            fh.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": name, "input": inp}]}}) + "\n")


class BacklogTest(unittest.TestCase):
    def test_parse_skips_comment_templates(self):
        p = learning.parse(BACKLOG)
        self.assertEqual([i["concept"] for i in p["todo"]], ["SIFT + RANSAC", "pre-mortem"])
        self.assertEqual(p["todo"][0]["source"], "demo 项目 开关 H")
        self.assertEqual(p["done"], [])

    def test_mark_done_moves_item_with_users_words(self):
        new = learning.mark_done(BACKLOG, 1, "几何一致的匹配才算数", dt.date(2026, 11, 10))
        p = learning.parse(new)
        self.assertEqual([i["concept"] for i in p["todo"]], ["pre-mortem"])
        self.assertEqual(p["done"], [{"concept": "SIFT + RANSAC", "date": "2026-11-10",
                                      "summary": "几何一致的匹配才算数"}])
        self.assertIn("数内点", new.split("## 已学")[1])        # original hook kept under 已学
        self.assertIn("<!-- 格式：", new)                       # templates untouched

    def test_mark_done_refuses_empty_summary_and_bad_index(self):
        with self.assertRaises(ValueError):
            learning.mark_done(BACKLOG, 1, "  ", dt.date(2026, 11, 10))
        with self.assertRaises(ValueError):
            learning.mark_done(BACKLOG, 3, "x", dt.date(2026, 11, 10))


class StopHookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.backlog = self.home / "_learning" / "backlog.md"
        self.backlog.parent.mkdir()
        self.backlog.write_text(BACKLOG)
        (self.home / "user.toml").write_text(f'[learning]\nbacklog = "{self.backlog}"\nmin_edits = 3\n')
        self.env = mock_env = {"GEMBA_HOME": str(self.home)}
        self._old = {k: os.environ.get(k) for k in mock_env}
        os.environ.update(mock_env)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_hook(self, uses, sid="s1", active=False):
        tp = self.home / f"{sid}.jsonl"
        transcript(tp, uses)
        return learning.stop_hook({"session_id": sid, "transcript_path": str(tp), "stop_hook_active": active})

    def test_nudges_once_after_real_work(self):
        uses = [("Edit", {"file_path": "/x/a.py"})] * 3
        out = self.run_hook(uses)
        self.assertEqual(out["decision"], "block")
        self.assertIn(str(self.backlog), out["reason"])
        self.assertIsNone(self.run_hook(uses))                   # same session, no new work: quiet
        more = uses + [("Edit", {"file_path": "/x/b.py"})] * 5
        self.assertIsNone(self.run_hook(more))                   # 5 more < 2 x 3 needed after a nudge
        self.assertIsNotNone(self.run_hook(more + [("Edit", {"file_path": "/x/c.py"})]))  # 6 more: again

    def test_logging_resets_the_count(self):
        uses = [("Edit", {"file_path": "/x/a.py"})] * 3 + [("Edit", {"file_path": str(self.backlog)})]
        self.assertIsNone(self.run_hook(uses, sid="r"))
        self.assertIsNotNone(self.run_hook(uses + [("Edit", {"file_path": "/x/b.py"})] * 3, sid="r"))

    def test_commit_counts_as_real_work(self):
        self.assertIsNotNone(self.run_hook([("Bash", {"command": 'cd x && git commit -m "[go] y"'})], sid="c"))

    def test_quiet_cases(self):
        self.assertIsNone(self.run_hook([("Edit", {"file_path": "/x/a.py"})], sid="small"))
        self.assertIsNone(self.run_hook([("Edit", {"file_path": "/x/a.py"})] * 3 +
                                        [("Edit", {"file_path": str(self.backlog)})], sid="logged"))
        self.assertIsNone(self.run_hook([("Skill", {"skill": "gemba:learn"})] + [("Write", {"file_path": "/x"})] * 5,
                                        sid="learning"))
        self.assertIsNone(self.run_hook([("Edit", {"file_path": "/x"})] * 5, sid="loop", active=True))

    def test_no_config_is_silent_and_cli_fails_open(self):
        (self.home / "user.toml").unlink()
        self.assertIsNone(self.run_hook([("Edit", {"file_path": "/x"})] * 5, sid="nocfg"))
        r = subprocess.run([sys.executable, str(SCRIPTS / "learning.py"), "stop-hook"], input="garbage",
                           capture_output=True, text=True, env={**os.environ})
        self.assertEqual((r.returncode, r.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
