# B486: herdr lookup dedup and test-only helper cuts (#1524, #1525)

**Goal:** cut duplicate herdr code (#1524) and two helpers only tests call (#1525) without changing any documented behaviour.
**Architecture:** four local edits in existing modules: one `_status` helper in herdr_client for four copies of the same status read; fleet_restore and fleet_lead call the herdr session lookups they copied; t3_registry loses `nonce_of`, machine_load loses `agent_trees`, and their tests read the same values another way.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1524 and #1525.
**Detail:** tests
**Wave0:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Behaviour stays the same: every existing test passes unchanged except the test lines a task names.
- Standing note from main, copy into every brief: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests`; any build goes under .build/ of the worktree, never -derivedDataPath outside it. Simulators: append the UDID of each simulator you create to the run's .superlite/simulators.txt (none expected here).

Ruling: no new tests; the existing tests pin the refactored paths (test_herdr_client.py `test_start_agent_ok_and_not_ready`, `test_success_reply_without_result_shape_is_parse_error`; test_fleet_lead_record_577.py `test_lead_records_session`, `test_lead_without_agent_session_still_starts`; test_fleet_restore_577.py `test_recorded_pane_of_another_session_is_not_closed`) - because #1524 is behaviour-preserving - cost if wrong: a regression the full suite misses.
Ruling: fleet_restore drops `_session_of` and calls `herdr_client.session_of` at its three call sites (the issue allows either form; this one removes the function) - cost if wrong: none.
Ruling: machine_load's tests call `ml._sums(procs, ml._roots(procs))`, not `measure()`, because `measure()` returns only the tree count and mean size and the four tests assert per-tree sums - cost if wrong: tests reach two private helpers, as agent_trees did.
Ruling: test_t3_registry's `test_nonce_of` becomes `test_bind_writes_by_thread`, asserting the `by-thread` file is absent before `bind` and holds the nonce after - cost if wrong: none.
Ruling: docs/plans/2026-11-12-machine-memory-admission.md keeps its `agent_trees` text (historical plan, per #1525) - cost if wrong: none.
LAYERS: unit

## Design

#1524 and #1525 ask for cuts only. Evidence (rg across the repo with hidden folders, without .superlite, *.jsonl and bench/tasks, at afca6d2f): `nonce_of` appears only in t3_registry.py:7,113 and test_t3_registry.py:83,86; `agent_trees` only in machine_load.py:110, test_machine_load_560.py:24,28,50,178 and one historical plan; `_session_of` only in fleet_restore.py:93,190,191,231; fleet_lead `_session` only at fleet_lead.py:267. No doc under docs/*.md, skills/, hooks/, agents/ or commands/ names any of them. `hooks/t3-claude-launch` reads `by-thread/<key>` itself, so `bind()` stays.

```mermaid
flowchart LR
  HC["herdr_client: _status, session_of"] --> FR[fleet_restore]
  F["fleet._hc_call"] --> FL[fleet_lead]
  T3[t3_registry] --> T3T[test_t3_registry]
  ML["machine_load: _roots, _sums"] --> MLT[test_machine_load_560]
```

## File structure

- `skills/subagent-driven-development/scripts/herdr_client.py`: `_status(r)` reads `result.agent.agent_status`.
- `skills/subagent-driven-development/scripts/fleet_restore.py`: herdr restart restore; uses `herdr_client.session_of`.
- `skills/subagent-driven-development/scripts/fleet_lead.py`: lead start; uses `fleet._hc_call("agent_session", name)`.
- `skills/subagent-driven-development/scripts/t3_registry.py`: T3 worker registry without `nonce_of`.
- `skills/subagent-driven-development/scripts/machine_load.py`: machine memory gate without `agent_trees`.
- `tests/scripts/test_t3_registry.py`, `tests/scripts/test_machine_load_560.py`: their tests.

```mermaid
flowchart LR
  T1[herdr dedup]
  T2[test-only helper cuts]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 herdr status and session dedup :t1, 0, 241s
  section lane 2
  T2 drop nonce_of and agent_trees :t2, 0, 240s
```

critical path: T1 (4.0 min) · peak width 2 · predicted build 4.0 min · predicted total ≈ 14.9 min

## Herdr (#1524)

**Probe entry:** none (internal refactor; no new entry point)

### T1 herdr status and session dedup · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/herdr_client.py, skills/subagent-driven-development/scripts/fleet_restore.py, skills/subagent-driven-development/scripts/fleet_lead.py
**Components:** 2
**LOC owned:** 25
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (2 components, about 25 LOC, fast tests)
**Consumes:** herdr_client.session_of(agent: object) -> str | None (existing) · fleet._hc_call(name: str, *args: object) -> object (existing)
**Produces:** herdr_client._status(r: object) -> str
**Review Focus:** `test_success_reply_without_result_shape_is_parse_error`: `{"result":{}}` from start_agent still raises HerdrError code "parse"; `test_lead_without_agent_session_still_starts`: a herdr double without `agent_session` still starts the lead with no session recorded
**Test code (verbatim):** none: existing tests pin the behaviour (Ruling above). Run `tests/scripts/test_herdr_client.py tests/scripts/test_herdr_client_restore_577.py tests/scripts/test_fleet_restore_577.py tests/scripts/test_fleet_lead_record_577.py tests/scripts/test_fleet_launch_record_577.py`.
**Steps:**
1. herdr_client.py: add above `start_agent`: `def _status(r: object) -> str:  # result.agent.agent_status; HerdrError("parse") when missing | O(1)` with body `return str(_pick(r, "agent", "agent_status"))  # O(1)`. In `start_agent`, `agent_state`, `prompt` and `wait_state` replace the three lines `_pick(...)`, `status: str = ...`, `return status` with `return _status(r)  # O(1)`.
2. fleet_restore.py: delete `_session_of` (lines 93-99) and call `herdr_client.session_of(...)` at its three call sites (lines 190, 191, 231). Keep the `herdr_client` import and `_client()`.
3. fleet_lead.py: delete `_session` (lines 131-137); at line 267 write `sid = fleet._hc_call("agent_session", name)  # O(1)` and change the next line to `if isinstance(sid, str) and sid:  # O(1)`. Keep `fleet._hc_call` unchanged (test doubles lack `agent_session`).
4. Run the five test files above with `sl run_tests --fast <files> --task T1`: PASS. Then `uv run ruff check` and `uv run ty check` on the three files: clean.

## Test-only helpers (#1525)

**Probe entry:** none (removals only)

### T2 drop nonce_of and agent_trees · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/t3_registry.py, tests/scripts/test_t3_registry.py, skills/subagent-driven-development/scripts/machine_load.py, tests/scripts/test_machine_load_560.py
**Components:** 2
**LOC owned:** 20
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (2 components, about 20 LOC, fast tests)
**Consumes:** machine_load._roots(procs: list[tuple[int, int, int, str]]) -> dict[int, int] (existing) · machine_load._sums(procs: list[tuple[int, int, int, str]], roots: dict[int, int]) -> list[int] (existing) · t3_registry.bind(nonce: str, thread_id: str) -> bool (existing)
**Produces:** none (removes t3_registry.nonce_of and machine_load.agent_trees)
**Review Focus:** `test_bind_writes_by_thread`: no `by-thread/mcp_thr-1` file before `bind(N, "mcp:thr-1")`, the file holds N after; `test_agent_trees_sum_process_trees`: the same procs still give `[3500, 400]`
**Test code (verbatim):**
```python
def test_bind_writes_by_thread():
    _write()
    f = reg.root() / "by-thread" / "mcp_thr-1"
    assert not f.exists()
    reg.bind(N, "mcp:thr-1")
    assert f.read_text().strip() == N
```
**Steps:**
1. t3_registry.py: delete `nonce_of` (lines 113-114) and its blank lines; remove `nonce_of(),` from the docstring's Library list (line 7), keeping the list's other names and line breaks.
2. test_t3_registry.py: replace `test_nonce_of` (lines 81-86) with the test code above.
3. machine_load.py: delete `agent_trees` (lines 110-111) and its blank lines.
4. test_machine_load_560.py: at lines 24, 28, 50 and 178 replace `ml.agent_trees(X)` with `ml._sums(X, ml._roots(X))`; on line 28, where X is a list literal, first bind it to a local `procs` on its own line. Keep the test names and asserted values.
5. Run `sl run_tests --fast tests/scripts/test_t3_registry.py tests/scripts/test_t3_launcher.py tests/scripts/test_t3_client.py tests/scripts/test_machine_load_560.py tests/scripts/test_machine_load_warn_916.py --task T2`: PASS. Then `uv run ruff check` and `uv run ty check` on the four files: clean.

## Review Focus

- Herdr (library): state, protocol. The parse error code and message of `start_agent`, `agent_state`, `prompt` and `wait_state` stay `HerdrError("parse", "expected result.agent.agent_status")`; a herdr double that lacks `agent_session` or raises from it still lets a lead start.
- Test-only helpers (library): state. `bind()` still writes `by-thread/<key>`, which `hooks/t3-claude-launch` reads; `measure()` output unchanged.

## Self-review

Every #1524 and #1525 change maps to T1 or T2; the tasks share no file and have no edge; no placeholders.
