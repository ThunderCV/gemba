"""Run: python3 -m unittest discover -s tests"""
import datetime as dt
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "gemba" / "scripts"))
import overnight as ov  # noqa: E402

CONTRACT = textwrap.dedent("""
    [run]
    goal = "raise valid score"
    done = "score >= baseline + 0.02 after >= 2 iterations"
    measure_cmd = "echo '{\\"value\\": 0.5}'"
    direction = "max"
    baseline = 0.40
    noise = 0.005
    min_iters = 2
    max_iters = 10
    stall = 2
    deadline = "2099-01-01T08:00"
    branch = "night/test"
""")
NOW = dt.datetime(2026, 11, 18, 23, 0)


class OvernightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["GEMBA_HOME"] = self.tmp.name
        self.d = Path(self.tmp.name) / "run"
        self.d.mkdir()
        (self.d / "contract.toml").write_text(CONTRACT)

    def tearDown(self):
        os.environ.pop("GEMBA_HOME", None)
        self.tmp.cleanup()

    def r(self):
        return ov.contract(self.d)

    def test_contract_checks(self):
        self.assertEqual(ov.problems(self.r()), [])
        bad = {"goal": "x", "direction": "up", "branch": "main", "deadline": "tomorrow", "baseline": None}
        p = ov.problems(bad)
        for frag in ("direction", "trunk", "deadline", "baseline", "measure_cmd", "noise"):
            self.assertTrue(any(frag in x for x in p), frag)

    def test_start_refuses_second_run(self):
        self.assertEqual(ov.main(["x", "start", str(self.d)]), 0)
        self.assertEqual(ov.main(["x", "start", str(self.d)]), 1)

    def test_log_counts_iterations_and_best(self):
        ov.append(self.d, "kept", "a", before="0.40", after="0.415", now=NOW)
        ov.append(self.d, "decision", "chose split by day", now=NOW)
        ov.append(self.d, "reverted", "b", before="0.415", after="0.41", now=NOW)
        ov.append(self.d, "ask", "which false-reject budget?", now=NOW)
        s = ov.summary(self.r(), ov.read_log(self.d), NOW)
        self.assertEqual((s["iterations"], s["kept"], s["non_kept_streak"]), (2, 1, 1))
        self.assertAlmostEqual(s["best"], 0.415)
        self.assertEqual(s["asks"], ["which false-reject budget?"])
        self.assertIsNone(s["exit"])

    def test_exit_conditions(self):
        r = self.r()
        for _ in range(2):
            ov.append(self.d, "reverted", "x", now=NOW)
        s = ov.summary(r, ov.read_log(self.d), NOW)
        self.assertTrue(s["pivot_now"])
        for _ in range(2):
            ov.append(self.d, "reverted", "x", now=NOW)
        self.assertEqual(ov.summary(r, ov.read_log(self.d), NOW)["exit"], "stalled")
        r["deadline"] = "2026-11-18T22:00"
        self.assertEqual(ov.summary(r, [], NOW)["exit"], "deadline")
        r["deadline"] = "2099-01-01T00:00"
        self.assertIsNone(ov.summary(r, [], NOW, done_ok=True)["exit"])  # min_iters not reached
        rows = [{"kind": "kept", "after": "0.43", "text": ""}] * 2
        self.assertEqual(ov.summary(r, rows, NOW, done_ok=True)["exit"], "done")

    def test_stop_hook_continues_then_releases(self):
        ov.main(["x", "start", str(self.d)])
        out = ov.stop_hook({"session_id": "s1"}, now=NOW)
        self.assertEqual(out["decision"], "block")
        self.assertIn("第 1 轮", out["reason"])
        self.assertIsNone(ov.stop_hook({"session_id": "other"}, now=NOW))  # bound to s1
        for _ in range(4):
            ov.append(self.d, "reverted", "x", now=NOW)
        out = ov.stop_hook({"session_id": "s1"}, now=NOW)
        self.assertIn("stalled", out["reason"])
        self.assertIsNone(ov.stop_hook({"session_id": "s1"}, now=NOW))  # finished: let it stop
        self.assertIn("晨报", ov.session_line())
        ov.main(["x", "ack"])
        self.assertIsNone(ov.session_line())

    def test_pre_tool_hook_denies_outward_actions_only_while_armed(self):
        push = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "git commit -m x && git push"}}
        self.assertIsNone(ov.pre_tool_hook(push))
        ov.main(["x", "start", str(self.d)])
        self.assertEqual(ov.pre_tool_hook(push)["hookSpecificOutput"]["permissionDecision"], "deny")
        ok = {"tool_name": "Bash", "tool_input": {"command": "git commit -m 'try lr 0.03' && pytest -q"}}
        self.assertIsNone(ov.pre_tool_hook(ok))
        self.assertIsNotNone(ov.pre_tool_hook({"tool_name": "mcp__plugin_aoe_aliyun__dw_call", "tool_input": {}}))
        self.assertIsNone(ov.pre_tool_hook({"tool_name": "mcp__plugin_aoe_mesh__cp_data_query", "tool_input": {}}))
        self.assertIsNone(ov.pre_tool_hook({"tool_name": "mcp__claude_ai_Slack__slack_read_channel", "tool_input": {}}))

    def test_log_cells_are_safe(self):
        ov.append(self.d, "info", "=cmd()\tx\ny", before="-0.5", now=NOW)
        row = ov.read_log(self.d)[0]
        self.assertEqual(row["text"], "'=cmd() x y")
        self.assertEqual(row["before"], "-0.5")


if __name__ == "__main__":
    unittest.main()
