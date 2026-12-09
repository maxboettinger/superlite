# B494: researcher-bash passes git global options and cd (#1637, #1638)

**Goal:** a research worker's read-only git subcommands pass behind one of `-C <dir>`, `-c core.quotepath=off` or `--no-pager`, and a bare `cd <dir>` segment passes, in the hook judge and in the fleet worker's `--allowedTools` alike; writing forms stay refused in both.
**Architecture:** only the rule tuples in fleet_roles.py change, plus the judge's reading of an inner `*` (one or more words, as Claude Code's `*` between two literal words needs text); deny rules `Bash(git -C * * <sub> *)` hold `-C` to one word in both layers.
**Tech stack:** Python 3.10+, pytest via `sl run_tests`; Markdown docs.
**Spec:** .superlite/spec-b494.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/researcher.md, docs/fleet.md, docs/gates.md, docs/hooks.md, hooks/researcher-bash, skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_fleet_research_bash_809.py, tests/scripts/test_research_bash_check_987.py.
- `GIT_READS = ("log", "show", "diff", "status", "blame", "ls-files", "rev-parse", "merge-base", "cat-file", "worktree list")`; `GIT_OPTS = ("-C *", "-c core.quotepath=off", "--no-pager")`.
- Every deny rule generated for `-C` has the reason `-C takes one word before the subcommand`.
- Standing note from main, binding for every worker: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b494-researcher-bash-git-opts-cd/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: [scope] #1637: `-c` passes only as `-c core.quotepath=off`: any other pair can run a program (`core.fsmonitor`, `diff.external`), as Claude Code's permissions docs warn for `-c` (lead's ruling).
Ruling: [scope] #1637: `--git-dir` and `--work-tree` stay refused: none of the 160 logged refusals used them, and each would add 20 allow rules that Claude Code flags with a startup warning row; `-C <dir>` reaches the same reads (lead's ruling).
Ruling: [scope] #1637: `git apply --check` behind a global option stays refused, since its read-only option check reads the words right after `git apply` (lead's ruling).
Ruling: [scope] #1638: `Bash(cd *)` joins the list, but Claude Code 2.1.340's own cd-with-git check refuses `cd <dir> && git ...` into another folder under dontAsk although every part is allowed (measured); researcher.md points workers to `git -C <dir>` (lead's ruling).
Ruling: one global option per command; `git --no-pager -C x log` stays refused (lead's ruling).
Ruling: a bare `-C` form `Bash(git -C * <sub>)` joins each `Bash(git -C * <sub> *)`, since Claude Code's trailing ` *` matches the bare command only when it is the rule's only wildcard (measured: `git -C skills status` refused without it) (lead's ruling).
Ruling: the judge reads a bare `*` before a rule's last word as one or more words, for allow and deny rules alike; no current rule or test relies on it matching zero words (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  R["GIT_READS, GIT_OPTS"] --> B["RESEARCH_BASH"]
  R --> D["RESEARCH_DENY"]
  B --> J["research_bash_refusal (hook judge)"]
  D --> J
  B --> T["research_tail: --allowedTools"]
  D --> T2["research_tail: --disallowedTools"]
  J --> H["hooks/researcher-bash"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_roles.py: rule tuples, `_matches`, refusal message.
- tests/scripts/test_research_bash_check_987.py: judge cases.
- tests/scripts/test_fleet_research_bash_809.py: pinned rule lists, researcher.md needles.
- agents/researcher.md, docs/fleet.md, docs/gates.md, docs/hooks.md: the new forms.

## Task graph

```mermaid
flowchart LR
  T1[rule tuples and judge]
  T2[docs and agent text]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 rule tuples and judge :t1, 0, 1117s
  T2 docs and agent text :t2, 1117, 1102s
```

critical path: T1 → T2 (37.0 min) · peak width 1 · predicted build 37.0 min · predicted total ≈ 70.1 min

**Probe entry:** call=fleet_roles.research_bash_refusal

### T1 rule tuples and judge · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_research_bash_check_987.py
**Also-touches:** tests/scripts/test_fleet_research_bash_809.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast cmd=python3 -m pytest -q tests/scripts/test_research_bash_check_987.py tests/scripts/test_fleet_research_bash_809.py tests/scripts/test_researcher_bash_hook_987.py tests/scripts/test_research_output_web_1252.py tests/regression/test_fleet_roles_final_b.py
**Model:** sonnet
**Est. time:** 3 min
**Covers:** 1, 2
**Consumes:** guard_lex.split (existing)
**Produces:** fleet_roles.GIT_READS: tuple[str, ...] · fleet_roles.GIT_OPTS: tuple[str, ...] · fleet_roles.RESEARCH_BASE: tuple[str, ...] · fleet_roles.RESEARCH_BASH: tuple[str, ...] · fleet_roles.RESEARCH_DENY: tuple[str, ...] · fleet_roles.research_bash_refusal(command: str) -> str | None
e.g. research_bash_refusal("git -C /repo ls-files") -> None
e.g. research_bash_refusal("git -C x commit -m log") -> "-C takes one word before the subcommand: git -C x commit -m log"
**Review Focus:** security: `git -C x -c core.fsmonitor=y status` refused; every `Bash(git -C * ...)` allow rule has its `* *` deny rule; no existing ALLOWED case turns refused
**Test code (verbatim):**
```python
# test_research_bash_check_987.py: LIST becomes
LIST = ("Allowed, alone or joined by &&, ||, ;, & or |: git log, git show, git diff, git status, git blame, "
        "git ls-files, git rev-parse, git merge-base, git cat-file, git worktree list, git apply --check, ls, "
        "xcrun simctl list, cd; before a git subcommand other than apply --check one of -C <dir>, "
        "-c core.quotepath=off or --no-pager; never --output; git apply --check only with read-only options (no --apply, "
        "--no-check, --build-fake-ancestor, --3way or --reject); no $(...), backticks, <(...), variables, subshells, "
        "heredocs or redirects into a file (2>/dev/null, 2>&1 and < file are fine).")
# ALLOWED gains:
#   "git -C /repo log --oneline -8 -- .github/workflows/ci.yml", "git -C /repo ls-files", "git -C /repo rev-parse HEAD",
#   "git -c core.quotepath=off ls-files --error-unmatch docs/hooks.md", "git -C /dev/null status > /dev/null",
#   "git --no-pager log -1", "git -C ~/x worktree list", "git -C other log",
#   "cd /repo/Packages/PixAppKit && git log --oneline -5", "cd src && ls", "cd"
# REFUSED drops ("git -C other log", ...) and ("cd src && ls", ...) and gains:
#   ('git -C x commit -m "a log b"', "not on the allowlist: git -C x commit -m a log b"),
#   ("git -C x commit -m log", "-C takes one word before the subcommand: git -C x commit -m log"),
#   ("git -C x apply p.diff", "not on the allowlist: git -C x apply p.diff"),
#   ("git -C x apply --check p.diff", "not on the allowlist: git -C x apply --check p.diff"),
#   ("git -c user.name=x commit -m y", "not on the allowlist: git -c user.name=x commit -m y"),
#   ("git -c core.fsmonitor=y status", "not on the allowlist: git -c core.fsmonitor=y status"),
#   ("git -C x -c core.fsmonitor=y status", "-C takes one word before the subcommand: git -C x -c core.fsmonitor=y status"),
#   ("git -C x log --output=f", "writes a file (--output): git -C x log --output=f"),
#   ("git --no-pager -C x log", "not on the allowlist: git --no-pager -C x log"),
#   ("git --git-dir=.git log", "not on the allowlist: git --git-dir=.git log"),
#   ("git -C src/* log", "expands a value: git -C src/* log"),
#   ("cd $(pwd)", "runs a substitution: cd $(pwd)"), ('cd "$X"', "expands a value: cd $X"),
#   ("cd x > f", "redirects into a file: cd x > f"), ("cd x && rm -rf y", "not on the allowlist: rm -rf y"),


def test_inner_star_takes_one_or_more_words():
    assert fr._matches(["git", "*", "--output*"], ["git", "--output=x"]) is False
    assert fr._matches(["git", "*", "--output*"], ["git", "log", "-p", "--output=x"]) is True
    assert fr._matches(["git", "-C", "*", "log", "*"], ["git", "-C", "x", "log"]) is True
    assert fr._matches(["ls", "*"], ["ls"]) is True


def test_every_dash_c_allow_rule_has_its_one_word_deny_rule():
    dash_c = [r for r in fr.RESEARCH_BASH if r.startswith("Bash(git -C * ")]
    assert len(dash_c) == 20
    for rule in dash_c:
        assert rule.replace("Bash(git -C * ", "Bash(git -C * * ", 1) in fr.RESEARCH_DENY, rule


# test_fleet_research_bash_809.py: ALLOW and DENY become
READS = ["log", "show", "diff", "status", "blame", "ls-files", "rev-parse", "merge-base", "cat-file", "worktree list"]
ALLOW = (["Bash(git log *)", "Bash(git show *)", "Bash(git diff *)", "Bash(git status *)", "Bash(git blame *)",
          "Bash(git ls-files *)", "Bash(git rev-parse *)", "Bash(git merge-base *)", "Bash(git cat-file *)",
          "Bash(git worktree list *)", "Bash(git apply --check *)", "Bash(ls *)", "Bash(xcrun simctl list *)", "Bash(cd *)"]
         + ["Bash(git %s %s *)" % (o, s) for o in ("-C *", "-c core.quotepath=off", "--no-pager") for s in READS]
         + ["Bash(git -C * %s)" % s for s in READS])
DENY = (["Bash(git * --output*)", "Bash(git apply * --apply*)", "Bash(git apply * --build-fake-ancestor*)",
         "Bash(git apply * --no-check*)"]
        + ["Bash(git -C * * %s *)" % s for s in READS] + ["Bash(git -C * * %s)" % s for s in READS])
```
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `RESEARCH_BASE` is the first 14 rules of `RESEARCH_BASH` (built from `GIT_READS`, then `git apply --check`, `ls`, `xcrun simctl list`, `cd`); `research_hook` names only `RESEARCH_BASE` and builds the option clause from `GIT_OPTS` (`*` shown as `<dir>`). `RESEARCH_BASH` order: base, then `Bash(git <opt> <sub> *)` for each opt (outer) and sub (inner), then `Bash(git -C * <sub>)`. `RESEARCH_DENY_WHY` gains one entry per generated deny rule. `_matches`: a bare `*` that is not the last token takes `range(1, len(words) + 1)`; update its docstring. Keep the `# O(...)` line comments.

### T2 docs and agent text · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/researcher.md, docs/fleet.md, docs/gates.md, docs/hooks.md, tests/scripts/test_fleet_research_bash_809.py
**Components:** 1
**LOC owned:** 12
**Tests:** fast cmd=uv run --group dev python -m pytest -q tests/scripts/test_fleet_research_bash_809.py tests/scripts/test_researcher_bash_hook_987.py tests/scripts/test_fleet_research_docs_b43.py
**Model:** sonnet
**Est. time:** 2 min
**Covers:** 3
**Consumes:** fleet_roles.RESEARCH_BASH (T1) · fleet_roles.RESEARCH_DENY (T1)
**Produces:** none (docs)
**Review Focus:** each sentence matches T1's rule tuples; every existing needle of the docs tests still holds
**Test code (verbatim):**
```python
# test_researcher_agent_lists_bash_and_the_allowlist: the needle tuple gains
#   "`cd <dir>`", "`git -C <dir>`", "`-c core.quotepath=off`", "`--no-pager`"
```
**Steps:** 1 add the needles, 2 run: FAIL, 3 edit the four docs, 4 run: PASS
**Notes:** agents/researcher.md line 11: replace `Bash runs only read-only commands, in the brief's folder with paths as arguments (no `cd`, no `git -C`): ` through `xcrun simctl list`, with `Bash runs only read-only commands: `git log`, ..., `ls`, `xcrun simctl list` and `cd <dir>`` (same list), keep `never with --output ... into a file.`, then add: `Before a git subcommand other than `apply --check` you may put one of `git -C <dir>` (one word), `-c core.quotepath=off` or `--no-pager`. For another folder's history use `git -C <dir>`: as a fleet worker, Claude Code refuses `cd <dir> && git ...` into another folder.` docs/fleet.md line 29, after `so it can read git history and `xcrun simctl list`;`: `its git read subcommands also run behind one of `-C <dir>`, `-c core.quotepath=off` or `--no-pager`, and `cd <dir>` runs, but Claude Code's own cd-with-git check refuses `cd <dir> && git ...` into another folder under dontAsk, so a research worker uses `git -C <dir>` (#1637, #1638); each `Bash(git -C * <subcommand>)` allow rule has a `Bash(git -C * * <subcommand>)` deny rule, so Claude Code, whose `*` matches any text, also holds `-C` to one word, and it shows a startup warning row for each of the 20 `-C` allow rules;`. docs/gates.md line 9: `(git log, show, diff and the like, also behind `-C <dir>`, `-c core.quotepath=off` or `--no-pager`, ls, cd, xcrun simctl list)`. docs/hooks.md `researcher-bash` line: the deny list in parentheses gains `, more than one word between `-C` and a git subcommand`; after it add `; `cd <dir>` and a git read subcommand behind one of `-C <dir>`, `-c core.quotepath=off` or `--no-pager` pass (#1637, #1638); a bare `*` before a pattern's last word matches one or more words, a last `*` zero or more`.

## Review Focus

- Package fleet_roles research judge, app type CLI (a hook helper), categories protocol (commands and args), encoding, security: a write form behind `-C` or `-c`, the one-word `-C` rule in both readings, an old ALLOWED case that the inner-`*` change turns refused.

## Self-review

Spec 1 and 2 map to T1, 3 to T2. T2 waits for T1 because its needle test file is pinned by T1 (Also-touches) and its text quotes T1's tuples. No placeholder.
