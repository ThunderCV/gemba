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


if __name__ == "__main__":
    unittest.main()
