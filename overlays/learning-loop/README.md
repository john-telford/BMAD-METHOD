# Learning-loop overlay

Unattended BMad builds that learn from their own mistakes. Every review finding that forced rework becomes a candidate. At epic review, a coach promotes candidates to a permanent **answer key** that every later build must clear, judges whether last epic's lessons helped, and proposes new ones for the human to approve.

The idea comes from the generator, verifier and coach loop in [lrauhockey/foundry](https://github.com/lrauhockey/foundry), rebuilt on BMad's own hooks. Nothing under `skills/` is modified.

## The workflow it sets up

```text
Gate 1  human approves each story  (Sofia; known pitfalls from lessons.md named in the story)
          │
          ▼
        unattended batch on one epic branch  (Amelia → one bmad-build-auto run per story)
          │   plan carries applicable lessons; verification ends with `learning.py check`
          │   review adds the Answer Key lens
          │   On Complete: `learning.py record` → metrics + rework candidates, committed
          │   batch stops on any blocked story, or a follow-up review that did not converge
          ▼
Gate 2  human reviews the epic  (bmad-retrospective → coach → one pull request for the epic)
```

## Files

| Installs to | What it does |
| --- | --- |
| `_bmad/custom/bmad-build-auto.toml` | Loads `lessons.md`; plans end verification with the answer-key check; adds the `answer-key` lens to quick and thorough review; `on_complete` runs `learning.py record` |
| `_bmad/custom/bmad-agent-dev.toml` | Epic mode for Amelia's unattended batches: one `epic/<slug>` branch, stop on blocked or non-converging stories, hand back a metrics table and the two remaining human steps (retro, then one PR) |
| `_bmad/custom/bmad-retrospective.toml` | `on_complete` runs the coach |
| `_bmad/custom/rules.toml` (appended) | Sofia and interactive `bmad-build` load `lessons.md`; Sofia names applicable lessons in stories |
| `_bmad/learning/scripts/learning.py` | `record`, `check`, `summary`, `candidates`, `resolve`, `add-case` |
| `_bmad/learning/coach.md` | The coach's procedure and locks |
| `_bmad/learning/answer-key.toml` | Permanent cases (seeded empty) |
| `_bmad/learning/lessons.md` | Human-approved lessons (seeded empty) |

`metrics.jsonl`, `candidates.jsonl` and `coach-log.md` are created on first use. Commit everything under `_bmad/learning/`.

## Locks

- **The answer key only grows.** `learning.py check` fails when any case that exists on `main` has been removed, or had its rule or check changed, on the current branch. An unattended run can add cases through the coach but never weaken one. Retiring a case is a human change made on `main`.
- **Unattended runs never touch `_bmad/learning/`** except through `learning.py record`, which commits only those files and never changes a run's status.
- **The coach** may add cases, resolve candidates and, with the human's approval, change `lessons.md`. It never edits review lenses, `_bmad/custom/`, AGENTS.md, CLAUDE.md or its own procedure; it lists those as notes for the human. It proposes at most three lesson changes per epic so the next epic's metrics can tell which helped. In a headless retrospective it applies nothing and logs proposals as awaiting approval.

## Install into a project

```bash
overlays/learning-loop/install.sh /path/to/project            # skips files that already exist
overlays/learning-loop/install.sh /path/to/project --force    # updates the script and coach; never answer-key.toml or lessons.md
```

The project needs `_bmad/` already (run `bmad setup`). If the project has a `rules.toml`, the learning-loop rules are appended once. Works alongside the `agentic-capacity` overlay.

## Verify

```bash
uv run pytest tests/overlays
uv run skills/core-tools/bmad/scripts/resolve_customization.py \
  --skill "$PWD/skills/method/bmad-build-auto" --project-root /path/to/project --check
```

## Limits

- The loop runs through instructions BMad skills follow, so the agents carry out the hooks. The script and the guard are deterministic; the coach's judgement is not.
- Comparing one epic with the previous one is a small sample. The coach is told to say when a change is within noise.
- `record` reads the triage-log format `bmad-build-auto` writes in v7.2. If upstream changes that format, `tests/overlays/test_learning_loop.py` is the place to update first.
