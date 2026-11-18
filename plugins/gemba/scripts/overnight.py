"""Overnight run: keep an agent iterating on one contract while the user sleeps, log every decision, hand back a
morning report.

State: $GEMBA_HOME/.state/overnight.json (at most one active run). The run's files live in its own dir:
    contract.toml   what done means, how to measure, limits (written by the skill, confirmed by the user)
    decisions.tsv   append-only, one row per decision (see LOG_COLS)
    morning.md      the report, written at the end

  overnight.py check DIR                 validate DIR/contract.toml
  overnight.py start DIR                 arm the run (refuses an invalid contract or a second active run)
  overnight.py log DIR KIND TEXT [--before X] [--after Y] [--evidence E] [--why W]
                                         KIND: kept | reverted | info | decision | ask | blocked
  overnight.py state DIR                 JSON: iterations, kept, consecutive non-kept, best value, asks, whether
                                         an exit condition holds and which
  overnight.py finish DIR REASON         disarm; REASON: done | deadline | stalled | blocked | stopped
  overnight.py stop-hook                 (stdin Stop JSON) while armed and no exit holds: block with "next iteration"
  overnight.py pre-tool-hook             (stdin PreToolUse JSON) while armed: deny pushes, publishes, merges,
                                         production writes and outward messages
  overnight.py session-hook              one line when a finished run's morning report is waiting

contract.toml:
    [run]
    goal = "..."                      # one sentence
    done = "..."                      # checkable predicate, in words
    done_cmd = "python3 check.py"     # optional: exit 0 means done
    measure_cmd = "python3 m.py"      # prints {"value": number} as its last line; frozen for the night
    direction = "max"                 # max | min
    baseline = 0.412                  # measured before arming
    noise = 0.004                     # run-to-run spread of the measure; a change must beat it
    min_iters = 8                     # done only counts after this many iterations
    max_iters = 40
    stall = 4                         # this many non-kept in a row -> pivot; twice this -> stop
    deadline = "2026-11-19T08:00"
    regress_cmd = "pytest -q"         # optional gate that must stay green
    branch = "night/2026-11-18-x"     # work happens here (or a worktree), never on main/dev
    deny = ["extra regex", ...]       # optional, added to the built-in deny list
Stdlib only, Python >= 3.11. Hooks fail open on their own errors.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

LOG_COLS = ["ts", "iter", "kind", "text", "before", "after", "why", "evidence"]
KINDS = {"kept", "reverted", "info", "decision", "ask", "blocked"}
ITER_KINDS = {"kept", "reverted"}
REASONS = {"done", "deadline", "stalled", "blocked", "stopped"}
MAX_BLOCKS = 200  # hard cap on Stop-hook continuations per run, whatever the contract says

# Never during an unattended run: irreversible or outward-facing. Matched against Bash commands and tool names.
DENY_BASH = [
    r"\bgit\s+push\b", r"\bgh\s+pr\s+(create|merge|close|comment|review)\b", r"\bgh\s+(issue|release)\s+(create|comment|close|edit)\b",
    r"\bgh\s+api\b.*-X\s*(POST|PUT|PATCH|DELETE)", r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f)\b.*\b(main|dev)\b",
    r"\b(release|deploy|publish)\.sh\b", r"\bkubectl\s+(apply|delete|rollout)\b", r"\bdocker\s+push\b",
    r"\bcurl\b.*-X\s*(POST|PUT|PATCH|DELETE)", r"\bclaude\s+plugin\s+(update|install)\b",
]
DENY_TOOLS = [
    r"create_pull_request", r"merge_pull_request", r"push_files", r"create_or_update_file", r"delete_file",
    r"issue_write", r"add_issue_comment", r"pull_request_review_write",
    r"dw_call", r"oss_put_object", r"execute_hg_(dml|ddl)", r"call_hg_procedure", r"(insert|update|delete)_documents",
    r"upsert_journey", r"set_(auto_grant|reward_configs|sms_settings|excluded_tags)", r"decide_grants",
    r"Lark__.*(create|update|patch|delete|batch)", r"Slack__.*(send|post|create|update|schedule)", r"Gmail__.*(send|create|draft|modify)", r"kb_(create|update|delete|move)",
    r"onto_(upsert|delete|batch)", r"agent_set_", r"PushNotification",
]


def gemba_home() -> Path:
    return Path(os.environ.get("GEMBA_HOME") or Path.home() / "Desktop" / "PROJECTS" / "gemba-work")


def state_path() -> Path:
    return gemba_home() / ".state" / "overnight.json"


def read_state() -> dict | None:
    p = state_path()
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def write_state(s: dict | None) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if s is None:
        p.unlink(missing_ok=True)
    else:
        p.write_text(json.dumps(s, ensure_ascii=False, indent=1))


def contract(d: Path) -> dict:
    with (d / "contract.toml").open("rb") as fh:
        return tomllib.load(fh).get("run", {})


def problems(r: dict) -> list[str]:
    out = []
    for f in ("goal", "done", "measure_cmd", "deadline", "branch"):
        if not r.get(f):
            out.append(f"run.{f} missing")
    if r.get("direction") not in ("max", "min"):
        out.append("run.direction must be max or min")
    for f in ("baseline", "noise"):
        if not isinstance(r.get(f), (int, float)):
            out.append(f"run.{f} must be a number (measure it before arming)")
    if isinstance(r.get("noise"), (int, float)) and r["noise"] < 0:
        out.append("run.noise must be >= 0")
    try:
        dt.datetime.fromisoformat(str(r.get("deadline")))
    except ValueError:
        out.append("run.deadline must be ISO, e.g. 2026-11-19T08:00")
    if str(r.get("branch", "")) in ("main", "master", "dev"):
        out.append("run.branch must not be a trunk")
    for f in ("max_iters", "stall", "min_iters"):
        if f in r and (not isinstance(r[f], int) or r[f] < 0):
            out.append(f"run.{f} must be a non-negative integer")
    for pat in r.get("deny", []):
        try:
            re.compile(pat)
        except re.error:
            out.append(f"run.deny: bad regex {pat!r}")
    return out


# ---------------------------------------------------------------- decision log

def clean(x) -> str:
    s = str(x if x is not None else "").replace("\t", " ").replace("\n", " ")
    return "'" + s if s[:1] in ("=", "+", "-", "@") and not re.fullmatch(r"-?\d+(\.\d+)?", s) else s


def read_log(d: Path) -> list[dict]:
    p = d / "decisions.tsv"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    return [dict(zip(LOG_COLS, ln.split("\t"))) for ln in lines[1:] if ln.strip()]


def append(d: Path, kind: str, text: str, before="", after="", why="", evidence="", now=None) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    rows = read_log(d)
    it = sum(1 for r in rows if r["kind"] in ITER_KINDS) + (1 if kind in ITER_KINDS else 0)
    row = {"ts": (now or dt.datetime.now()).isoformat(timespec="seconds"), "iter": it, "kind": kind,
           "text": text, "before": before, "after": after, "why": why, "evidence": evidence}
    p = d / "decisions.tsv"
    new = not p.exists()
    with p.open("a", encoding="utf-8") as fh:
        if new:
            fh.write("\t".join(LOG_COLS) + "\n")
        fh.write("\t".join(clean(row[c]) for c in LOG_COLS) + "\n")
    return row


def num(x) -> float | None:
    try:
        return float(str(x).lstrip("'"))
    except ValueError:
        return None


def summary(r: dict, rows: list[dict], now: dt.datetime, done_ok: bool | None = None) -> dict:
    iters = [x for x in rows if x["kind"] in ITER_KINDS]
    kept = [x for x in iters if x["kind"] == "kept"]
    streak = 0
    for x in reversed(iters):
        if x["kind"] == "kept":
            break
        streak += 1
    sign = 1 if r.get("direction") == "max" else -1
    best = r.get("baseline")
    for x in kept:
        v = num(x["after"])
        if v is not None and (best is None or sign * (v - best) > 0):
            best = v
    stall, max_iters = r.get("stall", 4), r.get("max_iters", 40)
    exit_reason = None
    if done_ok and len(iters) >= r.get("min_iters", 0):
        exit_reason = "done"
    elif now >= dt.datetime.fromisoformat(str(r["deadline"])):
        exit_reason = "deadline"
    elif len(iters) >= max_iters:
        exit_reason = "deadline"
    elif stall and streak >= 2 * stall:
        exit_reason = "stalled"
    elif rows and rows[-1]["kind"] == "blocked":
        exit_reason = "blocked"
    return {"iterations": len(iters), "kept": len(kept), "non_kept_streak": streak,
            "pivot_now": bool(stall) and streak >= stall and streak < 2 * stall,
            "baseline": r.get("baseline"), "best": best,
            "gain": None if best is None or r.get("baseline") is None else round(sign * (best - r["baseline"]), 6),
            "asks": [x["text"] for x in rows if x["kind"] == "ask"], "exit": exit_reason}


def done_holds(r: dict, d: Path) -> bool | None:
    cmd = r.get("done_cmd")
    if not cmd:
        return None
    try:
        return subprocess.run(cmd, shell=True, cwd=d, capture_output=True, timeout=600).returncode == 0
    except subprocess.TimeoutExpired:
        return False


# ---------------------------------------------------------------- hooks

CONTINUE = (
    "[gemba overnight] 过夜任务还在跑（{goal}），不要停。这是第 {next} 轮，已保留 {kept} 轮，连续没进展 {streak} 轮。\n"
    "1. 读 {dir}/decisions.tsv 最后 10 行和 contract.toml。\n"
    "2. {pivot}提一个有具体机制的假设，只改一处。\n"
    "3. 用 measure_cmd 测（同口径、不改测量），跑 regress_cmd；超过 noise 且回归门是绿的才保留并 commit，否则完整撤回。\n"
    "4. 不管结果都记一行：overnight.py log {dir} kept|reverted \"做了什么\" --before X --after Y --why \"依据\" --evidence \"commit/文件\"。\n"
    "5. 能用数据定的事自己定，记 decision；要人权衡的写 ask 后继续做不依赖它的部分；不可撤回或对外的事一律不做。\n"
    "6. 完成标准成立、或确实卡死，跑 overnight.py finish {dir} <done|stalled|blocked>，然后按 gemba:overnight 第 4 步写晨报。"
)


def stop_hook(data: dict, now: dt.datetime | None = None) -> dict | None:
    s = read_state()
    if not s or s.get("finished") or data.get("stop_hook_active") and s.get("blocks", 0) >= MAX_BLOCKS:
        return None
    sid = data.get("session_id")
    if s.get("session") and sid and s["session"] != sid:
        return None
    d = Path(s["dir"])
    r = contract(d)
    now = now or dt.datetime.now()
    summ = summary(r, read_log(d), now, done_holds(r, d))
    s["session"] = s.get("session") or sid
    if summ["exit"] or s.get("blocks", 0) >= MAX_BLOCKS:
        reason = summ["exit"] or "deadline"
        s.update(finished=now.isoformat(timespec="seconds"), reason=reason)
        write_state(s)
        return {"decision": "block", "reason": (
            f"[gemba overnight] 退出条件成立：{reason}，循环已解除。跑 overnight.py finish {d} {reason} 记一行，"
            f"然后按 gemba:overnight 第 4 步写 {d}/morning.md：独立复核保留的改动，结论、决策表、等你拍板的事。写完就停。")}
    s["blocks"] = s.get("blocks", 0) + 1
    write_state(s)
    pivot = "连续没进展已到 stall，换一个方向（换假设类别、合并接近成功的、或者先验证这些失败共同依赖的前提），" if summ["pivot_now"] else ""
    return {"decision": "block", "reason": CONTINUE.format(
        goal=r.get("goal"), next=summ["iterations"] + 1, kept=summ["kept"], streak=summ["non_kept_streak"],
        dir=d, pivot=pivot)}


def denied(data: dict, extra: list[str]) -> str | None:
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    if tool == "Bash":
        cmd = str(inp.get("command", ""))
        for pat in DENY_BASH + extra:
            if re.search(pat, cmd):
                return f"过夜运行中不做不可撤回或对外的操作（命中 {pat}）。记一行 ask 留给早上，继续做别的。"
        return None
    for pat in DENY_TOOLS:
        if re.search(pat, tool):
            return f"过夜运行中不调用会写入或对外的工具 {tool}。记一行 ask 留给早上，继续做别的。"
    return None


def pre_tool_hook(data: dict) -> dict | None:
    s = read_state()
    if not s or s.get("finished"):
        return None
    if s.get("session") and data.get("session_id") and s["session"] != data["session_id"]:
        return None
    try:
        extra = contract(Path(s["dir"])).get("deny", [])
    except (OSError, tomllib.TOMLDecodeError):
        extra = []
    why = denied(data, extra)
    if not why:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": f"[gemba overnight] {why}"}}


def session_line() -> str | None:
    s = read_state()
    if not s or not s.get("finished") or s.get("acknowledged"):
        return None
    d = Path(s["dir"])
    m = d / "morning.md"
    where = str(m) if m.exists() else f"{d}（晨报还没写，先按 gemba:overnight 第 4 步补）"
    return f"gemba 过夜任务已结束（{s.get('reason')}）：晨报在 {where}。用户看过后跑 overnight.py ack。"


# ---------------------------------------------------------------- cli

def emit(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd in ("stop-hook", "pre-tool-hook"):
        try:
            data = json.load(sys.stdin)
            out = stop_hook(data) if cmd == "stop-hook" else pre_tool_hook(data)
        except Exception as e:  # fail open
            print(f"gemba overnight: hook error, not acting: {e}", file=sys.stderr)
            return 0
        if out:
            print(json.dumps(out, ensure_ascii=False))
        return 0
    if cmd == "session-hook":
        try:
            line = session_line()
        except Exception:
            return 0
        if line:
            print(line)
        return 0
    if cmd == "ack":
        s = read_state()
        if s and s.get("finished"):
            s["acknowledged"] = True
            write_state(s)
        return 0
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    d = Path(argv[2]).expanduser().resolve()
    r = contract(d)
    if cmd == "check":
        p = problems(r)
        print("\n".join(p) if p else "ok")
        return 1 if p else 0
    if cmd == "start":
        p = problems(r)
        if p:
            print("\n".join(p))
            return 1
        s = read_state()
        if s and not s.get("finished"):
            print(f"another run is active: {s['dir']}")
            return 1
        write_state({"dir": str(d), "started": dt.datetime.now().isoformat(timespec="seconds"), "blocks": 0})
        append(d, "info", "armed", why=r["done"], evidence=str(d / "contract.toml"))
        print(f"armed: {d}")
        return 0
    if cmd == "log" and len(argv) >= 5:
        opts = {"before": "", "after": "", "why": "", "evidence": ""}
        rest, i = argv[5:], 0
        while i < len(rest):
            k = rest[i].lstrip("-")
            if k in opts and i + 1 < len(rest):
                opts[k] = rest[i + 1]
                i += 2
            else:
                i += 1
        try:
            emit(append(d, argv[3], argv[4], **opts))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        return 0
    if cmd == "state":
        emit(summary(r, read_log(d), dt.datetime.now(), done_holds(r, d)))
        return 0
    if cmd == "finish" and len(argv) >= 4:
        if argv[3] not in REASONS:
            print(f"REASON must be one of {sorted(REASONS)}", file=sys.stderr)
            return 2
        s = read_state() or {"dir": str(d)}
        s.update(finished=dt.datetime.now().isoformat(timespec="seconds"), reason=argv[3])
        write_state(s)
        append(d, "info", f"finished: {argv[3]}")
        emit(summary(r, read_log(d), dt.datetime.now()))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
