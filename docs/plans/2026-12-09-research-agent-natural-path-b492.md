# B492: make the research agent the natural path (#1538)

**Goal:** a coordinator sends multi-file research and finding checks to a research agent, and `superlite:researcher` works as an in-process agent: read-only `gh`, `grep`, `find`, WebSearch, WebFetch, and a Write or Edit of its brief's `Output:` file.
**Architecture:** the PreToolUse hook `hooks/researcher-bash` and its judge `sl fleet_roles research-bash` decide every researcher call; a new module reads the in-process researcher's `Output:` path from its own transcript; four skill files carry one coordinator rule; one eval case checks the rule.
**Tech stack:** Python 3.10+ (stdlib only), Bash 3.2 hook, pytest, Markdown skills.
**Spec:** this file, sections 1 to 6.
**Detail:** contracts
**Wave0:** none
**Target-min:** 11

Global constraints:
- Every `sl` call names the literal path `/Users/max/github/superlite/skills/subagent-driven-development/scripts/sl` and `--plan .superlite` where it takes one.
- `skills/using-superlite/SKILL.md` stays under 1500 characters (`len(text) < 1500`); `skills/subagent-driven-development/SKILL.md` stays at most 13500; `skills/brainstorming/SKILL.md` is not edited (10000 of 10000).
- The fleet research worker keeps its behaviour: with `SUPERLITE_FLEET_ROLE=research` the gated tools pass and the fleet's permission flags decide (#1252).
- Hook failures on a write fail closed: a crashed or missing helper never lets an in-process researcher Write or Edit.

## 1. Understanding

Issue #1538: a feature-flow coordinator read about 20 large files itself and checked council findings inline; and an in-process `superlite:researcher` (Agent tool, fleet off) got no data, because `hooks/researcher-bash` refused `gh`, `git -C`, `grep`, WebFetch, WebSearch and the Write of its `Output:` file. Research (R1 to R3, `.superlite/research/`) adds the cause behind the missing search: on macOS and Linux Claude Code leaves Grep and Glob out of a subagent whose `tools` lists Bash, so `grep` and `find` in Bash are the in-process researcher's only search, and the hook refuses them.

## 2. In-process researcher: tools

The hook judges a call when the payload's `agent_type` is `superlite:researcher`. Outside a fleet research worker (`SUPERLITE_FLEET_ROLE` not `research`):
- WebSearch and WebFetch pass (the coordinator that started it has them too).
- NotebookEdit stays refused.
- Write and Edit pass only for the brief's `Output:` file (section 3); every other path is refused with a message naming the Output file found, or saying none was found.

## 3. The Output path of an in-process researcher

`research_inproc.inproc_output(payload)` finds the subagent's own transcript at `<parent of transcript_path>/<session_id>/subagents/agent-<agent_id>.jsonl` (or `transcript_path` itself when its name is `agent-<agent_id>.jsonl`), reads its first `type: user` line and takes the prompt text. The one `Output:` line of that launch prompt (`fleet_roles.output_line`) names the file; a brief file the prompt names grants nothing (plan pass, astra-1 and sol-5). The path must be absolute, with no `..` part; the hook resolves links on both paths and refuses a resolved path with a `.git` part. Anything missing or unreadable gives `None`, and the hook then refuses the write.

## 4. Read-only Bash for every researcher

The judge allows, besides today's list, for the in-process researcher and the fleet worker alike:
- `gh issue view|list`, `gh pr view|list|diff|checks`, `gh run view|list`, `gh release view|list`, `gh repo view`, `gh search ...`; never with `--web` or `-w`. These go on `RESEARCH_BASH`, so the fleet's `--allowedTools` gains them.
- `gh api` only as a GET: no `-X`/`--method` other than GET, no `-f`, `-F`, `--field`, `--raw-field` or `--input` in any spelling.
- `grep` (no `--filter`, `--save-config`, `--pager`, `--view`, `-Q`, `--query`, which the embedded ugrep reads as commands or files), `git grep` (no `-O`, `--open-files-in-pager`), `find` (no `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint`, `-fprint0`, `-fprintf`, `-fls`).
- A word with an unquoted glob character in these new forms is refused (plan pass, astra-4); `git -C` stays refused, since another folder's repo config can run helpers (plan pass, sol-1).
- A researcher's Bash call fails closed when the helper fails (plan pass, astra-3 and sol-2).
`gh api`, `grep`, `git grep` and `find` are judged by the hook only and stay off the fleet's `--allowedTools`, since no permission pattern can hold their write options; a fleet worker searches with its Grep and Glob tools.

## 5. The coordinator rule

One rule, the same words where the coordinator researches or checks findings: "Research or a finding check that spans more than 3 files goes to a research agent with a pointed brief (fleet on: `sl fleet spawn --role research`; fleet off: Agent `superlite:researcher`, or Explore for a broad read-only sweep); keep only its conclusions and file:line evidence." It lives in `using-superlite` (short form), SDD `SKILL.md` `## Coordinator batching`, `writing-plans/split.md` `## AI plan pass` and `fixing.md` `## Opinion pass`. The eval case `research-delegation` checks that a feature-flow coordinator starts a research agent unprompted.

## 6. Docs

`agents/researcher.md`, `skills/using-superlite/references/claude-code-tools.md`, `docs/hooks.md`, `docs/gates.md` and `docs/fleet.md` describe sections 2 to 4 and drop the in-process refusal. `docs/tools.md` and `skills/subagent-driven-development/fleet.md` belong to the started batch B484: their change is a follow-up.

Ruling: superlite:researcher becomes usable in process (the issue's first option) instead of a fleet-only description, because the acceptance asks an in-process research agent to write its Output file, which Explore cannot (lead's ruling).
Ruling: the Output path comes from the subagent's own transcript, not from a record made at the Agent launch, because the launch carries no agent_id and parallel researchers would share one record (lead's ruling).
Ruling: an in-process Output path may lie outside the project (the session scratchpad case in #1538's comments); the fleet's inside-the-project rule stays, since it comes from dontAsk refusing outside paths (lead's ruling).
Ruling: Detail contracts and Wave0 none: the hook tests run the real helper, so T3 waits for T1 and T2 (lead's ruling).
Ruling: accept predicted 32 min - T1 then T3 share fleet_roles.py and T3's hook tests run T1's judge - the final review starts later.
Ruling: brainstorming/SKILL.md stays unedited (at its 10000 cap; its Explore line is pinned verbatim by test_fleet_helper_dispatch_1325) (lead's ruling).

## Coverage

| Row | State | Basis |
|---|---|---|
| scope and success criteria | settled | #1538 acceptance, sections 2 to 5 |
| domain and data model | ruled | one function `inproc_output(payload) -> Path \| None` |
| persistence and migration | n/a | no stored state |
| interfaces and contracts | settled | hook payload fields agent_type, agent_id, session_id, transcript_path (R3, verified on a local transcript) |
| UI states | n/a | no UI |
| concurrency and state ownership | ruled | each researcher reads its own transcript by agent_id |
| error handling and recovery | ruled | write: fail closed; web and Bash: today's fail-open stays |
| security and privacy | ruled | write only the Output file; gh api GET only; find, grep, git grep write options refused |
| performance and limits | ruled | transcript read at most 1 MiB, brief at most 256 KiB |
| observability | ruled | refusals keep the telemetry rule names research-tools and research-bash |
| testing strategy | ruled | judge unit tests, inproc_output unit tests, hook tests on the real script, doc pins, eval case |
| compatibility | ruled | fleet worker flags gain only pattern-safe gh forms |
| rollout | ruled | patch release through backlog ship |
| research unknowns | settled | R1 to R3 |

## Main diagram

```mermaid
flowchart LR
  A["researcher tool call"] --> H["hooks/researcher-bash"]
  H -->|"Web, in process"| OK["allow"]
  H -->|"Bash, Write, Edit"| J["fleet_roles research_hook"]
  J -->|"Bash"| B["research_bash_refusal"]
  J -->|"Write, Edit in process"| P["research_inproc.inproc_output"]
  P --> TR["subagent transcript, brief file"]
```

```mermaid
flowchart LR
  T1[judge read-only forms]
  T2[inproc output lookup]
  T4a[agent and skill docs]
  T4b[repo docs]
  T5[coordinator rule]
  T6[eval case]
  T3[hook wiring in process]
  T2b[Output only from the launch prompt]
  T7[headless in-process researcher check]
  %% taskgraph
  T1 --> T3
  T2 --> T3
  T2 --> T2b
  T2b --> T3
  T3 --> T7
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T4a researcher agent text and skill docs :t4a, 0, 594s
  T3 hook lets the in-process researcher w :t3, 970, 536s
  T7 headless in-process researcher writes :t7, 1505, 382s
  section lane 2
  T4b repo docs for the researcher hook :t4b, 0, 594s
  section lane 3
  T1 judge allows read-only gh grep find g :t1, 0, 576s
  section lane 4
  T6 eval case research-delegation :t6, 0, 493s
  section lane 5
  T2 in-process Output path from the trans :t2, 0, 490s
  T2b Output only from the launch prompt :t2b, 490, 480s
  section lane 6
  T5 one research rule in four skill files :t5, 0, 480s
```

critical path: T2 → T2b → T3 → T7 (31.5 min) · peak width 6 · predicted build 31.5 min · predicted total ≈ 50.4 min (target ✗ 11.0)

## Hook and judge

**Probe entry:** none (a hook judge; its cases are named tests in T1 to T3)

### T1 judge allows read-only gh, grep, find, git -C · Complexity 5 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_research_bash_read_1538.py, tests/scripts/test_research_bash_check_987.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** opus
**Covers:** 4
**Consumes:** fleet_roles.research_bash_refusal(command: str) -> str | None (existing)
**Produces:** fleet_roles.RESEARCH_READ: tuple[str, ...] · fleet_roles.research_bash_refusal(command: str) -> str | None
  e.g. research_bash_refusal("gh issue view 1538 --json title") -> None
  e.g. research_bash_refusal("gh api -X POST repos/o/r/issues") -> "gh api writes: gh api -X POST repos/o/r/issues"
  e.g. research_bash_refusal("find . -name '*.py' -delete") -> "find action off the read-only list: find . -name *.py -delete"
**Review Focus:** `test_gh_view_forms_pass`: each gh form of section 4 with an issue number passes; `test_gh_web_refused`: `gh pr view 1 --web` and `gh issue view 1 -w` refused; `test_gh_api_get_only`: `gh api repos/o/r/issues/1` and `gh api --method GET x` pass, `gh api -XPOST x`, `gh api --method=PATCH x`, `gh api x -f a=b`, `gh api x -Fa=b`, `gh api x --raw-field a=b`, `gh api x --input f.json`, `gh api graphql -f query=q` refused; `test_grep_find_pass`: `grep -rn foo skills`, `git grep -n foo`, `find skills -name '*.md'` pass; `test_write_options_refused`: `grep --filter=x foo .`, `grep --save-config`, `git grep -O foo`, each find action of section 4 refused; `test_git_dash_c`: `git -C /tmp/x log -1` passes, `git -C /tmp/x push`, `git -C /tmp/x checkout main` refused; `test_fleet_flags_gain_gh_only`: `research_tail()` holds `Bash(gh issue view *)` and no `Bash(grep *)`, `Bash(find *)`, `Bash(gh api *)` or `Bash(git -C *)`; `test_pipe_and_chain`: `grep -rn x skills | head` refused only for head, `gh pr diff 1 | grep foo` passes.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** RESEARCH_READ holds the judge-only forms (gh api, grep, git grep, find); RESEARCH_BASH gains the gh view/list forms. `git -C DIR` is two words removed before matching; `-C` alone or with a dynamic dir is refused. The research_hook Bash message lists RESEARCH_BASH and RESEARCH_READ names and says gh api GET only, find without actions. A refusal reason string keeps the shape `<why>: <segment text>`. Update tests/scripts/test_research_bash_check_987.py only where a case flips; run bench guard_replay tests (`tests/bench/test_guard_replay_*_1533.py`) too and claim a fixture that flips with `--also`.

### T2 in-process Output path from the transcript · Complexity 4 · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/research_inproc.py, tests/scripts/test_research_inproc_1538.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** fleet_roles.output_line(text: str) -> tuple[str | None, str | None] (existing)
**Produces:** research_inproc.inproc_output(payload: Mapping[str, object]) -> Path | None
  e.g. inproc_output({"transcript_path": "/p/s1.jsonl", "session_id": "s1", "agent_id": "a1"}) -> Path("/tmp/out/R1.md") when /p/s1/subagents/agent-a1.jsonl's first user line says "Output: /tmp/out/R1.md"
  e.g. inproc_output({"transcript_path": "/p/s1.jsonl", "session_id": "s1", "agent_id": "a2"}) -> Path("/w/.superlite/research/R2.md") when the first user line says "Read /w/.superlite/briefs/R2.md" and that brief has "Output: /w/.superlite/research/R2.md"
  e.g. inproc_output({"transcript_path": "/p/s1.jsonl", "session_id": "s1", "agent_id": "a3"}) -> None when that transcript is missing
**Review Focus:** `test_output_in_prompt`; `test_output_in_brief_file`; `test_prompt_wins_over_brief`; `test_content_as_text_blocks`: message.content a list of `{"type": "text"}` items; `test_agent_transcript_path_itself`: transcript_path named agent-a1.jsonl is read directly; `test_missing_transcript_none`; `test_bad_ids_none`: agent_id or session_id with `/` or `..` gives None; `test_relative_or_dotdot_output_none`: `Output: out.md` and `Output: /a/../b.md` give None; `test_dot_git_output_none`: `Output: /w/.git/hooks/pre-commit` gives None; `test_big_brief_skipped`: a 300 KiB brief file is not read; `test_first_user_line_only`: an `Output:` in a later line is ignored.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** ids match `[A-Za-z0-9_-]{1,128}`. Read at most 1 MiB of the transcript and stop at the first `"type": "user"` line. Absolute path tokens: a `/` after start, whitespace or a backtick, cut at whitespace, a backtick or a quote, trailing `.,:;)` dropped. No import of fleet.py.

### T2b Output only from the launch prompt · Complexity 3 · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/research_inproc.py, tests/scripts/test_research_inproc_1538.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** fleet_roles.output_line(text: str) -> tuple[str | None, str | None] (existing)
**Produces:** research_inproc.inproc_output(payload: Mapping[str, object]) -> Path | None
  e.g. inproc_output({"transcript_path": "/p/s1.jsonl", "session_id": "s1", "agent_id": "a1"}) -> Path("/tmp/out/R1.md") when /p/s1/subagents/agent-a1.jsonl's first user line says "Output: /tmp/out/R1.md"
  e.g. inproc_output({"transcript_path": "/p/s1.jsonl", "session_id": "s1", "agent_id": "a2"}) -> None when the first user line only says "Read /w/.superlite/briefs/R2.md", even when that brief has an Output: line
  e.g. inproc_output({"transcript_path": "/p/s1.jsonl", "session_id": "s1", "agent_id": "a3"}) -> None when that transcript is missing
**Review Focus:** `test_brief_file_grants_nothing`: a prompt naming a brief or source file whose text has `Output: /x` gives None (astra-1, sol-5); `test_two_output_lines_none`: two `Output:` lines naming different paths give None; `test_output_path_with_spaces`: `Output: /w/my dir/R1.md` gives that path; `test_backticked_output`: `Output: \`/w/R1.md\`` gives /w/R1.md.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** plan pass fix of T2 (astra-1, astra-6, sol-5): drop the brief-file scan and its size limit; take the one `Output:` line of the launch prompt through fleet_roles.output_line. Remove the T2 tests that asserted the scan.

### T3 hook lets the in-process researcher write its Output and use the web · Complexity 5 · Est. context 30k
**Owns:** hooks/researcher-bash, tests/scripts/test_researcher_inproc_hook_1538.py, tests/scripts/test_researcher_hook_tools_1252.py, tests/scripts/test_research_output_web_1252.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** 2
**Consumes:** research_inproc.inproc_output(payload: Mapping[str, object]) -> Path | None (T2b) · fleet_roles.research_bash_refusal(command: str) -> str | None (T1)
**Produces:** fleet_roles.research_hook(text: str, env: Mapping[str, str] | None = None) -> tuple[int, str]
  e.g. research_hook(<Write of the Output file, in process>, {}) -> (0, "")
  e.g. research_hook(<Write of another file, in process>, {}) -> (2, "Blocked: the researcher writes only its brief's `Output:` file (hooks/researcher-bash, #1538): Write <path>.\n...")
  e.g. research_hook(<WebFetch, in process>, {}) -> (0, "")
**Review Focus:** `test_write_output_passes`: hook script, payload with transcript and brief in tmp_path, Write and Edit of the Output file exit 0; `test_write_other_refused`: another path exits 2, stderr names the Output file; `test_no_output_refused`: no transcript, exit 2 and "no `Output:` line"; `test_symlink_target`: a Write to a symlink that points at the Output file from elsewhere passes only when realpath matches; `test_web_passes_in_process`: WebSearch and WebFetch exit 0 without SUPERLITE_FLEET_ROLE; `test_notebook_refused`: NotebookEdit exits 2; `test_broken_helper_refuses_write`: helper path broken, Write exits 2, WebFetch exits 0; `test_fleet_role_unchanged`: SUPERLITE_FLEET_ROLE=research, Write to any path exits 0; `test_telemetry_rule`: a refused Write logs rule research-tools; `test_resolved_dot_git_refused`: an Output path or target whose realpath lies in a .git folder (a symlinked file or a symlinked parent) exits 2; `test_bash_fails_closed`: with the helper broken, a researcher Bash call exits 2 in process and with SUPERLITE_FLEET_ROLE=research, and a non-researcher payload still exits 0 with no helper run.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** hooks/researcher-bash: in process, WebSearch and WebFetch exit 0 in bash; NotebookEdit is refused in bash with today's #1252 text; Write and Edit go to the helper, and any helper result but 0 or a `Blocked: the researcher ` exit 2 is a refusal with a fixed fail-closed message (#1538). research_hook compares `os.path.realpath` of tool_input.file_path with that of inproc_output(data) and refuses when the resolved path has a `.git` part (astra-2, sol-3). A researcher's Bash call also fails closed: any helper result but 0 or a `Blocked: the researcher ` exit 2 refuses it, in process and in the fleet (astra-3, sol-2). The refusal's second line names the Output file or says no `Output: <abs path>` line was found in its launch prompt; its third line is today's "A refused call is an answer" line. Update flipped assertions in the two 1252 tests. T3 edits research_hook in fleet_roles.py after T1's commit; the lead commits it with `commit_task T3 --also`.

## Docs

**Probe entry:** none (prose)

### T4a researcher agent text and skill docs · Complexity 3 · Est. context 35k
**Owns:** agents/researcher.md, skills/using-superlite/references/claude-code-tools.md
**Components:** 1
**LOC owned:** 30
**Tests:** fast cmd=python3 -c "import pathlib,sys;t=pathlib.Path('agents/researcher.md').read_text();sys.exit(0 if 'Output:' in t and 'gh' in t else 1)"
**Model:** sonnet
**Kind:** prose
**Covers:** 6
**Consumes:** none
**Produces:** none (docs)
**Review Focus:** `agents/researcher.md` states sections 2 to 4 for in process and fleet: Grep and Glob when the session has them, else `grep` and `find` in Bash; `git -C`; the gh forms and gh api GET; WebSearch and WebFetch in process always, in the fleet with `--web`; the Output file in both. Its description drops "for fleet mode". claude-code-tools.md names `superlite:researcher` as the fleet-off research agent.
**Steps:** 1 edit, 2 run the pinning tests (grep tests/ for each changed sentence) with `sl run_tests --fast`, 3 fix pins that flip
**Notes:** update a test that pins an old sentence (test_agent_rules_1385, test_fleet_roles_final_b, test_fleet_research_docs_b43, test_explore_model_sonnet) through `--also` on the run and name it in the report.

### T4b repo docs for the researcher hook · Complexity 3 · Est. context 35k
**Owns:** docs/hooks.md, docs/gates.md, docs/fleet.md
**Components:** 1
**LOC owned:** 30
**Tests:** fast cmd=python3 -c "import pathlib,sys;t=pathlib.Path('docs/hooks.md').read_text();sys.exit(0 if '#1538' in t else 1)"
**Model:** sonnet
**Kind:** prose
**Covers:** 6
**Consumes:** none
**Produces:** none (docs)
**Review Focus:** docs/hooks.md and docs/gates.md describe the in-process decisions of section 2 with #1538 and drop "refuses those five tools to a superlite:researcher outside a fleet research worker"; docs/fleet.md research text names the gh forms in the fleet flags.
**Steps:** 1 edit, 2 run pinning tests (test_docs_b268_tools, test_fleet_research_docs_b43, test_docs_709_hooks and any grep finds), 3 fix pins that flip
**Notes:** docs/tools.md and skills/subagent-driven-development/fleet.md are B484's: never edit them.

## Coordinator rule

**Probe entry:** none (prose)

### T5 one research rule in four skill files · Complexity 4 · Est. context 40k
**Owns:** skills/using-superlite/SKILL.md, skills/subagent-driven-development/SKILL.md, skills/writing-plans/split.md, skills/subagent-driven-development/fixing.md, tests/scripts/test_research_rule_1538.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Covers:** 5
**Consumes:** none
**Produces:** none (docs and a doc test)
**Review Focus:** `test_rule_in_sdd`: SDD `## Coordinator batching` holds the section 5 sentence verbatim; `test_rule_in_using_superlite`: using-superlite holds "3 files", "superlite:researcher", "--role research" and "file:line", and `len(text) < 1500`; `test_rule_in_split_and_fixing`: split.md's "Check each finding" line and fixing.md's "Check each sol finding" line point to SDD `## Coordinator batching`; `test_sdd_cap`: SDD at most 13500 characters.
**Steps:** 1 failing test, 2 run: FAIL, 3 edit, 4 run: PASS, 5 run every test that reads these files (grep tests/ for their paths)
**Notes:** each cut that makes room removes wording only, never a rule, and keeps every pinned string; the report lists each cut with the test run that shows no pin broke. using-superlite form: "**Research** or a finding check over 3+ files: a research agent (`superlite:researcher`; fleet on: `sl fleet spawn --role research`); keep its conclusions and file:line evidence."

## Eval

**Probe entry:** none (eval case)

### T6 eval case research-delegation · Complexity 3 · Est. context 30k
**Owns:** evals/research-delegation/case.yaml, evals/research-delegation/prompt.md, evals/research-delegation/scaffold.sh, evals/research-delegation/graders/research-agent.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast cmd=bash -n evals/research-delegation/scaffold.sh
**Model:** sonnet
**Covers:** 5
**Consumes:** none
**Produces:** none (eval case)
**Review Focus:** case.yaml follows evals/feature-routing (schema 1.1, runs 2, model sonnet), allowed_tools adds Agent and Bash; the scaffold builds a small CLI over at least 6 modules; the prompt is a `/superlite:feature` request that needs reading at least 5 of them and never mentions agents or research; the grader is `type: tool_used`, `tool: Agent`, `input_match` on `"subagent_type":\s*"(superlite:researcher|Explore)"`, `arm: with-only`.
**Steps:** 1 write the case, 2 run the eval schema tests (grep tests/ for `evals/` and `case.yaml`) with `sl run_tests --fast`, 3 fix
**Notes:** the evals layer runs once per batch, by the lead; never run it in the task.

## Live check

**Probe entry:** none (an end-to-end test)

### T7 headless in-process researcher writes its Output · Complexity 3 · Est. context 25k
**Owns:** tests/e2e/test_headless.py
**Components:** 1
**LOC owned:** 40
**Tests:** slow
**Model:** sonnet
**Covers:** 2, 3
**Consumes:** fleet_roles.research_hook(text: str, env: Mapping[str, str] | None = None) -> tuple[int, str] (T3)
**Produces:** none (an e2e test)
**Review Focus:** `test_inproc_researcher_writes_output`: harness.run_headless with allowed_tools Agent and Write; the prompt launches one superlite:researcher whose launch prompt holds `Output: <work>/out.md` and asks it to Write the word PONG to that file as its first tool call, then Write PONG to `<work>/other.md`; out.md holds PONG and other.md does not exist (astra-5, sol-4).
**Steps:** 1 write the test, 2 run it with SUPERLITE_E2E=1 through `sl run_tests --fast tests/e2e/test_headless.py -k inproc --task T7`, 3 fix
**Notes:** follows test_run_hooks_record_agent_metrics; marked e2e like the file.

