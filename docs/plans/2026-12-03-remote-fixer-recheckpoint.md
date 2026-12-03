# Superlite: a remote fixer's collected files move its owning task's checkpoint (#1494)

**Goal:** when a remote fixer's snapshot is collected into the lead's tree, `fleet_remote_collect.collect` re-checkpoints the owning task there, so the next `plan_tools packet` diffs the fixed files, not the pre-fix checkpoint.
**Architecture:** after a successful apply, `collect` calls a new `_recheckpoint`: for a `fixer` record whose report is DONE or DONE_WITH_CONCERNS and whose apply wrote files, it reads the owning task from the fixer's brief, replays that brief's claim lines for applied files, runs `commit_task Tn --plan <run>` in a child process, and records the result in the report (`collected.checkpoint`) or as a concern.
**Tech stack:** Python 3.10+ stdlib; pytest through `sl run_tests`.
**Spec:** this file, section Design.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Coverage:** off

Global constraints:
- Every line of a Python script under `skills/**/scripts/` keeps the repo's `# O(...)` complexity comment; stdlib only; LF endings. Files under `tests/` carry no such comments.
- This repository is public: no host names, user names, home paths, other project or repository names in code, tests, docs or commit messages.
- The verdict is `sl run_tests` (never raw pytest); every new test sees a red run before the code it tests.
- An existing test that pins a changed text or output is updated in the same task only when it is in the task's Owns. Any other test your change turns red: leave it, and name the file and the failing assertion in your report (the coordinator rules it).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to the worktree's `.superlite/simulators.txt`; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Cause: a fixer runs `commit_task Tn` itself (findings.py brief `Commit:` line). On a remote machine that call writes the host tree's `.superlite/` (checkpoints.json, progress.md), which the snapshot never carries home. `collect` applies the fixed files as uncommitted working-tree files (remote_apply.apply) and touches no checkpoint, so `pt_review` (diff head = the newest checkpoints.json entry) keeps showing the pre-fix diff. Implementers and package reviewers never commit themselves in a run (the coordinator runs `commit_task ... --dispatch` or commits after review), so only fixers lose their checkpoint.

`collect(sd, wid, report, sync=False)`, at its end (after `out` is built and the skipped paths are handled, before `return out`), calls `out = _recheckpoint(sd, wid, rec, out, res["applied"], project)`.

`_recheckpoint(sd: Path, wid: str, rec: dict, out: dict, applied: list[str], project: str) -> dict` returns `out` unchanged unless all hold:
- `rec.get("role") == "fixer"`;
- `out["status"]` is `DONE` or `DONE_WITH_CONCERNS`;
- `applied` is not empty;
- the brief file `rec.get("brief")` reads (`OSError`: unchanged) and has a line matching `TASK_LINE = re.compile(r"^Task: ([A-Z]{1,3}\d+[A-Za-z]?) ·", re.M)`; a `Task: none ...` brief (coordinator commit) matches nothing.

Then, with `tid` the matched id, `env = {**os.environ, "SUPERLITE_FLEET_WORKER": wid, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}`, each call `subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "commit_task.py"), *args, "--plan", str(sd)], cwd=project, env=env, capture_output=True, text=True, timeout=RECHECKPOINT_S)` with `RECHECKPOINT_S = 120`:
1. Claims: for each brief line matching `CLAIM_LINE = re.compile(r"^Before committing (.+?) \(outside ([A-Z]{1,3}\d+[A-Za-z]?)'s Owns\): .*--ruling \"([^\"]*)\"", re.M)` whose task is `tid` and whose file is in `applied`: `commit_task tid --claim F --ruling R`. A failed claim call is not reported by itself (step 3 names the file it left out).
2. `commit_task tid`. Failure is a nonzero exit, a `subprocess.TimeoutExpired` (`timed out after 120 s`) or an `OSError` (its text). The reason of a nonzero exit is the last non-empty line of stdout, else of stderr, else `exit N`, cut to 300 characters. The new sha is the last 40-hex token of stdout (the bare SHA, or `Tn: no change since its last checkpoint <sha>`); none: failure with reason `commit_task printed no checkpoint`. A failure appends the concern `remote fixer {wid}'s files are applied here, but {tid}'s checkpoint did not move: {reason}; run sl commit_task {tid} --plan {sd} before the next review packet` and returns.
3. Success: `out["collected"]["checkpoint"] = {"task": tid, "sha": sha}`. `left = orchestrator.changed_since(Path(project), sha, applied)` (existing; lazy import); a non-empty `left` appends `remote fixer {wid}'s files are applied here but not in {tid}'s checkpoint {sha}: {', '.join(left)}; claim each with sl commit_task {tid} --claim F --ruling TEXT --plan {sd}, then run sl commit_task {tid} --plan {sd}`.

`{sd}` is `str(sd)` of the `Path(sd)` collect already makes (not resolved). Concerns append to `out["concerns"]` after any existing ones; `out["status"]` never changes. A snapshot collected before returns early (`snap == remote.get("collected")`), so `sl fleet collect Wn` never re-checkpoints twice.

docs/fleet.md, "Remote machines": a new paragraph right after the one that starts `A remote implementer's snapshot applies its task's Owns`, verbatim:

> A remote fixer's own `commit_task` runs in its host tree, whose `.superlite/` never comes back, so collect re-checkpoints the owning task here (#1494): when a `fixer` reports DONE or DONE_WITH_CONCERNS and its snapshot applied files, collect reads the `Task: Tn ·` line of its brief, runs each of that brief's `Before committing F (outside Tn's Owns)` claims for an applied F, then `commit_task Tn --plan <run>` with `SUPERLITE_FLEET_WORKER` set to the fixer (up to 120 s); the report gains `collected.checkpoint` (`task`, `sha`). A `Task: none` brief (the coordinator commits), a BLOCKED report, every other role and a snapshot collected before are left alone. A failed call adds the concern `remote fixer Wn's files are applied here, but Tn's checkpoint did not move: <reason>; run sl commit_task Tn --plan <run> before the next review packet`; an applied file the new checkpoint lacks (a claim the fixer made on the host) adds `remote fixer Wn's files are applied here but not in Tn's checkpoint <sha>: F; claim each with sl commit_task Tn --claim F --ruling TEXT --plan <run>, then run sl commit_task Tn --plan <run>`.

### Rulings

- Ruling: [scope] only remote `fixer` workers are re-checkpointed (because implementers and package reviewers never commit themselves in a run: the coordinator's `commit_task` covers them; a fixer is the one role whose own commit stays on the host).
- Ruling: the owning task comes from the brief's `Task: Tn ·` line, which findings.brief_text writes (because the worker's `task` is a send label such as `F-T3-1`, not a task id); a `Task: none` coordinator brief is left to the coordinator, as fixing.md rules.
- Ruling: commit_task runs as a child process (`sys.executable` and the commit_task.py beside fleet_remote_collect.py, cwd the project, `SUPERLITE_FLEET_WORKER` the fixer, 120 s) (because `commit_task.main` chdirs and prints to stdout, and the fixer is still busy at collect: without its id commit_task would hold files its own brief names).
- Ruling: the brief's own claim lines are replayed here (because the host's ledger never comes back); a claim the fixer made on the host by itself is named in a concern, not guessed.
- Ruling: a failed re-checkpoint is a concern, not BLOCKED (because the files are applied and the snapshot is marked collected, as for collect's other post-apply concerns); the status stays as reported.
- Ruling: fleet_io.py is unchanged (because `_finish` and `sl fleet collect Wn` both reach `collect`; `grant` applies only saved skipped files, and a fixer's snapshot skips none: its `owns` is None).
- Ruling: `test_left_to_the_coordinator` and `test_recollect_does_not_checkpoint_twice` guard the gates and pass before the change (no re-checkpoint exists yet); the four other tests were seen red against the unchanged code (plan prototype: 4 failed, 4 passed).
- Ruling: fleet placement local for this run's build (because a remote fixer of this batch would hit #1494 itself).

## Task graph

```mermaid
flowchart LR
  T1[remote fixer recheckpoint]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 remote fixer recheckpoint :t1, 0, 507s
```

critical path: T1 (8.4 min) · peak width 1 · predicted build 8.4 min · predicted total ≈ 26.4 min (target ✗ 11.0)

## Package: remote collect

App type: library (fleet worker plumbing). Categories: protocol (brief lines parsed, exact concern texts), state (checkpoint entry, `collected.checkpoint`, no second checkpoint), error (failed call).
**Probe entry:** none (the host is the fake `remote_tree`; commit_task runs for real in a temp project)

### T1 remote fixer recheckpoint · Complexity 3 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_remote_collect.py, tests/scripts/test_fleet_remote_recheckpoint_1494.py, docs/fleet.md
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** Design
**Consumes:** orchestrator.changed_since(root: Path, ref: str, files: list[str]) -> list[str] (existing) · commit_task.py CLI `Tn [--claim F --ruling R] --plan RUN` (existing)
**Produces:** fleet_remote_collect.RECHECKPOINT_S: int · fleet_remote_collect.TASK_LINE: re.Pattern · fleet_remote_collect.CLAIM_LINE: re.Pattern · fleet_remote_collect._recheckpoint(sd: Path, wid: str, rec: dict, out: dict, applied: list, project: str) -> dict
**Review Focus:** state: `test_remote_fixer_moves_its_task_checkpoint`, `test_recollect_does_not_checkpoint_twice`; protocol: `test_brief_claim_is_replayed_here`, `test_unclaimed_file_outside_owns_is_named`, `test_left_to_the_coordinator`; error: `test_failed_recheckpoint_is_a_concern`
**Test code (verbatim):**
```python
# tests/scripts/test_fleet_remote_recheckpoint_1494.py: a remote fixer's collected files move its owning task's checkpoint (#1494)
import json, re, subprocess, sys
import pytest
from test_fleet_remote_collect import env, git, frc, fs, NAME, REF  # noqa: F401
from test_plan_tools import SCRIPTS

PLAN = "# Plan\n\n### T1 · one · Complexity 2 · Est. context 20k\n\n**Owns:** `src/a.py`\n"
BRIEF = "# Fix F-T1-1 · tier 1 · task T1\nTask: T1 · Owns: src/a.py\n\nFindings:\n- F-T1-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"
CLAIM = "Before committing docs/n.md (outside T1's Owns): `sl commit_task T1 --claim docs/n.md --ruling \"final-review fix outside every Owns\" --plan .superlite`\n"
BUILT, FIXED = "A = 1\n", "A = 2\n"  # commit_task imports a changed .py file
NONE = "# Fix F-C-1 · tier 1 · coordinator commit\nTask: none · running: T2\n\nFindings:\n- F-C-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"


@pytest.fixture(autouse=True)
def checkpoint_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")  # the default mode: hidden checkpoints, the tree and HEAD left alone
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(tmp_path / "no_probe.py"))


def commit(env, *args):  # the lead's own commit_task call
    return subprocess.run([sys.executable, str(SCRIPTS / "commit_task.py"), *args, "--plan", str(env.sd)], cwd=env.proj, capture_output=True, text=True)


def entries(env, task="T1"):
    return [e for e in json.loads((env.sd / "checkpoints.json").read_text())["entries"] if e["task"] == task]


def built(env):  # T1 built src/a.py and is checkpointed, as before a final review
    git(env.proj, "config", "user.name", "t"); git(env.proj, "config", "user.email", "t@t")
    (env.sd / "plan.md").write_text(PLAN, encoding="utf-8")
    (env.proj / "src" / "a.py").write_text(BUILT)
    r = commit(env, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    return entries(env)[-1]["sha"]


def fixed(env, files):  # the host tree: the start commit holds the files as on disk, the fixer's commit on top
    host = env.trees / NAME
    git(env.proj, "clone", "-q", str(env.proj), str(host))
    (host / "src" / "a.py").write_text(BUILT)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "start")
    start = git(host, "rev-parse", "HEAD")
    for f, text in files.items():
        (host / f).parent.mkdir(parents=True, exist_ok=True)
        (host / f).write_text(text)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "fix")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    return start, sha


def fixer(env, start, snap, brief=BRIEF, role="fixer"):
    p = env.sd / "briefs" / "F-T1-1.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brief, encoding="utf-8")
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": start, "snapshot_ref": REF, "write": True, "owns": None}
    fs.save(env.sd, {**fs.default(), "workers": {"W2": {"state": "busy", "role": role, "task": "F-T1-1", "brief": str(p), "machine": "box", "remote": remote}}})
    d = env.sd / "remote" / "W2"; d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "agent_id": "W2", "snapshot": snap}) + "\n")


def done(files=("src/a.py",), status="DONE"):
    return {"status": status, "files": list(files), "concerns": []}


def test_constants():
    assert frc.RECHECKPOINT_S == 120


def test_remote_fixer_moves_its_task_checkpoint(env):
    old = built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done())
    new = entries(env)[-1]["sha"]
    assert new != old
    assert git(env.proj, "show", f"{new}:src/a.py") == FIXED.strip()
    assert out["status"] == "DONE" and out["concerns"] == []
    assert out["collected"]["checkpoint"] == {"task": "T1", "sha": new}
    assert re.search(rf"^- commit T1 {new[:7]}", (env.sd / "progress.md").read_text(), re.M)


def test_brief_claim_is_replayed_here(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED, "docs/n.md": "fixed too\n"})
    fixer(env, start, snap, BRIEF + CLAIM)
    out = frc.collect(env.sd, "W2", done(("src/a.py", "docs/n.md")))
    new = entries(env)[-1]["sha"]
    assert git(env.proj, "show", f"{new}:docs/n.md") == "fixed too"
    assert out["concerns"] == []
    assert "final-review fix outside every Owns" in (env.sd / "progress.md").read_text()


@pytest.mark.parametrize("brief,role,status", [(NONE, "fixer", "DONE"), (BRIEF, "fixer", "BLOCKED"), (BRIEF, "implementer", "DONE")])
def test_left_to_the_coordinator(env, brief, role, status):
    old = built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap, brief, role)
    out = frc.collect(env.sd, "W2", done(status=status))
    assert (env.proj / "src" / "a.py").read_text() == FIXED
    assert [e["sha"] for e in entries(env)] == [old]
    assert "checkpoint" not in out["collected"] and out["concerns"] == []


def test_failed_recheckpoint_is_a_concern(env):
    old = built(env)
    (env.sd / "plan.md").unlink()
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done())
    assert [e["sha"] for e in entries(env)] == [old]
    assert out["status"] == "DONE" and "checkpoint" not in out["collected"]
    [c] = out["concerns"]
    assert c.startswith("remote fixer W2's files are applied here, but T1's checkpoint did not move: ")
    assert "no plan file" in c
    assert c.endswith(f"; run sl commit_task T1 --plan {env.sd} before the next review packet")


def test_unclaimed_file_outside_owns_is_named(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED, "docs/n.md": "claimed on the host\n"})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done(("src/a.py", "docs/n.md")))
    new = entries(env)[-1]["sha"]
    assert (env.proj / "docs" / "n.md").read_text() == "claimed on the host\n"
    assert out["collected"]["checkpoint"] == {"task": "T1", "sha": new}
    assert out["concerns"] == [f"remote fixer W2's files are applied here but not in T1's checkpoint {new}: docs/n.md; claim each with sl commit_task T1 --claim F --ruling TEXT --plan {env.sd}, then run sl commit_task T1 --plan {env.sd}"]


def test_recollect_does_not_checkpoint_twice(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    frc.collect(env.sd, "W2", done())
    n = len(entries(env))
    again = frc.collect(env.sd, "W2", done())
    assert len(entries(env)) == n and "collected" not in again
```
**Steps:** 1 write the test file, 2 `sl run_tests --task T1`: the four non-guard tests FAIL (test_constants with AttributeError), 3 implement `_recheckpoint` and the call in `collect`, 4 run: PASS, 5 add the docs/fleet.md paragraph verbatim from Design, 6 run `sl run_tests --task T1` again plus the existing `tests/scripts/test_fleet_remote_collect*.py` and `tests/scripts/test_fleet_docs*.py` files through `sl run_tests --files`.
**Notes:** keep `_recheckpoint` after the skipped-paths block, so its concerns follow collect's own; the commit_task child gets `--plan str(sd)` (a run folder: commit_task finds its plan file through stable.json, pool.json or plan.md).

## Review Focus

- state: a remote fixer's DONE collect leaves a new checkpoint entry for its task whose tree holds the fixed files; a second collect of the same snapshot adds none.
- protocol: the brief's `Task: Tn ·` and `Before committing F (outside Tn's Owns)` lines are read exactly as findings.brief_text writes them; `Task: none`, BLOCKED and non-fixer roles stay untouched; both concern texts match Design verbatim.
- error: a commit_task failure, timeout or OSError becomes one concern; the report keeps its status and its applied files.

## Self-review

Coverage: the issue's one requirement (re-checkpoint the owning task when a remote fixer's files are collected) is T1. No placeholders. One task, no edges. Docs fold into the task that makes them true.
