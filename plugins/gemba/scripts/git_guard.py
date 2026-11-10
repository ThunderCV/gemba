"""PreToolUse hook: enforce a project's paired-branch git workflow, read from the [git] table of its gemba card.

Acts only where the card has a [git] table; everywhere else it is silent. The workflow it encodes:
  - work branch  <area>/<slug>       cut from the release branch (main); all real commits go here
  - twin branch  <area>/<slug><sfx>  cut from the integration branch (dev); only merges of the work branch
  - PR twin -> dev (UAT); PR work -> main only after the twin PR is merged and a human confirms UAT passed
  - no direct push to main / dev; commit messages carry a scope tag such as "[go][backend] ..."

Decisions: deny (rule broken), ask (a human must confirm), or nothing. Any internal error fails OPEN -- the
hook never blocks because of its own bug. Stdlib only, Python >= 3.11.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import facts  # noqa: E402

SEPARATORS = {"&&", "||", ";", "|", "&", "\n"}


# ---------------------------------------------------------------- helpers

def git(cwd: Path, *args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                              check=True, timeout=10).stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError, NotADirectoryError):
        return None


def current_branch(cwd: Path) -> str | None:
    return git(cwd, "branch", "--show-current") or None


def in_merge(cwd: Path) -> bool:
    p = git(cwd, "rev-parse", "--git-path", "MERGE_HEAD")
    return bool(p) and (cwd / p).exists()


def segments(command: str) -> list[list[str]]:
    """Split a shell command into simple commands (by && || ; | &); quotes respected."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur = [], []
    try:
        for tok in lex:
            if tok in SEPARATORS or set(tok) <= set(";&|"):
                if cur:
                    out.append(cur)
                cur = []
            else:
                cur.append(tok)
    except ValueError:  # unbalanced quotes: give up quietly
        return []
    if cur:
        out.append(cur)
    return out


def strip_git_globals(argv: list[str], cwd: Path) -> tuple[list[str], Path]:
    """['git', '-C', 'x', '-c', 'k=v', 'commit', ...] -> (['commit', ...], cwd/x)."""
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "-C" and i + 1 < len(argv):
            cwd = (cwd / argv[i + 1]).resolve()
            i += 2
        elif a == "-c" and i + 1 < len(argv):
            i += 2
        elif a.startswith("--") and a not in ("--",):
            i += 1
        else:
            break
    return argv[i:], cwd


class Rules:
    def __init__(self, g: dict):
        self.main = g["release_branch"]
        self.dev = g["integration_branch"]
        self.suffixes = list(g["twin_suffixes"])
        self.areas = list(g["area_prefixes"])
        self.release_prefix = g.get("release_prefix", "chore/release-")
        self.tag = re.compile(g.get("commit_tag", r"^(\[[A-Za-z0-9_-]+\])+\s"))

    def is_twin(self, b: str) -> bool:
        return self.in_area(b) and any(b.endswith(s) and len(b) > len(s) for s in self.suffixes)

    def in_area(self, b: str) -> bool:
        return any(b.startswith(a) for a in self.areas)

    def work_of(self, twin: str) -> str:
        for s in self.suffixes:
            if twin.endswith(s):
                return twin[: -len(s)]
        return twin

    def is_trunk(self, ref: str) -> str | None:
        r = ref.removeprefix("refs/heads/").removeprefix("origin/")
        return r if r in (self.main, self.dev) else None


# ---------------------------------------------------------------- checks (each returns (decision, reason) or None)

def check_commit(args: list[str], cwd: Path, r: Rules):
    branch = current_branch(cwd)
    if branch and r.is_trunk(branch):
        return "deny", (f"不能直接在 {branch} 上 commit。新改动从 {r.main} 切 <area>/<slug> 分支来做。")
    if branch and r.is_twin(branch) and not in_merge(cwd):
        return "deny", (f"{branch} 是双胞胎分支，只接收 {r.work_of(branch)} 的 merge，不直接 commit。"
                        f"请在 {r.work_of(branch)} 上 commit，再 merge 进来。")
    msg = None
    for i, a in enumerate(args):
        if a in ("-m", "--message") and i + 1 < len(args):
            msg = args[i + 1]
            break
        if a.startswith("--message="):
            msg = a.split("=", 1)[1]
            break
        if a.startswith("-m") and len(a) > 2 and not a.startswith("--"):
            msg = a[2:]
            break
    if msg is not None and not in_merge(cwd) and not r.tag.match(msg):
        return "deny", ("commit 消息要以范围标签开头，例如 \"[go][backend] ...\"、\"[frontend] ...\"、"
                        f"\"[repo] ...\"、\"[chore] ...\"。当前消息：{msg[:60]!r}")
    return None


def check_branch_create(sub: str, args: list[str], cwd: Path, r: Rules):
    new = start = None
    if sub in ("checkout", "switch"):
        flags = ("-b", "-B") if sub == "checkout" else ("-c", "-C", "--create")
        for i, a in enumerate(args):
            if a in flags and i + 1 < len(args):
                new = args[i + 1]
                rest = [x for x in args[i + 2:] if not x.startswith("-")]
                start = rest[0] if rest else None
                break
    elif sub == "branch":
        pos = [a for a in args if not a.startswith("-")]
        if any(a in ("-d", "-D", "--delete", "-m", "-M", "--move", "-l", "--list", "--show-current",
                     "-a", "-r", "--contains", "--merged") for a in args):
            return None
        if pos:
            new, start = pos[0], (pos[1] if len(pos) > 1 else None)
    if not new or not r.in_area(new):
        return None
    base = start or current_branch(cwd) or ""
    base_trunk = r.is_trunk(base)
    if r.is_twin(new):
        if base_trunk != r.dev:
            return "deny", (f"双胞胎分支 {new} 要从 {r.dev} 切（当前起点：{base or '未知'}）。"
                            f"例如：git switch -c {new} origin/{r.dev}，再 merge {r.work_of(new)}。")
        return None
    if base_trunk != r.main:
        return "deny", (f"工作分支 {new} 要从 {r.main} 切（当前起点：{base or '未知'}）。"
                        f"例如：git switch -c {new} origin/{r.main}。")
    return None


def check_push(args: list[str], cwd: Path, r: Rules):
    if any(a in ("--force", "-f") or a.startswith("--force") for a in args):
        return "ask", "这是强制推送（force push），确认要覆盖远端历史吗？"
    pos = [a for a in args if not a.startswith("-")]
    refspecs = pos[1:] if len(pos) > 1 else []
    targets = [rs.split(":")[-1].lstrip("+") for rs in refspecs]
    if not targets:
        b = current_branch(cwd)
        targets = [b] if b else []
    for t in targets:
        if r.is_trunk(t):
            return "deny", f"不能直接推 {r.is_trunk(t)}。{r.main} / {r.dev} 只通过 PR 更新。"
    return None


def merged_twin_pr(head: str, cwd: Path, r: Rules) -> tuple[int | None, str | None]:
    """(PR number, None) when a twin PR of `head` into dev is merged; (None, error) when gh fails."""
    for s in r.suffixes:
        try:
            out = subprocess.run(["gh", "pr", "list", "--head", head + s, "--base", r.dev, "--state", "merged",
                                  "--json", "number", "--limit", "1"], cwd=cwd, capture_output=True,
                                 text=True, check=True, timeout=20).stdout
        except (subprocess.SubprocessError, FileNotFoundError) as e:
            return None, str(e)[:120]
        rows = json.loads(out or "[]")
        if rows:
            return rows[0]["number"], None
    return None, None


def check_pr(head: str | None, base: str | None, cwd: Path, r: Rules):
    head = head or current_branch(cwd)
    base = base or r.main  # gh's default base is the repo default branch (main here)
    if not head:
        return None
    if base == r.dev:
        if not r.is_twin(head) and r.in_area(head):
            return "deny", (f"开到 {r.dev} 的 PR 要从双胞胎分支 {head}{r.suffixes[0]} 来，"
                            f"不能直接从 {head}。先从 {r.dev} 切 {head}{r.suffixes[0]} 并 merge {head}。")
        return None
    if base == r.main:
        if head.startswith(r.release_prefix):
            return None
        if r.is_twin(head):
            return "deny", f"双胞胎分支 {head} 只开 PR 到 {r.dev}，到 {r.main} 的 PR 要从 {r.work_of(head)} 开。"
        if not r.in_area(head):
            return None
        num, err = merged_twin_pr(head, cwd, r)
        if err:
            return "ask", f"查不到 {head} 的双胞胎 PR 状态（gh 出错：{err}）。UAT 通过了吗？确认后再开到 {r.main} 的 PR。"
        if num is None:
            return "deny", (f"{head} 的双胞胎分支还没有合进 {r.dev} 的 PR，UAT 还没开始。"
                            f"先开 {head}{r.suffixes[0]} → {r.dev}，UAT 通过后再开到 {r.main}。")
        return "ask", f"双胞胎 PR #{num} 已合进 {r.dev}。UAT 通过了吗？通过了才开 {head} → {r.main}。"
    return None


def check_gh(args: list[str], cwd: Path, r: Rules):
    if args[:2] != ["pr", "create"]:
        return None
    head = base = None
    rest = args[2:]
    for i, a in enumerate(rest):
        if a in ("--base", "-B") and i + 1 < len(rest):
            base = rest[i + 1]
        elif a.startswith("--base="):
            base = a.split("=", 1)[1]
        elif a in ("--head", "-H") and i + 1 < len(rest):
            head = rest[i + 1]
        elif a.startswith("--head="):
            head = a.split("=", 1)[1]
    if head and ":" in head:
        head = head.split(":", 1)[1]
    return check_pr(head, base, cwd, r)


# ---------------------------------------------------------------- entry

def decide(tool_name: str, tool_input: dict, cwd: Path, r_for):
    """r_for(cwd) -> Rules | None. Returns (decision, reason) or None."""
    if tool_name == "Bash":
        cur = cwd
        for argv in segments(tool_input.get("command", "")):
            if argv and argv[0] == "cd" and len(argv) > 1:
                cur = (cur / argv[1]).expanduser().resolve()
                continue
            if not argv:
                continue
            if argv[0] == "git":
                sub_argv, gcwd = strip_git_globals(argv, cur)
                if not sub_argv:
                    continue
                r = r_for(gcwd)
                if r is None:
                    continue
                sub, args = sub_argv[0], sub_argv[1:]
                res = None
                if sub == "commit":
                    res = check_commit(args, gcwd, r)
                elif sub in ("checkout", "switch", "branch"):
                    res = check_branch_create(sub, args, gcwd, r)
                elif sub == "push":
                    res = check_push(args, gcwd, r)
                if res:
                    return res
            elif argv[0] == "gh":
                r = r_for(cur)
                if r is not None:
                    res = check_gh(argv[1:], cur, r)
                    if res:
                        return res
        return None
    if re.search(r"create_pull_request$", tool_name):
        r = r_for(cwd)
        if r is not None:
            return check_pr(tool_input.get("head"), tool_input.get("base"), cwd, r)
    return None


def rules_for(cwd: Path) -> Rules | None:
    path, _, _ = facts.locate(cwd)
    if path is None:
        return None
    card = facts._load(path)
    g = card.get("git")
    errors, _ = facts.validate(card)
    if not isinstance(g, dict) or errors:
        return None
    return Rules(g)


def main() -> int:
    try:
        data = json.load(sys.stdin)
        cwd = Path(data.get("cwd") or ".")
        res = decide(data.get("tool_name", ""), data.get("tool_input") or {}, cwd, rules_for)
    except Exception as e:  # fail open
        print(f"gemba git_guard: internal error, not blocking: {e}", file=sys.stderr)
        return 0
    if res:
        decision, reason = res
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "permissionDecision": decision,
                                                 "permissionDecisionReason": f"[gemba git] {reason}"}},
                         ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
