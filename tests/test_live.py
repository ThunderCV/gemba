"""Run: python3 -m unittest discover -s tests"""
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "gemba" / "scripts"))
import live  # noqa: E402

CARD = textwrap.dedent("""
    [live]
    title = "demo"
    close_days = 2
    preflight = ["true"]
    [[links]]
    id = "deploy"
    name = "deployed"
    owner = "ops"
    kind = "gate"
    expect = "100%"
    cmd = "echo '{\\"value\\": 1.0, \\"note\\": \\"all\\"}'"
    min = 0.999
    [[links]]
    id = "route"
    name = "downstream routing"
    owner = "partner team"
    expect = "auto, not manual"
    cmd = "echo noise; echo '{\\"value\\": 110, \\"note\\": \\"manual queue\\"}'"
    max = 5
    [[links]]
    id = "result"
    name = "business result"
    owner = "us"
    kind = "result"
    expect = "<= 3/day"
    cmd = "exit 3"
""")


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.card = Path(self.dir.name) / "demo.toml"
        self.card.write_text(CARD)

    def tearDown(self):
        self.dir.cleanup()

    def test_card_valid(self):
        self.assertEqual(live.problems(live.load(self.card)), [])

    def test_card_problems(self):
        c = {"live": {}, "links": [{"id": "a", "kind": "x", "min": "1"}, {"id": "a"}]}
        p = live.problems(c)
        self.assertTrue(any("title" in x for x in p))
        self.assertTrue(any("duplicate id a" in x for x in p))
        self.assertTrue(any("kind" in x for x in p))
        self.assertTrue(any("min must be a number" in x for x in p))

    def test_verdicts(self):
        self.assertEqual(live.verdict({"min": 1}, 0.5), "fail")
        self.assertEqual(live.verdict({"max": 5}, 3), "pass")
        self.assertEqual(live.verdict({}, 3), "manual")
        self.assertEqual(live.verdict({"min": 1}, None), "null")
        self.assertEqual(live.verdict({"min": 1}, True), "manual")

    def test_parse_output_takes_last_json_line(self):
        self.assertEqual(live.parse_output('x\n{"value": 2}\n')["value"], 2)
        self.assertIsNone(live.parse_output("no json"))
        self.assertIsNone(live.parse_output('{"note": "no value"}'))

    def test_run_finds_first_broken_link_upstream_first(self):
        live.main(["run", str(self.card)])
        s = live.status(live.load(self.card), live.read_log(self.card))
        self.assertEqual(s["last"]["deploy"]["verdict"], "pass")
        self.assertEqual(s["last"]["route"]["verdict"], "fail")
        self.assertEqual(s["last"]["result"]["verdict"], "error")
        self.assertEqual(s["first_broken"]["id"], "route")
        self.assertEqual(s["first_broken"]["owner"], "partner team")
        self.assertFalse(s["closable"])

    def test_closable_after_consecutive_pass_days(self):
        log = [
            {"day": d, "link": i, "value": "1", "verdict": "pass", "note": ""}
            for d in ("2026-11-16", "2026-11-17") for i in ("deploy", "route", "result")
        ]
        c = live.load(self.card)
        s = live.status(c, log)
        self.assertEqual(s["all_pass_days"], 2)
        self.assertTrue(s["closable"])
        log.append({"day": "2026-11-18", "link": "route", "value": "9", "verdict": "fail", "note": ""})
        self.assertEqual(live.status(c, log)["all_pass_days"], 0)

    def test_preflight_stops_on_failure(self):
        bad = self.card.read_text().replace('preflight = ["true"]', 'preflight = ["true", "echo token expired; exit 1"]')
        self.card.write_text(bad)
        self.assertEqual(live.main(["preflight", str(self.card)]), 1)

    def test_log_cells_stay_single_line(self):
        live.append_log(self.card, [("t", "d", "x", "", "error", "a\tb\nc")])
        rows = live.read_log(self.card)
        self.assertEqual(rows[0]["note"], "a b c")


    def home_with_card(self):
        home = Path(self.dir.name) / "home"
        d = home / "work" / "p" / "live"
        d.mkdir(parents=True)
        card = d / "demo.toml"
        card.write_text(CARD)
        return home, card

    def test_session_hook_due_on_weekday_silent_on_weekend(self):
        import datetime as dt
        home, _ = self.home_with_card()
        mon, sat = dt.date(2026, 11, 16), dt.date(2026, 11, 21)
        self.assertIn("今天还没巡检 demo", live.session_lines(home, mon)[0])
        self.assertEqual(live.session_lines(home, sat), [])

    def test_session_hook_new_break_and_closed_card(self):
        import datetime as dt
        home, card = self.home_with_card()
        ok = [("t", d, i, "1", "pass", "") for d in ("2026-11-16",) for i in ("deploy", "route", "result")]
        bad = [("t", "2026-11-17", "deploy", "1", "pass", ""), ("t", "2026-11-17", "route", "9", "fail", "q"),
               ("t", "2026-11-17", "result", "1", "pass", "")]
        live.append_log(card, ok + bad)
        line = live.session_lines(home, dt.date(2026, 11, 17))[0]
        self.assertIn("新断点 demo：downstream routing（partner team）", line)
        self.assertNotIn("还没巡检", line)
        card.write_text(CARD.replace('close_days = 2', 'close_days = 2\nclosed = "2026-11-17"'))
        self.assertEqual(live.session_lines(home, dt.date(2026, 11, 17)), [])


if __name__ == "__main__":
    unittest.main()
