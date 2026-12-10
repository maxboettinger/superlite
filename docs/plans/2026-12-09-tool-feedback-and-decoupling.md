# Plan: feedback targets that reach GitHub, no fixed maxapp name, one member-call interface

**Goal:** `sl feedback add --target T` files or comments on a GitHub issue at once (#1646); superlite runs without a fixed `maxapp` name or a copy of maxapp's tree layout (#1648); outside callers get superlite's member-call lifecycle through `member_call.py` and `sl member_call` (#1647, built on B509).
**Architecture:** new stdlib modules beside `feedback.py` (targets, GitHub filing) and one `ship_tool.py` config reader; call sites read the tool name from it; a Stop hook reminds once per session; SessionEnd retries the offline entries; `member_call.py` holds the member-call run lifecycle that `sl opinion` and outside callers share.
**Tech stack:** Python 3.11 stdlib scripts in `skills/subagent-driven-development/scripts/` (every code line keeps the repo's `# O(...)` comment), bash hooks with builtins only, pytest in `tests/scripts/`; `uv run ruff check` and `uv run ty check` pass.
**Spec:** docs/superlite/specs/2026-12-09-tool-feedback-and-decoupling-design.md
**Detail:** contracts
**Wave0:** none
**Edges:** hard
**Max chars:** 40000
**Coverage:** off (the spec comes from main with Max's decisions; its Council, Rules, Stop conditions and Research sections are lead steps, not tasks)

## Global constraints

- Tests never run the real `gh`, `ssh` or `maxapp`. Fake `gh`: copy `fake_gh` from `tests/scripts/test_feedback_auto.py:55-76`. Hook tests: copy `run()` of `tests/scripts/test_final_review_check.py:39-58`.
- `tests/conftest.py` (B1) sets `SUPERLITE_SHIP_TOOL=maxapp` and `SUPERLITE_FEEDBACK_FILING=off` for the whole suite; a test of another value sets it with `monkeypatch`.
- Existing tests stay green unchanged unless the task names them.
- Do not touch `skills/using-superlite/SKILL.md`, `docs/tools.md`, `docs/hooks.md` or `docs/fleet.md`: running batches B484, B492 and B509 change them; only D2 does, after they merge.
- New names stay: no rename of existing functions such as `testcmd.read_maxapp` or `is_maxapp_command`.

## Requirements map

| Requirement | Tasks |
|---|---|
| #1646 targets from config, superlite default | F1, F3 |
| #1646 dedup, comment or new issue, privacy check | F2, F3 |
| #1646 offline fallback retried at next add and session end | F3, F5 |
| #1646 once-per-session Stop reminder | F4 |
| #1646 rule text for sessions, docs | D1, D2; the using-superlite line, docs/hooks.md and docs/fleet.md go to main's follow-up after B492 |
| #1648 ship and test tool name from config, fallback | B1, B2, B3, B4, B5 |
| #1648 tree path from the remote tree command | B6 |
| #1648 no fixed name, enforced | B8 |
| #1648 run-active for outside hooks | B7, D2 (tools.md row); the docs/hooks.md line goes to main's follow-up after B492 |
| #1647 member-call interface | M1, M2, M3, D2 |

```mermaid
flowchart LR
  CLI["sl feedback add --target"] --> TG[feedback_target]
  CLI --> GH[feedback_github] --> G[(gh issue list, comment, create)]
  CLI --> SC[(feedback-filing.json)]
  STOP[hooks/feedback-reminder] -.reminds.-> CLI
  END[hooks/session-end] --> RETRY["sl feedback retry"] --> GH
  ST[ship_tool] --> TC[testcmd, suite_stamp] & RT[run_tests] & SH[backlog ship side] & MSG[finish, plan_tools, briefs]
  RW[fleet_remote_worker] --> FR["fleet_remote.tree_path, host_home"] --> RTC[(configured remote_tree push and drop)]
```

```mermaid
flowchart LR
  F1[targets]
  F2[github filing]
  F3[feedback cli]
  F4[stop reminder]
  F5[session-end retry]
  F6[triage per repo]
  B1[ship_tool]
  B2[testcmd]
  B3[run_tests]
  B4[ship side]
  B5[messages]
  B6[remote tree]
  B7[run active]
  B8[guard test]
  D1[config docs]
  D2[tool docs]
  M1[member_call]
  M2[opinion on it]
  M3[stand-in, docs]
  %% taskgraph
  F1 --> F3
  F2 --> F3
  F3 --> F5
  F3 --> F6
  F6 --> D1
  B1 --> B2
  B1 --> B4
  B2 --> B3
  B2 --> B5
  B3 --> B8
  B4 --> B8
  B5 --> B8
  B6 --> B8
  F3 --> D1
  B4 --> D1
  D1 --> D2
  B7 --> D2
  B2 --> D2
  D2 --> B8
  M1 --> M2
  M1 --> M3
  M3 --> D2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  F2 GitHub filing :f2, 0, 1194s
  F3 feedback CLI :f3, 1194, 1151s
  F6 triage per destination :f6, 2345, 1127s
  D1 config and feedback docs :d1, 3472, 1233s
  section lane 2
  B6 remote tree path :b6, 0, 1184s
  M3 council stand-in and docs :m3, 1184, 1130s
  F5 SessionEnd retry :f5, 2345, 1117s
  B8 no fixed name enforced :b8, 3489, 1107s
  section lane 3
  M1 member-call module :m1, 0, 1184s
  M2 sl opinion on the interface :m2, 1184, 1112s
  section lane 4
  F4 Stop reminder :f4, 0, 1130s
  B5 printed names :b5, 2286, 1204s
  section lane 5
  F1 feedback targets :f1, 0, 1118s
  B3 run_tests :b3, 2286, 1140s
  section lane 6
  B7 run active two folders :b7, 0, 1117s
  section lane 7
  B1 ship_tool :b1, 0, 1110s
  B4 ship side :b4, 1110, 1211s
  section lane 8
  B2 testcmd and stamps :b2, 1110, 1176s
```

critical path: F2 → F3 → F6 → D1 (78.4 min) · peak width 8 · predicted build 78.4 min · predicted total ≈ 111.6 min

## Feedback (#1646)

App type: CLI over a network tool. Categories: protocol, encoding, state, file. Risks: private text on a public repo, one entry filed twice, an entry lost when `gh` fails.
**Probe entry:** call=feedback_target.parse_targets · raises=TargetError

### F1 feedback targets · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/feedback_target.py, tests/scripts/test_feedback_target_1646.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** "Max's decisions (2026-12-09)"
**Consumes:** none (stdlib only)
**Produces:** `feedback_target.Target(name: str, repo: str, commands: tuple[str, ...] = (), paths: tuple[str, ...] = ())` frozen dataclass · `feedback_target.TargetError(ValueError)` · `feedback_target.parse_targets(text: str) -> dict[str, Target]` · `feedback_target.load_targets(home: Path) -> dict[str, Target]` · `feedback_target.resolve(key: str | None, targets: dict[str, Target], default_repo: str | None) -> Target`
  e.g. `parse_targets('{"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}')` -> `{"max-core": Target("max-core", "o/max-core", ("council",), ())}`
  e.g. `resolve("council", <that>, "o/superlite")` -> `Target("max-core", "o/max-core", ("council",), ())`
  e.g. `resolve(None, {}, "o/superlite")` -> `Target("superlite", "o/superlite")`
**Review Focus:** `test_bad_repo_refused`: repo `"no-slash"` raises TargetError; `test_path_glob`: key `~/src/tools/hooks/x.sh` matches paths `["~/src/tools/**"]`
**Test code:** `test_parse_example` (first e.g.); `test_resolve_command_alias` (second); `test_default_superlite` (third); `test_unknown_names_known`: `resolve("nope", {"a": Target("a","o/a")}, "o/s")` raises TargetError whose text holds `unknown feedback target nope` and `a`; `test_missing_file_empty`: `load_targets(tmp)` -> `{}`; `test_bad_file_warns`: file `{` -> `{}` and stderr `feedback: ignoring <path>: ...`; `test_no_default_repo`: `resolve(None, {}, None)` raises TargetError.
**Notes:** file `<home>/feedback-targets.json`, shape `{"targets": {NAME: {"repo": "OWNER/NAME", "commands": [...], "paths": [...]}}}`. Names match `^[A-Za-z0-9._-]+$`, repos `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`. resolve order: None or `superlite` with no configured `superlite` gives the default; a configured name; a target whose `commands` holds the key (targets sorted by name); a key holding `/` or starting `~` matched with `fnmatch` against each expanded glob; else TargetError.

### F2 GitHub filing · Complexity 5 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/feedback_github.py, skills/subagent-driven-development/scripts/feedback_privacy.py, tests/scripts/test_feedback_github_1646.py
**Components:** 2
**LOC owned:** 220
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `feedback.tokens`, `feedback.match_issue` (existing) · `feedback_privacy.private_hits`, `feedback_privacy.visibility`, `feedback_privacy.allowed` (existing)
**Produces:** `Filing(status: str, url: str = "", why: str = "")` frozen dataclass, status `commented|filed|held|pending` · `issue_title(text: str, prefix: str = "") -> str` · `issue_body(entry: dict) -> str` · `local_names(repo: str) -> list[str]` · `file_entry(entry: dict, repo: str, prefix: str = "") -> Filing`
  e.g. `issue_title("sl fleet wait hangs. It never returns")` -> `"sl fleet wait hangs"`
  e.g. `issue_title("plan skips neon", "council")` -> `"council: plan skips neon"`
  e.g. open issue `{"number": 7, "title": "fleet wait hangs forever", "url": "https://github.com/o/r/issues/7"}`, entry text `fleet wait hangs after a worker dies` -> `Filing("commented", "https://github.com/o/r/issues/7")`
**Review Focus:** `test_private_text_public_repo_held`: entry text naming a project of the local inbox, `gh repo view` says PUBLIC -> `Filing("held", why=...)`, `why` holds no matched text and no `issue create` call; `test_gh_failure_pending`: `gh issue list` exits 1 -> `Filing("pending", why=<last stderr line>)`; `test_filing_off`: `SUPERLITE_FEEDBACK_FILING=off` -> `Filing("pending", why="filing off (SUPERLITE_FEEDBACK_FILING=off)")` and no gh call.
**Test code:** the three e.g. lines; `test_no_match_files_new`: no matching title -> `gh issue create --repo o/r --title <issue_title> --body-file -`, `Filing("filed", "<url gh printed>")`; `test_body_carries_id`: `issue_body` ends with `Feedback ids: <id>` after a `Kind: K · version V · harness H` line; `test_title_cut`: a 200-character first sentence gives a title of at most 80 characters, cut at a word.
**Notes:** order: privacy (title and body against `local_names(repo)` plus `allowed()`; on a hit, held unless `visibility(repo)` is PRIVATE or INTERNAL), then `gh issue list --repo R --state open --json number,title,url --limit 300` (timeout 30), `match_issue(tokens(text), issues)`, then `gh issue comment N --repo R --body-file -` or `gh issue create`. `local_names` is `private_names` limited to this machine's inbox: add a `hosts: bool = True` parameter to `feedback_privacy.private_names`; no ssh. Import `feedback` lazily inside functions.

### F3 feedback CLI · Complexity 6 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_add_target_1646.py
**Components:** 1
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `load_targets`, `resolve`, `Target` (F1) · `file_entry`, `Filing` (F2)
**Produces:** CLI `feedback.py add [--target NAME]`, `feedback.py targets`, `feedback.py retry [--quiet]` · `retry_pending(quiet: bool = False) -> int` (entries filed or commented)
  e.g. `sl feedback add --target council "plan skips neon"` with a max-core target -> stdout `feedback filed: https://github.com/o/max-core/issues/9 (<id>)`
  e.g. `gh` down -> `feedback kept offline: <why> (<id>); the next sl feedback add or session end retries it`, exit 0
**Review Focus:** `test_unknown_target_writes_nothing`: exit 2, stderr lists known targets, inbox unchanged; `test_two_retries_file_once`: two `retry` processes started together over one pending entry give one `issue create` call; `test_held_stays_untriaged`: a held entry is listed by `triage` and not retried.
**Test code:** `test_add_files_and_marks`: fake gh, `add "x y z"` -> one create call, sidecar `feedback-filing.json` has the id with status `filed` and its url, `feedback-triaged.json` holds the id; `test_offline_then_retry`: gh exits 1 on add, then `retry` with a working gh files it; `test_next_add_retries_older`: a pending entry is filed by the next `add`; `test_targets_lists_default`: `targets` prints `superlite <repo> (default)` and one line per configured target; `test_auto_stays_inbox`: `add_auto` makes no gh call.
**Notes:** the entry stores `target` and `repo` (the resolved repo, used by later retries). Pending: a local entry with `target` whose id is neither in the sidecar with a final status nor triaged. Every filing runs under one lock file `<home>/feedback-filing.lock` (reuse the inbox's lock helper); `retry` takes it without waiting and exits 0 when another holds it; `add` waits for it. Prefix the title with the target name unless the target is `superlite`. `add_auto` and the inbox format stay as they are. No telemetry change.

### F4 Stop reminder · Complexity 4 · Est. context 30k
**Owns:** hooks/feedback-reminder, hooks/hooks.json, tests/scripts/test_feedback_reminder_1646.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** "Rulings (main, vetoable)"
**Consumes:** `sl_tel_session_file` (existing, hooks/telemetry.sh), `superlite_harness` (existing)
**Produces:** hook `hooks/feedback-reminder` (Stop): the first stop of a session prints `{"decision":"block","reason":R}`; every later stop prints nothing
**Review Focus:** `test_second_stop_silent`; `test_skips_print_mode`: `CLAUDE_CODE_ENTRYPOINT=sdk-cli` prints nothing and writes no marker; `test_skips_worker`: `SUPERLITE_FLEET_WORKER=W3` prints nothing; `test_stop_hook_active`: `"stop_hook_active": true` prints nothing; `test_bad_input_silent`: stdin `{` exits 0 silent.
**Test code:** `test_first_stop_blocks`: payload `{"session_id": "s1", "cwd": <tmp>}` -> exit 0, `decision` `block`, reason holds `sl feedback add` and the absolute path of `scripts/sl`; marker `<SUPERLITE_HOME>/telemetry/sessions/s1.fbremind` exists.
**Notes:** R: `superlite: did a tool fail or confuse you this session (superlite, or one that <abs sl> feedback targets lists)? File each problem now: <abs sl> feedback add [--target NAME] "<what, where, expected>"; it reaches GitHub at once. Nothing to report: end your turn.` Skip also a T3 child (`superlite_harness`, `t3-child`). Register it as a third Stop entry; `test_hooks_contract.py` must stay green.

### F5 SessionEnd retry · Complexity 3 · Est. context 25k
**Owns:** hooks/session-end, tests/scripts/test_session_end_feedback_1646.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `feedback.py retry --quiet` (F3)
**Produces:** `hooks/session-end` removes `<sid>.fbremind`; when `<SUPERLITE_HOME>/feedback-pending` exists (a bash `[ -e ]` test) and `SUPERLITE_FLEET_WORKER` is unset, it starts `<plugin>/skills/subagent-driven-development/scripts/sl feedback retry --quiet` with `nohup ... >/dev/null 2>&1 &` then `disown`
**Review Focus:** `test_session_end_fast`: the hook returns in under 1 s while the fake gh sleeps 5 s; `test_no_marker_no_spawn`: no `feedback-pending` file starts no process (a fake `sl` that writes a file is never run); `test_worker_no_spawn`: `SUPERLITE_FLEET_WORKER=W2` starts none.
**Test code:** `test_retry_files_pending`: a pending entry and its `feedback-pending` marker, fake gh on PATH, `SUPERLITE_FEEDBACK_FILING` deleted; after the hook, `feedback-filing.json` shows `filed` within 10 s; `test_fbremind_removed`.
**Notes:** the hook stays silent and exits 0 always; update its header comment. F3 keeps `feedback-pending` present while any entry is pending.

## Tool name and tree layout (#1648)

App type: CLI and config. Categories: state, protocol, encoding. Risks: unset tool, a tool value holding `/`, spaces or regex characters, a failed drop after the first push.
**Probe entry:** call=ship_tool.valid

### B1 ship_tool · Complexity 2 · Est. context 22k
**Owns:** skills/subagent-driven-development/scripts/ship_tool.py, tests/scripts/test_ship_tool_1648.py, tests/conftest.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** "Rulings (main, vetoable)"
**Consumes:** `state.home() -> Path` (existing)
**Produces:** `name() -> str | None` · `valid(text: str) -> bool` · `missing(what: str) -> str`
  e.g. env `SUPERLITE_SHIP_TOOL=maxapp` -> `name() == "maxapp"`
  e.g. no env, `<home>/machine.json` `{"ship_tool": "acme"}` -> `"acme"`; `{"ship_tool": "a b"}` -> `None` and one stderr line `superlite: ignoring ship_tool a b: not a command name`
  e.g. `missing("ship")` -> `no ship tool configured for ship: set "ship_tool" in <home>/machine.json or SUPERLITE_SHIP_TOOL (docs/config.md)`
**Test code:** the three e.g. lines; `test_empty_env_is_unset`: `SUPERLITE_SHIP_TOOL=""` gives None without reading machine.json; `test_valid`: `valid("maxapp")` True, `valid("../x")`, `valid("a b")`, `valid("")` False.
**Notes:** `valid`: `^[A-Za-z0-9][A-Za-z0-9._-]*$`. `tests/conftest.py`: at import set `os.environ["SUPERLITE_SHIP_TOOL"] = "maxapp"` and `os.environ["SUPERLITE_FEEDBACK_FILING"] = "off"`.

### B2 testcmd and stamps · Complexity 5 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, skills/subagent-driven-development/scripts/suite_stamp.py, tests/scripts/test_testcmd_ship_tool_1648.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `ship_tool.name`, `ship_tool.valid` (B1)
**Produces:** existing testcmd and suite_stamp functions read the tool name: marker `.<tool>`, `shutil.which(<tool>)`, `<tool> test`, the stamp folder `<git common dir>/<tool>/test`; tool unset: no tool detection, no stamp
**Review Focus:** `test_unset_ignores_marker`: `.maxapp` file plus a fake `maxapp` on PATH and tool unset -> testcmd proposes no `maxapp test`; `test_regex_escaped`: tool `a.b` does not match the command `axb test`.
**Test code:** `test_other_tool`: tool `acme`, `.acme` marker, fake `acme` on PATH -> the proposed command is `acme test`; `test_stamp_folder_follows_tool`: tool `acme` reads stamps under `<common>/acme/test`.
**Notes:** build every pattern from `re.escape(tool)`. String literals outside docstrings must not name `maxapp` (B8 checks).

### B3 run_tests · Complexity 6 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_ship_tool_1648.py
**Components:** 1
**LOC owned:** 160
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `ship_tool.name` (B1) · `testcmd.is_maxapp_command`, `testcmd.read_maxapp` (B2)
**Produces:** run_tests recognises, places and names the configured tool's `test`, `build`, `smoke` and `remote` commands; tool unset: a command whose first word is any name runs as a plain command
**Review Focus:** `test_unset_plain`: tool unset, test command `maxapp test` runs as a plain command with no placement; `test_other_tool_detected`: tool `acme`, command `acme test` is detected where `maxapp test` was.
**Test code:** the two Review Focus tests.
**Notes:** run_tests.py has about 46 matching lines; change code and printed text, keep comments.

### B4 ship side · Complexity 5 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/batch_waits.py, skills/subagent-driven-development/scripts/fleet_waits.py, tests/scripts/test_ship_side_tool_1648.py
**Components:** 3
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `ship_tool.name`, `ship_tool.missing` (B1)
**Produces:** ship runs `[<tool>, "ship", "-C", <worktree>, ...]`; tool unset: no subprocess, the batch takes its existing failed-ship path with the `missing("ship")` text; slot check runs `<tool>-slot --busy` and is skipped when unset; the lead allow rule is `Bash(<tool> ship *)`, none when unset; wait detection matches the configured tool
**Review Focus:** `test_unset_ship_refuses`: tool unset -> no subprocess call, output holds `no ship tool configured for ship`; `test_lead_rule_follows_tool`: tool `acme` -> lead allow rule `Bash(acme ship *)`.
**Test code:** the two Review Focus tests; `test_slot_unset_skipped`: tool unset -> the machine line has no `build slots` part.

### B5 printed names · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/backlog_state.py, skills/subagent-driven-development/scripts/golden_remote.py, tests/scripts/test_printed_tool_name_1648.py
**Components:** 3
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `ship_tool.name` (B1) · `testcmd.read_maxapp` (B2)
**Produces:** messages and briefs name the configured tool (`acme ship`, `acme test`); tool unset: `the ship tool`; golden_remote's command word and CI shim path `scripts/ci/<tool>` follow the tool
**Test code:** `test_stamp_line_other_tool`: tool `acme`, `.acme` with `test_paths` -> `finish.stamp_line` holds `run acme test in`; `test_stamp_line_unset`: tool unset -> `stamp: none (no ship tool configured ...)`.

### B6 remote tree path · Complexity 6 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet_remote.py, skills/subagent-driven-development/scripts/fleet_remote_worker.py, skills/subagent-driven-development/scripts/fleet_remote_collect.py, tests/scripts/fixtures/fleet/remote-tree, tests/scripts/test_fleet_remote_tree_path_1648.py, tests/scripts/test_fleet_remote_worker.py
**Components:** 2
**LOC owned:** 180
**Tests:** fast
**Model:** sonnet
**Covers:** "Rulings (main, vetoable)"
**Consumes:** `fleet_remote.push`, `fleet_remote.drop` (existing) · `herdr_client.machines` (existing)
**Produces:** `fleet_remote.tree_path(label: str, root: str | Path, name: str, base: str, timeout_s: int = 120) -> str` · `fleet_remote.host_home(label: str, timeout_s: int = 20) -> str`
  e.g. fake remote tree command printing `/home/u/t/r/w3` on push -> `tree_path("mxn", "/p", "w3", "abc")` == `/home/u/t/r/w3`, its log shows push then drop
  e.g. fake ssh printing `/home/u` -> `host_home("mxn")` == `/home/u`; ssh failing -> `RemoteError("mxn: cannot read the host home: <why>")`
**Review Focus:** `test_drop_failure_blocks`: drop exits 1 -> RemoteError, the spawn reports BLOCKED; `test_kept_names_sha`: a collect conflict message names the fetched sha, not a `refs/...` path.
**Test code:** the e.g. lines; `test_spawn_maps_pushed_path`: spawn maps the prime to the path tree_path returned.
**Notes:** spawn: `tree = tree_path(label, project, name_, base)` before the mapping, then the existing start-commit push; `host_home` runs `$SUPERLITE_SSH` (default `ssh`) with `-o BatchMode=yes -o ConnectTimeout=10 <herdr target of label> 'printf %s "$HOME"'`; it replaces `remote_home(plugin)` for `fra.pick`. Delete `fleet_remote.remote_home` and `fleet_remote_worker._repo_name`.

### B7 run active, two folders · Complexity 3 · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/run.py, tests/scripts/test_run_active_both_1648.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Covers:** "Rulings (main, vetoable)"
**Consumes:** `state.resolve`, `status.active` (existing)
**Produces:** `sl run active --session SID --plan DIR` checks the session's bound folder and DIR's folder; exit 0 when either holds an active run; `--json` adds `"checked": [<folders>]`
**Test code:** `test_session_idle_checkout_active`: binding to an idle folder, DIR with an active run -> exit 0; `test_both_idle`: exit 1; `test_session_only_unchanged`: the existing one-argument forms give their current results.

### B8 no fixed name, enforced · Complexity 2 · Est. context 20k
**Owns:** tests/scripts/test_no_fixed_tool_name_1648.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** "Definition of done"
**Consumes:** none (reads files)
**Produces:** none (a test)
**Test code:** `test_no_tool_literal`: every `ast.Constant` string in `skills/subagent-driven-development/scripts/*.py`, docstrings of modules, classes and functions excluded, f-string parts included, has no `maxapp` (any case); offenders listed as `file:line: text`; `test_no_layout_helpers`: no function `remote_home` or `_repo_name` in those files; `test_shell_scripts`: `scripts/sl` lines that are not comments hold no `maxapp`.

### F6 triage per destination · Complexity 4 · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_triage_repo_1646.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `feedback.py triage` (existing), entry fields `file_target`, `file_repo` (F3)
**Produces:** `triage` groups and matches only entries whose `file_repo` is absent or equals the triage repo; entries held for another repo are left out of the groups and listed after them as one line per repo: `held for <repo>: N entries (sl feedback show <ids>)`; `--json` adds `"held_other": {<repo>: [<ids>]}`
**Review Focus:** `test_other_repo_not_grouped`: a held entry with `file_repo` `o/max-core` and the same words as a superlite entry is not in the superlite group; `test_legacy_entries_unchanged`: entries without `file_repo` group as before.
**Test code:** the two Review Focus tests; `test_held_line_names_repo`: the text output ends with `held for o/max-core: 1 entries (sl feedback show <id>)`.
**Notes:** filed entries are triaged already; the `filed: #N` matching stays as it is.

## Member calls (#1647)

App type: library plus CLI over the t3 workflow tool. Categories: state, protocol, file. Risks: a record or ref of one caller touched by another, `sl opinion` behaviour drifting, a thread left unsettled.
**Probe entry:** none (every entry takes a Space or starts t3 workflow runs; M1's `test_bad_prefix_raises` covers the prefix check)

### M1 member-call module · Complexity 6 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/member_call.py, skills/subagent-driven-development/scripts/opinion_records.py, skills/subagent-driven-development/scripts/opinion_git.py, skills/subagent-driven-development/scripts/opinion_run.py, skills/subagent-driven-development/scripts/opinion_t3.py, skills/subagent-driven-development/scripts/opinion_cleanup.py, tests/scripts/test_member_call_1647.py
**Components:** 2
**LOC owned:** 180
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `t3_client.settle_line` (B509, on main), `opinion_t3.codex_instance`, `opinion_records.claim`, `opinion_git.snapshot`, `opinion_cleanup.cleanup` (existing)
**Produces:** `member_call.Space(state_dir: Path, ref_prefix: str, caller: str)`, a frozen dataclass whose `__post_init__` calls `member_call.check_prefix(prefix: str) -> str`, which returns a prefix that starts with `refs/`, ends with `/` and holds no `..`, and raises ValueError otherwise (e.g. `check_prefix("refs/council/")` -> `"refs/council/"`, `check_prefix("council")` raises); e.g. `Space(sd / "opinions", "refs/superlite/opinion/", "sl opinion")`. Records live in `<state_dir>/threads/<nonce>.json`, the lock in `<state_dir>/lock`, snapshot refs under `ref_prefix`, run titles start with `caller`.
**Produces:** `member_call.start(space, member, model, brief, schema, root, *, stage="", extra=None, timeout=900.0) -> dict`, claim, snapshot, start and poll as `opinion._via_t3` does today; e.g. `{"status": "ok", "output": {"verdict": "APPROVE"}, "nonce": "ab12", "thread": "t-1", "worktree": "/x/.t3/worktrees/t3-ab12", "lines": []}`; a member with an open record gives `{"status": "skipped", "why": "previous thread not finished", "nonce": None}`.
**Produces:** `member_call.read(space, nonce) -> dict | None`, the record; e.g. `{"nonce": "ab12", "member": "astra", "state": "pending", "thread": "t-1", "ref": "refs/council/ab12"}`; an unknown nonce gives None.
**Produces:** `member_call.close(space, nonce=None, *, wait=False, limit_s=120.0) -> tuple[int, list[str]]`, today's cleanup for one record or every open record of the space; the pass that closes a record adds the settle line; e.g. `(0, ["t3-settle: call t3_thread_organize action=settle threadId=t-1"])`; a running call gives `(0, ["opinion: astra run r-1 is running"])` and the record stays open.
**Produces:** `member_call.settle(space, nonce) -> list[str]`, the settle line of a `done` record with a thread, else `[]`.
**Produces:** `sl member_call start|read|close|settle --state-dir D --ref-prefix P --caller C [--json]`; start takes `--member --model --root --brief-file --schema-file [--stage S] [--timeout N]` and prints the start dict; read `--nonce N` prints the record, or `null` with exit 1; close `[--nonce N] [--wait]` prints `{"rc": 0, "lines": [...]}`; settle `--nonce N` prints the lines.
**Notes:** the generic modules take the space values as arguments whose defaults are today's opinion values, so every existing opinion test passes unchanged; the review-stage guard stays keyed on `stage`.
**Test code:** fake t3 of tests/scripts/test_opinion_t3.py (`_t3fake.install`, its `world` git repo). `test_council_space_round_trip`: `Space(tmp/"run", "refs/council/", "council")`, start gives ok, the record sits in tmp/run/threads, the ref under refs/council/, the title starts with "council "; close returns the settle line, the ref is gone, the record is done. `test_open_record_skips`, `test_read_unknown_none`, `test_settle_only_done`, `test_bad_prefix_raises`, `test_opinion_defaults_unchanged` (`<sd>/opinions/threads`, `refs/superlite/opinion/`).

### M2 sl opinion on the interface · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/opinion.py, tests/scripts/test_opinion_member_call_1647.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `member_call.Space`, `member_call.start`, `member_call.close` (M1)
**Produces:** `opinion._via_t3` calls `member_call.start` with `Space(sd / "opinions", opinion_git.OPINION_REF, "sl opinion")`, and `sl opinion cleanup` calls `member_call.close` on that space; output and exit codes stay as they are.
**Test code:** `test_via_t3_uses_member_call`: a fake `member_call.start` sees the opinion space and its result reaches the caller unchanged; `test_cleanup_uses_member_call`. Verify also runs tests/scripts/test_opinion_t3.py, test_opinion_cli.py and test_opinion_cleanup.py unchanged.

### M3 council stand-in and docs · Complexity 3 · Est. context 30k
**Owns:** tests/scripts/test_member_call_council_1647.py, docs/member-call.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** `sl member_call` CLI (M1)
**Produces:** docs/member-call.md: the four subcommands, their flags, JSON shapes and exit codes; the space values of `sl opinion` and of a council caller; what a caller does with returned lines (`t3-settle:` and `t3-stop:` lines are for the coordinator model); what council has that the interface lacks yet (a partial `paths` snapshot, a start on the caller's commit with `keep_ref`, cleanup per member, a stop line said once).
**Test code:** `test_council_stand_in_cli`: the test uses only subprocess and json (no superlite import): `sl member_call start ... --caller council --json` with the fake t3, then `read --nonce`, then `close --nonce`; asserts status ok, the record moves from pending to done, close prints the settle line, the `refs/council/` ref is gone.

## Council round 1 rulings (dispatched tasks)

Dispatched blocks stay as written; these rulings bind them and their reviews.
- F1: `resolve(None, ...)` returns a configured `superlite` target; with none and no default repo it raises TargetError.
- F2: title and body pass the `ENV_SECRET` redaction before `gh`; `local_names` keeps the `feedback-hosts` names (full and short) without ssh; `file_entry(entry, repo, prefix, retry=False)` checks the entry id in open issue bodies and comments before any write (with `retry=True` also issues closed within 30 days) and returns `Filing("filed", url, why="already on GitHub")` when found; one `feedback_privacy` function holds the hit check and the visibility gate for `cmd_file` and `file_entry`.
- F3: entry fields `file_target` and `file_repo`; a plain add files to the superlite default; the default repo is `origin_repo(PLUGIN_ROOT)` only, none keeps the entry offline with one line; pending needs `file_repo` and kind not `auto`; `feedback.py` flocks `feedback-filing.lock` itself (`LOCK_NB` for retry, a bounded 5 s wait for add, then the entry stays offline; `msvcrt` where `fcntl` is missing); `feedback-pending` exists while an entry is pending.
- B2: the remote forms (`<tool> remote`), the suite_stamp word checks and every `.maxapp` string follow the configured tool, with a test for `<tool> remote test`.
- B4: the tool check runs at every ship entry point before any lock, fetch, sync or bump.
- B6: list the host's trees first; a pre-existing tree of the same name is BLOCKED and never dropped; only a tree this spawn created is dropped; a test keeps a pre-existing tree with edits.
- B7: combined mode reads the session binding and the plan folder independently.
- Rollout: `"ship_tool": "maxapp"` is set in this Mac's and mxn's machine.json; maxbook was unreachable.

## Council round 2 rulings (dispatched tasks)

- F2 (fixer FX-F2-1): with `retry=True` the id is also searched across all states with `gh issue list --state all --search <id>`; a failed search keeps the entry pending with no write. `match_issue` compares the entry's title words with issue titles, not the whole text. A fresh entry (`retry=False`) lists `number,title,url` only.
- F6 (W29): remote reads also drop the host's filed and triaged ids; `--brief` writes only entries eligible for the triage repo; printed steps carry `--repo`; `add` writes `feedback-pending` before the append; `cmd_mark` holds `feedback-filing.lock`.
- F3 (fixer FX-F3-1, after F6): after a gh failure for a repo, that repo's other pending entries stay pending with no gh call in the same run; `file_target` stores the key the caller passed and the title prefix is that key; the golden seal env sets `SUPERLITE_FEEDBACK_FILING=off`.
- B6 (fixer FX-B6-2): the spawn counts the tree as its own only after the final push returned the path.
- Done line of #1648: no string constant outside docstrings and no non-comment line of `scripts/sl` names maxapp; identifiers, comments and docstrings keep the name (a rename would touch files other batches change).
- B6 keeps the probe; a read-only path verb for `remote_tree` is filed in max-core.
- Order: "#1646, then #1648" is a priority; tasks with disjoint files run in parallel.

## Council round 3 rulings (dispatched tasks)

- F2 (fixer FX-F2-2): the title match uses `tokens(issue_title(text))` without the target prefix; with no title match it falls back to the whole scrubbed text, which matches only an issue title of 3 or more words that all appear in the text.
- F3/F6 (fixer FX-F3-2, after the F6 review): the triage repo is `--repo`, else `origin_repo(PLUGIN_ROOT)`, never the cwd; with no triage repo and an entry that names a repo, triage, `--brief` and `--merge` refuse and ask for `--repo`; the destination filter sits in `collect()`; `add` holds `feedback-filing.lock` across marker, append and filing, so a retry never sees an entry an add is filing; when the bounded wait times out, `add` writes the marker, appends, writes the marker again and leaves the entry pending; retry removes the marker under the lock only when its queue is empty, then re-reads the queue and restores the marker when an entry is pending; the remote filter drops triaged, filed and commented ids and keeps held ones; one ssh call reads a host's inbox and its two state files, and a host whose state cannot be read is skipped with one line; the title prefix is the command alias or target name the caller passed, and the resolved target name for a path match; `fleet.gh_seal_env` also sets `SUPERLITE_FEEDBACK_FILING=off` for sealed leads and workers.
- D1: tests that pin the old `maxapp ship` wording in backlog.md and backlog-main.md move to the new wording (the D1 review claims them).

## Council round 4 rulings (dispatched tasks)

- M1 (its review): every `start` result has `status`, `why`, `output`, `nonce`, `thread`, `worktree` and `lines` (`lines: []` on skipped and fallback); `start` takes `run=""`, stores it in the record and reads `checkpoint_refs(root, run)` for the review guard as `_via_t3` does; `extra` holds caller fields that never overwrite nonce, member, stage, state, ref or run; `Space` gains `exclude: Path | None = None`, the folder the snapshot and the review guard leave out, falling back to `state_dir`; `read` and `settle` accept only nonces of the generated format (ValueError otherwise, CLI exit 2); `check_prefix` also refuses `refs/heads/`, `refs/tags/`, `refs/remotes/` and a bare `refs/`; the CLI runs the profile check `sl opinion` runs, so fleet workers and nested T3 threads are refused; `close` on a call whose starter process died cancels the run, as opinion cleanup does today; the round-trip tests set `SUPERLITE_T3_SETTINGS` to a settings file with an enabled Codex instance, as test_opinion_cli.py does.
- M2: `Space(sd / "opinions", opinion_git.OPINION_REF, "sl opinion", exclude=sd)` and `start(..., run=run)`; `cmd_run`'s calls to `opinion_cleanup.cleanup(only=own)`, `opinion_records.locked` and `open_records` stay as they are.
- M3: docs/member-call.md states that a caller owns its ref prefix alone and that `close` cancels a call whose starter died; the stand-in subprocess gets the same `SUPERLITE_T3_SETTINGS`.
- B6 (fixer FX-B6-3): `tree_name` hashes the resolved state folder, not its parent, so two state folders of one project never share a tree name; every caller keeps using `tree_name(sd, wid)`.
- F3/F6 (FX-F3-2): `--brief` saves the resolved triage repo in the folder; `--merge` checks the saved entries against it, refuses a folder whose entries name another repo, refuses a `--repo` that differs from the saved one, and carries the saved repo into the printed steps; the seal assertions in tests/scripts/test_fleet_lead.py and the fleet seal tests expect `SUPERLITE_FEEDBACK_FILING=off` in sealed envs and its absence in unsealed ones.

## Council round 5 rulings (dispatched tasks)

- B6 (fixer FX-B6-4): a spawn's tree name ends in a random suffix (`<project>-<sha6>/<wid>-<hex6>`), so no other spawn or fleet off/on cycle can produce it; spawn, its error path, stop and collect use the name stored in the worker record, never a recomputed one.
- M1 (fixer FX-M1-1), replacing the round 4 `lines` rule: every result has a `lines` key; the transport's lines from `opinion_t3.ask` pass through unchanged, `[]` only where nothing is reported (open-member skip, no Codex instance); caller metadata goes under the record's `extra` key and never sets a top-level field; `close` passes `space.exclude` (else `state_dir`) to cleanup as the excluded folder, so a record written before `exclude` existed is guarded as before.
- F2 (fixer FX-F2-3): on retry, the comments of each candidate issue are read in full through `gh api --paginate`; a page that cannot be read keeps the entry pending.
- F3/F6 (FX-F3-2): two locks. `add` takes `feedback-filing.lock` (bounded 5 s), then `feedback-queue.lock` around marker plus append, then files; on the filing-lock timeout it takes only the queue lock for marker plus append and leaves the entry pending. Retry holds the filing lock (non-blocking) for filing and takes the queue lock around its empty-queue check plus marker removal. GitHub calls never run under the queue lock. Every path-shaped key (`/`, `~` or `.` at the start), also one matched under `commands`, gets the resolved target name as title prefix. `--merge` of an older folder without a saved repo carries the repo it validated against into every printed step and refuses an entries.json that is not a list of entry records.

## Extra council round rulings (Max's round 6, run 20261209-1130-tool-feedback-plan-extra)

- F1/F2/F3 (fixer FX-F3-3): the default repo is `origin_repo(PLUGIN_ROOT)`, else the GitHub repository in the plugin's package.json `repository.url`; the default applies only when feedback-targets.json is absent, and a file that exists but cannot be read or parsed keeps the entry local with one line naming the file; triage leaves out entries in the retry queue (pending with `file_repo`), so a pending entry has one filing owner, while held and legacy entries stay in triage; before a comment is posted, the filing state records the target issue number, and a retry after an unclear result reads that issue's comments in full before any new post.
- M1 (fixer FX-M1-2): `read`, `settle` and `close` act only on records whose `ref` starts with the space's `ref_prefix`; a record without `ref` counts as the opinion space's.
- D2 --> B8: D2 removes the two messages B8's test finds.
- Ruling: sequential [chain-5c05] - every task on this chain is committed; the D2 --> B8 edge only records that D2 removes the two messages B8's test finds.
- D1 (D2 review): docs/config.md's cost line says the forced extra turn comes after the turn's closing report or question.
- maxbook: `"ship_tool": "maxapp"` stays an open line in the lead's report for main, since ssh to maxbook times out.

## Docs

### D1 config and feedback docs · Complexity 2 · Est. context 25k
**Owns:** docs/config.md, AGENTS.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md
**Components:** 1
**LOC owned:** 50
**Tests:** fast cmd=grep -q "feedback-targets.json" docs/config.md && grep -q "ship_tool" docs/config.md && grep -q "feedback add --target" AGENTS.md && grep -q "ship_tool" skills/subagent-driven-development/backlog.md && grep -q "ship_tool" skills/subagent-driven-development/backlog-main.md
**Model:** sonnet
**Covers:** "Definition of done"
**Consumes:** none (documents F1, F3, B1, B4)
**Produces:** none (docs)
**Notes:** docs/config.md: `feedback-targets.json` shape with one example, superlite as default target, `SUPERLITE_FEEDBACK_FILING=off`; `ship_tool` in machine.json and `SUPERLITE_SHIP_TOOL`, and what unset means for test (project command), ship (refused with the missing text) and slot (skipped). AGENTS.md "Feedback loop": `add` files at once, held entries still go through triage. backlog.md and backlog-main.md: name the ship command as the configured ship tool (`ship_tool`, `maxapp` in Max's setup), including the lead allow rule `Bash(<tool> ship *)`, which a lead gets only when a tool is set. docs/config.md also names the costs Max may veto: the Stop reminder adds one extra turn to the first stop of each interactive session, and immediate filing checks this machine's inbox names plus the `feedback-hosts` names, not the remote inboxes.

### D2 tool docs and messages · Complexity 3 · Est. context 30k
**Owns:** docs/tools.md, skills/subagent-driven-development/fleet.md, commands/backlog.md, skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_remote_1147.py, tests/scripts/test_backlog_user_docs.py, tests/scripts/test_backlog_main_docs.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Covers:** "Rulings (main, vetoable)"
**Consumes:** none (documents F3, B7, M1)
**Produces:** none (docs and two messages)
**Notes:** main's ruling: split D2; docs/hooks.md, docs/fleet.md and skills/using-superlite/SKILL.md wait for B492 and are not touched here. testcmd.py:1106 and :2212: "runs through maxapp remote" names the configured tool (`ship_tool.name()`, the `<tool> remote` form B2 uses), and test_testcmd_remote_1147.py plus the docs/tools.md row pin the new text; tests/scripts/test_no_fixed_tool_name_1648.py then passes. tools.md: `feedback` row gains `--target`, `targets`, `retry`; `run` row gains `active --session SID --plan DIR`; a `member_call` row points at docs/member-call.md. The skill's fleet.md: the busy-line example names `<tool> test`, not `maxapp test`. commands/backlog.md: the lead allow rule and `-C <worktree>` text name the configured ship tool with `maxapp` as Max's value; move only the pins (test_backlog_user_docs.py, test_backlog_main_docs.py) that assert the changed commands/backlog.md text. Verify also runs tests/scripts/test_no_fixed_tool_name_1648.py and tests/scripts/test_sl_form.py.

## Self-review

Coverage: every #1646, #1647 and #1648 line of the spec's Definition of done maps to a task; the real filing check and the inbox triage are lead steps after F3. No placeholders. Consumes match Produces. Each edge carries code a later test runs. No two parallel tasks share a file.
