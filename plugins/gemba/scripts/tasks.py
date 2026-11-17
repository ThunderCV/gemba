"""Personal task board: what's on today / this week / in the backlog / waiting on others / shipped-and-watching.

File: [tasks] file in $GEMBA_HOME/user.toml, default $GEMBA_HOME/tasks.md (local only, never pushed).

  tasks.py brief                         human summary: today, overdue, watch items due for a check, stale waits
  tasks.py list                          JSON of every section
  tasks.py add TITLE [--to S] [--tag T] [--due D] [--from SRC] [--who W]
  tasks.py move ID S                     S: today | week | todo | waiting
  tasks.py ship ID --watch TEXT --check D     done but watch it live: -> 观察中 with a next check date
  tasks.py note ID TEXT [--check D]      log an observation on any item (watch items: bump the next check)
  tasks.py done ID [--note TEXT]         -> 已完成 (from anywhere, incl. closing a watch item)
  tasks.py session-hook                  one line for SessionStart when something is due; silent otherwise
  tasks.py ts DATE                       Lark backend: DATE -> epoch ms at local midnight (for date fields)
  tasks.py lark-brief FILE               Lark backend: brief from a saved bitable record-search JSON

Dates: YYYY-MM-DD, MM-DD (this year), today, tomorrow, +N (days), mon..sun (next such day, today counts).
Line format:  - [ ] title #tag due:2026-11-20 from:群/产品 who:某人 since:2026-11-14 id:7
  watch:     - [~] title ... shipped:2026-11-14 check:2026-11-18 id:7   with sub-bullet "  - 看：<criterion>"
  sub-bullets (indented "  - ") are notes; free text there is kept as is.
Stdlib only, Python >= 3.11.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tomllib
from pathlib import Path

SECTIONS = [("today", "今天"), ("week", "本周"), ("todo", "待办"), ("waiting", "等别人"),
            ("watch", "观察中"), ("done", "已完成")]
NAME = dict(SECTIONS)
KEY = {v: k for k, v in SECTIONS}
BOX = {"watch": "~", "done": "x"}
FIELDS = ("due", "from", "who", "since", "shipped", "check", "closed", "id")
STALE_WAIT_DAYS = 3
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TEMPLATE = "# 任务\n\n" + "".join(f"## {v}\n\n" for _, v in SECTIONS)


def gemba_home() -> Path:
    return Path(os.environ.get("GEMBA_HOME") or Path.home() / "Desktop" / "PROJECTS" / "gemba-work")


def tasks_path() -> Path:
    p = gemba_home() / "user.toml"
    if p.is_file():
        with p.open("rb") as fh:
            f = tomllib.load(fh).get("tasks", {}).get("file")
        if f:
            return Path(f).expanduser()
    return gemba_home() / "tasks.md"


def parse_date(s: str, today: dt.date) -> dt.date:
    s = s.strip().lower()
    if s == "today":
        return today
    if s == "tomorrow":
        return today + dt.timedelta(days=1)
    if re.fullmatch(r"\+\d+", s):
        return today + dt.timedelta(days=int(s[1:]))
    if s[:3] in WEEKDAYS:
        return today + dt.timedelta(days=(WEEKDAYS.index(s[:3]) - today.weekday()) % 7)
    if re.fullmatch(r"\d{1,2}-\d{1,2}", s):
        m, d = map(int, s.split("-"))
        return dt.date(today.year, m, d)
    return dt.date.fromisoformat(s)


# ---------------------------------------------------------------- parse / render

ITEM = re.compile(r"^- \[(?P<box>[ x~])\] (?P<rest>.*)$")
FIELD = re.compile(r"(?<!\S)(?P<k>" + "|".join(FIELDS) + r"):(?P<v>\S+)")
TAG = re.compile(r"(?<!\S)#(?P<t>[^\s#]+)")


def parse_item(line: str, notes: list[str]) -> dict:
    m = ITEM.match(line)
    rest = m["rest"]
    fields = {f["k"]: f["v"] for f in FIELD.finditer(rest)}
    tags = [t["t"] for t in TAG.finditer(rest)]
    title = TAG.sub("", FIELD.sub("", rest))
    return {"title": " ".join(title.split()), "tags": tags, **fields, "notes": notes}


def render_item(it: dict, section: str) -> str:
    parts = [f"- [{BOX.get(section, ' ')}] {it['title']}"]
    parts += [f"#{t}" for t in it.get("tags", [])]
    parts += [f"{k}:{it[k]}" for k in FIELDS if it.get(k)]
    return "\n".join([" ".join(parts)] + [f"  - {n}" for n in it.get("notes", [])])


def parse(text: str) -> tuple[str, dict[str, list[dict]]]:
    """-> (preamble, {section_key: [item]}). Unknown headings and stray lines are kept in the preamble."""
    board = {k: [] for k, _ in SECTIONS}
    preamble, cur, item_line, notes = [], None, None, []

    def flush():
        nonlocal item_line, notes
        if item_line is not None:
            board[cur].append(parse_item(item_line, notes))
        item_line, notes = None, []

    for line in text.splitlines():
        h = re.match(r"^## (.+?)\s*$", line)
        if h:
            flush()
            cur = KEY.get(h[1])
            if cur is None:
                preamble.append(line)
            continue
        if cur and ITEM.match(line):
            flush()
            item_line = line
        elif cur and item_line is not None and re.match(r"^\s+- ", line):
            notes.append(re.sub(r"^\s+- ", "", line))
        elif cur is None:
            preamble.append(line)
        # blank lines inside known sections are dropped (re-rendered)
    flush()
    pre = "\n".join(preamble).rstrip() or "# 任务"
    return pre, board


def render(pre: str, board: dict[str, list[dict]]) -> str:
    out = [pre, ""]
    for k, v in SECTIONS:
        out.append(f"## {v}")
        out += [render_item(it, k) for it in board[k]]
        out.append("")
    return "\n".join(out)


def next_id(board) -> int:
    ids = [int(it["id"]) for items in board.values() for it in items if str(it.get("id", "")).isdigit()]
    return max(ids, default=0) + 1


def find(board, iid: str) -> tuple[str, int]:
    for k, items in board.items():
        for i, it in enumerate(items):
            if it.get("id") == str(iid):
                return k, i
    raise KeyError(f"no item with id:{iid}")


def take(board, iid: str) -> tuple[str, dict]:
    k, i = find(board, iid)
    return k, board[k].pop(i)


# ---------------------------------------------------------------- operations

def add(board, title, today, to="todo", tag=None, due=None, src=None, who=None) -> dict:
    it = {"title": title, "tags": [t.lstrip("#") for t in (tag or [])], "notes": []}
    if due:
        it["due"] = parse_date(due, today).isoformat()
    if src:
        it["from"] = src.replace(" ", "_")
    if who:
        it["who"] = who.replace(" ", "_")
    if to == "waiting":
        it["since"] = today.isoformat()
    it["id"] = str(next_id(board))
    board[to].append(it)
    return it


def move(board, iid, to, today) -> dict:
    if to not in ("today", "week", "todo", "waiting"):
        raise ValueError("move only to today | week | todo | waiting (use ship / done for the rest)")
    _, it = take(board, iid)
    if to == "waiting" and not it.get("since"):
        it["since"] = today.isoformat()
    if to != "waiting":
        it.pop("since", None)
    board[to].append(it)
    return it


def ship(board, iid, watch, check, today) -> dict:
    _, it = take(board, iid)
    it["shipped"] = today.isoformat()
    it["check"] = parse_date(check, today).isoformat()
    it.pop("since", None)
    it["notes"] = [f"看：{watch}"] + it["notes"]
    board["watch"].append(it)
    return it


def note(board, iid, text, today, check=None) -> dict:
    k, i = find(board, iid)
    it = board[k][i]
    it["notes"].append(f"{today.strftime('%m-%d')} {text}")
    if check:
        it["check"] = parse_date(check, today).isoformat()
    return it


def done(board, iid, today, text=None) -> dict:
    _, it = take(board, iid)
    if text:
        it["notes"].append(f"{today.strftime('%m-%d')} {text}")
    it.pop("check", None)
    it["closed"] = today.isoformat()
    board["done"].insert(0, it)
    return it


def _d(s):
    try:
        return dt.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def due_view(board, today) -> dict:
    open_items = [(k, it) for k in ("today", "week", "todo", "waiting") for it in board[k]]
    overdue = [it for k, it in open_items if _d(it.get("due")) and _d(it["due"]) < today]
    due_today = [it for k, it in open_items if k != "today" and _d(it.get("due")) == today]
    week_end = today + dt.timedelta(days=6 - today.weekday())
    due_week = [it for k, it in open_items if k not in ("today", "week")
                and _d(it.get("due")) and today < _d(it["due"]) <= week_end]
    checks = [it for it in board["watch"] if not _d(it.get("check")) or _d(it["check"]) <= today]
    stale = [it for it in board["waiting"]
             if _d(it.get("since")) and (today - _d(it["since"])).days >= STALE_WAIT_DAYS]
    return {"overdue": overdue, "due_today_elsewhere": due_today, "due_this_week_elsewhere": due_week,
            "watch_check_due": checks, "stale_waiting": stale}


def fmt(it) -> str:
    bits = [f"[{it['id']}] {it['title']}"] + [f"#{t}" for t in it["tags"]]
    for k, label in (("due", "截止"), ("who", "等"), ("since", "自"), ("check", "复查")):
        if it.get(k):
            bits.append(f"{label} {it[k][5:] if len(it[k]) == 10 else it[k]}")
    return " ".join(bits)


def brief(board, today) -> str:
    v = due_view(board, today)
    out = [f"📅 {today.isoformat()} 周{'一二三四五六日'[today.weekday()]}"]

    def block(title, items, extra=None):
        out.append(f"\n{title}（{len(items)}）")
        for it in items:
            out.append("  - " + fmt(it) + (f" — {extra(it)}" if extra else ""))
        if not items:
            out.append("  （无）")

    block("今天", board["today"])
    if v["overdue"]:
        block("⚠️ 已逾期", v["overdue"])
    if v["due_today_elsewhere"]:
        block("⚠️ 今天截止但不在「今天」里", v["due_today_elsewhere"])
    block("观察中·该复查了", v["watch_check_due"],
          lambda it: next((n for n in it["notes"] if n.startswith("看：")), "没写观察标准"))
    if v["stale_waiting"]:
        block(f"等别人超过 {STALE_WAIT_DAYS} 天（该催了）", v["stale_waiting"])
    block("本周", board["week"])
    if v["due_this_week_elsewhere"]:
        block("本周截止但还在待办/等别人", v["due_this_week_elsewhere"])
    out.append(f"\n其余：待办 {len(board['todo'])} · 等别人 {len(board['waiting'])} · "
               f"观察中 {len(board['watch'])} · 已完成 {len(board['done'])}")
    return "\n".join(out)


def session_line(board, today) -> str | None:
    v = due_view(board, today)
    parts = []
    if board["today"]:
        parts.append(f"今天 {len(board['today'])} 件")
    if v["overdue"]:
        parts.append(f"逾期 {len(v['overdue'])} 件")
    if v["watch_check_due"]:
        parts.append(f"{len(v['watch_check_due'])} 个上线项该复查")
    if v["stale_waiting"]:
        parts.append(f"{len(v['stale_waiting'])} 件等别人超过 {STALE_WAIT_DAYS} 天")
    if not parts:
        return None
    return "gemba 任务板：" + "，".join(parts) + "。用户问今天/本周要做什么时，用 /gemba:plan。"


# ---------------------------------------------------------------- Lark (bitable) backend

LARK_FIELDS = {"截止": "due", "来源": "from", "等谁": "who", "开始等待": "since", "上线日期": "shipped",
               "下次复查": "check", "完成日期": "closed"}


def lark_config() -> dict | None:
    p = gemba_home() / "user.toml"
    if not p.is_file():
        return None
    with p.open("rb") as fh:
        t = tomllib.load(fh).get("tasks", {})
    return t if t.get("backend") == "lark" else None


def to_ms(d: dt.date) -> int:
    return int(dt.datetime.combine(d, dt.time()).astimezone().timestamp() * 1000)


def _text(v) -> str:
    if isinstance(v, list):
        return "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in v)
    return "" if v is None else str(v)


def from_lark(items: list[dict]) -> dict[str, list[dict]]:
    """Bitable record-search items -> board. Unknown 区域 goes to 待办."""
    board = {k: [] for k, _ in SECTIONS}
    for rec in items:
        f = rec.get("fields", {})
        it = {"title": _text(f.get("标题")), "tags": list(f.get("项目") or []), "notes": [],
              "id": _text(f.get("编号")) or rec.get("record_id"), "record_id": rec.get("record_id")}
        for zh, k in LARK_FIELDS.items():
            v = f.get(zh)
            if isinstance(v, (int, float)):
                it[k] = dt.datetime.fromtimestamp(v / 1000).date().isoformat()
            elif v:
                it[k] = _text(v)
        if f.get("结案标准"):
            it["notes"].append("看：" + _text(f["结案标准"]))
        if f.get("记录"):
            it["notes"] += [ln for ln in _text(f["记录"]).splitlines() if ln.strip()]
        board[KEY.get(_text(f.get("区域")), "todo")].append(it)
    return board


# ---------------------------------------------------------------- CLI

def _opt(argv, name, multi=False):
    vals, rest, i = [], [], 0
    while i < len(argv):
        if argv[i] == name and i + 1 < len(argv):
            vals.append(argv[i + 1])
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    argv[:] = rest
    return vals if multi else (vals[-1] if vals else None)


def main(argv: list[str]) -> int:
    today = dt.date.fromisoformat(os.environ["GEMBA_TODAY"]) if os.environ.get("GEMBA_TODAY") else dt.date.today()
    path = tasks_path()
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "session-hook":
        try:
            if path.is_file() and not lark_config():
                line = session_line(parse(path.read_text())[1], today)
                if line:
                    print(line)
        except Exception as e:  # fail open
            print(f"gemba tasks: {e}", file=sys.stderr)
        return 0
    if cmd == "ts":
        print(to_ms(parse_date(argv[2], today)))
        return 0
    if cmd == "lark-brief":
        data = json.loads(Path(argv[2]).read_text())
        data = data.get("data", data)
        print(brief(from_lark(data.get("items", [])), today))
        return 0
    if lark_config():
        print("gemba tasks: backend is lark — use the Lark bitable tools (see /gemba:plan)", file=sys.stderr)
        return 3
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TEMPLATE)
    pre, board = parse(path.read_text())
    args = argv[2:]
    try:
        if cmd == "brief":
            print(brief(board, today))
            return 0
        if cmd == "list":
            print(json.dumps({"path": str(path), "today": today.isoformat(), **board,
                              "due": due_view(board, today)}, ensure_ascii=False, indent=1))
            return 0
        if cmd == "add":
            to = _opt(args, "--to") or "todo"
            if to not in NAME or to in ("watch", "done"):
                raise ValueError("--to must be today | week | todo | waiting")
            tags, due, src, who = _opt(args, "--tag", True), _opt(args, "--due"), _opt(args, "--from"), _opt(args, "--who")
            if len(args) != 1 or not args[0].strip():
                raise ValueError("add needs exactly one TITLE (quote it)")
            it = add(board, args[0].strip(), today, to, tags, due, src, who)
            msg = f"added [{it['id']}] to {NAME[to]}"
        elif cmd == "move":
            it = move(board, args[0], args[1], today)
            msg = f"moved [{it['id']}] to {NAME[args[1]]}"
        elif cmd == "ship":
            watch, check = _opt(args, "--watch"), _opt(args, "--check")
            if not watch or not check:
                raise ValueError("ship needs --watch TEXT and --check DATE")
            it = ship(board, args[0], watch, check, today)
            msg = f"[{it['id']}] -> 观察中, next check {it['check']}"
        elif cmd == "note":
            check = _opt(args, "--check")
            it = note(board, args[0], args[1], today, check)
            msg = f"noted on [{it['id']}]" + (f", next check {it['check']}" if check else "")
        elif cmd == "done":
            text = _opt(args, "--note")
            it = done(board, args[0], today, text)
            msg = f"[{it['id']}] -> 已完成"
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (KeyError, ValueError, IndexError) as e:
        print(f"gemba tasks: {e}", file=sys.stderr)
        return 1
    path.write_text(render(pre, board))
    print(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
