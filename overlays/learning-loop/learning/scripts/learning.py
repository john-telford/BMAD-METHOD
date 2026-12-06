#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.2,<7"]
# ///
"""learning — the learning loop's record keeper for unattended BMad builds.

State lives in `_bmad/learning/` (committed):

- `answer-key.toml`  permanent cases every build must clear; append-only on any branch
- `metrics.jsonl`    one line per finished `bmad-build-auto` run
- `candidates.jsonl` findings that forced rework, waiting for the coach to promote or dismiss
- `lessons.md`       human-approved lessons that planning and story writing read
- `coach-log.md`     what the coach proposed and what the human decided

Commands:
  record <plan>            after a run: append metrics and candidates, commit them (--no-commit to skip)
  check                    run every answer-key case's check and the append-only guard; exit 1 on failure
  summary [--epic SLUG]    per-epic metrics as Markdown, with the previous epic for comparison
  candidates               list candidates still waiting for the coach
  resolve ID STATUS        mark a candidate promoted or dismissed (--note TEXT)
  add-case                 append an answer-key case (--title, --rule, --source, optional --check)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import yaml

VERDICTS = ("high", "medium", "low", "false", "maybe-false")
ROUTES = ("intent_gap", "bad_plan", "patch", "defer", "reject")
REWORK_ROUTES = {"intent_gap", "bad_plan", "patch"}
ROW = re.compile(
    r"^\s*-\s*`\[?(" + "|".join(map(re.escape, VERDICTS)) + r")\]?`\s*`\[?(" + "|".join(ROUTES) + r")\]?`\s*(.*)$"
)
PASS_HEADER = re.compile(r"^###\s.*Review pass", re.MULTILINE)
CASE_TEMPLATE = '\n[[case]]\nid = {id}\ntitle = {title}\nrule = {rule}\nsource = {source}\nadded = "{added}"\n'


# ---------- paths and small helpers ----------


def learning_dir(root: Path) -> Path:
    return root / "_bmad" / "learning"


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=check)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def toml_str(value: str) -> str:
    return json.dumps(value)  # a JSON string is a valid TOML basic string


# ---------- plan parsing ----------


def parse_plan(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    _, front, body = text.split("---", 2)
    return yaml.safe_load(front) or {}, body


def triage_rows(body: str) -> list[dict]:
    """Rows of `## Review Triage Log`, skipping `carried` rows that repeat an earlier pass."""
    match = re.search(r"^## Review Triage Log\s*$(.*?)(?=^## |\Z)", body, re.MULTILINE | re.DOTALL)
    if not match:
        return []
    rows = []
    for line in match.group(1).splitlines():
        m = ROW.match(line)
        if not m:
            continue
        verdict, route, rest = m.groups()
        summary, _, evidence = rest.partition(" — ")
        if evidence.strip().lower().startswith("carried"):
            continue
        rows.append({"verdict": verdict, "route": route, "summary": summary.strip(), "evidence": evidence.strip()})
    return rows


def epic_of(plan: Path) -> str:
    for part in reversed(plan.parts):
        if part.startswith("epic-"):
            return part.removeprefix("epic-")
    return "unassigned"


# ---------- record ----------


def cmd_record(args: argparse.Namespace) -> int:
    root = args.project_root
    plan = Path(args.plan)
    plan = plan if plan.is_absolute() else root / plan
    if not plan.exists():
        print(f"record: no plan at {plan}", file=sys.stderr)
        return 2
    front, body = parse_plan(plan)
    rows = triage_rows(body)
    rel = str(plan.relative_to(root)) if plan.is_relative_to(root) else str(plan)
    ticket = str(front.get("ticket") or plan.stem)
    record = {
        "recorded_at": now(),
        "plan": rel,
        "ticket": ticket,
        "title": front.get("title", ""),
        "epic": epic_of(plan),
        "status": front.get("status", ""),
        "blocked_reason": front.get("blocked_reason", ""),
        "route": front.get("route", ""),
        "risk": front.get("risk", ""),
        "review": front.get("review", ""),
        "lenses_ran": front.get("lenses_ran", []),
        "review_passes": len(PASS_HEADER.findall(body)),
        "review_loop_iteration": int(front.get("review_loop_iteration") or 0),
        "findings": dict(Counter(r["verdict"] for r in rows)),
        "routes": dict(Counter(r["route"] for r in rows)),
        "patched_by_verdict": dict(Counter(r["verdict"] for r in rows if r["route"] == "patch")),
        "deferred": len(front.get("deferred") or []),
        "followup_review_recommended": bool(front.get("followup_review_recommended")),
        "head": git(root, "rev-parse", "--short", "HEAD").stdout.strip(),
    }
    ldir = learning_dir(root)
    metrics_path, cand_path = ldir / "metrics.jsonl", ldir / "candidates.jsonl"
    key = ("status", "review_passes", "review_loop_iteration")
    prior = [m for m in read_jsonl(metrics_path) if m.get("plan") == rel]
    written = []
    if prior and all(prior[-1].get(k) == record[k] for k in key):
        print(f"record: {ticket} already recorded at this state")
    else:
        append_jsonl(metrics_path, [record])
        written.append(metrics_path)

    candidates = read_jsonl(cand_path)
    seen = {(c["ticket"], c["summary"]) for c in candidates}
    next_n = len(candidates) + 1
    new = []
    for r in rows:
        if r["route"] in REWORK_ROUTES and r["verdict"] in ("high", "medium") and (ticket, r["summary"]) not in seen:
            seen.add((ticket, r["summary"]))
            new.append(
                {
                    "id": f"C-{next_n:03d}",
                    "ticket": ticket,
                    "epic": record["epic"],
                    "plan": rel,
                    "added": now(),
                    "status": "new",
                    **r,
                }
            )
            next_n += 1
    if new:
        append_jsonl(cand_path, new)
        written.append(cand_path)
    print(f"record: {ticket} {record['status']}; {len(rows)} findings, {len(new)} new candidates")

    if written and not args.no_commit and git(root, "rev-parse", "--git-dir").returncode == 0:
        paths = [str(p.relative_to(root)) for p in written]
        git(root, "add", "--", *paths)
        msg = f"chore(learning): record {ticket} {record['status']}"
        done = git(root, "commit", "-q", "-m", msg, "--", *paths)
        if done.returncode != 0:
            print(f"record: commit failed: {done.stderr.strip() or done.stdout.strip()}", file=sys.stderr)
            return 1
    return 0


# ---------- answer key ----------


def load_cases(text: str) -> list[dict]:
    return tomllib.loads(text).get("case", []) if text.strip() else []


def shell_argv(command: str) -> list[str]:
    """Checks are POSIX shell. On Windows, use Git for Windows' bash, not cmd.exe or WSL."""
    if sys.platform != "win32":
        return ["/bin/sh", "-c", command]
    git_exe = shutil.which("git")
    # git.exe sits in <Git>\cmd or <Git>\mingw64\bin; bash.exe in <Git>\bin
    candidates = [Path(git_exe).resolve().parents[n] / "bin" / "bash.exe" for n in (1, 2)] if git_exe else []
    for bash in candidates:
        if bash.exists():
            return [str(bash), "-c", command]
    raise SystemExit("check: answer-key checks need Git for Windows' bash on Windows")


def default_base(root: Path) -> str | None:
    for ref in ("origin/HEAD", "origin/main", "main", "origin/master", "master"):
        base = git(root, "merge-base", "HEAD", ref)
        if base.returncode == 0:
            return base.stdout.strip()
    return None


def guard(root: Path, key_path: Path, base: str | None) -> list[str]:
    """Cases on the base revision must still exist unchanged: nothing unattended may weaken the key."""
    if base is None:
        return []
    rel = key_path.relative_to(root).as_posix()
    old = git(root, "show", f"{base}:{rel}")
    if old.returncode != 0:
        return []
    current = {c.get("id"): c for c in load_cases(key_path.read_text(encoding="utf-8"))} if key_path.exists() else {}
    problems = []
    for case in load_cases(old.stdout):
        now_case = current.get(case.get("id"))
        if now_case is None:
            problems.append(f"{case.get('id')}: removed since {base[:7]}")
        elif {k: now_case.get(k) for k in ("rule", "check")} != {k: case.get(k) for k in ("rule", "check")}:
            problems.append(f"{case.get('id')}: rule or check changed since {base[:7]}")
    return problems


def cmd_check(args: argparse.Namespace) -> int:
    root = args.project_root
    key_path = learning_dir(root) / "answer-key.toml"
    if not key_path.exists():
        print("check: no answer key yet")
        return 0
    try:
        cases = load_cases(key_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        print(f"check: answer-key.toml is not valid TOML: {exc}", file=sys.stderr)
        return 1
    failures = [f"guard {p}" for p in guard(root, key_path, args.base or default_base(root))]
    ran = 0
    for case in cases:
        command = case.get("check")
        if not command:
            continue
        ran += 1
        result = subprocess.run(shell_argv(command), cwd=root, capture_output=True, text=True, timeout=args.timeout)
        if result.returncode != 0:
            out = (result.stdout + result.stderr).strip().splitlines()[:5]
            failures.append(f"{case.get('id')} {case.get('title', '')}: check failed\n    " + "\n    ".join(out))
    for line in failures:
        print(f"FAIL {line}")
    print(f"check: {len(cases)} cases, {ran} executable, {len(failures)} failures")
    return 1 if failures else 0


def cmd_add_case(args: argparse.Namespace) -> int:
    key_path = learning_dir(args.project_root) / "answer-key.toml"
    text = key_path.read_text(encoding="utf-8") if key_path.exists() else ""
    cases = load_cases(text)
    number = max((int(str(c.get("id", "AK-0")).split("-")[-1]) for c in cases), default=0) + 1
    case_id = f"AK-{number:03d}"
    block = CASE_TEMPLATE.format(
        id=toml_str(case_id),
        title=toml_str(args.title),
        rule=toml_str(args.rule),
        source=toml_str(args.source),
        added=now()[:10],
    )
    if args.check:
        block += f"check = {toml_str(args.check)}\n"
    load_cases(text + block)  # refuse to write anything that would not parse
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text(text + block, encoding="utf-8")
    print(case_id)
    return 0


# ---------- candidates ----------


def cmd_candidates(args: argparse.Namespace) -> int:
    rows = [c for c in read_jsonl(learning_dir(args.project_root) / "candidates.jsonl") if c.get("status") == "new"]
    for c in rows:
        print(f"{c['id']} [{c['verdict']} {c['route']}] ticket {c['ticket']} ({c['epic']}): {c['summary']}")
        if c.get("evidence"):
            print(f"    {c['evidence']}")
    print(f"candidates: {len(rows)} waiting")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    path = learning_dir(args.project_root) / "candidates.jsonl"
    rows = read_jsonl(path)
    for row in rows:
        if row["id"] == args.id:
            row.update(status=args.status, resolved_at=now(), note=args.note or row.get("note", ""))
            write_jsonl(path, rows)
            print(f"{args.id} {args.status}")
            return 0
    print(f"resolve: no candidate {args.id}", file=sys.stderr)
    return 2


# ---------- summary ----------


def epic_stats(rows: list[dict]) -> dict:
    latest: dict[str, dict] = {}
    for r in rows:  # the last record per plan is its current state
        latest[r["plan"]] = r
    runs = list(latest.values())
    n = len(runs) or 1
    findings = Counter()
    for r in runs:
        findings.update(r.get("findings", {}))
    return {
        "stories": len(runs),
        "built": sum(r["status"] in ("built", "done") for r in runs),
        "blocked": sum(r["status"] == "blocked" for r in runs),
        "loopbacks_per_story": sum(r.get("review_loop_iteration", 0) for r in runs) / n,
        "high_medium_per_story": (findings["high"] + findings["medium"]) / n,
        "patches_per_story": sum(sum(r.get("patched_by_verdict", {}).values()) for r in runs) / n,
        "deferred": sum(r.get("deferred", 0) for r in runs),
        "followups": sum(bool(r.get("followup_review_recommended")) for r in runs),
        "findings": dict(findings),
        "blocked_reasons": [
            f"{r['ticket']}: {r.get('blocked_reason') or 'blocked'}" for r in runs if r["status"] == "blocked"
        ],
    }


def cmd_summary(args: argparse.Namespace) -> int:
    rows = read_jsonl(learning_dir(args.project_root) / "metrics.jsonl")
    if not rows:
        print("summary: no runs recorded yet")
        return 0
    order: list[str] = []
    for r in rows:
        if r["epic"] not in order:
            order.append(r["epic"])
    epic = args.epic or order[-1]
    if epic not in order:
        print(f"summary: no runs recorded for epic {epic}", file=sys.stderr)
        return 2
    cur = epic_stats([r for r in rows if r["epic"] == epic])
    idx = order.index(epic)
    prev_name = order[idx - 1] if idx > 0 else None
    prev = epic_stats([r for r in rows if r["epic"] == prev_name]) if prev_name else None
    print(f"## Learning-loop metrics: epic {epic}\n")
    print(f"| Metric | {epic} | " + (f"previous ({prev_name}) |" if prev else "previous |"))
    print("| --- | --- | --- |")
    for label, keyname, fmt in (
        ("Stories", "stories", "{:d}"),
        ("Built", "built", "{:d}"),
        ("Blocked", "blocked", "{:d}"),
        ("Re-plan loopbacks per story", "loopbacks_per_story", "{:.2f}"),
        ("High+medium findings per story", "high_medium_per_story", "{:.2f}"),
        ("Patches per story", "patches_per_story", "{:.2f}"),
        ("Deferred findings", "deferred", "{:d}"),
        ("Follow-up reviews recommended", "followups", "{:d}"),
    ):
        print(f"| {label} | {fmt.format(cur[keyname])} | {fmt.format(prev[keyname]) if prev else '—'} |")
    if cur["blocked_reasons"]:
        print("\nBlocked:\n" + "\n".join(f"- {b}" for b in cur["blocked_reasons"]))
    return 0


# ---------- cli ----------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("record")
    p.add_argument("plan")
    p.add_argument("--no-commit", action="store_true")
    p.set_defaults(fn=cmd_record)
    p = sub.add_parser("check")
    p.add_argument("--base", help="revision whose cases must survive unchanged (default: merge-base with main)")
    p.add_argument("--timeout", type=int, default=300)
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("summary")
    p.add_argument("--epic")
    p.set_defaults(fn=cmd_summary)
    p = sub.add_parser("candidates")
    p.set_defaults(fn=cmd_candidates)
    p = sub.add_parser("resolve")
    p.add_argument("id")
    p.add_argument("status", choices=("promoted", "dismissed"))
    p.add_argument("--note")
    p.set_defaults(fn=cmd_resolve)
    p = sub.add_parser("add-case")
    p.add_argument("--title", required=True)
    p.add_argument("--rule", required=True, help="what must hold, in one sentence")
    p.add_argument("--source", required=True, help="candidate id and ticket, e.g. 'C-004 ticket 2.3'")
    p.add_argument("--check", help="shell command run from the project root; exit 0 means the rule holds")
    p.set_defaults(fn=cmd_add_case)
    args = parser.parse_args(argv)
    args.project_root = args.project_root.resolve()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
