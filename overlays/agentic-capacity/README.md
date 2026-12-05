# Agentic-capacity overlay

BMad customizations for teams where AI agents build the work. Planning, debate and
document coaching size, sequence and challenge work by **tokens, model tier and
parallel git worktrees**, never by person-weeks, headcount or effort-based dates.
A date the user gives stays a fixed commitment.

This replaces the fork's earlier edits to shipped skill files (branch
`claude/funny-dirac-6ikq63`) with sparse overrides under `_bmad/custom/`, so
upstream BMad updates keep flowing and nothing in `skills/` is modified.

## Install into a project

```bash
overlays/agentic-capacity/install.sh /path/to/project   # skips files that already exist
overlays/agentic-capacity/install.sh /path/to/project --force
```

The project needs `_bmad/` already (run `bmad setup`). Commit the installed files so the whole team gets them.

## What it changes

| File (under `_bmad/custom/`) | Mechanism | Effect |
| --- | --- | --- |
| `rules.toml` → `bmad-facilitate` | cross-skill rule, `persistent_facts` | Every facilitated document plans in tokens, model tier and worktrees, never human effort |
| `rules.toml` → `bmad-party-mode` | cross-skill rule, `persistent_facts` | The room argues cost in agent terms and carries that into every spawned member's brief |
| `bmad-agent-architect.toml` | appended principle | Winston: agent productivity is architecture (small, bounded units cheap models build in parallel worktrees) |
| `bmad-agent-po.toml` | appended principle | Sofia orders tickets for parallel agents and says which can run in separate worktrees |
| `facilitate-templates/charter-agentic.md` | template extension | Initiatives bounded by worktrees and token budget; Timeline becomes Phases with exit criteria |
| `facilitate-templates/launch-agentic.md` | template extension | No dates from build effort; agents can be contributors |
| `facilitate-templates/narrative-agentic.md` | template extension | Resource request becomes Capacity request (tokens, model tier, worktrees, money) |
| `facilitate-templates/pitch-agentic.md` | template extension | Appetite is an agent budget, not weeks; new rabbit holes for parallelism and model tier |
| `facilitate-templates/first-hire-agentic.md` | template extension | Founder: argue AI agents first for build work, tokens against salary |
| `facilitate-templates/fundraising-plan-agentic.md` | template extension | Founder: model and token spend is its own cost line |

## Verify

From the BMAD-METHOD checkout, with `uv` installed:

```bash
# template extensions merge with no order problems
uv run skills/core-tools/bmad/scripts/list_templates.py overlays/agentic-capacity/custom/facilitate-templates --root skills

# overrides resolve with no errors (after installing into a project)
uv run skills/core-tools/bmad/scripts/resolve_customization.py \
  --skill "$PWD/skills/method/bmad-agent-architect" --project-root /path/to/project --check
```

## Deliberately unchanged

Ticket estimates stay in story points, as in the original commits, because token cost is unknown when a story is defined.
