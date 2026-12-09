# B523: the brief check warns on research briefs that ask for commands outside RESEARCH_BASH (#1610)

**Goal:** `fleet brief check`, `fleet spawn --brief` and `fleet send --brief` warn when a research brief asks for a command that hooks/researcher-bash refuses (pytest, hyperfine, `time`, a CLI's `list`/`show`/`--help` call, a test script or script path), as they already warn for web access without `--web`.
**Architecture:** one more branch in `fleet_roles.brief_warnings`: `fleet_roles.brief_commands` finds the commands a brief names, `research_bash_refusal` judges each, and refused ones go into one warning line. The three callers pass the run folder, so lines the brief copied from the lead brief's standing note and worker-rule sentences (`findings.unquoted(text, sd)`) are skipped.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1610.md (issue #1610 body, section 1, and the owner's comments, section 2)
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: skills/subagent-driven-development/scripts/fleet_roles.py and tests/scripts/test_research_bash_check_987.py (this batch's), plus three one-line caller edits in skills/subagent-driven-development/scripts/fleet.py and skills/subagent-driven-development/scripts/fleet_io.py and one paragraph in docs/fleet.md (no started batch holds them). Never edit any other file.
- Existing warnings keep their text and order (web, simulator, remote read); the new warning comes last. Existing tests in tests/scripts/test_fleet_roles_brief_1363.py, test_fleet_roles_remote_1385.py, test_fleet_spawn_brief_rules_1363.py, test_fleet_brief_check_1250.py, test_fleet_spawn_brief_missing_1472.py and test_research_bash_check_987.py stay green unchanged.
- `RESEARCH_BASH`, `RESEARCH_DENY`, `research_bash_refusal` and the hook stay unchanged.
- Standing note from main, binding: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b523-brief-check-research-bash/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Understanding: three reports (issue body, two owner comments) had research workers end BLOCKED, NEEDS_CONTEXT or DONE_WITH_CONCERNS because their brief asked for pytest, hyperfine, `time`, a CLI's read-only `list`/`show`/`--help` calls or a test script on a remote host, which hooks/researcher-bash refuses. The brief check said nothing. Success: the brief check warns for each such command and stays quiet on briefs that only quote file paths, symbols, options, output lines, allowlisted commands or the copied standing note.

Ruling: warning only; the comment's alternative (let the research role run read-only calls of a CLI the brief names) is not built, because a brief would then widen a permission and the hook cannot tell which subcommands of an unknown CLI are read-only (lead's ruling).
Ruling: a brief names a command in three places: a backticked span, a line of a fenced block whose info string is empty or a shell (sh, bash, zsh, shell, console, shell-session; a leading `$ ` is dropped, `#` lines skipped), and a prose run step (run, execute or invoke, an optional "the", "test" and "script", then a script path). A span or fence line counts when its first word is a program on this machine's PATH (`shutil.which`, a word of letters, digits and `_.+-`) or a script path, and it has arguments, or (a single word) its clause holds a run cue (run, execute, invoke, time, benchmark, measure). A span or run step whose clause holds never, not, don't or no is skipped. A clause is the line's text before the span, after the last `.`, `;`, `:`, `!` or `?` that a space or the line end follows (lead's ruling).
Ruling: a script path holds a `/` and ends in .sh, .bash, .zsh, .py, .rb or .pl, or is an absolute (or `~/`) path to an executable file, such as the `sl` launcher (lead's ruling).
Ruling: `<...>` placeholders become `x` before `research_bash_refusal` judges a command, so `git show <sha>:docs/x.md` passes (lead's ruling).
Ruling: the warning lists at most 5 commands, each as `` `cmd` (<the hook's reason>) ``, then `, and N more` (lead's ruling).
Ruling: lines copied from the lead brief's standing note and its "copy this sentence into every worker brief." sentences are skipped through `findings.unquoted(text, sd)`; every standing note tells workers to run `sl run_tests` and the simulator sentence names `xcrun simctl create`, so without the skip every research brief would warn (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  C["fleet brief check / spawn --brief / send --brief"] -->|"text, role, web, sd"| W["fleet_roles.brief_warnings"]
  W --> U["findings.unquoted(text, sd)"]
  U --> B["fleet_roles.brief_commands"]
  B --> R["research_bash_refusal per command"]
  R --> L["warning line (#1610) on stderr"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_roles.py: `brief_commands`, its helpers and regexes, the new branch and `sd` parameter of `brief_warnings`.
- skills/subagent-driven-development/scripts/fleet.py: `brief check` (line ~1563) and `spawn --brief` (line ~2314) pass `sd`.
- skills/subagent-driven-development/scripts/fleet_io.py: `send --brief` (line ~2083) passes `sd`.
- docs/fleet.md: one `Research commands (#1610)` paragraph after the `Remote systems (#1385)` paragraph.
- tests/scripts/test_research_bash_check_987.py: the new tests, appended.

## Task graph

```mermaid
flowchart LR
  T1[research command warning]
  T2[plan-pass fixes]
  %% taskgraph
  T1 -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 research command warning :t1, 0, 819s
  T2 plan-pass fixes :t2, 819, 817s
```

critical path: T1 → T2 (27.3 min) · peak width 1 · predicted build 27.3 min · predicted total ≈ 51.6 min

## Brief check

### T1 research command warning · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_research_bash_check_987.py, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_io.py, docs/fleet.md
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** fleet_roles.research_bash_refusal(command: str) -> str | None (existing) · findings.unquoted(text: str, sd: Path | None = None) -> str (existing) · backlog_brief.NOTE_HEAD: str (existing)
**Produces:** fleet_roles.brief_commands(text: str) -> list[str] · fleet_roles.brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str]
  e.g. brief_commands("Run `gh issue list`, `pytest -x tests/a.py` and read `fleet_roles.py`.") -> ["gh issue list", "pytest -x tests/a.py"] (pytest on PATH)
  e.g. brief_commands("Steps: 1. Run tests/scripts/remote_check.sh on mxn.") -> ["tests/scripts/remote_check.sh"]
  e.g. brief_commands("Do not run `pytest -x`.") -> []
**Review Focus:** encoding: unbalanced backticks, a fence never closed, `~~~` fences, a `$ ` prompt, CRLF line ends; deep: a 1 MB brief stays under 1 s; `brief_commands` never raises on any str.
**Test code (verbatim):** append to tests/scripts/test_research_bash_check_987.py:
```python
ON_PATH = {"pytest", "hyperfine", "time", "t3", "python3", "xcrun", "gh", "git", "ls", "maxapp", "fakecli"}
CMD_HEAD = "warning: the brief asks for commands a research worker cannot run: "
CMD_TAIL = ("; it runs only read-only commands (hooks/researcher-bash: git and gh reads, ls, grep, find, cd, xcrun simctl list), "
            "so run them yourself and put their output, or a file holding it, into the brief (#1610)")


@pytest.fixture
def which(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in ON_PATH else None)


def cmd_warning(text, sd=None):
    return [w for w in fr.brief_warnings(text, "research", True, sd=sd) if "(#1610)" in w]


@pytest.mark.parametrize("text,cmds", [
    ("Run `gh issue list --state open`, `git grep -n foo`, `pytest -x tests/a.py` and time it with `hyperfine 'sl x'`.",
     ["gh issue list --state open", "git grep -n foo", "pytest -x tests/a.py", "hyperfine 'sl x'"]),
    ("Read `t3 thread list --help`, `t3 workflow show 12 --json` and `time sl fleet status`.",
     ["t3 thread list --help", "t3 workflow show 12 --json", "time sl fleet status"]),
    ("Steps: 1. Run tests/scripts/remote_check.sh on the remote host.", ["tests/scripts/remote_check.sh"]),
    ("Execute the test script scripts/bench.py, then report.", ["scripts/bench.py"]),
    ("```bash\n$ pytest -q\n# a comment\ngit log -1\n```", ["pytest -q", "git log -1"]),
    ("~~~\npytest -q\n~~~", ["pytest -q"]),
    ("```python\nimport os\npytest -q\n```", []),
    ("Run `pytest`.", ["pytest"]),
    ("The `pytest` fixture and `scripts/x.py` file.", []),
    ("Read `skills/x/fleet_roles.py:353`, `brief_warnings`, `Status: DONE`, `--web`, `not on the allowlist`, `f(x)`.", []),
    ("Do not run `pytest -x`; never run scripts/x.sh. No `hyperfine x` either.", []),
    ("Do not edit files; run `pytest -q`.", ["pytest -q"]),
    ("Run `pytest -q` twice: `pytest -q`.", ["pytest -q"]),
    ("an `unclosed span\n```bash\npytest -q", ["pytest -q"]),
])
def test_brief_commands(which, text, cmds):
    assert fr.brief_commands(text) == cmds


def test_command_warning_text(which):
    got = cmd_warning("Run `gh issue list`, `pytest -x tests/a.py` and `hyperfine 'sl x'`.")
    assert got == [CMD_HEAD + "`pytest -x tests/a.py` (not on the allowlist), `hyperfine 'sl x'` (not on the allowlist)" + CMD_TAIL]


def test_command_warning_comes_last(which):
    got = fr.brief_warnings("Use WebSearch, ssh mac2, then run `pytest -q`.", "research", False)
    assert [w[-7:] for w in got] == ["(#1363)", "(#1385)", "(#1610)"]


def test_command_warning_caps_at_five(which):
    text = " ".join("Run `pytest -k t%d`." % i for i in range(7))
    got = cmd_warning(text)
    assert len(got) == 1 and got[0].count("(not on the allowlist)") == 5 and ", and 2 more;" in got[0]


@pytest.mark.parametrize("text", [
    "Run `git log -1`, `ls hooks`, `gh pr view 5` and `git -C /repo show HEAD`.",
    "Run `git show <sha>:docs/x.md` and `git log <base>..HEAD`.",
    "Read `fleet_roles.py` and answer.",
])
def test_no_warning_for_allowed_commands(which, text):
    assert cmd_warning(text) == []


@pytest.mark.parametrize("role", ["implementer", "checker", "writer", "fixer", "lead"])
def test_other_roles_get_no_command_warning(which, role):
    assert [w for w in fr.brief_warnings("Run `pytest -q`.", role, True) if "(#1610)" in w] == []


def test_executable_absolute_path_counts(which, tmp_path):
    tool = tmp_path / "sl"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    assert fr.brief_commands(f"Use `{tool} fleet placement` and `{tmp_path}/notes.md here`.") == [f"{tool} fleet placement"]


def test_copied_standing_note_and_worker_rules_are_skipped(which, tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    rule = "Simulators: run `xcrun simctl erase <udid>` first; copy this sentence into every worker brief."
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Run the unit layer only through `python3 scripts/test_layers.py run unit`.", rule, ""]))
    brief = "\n".join(["Run the unit layer only through `python3 scripts/test_layers.py run unit`.", rule, "Run `pytest -q`."])
    assert "`python3 scripts/test_layers.py run unit`" in cmd_warning(brief)[0]
    got = cmd_warning(brief, sd=sd)
    assert len(got) == 1 and "`pytest -q`" in got[0] and "python3" not in got[0] and "xcrun" not in got[0]


def test_brief_commands_is_linear():
    import time
    text = ("Run `pytest -q x` and read `a.py`. " * 20000) + "\n"
    t0 = time.perf_counter()
    fr.brief_commands(text)
    assert time.perf_counter() - t0 < 1.0


def test_brief_check_cli_warns_and_skips_the_note(world, capsys, which):
    import backlog_brief as bb
    import fleet
    (world.sd / "briefs").mkdir(exist_ok=True)
    (world.sd / "briefs" / "lead.md").write_text("\n".join([bb.NOTE_HEAD, "    Run `fakecli workflow show 1` first.", ""]))
    b = world.sd / "briefs" / "R1.md"
    b.write_text(f"Output: {world.sd}/briefs/R1-out.md\nRun `fakecli workflow show 1` first.\nRun `fakecli thread list --json`.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    err = capsys.readouterr().err
    assert "(#1610)" in err and "`fakecli thread list --json`" in err and "workflow show" not in err
```
Add `from test_fleet import world  # noqa: F401` to the file's imports.
**Steps:** 1 append the tests, 2 run: FAIL, 3 implement, 4 run: PASS, also tests/scripts/test_fleet_roles_brief_1363.py, test_fleet_roles_remote_1385.py, test_fleet_spawn_brief_rules_1363.py, test_fleet_brief_check_1250.py and test_fleet_spawn_brief_missing_1472.py.
**Notes:**
- fleet_roles.py: `import shutil` at module level and call `shutil.which` (tests patch `fr.shutil.which`); cache lookups per `brief_commands` call only, never across calls. New module constants next to `REMOTE_ASK`: `SHELL_FENCES`, `SCRIPT_EXT`, `RUN_CUE`, `NEGATION`, `RUN_STEP`, `PLACEHOLDER`, `CLAUSE_END`, `CMD_CAP = 5`. Backtick spans: `` (`+)(.+?)\1 `` per line outside fences; prose run steps are matched on the line with its spans blanked. Dedupe in first-seen order.
- `brief_warnings`: the new branch runs for role research only, after the remote-read branch; it imports `findings` lazily (as `research_bash_refusal` imports `guard_lex`) and judges `brief_commands(findings.unquoted(text, sd))`. The reason is the refusal's text before its first `: `.
- Callers: fleet.py `brief check` calls `fleet_roles.brief_warnings(text, a.role, a.web, sd=_sd(a))`; fleet.py spawn calls `fr_.brief_warnings(btext, a.role, a.web, sd=sd)`; fleet_io.py send passes `sd=sd`.
- docs/fleet.md, new paragraph after `Remote systems (#1385)`: `Research commands (#1610): for a research brief that asks for a command off the read-only allowlist, fleet brief check, fleet spawn --brief and fleet send --brief print warning: the brief asks for commands a research worker cannot run: ... on stderr, at most five commands with the hook's reason each; the brief still goes out.` then one sentence each for what counts (the second Design ruling, shortened) and for the skipped standing-note and worker-rule lines; backtick the commands and the warning prefix.

### T2 plan-pass fixes · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_research_bash_check_987.py, docs/fleet.md
**Components:** 2
**LOC owned:** 160
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 160 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** fleet_roles.brief_commands(text: str) -> list[str] (T1) · fleet_roles.brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str] (T1) · findings.standing_note(sd: Path) -> list[str] (existing) · findings.worker_rules(sd: Path) -> list[str] (existing)
**Produces:** fleet_roles.fleet_research_refusal(command: str) -> str | None
  e.g. fleet_research_refusal("git grep -n foo") -> "not on a fleet worker's allowlist: git grep -n foo"
  e.g. fleet_research_refusal("git log -1 && ls") -> None
  e.g. fleet_research_refusal("pytest -q") -> "not on the allowlist: pytest -q"
**Review Focus:** encoding: 10,000-backtick runs, `$ ` prompts in console fences, `<abs file>` placeholders next to real redirects; deep: the whole warning path on a 1 MB brief under 1 s.
**Test code (verbatim):** in tests/scripts/test_research_bash_check_987.py replace `CMD_TAIL` with the value below, then append the tests:
```python
CMD_TAIL = ("; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
            "so run them yourself and put their output, or a file holding it, into the brief (#1610)")


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


@pytest.mark.parametrize("text,cmds", [
    ("Run `t3 thread list --help` and `t3 workflow show 12 --json`.", ["t3 thread list --help", "t3 workflow show 12 --json"]),
    ("```bash\nt3 thread list\npytest\n```", ["t3 thread list", "pytest"]),
    ("```console\n$ t3 thread list\nthread 1 open\n```", ["t3 thread list"]),
    ("```shell-session\n$ ls\npytest results\n```", ["ls"]),
    ("Read `t3 thread list --help`.", []),
    ("Run `--web` and `f(x)`.", []),
    ("Execute check.sh, then report.", ["check.sh"]),
    ("Run the test script on the remote host.", ["Run the test script"]),
    ("Run the test suite on mxn.", ["Run the test suite"]),
    ("Run the test script tests/x.sh on mxn.", ["tests/x.sh"]),
    ("Run pytest -q tests/a.py and report.", ["pytest -q"]),
    ("Do not run: `pytest -q`.", []),
    ("If no baseline exists, run `pytest -q`.", ["pytest -q"]),
    ("Don't run the tests.", []),
])
def test_brief_commands_without_path(no_path, text, cmds):
    assert fr.brief_commands(text) == cmds


@pytest.mark.parametrize("cmd", ["git grep -n foo", "grep -rn foo skills", "find . -name x", "gh api repos/o/r"])
def test_hook_only_reads_warn_for_fleet_workers(which, cmd):
    assert cmd_warning(f"Run `{cmd}`.") == [CMD_HEAD + f"`{cmd}` (not on a fleet worker's allowlist)" + CMD_TAIL]


@pytest.mark.parametrize("cmd,why", [
    ("git grep -n foo", "not on a fleet worker's allowlist: git grep -n foo"),
    ("git log -1 && ls", None),
    ("pytest -q", "not on the allowlist: pytest -q"),
    ("git diff > x.patch", "redirects into a file: git diff > x.patch"),
])
def test_fleet_research_refusal(cmd, why):
    assert fr.fleet_research_refusal(cmd) == why


def test_placeholders_stay_quiet_and_redirects_warn(which):
    assert cmd_warning("Run `git show <sha>:docs/x.md` and `git log -- <abs file>`.") == []
    assert "`git log < in.txt > out.txt` (redirects into a file)" in cmd_warning("Run `git log < in.txt > out.txt`.")[0]


def test_rewrapped_note_and_rule_without_suffix_are_skipped(which, tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "briefs" / "lead.md").write_text("\n".join([
        bb.NOTE_HEAD, "    Run the unit layer only through", "    `python3 scripts/test_layers.py run unit`.",
        "Builds: the verdict is `maxapp test x`; copy this sentence into every worker brief.", ""]))
    brief = ("Note: Run the unit layer only through `python3 scripts/test_layers.py run unit`. "
             "Builds: the verdict is `maxapp test x`. Run `pytest -q`.")
    assert "maxapp" in cmd_warning(brief)[0]
    got = cmd_warning(brief, sd=sd)
    assert len(got) == 1 and "`pytest -q`" in got[0] and "python3" not in got[0] and "maxapp" not in got[0]


def test_backtick_runs_stay_linear(which):
    import time
    fr.brief_warnings("", "research", True)
    text = "`" * 10000 + " pytest -q " + "``" * 5000 + "\n" + "Run `pytest -q x` and read `a.py`. " * 20000
    t0 = time.perf_counter()
    fr.brief_warnings(text, "research", True)
    assert time.perf_counter() - t0 < 1.0
```
Two more tests, in the style of tests/scripts/test_fleet_spawn_brief_rules_1363.py (`world` fixture, its `_capture`/`_spawn` helpers) and the existing `send --brief` brief-rule tests: `test_spawn_brief_skips_copied_note` and `test_send_brief_skips_copied_note`. Each writes `<sd>/briefs/lead.md` as `bb.NOTE_HEAD` plus the line `    Run \`fakecli workflow show 1\` first.`, and a research brief with an `Output: <sd>/briefs/R1-out.md` line, the copied line `Run \`fakecli workflow show 1\` first.` and `Run \`fakecli thread list --json\`.`; with the `which` fixture, stderr holds exactly one `(#1610)` line, it names `fakecli thread list --json` and not `workflow show`, and the brief is sent (spawn and send exit 0).
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS, also tests/scripts/test_fleet_roles_brief_1363.py, test_fleet_roles_remote_1385.py, test_fleet_spawn_brief_rules_1363.py, test_fleet_brief_check_1250.py, test_fleet_spawn_brief_missing_1472.py and test_research_bash_read_1538.py.
**Notes:**
- `fleet_research_refusal`: `research_bash_refusal(command)` first; when that is None, the first `guard_lex.split` segment with words that matches no `RESEARCH_BASH` rule (`_matches(_rule_words(rule), seg.words)`) gives `"not on a fleet worker's allowlist: " + _seg_text(seg)`, since a fleet worker's dontAsk flags hold only RESEARCH_BASH and RESEARCH_READ is hook-only (test_research_bash_read_1538.py `test_fleet_flags_gain_gh_only`). `brief_warnings` judges with it; the warning tail is `CMD_TAIL` above.
- PATH: `shutil.which` decides only for a backticked span whose clause has no run cue and for a line of a fence with an empty info string. A span whose clause has a run cue, and a line of a fence whose info string is sh, bash, zsh or shell, need only a program-shaped first word: `[A-Za-z0-9][\w.+-]*`, or a script. In console and shell-session fences only `$ ` lines are commands. A fence line counts with one word too.
- Script: `_is_script` also takes a bare name with a SCRIPT_EXT ending (`check.sh`); a lone span still needs a run cue.
- Prose run steps: after `run|execute|invoke` and an optional `the|a|each|all`, in this order: a script (optionally after `test script `/`script `), giving the script; a program word followed by one option word (`-x`, `--name`), giving those two words; or `test suite|(?:test )?scripts?|tests?|suite|benchmarks?`, giving the whole match from the verb on. A span's text is blanked first, as now.
- Negation: `CLAUSE_END` drops `:`. A candidate is negated when its clause (the text before the span or before the run verb) ends with a negation word (never, not, no, or a word ending n't) followed by at most two words without a comma: `(?:\b(?:never|not|no)\b|n't)(?:\s+[^\s,]+){0,2}\s*$`.
- Placeholders: `PLACEHOLDER = re.compile(r"<[A-Za-z][\w.:/-]*(?: [\w.:/-]+)*>")`.
- Spans: replace `_SPAN`'s regex with one pass over maximal backtick runs that pairs a run with the next run of the same width (CommonMark code spans), so a long unbalanced run costs linear time.
- Note commands: with `sd`, also skip a candidate equal to a span text, fence line or run-step result that `brief_commands` would find with every filter off in `"\n".join(findings.standing_note(sd) + findings.worker_rules(sd))` joined into one line per note; a copied note whose lines were rewrapped or whose worker-rule sentence lost its "copy this sentence..." ending names the same spans. Keep `findings.unquoted(text, sd)`.
- docs/fleet.md: rewrite the `Research commands (#1610)` paragraph for these rules: the fleet allowlist (no grep, find, git grep or gh api; the Grep and Glob tools search), when PATH decides, console `$ ` lines, the three prose forms, the negation reach, and the skipped note commands.

## Review Focus

Package brief check: library; categories encoding, deep. Risks: false warnings on briefs that only quote file paths, symbols or output lines (the parametrized negatives), the copied standing note, PATH dependence (tests patch `shutil.which`).
**Probe entry:** call=fleet_roles.brief_commands

## Self-review

Coverage: issue body (named commands, section 1) and both owner comments (CLI reads and `time`, run steps and script paths, section 2) map to T1's parametrized cases. One task: the warning, its callers and its doc paragraph are one test cycle.
