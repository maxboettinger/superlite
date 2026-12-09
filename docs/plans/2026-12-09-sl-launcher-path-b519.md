# B519: AGENTS.md names the sl launcher path (#1599)

**Goal:** an agent that reads `sl feedback add` in AGENTS.md knows how to call `sl` without a command on PATH.
**Architecture:** documentation only. AGENTS.md gains one Rules bullet (no plugin-root `bin/`) and two sentences in the feedback loop (the launcher path here, the session-start line elsewhere). A new unit test pins both and the quoted hook phrase.
**Tech stack:** Markdown, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b519.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: AGENTS.md, plus the new test tests/scripts/test_sl_launcher_path_1599.py (held by no batch). bin/sl is not created.
- hooks/session-start (B516) stays unchanged.

Ruling: [scope] no plugin `bin/sl`: with a file in the plugin root's bin/, `claude plugin validate --strict .` exits 1 (checked with Claude Code 2.1.340; claude.ai refuses such a plugin), and `sl release` runs that check (#1253); AGENTS.md names the launcher path instead, the issue's second expected outcome (lead's ruling).
Ruling: built inline (one task, two files), closed by a fresh fleet final reviewer; no AI plan pass, since an inline build has no dispatch (lead's ruling, B470, B499 and B501 precedent).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  A["AGENTS.md feedback loop: sl feedback add"] --> L["bash skills/subagent-driven-development/scripts/sl"]
  H["hooks/session-start line: run its tools as root/.../sl"] --> L
```

## File structure

- AGENTS.md: Rules bullet on the missing plugin-root bin/; feedback loop names the launcher.
- tests/scripts/test_sl_launcher_path_1599.py: no bin/ folder, AGENTS.md text, quoted hook phrase.

## Task graph

```mermaid
flowchart LR
  T1[sl launcher path in AGENTS.md]
  %% taskgraph
```

## docs

**Probe entry:** none (documentation; the tests read the files)

### T1 sl launcher path in AGENTS.md · Complexity 1 (O-1) · Est. context 22k
**Owns:** AGENTS.md, tests/scripts/test_sl_launcher_path_1599.py
**Components:** 1
**LOC owned:** 35
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 1 min (1 component, about 35 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** none
**Produces:** none
**Review Focus:** docs: the Rules bullet and the feedback-loop sentences say what tests/scripts/test_sl_launcher_path_1599.py asserts; the quoted session-start phrase matches hooks/session-start line 210
**Steps:** 1 write the test file, 2 run it against the unchanged AGENTS.md: all three FAIL, 3 add the Rules bullet and the feedback-loop sentences, 4 run: PASS, 5 commit_task T1.

## Review Focus

- The three tests fail on the unchanged AGENTS.md (red run in step 2).
- The AGENTS.md text matches the facts: strict validate exits 1 with a bin/ file, `sl release` runs it, the hook prints the quoted phrase.

## Self-review

All three spec sections map to T1; no placeholder; one task, no edge.
