Read ~/github/max-core/AGENTS.md first (skip if missing).

# Superlite - Contributor Guidelines

Frozen since 13 Dec 2026. This repository gets fixes only, no new features. Do not add a feature, a skill, a mode or a harness integration. A request for one goes to Max first.

Instructions for any agent (or human) changing this repository.

## What this repo is

A lean build-lifecycle plugin: 8 skills in `skills/`, 3 agents in `agents/`, and one manifest or extension per supported harness. Keep it lean; process is the cost superlite exists to remove.

## Rules

- Do not enable superlite alongside the plugin it was derived from (see the README note); they share skill names.
- `skills/using-superlite/SKILL.md` is injected into every session. Keep it under 1,500 characters.
- Every harness integration must load `using-superlite` at session start. Manually copied skills or per-session opt-in do not count. In a clean standalone session send `Let's make a react todo list`. `brainstorming` must trigger before any code is written. In T3, follow the [T3 acceptance check](docs/testing.md#t3-acceptance).
- Per-harness tool mappings live in `skills/using-superlite/references/<harness>-tools.md`. Each says how to run `agents/*.md` where plugin agents do not exist.
- Versions live in `.version-bump.json`. A lead bumps the patch number at ship with `scripts/bump-version.sh <version>`; minor and major only through `sl release minor|major` on the maintainer's instruction, never by running `scripts/bump-version.sh` by hand for them (see [docs/release.md](docs/release.md)). Run `scripts/bump-version.sh --audit` to catch missed files.
- Keep LF line endings. `hooks/session-start` uses `printf`, never a heredoc.
- The contributor `CLAUDE.md` lives at `.claude/CLAUDE.md`, never at the repository root: the root is also the plugin root, and `claude plugin validate --strict .` (which `sl release` runs before its golden batches) fails on a root `CLAUDE.md` (#1253).
- The plugin root has no `bin/` folder. `claude plugin validate --strict .` fails on any file in it, because claude.ai refuses such a plugin, and `sl release` runs that check. So no plugin `bin/` puts `sl` on PATH (#1599); in Claude Code, hooks/session-start appends `skills/subagent-driven-development/shim/`, which holds only `sl`, to the Bash tool's PATH (#1799).
- Do not touch `bench/` results or `docs/plans/` when working on a harness integration.

## Feedback loop

Agents using superlite log its own friction with `sl feedback add` into `~/.superlite/feedback.jsonl`, one inbox per machine (`src/superlite/feedback/cli.py`). Each `sl` in this file is the launcher `skills/subagent-driven-development/scripts/sl`. In a Claude Code session with this plugin a bare `sl` runs the installed copy (#1799). To run this checkout's copy, run `bash skills/subagent-driven-development/scripts/sl feedback add ...` in this repository. In another project, use the absolute path from the session-start line `run its tools as <root>/skills/subagent-driven-development/scripts/sl <tool>` (#1599).

- `sl feedback add --target T ...` files the entry on GitHub at once (a new issue or a comment on a match) and still writes the inbox; targets live in `~/.superlite/feedback-targets.json` (`docs/config.md`). Held entries still go through triage.
- Session start here: run `bash skills/subagent-driven-development/scripts/sl feedback triage`. Untriaged entries: offer a triage before other work.
- Triage: draft one issue per new group (or a comment on the matched issue), sorted by count. Before drafting, check each group for a duplicate issue: `sl feedback show <id>...` prints an entry in full (an id prefix works). The repo is public: drop hostnames and the project names and paths that are not superlite's own. Check each draft with `sl feedback check <draft>`. Get one approval for the batch, file each with `sl feedback file TITLE --body-file <draft>`, which refuses private text for a public repo, then `sl feedback mark <ids>`. For many groups (a hundred or more): `sl feedback triage --brief N` writes N research briefs; spawn each with `sl fleet spawn --role research --brief <brief>`, then `sl feedback triage --merge <folder>` checks the proposals and writes the drafts.
- "Improve the plugin" with nothing more specific: the inbox (triage) first, then open issues, then `docs/feedback/`.
- Other machines: one ssh host per line in `~/.superlite/feedback-hosts`; triage reads them, skipping hosts it cannot reach.

## Harness files

| Harness | Files |
|---|---|
| Claude Code | `.claude-plugin/`, `hooks/hooks.json` |
| Pi | `.pi/extensions/superlite.ts`, `package.json` |
| T3 Code | hooks/session-start (thread check), hooks/t3-claude-launch, skills/using-superlite/references/t3-tools.md |

## Testing layers

| Layer | Runs | Required when a change touches |
|---|---|---|
| unit | `sl run_tests --full` | `skills/**/scripts/**`, `hooks/**`, `tests/scripts/**`, `tests/bench/**`, `bench/*.py`, `scripts/*.py`, `skills/**/*.py`, `tests/**/*.py`, `bench/**/*.py`, `tools/**/*.py`, `src/**`, `pyproject.toml`, `uv.lock` |
| headless | `python3 scripts/test_layers.py run headless` | `hooks/**`, `skills/**` (not `scripts/`), `agents/**`, `commands/**`, `.claude-plugin/**`, `tests/e2e/harness.py`, `tests/e2e/test_headless.py` |
| tui | `python3 scripts/test_layers.py run tui` | `hooks/session-start`, `hooks/hooks.json`, `tests/e2e/tui_driver.py`, `tests/e2e/test_tui.py`, and any file whose diff mentions `CLAUDE_CODE_FORK_SUBAGENT` or `agent_summary` |
| evals | `python3 scripts/test_layers.py run evals` | `skills/*/SKILL.md`, `commands/**`, `agents/**`, `evals/**` |
| bench | `python3 scripts/test_layers.py run bench` | `hooks/**`, `skills/**/*.md`, `agents/**`, `commands/**`, `.claude-plugin/**`, `tools/bench/**`, `bench/capabilities/**` (not `baseline.json`), `bench/harness.py`, `bench/taskmetrics.py` |

A change is done only when every layer its paths require ran green since the change, or `python3 scripts/test_layers.py stamp <layer> --ruling "<why>"` recorded why not. The Stop hook enforces it; e2e and evals spend quota, so run them once per change, not per edit; they are the coordinator's step, never an implementer task. Details: [docs/testing.md](docs/testing.md).

Type check: `uv run ruff check` (the ANN and PYI families) and `uv run ty check` (the strict-like set) must pass before finishing (both pinned in the `dev` group, config in `pyproject.toml` `[tool.ruff]` and `[tool.ty]`; `renovate.json` moves the pins); the unit layer runs them through `tests/unit/test_repo_and_ci.py`. Product code closes a diagnostic with a typing fix; `# ty: ignore[<rule>]  # <reason>` only for a ty false positive; tests ignore only the rules the `[[tool.ty.overrides]]` block lists, each with the pattern it covers, and in ruff all of ANN plus PYI034 (`[tool.ruff.lint.per-file-ignores]`). CI runs the gates on a Renovate branch: merge the PR after CI is green, and fix any new diagnostic on that branch ([docs/testing.md](docs/testing.md#fresh-clone), "Renovate PRs").
