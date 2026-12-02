# B446: feedback entries carry the fleet owner's session (#1424)

**Goal:** `sl feedback list --session <main session id>` lists the entries main's fleet workers and batch leads logged: a worker's entry also stores `owner_session`, and `--session` matches `session` or `owner_session`.
**Architecture:** feedback.py only: a helper `owner_session(own)` reads the spawning run's fleet file with `fleet_state.load` (lazy import, never raises); `new_entry` adds the key when it is known and differs from the own session; `cmd_list` matches either key. Docstring, `--session` help and one appended docs/tools.md line.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1424.md (issue #1424).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/feedback.py, docs/tools.md (append-only: add one line at the end, never reorder, rewrite or delete an existing line) and the new tests/scripts/test_feedback_owner_session_1424.py. Never edit fleet.py, fleet_lead.py, fleet_state.py or any other file.
- `new_entry(kind, text, plan="", ver="", **extra) -> dict` and `add_auto(...) -> bool` keep their signatures; `add_auto` never raises; an entry written outside a fleet worker is byte-for-byte the shape it is today (no `owner_session` key).
- The `list` docstring phrase `list [--project P] [--session S] [--since YYYY-MM-DD] [--host H]...` stays (test_feedback_cli_1388 pins docstring phrases).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b446-feedback-owner-session/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `new_entry` (feedback.py:346) stores only the writer's `session` and `cmd_list` (:442) matches it exactly; a fleet worker has its own id. No env var names the owner (fleet.py `worker_env`, fleet_lead.py `lead_env`); the owner's id is on disk: `fleet_state.set_on` writes `owner_session` into the run's fleet file, which `fleet_state.load(sd)` reads (it follows a `fleet.json` link).

Ruling: an entry carries `owner_session` only when `SUPERLITE_FLEET_WORKER` is set; the run read is `$SUPERLITE_FLEET_PARENT_DIR` when set (a batch lead: its own `SUPERLITE_STATE_DIR` fleet is its own), else `$SUPERLITE_STATE_DIR`; no fallback from the parent to the state dir (because a lead's state-dir owner is the lead itself) (lead's ruling).
Ruling: `owner_session` is left out when unknown (no run folder, no or broken fleet file, no or non-string `owner_session`, an import or read error) or equal to the entry's own `session` (because it then adds nothing); the key sits right after `session` (lead's ruling).
Ruling: one hop: a lead's worker stores the lead's id, so main's `--session` lists its leads' entries but not their workers' (because no worker env or run file names main to a lead's worker; reaching it needs fleet.py/fleet_lead.py, held by B423) (lead's ruling; follow-up).
Ruling: `list --session ID` matches `session == ID` or `owner_session == ID`; triage, mark and `--json` are unchanged (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  W["fleet worker or lead: sl feedback add / add_auto"] --> N["new_entry"]
  N --> O["owner_session(own)"]
  O --> F["fleet_state.load(PARENT_DIR or STATE_DIR)"]
  N --> I["feedback.jsonl entry: session, owner_session"]
  I --> L["cmd_list --session ID: session or owner_session"]
```

## File structure

- skills/subagent-driven-development/scripts/feedback.py: `owner_session`, `new_entry` key, `cmd_list` match, docstring and `--session` help (T1).
- tests/scripts/test_feedback_owner_session_1424.py: the tests below (T1).
- docs/tools.md: one appended line (T1).

## Task graph

```mermaid
flowchart LR
  T1[owner session in feedback entries]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 owner session in feedback entries :t1, 0, 488s
```

critical path: T1 (8.1 min) · peak width 1 · predicted build 8.1 min · predicted total ≈ 22.6 min

## Feedback

### T1 owner session in feedback entries · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_owner_session_1424.py, docs/tools.md
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 130 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** fleet_state.load(sd) -> dict (existing)
**Produces:** owner_session(own: str) -> str (feedback.py; "" when unknown or equal to `own`) · entry key `owner_session` · `cmd_list` matches `session` or `owner_session`
**Review Focus:** `test_lead_entry_names_the_parent_runs_owner`: PARENT_DIR wins over the lead's own state dir; `test_no_owner_session_key[*]`: six cases write no key and still exit 0; `test_auto_entry_carries_owner_session`: add_auto stores it; `test_list_session_matches_session_or_owner[*]`; `test_owner_lists_what_its_worker_logged`: the issue's test idea end to end.
**Test code (verbatim):**
```python
"""A fleet worker's feedback entry carries its fleet owner's session; list --session matches either (#1424)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SCRIPT = SCRIPTS / "feedback.py"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402


def run_dir(tmp_path, name, owner=None, raw=None):
    """A run folder whose fleet.json names `owner` as owner_session (`raw` text wins)."""
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    data = {"on": True, "workers": {}}
    if owner is not None:
        data["owner_session"] = owner
    (d / "fleet.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return d


def run(tmp_path, *args, **env):
    e = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def entries(tmp_path):
    f = tmp_path / "home" / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def add(tmp_path, text, **env):
    r = run(tmp_path, "add", text, "--kind", "bug", **env)
    assert r.returncode == 0, r.stderr
    return [e for e in entries(tmp_path) if e["text"] == text][-1]


def ids_listed(out):
    return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]


def test_worker_entry_carries_owner_session(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    e = add(tmp_path, "worker found a bug", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=main,
            SUPERLITE_SESSION_ID="wk-1")
    assert e["session"] == "wk-1"
    assert e["owner_session"] == "main-1"
    assert list(e).index("owner_session") == list(e).index("session") + 1


def test_lead_entry_names_the_parent_runs_owner(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    e = add(tmp_path, "lead found a bug", SUPERLITE_FLEET_WORKER="W3", SUPERLITE_STATE_DIR=lead,
            SUPERLITE_FLEET_PARENT_DIR=main, SUPERLITE_SESSION_ID="lead-1")
    assert e["owner_session"] == "main-1"


def test_lead_worker_names_the_lead(tmp_path):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    e = add(tmp_path, "lead worker found a bug", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=lead,
            SUPERLITE_SESSION_ID="wk-2")
    assert e["owner_session"] == "lead-1"


@pytest.mark.skipif(os.name == "nt", reason="symlink")
def test_owner_read_through_a_linked_fleet_file(tmp_path):
    target = tmp_path / "fleets" / "s" / "fleet.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"on": True, "owner_session": "main-2"}), encoding="utf-8")
    sd = tmp_path / "linked" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "fleet.json").symlink_to(target)
    e = add(tmp_path, "linked fleet", SUPERLITE_FLEET_WORKER="W2", SUPERLITE_STATE_DIR=sd,
            SUPERLITE_SESSION_ID="wk-3")
    assert e["owner_session"] == "main-2"


@pytest.mark.parametrize("case", ["not a worker", "no state dir", "no fleet file", "no owner",
                                  "broken fleet file", "own session"])
def test_no_owner_session_key(tmp_path, case):
    env = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_SESSION_ID": "wk-1"}
    if case == "not a worker":
        del env["SUPERLITE_FLEET_WORKER"]
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", owner="main-1")
    elif case == "no fleet file":
        sd = tmp_path / "empty" / ".superlite"
        sd.mkdir(parents=True)
        env["SUPERLITE_STATE_DIR"] = sd
    elif case == "no owner":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main")
    elif case == "broken fleet file":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", raw="{not json")
    elif case == "own session":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", owner="wk-1")
    e = add(tmp_path, f"case {case}", **env)
    assert "owner_session" not in e
    assert e["session"] == "wk-1"


def test_owner_session_helper(tmp_path, monkeypatch):
    main = run_dir(tmp_path, "main", owner="main-1")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(main))
    assert feedback.owner_session("wk-1") == "main-1"
    assert feedback.owner_session("main-1") == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert feedback.owner_session("wk-1") == ""


def test_auto_entry_carries_owner_session(tmp_path, monkeypatch):
    main = run_dir(tmp_path, "main", owner="main-1")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(main))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "wk-1")
    assert feedback.add_auto("guard", "blocked", "x/y", "1.7.40") is True
    [e] = entries(tmp_path)
    assert e["kind"] == "auto" and e["session"] == "wk-1" and e["owner_session"] == "main-1"


def entry(eid, session, owner=None):
    e = {"v": 1, "id": eid, "date": f"2026-12-02T10:00:0{eid[-1]}Z", "host": "near-box", "kind": "bug",
         "text": f"text {eid}", "version": "1.7.40", "harness": "claude-code", "project": "p", "session": session,
         "plan": ""}
    if owner is not None:
        e["owner_session"] = owner
    return e


LISTED = [entry("e1", "main-1"), entry("e2", "wk-1", "main-1"), entry("e3", "wk-2", "other-1"),
          entry("e4", "lead-1", "main-1")]


@pytest.mark.parametrize("sid, want", [("main-1", ["e1", "e2", "e4"]), ("wk-1", ["e2"]), ("other-1", ["e3"]),
                                       ("lead-1", ["e4"]), ("nobody", [])])
def test_list_session_matches_session_or_owner(tmp_path, sid, want):
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in LISTED), encoding="utf-8")
    r = run(tmp_path, "list", "--session", sid)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == f"feedback list: {len(want)} entries"
    assert ids_listed(r.stdout) == want


def test_owner_lists_what_its_worker_logged(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    e = add(tmp_path, "worker entry for main", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=main,
            SUPERLITE_SESSION_ID="wk-1")
    r = run(tmp_path, "list", "--session", "main-1")
    assert r.returncode == 0, r.stderr
    assert ids_listed(r.stdout) == [e["id"]]


def test_docs_name_the_owner_match(tmp_path):
    line = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if "#1424" in ln)
    assert "owner_session" in line and "--session" in line
    assert "owner_session" in feedback.__doc__
    assert "fleet" in run(tmp_path, "list", "--help").stdout
```
**Steps:** 1 write the test file, 2 run it: FAIL (every case but `not a worker`, `no state dir` and the other no-key cases), 3 implement, 4 run it and tests/scripts/test_feedback*.py: PASS
**Notes:** `fleet_state.load` follows a fleet.json link; a missing or broken file gives a default dict without `owner_session`. `owner_session(own: str) -> str`: return "" unless `os.environ.get("SUPERLITE_FLEET_WORKER")`; `run = SUPERLITE_FLEET_PARENT_DIR or SUPERLITE_STATE_DIR` (env, empty = unset), "" when neither; inside `try: import fleet_state; sid = fleet_state.load(run).get("owner_session") except Exception: return ""` (fleet_state imports fcntl; the lazy import keeps feedback.py loadable where it is missing); return `sid` only when it is a non-empty str different from `own`. In `new_entry` compute `session` once, then `**({"owner_session": o} if o else {})` right after `"session"`. `cmd_list`: `(not a.session or a.session in (e.get("session"), e.get("owner_session")))`. Docstring: under the `list` usage line add that `--session` also matches a fleet worker's entry by its `owner_session` (the session whose fleet spawned it, #1424); `--session` help: `only entries of this session or of its fleet workers (#1424)`. docs/tools.md: append ONE line at the end of the file (after the current last line, nothing else touched): "`sl feedback add` and `add_auto` run by a fleet worker (`SUPERLITE_FLEET_WORKER` set) store `owner_session`, the session whose fleet spawned it: `owner_session` of `$SUPERLITE_FLEET_PARENT_DIR`'s fleet file for a batch lead, else of `$SUPERLITE_STATE_DIR`'s (left out when unknown or the writer's own); `sl feedback list --session ID` lists an entry whose `session` or `owner_session` is ID, so main sees what its leads and workers logged; one hop: a lead's worker names the lead (#1424)." The `# O(...)` comment on each changed line follows the file's style.

## Review Focus

App type: library/CLI script (no runnable UI). Categories: env-derived state, never-raise contract, filter semantics.
**Probe entry:** none (CLI covered by subprocess unit tests).

## Self-review

Coverage: spec 1-3 map to T1. No placeholders. One task, no edges.
