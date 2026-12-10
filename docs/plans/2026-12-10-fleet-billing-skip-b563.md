# B563: fleet account choice skips accounts whose access ended (#1864)

**Goal:** `fleet spawn`, lead starts, the backlog lead cap and `sl accounts` skip an account whose claude-profile billing says its access ended (`ended`, or `ends` dated today or earlier) and name it as `billing: access ended <date>`.
**Architecture:** one new pure helper `accounts.access_ended` read first by `accounts._skip`, which every account choice already calls (pick_account, reasons, skip_line, backlog_cap, `sl accounts`). The stored usage reading keeps `billing`; a fallback reading keeps the live billing.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b563.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Batch file: skills/subagent-driven-development/scripts/accounts.py. Also edited (no started batch holds them): docs/fleet.md, docs/tools.md and the new tests/scripts/test_accounts_billing_1864.py.
- Never edit fleet.py, fleet_waits.py, backlog_cap.py, run_tests.py or tests/scripts/test_run_tests_mutate_1178.py (other batches hold or plan them).
- Exact texts: the `_skip` reason `billing: access ended <date>`; `skip_line` gives `accounts skipped: claude3 (billing: access ended 2026-12-10)`; `sl accounts` prints `claude3 skip billing: access ended 2026-12-10`.
- `accounts._today()` returns `datetime.date.today()`; tests monkeypatch it, never the clock.
- Every existing account, fallback, signed-out, fleet and backlog_cap test keeps passing unedited.
- Standing note from main: this Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). This round cuts slop and takes performance wins without breaking a feature. File no issue yourself: write each new problem as a `Follow-up:` line in your report.
- Builds: the verdict is `sl run_tests`; any build of your own goes under .build/ of the worktree. Simulators: none in this batch.

Ruling: `ends` dated today counts as ended: claude-profile's access_end is 00:00 local of that date, and the #1864 incident hit on that day (lead's ruling).
Ruling: the billing reason comes first in `_skip`, before signed-out, error and limit reasons, since no sign-in or usage fix cures it (lead's ruling).
Ruling: no ranking toward accounts whose access ends soon; #1864 asks only that an ended account is skipped (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CP["claude-profile usage --json: billing"] --> WF["accounts.with_fallback"]
  WF -->|"_remember keeps billing"| ST["usage-last.json"]
  ST -->|"_stored"| WF
  WF --> SK["accounts._skip"]
  AE["accounts.access_ended"] --> SK
  SK --> PA["pick_account, reasons, skip_line"]
  SK --> BC["backlog_cap"]
  SK --> CLI["sl accounts"]
  PA --> CA["fleet.choose_account"]
```

## File structure

- skills/subagent-driven-development/scripts/accounts.py: `_today`, `access_ended`, the billing check in `_skip`, `billing` kept by `_remember`, live billing kept by `with_fallback`.
- tests/scripts/test_accounts_billing_1864.py: the cases below.
- docs/fleet.md: one sentence on the billing skip in the account bullets.
- docs/tools.md: one `accounts` billing (#1864) sub-row after the `accounts` signed out (#1182) row.

## Task graph

```mermaid
flowchart LR
  T1[billing skip]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 billing skip :t1, 0, 226s
```

critical path: T1 (3.8 min) · peak width 1 · predicted build 3.8 min · predicted total ≈ 17.6 min

## accounts

**Probe entry:** none (pure functions over dicts; tests drive them with monkeypatched `_today` and `read_usage`)

### T1 billing skip · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/accounts.py, tests/scripts/test_accounts_billing_1864.py, docs/fleet.md, docs/tools.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** Behaviour
**Consumes:** `accounts._skip(a: dict, tier: str | None = None) -> str | None` (existing) · `accounts.with_fallback(report, env=None, now=None) -> dict` (existing) · `fleet.spawn(sd, plan, tier, proj)` (existing)
**Produces:** `accounts._today() -> datetime.date` · `accounts.access_ended(a: dict, today: datetime.date | None = None) -> str | None`
**Review Focus:** state, encoding: the cases below, each in tests/scripts/test_accounts_billing_1864.py. `D = date(2026, 12, 10)`; `acc` and `lim` come from tests/scripts/test_accounts.py.
- `test_access_ended_examples`: with `today=D`, billing `{"state": "ends", "date": "2026-12-10"}` gives `"2026-12-10"`; `ends` `2026-12-09` gives `"2026-12-09"`; `{"state": "ended", "date": "2026-12-01"}` gives `"2026-12-01"`; `{"state": "ended"}` gives `"?"`; `ends` `2026-12-11` gives None; `{"state": "renews", "date": "2026-12-10"}` gives None.
- `test_access_ended_malformed_is_none`: with `today=D`, an account without `billing`, `billing: None`, `billing: "ends"`, `{"state": "ends"}`, `{"state": "ends", "date": "soon"}`, `{"state": "ends", "date": 20261210}` and `{"state": "ENDS", "date": "2026-12-01"}` each give None, no exception.
- `test_today_default`: `monkeypatch.setattr(ac, "_today", lambda: D)`; `access_ended({"billing": {"state": "ends", "date": "2026-12-10"}})` gives `"2026-12-10"`; `ac._today()` without the patch equals `date.today()` (check in a test that does not patch).
- `test_pick_skips_ended_access_and_names_it`: `_today` patched to D; usage `{"accounts": [claude3 = acc("claude3", 3, weekly_all=3) + billing ends 2026-12-10, claude1 = acc("claude1", 1, weekly_all=65) + billing renews 2026-12-20]}`: `pick_account(u, ["claude1", "claude3"]) == "claude1"`; `reasons(u, ["claude1", "claude3"]) == ["claude3: billing: access ended 2026-12-10"]`; `skip_line(u, ["claude1", "claude3"]) == "accounts skipped: claude3 (billing: access ended 2026-12-10)"`; with only claude3 allowed `pick_account` gives None.
- `test_future_end_still_picked`: claude3 billing ends 2026-12-11, `_today` D: `pick_account(u, ["claude1", "claude3"]) == "claude3"` (lowest weekly).
- `test_billing_reason_before_others`: `_today` D; an account with `error: "usage endpoint unavailable"` and billing ended 2026-12-01, one with `signed_out: True, error: "not signed in"` and billing ends 2026-12-10, one at weekly_all 100 with billing ends 2026-12-09: `_skip` gives `billing: access ended 2026-12-01`, `billing: access ended 2026-12-10`, `billing: access ended 2026-12-09`.
- `test_sl_accounts_prints_billing_skip`: `_today` D, `read_usage` monkeypatched to return the two-account usage above: `ac.main([])` returns 0 and stdout lines are `claude3 skip billing: access ended 2026-12-10` and `claude1 ok 5h=0% weekly=65%`.
- `test_stored_reading_keeps_billing`: `SUPERLITE_HOME` in tmp_path, `read_listing` stubbed to `{"accounts": []}` (as tests/scripts/test_accounts_fallback_909.py's `_home`); `ac.with_fallback({"accounts": [claude3 with billing ends 2026-12-10 and weekly_all 3]})`; the `usage-last.json` entry for claude3 holds `billing == {"state": "ends", "date": "2026-12-10"}` and no `email` or `plan`; then `ac.with_fallback(None)` (whole call failed) rebuilds claude3 with that billing, and with `_today` D `_skip` on it gives `billing: access ended 2026-12-10`.
- `test_fallback_keeps_live_billing`: store claude3's good reading with billing renews 2026-12-20; then a report whose claude3 entry has `error: "usage endpoint unavailable"`, `limits: []` and billing ended 2026-12-10: the returned claude3 has `stale_s` set and `billing == {"state": "ended", "date": "2026-12-10"}`; a live entry with `billing: None` keeps the stored billing.
- `test_spawn_skips_ended_account`: the `world` and `usage` fixtures of tests/scripts/test_accounts_signed_out_1182.py (imported from test_fleet and test_fleet_usage_unknown_917), `_today` D, `usage["report"] = {"accounts": [claude1 weekly_all 5 with billing ends 2026-12-10, acc("claude3", 3, weekly_all=50)]}`: `fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"` and stderr holds `accounts skipped: claude1 (billing: access ended 2026-12-10)`.
**Steps:** 1 write the failing tests, 2 run them with `sl run_tests --fast tests/scripts/test_accounts_billing_1864.py --task T1 --plan .superlite`: FAIL, 3 implement, 4 run them: PASS, then `sl run_tests --fast` on tests/scripts/test_accounts.py, test_accounts_fallback_909.py, test_accounts_signed_out_1182.py, test_accounts_cli_b54.py, test_fleet_usage_unknown_917.py, test_backlog_cap_748.py and every tests/scripts/test_docs_*.py file that reads docs/fleet.md or docs/tools.md (grep them): PASS; `uv run ruff check` and `uv run ty check` on accounts.py clean.
**Notes:** keep accounts.py's `# O(...)` comment on every new line, as the file does. `access_ended` parses with `date.fromisoformat` and catches TypeError and ValueError. In `_remember` the kept keys become `("name", "n", "limits", "billing")`. In `with_fallback`'s stored branch append `{**got[0], "billing": a["billing"]}` when `a.get("billing")` is a dict, else `got[0]`. Docs: in docs/fleet.md add one sentence to the bullet that starts "An account whose `claude-profile usage` reading failed is unknown" or a new bullet right after it: an account whose claude-profile billing says access ended (`ended`, or `ends` dated today or earlier) is skipped as `billing: access ended <date>` (#1864); in docs/tools.md add the row `| \`accounts\` billing (#1864) | ... |` right after the `accounts` signed out (#1182) row, saying the same and that `sl accounts` prints `skip billing: access ended <date>`. Leave the existing rows byte-exact.

## Review Focus

- T1: an `ends` date in the future and every malformed billing keep the account usable; the stored reading never gains email or plan; no caller of `_skip` changes.

## Self-review

Spec Behaviour 1 and 2 map to `access_ended` and `_skip`; 3 and 4 to `_remember` and `with_fallback`; one task, no edges; every reason text is fixed in Global constraints.
