# B454: a fleet checker puts a command check's changes back with an allowed form (#1449)

**Goal:** agents/checker.md Command checks tells a checker to put a command check's tracked changes back with a form the fleet worker-git rule allows, `git -C <ROOT> cat-file --filters HEAD:<path> > <ROOT>/<path>`, instead of the refused `git -C <ROOT> checkout HEAD -- <path>`.
**Architecture:** prose rules in agents/checker.md (Command checks bullet 4, two Report lines); their pins and a behaviour test in tests/scripts/test_checker_command_check_1157.py. fleet_roles.GIT_DENY and hooks/block-unsafe-kill stay unchanged.
**Tech stack:** Markdown agent file, pytest via `sl run_tests`, git and bash in the tests.
**Spec:** .superlite/spec-1449.md (issue #1449, quoted there).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/checker.md, tests/scripts/test_checker_command_check_1157.py. Never edit a file another started batch holds (B441: docs/fleet.md, docs/tools.md, fleet.py, fleet_lead.py, orchestrator.py).
- What the hook blocks, GIT_DENY and every other checker.md line stay as they are; line 17 ("leave git alone (no stash, checkout, reset or branch). The one exception: ...") stays byte-identical (pinned).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b454-a-fleet-checker-cannot-put-back-a/.superlite/simulators.txt; never list one you did not create.

## Design

Issue: the Command checks restore form `git -C <ROOT> checkout HEAD -- <path>` is refused for a fleet checker by hooks/block-unsafe-kill's worker-git rule (it parses past `-C <dir>`), so a command check cannot put back what it wrote.
Fix: an allowed restore form. Git only reads (`cat-file --filters` applies the smudge and end-of-line filters a checkout applies); the write is the checker's own redirect, the "edit the file back" the worker-git block text endorses. A folder the command deleted comes back with `mkdir -p` first; an executable file comes back as 100644, so `chmod +x` when `git diff` shows `old mode 100755`. Anything still listed (a symlink, a staged change) is named in a `Not put back: <path>` report line, never forced back.

Ruling: an allowed restore form, no checker exception in GIT_DENY or the hook (because the worker-git rule guards the shared run root and an exception would need role parsing in two places for one agent file) (lead's ruling).
Ruling: `cat-file --filters` over `git show HEAD:<path>` (show skips smudge and eol filters, so an LFS or eol=crlf file would come back wrong) and over `git checkout-index` (a git write of the tree, the class the worker-git rule refuses, which a later hardening would refuse again) (lead's ruling).
Measured by the lead: with SUPERLITE_FLEET_WORKER=1 and SUPERLITE_FLEET_ROLE=checker the hook exits 2 on `git -C <r> checkout HEAD -- f` and 0 on `git -C <r> cat-file --filters HEAD:f > <r>/f`; the cat-file form restores a changed LF file, an eol=crlf file and a deleted file (the latter as 100644).
LAYERS: unit headless evals
stamp: full unit run (`sl run_tests --full`) on the finished tree

## Main diagram

```mermaid
flowchart LR
  C["checker: C1 run make ..."] --> G["git status / diff"]
  G --> R["cat-file --filters HEAD:path > path"]
  R --> H["block-unsafe-kill worker-git: passes"]
  R --> S["status --porcelain empty, else Not put back line"]
```

## File structure

- agents/checker.md: Command checks bullet 4 and two Report lines (T1).
- tests/scripts/test_checker_command_check_1157.py: the #1157 pin and the #1449 tests (T1).

## Task graph

```mermaid
flowchart LR
  T1[checker restore form]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 checker restore form :t1, 0, 191s
```

critical path: T1 (3.2 min) · peak width 1 · predicted build 3.2 min · predicted total ≈ 14.6 min

## Checker

### T1 checker restore form · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/checker.md, tests/scripts/test_checker_command_check_1157.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** 1
**Consumes:** none
**Produces:** none (agent rules text)
**Review Focus:** file: `test_restore_form_puts_the_tree_back_1449`; hook: `test_restore_forms_pass_the_worker_git_rule_1449`
**Test code (verbatim):** in tests/scripts/test_checker_command_check_1157.py, `test_checker_md_command_checks`: replace the tuple entry `"`git -C <ROOT> checkout HEAD -- <path>`"` by `"`git -C <ROOT> cat-file --filters HEAD:<path> > <ROOT>/<path>`"`. Append at the end of the file:
```python
# --- #1449: a fleet checker puts a command check's tracked changes back with a form the worker-git rule allows

KILL_HOOK = ROOT / "hooks" / "block-unsafe-kill"
RESTORE = "git -C <ROOT> cat-file --filters HEAD:<path> > <ROOT>/<path>"


def _sec(name):
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    return text.split(name, 1)[1].split("\n## ", 1)[0]


def _as_checker(cmd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    env.update(SUPERLITE_FLEET_WORKER="1", SUPERLITE_FLEET_ROLE="checker")
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    return subprocess.run([BASH, str(KILL_HOOK)], input=raw, capture_output=True, text=True, env=env)


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def test_command_checks_name_no_refused_git_1449():
    sec = _sec("## Command checks")
    assert "checkout HEAD" not in sec
    for part in (f"`{RESTORE}`", "`mkdir -p <ROOT>/<folder>`", "`chmod +x <ROOT>/<path>`", "`old mode 100755`",
                 "Never `git checkout`, `git restore` or `git stash`", "`Not put back: <path>`"):
        assert part in sec, part


def test_restore_forms_pass_the_worker_git_rule_1449(tmp_path):
    root = str(tmp_path / "proj")
    for form in (RESTORE, "mkdir -p <ROOT>/<folder>", "chmod +x <ROOT>/<path>", "git -C <ROOT> diff -- <path>"):
        cmd = form.replace("<ROOT>", root).replace("<path>", "src/a.py").replace("<folder>", "src")
        r = _as_checker(cmd)
        assert r.returncode == 0, (cmd, r.stderr)
    old = _as_checker(f"git -C {root} checkout HEAD -- src/a.py")
    assert old.returncode == 2 and "never run git checkout" in old.stderr


def test_restore_form_puts_the_tree_back_1449(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "src" / "a.py").write_text("a = 1\n")
    (root / "bin" / "run.sh").write_text("#!/bin/sh\necho hi\n")
    (root / "bin" / "run.sh").chmod(0o755)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    (root / "src" / "a.py").write_text("a = 2\n")
    shutil.rmtree(root / "bin")
    assert _git(root, "status", "--porcelain") != ""
    steps = [("mkdir -p <ROOT>/<folder>", "bin", "bin/run.sh"), (RESTORE, "src", "src/a.py"), (RESTORE, "bin", "bin/run.sh")]
    for form, folder, path in steps:
        cmd = form.replace("<ROOT>", str(root)).replace("<path>", path).replace("<folder>", folder)
        assert _as_checker(cmd).returncode == 0, cmd
        subprocess.run([BASH, "-c", cmd], check=True)
    assert "old mode 100755" in _git(root, "diff", "--", "bin/run.sh")
    subprocess.run([BASH, "-c", f"chmod +x {root}/bin/run.sh"], check=True)
    assert _git(root, "status", "--porcelain") == ""
    assert (root / "src" / "a.py").read_text() == "a = 1\n"


def test_report_names_not_put_back_1449():
    rep = _sec("## Report")
    assert "- Then one `Not put back: <path>` line per path a command check could not put back (Command checks), or none." in rep
    assert "a build changed a tracked path or a command check left a path not put back" in rep
```
**Steps:** 1 edit the tests, 2 run: FAIL, 3 edit agents/checker.md exactly as Notes say, 4 run: PASS
**Notes:** three edits in agents/checker.md, nothing else. (a) Replace the whole Command checks bullet that starts with "- Then put the tree back before the next check:" by this one line: - Then put the tree back before the next check. Each tracked path the command changed or deleted gets HEAD's content back with `git -C <ROOT> cat-file --filters HEAD:<path> > <ROOT>/<path>` (a folder the command deleted first gets `mkdir -p <ROOT>/<folder>`; when `git -C <ROOT> diff -- <path>` then shows `old mode 100755`, run `chmod +x <ROOT>/<path>`), and each untracked path it created (a `??` line) is deleted, until `git -C <ROOT> status --porcelain` prints nothing again. Never `git checkout`, `git restore` or `git stash`: a fleet worker's git rule refuses them. A path still listed after that gets a `Not put back: <path>` line in your report. `status`, `diff` and `cat-file` are the only git commands you run; ignored output (`.build/`) stays. (b) In Report, after the line that starts with "- Then one `Build changed: <path>` line", add the line: - Then one `Not put back: <path>` line per path a command check could not put back (Command checks), or none. (c) In Report's Status line, replace "DONE_WITH_CONCERNS when any is NOT REACHABLE or a build changed a tracked path," by "DONE_WITH_CONCERNS when any is NOT REACHABLE, a build changed a tracked path or a command check left a path not put back,". Keep LF endings.

## Review Focus

Package checker (agent rules text, CLI hook protocol): file (the documented commands put a changed, a deleted and an executable tracked file back to a clean status), protocol (each documented restore command passes block-unsafe-kill as a fleet checker; the old checkout form is refused). Cases are in T1. **Probe entry:** none (agent rules text, no runnable entry).

## Self-review

Coverage: #1449 (spec 1) maps to T1. No placeholders. One task, no edges. Plan under 15k characters.
