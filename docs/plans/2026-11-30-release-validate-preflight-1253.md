# B383: strict plugin validate passes and runs before the golden batches (#1253)

**Goal:** `claude plugin validate --strict .` passes on this repository (the contributor `CLAUDE.md` moves to `.claude/CLAUDE.md`), and `sl release minor|major` runs that validate in its preflight, so a manifest or layout problem refuses with exit 2 before any golden batch is paid for. The validate after the bump stays.
**Architecture:** T1 moves the contributor file and pins the layout with a test. T2 adds `release.validate(root)` and calls it in `release.main` after the tag check, before the scoreboard, the ship lock and the golden batches (dry runs too); docs name the new preflight step.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; Markdown.
**Spec:** GitHub issue #1253 (expected: 1. the contributor `CLAUDE.md` lives at `.claude/CLAUDE.md`, so the strict validate passes; update every reference to the root file; 2. `sl release` runs `claude plugin validate --strict .` in its preflight, before the golden batches, refusing with exit 2; the validate after the bump can stay; where: release.py:184, docs/release.md steps 1 and 4).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: the Owns lines below and this plan. pt_review.py, run_tests.py (B379), backlog_brief.py, finish.py, fleet_lead.py (B380), findings.py (B381) and skills/subagent-driven-development/SKILL.md (B382) belong to other open batches: never edit them.
- Keep the repo's per-line `# O(...)` complexity comment on every new code line of release.py.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b383-release-strict-plugin-validate-fail/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: the preflight validate runs in `release.main` after the tag check and before the scoreboard, the ship lock and the golden batches, also with `--dry-run` and `--dry-run --no-golden` (lead's ruling: it is a preflight step, and a dry run must show a layout problem too).
Ruling: a failed preflight validate (any exit but 0 and 127; a timeout's 124 included) prints `refused: claude plugin validate --strict . failed (exit N):` and then its findings, each stripped line indented two spaces: the non-empty output lines before its `Provides:` line plus its last line; output without a `Provides:` line: its first 40 non-empty lines; no output: `: no output` ends the first line (lead's ruling: the 300-character cut of the post-bump line would cut the finding off behind two long paths).
Ruling: a missing `claude` (exit 127) prints `preflight validate: skipped (claude not found)` and the release goes on; the post-bump validate keeps its own unchanged behaviour and skip line (lead's ruling: same rule as the post-bump step).
Ruling: the preflight validate runs with a 300 s timeout, so a hung `claude` refuses instead of holding the release (lead's ruling).
Ruling: the contributor file becomes `.claude/CLAUDE.md` with its link pointing at `../AGENTS.md`; AGENTS.md gets one rule bullet naming the location and why; no other repository file names this repository's root `CLAUDE.md` (the other mentions mean a project's own file) (lead's ruling).
Ruling: docs/tools.md's `release` row names the preflight validate; no open batch lists docs/tools.md (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  PF["preflight: worker, branch, clean, level"] --> VER["version and tag check"]
  VER --> VAL{"claude plugin validate --strict ."}
  VAL -- "exit 0 or 127" --> SB["scoreboard"] --> LOCK["ship lock check"] --> GOLD["golden batches"]
  VAL -- "other exit" --> R2["refused, findings, exit 2"]
  GOLD --> BUMP["bump"] --> VAL2["validate again"] --> PUB["commit, tag, push, release, stable"]
```

## File structure

- .claude/CLAUDE.md: contributor guidance, moved from the root (T1).
- AGENTS.md: one rule bullet on the location (T1).
- tests/scripts/test_contributor_claude_md_1253.py: pins the layout (T1).
- skills/subagent-driven-development/scripts/release.py: `validate`, `_findings`, the call in `main`, docstring (T2).
- tests/scripts/test_release.py: fixture fake for several validate results; T2's cases and docs pin (T2).
- docs/release.md: steps 1 and 4 (T2).
- docs/tools.md: the `release` row (T2).

## Task graph

```mermaid
flowchart LR
  T1[contributor CLAUDE.md in .claude]
  T2[release preflight validate]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 release preflight validate :t2, 0, 385s
  section lane 2
  T1 contributor CLAUDE.md in .claude :t1, 0, 355s
```

critical path: T2 (6.4 min) · peak width 2 · predicted build 6.4 min · predicted total ≈ 18.9 min

## Layout

App type: repository layout. Categories: none.
**Probe entry:** none (file layout; the test reads the files)

### T1 contributor CLAUDE.md in .claude · Complexity 1 (O-1) · Est. context 22k
**Owns:** CLAUDE.md, .claude/CLAUDE.md, AGENTS.md, tests/scripts/test_contributor_claude_md_1253.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Produces:** .claude/CLAUDE.md (contributor guidance; root CLAUDE.md removed)
**Review Focus:** `test_no_root_claude_md`: the root file is gone; `test_contributor_claude_md_in_dot_claude`: the link resolves to the root AGENTS.md.
**Steps:**
1. Create tests/scripts/test_contributor_claude_md_1253.py with the test code below; run the verify command: FAIL.
2. `git mv CLAUDE.md .claude/CLAUDE.md`; in .claude/CLAUDE.md change `[AGENTS.md](AGENTS.md)` to `[AGENTS.md](../AGENTS.md)`; nothing else in it changes.
3. AGENTS.md `## Rules`: insert a new bullet right after the bullet that starts `- Keep LF line endings.`: ``- The contributor `CLAUDE.md` lives at `.claude/CLAUDE.md`, never at the repository root: the root is also the plugin root, and `claude plugin validate --strict .` (which `sl release` runs before its golden batches) fails on a root `CLAUDE.md` (#1253).``
4. Run the verify command: PASS.
**Notes:** if Claude Code refuses the write into `.claude/`, report BLOCKED with the exact refusal text; do not work around it.
**Test code (verbatim):**
```python
# tests/scripts/test_contributor_claude_md_1253.py
"""#1253: the contributor CLAUDE.md lives at .claude/CLAUDE.md; a root CLAUDE.md fails `claude plugin validate --strict .`."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_no_root_claude_md():
    assert not (ROOT / "CLAUDE.md").exists()


def test_contributor_claude_md_in_dot_claude():
    text = (ROOT / ".claude" / "CLAUDE.md").read_text()
    assert "Read and follow [AGENTS.md](../AGENTS.md) before doing anything in this repository." in text
    assert (ROOT / ".claude" / "../AGENTS.md").resolve() == (ROOT / "AGENTS.md").resolve()
    assert (ROOT / "AGENTS.md").is_file()


def test_agents_md_names_the_location():
    text = (ROOT / "AGENTS.md").read_text()
    assert ("- The contributor `CLAUDE.md` lives at `.claude/CLAUDE.md`, never at the repository root: the root is also the "
            "plugin root, and `claude plugin validate --strict .` (which `sl release` runs before its golden batches) fails "
            "on a root `CLAUDE.md` (#1253).") in text
```
**Verify:** `run_tests --fast tests/scripts/test_contributor_claude_md_1253.py --task T1`

## Release

App type: CLI library. Categories: protocol (exit codes, step order), state (validate results).
**Probe entry:** none (release.main with a faked `_run`; every case is a named test in T2)

### T2 release preflight validate · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/release.py, tests/scripts/test_release.py, docs/release.md, docs/tools.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** release.validate(root: Path) -> str ("" when the validate passed or `claude` is missing; else the refusal text without the `refused: ` prefix)
e.g. `claude` exits 0 -> ""
e.g. `claude` exits 127 -> stderr `preflight validate: skipped (claude not found)`; returns ""
e.g. `claude` exits 1 with VALIDATE_OUT below -> "claude plugin validate --strict . failed (exit 1):\n  Validating marketplace manifest: /r/.claude-plugin/marketplace.json\n  Validating plugin: /r/CLAUDE.md\n  ⚠ Found 1 warning:\n  ❯ root: CLAUDE.md at the plugin root ... instead.\n  ✘ Validation failed (--strict treats warnings as errors)"
**Review Focus:** `test_validate_refuses_before_golden_1253`: no golden run, no bump on a failed validate; `test_validate_after_tag_check_before_scoreboard_1253`: order and exit 2 over the scoreboard's 4; `test_post_bump_validate_still_runs_1253`: the post-bump validate still gives exit 3.
**Steps:**
1. tests/scripts/test_release.py: in the `fx` fixture's `fake_run`, replace the two-line `if cmd[:2] == ["claude", "plugin"]:` branch with: `rc = s["claude"].pop(0) if isinstance(s["claude"], list) else s["claude"]`, then `return rc, s.get("claude_out") or ("claude: not found" if rc else "")` (a list gives one result per validate call, in order). In `test_step_order`, the first step is now the preflight validate: replace its first `assert steps[0][0] == "bash" ...` line with `assert steps[0] == VALIDATE` and `assert steps[1][0] == "bash" and steps[1][-2:] == [steps[1][1], "1.6.0"] and steps[1][1].endswith("scripts/bump-version.sh")`, and `assert steps[1:] == [` with `assert steps[2:] == [`. Append the test code below at the end of the file. Run the verify command: FAIL.
2. release.py: module constants `VALIDATE = ["claude", "plugin", "validate", "--strict", "."]` and `VALIDATE_TIMEOUT = 300`; the post-bump call in `_publish` uses `VALIDATE` (same argv, still no timeout, its lines unchanged).
3. release.py `_findings(out: str) -> list`: the stripped non-empty lines of `out`; when one equals `Provides:`, the lines before it plus the last line (when the last line comes after it); else the first 40.
4. release.py `validate(root: Path) -> str`: `rc, out = _run(VALIDATE, cwd=root, timeout=VALIDATE_TIMEOUT)`; rc 0 -> ""; rc 127 -> `_err("preflight validate: skipped (claude not found)")`, ""; else `f"claude plugin validate --strict . failed (exit {rc}):"` followed by `"\n  " + line` per `_findings(out)` line, or ` no output` when there is none.
5. release.py `main`: right after the `refused: tag {v} exists` block and before the scoreboard: `why = validate(root)`; when non-empty `_err(f"refused: {why}")`, return 2.
6. release.py module docstring: `Order: preflight, scoreboard, golden` becomes `Order: preflight (with claude plugin validate --strict .), scoreboard, golden`.
7. docs/release.md: step 1 becomes `` 1. Preflight: not in a lead or worker, on the default branch, clean tree, level with origin after `git fetch`, tag `v<next>` absent, then `claude plugin validate --strict .`: a failure refuses (exit 2) before any golden batch is paid for; a missing `claude` skips it (#1253). ``; step 4 becomes `` 4. Bump with `scripts/bump-version.sh`, then `claude plugin validate --strict .` again on the bumped manifests (skipped when `claude` is missing). ``
8. docs/tools.md `| \`release\` |` row: `preflight, scoreboard, golden batches, bump, tag, push, GitHub release, \`stable\`` becomes `` preflight (with `claude plugin validate --strict .`, before any golden batch, #1253), scoreboard, golden batches, bump, validate, tag, push, GitHub release, `stable` ``.
9. Run the verify command: PASS.
**Test code (verbatim):**
```python
VALIDATE = ["claude", "plugin", "validate", "--strict", "."]
VALIDATE_OUT = (
    "Validating marketplace manifest: /r/.claude-plugin/marketplace.json\n\n"
    "Validating plugin: /r/CLAUDE.md\n\n"
    "⚠ Found 1 warning:\n\n"
    "  ❯ root: CLAUDE.md at the plugin root is not loaded as project context. To ship context with your plugin, use a skill (skills/<name>/SKILL.md) instead.\n\n"
    "Provides:\n\n"
    "  ❯ hooks: SessionStart startup|clear|compact command \"bash session-start\"\n"
    "  ❯ skills: superlite:brainstorming\n\n"
    "⚠ Found 1 plugin directory warning:\n\n"
    "  ❯ .claude-plugin/plugin.json icon: No icon (ICON_MISSING).\n\n"
    "✘ Validation failed (--strict treats warnings as errors)\n"
)
VALIDATE_REFUSAL = (
    "refused: claude plugin validate --strict . failed (exit 1):\n"
    "  Validating marketplace manifest: /r/.claude-plugin/marketplace.json\n"
    "  Validating plugin: /r/CLAUDE.md\n"
    "  ⚠ Found 1 warning:\n"
    "  ❯ root: CLAUDE.md at the plugin root is not loaded as project context. To ship context with your plugin, use a skill (skills/<name>/SKILL.md) instead.\n"
    "  ✘ Validation failed (--strict treats warnings as errors)\n"
)


def _no_publish(fx):
    return not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not fx["tagcalls"] and not kinds(fx, "git", "push")


def test_validate_refuses_before_golden_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, VALIDATE_OUT
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert VALIDATE_REFUSAL in err
    assert "Provides:" not in err and "hooks: SessionStart" not in err and "ICON_MISSING" not in err
    assert fx["golden"] == [] and kinds(fx, "claude") == [VALIDATE] and _no_publish(fx)


def test_validate_refuses_dry_run_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, VALIDATE_OUT
    assert go(fx, "minor", "--dry-run") == 2
    assert go(fx, "minor", "--dry-run", "--no-golden") == 2
    cap = capsys.readouterr()
    assert cap.err.count("refused: claude plugin validate --strict . failed (exit 1):") == 2
    assert fx["golden"] == [] and "would release" not in cap.out


def test_validate_after_tag_check_before_scoreboard_1253(fx, capsys):
    fx["claude"], fx["flags"] = 1, ["lead_usd +50% (4.00 -> 6.00)"]
    assert go(fx, "minor") == 2
    assert "scoreboard flags" not in capsys.readouterr().err
    assert fx["cmds"].index(["git", "tag", "-l", "v*"]) < fx["cmds"].index(VALIDATE)
    fx["tags"], fx["cmds"] = "v1.6.0\n", []
    assert go(fx, "minor") == 2
    assert "refused: tag v1.6.0 exists" in capsys.readouterr().err and not kinds(fx, "claude")


def test_validate_without_provides_prints_output_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, "Error: .claude-plugin/plugin.json: invalid JSON\n\n  at line 3\n"
    assert go(fx, "minor") == 2
    assert ("refused: claude plugin validate --strict . failed (exit 1):\n"
            "  Error: .claude-plugin/plugin.json: invalid JSON\n  at line 3\n") in capsys.readouterr().err


def test_validate_output_cap_40_lines_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, "".join(f"problem {i}\n" for i in range(60))
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert "  problem 0\n" in err and "  problem 39\n" in err and "problem 40" not in err


def test_validate_empty_output_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 3, "\n"
    assert go(fx, "minor") == 2
    assert "refused: claude plugin validate --strict . failed (exit 3): no output\n" in capsys.readouterr().err


def test_validate_timeout_refuses_1253(fx, monkeypatch, capsys):
    seen, fake = [], release._run

    def spy(cmd, cwd=None, timeout=None):
        seen.append((cmd, timeout))
        return fake(cmd, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(release, "_run", spy)
    fx["claude"], fx["claude_out"] = 124, "claude: timed out"
    assert go(fx, "minor") == 2
    assert "refused: claude plugin validate --strict . failed (exit 124):\n  claude: timed out\n" in capsys.readouterr().err
    assert (VALIDATE, 300) in seen and fx["golden"] == []


def test_preflight_validate_missing_claude_goes_on_1253(fx, capsys):
    fx["claude"] = 127
    assert go(fx, "minor") == 0
    assert "preflight validate: skipped (claude not found)" in capsys.readouterr().err
    assert fx["golden"] == [["small", "typical"]] and kinds(fx, "claude") == [VALIDATE, VALIDATE]


def test_post_bump_validate_still_runs_1253(fx, capsys):
    fx["claude"] = [0, 1]
    assert go(fx, "minor") == 3
    err = capsys.readouterr().err
    assert "validate failed: claude: not found" in err and "undo: git reset --hard origin/main" in err
    assert fx["golden"] == [["small", "typical"]] and kinds(fx, "claude") == [VALIDATE, VALIDATE] and not kinds(fx, "git", "commit")


def test_docs_name_the_preflight_validate_1253():
    root = Path(release.__file__).resolve().parents[3]
    rel, tools = (root / "docs/release.md").read_text(), (root / "docs/tools.md").read_text()
    assert ("1. Preflight: not in a lead or worker, on the default branch, clean tree, level with origin after `git fetch`, "
            "tag `v<next>` absent, then `claude plugin validate --strict .`: a failure refuses (exit 2) before any golden batch "
            "is paid for; a missing `claude` skips it (#1253).") in rel
    assert ("4. Bump with `scripts/bump-version.sh`, then `claude plugin validate --strict .` again on the bumped manifests "
            "(skipped when `claude` is missing).") in rel
    assert ("preflight (with `claude plugin validate --strict .`, before any golden batch, #1253), scoreboard, golden batches, "
            "bump, validate, tag, push") in tools
    assert "Order: preflight (with claude plugin validate --strict .), scoreboard, golden" in " ".join(release.__doc__.split())
```
**Verify:** `run_tests --fast tests/scripts/test_release.py --task T2`

## Review Focus

- T2: protocol (exit 2 before golden, exit 3 after the bump unchanged), state (validate result list in the fake), output shape (findings cut at `Provides:`).
- T1: layout only.

## Self-review

Coverage: issue item 1 -> T1 (no other file names this repository's root CLAUDE.md); item 2 -> T2; "validate after the bump can stay" -> T2 step 2 and `test_post_bump_validate_still_runs_1253`. No shared files between T1 and T2; no edges.
