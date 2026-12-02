# B450: a lead's worker carries main's session (#1430)

**Goal:** `sl feedback list --session <main session id>` also lists the entries a batch lead's workers logged: `fleet.worker_env` passes main's session to a worker a lead spawns, the entry stores it as `root_session`, and `--session` matches it.
**Architecture:** fleet.py: a helper `root_session(base_env)` reads the `owner_session` of the spawner's `$SUPERLITE_FLEET_PARENT_DIR` fleet file (set only in a batch lead's env) with `fs.load`; `worker_env` sets `SUPERLITE_FLEET_ROOT_SESSION` from it. feedback.py: a helper `root_session(own, owner)` reads that variable for a fleet worker; `new_entry` adds the key right after `owner_session`; `cmd_list` matches `session`, `owner_session` or `root_session`. Docstring, `--session` help and the #1424 paragraph of docs/tools.md.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1430.md (issue #1430).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/feedback.py, docs/tools.md (only the paragraph that names #1424, near line 164) and the new tests/scripts/test_feedback_root_session_1430.py. Never edit fleet_lead.py, fleet_state.py, fleet_remote_worker.py or any other file.
- `worker_env(sd, wid, agent, config_dir, base_env)` keeps its signature; with no `SUPERLITE_FLEET_PARENT_DIR` in `base_env` it returns exactly what it returns today (tests/scripts/test_fleet.py `test_worker_env_contents` pins the dict). `new_entry(kind, text, plan="", ver="", **extra) -> dict` and `add_auto(...) -> bool` keep their signatures; `add_auto` never raises; an entry written outside a lead's worker has exactly today's keys.
- The `list` docstring phrase `list [--project P] [--session S] [--since YYYY-MM-DD] [--host H]...` stays; the docs/tools.md paragraph keeps `#1424`, `owner_session` and `--session` (test_feedback_owner_session_1424 pins them).
- Every new or changed code line in skills/**/scripts ends with a `# O(...)` comment in the file's style.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b450-feedback-root-session/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today a lead's env (fleet_lead.lead_env) carries `SUPERLITE_STATE_DIR=<lead run>` and `SUPERLITE_FLEET_PARENT_DIR=<main run>`; `fleet spawn` in the lead calls `worker_env(lead_sd, ..., base=os.environ)`, which sets only `SUPERLITE_STATE_DIR=<lead run>`. feedback.owner_session (B446) then reads the lead's fleet file: the entry names the lead, never main.

Ruling: the variable is `SUPERLITE_FLEET_ROOT_SESSION` and the entry key `root_session`, a second key beside `owner_session` (because B446's `owner_session` = the lead for a lead's worker stays true and its tests stay green) (lead's ruling).
Ruling: `worker_env` reads the root only from `base_env["SUPERLITE_FLEET_PARENT_DIR"]`'s fleet file (`fs.load(...).get("owner_session")`, a non-blank str, else left out; never raises); main's own workers (no PARENT_DIR) get no variable, since their `owner_session` already is main (because only a lead's env names a parent run) (lead's ruling).
Ruling: an entry stores `root_session` only for a fleet worker (`SUPERLITE_FLEET_WORKER` set), from the stripped variable, and leaves it out when blank or equal to its `session` or `owner_session` (because it then adds nothing) (lead's ruling).
Ruling: a remote worker (fleet_remote_worker passes an empty base env) carries no root session, as it carries no owner session today (because its entries land in the remote machine's inbox and that file is outside this batch) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  M["main fleet.json: owner_session main-1"] --> L["lead env: PARENT_DIR = main run"]
  L --> S["fleet spawn in the lead: worker_env(lead_sd, base)"]
  S --> R["fleet.root_session(base) reads PARENT_DIR owner"]
  R --> E["worker env: SUPERLITE_FLEET_ROOT_SESSION=main-1"]
  E --> N["feedback.new_entry: session, owner_session, root_session"]
  N --> Q["cmd_list --session ID: session, owner_session or root_session"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet.py: `root_session(base_env)` and its use in `worker_env` (T1).
- skills/subagent-driven-development/scripts/feedback.py: `root_session(own, owner)`, `new_entry` key, `cmd_list` match, docstring and `--session` help (T1).
- tests/scripts/test_feedback_root_session_1430.py: the tests below (T1).
- docs/tools.md: the #1424 paragraph gains the #1430 sentence (T1).

## Task graph

```mermaid
flowchart LR
  T1[root session in feedback entries]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 root session in feedback entries :t1, 0, 262s
```

critical path: T1 (4.4 min) · peak width 1 · predicted build 4.4 min · predicted total ≈ 15.8 min

## Feedback

### T1 root session in feedback entries · Complexity 2 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_root_session_1430.py, docs/tools.md
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 150 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** fleet_state.load(sd) -> dict (existing) · fleet_lead.lead_env(main_sd, lead_sd, wid, config_dir, base_env, accounts, ttl=None) -> dict (existing) · feedback.owner_session(own: str) -> str (existing)
**Produces:** fleet.root_session(base_env) -> str ("" when unknown) · env key `SUPERLITE_FLEET_ROOT_SESSION` in `worker_env` · feedback.root_session(own: str, owner: str) -> str · entry key `root_session` · `cmd_list` matches `session`, `owner_session` or `root_session`
**Review Focus:** `test_worker_env_in_a_lead_carries_mains_session`: the issue's test idea, env side; `test_unknown_main_owner_sets_no_root_session[*]` and `test_missing_parent_run_sets_no_root_session`: never raise, no key; `test_no_root_session_key[*]`: five cases; `test_list_session_finds_the_lead_workers_entry[*]`: listed for main, lead and own session; `test_auto_entry_stores_root_session`.
**Test code (verbatim):**
```python
"""A lead's worker carries main's session: worker_env passes it, the entry stores it as root_session, list --session matches it (#1430)."""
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
import fleet  # noqa: E402
import fleet_lead  # noqa: E402

AGENT = "superlite:implementer"
VAR = "SUPERLITE_FLEET_ROOT_SESSION"


def run_dir(tmp_path, name, owner=None, raw=None):
    """A run folder whose fleet.json names `owner` as owner_session (`raw` text wins)."""
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    data = {"on": True, "workers": {}}
    if owner is not None:
        data["owner_session"] = owner
    (d / "fleet.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return d


def lead_worker_env(tmp_path, main_owner="main-1", raw=None):
    """The env `fleet spawn` gives a worker inside a batch lead: base = HOME plus fleet_lead.lead_env(main, lead)."""
    main = run_dir(tmp_path, "main", owner=main_owner, raw=raw)
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    base = {"HOME": "/u", **fleet_lead.lead_env(main, lead, "W3", "/u/.claude", {"HOME": "/u"}, [])}
    return lead, fleet.worker_env(lead, "W1", AGENT, "/u/.claude", base)


def run(tmp_path, *args, env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e["SUPERLITE_HOME"] = str(tmp_path / "home")
    e.update({k: str(v) for k, v in (env or {}).items()})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def add(tmp_path, text, env):
    r = run(tmp_path, "add", text, "--kind", "bug", env=env)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(x) for x in (tmp_path / "home" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    return [e for e in rows if e["text"] == text][-1]


def worker_add(tmp_path, text):
    """An entry `sl feedback add` writes from a lead's worker (session wk-2)."""
    _, wenv = lead_worker_env(tmp_path)
    env = {**{k: v for k, v in wenv.items() if k.startswith("SUPERLITE_")}, "SUPERLITE_SESSION_ID": "wk-2"}
    return add(tmp_path, text, env)


def ids_listed(out):
    return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]


def test_worker_env_in_a_lead_carries_mains_session(tmp_path):
    lead, env = lead_worker_env(tmp_path)
    assert env[VAR] == "main-1"
    assert env["SUPERLITE_STATE_DIR"] == str(lead.resolve())
    assert "SUPERLITE_FLEET_PARENT_DIR" not in env


def test_main_worker_env_has_no_root_session(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    env = fleet.worker_env(main, "W1", AGENT, "/u/.claude", {"HOME": "/u", "SUPERLITE_STATE_DIR": str(main)})
    assert VAR not in env


@pytest.mark.parametrize("raw", [None, "{not json", '{"on": true, "owner_session": 7}',
                                 '{"on": true, "owner_session": ""}', '{"on": true, "owner_session": "  "}', "[1, 2]"])
def test_unknown_main_owner_sets_no_root_session(tmp_path, raw):
    _, env = lead_worker_env(tmp_path, main_owner=None, raw=raw)
    assert VAR not in env


def test_missing_parent_run_sets_no_root_session(tmp_path):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    base = {"HOME": "/u", "SUPERLITE_STATE_DIR": str(lead), "SUPERLITE_FLEET_PARENT_DIR": str(tmp_path / "gone" / ".superlite")}
    assert fleet.root_session(base) == ""
    assert VAR not in fleet.worker_env(lead, "W1", AGENT, "/u/.claude", base)


def test_fleet_root_session_helper(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    assert fleet.root_session({"SUPERLITE_FLEET_PARENT_DIR": str(main)}) == "main-1"
    assert fleet.root_session({"SUPERLITE_STATE_DIR": str(main)}) == ""
    assert fleet.root_session({}) == ""


def test_lead_worker_entry_stores_root_session(tmp_path):
    e = worker_add(tmp_path, "lead worker found a bug")
    assert (e["session"], e["owner_session"], e["root_session"]) == ("wk-2", "lead-1", "main-1")
    assert list(e).index("root_session") == list(e).index("owner_session") + 1


@pytest.mark.parametrize("sid", ["main-1", "lead-1", "wk-2"])
def test_list_session_finds_the_lead_workers_entry(tmp_path, sid):
    e = worker_add(tmp_path, "entry for every session up the chain")
    r = run(tmp_path, "list", "--session", sid)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 1 entries"
    assert ids_listed(r.stdout) == [e["id"]]


def test_list_session_skips_other_sessions(tmp_path):
    worker_add(tmp_path, "entry nobody else owns")
    r = run(tmp_path, "list", "--session", "other-1")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 0 entries"


@pytest.mark.parametrize("case", ["not a worker", "unset", "blank", "own session", "owner session"])
def test_no_root_session_key(tmp_path, case):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    root = {"blank": "  ", "own session": "wk-2", "owner session": "lead-1"}.get(case, "main-1")
    env = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_STATE_DIR": lead, "SUPERLITE_SESSION_ID": "wk-2", VAR: root}
    if case == "not a worker":
        del env["SUPERLITE_FLEET_WORKER"]
    if case == "unset":
        del env[VAR]
    e = add(tmp_path, f"case {case}", env)
    assert "root_session" not in e
    assert e["session"] == "wk-2"


def test_feedback_root_session_helper(monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv(VAR, " main-1 ")
    assert feedback.root_session("wk-1", "lead-1") == "main-1"
    assert feedback.root_session("main-1", "") == ""
    assert feedback.root_session("wk-1", "main-1") == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert feedback.root_session("wk-1", "lead-1") == ""


def test_auto_entry_stores_root_session(tmp_path, monkeypatch):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    for k, v in {"SUPERLITE_HOME": str(tmp_path / "home"), "SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_STATE_DIR": str(lead),
                 "SUPERLITE_SESSION_ID": "wk-2", VAR: "main-1"}.items():
        monkeypatch.setenv(k, v)
    assert feedback.add_auto("guard", "blocked", "x/y", "1.7.40") is True
    [e] = [json.loads(x) for x in (tmp_path / "home" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    assert (e["kind"], e["owner_session"], e["root_session"]) == ("auto", "lead-1", "main-1")


def test_docs_name_the_root_session(tmp_path):
    line = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if "#1430" in ln)
    assert "root_session" in line and VAR in line and "#1424" in line
    assert "root_session" in (feedback.__doc__ or "")
    assert "#1430" in run(tmp_path, "list", "--help").stdout
```
**Steps:** 1 write the test file, 2 run it: FAIL (every case but the no-key ones and `test_main_worker_env_has_no_root_session`), 3 implement, 4 run it plus tests/scripts/test_feedback*.py and tests/scripts/test_fleet.py: PASS
**Notes:** fleet.py, next to `worker_env`: `def root_session(base_env):` returns "" unless `base_env.get("SUPERLITE_FLEET_PARENT_DIR")`; inside `try: sid = fs.load(parent).get("owner_session") except Exception: return ""`; return `sid.strip()` when `isinstance(sid, str) and sid.strip()`, else "". In `worker_env`, after the PASS_THROUGH loop: `root = root_session(base_env)`; `if root: env["SUPERLITE_FLEET_ROOT_SESSION"] = root`. feedback.py, after `owner_session`: `def root_session(own: str, owner: str) -> str:` returns "" unless `os.environ.get("SUPERLITE_FLEET_WORKER")`; `sid = os.environ.get("SUPERLITE_FLEET_ROOT_SESSION", "").strip()`; return it only when non-empty and not in `(own, owner)`. `new_entry`: `root = root_session(session, owner)` and `**({"root_session": root} if root else {})` right after the owner_session part. `cmd_list`: `a.session in (e.get("session"), e.get("owner_session"), e.get("root_session"))`. Docstring: extend the `--session` lines under the `list` usage with `or its `root_session` (main's session for a batch lead's worker, #1430)`; `--session` help: `only entries of this session, of its fleet workers and of its leads' workers (#1424, #1430)`. docs/tools.md: in the paragraph that ends `one hop: a lead's worker names the lead (#1424).` replace that last clause with `a lead's worker names the lead (#1424).` and append to the same line: " A worker a batch lead spawns also stores `root_session`, main's session: `fleet spawn` in a lead sets `SUPERLITE_FLEET_ROOT_SESSION` to the `owner_session` of the lead's `$SUPERLITE_FLEET_PARENT_DIR` fleet file (left out when unknown); the entry keeps it when it is neither its `session` nor its `owner_session`, and `list --session ID` matches `root_session` too, so main's list holds its leads' workers' entries (#1430)." Nothing else in docs/tools.md changes.

## Review Focus

App type: library/CLI script (no runnable UI). Categories: env-derived state, never-raise contract, filter semantics.
**Probe entry:** none (CLI covered by subprocess unit tests).

## Self-review

Coverage: spec 1-4 map to T1. No placeholders. One task, no edges.
