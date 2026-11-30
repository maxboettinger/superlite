# B377: a fleet research worker may write its brief's Output: file and, with --web, use WebSearch and WebFetch (#1252)

**Goal:** `sl fleet spawn --role research --brief F` lets the worker write the one file F's `Output:` line names, and `--web` (opt-in) gives it WebSearch and WebFetch; without either the worker stays as read-only as today, and the in-process researcher (fleet off) gains nothing.
**Architecture:** agents/researcher.md lists Write, Edit, WebSearch and WebFetch (an agent's `tools:` line caps a `claude --agent` session); `fleet_roles.research_tail(output, web)` builds the research worker's permission flags per spawn; fleet.py reads the research brief's `Output:` line and the `--web` flag; `hooks/researcher-bash` (via `fleet_roles.research_hook`) refuses those tools to a `superlite:researcher` outside a fleet research worker.
**Tech stack:** Python 3 stdlib, bash 3.2 hooks, pytest via `sl run_tests`.
**Spec:** issue #1252 (Expected: "a research worker whose brief has an `Output:` line may write that one file, and may use web search and fetch." Suggested fix: "when the brief names an Output path, add Write for that path only (as the writer role gets) and add WebSearch and WebFetch to `RESEARCH_TAIL`, behind a flag if web access should stay opt-in.")
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: the Owns lines below. skills/subagent-driven-development/SKILL.md (B382), fleet_lead.py, backlog_brief.py, finish.py (B380), guard_*.py (B378), pt_review.py, run_tests.py (B379), findings.py (B381), AGENTS.md, CLAUDE.md, docs/release.md, release.py (B383) belong to other open batches: never edit them.
- Main's ruling: web access is opt-in, a `fleet spawn` flag `--web`; the research role only.
- Probed on Claude Code 2.1.332 (lead): with `--agent X` the agent file's `tools:` line caps the session; `--allowedTools` and `--tools` cannot add a tool it lacks. Under `--permission-mode dontAsk`, `--allowedTools "Edit(//<abs>)"` lets Write create that file and refuses any other path; bare `WebSearch` and `WebFetch` allow rules work; a bare tool name in `--disallowedTools` removes the tool from the session.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b377-research-role-write-web/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: agents/researcher.md's `tools:` gains Write, Edit, WebSearch and WebFetch, because the agent file caps a `claude --agent` session and no flag widens it (probe above) (lead's ruling).
Ruling: a research worker's flags deny Edit and Write unless its brief has an `Output:` line (then `Edit(//<abs>)` is allowed, as the writer's), and deny WebSearch and WebFetch unless `--web` (then both are allowed); a denied tool leaves the worker's tool list (lead's ruling).
Ruling: the in-process researcher (fleet off) stays read-only and webless: `hooks/researcher-bash` (matcher widened to Bash, Edit, Write, NotebookEdit, WebSearch, WebFetch) refuses those five tools to agent_type `superlite:researcher` unless `SUPERLITE_FLEET_ROLE` is `research`, whose permission flags hold it already (lead's ruling).
Ruling: the research `Output:` path follows the writer's rules (first `Output:` line, relative to the project, inside the project or the run folder, else exit 2); a research brief with an `Output:` line runs on this machine (no placement; an explicit remote `--machine` exits 2), since a remote research tree never comes home; `--web` passes through to a remote research worker (lead's ruling).
Ruling: `--web` with any role but research exits 2 before any pane (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  CLI["sl fleet spawn --role research --brief F [--web]"] --> RO["fleet.research_output(F)"]
  CLI --> BP["fleet.brief_problems"]
  RO --> SP["fleet.spawn / _spawn / fleet_remote_worker.spawn"]
  SP --> L["fleet_roles.launch(..., output, web)"]
  L --> RT["fleet_roles.research_tail(output, web)"]
  AG["agents/researcher.md tools"] --> W["worker session"]
  RT --> W
  W --> H["hooks/researcher-bash"]
  H --> RH["fleet_roles.research_hook(text, env)"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_roles.py: `research_tail`, `launch(web=)`, `research_hook` gated tools (T1).
- agents/researcher.md: tools and text (T1).
- skills/subagent-driven-development/scripts/fleet.py, fleet_remote_worker.py: `--web`, `research_output`, brief checks, placement (T2).
- hooks/researcher-bash, hooks/hooks.json: matcher and message parsing (T3).
- docs/fleet.md, docs/tools.md, docs/gates.md, skills/subagent-driven-development/fleet.md: docs (T3).

## Task graph

```mermaid
flowchart LR
  T1[research flags and hook rule]
  T2[fleet spawn --web and Output]
  T3[hook matcher and docs]
  %% taskgraph
  T1 --> T2
  T1 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 research flags and hook rule :t1, 0, 519s
  T2 fleet spawn --web and Output :t2, 519, 516s
  section lane 2
  T3 hook matcher and docs :t3, 519, 510s
```

critical path: T1 → T2 (17.3 min) · peak width 2 · predicted build 17.3 min · predicted total ≈ 31.8 min

## fleet_roles

**Probe entry:** none (launch and research_hook take several arguments or a JSON payload; the cases are named tests in T1)

### T1 research flags and hook rule · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, agents/researcher.md, tests/scripts/test_research_output_web_1252.py, tests/scripts/test_fleet_research_bash_809.py, tests/regression/test_fleet_roles_final_b.py, tests/scripts/test_fleet_roles.py, tests/scripts/test_research_bash_check_987.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 140 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_roles.research_tail(output: str | None = None, web: bool = False) -> list[str]
  e.g. fleet_roles.research_tail() -> fleet_roles.RESEARCH_TAIL (ends `"Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"`)
  e.g. fleet_roles.research_tail("/p/out.md") -> ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob", *RESEARCH_BASH, "Edit(//p/out.md)", "--disallowedTools", "AskUserQuestion", *GIT_DENY, *RESEARCH_DENY, "NotebookEdit", "WebSearch", "WebFetch"]
  e.g. fleet_roles.research_tail(web=True) -> ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob", *RESEARCH_BASH, "WebSearch", "WebFetch", "--disallowedTools", "AskUserQuestion", *GIT_DENY, *RESEARCH_DENY, "Edit", "Write", "NotebookEdit"]
**Produces:** fleet_roles.launch(role: str, tier: str | None, cfg: dict, agents_dir: Path = AGENTS, output: str | None = None, brief: bool = False, web: bool = False) -> dict
  e.g. fleet_roles.launch("research", None, {}, output="/p/out.md", web=True)["argv"] -> ["--agent", "superlite:researcher", "--model", "sonnet", "--effort", "low"] + fleet_roles.research_tail("/p/out.md", True)
  e.g. fleet_roles.launch("implementer", None, {}, web=True) -> raises ValueError("--web works for the research role only")
**Produces:** fleet_roles.research_hook(text: str, env: dict | None = None) -> tuple[int, str]
  e.g. fleet_roles.research_hook('{"agent_type": "superlite:researcher", "tool_name": "Write", "tool_input": {"file_path": "/p/x"}}', {}) -> (2, "Blocked: the researcher writes no file and uses no web tool outside a fleet research worker (hooks/researcher-bash, #1252): Write.\n...")
  e.g. fleet_roles.research_hook(<same payload>, {"SUPERLITE_FLEET_ROLE": "research"}) -> (0, "")
  e.g. fleet_roles.research_hook('{"agent_type": "superlite:implementer", "tool_name": "Write", "tool_input": {}}', {}) -> (0, "")
**Review Focus:** `test_research_tail_output_allows_one_file`: the Edit rule is `"Edit(/" + Path(output).as_posix() + ")"`, Edit and Write leave the deny list, NotebookEdit stays; `test_research_hook_gated_tools_in_process`: each of Edit, Write, NotebookEdit, WebSearch, WebFetch gives exit 2 with env `{}` and with `{"SUPERLITE_FLEET_ROLE": "implementer"}`, exit 0 with `research`; a Bash payload is judged as before whatever the env; `skills_read` still inserts its Read rule inside the one `--allowedTools` list of a research argv with an Edit rule
**Test code (contracts):** new tests/scripts/test_research_output_web_1252.py:
- `test_research_tail_default_is_research_tail`: `research_tail() == RESEARCH_TAIL`; `RESEARCH_TAIL[-5:] == ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"]`.
- `test_research_tail_output_allows_one_file`, `test_research_tail_web_allows_both`: the two Produces examples exactly; `research_tail("/p/out.md", True)` has `"Edit(//p/out.md)", "WebSearch", "WebFetch"` last in the allow list and the deny list ends `"NotebookEdit"`.
- `test_launch_research_output_web`: the launch example; `launch("research", "opus", {}, output="/p/o.md")["argv"]` ends with `research_tail("/p/o.md")`.
- `test_launch_web_other_roles_raise`: implementer, fixer, writer (`output="/p/o.md"`), checker, package-reviewer each raise `ValueError` with the text `--web works for the research role only`.
- `test_launch_writer_unchanged`: `launch("writer", None, {}, output="/p/o.md")["argv"]` equals today's (pin the full list).
- `test_research_hook_gated_tools_in_process` and `test_research_hook_fleet_research_worker_passes` per Review Focus; message line 1 exactly `Blocked: the researcher writes no file and uses no web tool outside a fleet research worker (hooks/researcher-bash, #1252): <tool>.`, line 2 exactly ``A fleet research worker may: its brief's `Output:` line names the one file it may write, and `sl fleet spawn --role research --web` gives it WebSearch and WebFetch.``, line 3 exactly `A refused call is an answer: say what you could not do and never retry it another way.`
- `test_research_hook_bash_ignores_env`: `research_hook(<researcher Bash "rm -rf x">, {"SUPERLITE_FLEET_ROLE": "research"})[0] == 2`; `git log -1` gives 0.
- `test_skills_read_with_output_rule`: `skills_read(launch("research", None, {}, output="/p/o.md")["argv"], "/plug/skills")` has `"Read(//plug/skills/**)"` right after `"Edit(//p/o.md)"` and before `"--disallowedTools"`.
- `test_agent_file_tools_and_text`: agents/researcher.md frontmatter `tools` is `Read, Grep, Glob, Bash, Write, Edit, WebSearch, WebFetch`; the body holds `Output:`, `--web` and `at most 300 words`.
- Existing pins: update the explicit research deny list in test_fleet_research_bash_809.py, the agent tools pins in test_fleet_roles_final_b.py and test_fleet_roles.py, and any research_hook case in test_research_bash_check_987.py that expects 0 for a non-Bash tool of `superlite:researcher` (it now passes only with `SUPERLITE_FLEET_ROLE` research).
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_research_output_web_1252.py --task T1`), 3 implement as Notes say, 4 run: PASS, then `tests/scripts/test_fleet_research_bash_809.py tests/regression/test_fleet_roles_final_b.py tests/scripts/test_fleet_roles.py tests/scripts/test_research_bash_check_987.py tests/scripts/test_fleet_research_tier_1072.py tests/scripts/test_fleet_owns_research_b54.py tests/scripts/test_fleet_roles_git_deny_784.py tests/scripts/test_fleet_roles_checker_600.py tests/scripts/test_fleet_skills_read_905.py --task T1`: PASS.
**Notes:**
- fleet_roles.py: `WEB_TOOLS = ("WebSearch", "WebFetch")`; `RESEARCH_GATED = ("Edit", "Write", "NotebookEdit", *WEB_TOOLS)`; `RESEARCH_TAIL = research_tail()` defined after the function (or the literal list with `*WEB_TOOLS` appended to the deny list; both equal). `launch`: `web` and role != research raises first; research's argv tail is `research_tail(output, web)` (`output` is now read by writer and research); writer branch unchanged; docstring names #1252.
- `research_hook(text, env=None)`: `env = os.environ if env is None else env`; for agent_type `superlite:researcher`: tool `Bash` as today; tool in RESEARCH_GATED: `(0, "")` when `env.get("SUPERLITE_FLEET_ROLE") == "research"`, else `(2, <the three lines>)`; any other tool `(0, "")`. `main` unchanged (it passes no env).
- agents/researcher.md: frontmatter `description: Research worker for fleet mode. Answers one brief from the code and the docs, and returns a short summary. Edits nothing but the one file its brief's Output: line names.`; `tools:` as the test says. Body: replace `You answer one research brief and change nothing.` with ``You answer one research brief and change nothing but the one file your brief's `Output:` line names, when it names one: write it with Write, revise it with Edit; every other write is refused. WebSearch and WebFetch are yours only when the fleet started you with `--web`. With the fleet off (in process) a hook refuses every write and web call: say what you could not do.``; after the 300-word sentence add `A longer report goes into the Output: file; your reply names it.` Keep every other line.

## fleet spawn

**Probe entry:** none (a spawn starts panes; its cases are named tests in T2)

### T2 fleet spawn --web and Output · Complexity 4 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_remote_worker.py, tests/scripts/test_fleet_research_output_web_1252.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 130 LOC, fast tests)
**Consumes:** fleet_roles.launch(role: str, tier: str | None, cfg: dict, agents_dir: Path = AGENTS, output: str | None = None, brief: bool = False, web: bool = False) -> dict (T1)
**Produces:** fleet.research_output(brief: str, root: str | Path, sd: str | Path) -> Path | None
  e.g. fleet.research_output(<brief without an Output: line>, "/p", "/p/.superlite") -> None
  e.g. fleet.research_output(<brief with "Output: notes/r.md">, "/p", "/p/.superlite") -> Path("/p/notes/r.md")
  e.g. fleet.research_output(<brief with "Output: /etc/x.md">, "/p", "/p/.superlite") -> raises ValueError("research output /etc/x.md is outside /p and /p/.superlite")
**Review Focus:** `test_spawn_web_other_role_exits_2`: `fleet spawn --web` without `--role research` (also `--for-dispatch`) prints `error: --web works for --role research only` and exits 2 before any pane; `test_research_output_spawn_stays_local`: a research brief with an `Output:` line never calls `_placed`; `test_brief_problems_research_output`: an outside path, and an explicit `--machine m1`, each give one error line; the writer's messages stay byte-identical; `--web` and `output` reach `fleet_roles.launch` on the local path, the remote path (`fleet_remote_worker.spawn(..., web=True)`) and the retry spawn after a failed remote send
**Test code (contracts):** new tests/scripts/test_fleet_research_output_web_1252.py (follow the harness of the existing writer and spawn tests, e.g. tests/scripts/test_fleet_cli_b54.py and the writer tests that grep `writer_output`; monkeypatch `_spawn`, `_placed` and `fleet_remote_worker.spawn`, never start a pane):
- `test_research_output_examples`: the three Produces examples (tmp_path as `/p`); a backticked `Output: \`notes/r.md\`` gives the same path; a symlink inside the project pointing outside raises.
- `test_brief_problems_research_output`: outside path -> the list holds `error: research output <out> is outside <root> and <sd>`; `machine="m1"` with an inside Output: -> holds `error: a research brief with an Output: line runs on this machine; drop --machine m1 (#1252)`; `machine="local"` and no Output: line -> neither line; role writer messages unchanged.
- `test_spawn_web_other_role_exits_2` per Review Focus.
- `test_spawn_research_passes_output_and_web`: `fleet spawn --role research --brief B --web` (B with an inside Output:) reaches `_spawn` with `output == str(<abs path>)` and `web is True`, and `_placed` is not called; without Output: and without --web, `_spawn` gets neither keyword.
- `test_remote_research_passes_web`: `fleet_remote_worker.spawn(sd, "research", None, project, "m1", cfg, web=True)` calls `fleet_roles.launch` with `web=True` (monkeypatch launch to record and then raise a sentinel after the record).
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_research_output_web_1252.py --task T2`), 3 implement as Notes say, 4 run: PASS, then `tests/scripts/test_fleet_cli_b54.py tests/scripts/test_fleet_brief_check_1250.py tests/scripts/test_fleet_remote_skills_read_905.py tests/scripts/test_fleet_layer.py --task T2` (only those that exist; also every test file that names `writer_output`): PASS.
**Notes:**
- fleet.py: one private helper `_output_line(brief, root, sd, who)` used by `writer_output` (who `writer`, required: its two messages byte-identical) and `research_output` (who `research`: None when no `Output:` line, the same containment check and message form `research output {out} is outside {root} and {sd}`).
- `brief_problems`: role research: `research_output` ValueError -> `error: <msg>`; an Output: line with `machine` not in (None, "local") -> the drop --machine line.
- spawn subparser: `s.add_argument("--web", action="store_true")` (comment: research only: WebSearch and WebFetch, #1252). In the spawn command, before any pane, gate or dispatch: `a.web and a.role != "research"` (and for `--for-dispatch`, `--for-review`, `--package`) -> stderr line, return 2. `output` = `writer_output(...)` for writer, `research_output(...)` for research with a brief, else None. Placement (`_placed`) is skipped when role is research and output is set.
- `spawn()` and `_spawn()` take `web=False`; pass it in the `kw` dict only when True (as `output`), `_spawn` passes it to both `fleet_roles.launch` calls; the remote branch adds `web=True` to `rkw` only when set; the retry spawn after a failed remote send passes `output` and `web` too.
- fleet_remote_worker.spawn: new keyword `web=False`, passed to `fleet_roles.launch(..., brief=bool(brief), web=web)`.

## hooks and docs

**Probe entry:** none (a bash hook; cases are named tests in T3)

### T3 hook matcher and docs · Complexity 3 (O-1) · Est. context 50k
**Owns:** hooks/researcher-bash, hooks/hooks.json, tests/scripts/test_researcher_bash_hook_987.py, tests/scripts/test_researcher_hook_tools_1252.py, docs/fleet.md, docs/tools.md, docs/gates.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_fleet_research_docs_b43.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 110 LOC, fast tests)
**Consumes:** fleet_roles.research_hook(text: str, env: dict | None = None) -> tuple[int, str] (T1)
**Produces:** none
**Review Focus:** `test_hook_refuses_in_process_write_and_web`: the hook script, env without `SUPERLITE_FLEET_ROLE`, exits 2 for a `superlite:researcher` payload of each of Edit, Write, NotebookEdit, WebSearch, WebFetch with stderr starting `Blocked: the researcher writes no file`; `test_hook_lets_fleet_research_worker_write`: with `SUPERLITE_FLEET_ROLE=research` exit 0, no output; another agent's Write exits 0; the Bash refusals and their telemetry reason are unchanged
**Test code (contracts):** new tests/scripts/test_researcher_hook_tools_1252.py using the `run()` pattern of test_researcher_bash_hook_987.py (payload on stdin, `SUPERLITE_HOME=tmp_path`; drop `SUPERLITE_FLEET_ROLE` from the inherited env unless the case sets it):
- the two Review Focus tests, plus `test_hook_other_agent_write_passes` (agent `superlite:implementer`, Write -> 0) and `test_hook_telemetry_reason_for_write` if test_researcher_bash_hook_987.py checks telemetry: the recorded reason is `Write`, rule `research-tools`, tool `Write`.
- test_researcher_bash_hook_987.py's hooks.json pin: the last PreToolUse entry's matcher is `Bash|Edit|Write|NotebookEdit|WebSearch|WebFetch` (entry count unchanged).
- test_fleet_research_docs_b43.py: the research row holds ``Write and Edit only for the one file its brief's `Output:` line names`` and ``WebSearch and WebFetch only with `--web` `` (in place of `no Write or Edit)`); the `Research worker limits:` paragraph holds ``writes only the one file its brief's `Output:` line names`` and `` `sl fleet spawn --role research --web` `` (in place of `cannot write a report file`) and still `at most 300 words`; new `test_gates_row_names_1252`: docs/gates.md's researcher row holds `Write, Edit, NotebookEdit, WebSearch and WebFetch` and `#1252`; new `test_skill_fleet_research_bullet`: skills/subagent-driven-development/fleet.md's line starting `- Research:` holds `Output:` and `--web`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_researcher_hook_tools_1252.py tests/scripts/test_fleet_research_docs_b43.py tests/scripts/test_researcher_bash_hook_987.py --task T3`), 3 implement as Notes say, 4 run: PASS, then `tests/scripts/test_docs_b268_tools.py tests/scripts/test_docs_b268_fleet.py tests/scripts/test_research_bash_check_987.py --task T3` and every test under tests/ that reads hooks/hooks.json or the four docs files and fails: PASS.
**Notes:**
- hooks/hooks.json: only the researcher-bash entry's matcher changes.
- hooks/researcher-bash: header names #1252 and the five tools; reason = the text after the first `): ` of line 1 without its final `.`; telemetry tool = the payload's `tool_name` (bash regex, default `Bash`), rule `research-bash` for Bash, `research-tools` otherwise. Bash 3.2 syntax; still fails open.
- docs/fleet.md: research row and the `Every worker role` paragraph (research denies Edit and Write unless the brief's `Output:` line names a file, allowed as `Edit(//<abs>)`; WebSearch and WebFetch unless `--web`; the hook refuses those five tools outside a fleet research worker, #1252); `Research worker limits:` paragraph: the report-file and web sentences per the test, a research brief with an `Output:` line runs on this machine, and a brief that wants more than 300 words names an `Output:` file.
- docs/tools.md `fleet` row: one clause ``spawn --role research --web gives a research worker WebSearch and WebFetch (any other role exits 2: `error: --web works for --role research only`), and a research brief's `Output: <file>` line (inside the project or the run folder) is the one file it may write; such a worker runs on this machine (#1252)``; `fleet brief check` row: a research brief's `Output:` line is checked too.
- docs/gates.md researcher row and skills/subagent-driven-development/fleet.md `- Research:` bullet per the tests, one short clause each.

## Review Focus

- fleet_roles (library): categories protocol (argv contract), state. Cases: T1's; the writer argv is byte-identical; RESEARCH_TAIL still equals the no-flag tail.
- fleet spawn (CLI): protocol (flags), file (Output: path containment, symlinks). Cases: T2's.
- hooks (bash gate): protocol, security (a write by an in-process researcher). Cases: T3's; the bash prefilter still exits 0 at once for other agents.

## Self-review

Coverage: #1252's Output: write is T1 (flags) + T2 (path, spawn); web behind main's opt-in flag is T1 + T2; the in-process researcher stays read-only (T1 hook rule, T3 matcher); docs T3. No placeholders. Edges: T2 and T3 run T1's code. Measurable fields set.
