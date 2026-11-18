"""The learning backlog: list items and move one to 已学 in the user's own words (used by gemba:learn).

Config: $GEMBA_HOME/user.toml
    [learning]
    backlog = "/abs/path/backlog.md"     # required; without it every command is a silent no-op

  learning.py list                 JSON: {"path", "todo": [{n, date, concept, source, body}], "done": [...]}
  learning.py done N SUMMARY       move todo item N to 已学 with today's date and the user's own SUMMARY

Backlog format (markdown): "## 待学" and "## 已学" sections; each item starts with "### ".
  todo:  ### [YYYY-MM-DD] 概念 — 来自 任务
  done:  ### 概念 — YYYY-MM-DD   then  - 我的一句话总结：...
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

TODO_H, DONE_H = "## 待学", "## 已学"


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
    return {"backlog": Path(cfg["backlog"]).expanduser()}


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


# ---------------------------------------------------------------- cli

def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "stop-hook":  # removed in 0.12.0; sessions started before the update still call it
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
    print("usage: learning.py list | done N SUMMARY", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
