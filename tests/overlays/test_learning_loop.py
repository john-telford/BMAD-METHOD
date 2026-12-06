"""The learning-loop overlay: its record keeper, answer-key guard and installer."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
OVERLAY = REPO / "overlays" / "learning-loop"
SCRIPT = OVERLAY / "learning" / "scripts" / "learning.py"

PLAN = """---
title: 'Add rate limiting'
ticket: '2.3'
status: built
route: full
risk: medium
review: quick
lenses_ran: [quick, answer-key]
review_loop_iteration: 1
followup_review_recommended: false
deferred:
  - summary: old logger leaks request ids
---

<intent-contract>
## Intent
Limit requests.
</intent-contract>

## Review Triage Log

### 2026-12-01 — Review pass
- verdicts: 3 findings — high 1, medium 0, low 1, false 1, maybe-false 0
- findings:
  - `high` `bad_plan` limiter keyed by IP behind the proxy — plan amended to key by user id
  - `low` `reject` variable name — not worth fixing
  - `false` `reject` race on counter — counter is atomic

### 2026-12-01 — Review pass
- verdicts: 2 findings — high 0, medium 1, low 0, false 0, maybe-false 0
- findings:
  - `high` `bad_plan` limiter keyed by IP behind the proxy — carried plan amended to key by user id
  - `medium` `patch` missing Retry-After header — added the header

## Auto Run Result
Status: built
"""


def run(project: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--project-root", str(project), *args], capture_output=True, text=True
    )
    if check and result.returncode != 0:
        raise AssertionError(result.stdout + result.stderr)
    return result


def git(project: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def project(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    shutil.copytree(OVERLAY / "learning", tmp_path / "_bmad" / "learning")
    plan_dir = tmp_path / "docs" / "epic-billing" / "tickets"
    plan_dir.mkdir(parents=True)
    (plan_dir / "2.3-plan.md").write_text(PLAN, encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def test_record_counts_findings_skips_carried_rows_and_commits(project: Path) -> None:
    run(project, "record", "docs/epic-billing/tickets/2.3-plan.md")
    metrics = [json.loads(x) for x in (project / "_bmad/learning/metrics.jsonl").read_text().splitlines()]
    assert len(metrics) == 1
    m = metrics[0]
    assert (m["ticket"], m["epic"], m["status"]) == ("2.3", "billing", "built")
    assert m["findings"] == {"high": 1, "low": 1, "false": 1, "medium": 1}
    assert m["review_passes"] == 2 and m["review_loop_iteration"] == 1 and m["deferred"] == 1
    assert m["patched_by_verdict"] == {"medium": 1}

    candidates = [json.loads(x) for x in (project / "_bmad/learning/candidates.jsonl").read_text().splitlines()]
    assert [(c["id"], c["route"], c["verdict"]) for c in candidates] == [
        ("C-001", "bad_plan", "high"),
        ("C-002", "patch", "medium"),
    ]
    assert git(project, "status", "--porcelain") == ""
    assert "chore(learning): record 2.3 built" in git(project, "log", "-1", "--format=%s")


def test_record_is_idempotent_at_the_same_state(project: Path) -> None:
    run(project, "record", "docs/epic-billing/tickets/2.3-plan.md")
    out = run(project, "record", "docs/epic-billing/tickets/2.3-plan.md").stdout
    assert "already recorded" in out
    assert len((project / "_bmad/learning/metrics.jsonl").read_text().splitlines()) == 1
    assert len((project / "_bmad/learning/candidates.jsonl").read_text().splitlines()) == 2


def test_record_commits_only_learning_files(project: Path) -> None:
    (project / "src.py").write_text("dirty = True\n")
    run(project, "record", "docs/epic-billing/tickets/2.3-plan.md")
    assert git(project, "status", "--porcelain").strip() == "?? src.py"


def test_check_runs_cases_and_reports_failures(project: Path) -> None:
    run(
        project,
        "add-case",
        "--title",
        "no debug prints",
        "--rule",
        "No print() in src.",
        "--source",
        "C-002",
        "--check",
        "! grep -rn 'print(' src.py",
    )
    (project / "src.py").write_text("x = 1\n")
    assert "1 executable, 0 failures" in run(project, "check").stdout
    (project / "src.py").write_text("print(x)\n")
    failed = run(project, "check", check=False)
    assert failed.returncode == 1 and "FAIL AK-001" in failed.stdout


def test_guard_blocks_removing_or_rewording_a_case_from_main(project: Path) -> None:
    run(project, "add-case", "--title", "keyed by user", "--rule", "Rate limits key by user id.", "--source", "C-001")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "case")
    git(project, "checkout", "-q", "-b", "epic/billing")
    key = project / "_bmad/learning/answer-key.toml"
    key.write_text(key.read_text().replace("key by user id", "may key by IP"))
    failed = run(project, "check", check=False)
    assert failed.returncode == 1 and "AK-001: rule or check changed" in failed.stdout
    key.write_text(key.read_text().split("[[case]]")[0])
    assert "AK-001: removed" in run(project, "check", check=False).stdout


def test_add_case_numbers_cases_and_escapes_text(project: Path) -> None:
    assert (
        run(project, "add-case", "--title", 'quote "x"', "--rule", "a\\b", "--source", "s").stdout.strip() == "AK-001"
    )
    assert run(project, "add-case", "--title", "two", "--rule", "r", "--source", "s").stdout.strip() == "AK-002"
    assert "2 cases" in run(project, "check").stdout


def test_candidates_resolve_and_summary(project: Path) -> None:
    run(project, "record", "docs/epic-billing/tickets/2.3-plan.md")
    assert "2 waiting" in run(project, "candidates").stdout
    run(project, "resolve", "C-001", "promoted")
    assert "1 waiting" in run(project, "candidates").stdout
    summary = run(project, "summary", "--epic", "billing").stdout
    assert "| Re-plan loopbacks per story | 1.00 | — |" in summary
    assert "| High+medium findings per story | 2.00 | — |" in summary


@pytest.mark.skipif(sys.platform == "win32", reason="install.sh is a POSIX shell script")
def test_installer_appends_rules_and_never_overwrites_learning(tmp_path: Path) -> None:
    custom = tmp_path / "_bmad" / "custom"
    custom.mkdir(parents=True)
    (custom / "rules.toml").write_text('[[rules]]\nid = "team"\nmatch = "bmad-*"\n')
    learning = tmp_path / "_bmad" / "learning"
    learning.mkdir()
    (learning / "lessons.md").write_text("- L-001 keep me\n")
    installer = OVERLAY / "install.sh"
    for flag in ([], ["--force"]):
        subprocess.run(["bash", str(installer), str(tmp_path), *flag], check=True, capture_output=True)
    rules = (custom / "rules.toml").read_text()
    assert rules.count("learning-loop overlay (begin)") == 1 and 'id = "team"' in rules
    assert (learning / "lessons.md").read_text() == "- L-001 keep me\n"
    assert (custom / "bmad-build-auto.toml").exists() and (learning / "scripts" / "learning.py").exists()
