"""The learning loop: read / update the user's learning backlog, and the Stop-hook nudge that keeps work
sessions from ending without logging what was worth learning.

Config: $GEMBA_HOME/user.toml
    [learning]
    backlog = "/abs/path/backlog.md"     # required; without it every command is a silent no-op
    min_edits = 3                         # a session with >= this many file edits (or any git commit) is "non-trivial"

  learning.py list                 JSON: {"path", "todo": [{n, date, concept, source, body}], "done": [...]}
  learning.py done N SUMMARY       move todo item N to 已学 with today's date and the user's own SUMMARY
  learning.py stop-hook            (stdin: Stop hook JSON) nudge once per session, see should_nudge()

Backlog format (markdown): "## 待学" and "## 已学" sections; each item starts with "### ".
  todo:  ### [YYYY-MM-DD] 概念 — 来自 任务
  done:  ### 概念 — YYYY-MM-DD   then  - 我的一句话总结：...
Stdlib only, Python >= 3.11. The hook fails open (never blocks on its own error).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tomllib
from pathlib import Path

TODO_H, DONE_H = "## 待学", "## 已学"
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def gemba_home() -> Path:
    return Path(os.environ.get("GEMBA_HOME") or Path.home() / "Desktop" / "PROJECTS" / "gemba-work")


def config() -> dict | None:
    p = gemba_home() / "user.toml"
    if not p.is_file():
        return None
    with p.open("rb") as fh:
        cfg = tomllib.load(fh).get("learning")
    if not isinstance(cfg, dict) or not cfg.get("backlog"):
        return None
    return {"backlog": Path(cfg["backlog"]).expanduser(), "min_edits": int(cfg.get("min_edits", 3))}


# ---------------------------------------------------------------- backlog parsing

def _sections(text: str) -> tuple[int, int]:
    t, d = text.find("\n" + TODO_H), text.find("\n" + DONE_H)
    if t < 0 or d < 0 or d < t:
        raise ValueError(f"backlog needs '{TODO_H}' followed by '{DONE_H}'")
    return t + 1, d + 1


def _items(block: str) -> list[tuple[int, int]]:
    """(start, end) offsets of '### ' items in block, skipping HTML comments."""
    masked = re.sub(r"<!--.*?-->", lambda m: " " * len(m.group(0)), block, flags=re.S)
    starts = [m.start() for m in re.finditer(r"(?m)^### ", masked)]
    return [(s, starts[i + 1] if i + 1 < len(starts) else len(block)) for i, s in enumerate(starts)]


TODO_TITLE = re.compile(r"^### \[(?P<date>[0-9-]+)\]\s*(?P<concept>.+?)(?:\s+—\s+(?:来自\s*)?(?P<source>.+))?$")
DONE_TITLE = re.compile(r"^### (?P<concept>.+?)\s+—\s+(?P<date>\d{4}-\d{2}-\d{2})\s*$")


def parse(text: str) -> dict:
    t, d = _sections(text)
    todo_block, done_block = text[t:d], text[d:]
    todo, done = [], []
    for n, (s, e) in enumerate(_items(todo_block), 1):
        raw = todo_block[s:e].rstrip()
        m = TODO_TITLE.match(raw.splitlines()[0])
        todo.append({"n": n, "date": m and m["date"], "concept": m["concept"] if m else raw.splitlines()[0][4:],
                     "source": m and m["source"], "body": "\n".join(raw.splitlines()[1:])})
    for s, e in _items(done_block):
        raw = done_block[s:e].rstrip()
        m = DONE_TITLE.match(raw.splitlines()[0])
        summ = re.search(r"我的一句话总结[：:]\s*(.*)", raw)
        done.append({"concept": m["concept"] if m else raw.splitlines()[0][4:], "date": m and m["date"],
                     "summary": summ.group(1).strip() if summ else ""})
    return {"todo": todo, "done": done}


def mark_done(text: str, n: int, summary: str, today: dt.date) -> str:
    summary = summary.strip()
    if not summary:
        raise ValueError("the summary must be the user's own sentence; it cannot be empty")
    t, d = _sections(text)
    todo_block = text[t:d]
    items = _items(todo_block)
    if not 1 <= n <= len(items):
        raise ValueError(f"no todo item {n} (there are {len(items)})")
    s, e = items[n - 1]
    raw = todo_block[s:e].rstrip()
    lines = raw.splitlines()
    m = TODO_TITLE.match(lines[0])
    concept = m["concept"] if m else lines[0][4:]
    src = f"（{m['date']} 记，来自 {m['source']}）" if m and m["source"] else ""
    entry = (f"### {concept} — {today.isoformat()}\n- 我的一句话总结：{summary}\n"
             f"- 原始钩子{src}：\n" + "\n".join("  " + x for x in lines[1:]) + "\n")
    new_todo = (todo_block[:s] + todo_block[e:]).rstrip() + "\n\n"
    done_block = text[d:].rstrip() + "\n\n" + entry
    return text[:t] + new_todo + done_block


# ---------------------------------------------------------------- stop hook

def _tool_uses(transcript: Path):
    with transcript.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("type") != "assistant":
                continue
            for c in (d.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    yield c.get("name", ""), c.get("input") or {}


def work_since_log(transcript: Path, backlog: Path, min_edits: int, after: int = 0) -> tuple[int, int]:
    """(work units since the later of: the last backlog touch, tool-use index `after`; tool uses seen).

    An edit counts 1, a git commit counts min_edits (one commit alone is enough). A session that ran a
    learning skill is not a work session: it returns (0, n)."""
    bl = str(backlog)
    units, n = 0, 0
    for name, inp in _tool_uses(transcript):
        n += 1
        blob = json.dumps(inp, ensure_ascii=False)
        if name == "Skill" and "learn" in str(inp.get("skill", "")):
            units, after = 0, 10 ** 9                      # learning session: never nudge
            continue
        if bl in blob or ("backlog.md" in blob and "_learning" in blob):
            units = 0                                      # logged (or deliberately looked at): restart count
            continue
        if n <= after:
            continue
        if name in EDIT_TOOLS:
            units += 1
        elif name == "Bash" and re.search(r"\bgit\b[^|;&]*\bcommit\b", str(inp.get("command", ""))):
            units += min_edits
    return units, n


def should_nudge(transcript: Path, backlog: Path, min_edits: int) -> bool:
    return work_since_log(transcript, backlog, min_edits)[0] >= min_edits


REASON = (
    "[gemba learn] 这次会话做了不小的改动，但还没往学习清单记东西。收尾前请回顾这次用到的方法：\n"
    "- 如果有 1–3 个用户当场认可、但可能没完全弄懂的概念（算法、统计方法、架构取舍、工具机制），按下面格式追加到 "
    "{backlog} 的「## 待学」末尾（在「## 已学」之前），然后用一句话告诉用户记了什么：\n"
    "  ### [{today}] 概念名 — 来自 <任务>\n  - 当时怎么用的：一句话\n  - 为什么这么做：一句话（只是钩子）\n"
    "  - 想深挖的层面：原理 / 替代方案 / 坑 / 怎么验证\n"
    "- 已经在清单里的不要重复；纯体力活（改名、搬文件、修 typo）不算。\n"
    "- 如果确实没有值得学的，只回一行「这次没有要记的学习点」，不要多解释。"
)


def stop_hook(data: dict) -> dict | None:
    cfg = config()
    if not cfg or data.get("stop_hook_active"):
        return None
    sid, tp = data.get("session_id"), data.get("transcript_path")
    if not sid or not tp or not Path(tp).is_file():
        return None
    # The marker holds the tool-use index of the last nudge. After a nudge (logged or "nothing to log"), the
    # next one needs twice the work again, counted from that point -- so a long session is reminded again
    # for its later work, but not after every turn.
    marker = gemba_home() / ".state" / "learn-nudged" / sid
    after = int(marker.read_text().strip() or 0) if marker.exists() else 0
    need = cfg["min_edits"] * (2 if marker.exists() else 1)
    units, n = work_since_log(Path(tp), cfg["backlog"], cfg["min_edits"], after)
    if units < need:
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(str(n))
    return {"decision": "block",
            "reason": REASON.format(backlog=cfg["backlog"], today=dt.date.today().isoformat())}


# ---------------------------------------------------------------- cli

def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "stop-hook":
        try:
            out = stop_hook(json.load(sys.stdin))
        except Exception as e:  # fail open
            print(f"gemba learning: internal error, not blocking: {e}", file=sys.stderr)
            return 0
        if out:
            print(json.dumps(out, ensure_ascii=False))
        return 0

    cfg = config()
    if not cfg:
        print(f"gemba: no [learning] backlog configured in {gemba_home() / 'user.toml'}", file=sys.stderr)
        return 3
    path = cfg["backlog"]
    text = path.read_text(encoding="utf-8")
    if cmd == "list":
        print(json.dumps({"path": str(path), **parse(text)}, ensure_ascii=False, indent=1))
        return 0
    if cmd == "done" and len(argv) >= 4:
        try:
            new = mark_done(text, int(argv[2]), " ".join(argv[3:]), dt.date.today())
        except ValueError as e:
            print(f"gemba: {e}", file=sys.stderr)
            return 2
        path.write_text(new, encoding="utf-8")
        print(f"moved item {argv[2]} to 已学 in {path}")
        return 0
    print("usage: learning.py list | done N SUMMARY | stop-hook", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
