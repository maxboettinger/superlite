# In-process subagents with a deny list drop the Artifact tool schemas (#1680)

**Goal:** the 8 superlite agent types whose frontmatter uses `disallowedTools` (implementer, implementer-haiku, implementer-opus, fixer-sonnet, fixer-sonnet-high, fixer-opus, package-reviewer, checker) also deny `Artifact`, `ArtifactComments` and `ArtifactData`, so an in-process subagent of these types no longer carries the Artifact schema in each request.
**Architecture:** the deny rule lives in each agent file's frontmatter line 6 and applies wherever that type runs. Fleet workers already deny the three names through `fleet.LEAN_DENY` and fleet leads through `lead.deny` in `config/run-configs.json`; neither changes. `tests/scripts/test_agent_mcp_tools.py` pins the exact line and now also checks it against `fleet.LEAN_DENY`.
**Tech stack:** Markdown agent frontmatter, Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issue #1680 and its approved plan (council run `20261209-1228-waste-fix`, section F1).
**Detail:** tests
**Coverage:** off
**Target-min:** 11
**Wave0:** none

Global constraints:
- The three names are appended at the end of each agent's `disallowedTools:` line, in this order: `, Artifact, ArtifactComments, ArtifactData`. Nothing else in any agent file changes.
- #1680 (T1): no change to the launch environment, `fleet_roles.py`, `fleet_lead.py` or `config/run-configs.json`, and no new test file; `fleet.py` changes only in T2, the B508 follow-up.
- The T1 worker verifies with `<abs sl> run_tests --fast tests/scripts/test_agent_mcp_tools.py --task T1`, never the whole suite; the lead runs the unit layer (`sl run_tests --full`, on mxn) and the headless and evals layers once after T1.
- Standing note from main (sl backlog note): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b527-superlite-subagents-with-disallowed/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: the proof runs headless with `CLAUDE_CODE_ENTRYPOINT=t3-code` (because a plain `claude -p` session, with or without stream-json input, offers no Artifact tool, while the same session with that entrypoint does; every measured Artifact-carrying main session in the transcripts is a T3 Code one) - cost if wrong: the proof shows no Artifact loss and the lead asks main.
Ruling: before and after run back to back from two exported plugin trees (`git archive` of the base commit and of HEAD) loaded with `--plugin-dir` and `--setting-sources ""`, the e2e harness's setup, so version, account, project, MCP setup, model and prompt are the same - cost if wrong: one rerun.
Ruling: no docs change (no doc lists the agent deny list; docs/fleet.md:33 names it only as "its agent file's `disallowedTools`") - cost if wrong: one doc line.
Ruling: adjacent fix: T2 takes B508's follow-up (fleet status flags a worker Herdr resumed without its launch argv and names `sl fleet restore`; the fleet.py docstring says a lead's ready workers are left to the lead), since it stays in fleet.py, a file of this batch, and the follow-up names the check (fleet_waits.launch_drift) - cost if wrong: one status line.
Ruling: accept predicted time over target - two small tasks; the final review and tail dominate - cost: none.
LAYERS: unit, headless, evals

```mermaid
flowchart LR
  LD["fleet.LEAN_DENY Artifact names"] --> T["test_agent_mcp_tools DISALLOWED pin"]
  A["agents/*.md disallowedTools line"] --> T
  A --> S["in-process subagent tool list: no Artifact"]
  P["top-level session with Artifact (t3-code entrypoint)"] -->|Agent tool| S
```

## Design

Claude Code builds an in-process subagent's tool list from the parent's tools minus the agent file's `disallowedTools`. The 8 agent types list a deny line but not the Artifact tools, so a subagent of a parent that has Artifact (a T3 Code main session) carries its schema: 58,159 of 81,495 tool-schema characters in the measured implementer. No superlite role publishes artifacts. Append the three names to each line; extend the exact-line pin `DISALLOWED` and assert that every `Artifact*` entry of `fleet.LEAN_DENY` is on it, so the two lists cannot drift.

| File | Responsibility |
|---|---|
| agents/implementer.md, agents/implementer-haiku.md, agents/implementer-opus.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, agents/package-reviewer.md, agents/checker.md | frontmatter deny line gains the three Artifact names |
| tests/scripts/test_agent_mcp_tools.py | pins the new line and its agreement with `fleet.LEAN_DENY` |

```mermaid
flowchart LR
  T1[agent Artifact deny]
  T2[status drift line]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 fleet status flags a worker Herdr res :t2, 0, 305s
  section lane 2
  T1 agent definitions deny the Artifact t :t1, 0, 291s
```

critical path: T2 (5.1 min) · peak width 2 · predicted build 5.1 min · predicted total ≈ 20.2 min (target ✗ 11.0)

## Agents

**Probe entry:** none (frontmatter text; the cases are named tests)

### T1 agent definitions deny the Artifact tools · Complexity 1 (O-1) · Est. context 24k
**Owns:** agents/implementer.md, agents/implementer-haiku.md, agents/implementer-opus.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, agents/package-reviewer.md, agents/checker.md, tests/scripts/test_agent_mcp_tools.py
**Components:** 1
**LOC owned:** 20
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min
**Consumes:** fleet.LEAN_DENY: tuple[str, ...] (existing)
**Produces:** none (frontmatter text and a test)
**Review Focus:** `test_agents_admit_mcp_tools`: each of the 8 files holds the new line exactly once; `test_agents_deny_lean_artifact_tools`: the Artifact names of `fleet.LEAN_DENY` are `("Artifact", "ArtifactComments", "ArtifactData")` and all are on the line
**Test code (verbatim):** in tests/scripts/test_agent_mcp_tools.py. Add `import fleet` after `from pathlib import Path` (tests/scripts/conftest.py puts the scripts folder on the path). Replace the last string of `DISALLOWED` so the constant ends:
```python
              "mcp__t3-code__create_threads, mcp__t3-code__t3_thread_send, mcp__t3-code__t3_thread_send_attachments, "
              "mcp__t3-code__pull_request_merge, mcp__t3-code__watch_pull_request, Artifact, ArtifactComments, ArtifactData")
```
Add after `test_agents_admit_mcp_tools`:
```python
def test_agents_deny_lean_artifact_tools():
    """In-process subagents drop the Artifact schemas fleet workers already deny through LEAN_DENY (#1680)."""
    names = [t.strip() for t in DISALLOWED.split(":", 1)[1].split(",")]
    artifact = tuple(n for n in fleet.LEAN_DENY if n.startswith("Artifact"))
    assert artifact == ("Artifact", "ArtifactComments", "ArtifactData")
    assert [n for n in artifact if n not in names] == []
```
**Steps:** 1 edit the test file as above, 2 run: `test_agents_admit_mcp_tools` FAILS for each agent, 3 append `, Artifact, ArtifactComments, ArtifactData` to line 6 of each of the 8 agent files, 4 run: PASS
**Notes:** line 6 of each agent file is the `disallowedTools:` line; it must equal the new `DISALLOWED` text exactly.

## Fleet status

**Probe entry:** none (needs a fleet state folder and a Herdr double; the cases are named tests)

### T2 fleet status flags a worker Herdr resumed without its launch argv · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_status_drift_b508.py, docs/fleet.md
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min
**Consumes:** fleet_io._drift(pane_id: str, argv: Sequence[str]) -> list[str] | None (existing) · fleet_state.name_of(sd, wid, w) -> str (existing) · worker_backend.of_worker(w) -> str (existing)
**Produces:** none (one more `fleet status` output line and a docstring sentence)
**Review Focus:** state: one Herdr agent listing per status call (#1415 already holds one: reuse it, never one listing per worker); a remote (`machine`) worker, a `layer` worker, a T3 worker, a worker without `launch.argv` and one whose pane is not listed are not checked; `_drift` returning None (cannot tell) prints nothing
**Test code (contracts):** in tests/scripts/test_fleet_status_drift_b508.py; build the fleet state, the Herdr double and the `_drift` swap the way tests/scripts/test_fleet_launch_drift_1587.py does for `fleet wait`, and run `fleet.main(["status", ...])` the way tests/scripts/test_fleet.py runs status.
- `test_status_names_restore_for_a_resumed_worker`: a ready local Herdr worker W1 with `launch.argv` `["claude", "--agent", "superlite:implementer", "--strict-mcp-config"]`, listed by the double with pane `p1`, `_drift` returns `["--strict-mcp-config"]`: status output holds one line `W1 RESUMED (Herdr resumed its session without its launch argv: missing --strict-mcp-config); run sl fleet restore --plan <sd>`.
- `test_status_quiet_when_argv_whole_or_unknown`: `_drift` returning `[]` and then `None`: no `RESUMED` in either output.
- `test_status_skips_remote_and_unlisted_workers`: a worker with `machine` set, and a local one the double does not list: `_drift` is never called (a swap that raises would fail the test), no `RESUMED`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** In `fleet.py`'s `status` branch, after the dead-worker probe loop, for each worker in state `ready` or `busy` that is local (no `machine`), not role `layer`, of backend `herdr` and has `launch.argv`: find its pane id in the same Herdr agent listing the status call already reads (`fs.name_of` gives the name), call `fio._drift(pane, argv)`, and print the line above when the result is a non-empty list. The line text matches fleet_io.py's `fleet wait` RESUMED line without the task label. Module docstring line 44: `sl fleet restore` re-launches every worker and lead of the run after a Herdr restart, each resuming its own Claude session, and leaves a lead's ready workers to that lead; `status` names it after a worker found dead or resumed without its launch argv (#577, #1587). docs/fleet.md line 196 (the Herdr restart bullet): add that `fleet status` prints the same `Wn RESUMED (...)` line. Measured cost (B508): one `launch_drift` call takes 0.062 s on this Mac, so status costs that much more per live local worker; report the status time before and after with 3 workers in the double in the DONE report. Tests in tests/scripts/test_docs_fleet_restore_b508.py must stay green.

## Review Focus

Package Agents: app type config text; categories file, encoding. Cases: the line stays one line, comma-separated with one space, and no agent gains or loses any other tool.

## Proof (lead, after T1)

A top-level session with Artifact dispatches one `superlite:implementer` before and after the edit, same Claude Code version, account, project, MCP setup, model and prompt. Pass: the child's first-request `shape.tools` loses exactly the Artifact entries and no other tool, and the parent's tool list is the same both times. The lead reports the measured size delta in pr-body.md.

Capture: `git archive` of the start SHA and of T1's checkpoint SHA (autocommit is off, so HEAD stays at the start SHA) into two folders; the implementer deny lines of the two copies differ by exactly the three names. Each run: `CLAUDE_CODE_ENTRYPOINT=t3-code claude -p --input-format stream-json --output-format stream-json --verbose --setting-sources "" --plugin-dir <copy> --model haiku --max-turns 4 --allowedTools Agent` in one scratch project outside the worktree, with the fleet and session variables unset. The result line's `session_id` names the parent transcript `<id>.jsonl` in the account's Claude Code projects folder and the child transcripts `<id>/subagents/agent-*.jsonl` beside it; each first `api-request-shape` record's `shape.tools` gives names and schema characters. The baseline child must hold `Artifact`.

Result (2.1.340, both runs): parent 13 tools, 90,202 characters, Artifact present, identical both times. Child `superlite:implementer` before 14 tools, 78,358 characters; after 13 tools, 20,199 characters. Lost: `Artifact` only (58,159 characters, 74 percent); every other tool has the same size. `ArtifactComments` and `ArtifactData` were not offered to either session.

## Self-review

Coverage: the issue's mechanism, test and proof each map to T1 or the proof section. No placeholders. One task, no edges.
