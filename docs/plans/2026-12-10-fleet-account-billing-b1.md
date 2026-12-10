# B1: fleet account billing and lead retry (#1864, #1878, #1786)

**Goal:** account choice skips an account whose claude-profile billing lapsed; a backlog lead that stops on a lapsed subscription restarts on another account instead of parking (Max: skip and retry elsewhere); docs/fleet.md names the `--brief F` copy (#1878). #1786 shipped in 6c66adb0 (B527, PR #1820) and needs no code.
**Architecture:** accounts.lapsed reads the `billing` field of a usage reading and `_skip` checks it first, so every caller skips the account. usage_limits marks carry an optional reason. backlog_run gains `lapsed_stop` and `_move_lead`, modelled on `_build_start`: mark the account for 24 h, write the resume brief, spawn a lead in the same worktree, send the brief, stop the old lead.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b1.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Batch files: docs/fleet.md, skills/subagent-driven-development/scripts/accounts.py, skills/subagent-driven-development/scripts/backlog_run.py. Also edited (no started batch holds it): skills/subagent-driven-development/scripts/usage_limits.py, and three new test files.
- Never edit fleet.py, fleet_io.py, fleet_lead.py, fleet_remote_account.py, backlog_state.py, backlog_cap.py, run_tests.py, commit_task.py or any file another batch holds.
- Match each file's style: type hints on product code, a `# O(...)` complexity comment at the end of each product line. `uv run ruff check` and `uv run ty check` must stay clean (the unit layer runs them).
- Exact texts: skip reasons `subscription ended <date>` and `subscription ends <date>`; mark reason `subscription unusable`; default reason `usage limit`; stop phrase `Claude Code can't use your Claude subscription` (apostrophe `'` or `’`).
- Standing note from main: Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b1-fleet-account-billing-and-status/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: #1786 needs no code: 6c66adb0 added the status drift check (fleet.py:2266-2281), its test (tests/scripts/test_fleet_status_drift_b508.py) and the docstring at fleet.py:44; this PR closes it (lead's ruling).
Ruling: `ends` with a date of today or earlier counts as lapsed, not only `ended`: main's capture shows the account dated 2026-12-10 lapsed on that day (lead's ruling).
Ruling: a lapsed account is marked machine-wide in usage-limits.json for 24 h, under its entry and its profile name, so every run's account choice skips it; a 24 h mark costs at most one day of an account that was paid meanwhile (lead's ruling).
Ruling: the move reuses the parked-batch resume brief (`_write_brief` with a batch copy whose state is parked), so the new lead reads the old lead's commits, files and progress (lead's ruling).
Ruling: [scope] sign-in stops of a lead and billing stops of non-lead fleet workers keep today's handling; Max's decision names the lead (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CP["claude-profile usage --json billing"] --> L["accounts.lapsed"]
  L --> S["accounts._skip"]
  S --> PA["pick_account, reasons, sl accounts, backlog cap"]
  Stop["lead stop: can't use your Claude subscription"] --> R["backlog_run._round"]
  R --> M["backlog_run._move_lead"]
  M -->|"mark 24 h, why"| UL["usage_limits.mark"]
  UL --> CA["fleet.choose_account skips marked"]
  M --> SP["fleet_lead.spawn_lead same worktree"]
  SP --> CA
  M -->|"B moved: ..."| Out["backlog run keeps going"]
```

## File structure

- skills/subagent-driven-development/scripts/accounts.py: `lapsed`, `_skip` checks it, `_remember` keeps billing.
- tests/scripts/test_accounts_billing_1864.py: lapsed cases, skip, pick, skip line, stored billing.
- skills/subagent-driven-development/scripts/usage_limits.py: `mark(..., why)`, `reasons`, grouped `status_line`.
- tests/scripts/test_usage_limits_why_1864.py: reason storage and status line.
- skills/subagent-driven-development/scripts/backlog_run.py: `LAPSE_MS`, `lapsed_stop`, `_move_lead`, the two `_round` hooks.
- tests/scripts/test_backlog_lapsed_lead_1864.py: matcher, move, the four parks, background gate.
- docs/fleet.md: #1878 sentence, billing skip bullet, escalation sentence, table row.

## Task graph

```mermaid
flowchart LR
  T1[billing skip]
  T2[limit mark reasons]
  T3[lead moves on lapse]
  T4[fleet docs]
  %% taskgraph
  T2 --> T3
  T1 --> T4
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 billing skip :t1, 0, 96s
  T3 lead moves on lapse :t3, 96, 114s
  T4 fleet docs :t4, 210, 90s
  section lane 2
  T2 limit mark reasons :t2, 0, 96s
```

critical path: T2 → T3 → T4 (5.0 min) · peak width 2 · predicted build 5.0 min · predicted total ≈ 11.6 min

## accounts

**Probe entry:** none (accounts.lapsed takes a usage dict, not text; the named tests cover it)

### T1 billing skip · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/accounts.py, tests/scripts/test_accounts_billing_1864.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** 1
**Consumes:** accounts._skip(a: dict[str, Any], tier: str | None = None) -> str | None (existing) · accounts._remember(report: dict[str, Any], now: float) -> None (existing)
**Produces:** accounts.lapsed(a: dict[str, Any], today: date | None = None) -> str | None
  e.g. `lapsed({"billing": {"state": "ends", "date": "2026-12-10"}}, date(2026, 12, 10))` -> `"subscription ends 2026-12-10"`
  e.g. `lapsed({"billing": {"state": "ended", "date": "2026-12-01"}}, date(2026, 12, 10))` -> `"subscription ended 2026-12-01"`
  e.g. `lapsed({"billing": {"state": "renews", "date": "2026-12-20"}}, date(2026, 12, 10))` -> `None`
**Review Focus:** encoding: `test_not_lapsed` (null billing, a non-dict billing, an unparsable date, an unknown state: None)
**Test code (verbatim):**
```python
"""#1864: account choice skips an account whose claude-profile billing lapsed."""
import json
from datetime import date

from test_accounts import acc
import accounts as ac

TODAY = date(2026, 12, 10)


def billed(name, n, billing, **limits):
    return {**acc(name, n, **limits), "billing": billing}


def test_lapsed_ends_today_or_earlier():
    assert ac.lapsed({"billing": {"state": "ends", "date": "2026-12-10"}}, TODAY) == "subscription ends 2026-12-10"
    assert ac.lapsed({"billing": {"state": "ends", "date": "2026-12-09"}}, TODAY) == "subscription ends 2026-12-09"


def test_lapsed_ended():
    assert ac.lapsed({"billing": {"state": "ended", "date": "2026-12-01"}}, TODAY) == "subscription ended 2026-12-01"


def test_not_lapsed():
    for billing in ({"state": "ends", "date": "2026-12-14"}, {"state": "renews", "date": "2026-12-20"}, None, "ends",
                    {"state": "ends", "date": "soon"}, {"state": "ends"}, {"state": "paused", "date": "2026-12-01"}):
        assert ac.lapsed({"billing": billing}, TODAY) is None
    assert ac.lapsed({}, TODAY) is None


def test_skip_pick_and_skip_line_use_billing():
    today = date.today().isoformat()
    usage = {"accounts": [billed("claude1", 1, {"state": "ends", "date": today}, weekly_all=2),
                          billed("claude2", 2, {"state": "renews", "date": "2099-01-01"}, weekly_all=50)]}
    assert ac._skip(usage["accounts"][0]) == f"subscription ends {today}"
    assert ac.pick_account(usage, ["claude1", "claude2"]) == "claude2"
    assert ac.reasons(usage, ["claude1", "claude2"]) == [f"claude1: subscription ends {today}"]
    assert ac.skip_line(usage, ["claude1", "claude2"]) == f"accounts skipped: claude1 (subscription ends {today})"


def test_billing_beats_a_failed_reading():
    a = {**billed("claude3", 3, {"state": "ended", "date": "2026-12-01"}, weekly_all=1), "error": "HTTP 500"}
    assert ac._skip(a) == "subscription ended 2026-12-01"


def test_stored_reading_keeps_billing(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    a = billed("claude1", 1, {"state": "ended", "date": "2026-12-01"}, weekly_all=2)
    ac._remember({"accounts": [a]}, 1000.0)
    stored = json.loads(ac._store().read_text())["claude1"]["account"]
    assert stored["billing"] == {"state": "ended", "date": "2026-12-01"}
```
**Steps:** 1 write the test file, 2 `run_tests --fast tests/scripts/test_accounts_billing_1864.py --task T1`: FAIL, 3 add `lapsed` above `_skip` (import `date` from datetime; `billing` must be a dict, `state` `ended` gives `subscription ended <date>`, `state` `ends` with `date.fromisoformat(date) <= today` gives `subscription ends <date>`, anything else or a ValueError/TypeError gives None; `today` defaults to `date.today()`), make `lapsed(a)` the first check of `_skip`, add `"billing"` to the keys `_remember` keeps, 4 run: PASS, then also run tests/scripts/test_accounts.py.
**Notes:** `reasons` returns `"<name>: <why>"` for each skipped account; existing reasons and `sl accounts` lines need no other change.

## limits

**Probe entry:** none (usage_limits writes a machine-wide file; the named tests drive it under SUPERLITE_HOME)

### T2 limit mark reasons · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/usage_limits.py, tests/scripts/test_usage_limits_why_1864.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** 2
**Consumes:** usage_limits.active(now_ms: int | None = None) -> dict[str, int] (existing)
**Produces:** usage_limits.mark(account: str, until_ms: int, why: str | None = None) -> None · usage_limits.reasons(now_ms: int | None = None) -> dict[str, str]
  e.g. after `mark("c3", 1796896800000, why="subscription unusable")` and `mark("c1", 1796826000000)`: `reasons(1796810400000)` -> `{"c1": "usage limit", "c3": "subscription unusable"}`
  e.g. `status_line(1796810400000, "UTC")` after those marks -> `"accounts limited: c1 until Dec 09 14:20 (usage limit); c3 until Dec 10 10:00 (subscription unusable)"`
**Review Focus:** state: `test_reason_follows_the_later_time`, `test_expired_entry_drops_its_reason`; file: `test_old_file_without_why`
**Test code (verbatim):**
```python
"""#1864: a usage-limits mark carries its reason; status_line groups the accounts by reason."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import usage_limits as ul  # noqa: E402

REF = 1796810400000  # Dec 09 10:00 UTC
T1 = 1796826000000  # Dec 09 14:20 UTC
T2 = 1796896800000  # Dec 10 10:00 UTC


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ul.time, "time", lambda: REF / 1000)


def test_reason_stored_and_read():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c1", T1)
    assert ul.reasons(REF) == {"c1": "usage limit", "c3": "subscription unusable"}
    data = json.loads(ul._path().read_text())
    assert data["accounts"] == {"c1": T1, "c3": T2} and data["why"] == {"c3": "subscription unusable"}


def test_status_line_groups_by_reason():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c1", T1)
    assert ul.status_line(REF, "UTC") == "accounts limited: c1 until Dec 09 14:20 (usage limit); c3 until Dec 10 10:00 (subscription unusable)"


def test_status_line_unchanged_without_reasons():
    ul.mark("c3", T1)
    ul.mark("c1", T1)
    assert ul.status_line(REF, "UTC") == "accounts limited: c1 until Dec 09 14:20, c3 until Dec 09 14:20 (usage limit)"


def test_reason_follows_the_later_time():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c3", T1)
    assert ul.active(REF) == {"c3": T2} and ul.reasons(REF) == {"c3": "subscription unusable"}
    ul.mark("c3", T2 + 1)
    assert ul.reasons(REF) == {"c3": "usage limit"}


def test_expired_entry_drops_its_reason(monkeypatch):
    ul.mark("c3", T1, why="subscription unusable")
    monkeypatch.setattr(ul.time, "time", lambda: (T1 + 1) / 1000)
    ul.mark("c1", T2)
    data = json.loads(ul._path().read_text())
    assert data["accounts"] == {"c1": T2} and data.get("why", {}) == {}


def test_old_file_without_why():
    p = ul._path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"accounts": {"c3": T1}}))
    assert ul.active(REF) == {"c3": T1} and ul.reasons(REF) == {"c3": "usage limit"}
```
**Steps:** 1 write the test file, 2 `run_tests --fast tests/scripts/test_usage_limits_why_1864.py --task T2`: FAIL, 3 implement: `_why()` reads the file's `"why"` object (str values only); `mark` keeps the reason of each kept entry, sets `why` for `account` when `until_ms` is at least the stored time (pops it when `why` is None), keeps the stored reason otherwise, and writes `"why"` only when it has entries; `reasons` maps each `active` account to its reason, default `usage limit`; `status_line` groups the active accounts by reason (`usage limit` first, then the other reasons sorted), each group `", ".join("<k> until <clock>")` sorted by account plus ` (<reason>)`, groups joined by `"; "`, 4 run: PASS, then also run tests/scripts/test_usage_limits_1692.py.
**Notes:** with only usage-limit entries `status_line` returns the old text byte for byte (test_usage_limits_1692.py pins it).

## backlog

**Probe entry:** none (tests drive backlog_run.main wait with the bk fixture's fake fleet)

### T3 lead moves on lapse · Complexity 4 (O-1) · Est. context 45k
```mermaid
sequenceDiagram
  participant R as _round
  participant M as _move_lead
  participant U as usage_limits
  participant F as fleet_lead
  R->>M: lapsed stop, no Status line
  M->>U: mark acct and profile, now + LAPSE_MS, why
  M->>F: spawn_lead same worktree
  F-->>M: new lead record
  M->>M: send brief, stop old lead, update batch
  M-->>R: B moved line
```
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_lapsed_lead_1864.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 190 LOC, fast tests)
**Covers:** 3
**Consumes:** usage_limits.mark(account: str, until_ms: int, why: str | None = None) -> None (T2) · usage_limits.clock(ms: int, tz: str | None = None) -> str (existing) · backlog_run._write_brief (existing) · backlog_run._summaries (existing) · backlog_run._park (existing) · backlog_run._stop (existing) · backlog_run._lead_account (existing) · backlog_run._lead_profile (existing) · fleet_lead.spawn_lead (existing) · run_config.active (existing) · run_config.build_lead (existing)
**Produces:** backlog_run.lapsed_stop(rec: dict[str, Any] | None) -> bool · backlog_run.LAPSE_MS: int = 86400000
  e.g. `lapsed_stop({"last": "Claude Code can't use your Claude subscription, usually because a payment is past due"})` -> `True`
  e.g. `lapsed_stop({"last": "Status: DONE\nClaude Code can't use your Claude subscription"})` -> `False`
**Review Focus:** protocol: `test_lapsed_stop_moves_the_lead`, `test_lapsed_stop_passes_the_background_gate`; state: `test_second_lapse_on_a_left_account_parks`, `test_no_other_account_parks`, `test_new_lead_without_brief_parks`, `test_unknown_account_parks`
**Test code (verbatim):**
```python
"""#1864: a lead that stops on a lapsed subscription restarts on another account; the account is skipped for 24 h."""
import sys

import pytest
from test_backlog_run import bk, get, run, running, br, bs  # noqa: F401
import usage_limits

LAPSED = "Claude Code can't use your Claude subscription, usually because a payment is past due"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(usage_limits, "_now", lambda: 5000)


def lapsed(bk, account="c3", profile="claude3", text=LAPSED, **kw):
    wt = running(bk, branch="superlite/b1-t", phase="single", **kw)
    bk.n[0] = 1
    if account:
        bk.fleets[str(bk.sd)] = {"workers": {"W1": {"account": account, "profile": profile}}}
    bk.stops["W1"] = {"t": 2000, "last": text}
    return wt


def test_lapsed_stop_matcher():
    assert br.lapsed_stop({"last": LAPSED})
    assert br.lapsed_stop({"last": LAPSED.replace("'", "’")})
    assert not br.lapsed_stop({"last": "Status: DONE\n" + LAPSED})
    assert not br.lapsed_stop({"last": "x " + LAPSED})
    assert not br.lapsed_stop({"last": LAPSED + " " + "y" * 300})
    assert not br.lapsed_stop(None) and not br.lapsed_stop({})


def test_lapsed_stop_moves_the_lead(bk, capsys):
    wt = lapsed(bk)
    rc, out = run(capsys, "wait", "--timeout", "0")
    until = 5000 + br.LAPSE_MS
    assert f"B1 moved: lead W1 stopped: account c3 cannot use its subscription; skipped until {usage_limits.clock(until)}; lead W2 runs on account c3" in out
    assert not br.urgent(next(x for x in out.splitlines() if x.startswith("B1 moved:")))
    x = get(bk, "B1")
    assert x["state"] == "running" and x["lead"] == "W2" and x["agent"] == "sl-m-W2" and x["moved_from"] == ["c3"]
    assert not x.get("reprompted") and x["since"] == 5000 and x["leads"][-1]["id"] == "W2"
    assert usage_limits.active(5000) == {"c3": until, "claude3": until}
    assert usage_limits.reasons(5000) == {"c3": "subscription unusable", "claude3": "subscription unusable"}
    calls = [c for c in bk.calls if c[0] in ("spawn", "send", "stop", "text")]
    assert calls == [("spawn", wt.name), ("send", "W2", "lead.md", "B1"), ("stop", ["W1"])]
    assert "resume=True" in (wt / ".superlite" / "briefs" / "lead.md").read_text()


def test_lapsed_stop_passes_the_background_gate(bk, capsys):
    lapsed(bk)
    bk.stops["W1"]["bg"] = True
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 moved: lead W1" in out


def test_second_lapse_on_a_left_account_parks(bk, capsys):
    lapsed(bk, moved_from=["c3"])
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped again: account c3 cannot use its subscription"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_unknown_account_parks(bk, capsys):
    lapsed(bk, account=None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: its account cannot use its subscription (account unknown)"
    assert usage_limits.active(5000) == {} and not any(c[0] == "spawn" for c in bk.calls)


def test_no_other_account_parks(bk, capsys, monkeypatch):
    lapsed(bk)

    def none(*a, **k):
        print("BLOCKED: no account with headroom")
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["fleet_lead"], "spawn_lead", none)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; no lead started on another account"
    assert "c3" in usage_limits.active(5000)


def test_new_lead_without_brief_parks(bk, capsys, monkeypatch):
    lapsed(bk)

    def fail(sd, wid, brief, label=""):
        raise sys.modules["fleet"].hc.HerdrError("pane gone")
    monkeypatch.setattr(sys.modules["fleet_io"], "send_brief", fail)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; new lead W2 got no brief"
    assert ("stop", ["W2"]) in bk.calls
```
**Steps:** 1 write the test file, 2 `run_tests --fast tests/scripts/test_backlog_lapsed_lead_1864.py --task T3`: FAIL, 3 implement in backlog_run.py:
  - constants near `RESUME_MS`: `LAPSE_MS = 86400000`, `LAPSED = ("Claude Code can't use your Claude subscription", "Claude Code can’t use your Claude subscription")`.
  - `lapsed_stop(rec)`: `last = str((rec or {}).get("last") or "").strip()`; True when it has no newline, at most `usage_limits.TEXT_MAX` characters and starts with an item of `LAPSED`.
  - `_round`, background gate: add `and not lapsed_stop(rec)` beside `not fleet_remote_account.signed_out_stop(rec)`.
  - `_round`, after the `if b.get("merged")` block and before `until = usage_limits.limit_until(...)`: `if lapsed_stop(rec) and not STATUS.search(_stop_text(rec)): out.extend(_move_lead(p, sd, data, b, wt)); continue`.
  - `_move_lead(p, sd, data, b, wt) -> list[str]` (docstring cites #1864), in order: `acct`, `prof` from `_lead_account`, `_lead_profile`; no `acct`: `_park` with `lead stopped: its account cannot use its subscription (account unknown)`. Else `until = _now_ms() + LAPSE_MS`; `usage_limits.mark(acct, until, why="subscription unusable")`, and the same for `prof` when it is set and differs. `acct` or `prof` already in `b.get("moved_from")`: `_park` with `lead stopped again: account <acct> cannot use its subscription`. Else `phase = b.get("phase") or "single"`; `rc = run_config.active(wt / ".superlite")`; `lrc = run_config.build_lead(rc) if phase == "build" else rc` (None: park with `...; no lead.build_model in the run config`); `brief = _write_brief(sd, data, {**b, "state": "parked", "reason": f"lead stopped: account {acct} cannot use its subscription"}, wt, b.get("branch") or "", lrc, phase, _summaries(sd, data, b, backlog_brief))`; `rec = fleet_lead.spawn_lead(sd, wt, lrc["lead"]["model"], rc=lrc)` inside `except SystemExit`: park with `lead stopped: account <acct> cannot use its subscription; no lead started on another account`; `fleet_io.send_brief(sd, rec["id"], str(brief), b["id"])` inside `except fleet.hc.HerdrError`: `_stop(sd, rec["id"])`, park with `...; new lead <id> got no brief`; then `_stop(sd, b["lead"])` and `bs.update` the batch: `lead`, `agent` (rec name), `since` now, `leads` plus `{"id", "phase", "model"}`, `moved_from` plus `acct`, `reprompted`, `question_reprompted`, `idle_reprompted` False, `idle_at` 0, `gone_seen` {}, `gone_workers` []. Return `[f"{bid} moved: lead {old} stopped: account {acct} cannot use its subscription; skipped until {usage_limits.clock(until)}; lead {rec['id']} runs on account {rec.get('account') or 'unknown'}"]`.
  4 run: PASS, then also run tests/scripts/test_backlog_limit_pause_1692.py and tests/scripts/test_backlog_run.py.
**Notes:** `_park(p, sd, data.get("repo", ""), b, reason, out)` stops the old lead itself; a park line is urgent and ends `backlog run`, the moved line is not. Import fleet, fleet_io, fleet_lead, backlog_brief and run_config inside `_move_lead` as `_build_start` does.

## docs

**Probe entry:** none (docs only)

### T4 fleet docs · Complexity 1 (O-1) · Est. context 40k
**Owns:** docs/fleet.md
**Components:** 1
**LOC owned:** 8
**Tests:** fast cmd=grep -q 'It also copies F to' docs/fleet.md && grep -q 'subscription ends <date>' docs/fleet.md && grep -q 'Lead stops on a lapsed subscription' docs/fleet.md && grep -q 'subscription unusable' docs/fleet.md
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 8 LOC, docs)
**Covers:** 4
**Consumes:** none (existing docs; texts come from T1 and T3)
**Produces:** none (docs)
**Review Focus:** none (docs)
**Steps:** add each text below exactly; rewrite no other sentence; then run the cmd= check.
  1. Line 157, after the sentence "With `--brief F` it sends F unchanged.": ` It also copies F to `<worktree>/.superlite/briefs/lead.md`, so `sl orchestrator set` reopens the lead's run after `end` (#1796).`
  2. A new bullet right after the bullet at line 56 (the one that ends `(#1182).`): `- An account whose `claude-profile usage` reading has the billing state `ended`, or `ends` dated today or earlier, is skipped as `subscription ended <date>` or `subscription ends <date>`: in `sl accounts`, the `accounts skipped:` line and the backlog cap alike. A stored last reading keeps its billing (#1864).`
  3. Line 187, after the sentence that ends "the row `Lead stops on a usage limit` below has the details (#1692).": ` A lead whose last stop line starts `Claude Code can't use your Claude subscription` gets no re-prompt either: its batch gets a new lead on another account, as the row `Lead stops on a lapsed subscription` below says (#1864).`
  4. A new table row right after the row `| Lead stops on a usage limit | ...`: `| Lead stops on a lapsed subscription | A lead's last stop line, at most 240 characters, starts with `Claude Code can't use your Claude subscription` (straight or curly apostrophe), and its report holds no Status line | `wait` marks the lead's account, and its claude-profile name when that differs, in `~/.superlite/usage-limits.json` for 24 h with the reason `subscription unusable`, so every account choice on this machine skips it; `accounts limited:` lines name each account's reason. It writes the resume brief, stops the old lead, starts a new lead in the same worktree on another account, sends the brief and prints `B moved: lead Wn stopped: account <account> cannot use its subscription; skipped until <time>; lead Wm runs on account <account>`; the batch stays running and `backlog run` goes on. It parks the batch instead when the lead's account is unknown, when the batch already moved off that account, when the skip could not be recorded, when no lead starts on another account, or when the new lead gets no brief |`
**Notes:** keep line breaks as they are; each added text is on the line or row named.

## Review Focus

- accounts (library): encoding (billing shapes), state (stored reading). Cases in T1.
- limits (file I/O): file, state (reason follows the winning time, expiry). Cases in T2.
- backlog (CLI loop): protocol (wait output, urgent lines), state (batch record after a move, every park path). Cases in T3.
