"""Run: python3 -m unittest discover -s tests"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "gemba" / "scripts"))
import tasks  # noqa: E402

TODAY = dt.date(2026, 11, 16)  # Monday


class TasksTest(unittest.TestCase):
    def board(self):
        return tasks.parse(tasks.TEMPLATE)

    def test_roundtrip_keeps_fields_tags_notes(self):
        pre, b = self.board()
        tasks.add(b, "修报错", TODAY, "today", ["demo"], "fri", "群/产品", None)
        tasks.note(b, "1", "查了日志", TODAY)
        pre2, b2 = tasks.parse(tasks.render(pre, b))
        it = b2["today"][0]
        self.assertEqual((it["title"], it["tags"], it["due"], it["from"], it["id"]),
                         ("修报错", ["demo"], "2026-11-20", "群/产品", "1"))
        self.assertEqual(it["notes"], ["11-16 查了日志"])

    def test_dates(self):
        p = lambda s: tasks.parse_date(s, TODAY)
        self.assertEqual(p("+3"), dt.date(2026, 11, 19))
        self.assertEqual(p("mon"), TODAY)
        self.assertEqual(p("12-01"), dt.date(2026, 12, 1))

    def test_ship_then_check_due_then_done(self):
        _, b = self.board()
        tasks.add(b, "上线 X", TODAY, "week")
        tasks.ship(b, "1", "失败率<1%", "+2", TODAY)
        self.assertEqual(b["watch"][0]["notes"][0], "看：失败率<1%")
        self.assertEqual(tasks.due_view(b, TODAY)["watch_check_due"], [])
        self.assertEqual(len(tasks.due_view(b, TODAY + dt.timedelta(days=2))["watch_check_due"]), 1)
        tasks.done(b, "1", TODAY, "稳了")
        self.assertEqual(b["watch"], [])
        self.assertNotIn("check", b["done"][0])

    def test_stale_waiting_and_overdue(self):
        _, b = self.board()
        tasks.add(b, "等权限", TODAY, "waiting", who="DBA")
        tasks.add(b, "写周报", TODAY, "todo", due="today")
        v = tasks.due_view(b, TODAY + dt.timedelta(days=3))
        self.assertEqual(len(v["stale_waiting"]), 1)
        self.assertEqual(len(v["overdue"]), 1)

    def test_session_line_silent_when_nothing_due(self):
        _, b = self.board()
        tasks.add(b, "以后再说", TODAY)
        self.assertIsNone(tasks.session_line(b, TODAY))

    def test_handwritten_file_and_unknown_heading_kept(self):
        text = "# 我的任务\n备注\n\n## 今天\n- [ ] 手写的 #a\n\n## 杂项\n随便\n"
        pre, b = tasks.parse(text)
        self.assertEqual(b["today"][0]["title"], "手写的")
        self.assertIn("## 杂项", pre)
        tasks.add(b, "新的", TODAY)  # handwritten item has no id; next id still works
        self.assertEqual(b["todo"][0]["id"], "1")

    def test_move_rejects_watch(self):
        _, b = self.board()
        tasks.add(b, "x", TODAY)
        with self.assertRaises(ValueError):
            tasks.move(b, "1", "watch", TODAY)


if __name__ == "__main__":
    unittest.main()
