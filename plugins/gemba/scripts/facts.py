"""Find, validate and print a project's gemba card (the project facts the skills read).

The skills hold the procedure; everything specific to a project -- its scenario dimensions, known
facts with their sources, hard constraints, lessons from past misses -- lives in the card.

Where the card is looked up, first hit wins:
  1. <git root>/.claude/gemba.toml                    (a card committed with the project)
  2. $GEMBA_HOME/projects/<git root basename>.toml    (personal card; GEMBA_HOME defaults to
                                                      ~/Desktop/PROJECTS/gemba-work)

  facts.py locate          print the card path                       exit 0 / 3 no card
  facts.py show            validate, print {path, workdir, card, warnings} as JSON
                                                                     exit 0 / 3 no card / 4 invalid
  facts.py check [FILE]    validate only (FILE, or the located card) exit 0 / 3 / 4

Stdlib only, Python >= 3.11.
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

STALE_DAYS = 30
FACT_STATUS = {"verified", "conflict", "assumed"}
# Dimensions every analysis considers even when the card names none (see skills/analyze).
GENERIC_DIMENSIONS = {
    "terminal", "environment", "user_type", "time", "event_source", "id_mapping", "unmatched",
    "upstream_change", "downstream", "failure", "scale",
}


def gemba_home() -> Path:
    return Path(os.environ.get("GEMBA_HOME") or Path.home() / "Desktop" / "PROJECTS" / "gemba-work")


def git_root(start: Path) -> Path:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start,
                             capture_output=True, text=True, check=True).stdout.strip()
        return Path(out)
    except (subprocess.CalledProcessError, FileNotFoundError, NotADirectoryError):
        return start


def main_repo_name(start: Path, root: Path) -> str:
    """The MAIN checkout's directory name, so every worktree of a repo finds the same personal card."""
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=start,
                                capture_output=True, text=True, check=True).stdout.strip()
        p = Path(common)
        return p.parent.name if p.name == ".git" else root.name
    except (subprocess.CalledProcessError, FileNotFoundError, NotADirectoryError):
        return root.name


def locate(start: Path) -> tuple[Path | None, Path, list[Path]]:
    root = git_root(start)
    candidates = [root / ".claude" / "gemba.toml",
                  gemba_home() / "projects" / f"{main_repo_name(start, root)}.toml"]
    for c in candidates:
        if c.is_file():
            return c, root, candidates
    return None, root, candidates


def workdir_for(card_path: Path, root: Path, name: str) -> Path:
    if card_path.parent == root / ".claude":
        return root / ".gemba" / "work"
    return gemba_home() / "work" / name


def _as_date(v) -> dt.date | None:
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v)
        except ValueError:
            return None
    return None


def validate(card: dict, today: dt.date | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors make the card unusable; warnings are shown to the model."""
    today = today or dt.date.today()
    errors: list[str] = []
    warnings: list[str] = []

    if card.get("schema") != 1:
        errors.append("schema must be 1")
    project = card.get("project")
    if not isinstance(project, dict):
        errors.append("[project] table is missing")
        project = {}
    for k in ("name", "decision_owner"):
        if not isinstance(project.get(k), str) or not project.get(k):
            errors.append(f"project.{k} is required (string)")

    dims = card.get("dimensions", [])
    keys = set(GENERIC_DIMENSIONS)
    for i, d in enumerate(dims):
        for k in ("key", "question"):
            if not isinstance(d.get(k), str) or not d.get(k):
                errors.append(f"dimensions[{i}].{k} is required")
        if isinstance(d.get("key"), str):
            keys.add(d["key"])
        if "values" in d and not isinstance(d["values"], list):
            errors.append(f"dimensions[{i}].values must be a list")

    for i, f in enumerate(card.get("facts", [])):
        where = f"facts[{i}]"
        for k in ("claim", "source"):
            if not isinstance(f.get(k), str) or not f.get(k):
                errors.append(f"{where}.{k} is required")
        d = _as_date(f.get("as_of"))
        if d is None:
            errors.append(f"{where}.as_of is required (YYYY-MM-DD)")
        elif (today - d).days > STALE_DAYS:
            warnings.append(f"{where} is {(today - d).days} days old -- re-verify before relying on it: "
                            f"{f.get('claim', '')[:80]}")
        status = f.get("status", "verified")
        if status not in FACT_STATUS:
            errors.append(f"{where}.status must be one of {sorted(FACT_STATUS)}")
        elif status != "verified":
            warnings.append(f"{where} is '{status}' -- treat as unverified: {f.get('claim', '')[:80]}")
        if "dimension" in f and f["dimension"] not in keys:
            errors.append(f"{where}.dimension '{f['dimension']}' is not a declared or generic dimension")

    for i, c in enumerate(card.get("constraints", [])):
        for k in ("claim", "source"):
            if not isinstance(c.get(k), str) or not c.get(k):
                errors.append(f"constraints[{i}].{k} is required")

    for i, lesson in enumerate(card.get("lessons", [])):
        for k in ("task", "missed", "rule"):
            if not isinstance(lesson.get(k), str) or not lesson.get(k):
                errors.append(f"lessons[{i}].{k} is required")
        if _as_date(lesson.get("date")) is None:
            errors.append(f"lessons[{i}].date is required (YYYY-MM-DD)")
        if "dimension" in lesson and lesson["dimension"] not in keys:
            errors.append(f"lessons[{i}].dimension '{lesson['dimension']}' is not a declared or generic dimension")

    git = card.get("git")
    if git is not None:
        if not isinstance(git, dict):
            errors.append("[git] must be a table")
        else:
            for k in ("release_branch", "integration_branch"):
                if not isinstance(git.get(k), str) or not git.get(k):
                    errors.append(f"git.{k} is required (string)")
            for k in ("twin_suffixes", "area_prefixes"):
                v = git.get(k)
                if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
                    errors.append(f"git.{k} is required (non-empty list of strings)")
            if "commit_tag" in git:
                try:
                    re.compile(git["commit_tag"])
                except (re.error, TypeError) as e:
                    errors.append(f"git.commit_tag is not a valid regex: {e}")

    return errors, warnings


def _load(path: Path) -> dict:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _json_default(o):
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    raise TypeError(type(o))


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "show"
    if cmd == "check" and len(argv) > 2:
        path, root = Path(argv[2]), Path.cwd()
        tried = [path]
        if not path.is_file():
            path = None
    else:
        path, root, tried = locate(Path.cwd())

    if path is None:
        print("gemba: no project card. Looked at:\n  " + "\n  ".join(str(t) for t in tried), file=sys.stderr)
        return 3
    if cmd == "locate":
        print(path)
        return 0

    try:
        card = _load(path)
    except tomllib.TOMLDecodeError as e:
        print(f"gemba: {path}: not valid TOML: {e}", file=sys.stderr)
        return 4
    errors, warnings = validate(card)
    if errors:
        print(f"gemba: {path} is invalid:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 4
    if cmd == "check":
        print(f"ok: {path}" + ("".join(f"\n  warning: {w}" for w in warnings)))
        return 0
    if cmd == "show":
        name = card["project"]["name"]
        print(json.dumps({"path": str(path), "workdir": str(workdir_for(path, root, name)),
                          "card": card, "warnings": warnings},
                         ensure_ascii=False, indent=1, default=_json_default))
        return 0
    print(f"gemba: unknown command {cmd!r} (locate | show | check [FILE])", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
