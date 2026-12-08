# T3 opinions and Opus implementer tier (phases 2d and 2e)

**Goal:** `sl opinion` (astra and sol second opinions through T3 Codex threads or `codex exec`) and an Opus implementer tier (`Model: opus`, `routing retry`), as approved in the spec.
**Architecture:** five small `opinion_*` modules behind one CLI `opinion.py`; packet `--full-diff` in `pt_review.py`; tier data in `config/routing.json`, logic in `routing.py`; skill text in uncapped files.
**Tech stack:** Python 3.10+ stdlib scripts under `skills/subagent-driven-development/scripts/` (`S/`), pytest under `tests/scripts/`, bash hooks.
**Spec:** `.superlite/spec-2d2e.md` (sections 9, 10, 11 and Tests of the addendum Max approved on 2026-12-08)
**Detail:** contracts
**Wave0:** none
**Read first:** skills/subagent-driven-development/scripts/t3_client.py (how scripts call t3), tests/scripts/_t3fake.py (the fake t3 helper)

Global constraints:
- Follow the scripts' style: a `# Complexity notation:` block under the module docstring, and a `# O(...)` comment on every code line.
- `uv run ruff check` and `uv run ty check` stay clean; no `# ty: ignore` without a reason.
- Members: `astra` = `gpt-6.2-astra`, `sol` = `gpt-6.2-sol`, reasoning effort `high`. Member timeout 900 s; `cleanup --wait` limit 120 s.
- T3 terminal statuses: `completed`, `failed`, `cancelled`, `interrupted`, `rolled_back`; every other status keeps a record open.
- Record file `.superlite/opinions/threads/<nonce>.json`, keys: `nonce, member, stage, state, opinion_pid, client_pid, thread, created, root, project, ref, sha, tree, head, run, checkpoints`; states `starting, submitted, pending, failed, done`.
- Binaries: `t3_client.binary()` for t3; `SUPERLITE_CODEX_BIN`, else `codex`.
- Never delete a worktree outside `opinion_git.t3_worktrees()` (`$T3CODE_HOME/worktrees`, default the `.t3/worktrees` folder in the home folder), the run root or a folder that holds it, or a branch without the `t3/` prefix.

Ruling: plan detail `contracts` (because the spec's Tests section names every case; cost if wrong: a vaguer test a reviewer must catch).
Ruling: no Wave 0 (because every consumer here has an edge to its producer; cost if wrong: none, stubs would be unused).
Ruling: no task gets `Model: opus` (because the installed superlite 1.9.8 lint still rejects it; cost if wrong: none, D9 keeps Sonnet as default).
Ruling: lint runs against a spec slice without section 12 (because max-core PR #369 ships it; cost if wrong: none).
Ruling: the spec test "a council run folder inside the repository left out of its snapshot" belongs to section 12 and is not built here (cost if wrong: max-core #369 covers it).
Ruling: sequential [chain-536f] - cleanup tests run the real git and record code, the T3 transport uses cleanup's thread lookup, the CLI integrates every module and its doc describes the CLI - the run takes about 28 min longer than a flat graph
Ruling: version: this PR bumps the patch to 1.9.9; `sl release minor` makes 1.10.0 on main after the merge (Max, 2026-12-08).

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | spec sections 9, 10, 11, Tests; section 12 out (max-core #369) |
| Domain and data model | settled | spec 9: record, results and report formats; Global constraints |
| Persistence and migration | settled | new files under `.superlite/opinions/`; nothing migrates |
| Interfaces and contracts | settled | `findings route` report shape (`S/findings.py:183`), `RunRanges.of`, `routing.pick_tier`, `fleet_roles.launch` |
| UI states | n/a | CLI only |
| Concurrency and state ownership | settled | spec 9: one lock, launcher race closed by `starting`/`submitted` states |
| Error handling and recovery | settled | spec 9: skip lines, fallbacks, `t3-stop:` lines, cleanup exit 3 |
| Security and privacy | settled | spec 9 deletion rules plus the run-root guard (Global constraints) |
| Performance and limits | settled | 900 s per member, 120 s cleanup wait, 8 findings, 400 characters per field |
| Observability | settled | stdout lines named in T11 |
| Testing strategy | settled | spec Tests: fake `t3` and fake `codex` binaries, unit tests per module |
| Compatibility | settled | `claude-code`, `fleet-lead` use `codex exec`; `t3` uses T3; three profiles refused |
| Rollout | ruled | Ruling: ships as 1.9.9, then `sl release minor` (because Max chose it; cost if wrong: one more release) |
| Research unknowns | settled | T3 run statuses read from the installed bundle (parent thread, 2026-12-08) |

## Main diagram

```mermaid
flowchart LR
  CLI["opinion.py run/reject/cleanup"] --> RES[opinion_results]
  CLI --> CDX[opinion_codex] --> CODEX["codex exec"]
  CLI --> T3T[opinion_t3] --> REC[opinion_records]
  T3T --> GIT[opinion_git]
  T3T --> T3["t3 thread start --wait"]
  CLI --> CLN[opinion_cleanup] --> REC
  CLN --> GIT
  PKT["pt_review packet --full-diff"] --> CLI
  RT["routing.json + routing.py"] --> DSP["dispatch / fleet spawn --tier opus"]
```

## File structure

- `S/opinion_git.py`: snapshot commit, guard, ref and thread checkout removal.
- `S/opinion_records.py`: record files, lock, launcher.
- `S/opinion_codex.py`: `codex exec` transport.
- `S/opinion_results.py`: members, schema, brief, results, ids, reject, FR report.
- `S/opinion_t3.py`: T3 transport for one member.
- `S/opinion_cleanup.py`: cleanup of open records.
- `S/opinion.py`: CLI.
- `S/pt_review.py`: `--full-diff`.
- `agents/implementer-opus.md`, `config/routing.json`, `S/routing.py`, `S/history.py`, `S/plan_tools.py`: Opus tier.
- `tests/scripts/fixtures/codex/codex`, `tests/scripts/fixtures/t3/t3`: fakes.

## Task graph

```mermaid
flowchart LR
  T1[fakes]
  T2[opinion_git]
  T3[opinion_records]
  T4[opinion_codex]
  T5[opinion_results]
  T6[full diff]
  T7[implementer-opus agent]
  T8[opus lint]
  T9[opinion_cleanup]
  T10[opinion_t3]
  T11[opinion CLI]
  T12[opus routing]
  T13[skill text]
  T14[docs/opinions.md]
  %% taskgraph
  T1 --> T4
  T1 --> T9
  T2 --> T9
  T3 --> T9
  T1 --> T10
  T3 --> T10
  T9 --> T10
  T2 --> T11
  T4 --> T11
  T5 --> T11
  T10 --> T11
  T7 --> T12
  T8 --> T13
  T11 --> T13
  T12 --> T13
  T11 --> T14
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 opinion_git snapshot guard and checko :t2, 0, 323s
  T9 opinion_cleanup open records and thre :t9, 323, 320s
  T10 opinion_t3 one member through a T3 C :t10, 643, 325s
  T11 opinion CLI :t11, 968, 335s
  T14 docs/opinions.md :t14, 1303, 351s
  section lane 2
  T5 opinion_results schema brief results :t5, 0, 315s
  T13 skill text for opinions and the Opus :t13, 1303, 261s
  section lane 3
  T1 fake codex and fake t3 opinion modes :t1, 0, 295s
  T4 opinion_codex codex exec transport :t4, 295, 233s
  section lane 4
  T3 opinion_records records lock and laun :t3, 0, 254s
  section lane 5
  T7 implementer-opus agent and agent list :t7, 0, 247s
  T12 Opus routing tier retry and history :t12, 247, 290s
  section lane 6
  T6 packet --full-diff :t6, 0, 228s
  section lane 7
  T8 Opus lint allow opus refuse fable and :t8, 0, 203s
```

critical path: T2 → T9 → T10 → T11 → T14 (27.6 min) · peak width 7 · predicted build 27.6 min · predicted total ≈ 37.6 min

## Opinion package

**Probe entry:** none (the CLI starts Codex and T3 threads, which a fuzzed call must not do)

### T1 fake codex and fake t3 opinion modes · Complexity 3 · Est. context 40k
**Owns:** tests/scripts/fixtures/t3/t3, tests/scripts/_t3fake.py, tests/scripts/fixtures/codex/codex, tests/scripts/_codexfake.py, tests/scripts/test_opinion_fakes.py
**Components:** 2
**LOC owned:** 220
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none
**Produces:** _codexfake.install(tmp_path: Path, monkeypatch: Any) -> CodexWorld · CodexWorld.calls() -> list[dict[str, Any]] · T3World.add_thread(project_root: str, title: str) -> str
  e.g. CodexWorld.calls() -> [{"argv": ["exec", "-m", "gpt-6.2-sol", "-o", "/t/out.json", "-"], "stdin": "brief"}]
  e.g. T3World.add_thread("/r", "lead") -> "thr-1"
**Review Focus:** state (fake state file), file (worktree creation)
**Test code:** named tests in `test_opinion_fakes.py`:
- `test_fake_t3_wait_prints_output`: `thread start <root> - --title "sl opinion plan astra 0123456789abcdef" --provider codex --model gpt-6.2-astra --wait --json` with `FAKE_T3_OUTPUT='{"verdict":"CHANGES","findings":[]}'` exits 0, stdout JSON has `output == {"verdict":"CHANGES","findings":[]}` and `status == "completed"`; `thread list` shows the thread `completed`.
- `test_fake_t3_output_by_title_word`: `FAKE_T3_OUTPUT_SOL` set, title holds `sol`: that output wins over `FAKE_T3_OUTPUT`.
- `test_fake_t3_worktree_creates_branch`: git repo with one commit, `T3CODE_HOME=<tmp>/t3home`, `--worktree <sha>`: `thread show` has `worktreePath == <tmp>/t3home/worktrees/<repo name>/t3-fake-1` (exists) and `branch == "t3/fake-1"` (listed by `git branch --list t3/fake-1`).
- `test_fake_t3_no_thread`: `FAKE_T3_NO_THREAD=1`: exit 1, stderr holds `No thread was created`, `thread list` is `[]`.
- `test_fake_t3_wait_fail_ends_failed`: `FAKE_T3_WAIT=fail`: exit 1, thread status `failed`.
- `test_fake_t3_wait_ask_exits_2`: `FAKE_T3_WAIT=ask`: exit 2, status `waiting`.
- `test_fake_t3_end_status`: `FAKE_T3_END_STATUS=cancelled`: exit 0, status `cancelled`.
- `test_fake_codex_writes_output_file`: `exec -m gpt-6.2-sol ... -o <out> -` with `FAKE_CODEX_OUTPUT_SOL='{"verdict":"APPROVED","findings":[]}'`, stdin `brief`: `<out>` holds that JSON; `calls()[0]["stdin"] == "brief"`.
- `test_fake_codex_exit`: `FAKE_CODEX_EXIT=1`, `FAKE_CODEX_STDERR="error: not logged in"`: exit 1 with that stderr, no output file.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (also the existing `tests/scripts/test_t3_*.py`)
**Notes:** fake t3 `thread start` gains value options `--worktree`, `--branch`, `--output-schema` and flags `--wait`, `--json`. `--worktree REF`: `git -C <project root> worktree add -q -b t3/fake-<n> <${T3CODE_HOME:-$HOME/.t3}>/worktrees/<basename root>/t3-fake-<n> REF`; a git failure dies `error: No thread was created: <git stderr line>` (exit 1) with no thread saved. Without it `worktreePath` and `branch` are null. `FAKE_T3_NO_THREAD=1` dies before any thread. `--wait` saves the thread as `running` first, sleeps `FAKE_T3_WAIT_DELAY` seconds (default 0), then per `FAKE_T3_WAIT`: `done` (default) sets `FAKE_T3_END_STATUS` (default `completed`) and prints `{"threadId","runId","status","reply","output"}`; `fail` sets `failed`, exit 1; `ask` sets `waiting`, `pendingRequestCount` 1, exit 2; `hang` sleeps 3600 s. `output`: env `FAKE_T3_OUTPUT_<WORD>` for the first title word (uppercased) that has one, else `FAKE_T3_OUTPUT`, else `{"verdict":"APPROVE","findings":[]}`. `thread show` and `thread list` rows add `projectId`, `title`, `worktreePath`, `branch`. `_t3fake.install` also clears `FAKE_T3_NO_THREAD`, `FAKE_T3_WAIT`, `FAKE_T3_END_STATUS`, `FAKE_T3_OUTPUT`, `FAKE_T3_WAIT_DELAY` (not `T3CODE_HOME`: `t3_accounts` reads it). Fake codex (python3 script): logs `{"argv","stdin"}` per call to `$FAKE_CODEX_LOG`; `FAKE_CODEX_HANG=1` sleeps 3600 s after logging; `FAKE_CODEX_EXIT=N` writes `FAKE_CODEX_STDERR` (default `error: fake codex failure`) and exits N; else writes `FAKE_CODEX_OUTPUT_ASTRA` (when `-m` holds `astra`), `FAKE_CODEX_OUTPUT_SOL` (holds `sol`), else `FAKE_CODEX_OUTPUT`, else `{"verdict":"APPROVE","findings":[]}` to the `-o` file. `_codexfake.install` sets `SUPERLITE_CODEX_BIN` and `FAKE_CODEX_LOG`, clears the other `FAKE_CODEX_*` variables.

### T2 opinion_git: snapshot, guard and checkout removal · Complexity 6 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/opinion_git.py, tests/scripts/test_opinion_git.py
**Components:** 2
**LOC owned:** 330
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none
**Produces:** opinion_git.SnapshotError(Exception) · opinion_git.state_excludes(root: Path, sd: Path) -> list[str] · opinion_git.tree_of(root: Path, sd: Path, index: Path) -> str · opinion_git.snapshot(root: Path, sd: Path, nonce: str) -> dict[str, str] · opinion_git.delete_ref(root: Path, ref: str) -> None · opinion_git.checkpoint_refs(root: Path, run: str) -> dict[str, str] · opinion_git.guard(root: Path, sd: Path, rec: dict[str, Any]) -> list[str] · opinion_git.t3_worktrees() -> Path · opinion_git.drop_thread_checkout(repo: Path, worktree: str | None, branch: str | None, protect: Sequence[Path] = ()) -> list[str]
  e.g. state_excludes(Path("/r"), Path("/r/app/.superlite")) -> [":(exclude)app/.superlite"]
  e.g. snapshot(Path("/r"), Path("/r/.superlite"), "0123456789abcdef") -> {"sha": "<40 hex>", "tree": "<40 hex>", "head": "<40 hex>", "ref": "refs/superlite/opinion/0123456789abcdef"}
  e.g. guard(root, sd, {"member": "sol", "head": h, "tree": t, "run": "r1", "checkpoints": {}}) -> ["opinion: sol changed the checkout: a.txt"]
  e.g. drop_thread_checkout(Path("/r"), "/elsewhere/wt", "feature") -> ["opinion: kept worktree /elsewhere/wt (not under <t3 worktrees>)", "opinion: kept branch feature (not a t3/ branch)"]
**Review Focus:** file (deletion guards), state (real index untouched), encoding (paths with spaces)
**Test code:** named tests in `test_opinion_git.py` (each builds a temp repo):
- `test_snapshot_keeps_dirty_and_untracked_skips_state`: committed `a.txt` "one", worktree `a.txt` "two", untracked `b.txt`, `.superlite/x.json`: the snapshot tree has `a.txt` "two" and `b.txt`, no `.superlite`; `git diff --cached --name-only` is the same before and after; the ref resolves to `sha`, whose parent is `head`.
- `test_monorepo_state_folder_left_out`: sd `<root>/app/.superlite`: `app/src.py` in the tree, `app/.superlite` not.
- `test_state_folder_outside_repo_has_no_exclude`: `state_excludes(root, <tmp>/other/.superlite) == []`.
- `test_two_snapshots_use_separate_indexes`: two nonces in two threads both succeed; no `index-*` file left in `sd/opinions`.
- `test_snapshot_outside_repo_raises`: a folder without git raises `SnapshotError`; no ref, no index file.
- `test_guard_clean_then_changed_dirty_file`: `guard` right after `snapshot` is `[]`; after rewriting dirty `a.txt` it is `["opinion: sol changed the checkout: a.txt"]`.
- `test_guard_head_moved`: a commit after the snapshot gives `["checkout unverified: sol"]`.
- `test_guard_ignores_other_runs_and_opinion_refs`: new `refs/superlite/other/T1` and `refs/superlite/opinion/x` give `[]`.
- `test_guard_reports_changed_checkpoint`: moving `refs/superlite/r1/T1` after the snapshot gives one line naming `refs/superlite/r1/T1`.
- `test_drop_keeps_outside_and_non_t3`: worktree outside `t3_worktrees()` and branch `feature`: both kept, two kept lines.
- `test_drop_removes_t3_worktree_and_branch`: `T3CODE_HOME=<tmp>/t3home`, worktree `<tmp>/t3home/worktrees/r/t3-x` on `t3/x`: both gone, `[]`.
- `test_drop_keeps_protected_root`: the worktree path equals a `protect` path (or holds one): kept.
- `test_delete_ref_refuses_foreign_ref`: `delete_ref(root, "refs/heads/main")` raises `ValueError`; a missing opinion ref is no error.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `tree_of`: `GIT_INDEX_FILE=<index>`, `read-tree HEAD`, `add -A -- . <excludes>`, `write-tree`; the index file removed in a `finally`. `snapshot` uses `sd/opinions/index-<nonce>`, `commit-tree <tree> -p HEAD -m "sl opinion snapshot <nonce>"`, `update-ref`. Excludes come from the state folder relative to `git rev-parse --show-toplevel`. `guard` compares `HEAD` with `rec["head"]` first (moved: only the unverified line), then `tree_of` (index `sd/opinions/index-guard-<nonce>`) against `rec["tree"]` with `diff-tree -r --name-only`, then `checkpoint_refs(root, rec["run"])` against `rec["checkpoints"]`; all paths sorted in one line joined by `, `. `drop_thread_checkout`: `git -C repo worktree remove --force`, then `git -C repo branch -D`.

### T3 opinion_records: records, lock and launcher · Complexity 5 · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/opinion_records.py, tests/scripts/test_opinion_records.py
**Components:** 1
**LOC owned:** 220
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** t3_registry.new_nonce() -> str (existing)
**Produces:** opinion_records.OPEN: tuple[str, ...] · opinion_records.locked(sd: Path) -> Iterator[None] · opinion_records.path(sd: Path, nonce: str) -> Path · opinion_records.claim(sd: Path, member: str, stage: str, fields: dict[str, Any]) -> dict[str, Any] | None · opinion_records.load(sd: Path, nonce: str) -> dict[str, Any] | None · opinion_records.update(sd: Path, nonce: str, **fields: Any) -> dict[str, Any] · opinion_records.open_records(sd: Path) -> list[dict[str, Any]] · opinion_records.pid_alive(pid: object) -> bool · opinion_records.launch(sd: Path, nonce: str, argv: Sequence[str]) -> int
  e.g. claim(sd, "sol", "review", {"root": "/r", "project": "p1"}) -> {"nonce": "0123456789abcdef", "member": "sol", "stage": "review", "state": "starting", "opinion_pid": 4242, "client_pid": None, "thread": None, "created": 1765190000.0, "root": "/r", "project": "p1"}
  e.g. claim(sd, "sol", "review", {}) -> None (while that record is starting, submitted or pending)
  e.g. open_records(sd) -> [{"nonce": "0123456789abcdef", "member": "sol", "state": "pending", "thread": "thr-1"}]
**Review Focus:** state (lock, launcher race), concurrency
**Test code:** named tests in `test_opinion_records.py`:
- `test_claim_writes_starting_record`: the record file exists with `state == "starting"`, `opinion_pid == os.getpid()` and the given fields.
- `test_second_claim_skipped_while_open`: after `update(..., state="submitted")`, `claim` for `sol` is `None`, for `astra` a record.
- `test_claim_again_after_done`: after `state="done"` a new `sol` claim succeeds.
- `test_launch_exits_when_record_closed`: record `failed`: `launch` returns 0 and the argv (`python -c` writing a marker file) never ran.
- `test_launch_marks_submitted_and_execs`: a subprocess runs `launch` with an argv that prints its pid: the record has `state == "submitted"` and `client_pid` equal to that pid.
- `test_update_under_lock_from_threads`: 20 threads each set their own field: all 20 present.
- `test_pid_alive`: own pid True; a reaped child's pid False; `None` and `"x"` False.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** lock file `sd/opinions/lock` with `fcntl.flock` (as `fleet_state.locked`); writes go to a temp file then `os.replace`. `OPEN = ("starting", "submitted", "pending")`. `launch`: under the lock, a record not in `starting` (or missing) returns 0; else write `client_pid = os.getpid()` and `state = "submitted"`, release, `os.execvp(argv[0], list(argv))`.

### T4 opinion_codex: codex exec transport · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/opinion_codex.py, tests/scripts/test_opinion_codex.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** CodexWorld.calls() -> list[dict[str, Any]] (T1)
**Produces:** opinion_codex.binary() -> str · opinion_codex.argv(model: str, schema: Path, out: Path, checkout: Path) -> list[str] · opinion_codex.ask(model: str, brief: str, schema: Path, out: Path, checkout: Path, timeout: float = 900.0) -> tuple[object | None, str]
  e.g. argv("gpt-6.2-sol", Path("/s/schema-review.json"), Path("/s/out-sol.json"), Path("/r")) -> ["codex", "exec", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=high", "-s", "read-only", "--ephemeral", "--skip-git-repo-check", "--output-schema", "/s/schema-review.json", "-o", "/s/out-sol.json", "-C", "/r", "-"]
  e.g. ask(...) -> ({"verdict": "APPROVE", "findings": []}, "")
  e.g. ask(...) -> (None, "timed out after 900 s")
**Review Focus:** state (process kill on timeout), protocol (argv)
**Test code:** named tests in `test_opinion_codex.py` (fake codex via `_codexfake.install`):
- `test_argv_exact`: the `argv` example above, with `binary()` as element 0.
- `test_ask_returns_output_and_sends_brief_on_stdin`: returns the fake's JSON and `""`; `calls()[0]["stdin"]` is the brief.
- `test_ask_missing_binary`: `SUPERLITE_CODEX_BIN=<tmp>/none` gives `(None, "codex not found")`.
- `test_ask_exit_gives_first_stderr_line`: `FAKE_CODEX_EXIT=1`, `FAKE_CODEX_STDERR="error: not logged in"` gives `(None, "error: not logged in")`.
- `test_ask_timeout_kills_process`: `FAKE_CODEX_HANG=1`, `timeout=1` gives `(None, "timed out after 1 s")` and the process group is gone.
- `test_ask_malformed_output`: `FAKE_CODEX_OUTPUT="not json"` gives `(None, "malformed output: ...")`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `start_new_session=True`; on timeout `os.killpg` with SIGKILL, then wait. Timeout text uses `int(timeout)`.

### T5 opinion_results: schema, brief, results and reject · Complexity 5 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/opinion_results.py, tests/scripts/test_opinion_results.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none
**Produces:** opinion_results.MEMBERS: dict[str, str] · opinion_results.TIER_RULES: str · opinion_results.schema(stage: str) -> dict[str, Any] · opinion_results.write_schema(sd: Path, stage: str) -> Path · opinion_results.check_output(stage: str, obj: object) -> dict[str, Any] · opinion_results.brief(stage: str, root: Path, inputs: Sequence[Path]) -> str · opinion_results.rel_file(file: str, root: Path, worktree: str | None) -> str · opinion_results.next_run(sd: Path, stage: str) -> int · opinion_results.write_results(sd: Path, stage: str, n: int, input_path: Path, members: Mapping[str, Mapping[str, Any]]) -> Path · opinion_results.write_fr(sd: Path, rnd: int) -> Path | None · opinion_results.reject(sd: Path, fid: str, why: str) -> Path
  e.g. check_output("plan", {"verdict": "CHANGES", "findings": [{"file": "a.py", "line": 3, "quote": "x = 1", "problem": "p", "fix": "f", "severity": "should"}]}) -> the same dict
  e.g. rel_file("/h/.t3/worktrees/r/t3-1/src/a.py", Path("/r"), "/h/.t3/worktrees/r/t3-1") -> "src/a.py"
  e.g. write_results(sd, "plan", 1, Path("/r/.superlite/opinions/plan-1.md"), {"astra": {"status": "ok", "why": "", "verdict": "CHANGES", "findings": [f]}, "sol": {"status": "skipped", "why": "timed out after 900 s", "verdict": "", "findings": []}}) -> Path("/r/.superlite/opinions/plan-1.json"), whose astra finding has "id": "plan-1-astra-1" and each member "rejected": []
  e.g. write_fr(sd, 2) -> Path("/r/.superlite/opinions/FR2-sol.json") holding {"label": "FR2-sol", "findings": [{"file", "line", "quote", "problem", "fix", "tier"}]}
**Review Focus:** encoding (JSON, paths), state (stable ids)
**Test code:** named tests in `test_opinion_results.py`:
- `test_schema_caps`: `schema("plan")` requires `verdict` (enum `APPROVE`, `CHANGES`) and `findings` (`maxItems` 8), each field `maxLength` 400, `severity` enum `blocker`, `should`, `nit`; `schema("review")` has verdict enum `APPROVED`, `CHANGES_REQUESTED` and integer `tier` 1 to 3; both set `additionalProperties: false` and list every property in `required`.
- `test_check_output_rejects`: 9 findings gives `ValueError("malformed output: 9 findings, at most 8")`; a 401-character `problem` gives `ValueError("malformed output: findings[0].problem over 400 characters")`; a missing `verdict`, a string `line` and a non-dict each raise `ValueError` starting `malformed output:`.
- `test_brief_plan_and_review`: the plan brief names the plan copy's absolute path, `read-only`, `relative to` the root and the plan rubric words `smaller alternative` and `no test`; the review brief names both inputs, `FAST PATH` and holds `TIER_RULES`.
- `test_tier_rules_match_final_reviewer`: every line of `TIER_RULES` appears in `agents/final-reviewer.md`.
- `test_rel_file`: the example above; `/r/src/a.py` and `src/a.py` both give `src/a.py`.
- `test_next_run_counts_copies_and_results`: with `plan-1.json` and `plan-2.md` present, `next_run(sd, "plan") == 3`.
- `test_ids_stable_across_runs_and_rejects`: results 1 and 2 hold `plan-1-astra-1`, `plan-2-astra-1`; rejecting `plan-1-astra-1` then `plan-1-astra-2` moves both to `rejected` with their `why`, and `plan-1-astra-3` keeps its id.
- `test_reject_unknown_and_twice`: unknown id raises `KeyError`, a second reject of the same id `ValueError`.
- `test_fr_report_shape_and_reject_rewrite`: review round 2 with two sol findings writes `FR2-sol.json` with label `FR2-sol` and both; `reject(sd, "review-2-sol-1", "wrong")` rewrites it with one; `findings.collect([str(fr)], root)` reads it.
- `test_fr_none_when_sol_skipped`: sol `skipped` gives `write_fr(...) is None` and no file.
- `test_write_results_refuses_overwrite`: a second `write_results` for `plan-1` raises `FileExistsError`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `MEMBERS = {"astra": "gpt-6.2-astra", "sol": "gpt-6.2-sol"}`. Brief opening: "You give a second opinion for a superlite run. Read-only: do not edit, create or delete any file, and run no command that changes the repository." Then the root line, the stage rubric (spec 9 "Brief"), and "Answer with JSON matching the schema: verdict and at most 8 findings, each field at most 400 characters; quote is the exact text of the line as it is now." `TIER_RULES`: the tier lines that follow "Tier N routes the fix:" in `agents/final-reviewer.md`, copied. Results files `sd/opinions/<stage>-<n>.json`; `write_results` adds `id` to each finding and `rejected: []`; `reject` adds `why` to the moved finding.

### T6 packet --full-diff · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_packet_full_diff.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none
**Produces:** pt_review.full_diff(root: Path, base: str | None, ranges: RunRanges | None = None, extra: Sequence[str] = ()) -> str · plan_tools packet --full-diff writes <packet folder>/review-full.diff
  e.g. full_diff(root, base) -> "diff --git a/a.py b/a.py\n...@@ -1 +1 @@\n-old\n+new\n"
**Review Focus:** encoding (long lines kept whole), file (written next to the packet)
**Test code:** named tests in `test_packet_full_diff.py` (packet built as the existing packet tests do):
- `test_full_diff_only_when_asked`: `packet` without `--full-diff` leaves no `review-full.diff`; with it the file exists next to `--out`.
- `test_full_diff_keeps_long_deleted_line`: a removed line of 1000 `x` is clipped in the packet but whole in `review-full.diff`.
- `test_full_diff_moved_file_after_fast_forward`: the setup of `test_packet_fast_forward.py`: the moved file's hunk in `review-full.diff` equals `git diff -U3 <RunRanges.of(f)> -- f`.
- `test_full_diff_lists_201st_untracked_file`: an `--inline` packet with 201 untracked files: all 201 names appear in `review-full.diff`, the spec and `--out` do not.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** same enumeration as `changed_diffs`: changed files from `git diff --name-only -z <rr.rng>`, each with `git diff -U3 <rr.of(f)> -- f`, no `clip_diff_lines`; then every `untracked_files(root, inputs)` file (no `MAX_UNTRACKED` cap) through `_new_file(root, f, "-U3")`. `cmd_packet` writes it from the `ranges` it already resolves; no stdout line.

## Opus tier package

**Probe entry:** none (routing has no one-argument entry; its cases are named tests)

### T7 implementer-opus agent and agent lists · Complexity 2 · Est. context 30k
**Owns:** agents/implementer-opus.md, hooks/block-coordinator-edits, README.md, tests/e2e/test_headless.py, tests/scripts/test_agent_mcp_tools.py, tests/scripts/test_guard_fleet_agents.py, tests/scripts/test_prime_root.py, tests/scripts/test_run_tests_wait.py, tests/scripts/test_implementer_wait_cue_b36.py, tests/scripts/test_implementer_seam_rule.py, tests/scripts/test_foreground_verify_rule.py, tests/scripts/test_implementer_red_run_b59.py, tests/scripts/test_docs_941_implementer.py, tests/scripts/test_docs_607_agents.py, tests/scripts/test_docs_contract.py, tests/scripts/test_implementer_opus_agent.py
**Components:** 2
**LOC owned:** 60
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Consumes:** none
**Produces:** agents/implementer-opus.md (agent superlite:implementer-opus, model opus, effort medium)
**Review Focus:** none
**Test code:** `tests/scripts/test_implementer_opus_agent.py`: `test_opus_agent_matches_implementer`: the text after the frontmatter equals `agents/implementer.md`'s; the frontmatter has `name: implementer-opus`, `model: opus`, `effort: medium` and the same `disallowedTools` line. Existing tests below pass with the new entries.
**Steps:** 1 write the test, 2 run: FAIL, 3 edit, 4 run: PASS (`tests/scripts/test_implementer_opus_agent.py tests/scripts/test_guard_fleet_agents.py tests/scripts/test_block_coordinator_edits.py` and the list files)
**Notes:** exact edits. (1) `agents/implementer-opus.md` is `agents/implementer.md` with frontmatter `name: implementer-opus`, `description: Implements one hard plan task (Model: opus, or a retry after a Sonnet failure). Primed with the shared rules first (READY), then sent its task by message. Stays idle after DONE for reuse.`, `model: opus`, `effort: medium`. (2) `hooks/block-coordinator-edits` line 16: `(implementer, implementer-haiku, implementer-opus,`; after line 624 add `        implementer-opus) frole="implementer --tier opus" ;;`. (3) `README.md` line 121: `` (`implementer`, `implementer-haiku`, `implementer-opus`, `` . (4) Add `implementer-opus` (with `.md` or the `agents/` prefix where the neighbours have it) right after each `implementer-haiku` entry in: `tests/e2e/test_headless.py:9`, `test_agent_mcp_tools.py:7`, `test_prime_root.py:12`, `test_run_tests_wait.py:75`, `test_implementer_wait_cue_b36.py:15,21`, `test_implementer_seam_rule.py:13`, `test_foreground_verify_rule.py:56`, `test_implementer_red_run_b59.py:8`, `test_docs_941_implementer.py:13`, `test_docs_607_agents.py:11`, `test_docs_contract.py:26`. (5) `test_guard_fleet_agents.py` after line 19: `    ("superlite:implementer-opus", "sl fleet spawn --role implementer --tier opus"),`.

### T8 Opus lint: allow opus, refuse fable and opus on mechanical · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_0_3_1_scripts.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Consumes:** none
**Produces:** plan_tools lint OPUS-TASK lines
  e.g. "OPUS-TASK: T1 uses Model: opus but is Kind: mechanical; a mechanical task runs on haiku or sonnet"
  e.g. "OPUS-TASK: T1 uses Model: fable; Fable cost 4.2x Sonnet on replayed tasks and passed no more hidden tests, implementer-models 2026-12-08"
**Review Focus:** none
**Test code:** replace `test_lint_opus_task_flagged_unless_draft` in `tests/scripts/test_0_3_1_scripts.py` with:
- `test_lint_opus_allowed_on_design_task`: T1 `**Model:** opus` (design): `OPUS-TASK` not in stdout.
- `test_lint_opus_refused_on_mechanical`: T1 `**Model:** opus` plus `**Kind:** mechanical`: return code 1 and the first example line in stdout.
- `test_lint_fable_refused`: T1 `**Model:** fable`: return code 1 and the second example line in stdout; with T1 draft, no `OPUS-TASK`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit, 4 run: PASS
**Notes:** in `plan_tools.py` replace the loop after `# no Opus implementers (approved tasks only)` (line 3184): for each non-draft task, `model = t.explicit_features.get("model") or ""`; `fable` gives the second line; `opus` with `explicit_features.get("kind") == "mechanical"` gives the first; any other opus passes. Change the comment to `# Model: opus only on design tasks, never fable (D9)`.

## Opinion package, second wave

### T9 opinion_cleanup: open records and thread lookup · Complexity 6 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/opinion_cleanup.py, tests/scripts/test_opinion_cleanup.py
**Components:** 2
**LOC owned:** 320
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** opinion_records.open_records(sd: Path) -> list[dict[str, Any]] (T3) · opinion_records.claim(sd: Path, member: str, stage: str, fields: dict[str, Any]) -> dict[str, Any] | None (T3) · opinion_git.guard(root: Path, sd: Path, rec: dict[str, Any]) -> list[str] (T2) · opinion_git.drop_thread_checkout(repo: Path, worktree: str | None, branch: str | None, protect: Sequence[Path] = ()) -> list[str] (T2) · CodexWorld.calls() -> list[dict[str, Any]] (T1) · t3_client.thread_list(project: str) -> list[dict[str, Any]] (existing) · t3_client.thread_show(thread: str, messages: int = 3) -> dict[str, Any] (existing)
**Produces:** opinion_cleanup.TERMINAL: frozenset[str] · opinion_cleanup.stop_line(thread: str) -> str · opinion_cleanup.pending_line(member: str, nonce: str) -> str · opinion_cleanup.find_thread(project: str, nonce: str) -> dict[str, Any] | None · opinion_cleanup.clean_one(sd: Path, rec: dict[str, Any]) -> tuple[bool, list[str]] · opinion_cleanup.cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0) -> tuple[int, list[str]]
  e.g. stop_line("thr-2") -> "t3-stop: call t3_thread_interrupt threadId=thr-2 stop=true"
  e.g. pending_line("sol", "0123456789abcdef") -> "t3-stop: pending sol nonce 0123456789abcdef"
  e.g. find_thread("proj-1", "0123456789abcdef") -> {"threadId": "thr-2", "title": "sl opinion review sol 0123456789abcdef", "status": "running", "worktreePath": "/t/t3home/worktrees/r/t3-fake-2", "branch": "t3/fake-2"}
  e.g. clean_one(sd, rec) -> (False, ["opinion: sol thread thr-2 is queued"])
  e.g. cleanup(sd, wait=True, limit_s=1) -> (3, ["still running: sol thr-2"])
**Review Focus:** state (record transitions), file (deletion only through `drop_thread_checkout`), concurrency
**Test code:** named tests in `test_opinion_cleanup.py` (fake t3 via `_t3fake.install`, `T3CODE_HOME` in tmp, a temp git repo as project root, records written with `opinion_records.claim` and `update`):
- `test_terminal_statuses`: `TERMINAL == {"completed", "failed", "cancelled", "interrupted", "rolled_back"}`.
- `test_completed_thread_cleaned`: a fake thread started with `--worktree <sha> --wait`, record `pending` with its id and an existing `refs/superlite/opinion/<nonce>`: `cleanup(sd) == (0, [])`; worktree folder, `t3/fake-1` branch and ref gone; record `done`.
- `test_failed_cancelled_rolled_back_threads_cleaned`: the same with end status `failed` (`FAKE_T3_WAIT=fail`), `cancelled`, `rolled_back`: each record `done`.
- `test_queued_thread_keeps_record`: status set to `queued` (`T3World.set_thread`): record stays `pending`; lines `["opinion: sol thread thr-1 is queued"]`.
- `test_dead_starting_record_closed`: `starting` with the pid of a reaped child: record `failed`, ref deleted.
- `test_submitted_kept_while_client_lives`: `client_pid = os.getpid()`: unchanged.
- `test_submitted_closed_when_client_dead_and_no_thread`: dead `client_pid`, no listed thread: `failed`, ref deleted.
- `test_submitted_listed_thread_turns_pending`: dead client, a running thread whose title holds the nonce: record `pending` with its id; lines hold `stop_line(id)`.
- `test_wait_exits_3_while_running`: running thread, `cleanup(sd, wait=True, limit_s=1) == (3, [..., "still running: sol thr-1"])`.
- `test_only_limits_to_given_nonces`: two open records, `only={nonce_a}`: the other untouched.
- `test_guard_only_for_review_stage`: `opinion_git.guard` monkeypatched to return `["opinion: sol changed the checkout: a.txt"]`: a review record's cleanup lines hold it; a plan record never calls it.
- `test_worktree_outside_t3_worktrees_kept`: thread `worktreePath` set to a folder outside `T3CODE_HOME`: folder kept, kept line printed, record `done`.
- `test_list_failure_keeps_record`: `FAKE_T3_FAIL="thread list"`: the `submitted` record is unchanged and one line names the failure.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `clean_one`, per state (spec 9 "Cleanup of one record"): `starting`: dead `opinion_pid` closes it (`failed`, `delete_ref`). `submitted`: live `client_pid` keeps it; dead: `find_thread`; none closes it; found sets `pending` and `thread`. `pending`: `thread_show(id, 0)["thread"]["status"]` in `TERMINAL`: run `guard` (stage `review` only), `drop_thread_checkout(Path(rec["root"]), worktreePath, branch, protect=[Path(rec["root"])])`, `delete_ref`, state `done`; else line `opinion: <member> thread <id> is <status>`. A record that gains its id while its thread is not terminal adds `stop_line(id)`. `find_thread`: the row of `thread_list(project)` whose `title` holds the nonce. `cleanup`: `open_records`, filtered by `only`; with `wait` it repeats every 2 s until all are done or `limit_s` passed, each line printed once, then `still running: <member> <thread or nonce>` per open record and exit code 3.

### T10 opinion_t3: one member through a T3 Codex thread · Complexity 7 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/opinion_t3.py, tests/scripts/test_opinion_t3.py
**Components:** 2
**LOC owned:** 340
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** opinion_records.claim(sd: Path, member: str, stage: str, fields: dict[str, Any]) -> dict[str, Any] | None (T3) · opinion_records.open_records(sd: Path) -> list[dict[str, Any]] (T3) · opinion_cleanup.find_thread(project: str, nonce: str) -> dict[str, Any] | None (T9) · opinion_cleanup.stop_line(thread: str) -> str (T9) · opinion_cleanup.pending_line(member: str, nonce: str) -> str (T9) · T3World.add_thread(project_root: str, title: str) -> str (T1) · t3_client.binary() -> str (existing) · t3_registry.entries() -> list[dict[str, Any]] (existing) · t3_accounts.settings_path() -> Path (existing)
**Produces:** opinion_t3.codex_instance(settings: Path | None = None) -> str | None · opinion_t3.calling_project() -> str | None · opinion_t3.fleet_owned(project: str) -> bool · opinion_t3.start_argv(project: str, title: str, instance: str, model: str, sha: str, schema: Path) -> list[str] · opinion_t3.ask(sd: Path, rec: dict[str, Any], brief: str, schema: Path, instance: str, model: str, timeout: float = 900.0) -> dict[str, Any]
  e.g. codex_instance() -> "codex"
  e.g. calling_project() -> "proj-1"
  e.g. start_argv("p1", "sl opinion review sol 0123456789abcdef", "codex", "gpt-6.2-sol", "<40 hex>", Path("/r/.superlite/opinions/schema-review.json")) -> ["t3", "thread", "start", "p1", "-", "--title", "sl opinion review sol 0123456789abcdef", "--provider", "codex", "--model", "gpt-6.2-sol", "--option", "reasoningEffort=high", "--worktree", "<40 hex>", "--output-schema", "/r/.superlite/opinions/schema-review.json", "--wait", "--json"]
  e.g. ask(...) -> {"status": "ok", "output": {"verdict": "APPROVED", "findings": []}, "why": "", "thread": "thr-2", "worktree": "/t/t3home/worktrees/r/t3-fake-2", "lines": []}
  e.g. ask(...) -> {"status": "skipped", "output": None, "why": "timed out after 900 s", "thread": "thr-2", "worktree": None, "lines": ["t3-stop: call t3_thread_interrupt threadId=thr-2 stop=true"]}
  e.g. ask(...) -> {"status": "fallback", "output": None, "why": "No thread was created", "thread": None, "worktree": None, "lines": []}
**Review Focus:** state (launcher race, record transitions), protocol (exact argv, exit codes 0, 1, 2), concurrency (two members at once)
**Test code:** named tests in `test_opinion_t3.py` (fake t3, `T3CODE_HOME` in tmp, temp git repo added as a fake project; `rec` from `opinion_records.claim` with `root`, `project`, `ref` and `sha` = HEAD):
- `test_start_argv_exact`: the example above with `t3_client.binary()` first.
- `test_codex_instance`: settings with `{"providerInstances": {"codex": {"driver": "codex", "enabled": true}}}` give `"codex"`; `enabled: false` or a missing file give `None`.
- `test_calling_project`: `T3CODE_THREAD_ID` = a thread from `T3World.add_thread(root, "lead")` gives that project id; unset gives `None`.
- `test_fleet_owned`: a `t3_registry.write` entry whose meta `project` is `p1`: `fleet_owned("p1")` True, `"p2"` False.
- `test_ask_ok`: status `ok`, the fake output, the thread's `worktreePath`; the record is `pending` with the thread id and a `client_pid`; the start call holds `--worktree` with a 40-hex sha.
- `test_ask_id_found_by_title_after_client_died`: `FAKE_T3_WAIT=hang`, `timeout=1`: the client is killed, the record has the thread id, lines `[stop_line(id)]`, status `skipped`, why `timed out after 1 s`.
- `test_ask_unknown_id_prints_nonce_line`: as above with `find_thread` monkeypatched to `None`: lines `[pending_line("sol", nonce)]`; the record stays open.
- `test_ask_no_thread_created_falls_back`: `FAKE_T3_NO_THREAD=1`: status `fallback`; record `failed`; `refs/superlite/opinion/<nonce>` (made before the call) deleted.
- `test_ask_failed_run_keeps_record_pending`: `FAKE_T3_WAIT=fail`: status `skipped`, why starts `run failed`; record `pending` with the id.
- `test_ask_waiting_prints_interrupt_line`: `FAKE_T3_WAIT=ask`: status `skipped`, lines `[stop_line(id)]`.
- `test_ask_closed_record_never_calls_t3`: record set `failed` before `ask`: status `skipped`, why `record closed before launch`; no `thread start` in the fake's log.
- `test_two_members_in_parallel`: two records (astra, sol) asked from two threads: two threads in the fake, both `ok`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `ask` starts the launcher `[sys.executable, "-c", <code calling opinion_records.launch(Path(argv[1]), argv[2], argv[3:])>, str(sd), nonce, *start_argv(...)]` with the brief on stdin (Ruling: a `python3 -c` launcher in place of `opinion.py _launch`, because `opinion_records` is already dispatched; same behaviour). While it runs, every 2 s until the id is known: `find_thread`, then `update(state="pending", thread=id)`. Exit 0: JSON stdout `output` and `threadId`; `worktree` from `thread_show(id, 0)`. Exit 1: one `find_thread`: none sets `failed`, deletes `rec["ref"]` (`opinion_git.delete_ref`, existing by then), `fallback` when stderr holds `No thread was created`, else `skipped` with the first stderr line; a listed thread sets `pending`, `skipped` with `run failed: <line>`. Exit 2: `skipped`, why `thread waits for an answer`, `stop_line`. Timeout: kill the process, one `find_thread`, `stop_line` or `pending_line`. Empty stdout with exit 0: `record closed before launch`. `codex_instance`: the first `providerInstances` entry with `driver == "codex"` and `enabled` not false in `t3_accounts.settings_path()`. `calling_project`: `thread show $T3CODE_THREAD_ID --messages 0 --json`, `thread.projectId`. `fleet_owned`: any `t3_registry.entries()` meta `project` equal to it.

### T11 opinion CLI · Complexity 7 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/opinion.py, tests/scripts/test_opinion_cli.py
**Components:** 2
**LOC owned:** 380
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** opinion_t3.ask(sd: Path, rec: dict[str, Any], brief: str, schema: Path, instance: str, model: str, timeout: float = 900.0) -> dict[str, Any] (T10) · opinion_t3.codex_instance(settings: Path | None = None) -> str | None (T10) · opinion_t3.calling_project() -> str | None (T10) · opinion_t3.fleet_owned(project: str) -> bool (T10) · opinion_codex.ask(model: str, brief: str, schema: Path, out: Path, checkout: Path, timeout: float = 900.0) -> tuple[object | None, str] (T4) · opinion_git.snapshot(root: Path, sd: Path, nonce: str) -> dict[str, str] (T2) · opinion_git.guard(root: Path, sd: Path, rec: dict[str, Any]) -> list[str] (T2) · opinion_results.check_output(stage: str, obj: object) -> dict[str, Any] (T5) · opinion_results.rel_file(file: str, root: Path, worktree: str | None) -> str (T5) · opinion_results.write_results(sd: Path, stage: str, n: int, input_path: Path, members: Mapping[str, Mapping[str, Any]]) -> Path (T5) · opinion_results.write_fr(sd: Path, rnd: int) -> Path | None (T5) · opinion_cleanup.cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0) -> tuple[int, list[str]] (T9) · state.harness_profile() -> str (existing) · state.resolve(plan_or_dir: str | Path | None = None, strict: bool = True) -> Path (existing) · autocommit.run_id(plan: str | Path | None) -> str (existing)
**Produces:** opinion.main(argv: Sequence[str] | None = None) -> int · CLI `sl opinion run --stage plan|review --plan P --input FILE --member astra,sol [--round N]`, `sl opinion reject --plan P --id ID --why TEXT`, `sl opinion cleanup --plan P [--wait]`
  e.g. sl opinion run --stage review --plan P --round 1 --input /r/.superlite/review-packet.md --member sol -> stdout "opinion: sol CHANGES_REQUESTED findings=2", "results: /r/.superlite/opinions/review-1.json", "report: /r/.superlite/opinions/FR1-sol.json"; exit 0
  e.g. sl opinion reject --plan P --id review-1-sol-2 --why "quote is not in the diff" -> stdout "rejected review-1-sol-2"; exit 0
**Review Focus:** protocol (arguments, exit codes, stdout lines), state (records left behind), file (checkout unchanged)
**Test code:** named tests in `test_opinion_cli.py`, calling `opinion.main([...])` in-process (`capsys`), fake t3 and fake codex, a temp git repo with a `.superlite` run folder; T3 runs set `SUPERLITE_HARNESS=t3`, `T3CODE_THREAD_ID` (a fake thread in the repo's project), `SUPERLITE_T3_SETTINGS` (a codex instance) and `T3CODE_HOME`:
- `test_refused_profiles`: `SUPERLITE_HARNESS=t3-child`, `t3-unknown`, and `SUPERLITE_FLEET_WORKER=W1`: exit 2 for `run`, `reject` and `cleanup`, stderr `opinion: refused in <profile>: only a lead asks for opinions`.
- `test_claude_code_runs_codex_exec`: no T3 env: one fake codex call per member with the T4 argv (`-s read-only`, `-C <root>`); no `refs/superlite/opinion/` ref; `results:` line; exit 0.
- `test_t3_runs_threads_and_leaves_nothing`: T3 env, review round 1, sol: the fake's `thread start` has `--provider codex` and a 40-hex `--worktree`; no codex call; afterwards no opinion ref, no `t3/` branch, no folder under `T3CODE_HOME/worktrees`, record `done`, `git status --porcelain` unchanged.
- `test_fallbacks_to_codex_exec`: no codex instance; a fleet-owned project; `FAKE_T3_NO_THREAD=1`; a snapshot failure (`opinion_git.snapshot` monkeypatched to raise `SnapshotError`): each runs codex exec and prints one stderr line `opinion: sol via codex exec (<why>)`.
- `test_plan_members_read_one_copy`: plan stage, astra and sol under claude-code: both briefs name `<sd>/opinions/plan-1.md`, which equals the plan; results `plan-1.json`.
- `test_review_brief_names_full_diff`: with `<sd>/review-full.diff` the brief names it; without, stderr `opinion: no <path>; build the packet with --full-diff`.
- `test_skip_lines_and_report_none`: sol `FAKE_CODEX_HANG=1` with `opinion.TIMEOUT_S` monkeypatched to 1: stdout `opinion: sol skipped: timed out after 1 s` and `report: none (sol skipped: timed out after 1 s)`; malformed output (`FAKE_CODEX_OUTPUT='{"verdict": 1}'`) gives `opinion: sol skipped: malformed output: ...`.
- `test_t3_timeout_then_cleanup_wait`: T3, `FAKE_T3_WAIT=hang`, timeout 1: stdout holds `t3-stop: call t3_thread_interrupt threadId=thr-` ; `cleanup --wait` with `opinion_cleanup` limit 1 exits 3 with `still running: sol thr-`; after `T3World.set_thread(id, status="interrupted")`, `cleanup --wait` exits 0 and the worktree is gone.
- `test_guard_reports_changed_dirty_file`: T3 review run that times out (hang); then a dirty file changes and the thread is set `completed`: `cleanup` prints `opinion: sol changed the checkout: a.txt`.
- `test_second_run_skips_open_member`: a `submitted` sol record with `client_pid = os.getpid()`: `run` prints `opinion: sol skipped: previous thread not finished` and starts no sol thread.
- `test_worktree_prefix_stripped`: the fake output's finding file is `<worktreePath>/a.txt`: `review-1.json` and `FR1-sol.json` hold `a.txt`.
- `test_report_passes_quote_screen`: `FR1-sol.json` with one finding quoting a real line and one quoting text not in the file: `findings.screen` keeps the first and drops the second as unverified; after `reject` of the first, `FR1-sol.json` holds neither.
- `test_round_rules`: review without `--round` and plan with `--round` exit 2; a second review run for round 1 exits 2 `opinion: review round 1 already ran (<path>)`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `run`: refuse by profile first; `sd = state.resolve(P)`, root = the git root of `sd.parent`; `opinion_cleanup.cleanup(sd)` and print its lines; stage numbers and inputs per spec 9 "Brief" (plan copy at launch, under the records lock); `write_schema`, `brief`; members run in a `ThreadPoolExecutor`. T3 path per member (profile `t3`): `codex_instance`, `calling_project`, `fleet_owned`, `claim` (fields `root`, `project`, `run` = `autocommit.run_id(P)`), then `ref = refs/superlite/opinion/<nonce>` stored, `snapshot`, record `sha`, `tree`, `head`, `checkpoints` (`opinion_git.checkpoint_refs`); any fallback reason runs codex exec and prints the stderr line. Codex path: out file `<sd>/opinions/out-<stage>-<n>-<member>.json`. Every answer goes through `check_output` and `rel_file` (worktree from the T3 answer). Then `cleanup(sd, only=<own nonces>)`, the member lines, the `t3-stop:` lines, `results: <path>`, and for review `report: <path>` or `report: none (sol skipped: <why>)`. `TIMEOUT_S = 900.0` module constant passed to both transports. Exit 0 whatever the members did.

## Opus tier package, second wave

### T12 Opus routing tier, retry and history · Complexity 5 · Est. context 45k
**Owns:** skills/subagent-driven-development/config/routing.json, skills/subagent-driven-development/scripts/routing.py, skills/subagent-driven-development/scripts/history.py, tests/scripts/test_routing_opus.py, tests/scripts/test_fleet_research_tier_1072.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** agents/implementer-opus.md (agent superlite:implementer-opus, model opus, effort medium) (T7) · fleet_roles.launch(role: str, tier: str | None, cfg: dict[str, Any], agents_dir: Path = AGENTS, output: str | None = None, brief: bool = False, web: bool = False) -> dict[str, Any] (existing)
**Produces:** routing tier `opus` (`superlite:implementer-opus`) · routing.retried_tasks(plan_path: str) -> set[str] · CLI `routing.py retry --task Tn --plan P [--reason R]`
  e.g. routing.py retry --task T3 --plan P -> stdout "T3 retry -> tier=opus agent=superlite:implementer-opus (one Opus attempt; a second failure goes to a fixer)"; exit 0
  e.g. routing.retried_tasks(P) -> {"T3"}
**Review Focus:** state (one retry per task), protocol (exit codes)
**Test code:** named tests in `test_routing_opus.py` (temp plans as `test_routing.py` builds them):
- `test_config_has_opus_tier`: `routing.json` `tiers.opus == {"agent": "superlite:implementer-opus", "prime": "slim", "max_tasks": 20, "max_context_k": 80, "max_idle_min": 50}`; default tier and rules unchanged.
- `test_model_opus_routes_opus`: two identical design tasks, `**Model:** sonnet` and `**Model:** opus`: tiers `sonnet` and `opus`; `tier_agent(cfg, "opus") == "superlite:implementer-opus"`.
- `test_model_opus_bypasses_rules_and_stats_gate`: stats with `opus|<band>` n 10, ftp 0.1: still `opus`.
- `test_model_opus_on_mechanical_routes_as_today`: `Kind: mechanical` with `Model: opus`: the tier the rules give (haiku off the critical path).
- `test_model_haiku_on_critical_path_stays_sonnet` and `test_model_sonnet_mechanical_routes_haiku`: today's results.
- `test_retry_moves_task_to_opus_once`: `retry --task T2`: exit 0 with the example line; `read_tiers` gives T2 `opus`; a second `retry` exits 2 with `T2 already had its Opus retry; send it to a fixer (fixing.md)`.
- `test_retry_refuses_other_tiers`: a haiku task exits 2 `T1 runs on haiku; use routing miss`; a planned opus task exits 2 `T1 already runs on opus; send it to a fixer (fixing.md)`.
- `test_history_logs_opus`: a history row for a retried task has `tier == "opus"`; a record with model `opus` and no tier maps to `opus`.
- `test_fleet_opus_argv`: `fleet_roles.launch("implementer", "opus", routing.load_cfg())["argv"][:6] == ["--agent", "superlite:implementer-opus", "--model", "opus", "--effort", "medium"]`.
- In `test_fleet_research_tier_1072.py` line 41 the opus row becomes `("opus", "superlite:implementer-opus", "opus")`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `task_features` adds `"model": f.get("model")`. `pick_tier`: when `ft["model"] == "opus"`, `ft["kind"] != "mechanical"` and `"opus" in cfg["tiers"]`, return `"opus"` before `_first_rule` and the stats gate; everything else unchanged. `retry` logs incident `opus-retry Tn: <reason>` (default reason `BLOCKED or red after DONE`) the way `miss` logs `kind-miss`; `read_tiers` maps `retried_tasks` to `opus` when the config has it. `history.py`: docstring `tier (haiku|sonnet|opus)` (line 19), `("opus", "prime.md")` in the prime map (line 220), and the fallbacks at lines 234 and 290 keep `haiku` and `opus` models, else `sonnet`.

## Docs

### T13 skill text for opinions and the Opus tier · Complexity 4 · Est. context 50k
**Owns:** skills/writing-plans/split.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/fixing.md, skills/using-superlite/references/t3-tools.md, skills/using-superlite/references/claude-code-tools.md, skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fleet.md, skills/writing-plans/task-template.md, tests/scripts/test_docs_opinion_tiers.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** opinion.main(argv: Sequence[str] | None = None) -> int (T11) · routing.retried_tasks(plan_path: str) -> set[str] (T12)
**Produces:** none (skill text)
**Covers:** 10. Where the pass runs, 11. Implementer tiers (offline test done)
**Review Focus:** none
**Test code:** `test_docs_opinion_tiers.py`:
- `test_plan_pass_text`: `split.md` holds `sl opinion run --stage plan`, `run_in_background: true` and `timeout: 1800000`.
- `test_review_pass_text`: `fixing.md` holds `sl opinion run --stage review`, `--full-diff`, `sl opinion reject`, `report: none` and `timeout: 1800000`.
- `test_backlog_rule`: `backlog.md` holds `sl opinion run --stage plan`.
- `test_reference_rows`: `t3-tools.md` holds `sl opinion run` and `t3_background_wait` in one row; `claude-code-tools.md` holds `sl opinion run` and `codex exec`; the row `Another provider or model` keeps `delegate_task`.
- `test_sdd_pointer_and_retry`: `SKILL.md` is at most 13500 characters and holds `fixing.md`'s opinion pointer next to `fleet spawn --role final-reviewer` and `routing retry`; `fleet.md` holds `routing retry --task`.
- `test_task_template_model_row`: `task-template.md` holds `opus` for a hard task and refuses `fable`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit, 4 run: PASS, also `tests/scripts/test_docs_*.py` (pinned phrases)
**Notes:** spec 10 and 11 set the text. `split.md`: an AI plan pass section (after the plan's last Write, its `lint --stable` and its `DISPATCH NOW:` dispatch; collected before the final review; findings patch undispatched tasks, become follow-up fix tasks on dispatched ones, false ones get `sl opinion reject`). `backlog.md`: one bullet for both leads. `fixing.md`: the review pass (round 1 and every Full review, packet with `--full-diff`, routing with the reviewer's report, `report: none`, the all-unverified rule for the Claude reviewer only, only the Claude verdict gates, the `t3-stop:` and `cleanup --wait` exit-3 rules). Both passes start as Bash `run_in_background: true` with `timeout: 1800000`; under T3 `t3_background_wait` with its id. `SKILL.md`: one pointer at Final review 3 paid for by shortening its verdict sentence, plus the retry at lines 51 and 54 ("never overridden" except `routing retry` once; BLOCKED) with net zero characters; total at most 13500; keep every phrase `tests/scripts/test_docs_*.py` pins. `fleet.md`: the same retry line. `task-template.md` line 44 `Model` row: sonnet default, haiku for mechanical, opus for one hard task (cross-module or tricky logic) or one that failed before, lint refuses opus on mechanical and fable (4.2x Sonnet's cost, no more hidden tests passed). `orchestrator.md` stays unchanged.

### T14 docs/opinions.md · Complexity 2 · Est. context 30k
**Owns:** docs/opinions.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast cmd=grep -q "sl opinion cleanup --plan" docs/opinions.md && grep -q "t3-stop:" docs/opinions.md && grep -q "codex exec" docs/opinions.md
**Kind:** design
**Model:** sonnet
**Consumes:** opinion.main(argv: Sequence[str] | None = None) -> int (T11)
**Produces:** none (documentation)
**Covers:** 9. Opinion pass: `sl opinion`
**Review Focus:** none
**Test code:** the `cmd=` check.
**Steps:** 1 write from `opinion.py` and spec 9, 2 run the check
**Notes:** sections: what `sl opinion` does and who may call it; transports per profile and the fallbacks; members and timeouts; records, the launcher and `cleanup`; the checkout guard; output files and stdout lines; risks (full-access Codex threads, timed-out threads run on until interrupted). Plain sentences, sentence-case headings.

## Review Focus

- Opinion package (CLI, file I/O, concurrency): categories state, protocol, file, encoding. Risks: deleting the run's own worktree or a non-`t3/` branch; the launcher race between `run` and `_launch`; snapshot refs, worktrees or records left behind after a pass; a T3 worktree prefix reaching a report; the real index changed by a snapshot.
- Opus tier package (library): categories state, protocol. Risks: `Model: opus` bypassing a mechanical task's rules; a second retry; a pinned run config losing to the tier.
