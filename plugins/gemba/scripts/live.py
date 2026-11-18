"""Live-effect check: is a shipped change actually working in production, link by link?

A chain card (TOML) lists the links from "deployed" to "business result". Each link has a read-only
check command that prints ONE JSON line as its last line of output:
    {"value": <number or null>, "note": "<short evidence>"}
Bounds on the link (min / max) turn the value into a verdict; a link without bounds is "manual"
(a human or the model judges the note).

  live.py check CARD                validate the card, print problems (exit 1 when any)
  live.py preflight CARD            run [live].preflight commands (credentials, network); stop on first failure
  live.py run CARD [--only ID,..]   run every link's check, append to <card>.log.tsv, print a JSON report
  live.py status CARD               last verdict per link, first broken link, consecutive all-pass days,
                                    whether the close criterion (close_days) is met
  live.py session-hook              one line for SessionStart over $GEMBA_HOME/work/*/live/*.toml: cards not yet
                                    run today (weekdays), a link that newly broke, cards ready to close; silent otherwise

Card (TOML), commands run with the card's directory as cwd:
    [live]
    title = "..."
    shipped = "2026-11-13"
    close_days = 14                  # all gate+metric links pass this many consecutive days -> closable
    preflight = ["python3 checks/ping.py"]
    closed = "2026-12-01"            # set when closed; the session hook then ignores the card
    [[links]]
    id = "deploy"                    # unique, short
    name = "服务新版本部署到 prod"
    owner = "ops"
    kind = "gate"                    # gate: must hold once and stay | metric: watched daily | result: business outcome
    expect = "100% trace 报 2.9.x"
    cmd = "python3 checks/deploy.py"
    min = 0.999                      # optional
    max = 1.0                        # optional
    timeout = 300                    # optional seconds, default 300

Verdicts: pass | fail | manual (no bounds) | error (command failed / no JSON / timeout) | null (value null).
Stdlib only, Python >= 3.11.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

KINDS = ("gate", "metric", "result")
LOG_HEADER = "ts\tday\tlink\tvalue\tverdict\tnote\n"


def load(card: Path) -> dict:
    with card.open("rb") as fh:
        return tomllib.load(fh)


def problems(c: dict) -> list[str]:
    out = []
    live = c.get("live")
    if not isinstance(live, dict) or not live.get("title"):
        out.append("[live] title missing")
    links = c.get("links") or []
    if not links:
        out.append("no [[links]]")
    seen = set()
    for i, l in enumerate(links):
        tag = f"links[{i}]"
        for f in ("id", "name", "owner", "expect", "cmd"):
            if not l.get(f):
                out.append(f"{tag}: {f} missing")
        if l.get("id") in seen:
            out.append(f"{tag}: duplicate id {l.get('id')}")
        seen.add(l.get("id"))
        if l.get("kind", "metric") not in KINDS:
            out.append(f"{tag}: kind must be one of {KINDS}")
        for b in ("min", "max"):
            if b in l and not isinstance(l[b], (int, float)):
                out.append(f"{tag}: {b} must be a number")
    return out


def parse_output(text: str) -> dict | None:
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                return None
            return d if isinstance(d, dict) and "value" in d else None
    return None


def verdict(link: dict, value) -> str:
    if value is None:
        return "null"
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "manual"
    lo, hi = link.get("min"), link.get("max")
    if lo is None and hi is None:
        return "manual"
    if lo is not None and value < lo:
        return "fail"
    if hi is not None and value > hi:
        return "fail"
    return "pass"


def run_cmd(cmd: str, cwd: Path, timeout: int) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + ("\n" + r.stderr if r.returncode else "")
    except subprocess.TimeoutExpired:
        return -1, f"timeout after {timeout}s"


def check_link(link: dict, cwd: Path) -> dict:
    code, out = run_cmd(link["cmd"], cwd, int(link.get("timeout", 300)))
    d = parse_output(out) if code == 0 else None
    if d is None:
        tail = out.strip().splitlines()[-1:] or [""]
        return {"value": None, "verdict": "error", "note": f"exit {code}: {tail[0][:200]}"}
    return {"value": d.get("value"), "verdict": verdict(link, d.get("value")), "note": str(d.get("note", ""))[:300]}


def clean(s) -> str:
    return str(s).replace("\t", " ").replace("\n", " ")


def log_path(card: Path) -> Path:
    return card.with_suffix(".log.tsv")


def append_log(card: Path, rows: list[tuple]) -> None:
    p = log_path(card)
    new = not p.exists()
    with p.open("a", encoding="utf-8") as fh:
        if new:
            fh.write(LOG_HEADER)
        for r in rows:
            fh.write("\t".join(clean(x) for x in r) + "\n")


def read_log(card: Path) -> list[dict]:
    p = log_path(card)
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    keys = lines[0].split("\t")
    return [dict(zip(keys, ln.split("\t"))) for ln in lines[1:] if ln.strip()]


def first_broken(links: list[dict], last: dict) -> dict | None:
    """Most upstream link (card order) whose latest verdict is fail / error / null."""
    for l in links:
        v = last.get(l["id"], {}).get("verdict")
        if v in ("fail", "error", "null"):
            return {"id": l["id"], "name": l["name"], "owner": l["owner"], "verdict": v,
                    "note": last[l["id"]].get("note", "")}
    return None


def status(c: dict, log: list[dict]) -> dict:
    links = c.get("links") or []
    last: dict = {}
    by_day: dict[str, dict[str, str]] = {}
    for r in log:
        last[r["link"]] = r
        by_day.setdefault(r["day"], {})[r["link"]] = r["verdict"]
    bounded = [l["id"] for l in links if l.get("min") is not None or l.get("max") is not None]
    streak = 0
    for day in sorted(by_day, reverse=True):
        v = by_day[day]
        if bounded and all(v.get(i) == "pass" for i in bounded):
            streak += 1
        else:
            break
    close_days = int(c.get("live", {}).get("close_days", 14))
    manual = [l["id"] for l in links if l["id"] in last and last[l["id"]]["verdict"] == "manual"]
    never = [l["id"] for l in links if l["id"] not in last]
    return {
        "title": c.get("live", {}).get("title"),
        "last": {i: {k: r[k] for k in ("day", "value", "verdict", "note")} for i, r in last.items()},
        "first_broken": first_broken(links, last),
        "manual_to_judge": manual,
        "never_checked": never,
        "all_pass_days": streak,
        "close_days": close_days,
        "closable": bool(bounded) and streak >= close_days and not never and not manual,
    }


def gemba_home() -> Path:
    return Path(os.environ.get("GEMBA_HOME") or Path.home() / "Desktop" / "PROJECTS" / "gemba-work")


def broken_on(c: dict, log: list[dict], day: str) -> str | None:
    last = {}
    for r in log:
        if r["day"] <= day:
            last[r["link"]] = r
    b = first_broken(c.get("links") or [], last)
    return b["id"] if b else None


def session_lines(home: Path, today: dt.date) -> list[str]:
    due, newly, closable = [], [], []
    for card in sorted(home.glob("work/*/live/*.toml")):
        try:
            c = load(card)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        if problems(c) or c["live"].get("closed"):
            continue
        log = read_log(card)
        title = c["live"]["title"]
        days = sorted({r["day"] for r in log})
        st = status(c, log)
        if st["closable"]:
            closable.append(title)
            continue
        if (not days or days[-1] < today.isoformat()) and today.weekday() < 5:
            due.append(title)
        if len(days) >= 2:
            now, before = broken_on(c, log, days[-1]), broken_on(c, log, days[-2])
            if now and now != before:
                b = st["first_broken"]
                newly.append(f"{title}：{b['name']}（{b['owner']}）")
    parts = []
    if newly:
        parts.append("新断点 " + "；".join(newly))
    if due:
        parts.append("今天还没巡检 " + "、".join(due))
    if closable:
        parts.append("可以结案 " + "、".join(closable))
    return ["gemba 上线核验：" + "。".join(parts) + "。用 gemba:live-check 处理。"] if parts else []


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["session-hook"]:
        try:
            for line in session_lines(gemba_home(), dt.date.today()):
                print(line)
        except Exception as e:  # never break session start
            print(f"gemba live: session hook error: {e}", file=sys.stderr)
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "preflight", "run", "status"])
    ap.add_argument("card")
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    card = Path(a.card).expanduser().resolve()
    c = load(card)
    probs = problems(c)
    if a.cmd == "check" or probs:
        print("\n".join(probs) if probs else "ok")
        return 1 if probs else 0
    cwd = card.parent
    if a.cmd == "preflight":
        for cmd in c["live"].get("preflight", []):
            code, out = run_cmd(cmd, cwd, 120)
            if code != 0:
                print(json.dumps({"ok": False, "cmd": cmd, "output": out.strip()[-500:]}, ensure_ascii=False))
                return 1
        print(json.dumps({"ok": True}))
        return 0
    if a.cmd == "run":
        only = {x for x in a.only.split(",") if x}
        now = dt.datetime.now()
        rows, results = [], {}
        for l in c["links"]:
            if only and l["id"] not in only:
                continue
            r = check_link(l, cwd)
            results[l["id"]] = r
            rows.append((now.isoformat(timespec="seconds"), now.date().isoformat(), l["id"],
                         "" if r["value"] is None else r["value"], r["verdict"], r["note"]))
        append_log(card, rows)
    print(json.dumps(status(c, read_log(card)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
