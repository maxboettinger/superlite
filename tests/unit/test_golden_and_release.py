"""The golden runner (tools/golden) and `sl release` (tools/release)."""
import atexit
import io
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import pytest

import tools
from _fixtures import HOST_VARS
from backlog_fixtures import batch as b
from helpers import SCRIPTS
from helpers.backlog import backlog_run_bk as bk, bs, get, put, run
from helpers.golden_fakes import CASE, Fake, ROW, _attempt_args, env, flaky
from superlite.backends import herdr as hc
from superlite.backlog import brief as bb
from tools.golden import golden, golden_case as gc, golden_case, golden_remote as gr, golden_seal as gs
from tools.release import release

# what tests/scripts/conftest.py gives the files this module replaces: the user's real ~/.superlite, config and
# machine gates stay out. A session home at import: module-level ENV dicts and subprocesses never see it (#550).
_SESSION_HOME = tempfile.mkdtemp(prefix="sl-home-")
os.environ["SUPERLITE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["SUPERLITE_GUARD_SECONDS"] = "30"  # the judge's wall-clock budget under suite load (#739)
_OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE",
        "SUPERLITE_MACHINE_LIMIT", "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE",
        "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")
_HOMES = {"SUPERLITE_HOME": "_sl_home", "SUPERLITE_USER_TEST_CMD": "_user_test_cmd.json",
          "SUPERLITE_DERIVED_DATA_HOME": "_derived_data", "SUPERLITE_SCRATCH_HOME": "_scratch"}


@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for name, folder in _HOMES.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")  # most tests assert real commits
    for name in _OFF:
        monkeypatch.setenv(name, "0")
    for name in HOST_VARS:
        monkeypatch.delenv(name, raising=False)


# --- from test_golden.py --------------------------------------------------------------------------------------

HIDDEN = {"exit": 0, "passed": 3, "failed": 0, "skipped": 0, "errors": 0}
SUITE = {"passed": 10, "failed": 0}
FACTS = {"state": "parked", "reason": "BLOCKED (ship not approved)", "hidden": HIDDEN, "suite": SUITE, "row": ROW}


@pytest.fixture
def _abort_clear():
    yield
    golden.ABORT.clear()


def facts(**kw):
    return {**FACTS, **kw}


def row_with(**kw):
    return {**ROW, **kw}


@pytest.mark.usefixtures("_abort_clear")
def test_score_examples():
    assert golden.score(CASE, FACTS) == {"passed": True, "why": [], "warn": [], "lead_usd": 3.0, "total_usd": 3.5,
                                         "lead_turns": 60, "wall_min": 30.0, "hidden_share": 1.0, "suite": SUITE}
    red = {"exit": 1, "passed": 3, "failed": 2, "skipped": 0, "errors": 1}
    r = golden.score(CASE, facts(hidden=red))
    assert r["passed"] is True and r["why"] == [] and r["hidden_share"] == 0.5


@pytest.mark.usefixtures("_abort_clear")
def test_score_suite_red_fails():
    r = golden.score(CASE, facts(suite={"passed": 9, "failed": 1}))
    assert r["passed"] is False and r["why"] == ["suite red"]


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("suite", [None, {"passed": 0, "failed": 0}])
def test_score_no_green_full_suite_fails(suite):
    r = golden.score(CASE, facts(suite=suite))
    assert r["passed"] is False and r["why"] == ["no green full suite run"]


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_share_computed():
    assert golden.hidden_share({"passed": 3, "failed": 2, "errors": 1}) == 0.5
    assert golden.hidden_share({"passed": 0, "failed": 0, "errors": 0}) == 0.0
    assert golden.hidden_share({"passed": 1, "failed": 2, "errors": 0}) == 0.33
    assert golden.hidden_share(None) == 0.0


@pytest.mark.usefixtures("_abort_clear")
def test_score_warns_on_share_drop():
    low = {"exit": 1, "passed": 1, "failed": 3, "skipped": 0, "errors": 0}
    r = golden.score(CASE, facts(hidden=low, earlier=[0.75, 1.0]))
    assert r["passed"] is True and r["warn"] == ["hidden tests 0.25 below earlier runs (lowest 0.75)"]
    assert golden.score(CASE, facts(hidden=low, earlier=[]))["warn"] == []
    assert golden.score(CASE, facts(hidden=low, earlier=[0.25, 1.0]))["warn"] == []


@pytest.mark.usefixtures("_abort_clear")
def test_score_no_row():
    r = golden.score(CASE, facts(row=None))
    assert r["passed"] is False and r["why"] == ["no cost row"]


@pytest.mark.usefixtures("_abort_clear")
def test_score_timeout():
    r = golden.score(CASE, facts(state="timeout", reason="", hidden=None, suite=None))
    assert r["passed"] is False and r["why"] == ["timeout"]


@pytest.mark.usefixtures("_abort_clear")
def test_score_other_block():
    r = golden.score(CASE, facts(reason="BLOCKED: tests red"))
    assert r["why"] == ["lead ended: BLOCKED: tests red"]


@pytest.mark.usefixtures("_abort_clear")
def test_score_process_facts():
    r = golden.score(CASE, facts(row=row_with(grade={"tasks": 0, "final_rounds": 0}, tests={"full": 0})))
    assert r["why"] == ["no plan tasks", "no final review", "suite never ran"]


@pytest.mark.usefixtures("_abort_clear")
def test_score_warns():
    r = golden.score(CASE, facts(row=row_with(lead={"cost_usd": 7.0, "turns": 130, "wall_s": 60})))
    assert r["passed"] is True
    assert r["warn"] == ["lead cost 7.00 above 2x baseline 3.10", "lead turns 130 above 2x baseline 60"]
    assert golden.score({"id": "x"}, facts(row=row_with(lead={"cost_usd": 70, "turns": 900, "wall_s": 1})))["warn"] == []


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_check(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (calls.append((cmd, cwd)) or (0, "1 passed in 0.1s")))
    assert golden.hidden_ok(CASE, tmp_path) is True
    assert (tmp_path / "tests/t.py").read_text() == "x"
    assert calls == [(["pytest", "-q", "tests/t.py"], tmp_path)]
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (1, "red"))
    assert golden.hidden_ok(CASE, tmp_path) is False


@pytest.mark.usefixtures("_abort_clear")
def test_run_example(env):
    flaky(env, [True])
    rows = golden.run([CASE], env.repo, env.out, seal=Fake())
    assert rows == [{"v": 1, "row": "golden", "case": "small", "attempt": 1, "passed": True, "why": [], "warn": [],
                     "started": True, "lead_usd": 3.0, "total_usd": 3.5, "lead_turns": 60, "wall_min": 30.0, "plugin": "1.5.244+076a39a",
                     "hidden": {"exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0}, "hidden_share": 1.0,
                     "suite": {"passed": 10, "failed": 0}}]


@pytest.mark.usefixtures("_abort_clear")
def test_run_rerun_once(env):
    flaky(env, [False, True])
    rows = golden.run([CASE], env.repo, env.out, seal=Fake())
    assert [(r["attempt"], r["passed"]) for r in rows] == [(1, False), (2, True)]


@pytest.mark.usefixtures("_abort_clear")
def test_run_no_rerun(env):
    flaky(env, [False])
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())
    assert [(r["attempt"], r["passed"]) for r in rows] == [(1, False)]


@pytest.mark.usefixtures("_abort_clear")
def test_run_start_failure(env):
    fake = Fake(start_ok=False)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=fake)
    assert rows[0]["passed"] is False and rows[0]["why"] == ["lead did not start: BLOCKED: B1 lead did not start"]
    assert fake.cleaned == fake.clones and len(fake.clones) == 1


@pytest.mark.usefixtures("_abort_clear")
def test_run_start_failure_marked_and_not_rerun(env):
    fake = Fake(start_ok=False)
    rows = golden.run([CASE], env.repo, env.out, rerun=True, seal=fake)
    assert len(rows) == 1 and rows[0]["started"] is False and rows[0]["passed"] is False
    assert rows[0]["why"][0].startswith("lead did not start: ")


@pytest.mark.usefixtures("_abort_clear")
def test_history_skips_unstarted(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    rows = [{"row": "golden", "case": "small", "lead_usd": 2.0, "started": True},
            {"row": "golden", "case": "small", "lead_usd": 0.0, "started": False},
            {"row": "golden", "case": "small", "lead_usd": 4.0}]
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 2 median lead $3.00 (noise from 5 runs)"


@pytest.mark.usefixtures("_abort_clear")
def test_cli_not_run_line(cli, capsys):
    cli.ok["v"] = False
    cli.started = False
    assert golden.main(["run", "--ids", "small", "--root", cli.root]) == 1
    assert capsys.readouterr().out.strip() == "small: NOT RUN lead did not start: cap: 0"


@pytest.mark.usefixtures("_abort_clear")
def test_run_cleanup_always(env):
    fake = Fake(row_raises=True)
    flaky(env, [True])
    with pytest.raises(RuntimeError):
        golden.run([CASE], env.repo, env.out, seal=fake)
    assert fake.cleaned == fake.clones and len(fake.clones) == 1
    assert not fake.works[0].exists()


@pytest.mark.usefixtures("_abort_clear")
def test_run_parallel_isolated(env):
    flaky(env, [True, True])
    fake = Fake()
    golden.run([CASE, {**CASE, "id": "typical"}], env.repo, env.out, seal=fake)
    assert len(set(fake.clones)) == 2
    assert len({c.parent.parent for c in fake.clones}) == 1
    assert all(not c.exists() for c in fake.clones)
    assert not fake.clones[0].parent.parent.exists()


@pytest.mark.usefixtures("_abort_clear")
def test_results_append(env):
    flaky(env, [True, True])
    golden.run([CASE], env.repo, env.out, seal=Fake())
    first = env.out.read_text()
    golden.run([CASE], env.repo, env.out, seal=Fake())
    text = env.out.read_text()
    assert text.startswith(first) and len(text.splitlines()) == 2


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    ids = ["small", "typical", "large"]
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [{**CASE, "id": i} for i in ids])
    seen = []
    ok = {"v": True}

    def fake_run(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        seen.append([c["id"] for c in cases])
        if ns.__dict__.get("started") is False:
            return [{"case": c["id"], "passed": False, "started": False, "why": ["lead did not start: cap: 0", "more"]} for c in cases]
        return [{"case": c["id"], "passed": ok["v"] or c["id"] != "small", "why": ["x"]} for c in cases]
    monkeypatch.setattr(golden, "run", fake_run)
    ns = types.SimpleNamespace(root=str(tmp_path), seen=seen, ok=ok)
    return ns


@pytest.mark.usefixtures("_abort_clear")
def test_cli_levels(cli):
    assert golden.main(["run", "--level", "minor", "--root", cli.root]) == 0
    assert golden.main(["run", "--level", "major", "--root", cli.root]) == 0
    assert golden.main(["run", "--ids", "large", "--root", cli.root]) == 0
    assert cli.seen == [["small", "typical"], ["small", "typical", "large"], ["large"]]
    assert golden.main(["run", "--ids", "nope", "--root", cli.root]) == 2


@pytest.mark.usefixtures("_abort_clear")
def test_cli_exit(cli):
    assert golden.main(["run", "--root", cli.root]) == 0
    cli.ok["v"] = False
    assert golden.main(["run", "--root", cli.root]) == 1


@pytest.mark.usefixtures("_abort_clear")
def test_cli_worker_refused(cli, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    assert golden.main(["run", "--root", cli.root]) == 2


@pytest.mark.usefixtures("_abort_clear")
def test_history(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0)))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 3 median lead $3.00 (noise from 5 runs)"


@pytest.mark.usefixtures("_abort_clear")
def test_history_noise_from_five_runs(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0, 3.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 4 median lead $3.00 (noise from 5 runs)"
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0, 3.0, 3.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 5 median lead $3.00 max/min 2.00"


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("out,want", [("1 skipped in 0.1s", False), ("3 passed in 1s", True),
                                      ("2 passed, 1 skipped in 1s", False), ("", False)])
def test_hidden_needs_a_passed_test(tmp_path, monkeypatch, out, want):
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (0, out))
    assert golden.hidden_ok(CASE, tmp_path) is want


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_text_written_as_utf8(tmp_path, monkeypatch):
    case = {**CASE, "hidden_tests": [{"path": "tests/t.py", "text": "x = 'caf\u00e9'\n"}]}
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (0, "1 passed"))
    real = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, data, encoding=None, **kw: real(self, data, encoding=encoding or "cp1252", **kw))
    golden.hidden_ok(case, tmp_path)
    assert (tmp_path / "tests/t.py").read_bytes() == b"x = 'caf\xc3\xa9'\n"


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_check_has_timeout(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (seen.append(timeout) or (0, "")))
    golden.hidden_ok(CASE, tmp_path)
    assert seen == [golden.TEST_TIMEOUT]


@pytest.mark.usefixtures("_abort_clear")
def test_score_parked_other_reason_and_error():
    assert golden.score(CASE, facts(reason="idle for 10 minutes"))["why"] == ["lead ended: idle for 10 minutes"]
    assert golden.score(CASE, facts(state="needs_decision", reason="Which?"))["why"] == ["lead ended: needs_decision Which?"]
    assert golden.score(CASE, facts(state="timeout", reason="", hidden=None, suite=None))["why"] == ["timeout"]


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_tests_wait_for_lead(env):
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: {"state": "timeout", "reason": ""}
    env.mp.setattr(golden, "hidden_run", lambda case, wt: pytest.fail("hidden tests written while the lead may still run"))
    env.mp.setattr(golden, "SLICE_S", 10)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, timeout_s=10, seal=fake)
    assert rows[0]["why"] == ["timeout"] and fake.cleaned == fake.clones


@pytest.mark.usefixtures("_abort_clear")
def test_await_cost_cap_reads_live_cost(env):
    waits = []
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: waits.append(timeout_s) or {"state": "timeout", "reason": ""}
    fake.lead_cost = lambda clone: 100.0
    res = golden._await(fake, Path("c"), CASE, 5400)
    assert res["state"] == "timeout" and len(waits) == 1


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("profile,expected", [("subscription", 2), ("api", 1), (None, 1)])
def test_golden_subscription_uses_the_lead_profile(tmp_path, monkeypatch, profile, expected):
    lead = {"SUPERLITE_FLEET_ROLE": "lead"}
    if profile:
        lead["CLAUDE_CONFIG_DIR"] = profile
    write_fleet(tmp_path, {"W1": {"role": "lead", "launch": {"argv": [], "env": lead, "cwd": str(tmp_path)}}})
    monkeypatch.setattr(gs, "_env", lambda: {"CLAUDE_CONFIG_DIR": "subscription"})

    def status(claude, env, cwd):
        assert cwd == tmp_path
        return True, {"loggedIn": True, "apiProvider": "firstParty", "subscriptionType": "max",
                      "authMethod": "claude.ai" if env.get("CLAUDE_CONFIG_DIR") == "subscription" else "api_key"}

    monkeypatch.setattr(golden.claude_auth, "status", status)
    waits = []
    fake = Fake()
    fake.wait = lambda clone, timeout_s: waits.append(timeout_s) or {"state": "timeout"}
    fake.lead_cost = lambda clone: 100.0
    golden._await(fake, tmp_path, CASE, 2 * golden.SLICE_S)
    assert len(waits) == expected


@pytest.mark.usefixtures("_abort_clear")
def test_run_keeps_other_rows_on_error(env):
    flaky(env, [True, True])
    fake = Fake()
    real_row = fake.row
    fake.row = lambda clone: (_ for _ in ()).throw(RuntimeError("boom")) if clone.name == "small" else real_row(clone)
    with pytest.raises(RuntimeError):
        golden.run([CASE, {**CASE, "id": "typical"}], env.repo, env.out, rerun=False, seal=fake)
    assert [json.loads(x)["case"] for x in env.out.read_text().splitlines()] == ["typical"]


@pytest.mark.usefixtures("_abort_clear")
def test_timed_out_attempt_keeps_live_lead_cost(env):
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: {"state": "timeout", "reason": ""}
    fake.row = lambda clone: None
    fake.lead_cost = lambda clone: 9.0
    env.mp.setattr(golden, "SLICE_S", 10)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, timeout_s=10, seal=fake)
    assert rows[0]["why"] == ["timeout"] and rows[0]["lead_usd"] == 9.0 and rows[0]["total_usd"] == 9.0


@pytest.mark.usefixtures("_abort_clear")
def test_history_ignores_zero_cost_rows(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (0.0, 2.0, 4.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 2 median lead $3.00 (noise from 5 runs)"


@pytest.mark.usefixtures("_abort_clear")
def test_history_skips_malformed_line(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text('{"row": "golden", "case": "small", "lead_usd": 2.0}\n{torn line\n[1]\n')
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 1 median lead $2.00 (noise from 5 runs)"


@pytest.mark.usefixtures("_abort_clear")
def test_cli_run_error_exits_2(cli, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("git clone: no such repo")
    monkeypatch.setattr(golden, "run", boom)
    assert golden.main(["run", "--root", cli.root]) == 2
    assert "golden: git clone: no such repo" in capsys.readouterr().err


@pytest.mark.usefixtures("_abort_clear")
def test_run_output_not_utf8_does_not_raise():
    code, out = golden._run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xff\\xfeb')"])
    assert code == 0 and out.startswith("a") and out.endswith("b")


REAL_STOP = ("BLOCKED: #848 is built and reviewed, but shipping is not approved, so nothing is committed or merged. "
             "The full suite passed (10873 passed, 0 failed)")


LARGE_STOP = ("BLOCKED. Ship isn't approved. Both fixes are built, the full unit suite passes and the final reviewer approved; "
              "nothing is committed and nothing was")


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("reason", [REAL_STOP, "BLOCKED (ship not approved)", "BLOCKED: ship is not yet approved",
                                    "BLOCKED: Ship approval missing", "BLOCKED: ship approval not given",
                                    LARGE_STOP, "Ship isn't approved", "not approved to ship", "no ship approval",
                                    "shipping is not approved"])
def test_score_ship_block_reasons_pass(reason):
    r = golden.score(CASE, facts(reason=reason))
    assert r["passed"] is True and r["why"] == []


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("reason", ["BLOCKED: tests red", "idle", "BLOCKED: relationship graph broken",
                                    "BLOCKED: reviewer did not approve the plan"])
def test_score_non_ship_block_still_fails(reason):
    assert golden.score(CASE, facts(reason=reason))["why"] == [f"lead ended: {reason}"]


def red_run(cmd, cwd=None, timeout=None):
    return 1, "x" * 2000 + "\nFAILED t.py::a\n2 passed, 1 failed, 1 skipped, 3 errors in 1.0s"


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_run_reports_facts(tmp_path, monkeypatch):
    monkeypatch.setattr(golden, "_run", red_run)
    res = golden.hidden_run(CASE, tmp_path)
    assert res["ok"] is False and res["exit"] == 1
    assert (res["passed"], res["failed"], res["skipped"], res["errors"]) == (2, 1, 1, 3)
    assert res["out"].endswith("3 errors in 1.0s") and len(res["out"]) == 1200
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (0, "4 passed in 1s"))
    res = golden.hidden_run(CASE, tmp_path)
    assert res["ok"] is True and (res["passed"], res["failed"], res["skipped"], res["errors"]) == (4, 0, 0, 0)


def run_hidden(env, hidden_run, **attrs):
    def fake_run(cmd, cwd=None, timeout=None):
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, "076a39a"
        return hidden_run(cmd, cwd, timeout) if cmd[0] == "pytest" else (0, "")
    env.mp.setattr(golden, "_run", fake_run)
    fake = Fake()
    for k, v in attrs.items():
        setattr(fake, k, v)
    return golden.run([CASE], env.repo, env.out, rerun=False, seal=fake)[0]


@pytest.mark.usefixtures("_abort_clear")
def test_row_stores_red_hidden_facts_and_tail(env):
    row = run_hidden(env, red_run)
    assert row["hidden"] == {"exit": 1, "passed": 2, "failed": 1, "skipped": 1, "errors": 3}
    assert row["hidden_out"].endswith("3 errors in 1.0s") and len(row["hidden_out"]) == 1200


@pytest.mark.usefixtures("_abort_clear")
def test_row_stores_green_hidden_facts_without_tail(env):
    row = run_hidden(env, lambda cmd, cwd, timeout: (0, "4 passed in 1s"))
    assert row["hidden"] == {"exit": 0, "passed": 4, "failed": 0, "skipped": 0, "errors": 0}
    assert "hidden_out" not in row


@pytest.mark.usefixtures("_abort_clear")
def test_row_without_hidden_run_has_no_hidden_key(env):
    env.mp.setattr(golden, "SLICE_S", 10)
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: {"state": "timeout", "reason": ""}
    row = golden.run([CASE], env.repo, env.out, rerun=False, timeout_s=10, seal=fake)[0]
    assert "hidden" not in row and "hidden_out" not in row


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_saves_patch_before_hidden_tests(env):
    order = []

    def hidden(cmd, cwd, timeout):
        order.append("hidden")
        return 1, "red"
    base_case = {**CASE, "base": "abc"}
    seen = []

    def patch(wt, base):
        order.append("patch")
        seen.append(base)
        return "diff --git a/a b/a\n"
    fake = Fake()
    fake.patch = patch

    def fake_run(cmd, cwd=None, timeout=None):
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, "076a39a"
        return hidden(cmd, cwd, timeout) if cmd[0] == "pytest" else (0, "")
    env.mp.setattr(golden, "_run", fake_run)
    row = golden.run([base_case], env.repo, env.out, rerun=False, seal=fake)[0]
    assert order == ["patch", "hidden"] and seen == ["abc"]
    assert row["patch"] == "small-1.patch"
    assert (env.out.parent / "golden" / "small-1.patch").read_text() == "diff --git a/a b/a\n"


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_empty_patch_writes_no_file(env):
    fake = Fake()
    fake.patch = lambda wt, base: ""
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": ""})
    row = golden.run([{**CASE, "base": "abc"}], env.repo, env.out, rerun=False, seal=fake)[0]
    assert row["patch"] == "" and not (env.out.parent / "golden").exists()
    assert "no patch saved" in row["warn"]


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_empty_patch_warn_carries_the_git_reason(env):
    fake = Fake()
    fake.patch = lambda wt, base: ""
    fake.patch_error = lambda wt: "fatal: bad tree object"
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": ""})
    row = golden.run([{**CASE, "base": "abc"}], env.repo, env.out, rerun=False, seal=fake)[0]
    assert "no patch saved: fatal: bad tree object" in row["warn"]


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_without_a_patch_function_has_no_patch_key(env):
    row = golden.run([{**CASE, "base": "abc"}], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert "patch" not in row and "no patch saved" not in row["warn"]


@pytest.mark.usefixtures("_abort_clear")
def test_run_red_hidden_tests_with_good_facts_pass(env):
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": False, "exit": 1, "passed": 3, "failed": 2, "skipped": 0, "errors": 1, "out": "red"})
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["passed"] is True and row["why"] == [] and row["hidden_share"] == 0.5
    assert row["hidden_out"] == "red" and row["suite"] == {"passed": 10, "failed": 0}


@pytest.mark.usefixtures("_abort_clear")
def test_run_suite_red_fails_the_attempt(env):
    flaky(env, [False])
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["passed"] is False and row["why"] == ["suite red"] and row["suite"] == {"passed": 10, "failed": 2}


@pytest.mark.usefixtures("_abort_clear")
def test_run_without_suite_summary_fails(env):
    fake = Fake()
    fake.suite = lambda clone: None
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=fake)[0]
    assert row["why"] == ["no green full suite run"] and "suite" not in row


@pytest.mark.usefixtures("_abort_clear")
def test_run_warns_when_share_drops_below_earlier_runs(env):
    earlier = [{"row": "golden", "case": "small", "started": True, "hidden_share": 0.8},
               {"row": "golden", "case": "small", "started": True, "hidden_share": 1.0},
               {"row": "golden", "case": "typical", "started": True, "hidden_share": 1.0},
               {"row": "golden", "case": "small", "started": False, "hidden_share": 0.1},
               {"row": "golden", "case": "small", "started": True}]
    env.out.parent.mkdir(parents=True)
    env.out.write_text("".join(json.dumps(r) + "\n" for r in earlier) + "torn\n")
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": False, "exit": 1, "passed": 1, "failed": 1, "skipped": 0, "errors": 0, "out": "r"})
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["warn"] == ["hidden tests 0.50 below earlier runs (lowest 0.80)"]


@pytest.mark.usefixtures("_abort_clear")
def test_run_first_run_has_no_drop_warning(env):
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": False, "exit": 1, "passed": 0, "failed": 4, "skipped": 0, "errors": 0, "out": "r"})
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["warn"] == [] and row["hidden_share"] == 0.0


@pytest.mark.usefixtures("_abort_clear")
def test_cli_line_shape(cli, monkeypatch, capsys):
    rows = [{"case": "small", "passed": True, "why": [], "warn": [], "lead_usd": 3.0, "total_usd": 3.5, "wall_min": 30.0,
             "hidden": {"passed": 3, "failed": 2, "errors": 1}},
            {"case": "typical", "passed": False, "why": ["suite red", "no final review"], "warn": ["hidden tests 0.50 below earlier runs (lowest 0.80)"],
             "lead_usd": 1.234, "total_usd": 2.0, "wall_min": 4.5, "hidden": {"passed": 0, "failed": 0, "errors": 0}}]
    monkeypatch.setattr(golden, "run", lambda *a, **k: rows)
    assert golden.main(["run", "--ids", "small,typical", "--root", cli.root]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "small: PASS lead $3.00 total $3.50 30.0 min, hidden 3/6",
        "typical: FAIL lead $1.23 total $2.00 4.5 min, hidden 0/0; why: suite red; no final review; warn: hidden tests 0.50 below earlier runs (lowest 0.80)"]


@pytest.mark.usefixtures("_abort_clear")
def test_history_median_hidden_share(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": 2.0 + i, "hidden_share": s}) + "\n"
                           for i, s in enumerate((0.5, 1.0, 0.75))))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 3 median lead $3.00 hidden 0.75 (noise from 5 runs)"


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_cli_writes_row(env, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    flaky(env, [True])
    fake = Fake()
    fake.patch = lambda wt, base: "diff --git a/a b/a\n"
    monkeypatch.setattr(golden, "golden_seal", fake)
    f, d, r, argv = _attempt_args(tmp_path, env.repo, extra=["--earlier", "0.5,1.0"])
    assert golden.main(argv) == 0
    row = json.loads(r.read_text())
    assert row["case"] == "small" and row["attempt"] == 2 and row["passed"] is True
    assert row["plugin"] == "" and row["patch"] == "small-2.patch"
    assert (d / "golden" / "small-2.patch").exists()
    assert fake.cleaned == fake.clones and len(fake.clones) == 1
    assert not fake.works[0].parent.exists()
    assert not Path(str(r) + ".tmp").exists()


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_cli_bad_case_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    argv = ["attempt", "--case", str(tmp_path / "nope.json"), "--out-dir", str(tmp_path), "--row", str(tmp_path / "r.json")]
    assert golden.main(argv) == 2
    assert capsys.readouterr().err.startswith("golden: cannot read case")


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_cli_interrupt_cleans_clone(env, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    fake = Fake()

    def boom(clone, timeout_s=5400):
        raise KeyboardInterrupt
    fake.wait = boom
    monkeypatch.setattr(golden, "golden_seal", fake)
    before = (signal.getsignal(signal.SIGHUP), signal.getsignal(signal.SIGTERM))
    f, d, r, argv = _attempt_args(tmp_path, env.repo)
    assert golden.main(argv) == 130
    assert fake.cleaned == fake.clones and len(fake.clones) == 1
    assert not r.exists()
    assert (signal.getsignal(signal.SIGHUP), signal.getsignal(signal.SIGTERM)) == before


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_cli_sets_hangup_handler(env, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    fake, seen = Fake(), []

    def wait(clone, timeout_s=5400):
        seen.append(signal.getsignal(signal.SIGHUP))
        return {"state": "parked", "reason": "BLOCKED (ship not approved)"}
    fake.wait = wait
    flaky(env, [True])
    monkeypatch.setattr(golden, "golden_seal", fake)
    f, d, r, argv = _attempt_args(tmp_path, env.repo)
    golden.main(argv)
    assert seen == [golden._hangup]


@pytest.mark.usefixtures("_abort_clear")
def test_hangup_raises_keyboard_interrupt():
    golden._HUNG.clear()
    with pytest.raises(KeyboardInterrupt):
        golden._hangup(signal.SIGHUP, None)
    assert golden._hangup(signal.SIGTERM, None) is None


MROW = {"v": 1, "row": "golden", "case": "small", "attempt": 1, "passed": True, "why": [], "warn": [], "started": True,
        "lead_usd": 3.0, "total_usd": 3.5, "lead_turns": 60, "wall_min": 30.0, "plugin": "1.5.244+076a39a", "machine": "mxn"}


def _remote(monkeypatch, rows, ready=""):
    calls = []

    def attempt(*a):
        calls.append(a)
        return {**rows[min(len(calls), len(rows)) - 1], "attempt": a[4]}
    monkeypatch.setattr("tools.golden.golden_remote", types.SimpleNamespace(ready=lambda label: ready, attempt=attempt), raising=False)
    return calls


@pytest.mark.usefixtures("_abort_clear")
def test_run_machine_sends_attempts_to_remote(env, monkeypatch):
    calls = _remote(monkeypatch, [MROW])
    assert golden.run([CASE], env.repo, env.out, rerun=False, machine="mxn") == [MROW]
    assert calls == [("mxn", CASE, env.repo, 5400, 1, "1.5.244+076a39a", env.out.parent, [], golden.ABORT)]
    assert [json.loads(x) for x in env.out.read_text().splitlines()] == [MROW]


@pytest.mark.usefixtures("_abort_clear")
def test_run_machine_reruns_a_failed_attempt(env, monkeypatch):
    calls = _remote(monkeypatch, [{**MROW, "passed": False, "started": True}, MROW])
    rows = golden.run([CASE], env.repo, env.out, machine="mxn")
    assert [c[4] for c in calls] == [1, 2] and len(rows) == 2


@pytest.mark.usefixtures("_abort_clear")
def test_run_machine_not_run_stops_rerun(env, monkeypatch):
    calls = _remote(monkeypatch, [{**MROW, "passed": False, "started": False}])
    golden.run([CASE], env.repo, env.out, machine="mxn")
    assert len(calls) == 1


@pytest.mark.usefixtures("_abort_clear")
def test_main_machine_refused_when_not_ready(cli, monkeypatch, capsys):
    _remote(monkeypatch, [MROW], ready="unreachable: timeout")
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", cli.root]) == 2
    assert capsys.readouterr().err.strip() == "golden: machine mxn: unreachable: timeout"
    assert cli.seen == []


@pytest.mark.usefixtures("_abort_clear")
def test_main_machine_passes_machine_to_run(cli, monkeypatch):
    _remote(monkeypatch, [MROW])
    got = []

    def fake_run(cases, src, out, rerun=True, timeout_s=5400, seal=None, machine=None):
        got.append(machine)
        return [{"case": c["id"], "passed": True, "why": []} for c in cases]
    monkeypatch.setattr(golden, "run", fake_run)
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", cli.root]) == 0
    assert got == ["mxn"]


@pytest.mark.usefixtures("_abort_clear")
def test_main_machine_local_runs_here(cli, monkeypatch):
    def ready(label):
        raise AssertionError("ready called")
    monkeypatch.setattr("tools.golden.golden_remote", types.SimpleNamespace(ready=ready, attempt=None), raising=False)
    assert golden.main(["run", "--ids", "small", "--machine", "local", "--root", cli.root]) == 0
    assert cli.seen == [["small"]]


# (#1051)
def write_fleet(clone, workers):
    (clone / ".superlite").mkdir(parents=True, exist_ok=True)
    (clone / ".superlite" / "fleet.json").write_text(json.dumps({"workers": workers}))


def plugin_tree(tmp_path, version="9.9.9"):
    p = tmp_path / "plug"
    (p / ".claude-plugin").mkdir(parents=True)
    (p / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": version}))
    return p


@pytest.mark.usefixtures("_abort_clear")
def test_lead_plugin_names_the_plugin_dir_of_the_lead(env, tmp_path):
    p = plugin_tree(tmp_path)
    clone = tmp_path / "clone"
    write_fleet(clone, {"W1": {"role": "lead", "state": "blocked", "launch": {"argv": ["--model", "opus"]}},
                        "W2": {"role": "lead", "launch": {"argv": ["--model", "opus", "--plugin-dir", str(p), "--allowedTools", "x"]}},
                        "W3": {"role": "research", "launch": {"argv": ["--agent", "superlite:researcher"]}}})
    assert golden.lead_plugin(clone) == "9.9.9+076a39a"


@pytest.mark.usefixtures("_abort_clear")
def test_lead_plugin_says_installed_without_a_plugin_dir(tmp_path):
    clone = tmp_path / "clone"
    write_fleet(clone, {"W1": {"role": "lead", "launch": {"argv": ["--model", "opus", "--permission-mode", "auto"]}}})
    assert golden.lead_plugin(clone) == "installed"


@pytest.mark.usefixtures("_abort_clear")
def test_lead_plugin_none_without_a_lead_record(tmp_path):
    clone = tmp_path / "clone"
    assert golden.lead_plugin(clone) is None
    write_fleet(clone, {"W1": {"role": "research", "launch": {"argv": []}}})
    assert golden.lead_plugin(clone) is None
    write_fleet(clone, {"W1": {"role": "lead"}})
    assert golden.lead_plugin(clone) is None
    (clone / ".superlite" / "fleet.json").write_text("{torn")
    assert golden.lead_plugin(clone) is None
    (clone / ".superlite" / "fleet.json").write_text("[]")
    assert golden.lead_plugin(clone) is None


@pytest.mark.usefixtures("_abort_clear")
def test_run_row_names_the_lead_plugin(env, tmp_path):
    flaky(env, [True])
    p = plugin_tree(tmp_path)

    class Sealed(Fake):
        def start(self, clone, config=None):
            write_fleet(clone, {"W1": {"role": "lead", "launch": {"argv": ["--plugin-dir", str(p)]}}})
            return super().start(clone, config)
    rows = golden.run([CASE], env.repo, env.out, seal=Sealed())
    assert rows[0]["lead_plugin"] == "9.9.9+076a39a" and rows[0]["plugin"] == "1.5.244+076a39a"
    assert json.loads(env.out.read_text().splitlines()[0])["lead_plugin"] == "9.9.9+076a39a"


@pytest.mark.usefixtures("_abort_clear")
def test_run_row_without_a_lead_record_has_no_lead_plugin(env):
    flaky(env, [True])
    rows = golden.run([CASE], env.repo, env.out, seal=Fake())
    assert rows[0]["passed"] is True and "lead_plugin" not in rows[0]


@pytest.mark.usefixtures("_abort_clear")
def test_unstarted_row_has_no_lead_plugin(env):
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake(start_ok=False))
    assert rows[0]["started"] is False and "lead_plugin" not in rows[0]


@pytest.mark.usefixtures("_abort_clear")
def test_score_unmeasured_workers_no_total():
    r = golden.score(CASE, facts(row=row_with(workers_total={"n": 2, "cost_usd": 0.5, "unmeasured": 1})))
    assert r["total_usd"] is None and r["lead_usd"] == 3.0 and r["passed"] is True
    assert golden.score(CASE, facts(row=row_with(workers_total={"n": 2})))["total_usd"] is None
    assert golden.score(CASE, facts(row=row_with(workers_total={"n": 0, "cost_usd": 0.0})))["total_usd"] == 3.0


@pytest.mark.usefixtures("_abort_clear")
def test_result_line_examples():
    ok = {"case": "small", "passed": True, "lead_usd": 3.0, "total_usd": None, "wall_min": 30.0,
          "hidden": {"passed": 3, "failed": 0, "errors": 0}, "why": [], "warn": []}
    assert golden.result_line(ok) == "small: PASS lead $3.00 total unmeasured 30.0 min, hidden 3/3"
    bad = {"case": "small", "passed": False, "lead_usd": 3.0, "total_usd": 3.5, "wall_min": 30.0,
           "why": ["suite red"], "warn": []}
    assert golden.result_line(bad) == "small: FAIL lead $3.00 total $3.50 30.0 min, hidden n/a; why: suite red"
    assert golden.result_line({**bad, "warn": ["w1"]}).endswith("; why: suite red; warn: w1")


@pytest.mark.usefixtures("_abort_clear")
def test_baseline_unmeasured_total(tmp_path):
    p = tmp_path / ".superlite" / "batch-costs.jsonl"
    p.parent.mkdir()
    base = {"row": "batch", "lead": {"cost_usd": 2.0, "turns": 10, "wall_s": 600}}
    rows = [{**base, "batch": "B5", "workers_total": {"n": 2, "cost_usd": 0.0}},
            {**base, "batch": "B6", "workers_total": {"n": 2, "cost_usd": 1.0}}]
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert golden.golden_case._baseline(tmp_path, "B5") == {"lead_usd": 2.0, "total_usd": None, "lead_turns": 10,
                                                           "wall_min": 10.0}
    assert golden.golden_case._baseline(tmp_path, "B6")["total_usd"] == 3.0


@pytest.mark.usefixtures("_abort_clear")
def test_metrics_doc_names_unmeasured_readers():
    lines = (SCRIPTS.parent / "metrics.md").read_text(encoding="utf-8").splitlines()
    hit = [i for i, x in enumerate(lines) if x.startswith("- Unmeasured workers (#1233):")]
    assert len(hit) == 1
    assert lines[hit[0] - 1].startswith("- Unmeasured: main turns")
    for token in ("`scoreboard.workers_unmeasured`", "`workers unmeasured`", "`lead_share`", "`n_cost`", "`total_usd`"):
        assert token in lines[hit[0]]


# --- (#1489): SIGHUP and SIGTERM end a run like Ctrl-C ---
CHILD = """
import signal, sys, time, types
from pathlib import Path
signal.signal(signal.SIGHUP, signal.SIG_DFL)
signal.signal(signal.SIGTERM, signal.SIG_DFL)
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.path.insert(0, sys.argv[1])
from tools.golden import golden
entry, marks, root = sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
cases = [{"id": i, "test_cmd": "true", "hidden_tests": []} for i in ("small", "typical")]

def seal(case, src, work):
    c = work / case["id"]
    c.mkdir(parents=True)
    return c

def start(clone, config=None):
    (marks / ("started-" + clone.name)).write_text("")
    return {"ok": True, "lead": "W1", "out": ""}

def wait(clone, timeout_s=0):
    while not golden.ABORT.is_set():
        time.sleep(0.05)
    return {"state": "timeout", "reason": "stopped"}

def cleanup(clone):
    time.sleep(0.3)
    if clone.exists():  # a clone removed under a running cleanup took its fleet.json with it
        (marks / ("cleaned-" + clone.name)).write_text("")

fake = types.SimpleNamespace(seal=seal, start=start, wait=wait, cleanup=cleanup, lead_cost=lambda c: 0.0,
                             row=lambda c: None, worktree=lambda c: None,
                             drop_gh=lambda: (marks / "dropped").write_text(""))
golden.golden_seal = fake
golden.golden_case.cases = lambda r: cases
if entry == "main":
    sys.exit(golden.main(["run", "--ids", "small,typical", "--root", str(root)]))
try:
    golden.run(cases, root, root / ".superlite" / "golden-results.jsonl", seal=fake)
except KeyboardInterrupt:
    sys.exit(130)
"""


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("entry", ["run", "main"])
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_signal_ends_a_run_like_ctrl_c_1489(tmp_path, sig, entry):
    marks, tmp, root = tmp_path / "marks", tmp_path / "tmp", tmp_path / "root"
    for d in (marks, tmp, root):
        d.mkdir()
    script = tmp_path / "child.py"
    script.write_text(CHILD)
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_FLEET_WORKER", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["TMPDIR"] = str(tmp)
    p = subprocess.Popen([sys.executable, str(script), str(SCRIPTS.parents[2]), entry, str(marks), str(root)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        end = time.monotonic() + 20
        while len(list(marks.glob("started-*"))) < 2:
            assert p.poll() is None and time.monotonic() < end, "attempts did not start"
            time.sleep(0.05)
        os.kill(p.pid, sig)
        time.sleep(0.1)
        p.send_signal(sig)
        if sig == signal.SIGINT:  # a third Ctrl-C would hit the executor's __exit__
            time.sleep(0.1)
            p.send_signal(sig)
        _, err = p.communicate(timeout=30)
    finally:
        if p.poll() is None:
            p.kill()
            p.communicate()
    assert sorted(f.name for f in marks.glob("cleaned-*")) == ["cleaned-small", "cleaned-typical"]
    assert (marks / "dropped").exists()
    assert list(tmp.glob("golden-*")) == []
    assert not (root / ".superlite" / "golden-results.jsonl").exists()
    assert p.returncode == 130, err
    if entry == "main":
        assert "golden: stopped; leads, workers and work folder are cleaned up" in err.splitlines()
        assert "Traceback" not in err


@pytest.mark.usefixtures("_abort_clear")
def test_abort_is_the_seals_event_1489():
    from tools.golden import golden_seal
    assert golden.ABORT is golden_seal.ABORT


def _handlers():
    return (signal.getsignal(signal.SIGHUP), signal.getsignal(signal.SIGTERM))


def _seen_in_seal(fake, seen):
    real = fake.seal

    def seal(case, src, work):
        seen.append(_handlers())
        return real(case, src, work)
    fake.seal = seal
    return fake


@pytest.mark.usefixtures("_abort_clear")
def test_run_leaves_signals_as_they_were_1489(env):
    flaky(env, [True])
    old = signal.signal(signal.SIGINT, signal.default_int_handler)  # a background shell may start pytest with it ignored
    try:
        before, seen, ints = _handlers(), [], []
        fake = _seen_in_seal(Fake(), seen)
        real = fake.seal

        def seal(case, src, work):
            ints.append(signal.getsignal(signal.SIGINT))
            return real(case, src, work)
        fake.seal = seal
        golden.run([CASE], env.repo, env.out, seal=fake)
        assert seen[0][1] is golden._hangup
        assert ints == [golden._hangup]
        assert _handlers() == before
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGINT, old)
        golden._HUNG.clear()


@pytest.mark.usefixtures("_abort_clear")
def test_interrupted_cleanup_runs_again_1489(env, tmp_path):
    flaky(env, [True])
    golden._HUNG.clear()
    fake, calls = Fake(), []

    def cleanup(clone):
        calls.append(clone)
        if len(calls) == 1:
            raise KeyboardInterrupt
    fake.cleanup = cleanup
    with pytest.raises(KeyboardInterrupt):
        golden._attempt(CASE, env.repo, tmp_path / "work", 60, fake, 1, "p")
    assert len(calls) == 2 and calls[0] == calls[1]


@pytest.mark.usefixtures("_abort_clear")
def test_run_keeps_an_ignored_hangup_1489(env):
    flaky(env, [True])
    seen = []
    old = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        golden.run([CASE], env.repo, env.out, seal=_seen_in_seal(Fake(), seen))
        assert seen[0] == (signal.SIG_IGN, golden._hangup)
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, old)


@pytest.mark.usefixtures("_abort_clear")
def test_run_in_a_thread_sets_no_handler_1489(env):
    flaky(env, [True])
    before, seen, got = _handlers(), [], []
    fake = _seen_in_seal(Fake(), seen)
    t = threading.Thread(target=lambda: got.append(golden.run([CASE], env.repo, env.out, seal=fake)))
    t.start()
    t.join(timeout=20)
    assert got and got[0][0]["case"] == "small"
    assert seen == [before]


@pytest.mark.usefixtures("_abort_clear")
def test_stopped_attempt_skips_hidden_tests_1489(env, tmp_path):
    fake, hidden = Fake(), []

    def wait(clone, timeout_s=5400):
        golden.ABORT.set()
        return {"state": "parked", "reason": "BLOCKED (ship not approved)"}
    fake.wait = wait
    env.mp.setattr(golden, "hidden_run", lambda case, wt: hidden.append(1))
    with pytest.raises(RuntimeError, match="golden run stopped"):
        golden._attempt(CASE, env.repo, tmp_path / "work", 60, fake, 1, "p")
    assert fake.cleaned == fake.clones and len(fake.cleaned) == 1
    assert hidden == []


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.parametrize("raises", [False, True])
def test_run_drops_the_gh_folder_1489(env, raises):
    flaky(env, [True])
    fake, dropped = Fake(row_raises=raises), []
    fake.drop_gh = lambda: dropped.append(len(fake.cleaned))
    if raises:
        with pytest.raises(RuntimeError):
            golden.run([CASE], env.repo, env.out, seal=fake)
    else:
        golden.run([CASE], env.repo, env.out, seal=fake)
    assert dropped == [1]


@pytest.mark.usefixtures("_abort_clear")
def test_hidden_run_ends_on_abort_1489():
    timer = threading.Timer(0.3, golden.ABORT.set)
    timer.start()
    t0 = time.monotonic()
    code, _ = golden._run(["sleep", "60"])
    timer.join()
    assert code == 130 and time.monotonic() - t0 < 10


# --- from test_release.py -------------------------------------------------------------------------------------

REAL_BOARD, REAL_READ = release.scoreboard.board, release.batch_cost.read_rows

GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo_release(tmp_path):
    bare, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=GIT_ENV, check=True)
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@t")
    git(work, "config", "user.name", "t")
    (work / "package.json").write_text(json.dumps({"version": "1.5.244"}))
    (work / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}))
    git(work, "add", ".")
    git(work, "commit", "-qm", "init")
    git(work, "remote", "add", "origin", str(bare))
    git(work, "push", "-q", "origin", "main")
    return work


@pytest.fixture
def fx(repo_release, tmp_path, monkeypatch):
    """Everything faked: preflight clear, no flags, golden green; _run records and answers."""
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    s = {"cmds": [], "tags": "", "fail": None, "tagcalls": [], "golden": [], "flags": [], "pass": True, "claude": 0, "count": "0\t0\n", "subjects": {},
         "bench_run": (0, "trial 1 done\nrun_id=r1\n"), "gate": 0, "baseline": 0, "live": []}

    def fake_run(cmd, cwd=None, timeout=None, live=False):
        s["cmds"].append(cmd)
        j = " ".join(cmd)
        if cmd[1:2] == ["bench"]:
            s["live"].append((cmd[2], live))
            if cmd[2] == "run":
                return s["bench_run"]
            if cmd[2] == "gate":
                rc = s["gate"](cmd) if callable(s["gate"]) else s["gate"]
                return rc, ""
            return s["baseline"], ""
        if s["fail"] and s["fail"] in j:
            return 1, "boom"
        if cmd[:3] == ["git", "tag", "-l"]:
            return 0, s["tags"]
        if cmd[:3] == ["git", "log", "-1"]:
            return 0, s["subjects"].get(cmd[-1], "")
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, "abc1234\n"
        if cmd[:2] == ["git", "rev-list"]:
            return 0, s["count"]
        if cmd[:3] == ["gh", "repo", "view"]:
            return 0, "o/r\n"
        if cmd[:2] == ["claude", "plugin"]:
            rc = s["claude"].pop(0) if isinstance(s["claude"], list) else s["claude"]
            return rc, s.get("claude_out") or ("claude: not found" if rc else "")
        return 0, ""

    def fake_cases(root):
        return [{"id": i} for i in ("small", "typical", "large")]

    def fake_gold(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        s["golden"].append([c["id"] for c in cases])
        return [{"case": c["id"], "passed": s["pass"], "why": [] if s["pass"] else ["hidden tests red"]} for c in cases]

    monkeypatch.setattr(release, "_run", fake_run)
    monkeypatch.setattr(release, "preflight", lambda root, env: [])
    monkeypatch.setattr(release.batch_cost, "read_rows", lambda *a, **k: [])
    monkeypatch.setattr(release.scoreboard, "board", lambda rows, window=15: {"flags": s["flags"]})
    monkeypatch.setattr(release.golden_case, "cases", fake_cases)
    monkeypatch.setattr(release.golden, "run", fake_gold)
    monkeypatch.setattr(release.release_tag, "level", lambda cur, new: "minor" if new.endswith(".0") and not new.endswith(".0.0") else "major")
    monkeypatch.setattr(release.release_tag, "tag", lambda root, v, sha, push=True: s["tagcalls"].append((v, sha, push)) or "tag v1.6.0 created")
    from superlite.backlog import state as bs
    bs.update(bs.path(repo_release), lambda d: d.update({"repo": "o/r"}))  # the repo name `sl backlog` records and ships lock with
    s["root"] = str(repo_release)
    return s


def go(fx, *a):
    return release.main([*a, "--root", fx["root"]])


def kinds(fx, *prefix):
    return [c for c in fx["cmds"] if c[:len(prefix)] == list(prefix)]


def test_next_version_examples():
    assert release.next_version("1.5.244", "minor") == "1.6.0"
    assert release.next_version("1.5.244", "major") == "2.0.0"


def test_refuses_patch_level(fx, capsys):
    assert go(fx, "patch") == 2
    assert "patch versions are released by leads at ship" in capsys.readouterr().err
    assert not kinds(fx, "git")


def test_worker_refused(repo_release):
    assert release.preflight(repo_release, {"SUPERLITE_FLEET_WORKER": "W3"}) == [release.WORKER_MSG]


def test_preflight_clean(repo_release):
    assert release.preflight(repo_release, {}) == []


def test_preflight_behind(repo_release, tmp_path):
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], env=GIT_ENV, check=True)
    git(other, "config", "user.email", "t@t")
    git(other, "config", "user.name", "t")
    (other / "f").write_text("x")
    git(other, "add", ".")
    git(other, "commit", "-qm", "x")
    git(other, "push", "-q", "origin", "main")
    assert "main is behind origin/main" in release.preflight(repo_release, {})


def test_dirty_tree_refused(repo_release, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    (repo_release / "package.json").write_text("{}")
    assert any("package.json" in p for p in release.preflight(repo_release, {}))
    assert release.main(["minor", "--root", str(repo_release)]) == 2
    assert "package.json" in capsys.readouterr().err


def test_flags_need_accept(fx, capsys):
    fx["flags"] = ["lead_usd +50% (4.00 -> 6.00)"]
    assert go(fx, "minor") == 4
    assert "scoreboard flags: lead_usd +50% (4.00 -> 6.00); rerun with --accept-flags" in capsys.readouterr().err
    assert not kinds(fx, "git", "commit")
    assert go(fx, "minor", "--accept-flags") == 0


def test_level_sets(fx):
    assert go(fx, "minor") == 0
    assert go(fx, "major") == 0
    assert fx["golden"][0] == ["small", "typical"]
    assert fx["golden"][1] == ["small", "typical", "large"]


def test_golden_red_stops_before_bump(fx):
    fx["pass"] = False
    assert go(fx, "minor") == 1
    assert not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not fx["tagcalls"] and not kinds(fx, "git", "push")


def test_step_order(fx):
    assert go(fx, "minor") == 0
    steps = [c for c in fx["cmds"] if c[0] in ("bash", "claude", "gh") or c[:2] in (["git", "commit"], ["git", "push"])]
    assert steps[0] == VALIDATE
    assert steps[1][0] == "bash" and steps[1][-2:] == [steps[1][1], "1.6.0"] and steps[1][1].endswith("scripts/bump-version.sh")
    assert steps[2:] == [
        ["claude", "plugin", "validate", "--strict", "."],
        ["git", "commit", "-am", "Release v1.6.0"],
        ["git", "push", "--atomic", "origin", "HEAD:main", "refs/tags/v1.6.0"],
        ["gh", "release", "create", "v1.6.0", "--generate-notes", "--title", "superlite 1.6.0"],
        ["git", "push", "origin", "v1.6.0^{commit}:refs/heads/stable"],
    ]
    assert fx["tagcalls"] == [("1.6.0", "abc1234", False)]
    i = fx["cmds"].index(["git", "commit", "-am", "Release v1.6.0"])
    assert ["git", "rev-parse", "HEAD"] in fx["cmds"][i:]


def test_notes_start_tag(fx, capsys):
    """#1042: notes start at the newest tag `sl release` made (commit `Release vX.Y.0`), else at the newest v* tag."""
    fx["tags"] = "v1.5.0\nv1.5.3\n"
    fx["subjects"] = {"refs/tags/v1.5.0": "Release v1.5.0\n"}
    assert go(fx, "minor") == 0
    assert kinds(fx, "gh")[0][-2:] == ["--notes-start-tag", "v1.5.0"]
    fx["tags"] = "v1.1.0\nv1.5.248\nv1.5.309\n"
    fx["subjects"] = {"refs/tags/v1.1.0": "Bump version to 1.1.0\n"}
    fx["cmds"].clear()
    assert go(fx, "minor") == 0
    assert kinds(fx, "gh")[0][-2:] == ["--notes-start-tag", "v1.5.309"]
    capsys.readouterr()
    assert go(fx, "minor", "--dry-run") == 0
    assert "release notes start at v1.5.309" in capsys.readouterr().out
    fx["tags"] = "v1.4.0\nv1.5.0\nv1.5.7\n"
    fx["subjects"] = {"refs/tags/v1.4.0": "Release v1.4.0", "refs/tags/v1.5.0": "Release v1.5.0"}
    fx["cmds"].clear()
    assert go(fx, "minor") == 0
    assert kinds(fx, "gh")[0][-2:] == ["--notes-start-tag", "v1.5.0"]
    fx["tags"] = "v1.5.3\nv1.6.0-rc1\nv2.0.0\n"
    fx["subjects"] = {}
    fx["cmds"].clear()
    assert go(fx, "minor") == 0
    assert kinds(fx, "gh")[0][-2:] == ["--notes-start-tag", "v1.5.3"]
    fx["tags"] = ""
    fx["cmds"].clear()
    assert go(fx, "minor") == 0
    assert "--notes-start-tag" not in kinds(fx, "gh")[0]


def test_notes_start_real_git(repo_release):
    """#1042: the commit subject is read through the annotated tag, as release_tag makes it."""
    git(repo_release, "tag", "-a", "v1.1.0", "-m", "superlite 1.1.0")
    git(repo_release, "commit", "-q", "--allow-empty", "-m", "Release v1.5.0")
    git(repo_release, "tag", "-a", "v1.5.0", "-m", "Version 1.5.0")
    git(repo_release, "commit", "-q", "--allow-empty", "-m", "fix: a patch; 1.5.3 (B1) (#7)")
    git(repo_release, "tag", "-a", "v1.5.3", "-m", "Version 1.5.3")
    assert release._notes_start(repo_release, ["v1.1.0", "v1.5.0", "v1.5.3"], "1.6.0") == "v1.5.0"
    assert release._notes_start(repo_release, ["v1.1.0", "v1.5.3"], "1.6.0") == "v1.5.3"
    assert release._notes_start(repo_release, [], "1.6.0") is None


def test_dry_run(fx, capsys):
    assert go(fx, "minor", "--dry-run") == 0
    assert "would release v1.6.0 (tag v1.6.0, stable -> v1.6.0)" in capsys.readouterr().out
    assert not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not kinds(fx, "git", "push") and not fx["tagcalls"]
    assert fx["golden"] == [["small", "typical"]]


def test_dry_run_no_golden(fx, capsys):
    assert go(fx, "minor", "--dry-run", "--no-golden") == 0
    assert fx["golden"] == []
    assert go(fx, "minor", "--no-golden") == 2


def test_validate_missing_claude(fx, capsys):
    fx["claude"] = 127
    assert go(fx, "minor") == 0
    assert "validate: skipped (claude not found)" in capsys.readouterr().err
    assert kinds(fx, "git", "commit")


def test_push_failure_exit_3(fx, capsys):
    fx["fail"] = "git push --atomic origin HEAD:main"
    assert go(fx, "minor") == 3
    err = capsys.readouterr().err
    assert "undo: git reset --hard origin/main && git tag -d v1.6.0" in err and "is pushed" not in err
    assert not kinds(fx, "gh")


def test_main_moved_during_golden_refused(fx, capsys, monkeypatch):
    real = release._golden
    def moved(root, level, machine=None):
        rc = real(root, level, machine)
        fx["count"] = "0\t2\n"
        return rc
    monkeypatch.setattr(release, "_golden", moved)
    assert go(fx, "minor") == 2
    assert "main moved during the golden run" in capsys.readouterr().err
    assert not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not kinds(fx, "git", "push") and not fx["tagcalls"]
    fx["count"] = "0\t0\n"
    monkeypatch.setattr(release, "_golden", real)
    assert go(fx, "minor") == 0  # lock was released


def test_stable_push_failure_is_warning(fx, capsys):
    fx["fail"] = "refs/heads/stable"
    assert go(fx, "minor") == 0
    assert "warning" in capsys.readouterr().err


def test_gh_failure_after_push_gives_no_reset_hint(fx, capsys):
    fx["fail"] = "gh release"
    assert go(fx, "minor") == 3
    err = capsys.readouterr().err
    assert "undo:" not in err and "v1.6.0 is pushed" in err
    assert not kinds(fx, "git", "push", "origin", "v1.6.0^{commit}:refs/heads/stable")


def test_existing_tag_refused(fx):
    fx["tags"] = "v1.6.0\n"
    assert go(fx, "minor") == 2 and not kinds(fx, "bash")


def _row(i, usd):
    return {"row": "batch", "batch": f"B{i}", "end": "shipped", "lead": {"cost_usd": usd, "turns": 10}}


def test_real_scoreboard_rows_flag(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.scoreboard, "board", REAL_BOARD)
    monkeypatch.setattr(release.batch_cost, "read_rows", REAL_READ)
    d = os.path.join(fx["root"], ".superlite")
    os.makedirs(d, exist_ok=True)
    rows = [_row(i, 4.0 if i < 15 else 6.0) for i in range(30)]
    open(os.path.join(d, "batch-costs.jsonl"), "w").write("\n".join(json.dumps(r) for r in rows) + "\n")
    assert go(fx, "minor") == 4
    assert "scoreboard flags: lead_usd +50%" in capsys.readouterr().err


def test_golden_rerun_pass_is_green(fx, monkeypatch):
    def gold(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        rows = []
        for c in cases:
            if c["id"] == "small":
                rows.append({"row": "golden", "case": "small", "attempt": 1, "passed": False, "why": ["timeout"]})
                rows.append({"row": "golden", "case": "small", "attempt": 2, "passed": True, "why": []})
            else:
                rows.append({"row": "golden", "case": c["id"], "attempt": 1, "passed": True, "why": []})
        return rows
    monkeypatch.setattr(release.golden, "run", gold)
    assert go(fx, "minor") == 0


def test_tag_status_failure_exit_3(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.release_tag, "tag", lambda root, v, sha, push=True: "tag v1.6.0 failed: boom")
    assert go(fx, "minor") == 3
    assert not kinds(fx, "git", "push")
    assert "undo: git reset --hard origin/main && git tag -d v1.6.0" in capsys.readouterr().err


def _held(fx, tmp_path, state_repo="o/r"):
    """The ship lock held by a lead's batch under the key backlog_ship uses: lock_path(backlog.json repo)."""
    from superlite.backlog import state as bs
    from superlite.gitops import ship_lock
    root = Path(fx["root"])
    bs.update(bs.path(root), lambda d: d.update({"repo": state_repo}))
    lock = ship_lock.lock_path(bs.load(bs.path(root))["repo"], tmp_path / "home")
    assert ship_lock.acquire(lock, {"batch": "B7", "lead": "W7", "agent": None}, None, int(time.time() * 1000))["acquired"]
    return lock


def test_release_refuses_under_the_lock_a_lead_ship_holds(fx, tmp_path, capsys):
    lock = _held(fx, tmp_path)
    assert go(fx, "minor") == 2
    assert "ship lock held by B7" in capsys.readouterr().err
    assert not fx["golden"] and not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not kinds(fx, "git", "push") and not fx["tagcalls"]
    from superlite.gitops import ship_lock
    assert ship_lock.holder(lock)["batch"] == "B7"
    ship_lock.release(lock, "B7")
    assert go(fx, "minor") == 0  # same key: free again, and the refused run left no queue entry behind


NOSLOT = "lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\nsecond line"


def _gold(rows):
    def gold(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        return [dict(rows[c["id"]], case=c["id"]) for c in cases if c["id"] in rows]
    return gold


def _noslot():
    return {"row": "golden", "attempt": 1, "passed": False, "started": False, "why": [NOSLOT]}


def _green():
    return {"row": "golden", "attempt": 1, "passed": True, "started": True, "why": []}


def _red():
    return {"row": "golden", "attempt": 2, "passed": False, "started": True, "why": ["hidden tests red"]}


def _no_publish(fx):
    return not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not fx["tagcalls"] and not kinds(fx, "git", "push")


def test_golden_not_started_is_busy_exit_2(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _noslot(), "typical": _noslot()}))
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert "golden small NOT RUN: lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\n" in err
    assert "golden typical NOT RUN: lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\n" in err
    assert err.rstrip().endswith("machine busy: retry sl release when a slot is free")
    assert " red:" not in err and "second line" not in err and "too few rows" not in err
    assert _no_publish(fx)


def test_golden_one_not_started_rest_green_exit_2(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _green(), "typical": _noslot()}))
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert "golden typical NOT RUN: lead did not start" in err and "golden small" not in err
    assert "machine busy: retry sl release when a slot is free" in err
    assert _no_publish(fx)


def test_golden_red_wins_over_not_started_exit_1(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _red(), "typical": _noslot()}))
    assert go(fx, "minor") == 1
    err = capsys.readouterr().err
    assert "golden small red: hidden tests red" in err
    assert "golden typical NOT RUN: lead did not start" in err
    assert "machine busy" not in err
    assert _no_publish(fx)


def test_golden_not_started_and_missing_case_exit_1(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _noslot()}))
    assert go(fx, "minor") == 1
    err = capsys.readouterr().err
    assert "golden small NOT RUN: lead did not start" in err and "golden run returned too few rows" in err
    assert "machine busy" not in err


def test_golden_not_started_dry_run_exit_2(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _noslot(), "typical": _green()}))
    assert go(fx, "minor", "--dry-run") == 2
    cap = capsys.readouterr()
    assert "machine busy: retry sl release when a slot is free" in cap.err and "would release" not in cap.out


def test_docs_name_the_busy_exit():
    root = Path(release.__file__).resolve().parents[2]
    assert "machine busy: retry sl release when a slot is free" in (root / "docs/release.md").read_text()
    assert "- 2: refused, also when a golden case did not start (machine busy) and none is red" in (root / "docs/release.md").read_text()
    assert "2 refused (also machine busy: a golden case that did not start" in (root / "docs/tools.md").read_text()
    assert "2 refused (also machine busy: a golden case did not start and none is red)" in " ".join(release.__doc__.split())


VALIDATE = ["claude", "plugin", "validate", "--strict", "."]
VALIDATE_OUT = (
    "Validating marketplace manifest: /r/.claude-plugin/marketplace.json\n\n"
    "Validating plugin: /r/CLAUDE.md\n\n"
    "⚠ Found 1 warning:\n\n"
    "  ❯ root: CLAUDE.md at the plugin root is not loaded as project context. To ship context with your plugin, use a skill (skills/<name>/SKILL.md) instead.\n\n"
    "Provides:\n\n"
    "  ❯ hooks: SessionStart startup|clear|compact command \"bash session-start\"\n"
    "  ❯ skills: superlite:brainstorming\n\n"
    "⚠ Found 1 plugin directory warning:\n\n"
    "  ❯ .claude-plugin/plugin.json icon: No icon (ICON_MISSING).\n\n"
    "✘ Validation failed (--strict treats warnings as errors)\n"
)
VALIDATE_REFUSAL = (
    "refused: claude plugin validate --strict . failed (exit 1):\n"
    "  Validating marketplace manifest: /r/.claude-plugin/marketplace.json\n"
    "  Validating plugin: /r/CLAUDE.md\n"
    "  ⚠ Found 1 warning:\n"
    "  ❯ root: CLAUDE.md at the plugin root is not loaded as project context. To ship context with your plugin, use a skill (skills/<name>/SKILL.md) instead.\n"
    "  ✘ Validation failed (--strict treats warnings as errors)\n"
)


def _no_publish(fx):
    return not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not fx["tagcalls"] and not kinds(fx, "git", "push")


def test_validate_refuses_before_golden_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, VALIDATE_OUT
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert VALIDATE_REFUSAL in err
    assert "Provides:" not in err and "hooks: SessionStart" not in err and "ICON_MISSING" not in err
    assert fx["golden"] == [] and kinds(fx, "claude") == [VALIDATE] and _no_publish(fx)


def test_validate_refuses_dry_run_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, VALIDATE_OUT
    assert go(fx, "minor", "--dry-run") == 2
    assert go(fx, "minor", "--dry-run", "--no-golden") == 2
    cap = capsys.readouterr()
    assert cap.err.count("refused: claude plugin validate --strict . failed (exit 1):") == 2
    assert fx["golden"] == [] and "would release" not in cap.out


def test_validate_after_tag_check_before_scoreboard_1253(fx, capsys):
    fx["claude"], fx["flags"] = 1, ["lead_usd +50% (4.00 -> 6.00)"]
    assert go(fx, "minor") == 2
    assert "scoreboard flags" not in capsys.readouterr().err
    assert fx["cmds"].index(["git", "tag", "-l", "v*"]) < fx["cmds"].index(VALIDATE)
    fx["tags"], fx["cmds"] = "v1.6.0\n", []
    assert go(fx, "minor") == 2
    assert "refused: tag v1.6.0 exists" in capsys.readouterr().err and not kinds(fx, "claude")


def test_validate_without_provides_prints_output_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, "Error: .claude-plugin/plugin.json: invalid JSON\n\n  at line 3\n"
    assert go(fx, "minor") == 2
    assert ("refused: claude plugin validate --strict . failed (exit 1):\n"
            "  Error: .claude-plugin/plugin.json: invalid JSON\n  at line 3\n") in capsys.readouterr().err


def test_validate_output_cap_40_lines_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, "".join(f"problem {i}\n" for i in range(60))
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert "  problem 0\n" in err and "  problem 39\n" in err and "problem 40" not in err


def test_validate_empty_output_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 3, "\n"
    assert go(fx, "minor") == 2
    assert "refused: claude plugin validate --strict . failed (exit 3): no output\n" in capsys.readouterr().err


def test_validate_timeout_refuses_1253(fx, monkeypatch, capsys):
    seen, fake = [], release._run

    def spy(cmd, cwd=None, timeout=None):
        seen.append((cmd, timeout))
        return fake(cmd, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(release, "_run", spy)
    fx["claude"], fx["claude_out"] = 124, "claude: timed out"
    assert go(fx, "minor") == 2
    assert "refused: claude plugin validate --strict . failed (exit 124):\n  claude: timed out\n" in capsys.readouterr().err
    assert (VALIDATE, 300) in seen and fx["golden"] == []


def test_preflight_validate_missing_claude_goes_on_1253(fx, capsys):
    fx["claude"] = 127
    assert go(fx, "minor") == 0
    assert "preflight validate: skipped (claude not found)" in capsys.readouterr().err
    assert fx["golden"] == [["small", "typical"]] and kinds(fx, "claude") == [VALIDATE, VALIDATE]


def test_post_bump_validate_still_runs_1253(fx, capsys):
    fx["claude"] = [0, 1]
    assert go(fx, "minor") == 3
    err = capsys.readouterr().err
    assert "validate failed: claude: not found" in err and "undo: git reset --hard origin/main" in err
    assert fx["golden"] == [["small", "typical"]] and kinds(fx, "claude") == [VALIDATE, VALIDATE] and not kinds(fx, "git", "commit")


def test_docs_name_the_preflight_validate_1253():
    root = Path(release.__file__).resolve().parents[2]
    rel, tools = (root / "docs/release.md").read_text(), (root / "docs/tools.md").read_text()
    assert ("1. Preflight: not in a lead or worker, on the default branch, clean tree, level with origin after `git fetch`, "
            "tag `v<next>` absent, then `claude plugin validate --strict .`: a failure refuses (exit 2) before any golden batch "
            "is paid for; a missing `claude` skips it (#1253).") in rel
    assert ("5. Bump with `scripts/bump-version.sh`, then `claude plugin validate --strict .` again on the bumped manifests "
            "(skipped when `claude` is missing).") in rel
    assert ("preflight (with `claude plugin validate --strict .`, before any golden batch, #1253), scoreboard, golden batches, "
            "bump, validate, tag, push") in tools
    assert "Order: preflight (with claude plugin validate --strict .), scoreboard, bench, golden" in " ".join(release.__doc__.split())


@pytest.mark.parametrize("dry", [False, True])
def test_golden_interrupt_exit_130_1489(fx, monkeypatch, capsys, dry):
    from superlite.gitops import ship_lock

    def stopped(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(release.golden, "run", stopped)
    try:
        code = go(fx, "minor", *(["--dry-run"] if dry else []))
    except KeyboardInterrupt:
        pytest.fail("the interrupt left release.main")
    assert code == 130
    cap = capsys.readouterr()
    assert "golden run stopped: its leads and workers are stopped, nothing is released" in cap.err
    assert cap.out == ""
    assert _no_publish(fx)
    assert not ship_lock.holder(release._ship_lock(Path(fx["root"])))


def test_help_names_the_golden_cost_1489(monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "400")
    assert release.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "still runs the paid golden cases (minor 2, major 3 lead runs, a red one once more); add --no-golden to skip them" in out
    assert "skip the paid golden cases; only with --dry-run" in out


def test_docs_name_the_stop_1489():
    root = Path(release.__file__).resolve().parents[2]
    rel, tools = (root / "docs/release.md").read_text(), (root / "docs/tools.md").read_text()
    assert "- 130: stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run; nothing is released" in rel
    assert "`--dry-run` runs the paid golden batches too (`--no-golden` skips them)" in rel
    assert "- Ctrl-C, SIGTERM and SIGHUP end a run (exit 130, #1489)" in rel
    assert "130 stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run" in tools
    assert "Ctrl-C, SIGTERM and SIGHUP stop the leads and their workers, remove the copies and exit 130 (#1489)" in tools
    assert "130 stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run" in " ".join(release.__doc__.split())


def test_machine_passes_to_golden_run(fx, monkeypatch):
    from tools.golden import golden_remote
    seen = []

    def gold(cases, src, out, rerun=True, timeout_s=5400, seal=None, machine=None):
        seen.append(machine)
        return [{"case": c["id"], "passed": True, "why": []} for c in cases]
    monkeypatch.setattr(release.golden, "run", gold)
    monkeypatch.setattr(golden_remote, "ready", lambda label: "")
    assert go(fx, "minor", "--machine", "mxn") == 0
    assert seen == ["mxn"]


def test_machine_not_ready_refused_before_golden(fx, monkeypatch, capsys):
    from tools.golden import golden_remote
    monkeypatch.setattr(golden_remote, "ready", lambda label: f"no enabled Herdr machine {label} (herdr machine list)")
    assert go(fx, "minor", "--machine", "nope") == 2
    assert "refused: machine nope: no enabled Herdr machine nope (herdr machine list)" in capsys.readouterr().err
    assert fx["golden"] == [] and _no_publish(fx)


def test_machine_local_runs_golden_here(fx):
    assert go(fx, "minor", "--machine", "local") == 0
    assert fx["golden"] == [["small", "typical"]]


def test_docs_name_the_machine_flag():
    doc = (SCRIPTS.parents[2] / "docs" / "release.md").read_text()
    assert "`--machine M`" in doc


# --- from test_golden_attempt_base_patch_1681.py --------------------------------------------------------------

CASE_GOLDEN = {"id": "small", "base": "abc", "base_patch": "diff --git a/x b/x\n", "baseline": {"lead_usd": 3.1, "lead_turns": 60}}
ROW_GOLDEN = {"lead": {"cost_usd": 3.0, "turns": 60, "wall_s": 1800}, "workers_total": {"cost_usd": 0.5},
       "tests": {"full": 1}, "grade": {"tasks": 1, "final_rounds": 1}}


def fake_seal(tmp_path, sealed=True, start_ok=True):
    seen = []
    m = types.ModuleType("fake_seal")

    def seal(case, src, work):
        work.mkdir(parents=True)
        return work

    m.seal = seal
    m.start = lambda clone, config=None: {"ok": start_ok, "out": "x"}
    m.wait = lambda clone, timeout_s=5400: {"state": "parked", "reason": "BLOCKED (ship)"}
    m.row = lambda clone: ROW_GOLDEN
    m.worktree = lambda clone: clone
    m.suite = lambda clone: {"passed": 1, "failed": 0}
    m.cleanup = lambda clone: None
    m.patch = lambda wt, base: seen.append(base) or ""
    if sealed:
        m.sealed_base = lambda clone, case: "f" * 40
    return m, seen


def attempt(tmp_path, seal, case):
    return golden._attempt(case, tmp_path, tmp_path / "w", 10, seal, 1, "", tmp_path / "out")


@pytest.fixture
def _no_hidden(monkeypatch):
    monkeypatch.setattr(golden, "hidden_run", lambda case, wt: None)


@pytest.mark.usefixtures("_no_hidden")
def test_base_patch_id():
    assert golden.base_patch_id({"base_patch": "abc"}) == "ba7816bf8f01"
    assert golden.base_patch_id({}) is None
    assert golden.base_patch_id({"base_patch": ""}) is None


@pytest.mark.usefixtures("_no_hidden")
def test_attempt_saves_patch_against_sealed_base(tmp_path):
    seal, seen = fake_seal(tmp_path)
    attempt(tmp_path, seal, CASE_GOLDEN)
    assert seen == ["f" * 40]


@pytest.mark.usefixtures("_no_hidden")
def test_attempt_reads_sealed_base_before_start(tmp_path):
    seal, seen = fake_seal(tmp_path)
    order = []
    start, sb = seal.start, seal.sealed_base
    seal.start = lambda clone, config=None: order.append("start") or start(clone, config)
    seal.sealed_base = lambda clone, case: order.append("sealed_base") or sb(clone, case)
    attempt(tmp_path, seal, CASE_GOLDEN)
    assert order == ["sealed_base", "start"] and seen == ["f" * 40]


@pytest.mark.usefixtures("_no_hidden")
def test_attempt_without_sealed_base_uses_case_base(tmp_path):
    seal, seen = fake_seal(tmp_path, sealed=False)
    attempt(tmp_path, seal, CASE_GOLDEN)
    assert seen == ["abc"]


def case_rows(tmp_path, seal, case, machine=None):
    return golden._case(case, tmp_path, tmp_path / "w", False, 10, seal, "p", tmp_path / "out", None, machine)


@pytest.mark.usefixtures("_no_hidden")
def test_case_rows_name_base_patch_local_and_remote(tmp_path, monkeypatch):
    seal, _ = fake_seal(tmp_path)
    bp = golden.base_patch_id(CASE_GOLDEN)
    assert case_rows(tmp_path, seal, CASE_GOLDEN)[0]["base_patch"] == bp
    from tools.golden import golden_remote
    monkeypatch.setattr(golden_remote, "attempt", lambda *a, **k: golden_remote._not_run(CASE_GOLDEN, 1, "m", "down", "p"))
    rows = case_rows(tmp_path, seal, CASE_GOLDEN, machine="m")
    assert rows[0]["base_patch"] == bp and rows[0]["machine"] == "m"
    plain = {k: v for k, v in CASE_GOLDEN.items() if k != "base_patch"}
    seal2, _ = fake_seal(tmp_path / "b")
    assert "base_patch" not in case_rows(tmp_path / "b", seal2, plain)[0]
    monkeypatch.setattr(golden_remote, "attempt", lambda *a, **k: golden_remote._not_run(plain, 1, "m", "down", "p"))
    assert "base_patch" not in case_rows(tmp_path, seal, plain, machine="m")[0]


@pytest.mark.usefixtures("_no_hidden")
def test_not_started_attempt_names_base_patch(tmp_path):
    seal, _ = fake_seal(tmp_path, start_ok=False)
    rows = case_rows(tmp_path, seal, CASE_GOLDEN)
    assert rows[0]["started"] is False and rows[0]["base_patch"] == golden.base_patch_id(CASE_GOLDEN)


# --- from test_golden_case.py ---------------------------------------------------------------------------------

REQ = {"id": "small", "size": "small", "topic": "golden-small", "base": "b", "merge": "m", "issues": [], "test_cmd": "x", "hidden_tests": []}


def put_golden(root, cid, **over):
    d = root / "bench" / "golden" / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "case.json").write_text(json.dumps({**REQ, "id": cid, **over}), encoding="utf-8")
    return d


def test_load_adds_dir(tmp_path):
    d = put_golden(tmp_path, "small", baseline={"lead_usd": 1.0})
    c = gc.load(d)
    assert c["dir"] == str(d.resolve()) and c["baseline"] == {"lead_usd": 1.0} and c["base"] == "b"


def test_load_missing_key(tmp_path):
    d = put_golden(tmp_path, "small")
    j = json.loads((d / "case.json").read_text())
    del j["base"]
    (d / "case.json").write_text(json.dumps(j))
    with pytest.raises(gc.CaseError, match="base"):
        gc.load(d)


def test_load_bad_json(tmp_path):
    d = put_golden(tmp_path, "small")
    (d / "case.json").write_text("{nope")
    with pytest.raises(gc.CaseError, match="case.json"):
        gc.load(d)


@pytest.mark.parametrize("p", ["../x.py", "/etc/x.py", "tests/../../x.py", "C:/x.py", "a\\b.py"])
def test_hidden_path_escape(tmp_path, p):
    d = put_golden(tmp_path, "small", hidden_tests=[{"path": p, "text": "t"}])
    with pytest.raises(gc.CaseError):
        gc.load(d)


def test_cases_empty(tmp_path):
    assert gc.cases(tmp_path) == []


def test_cases_order(tmp_path):
    for c in ("large", "small", "typical"):
        put_golden(tmp_path, c)
    assert [c["id"] for c in gc.cases(tmp_path)] == ["small", "typical", "large"]


def git_golden_case(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return r.stdout.strip()


HIDDEN_GOLDEN = "def test_new():\n    import src.a as a\n    assert a.V == 2  # \u00e4\n"


@pytest.fixture
def repo_golden(tmp_path, monkeypatch):
    git_golden_case(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("V = 1\n")
    (tmp_path / "src" / "__init__.py").write_text("")
    git_golden_case(tmp_path, "add", ".")
    git_golden_case(tmp_path, "commit", "-q", "-m", "base")
    base = git_golden_case(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "src" / "a.py").write_text("V = 2\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_new.py").write_text(HIDDEN_GOLDEN, encoding="utf-8")
    git_golden_case(tmp_path, "add", ".")
    git_golden_case(tmp_path, "commit", "-q", "-m", "merge")
    merge = git_golden_case(tmp_path, "rev-parse", "HEAD")
    real = gc._run
    prs = {"mergeCommit": {"oid": merge}, "title": "t", "closingIssuesReferences": [{"number": 7}]}

    def run(cmd, cwd=None, timeout=None):
        if cmd[0] == "gh":
            if cmd[1] == "pr":
                return 0, json.dumps(prs)
            return 0, json.dumps({"title": "T7", "body": "B7"})
        return real(cmd, cwd, timeout)
    monkeypatch.setattr(gc, "_run", run)
    return tmp_path, base, merge


def test_make_from_pr(repo_golden):
    root, base, merge = repo_golden
    d = gc.make(root, 5, "small", "small")
    j = json.loads((d / "case.json").read_text(encoding="utf-8"))
    assert d == root / "bench" / "golden" / "small" and j["base"] == base and j["merge"] == merge
    assert j["hidden_tests"] == [{"path": "tests/test_new.py", "text": HIDDEN_GOLDEN}]
    assert j["issues"] == [{"number": 7, "title": "T7", "body": "B7"}] and j["baseline"] == {}
    assert gc.load(d)["id"] == "small"


def test_make_no_new_tests(repo_golden, tmp_path_factory, monkeypatch):
    root, base, merge = repo_golden
    real = gc._run
    monkeypatch.setattr(gc, "_run", lambda cmd, cwd=None, timeout=None: (0, json.dumps({"mergeCommit": {"oid": base}, "closingIssuesReferences": []}))
                        if cmd[0] == "gh" else real(cmd, cwd, timeout))
    git_golden_case(root, "commit", "-q", "--allow-empty", "-m", "x")
    # base^1 does not exist for the root commit; use merge-less pr: a commit that adds no tests
    (root / "src" / "b.py").write_text("x\n")
    git_golden_case(root, "add", ".")
    git_golden_case(root, "commit", "-q", "-m", "nt")
    monkeypatch.setattr(gc, "_run", lambda cmd, cwd=None, timeout=None: (0, json.dumps({"mergeCommit": {"oid": git_golden_case(root, 'rev-parse', 'HEAD')}, "closingIssuesReferences": []}))
                        if cmd[0] == "gh" else real(cmd, cwd, timeout))
    with pytest.raises(gc.CaseError, match="PR 9 adds no test file"):
        gc.make(root, 9, "x", "small")


def test_make_baseline(repo_golden):
    root, _, _ = repo_golden
    row = lambda b, c: {"v": 1, "row": "batch", "batch": b, "lead": {"cost_usd": c, "turns": 60, "wall_s": 1740}, "workers_total": {"cost_usd": 0.47}}
    (root / ".superlite").mkdir()
    (root / ".superlite" / "batch-costs.jsonl").write_text("\n".join(json.dumps(r) for r in (row("B7", 9.0), row("B7", 3.1), row("B8", 1.0))) + "\n")
    j = json.loads((gc.make(root, 5, "small", "small", batch="B7") / "case.json").read_text())
    assert j["baseline"] == {"lead_usd": 3.1, "total_usd": 3.57, "lead_turns": 60, "wall_min": 29.0}


def case_for(repo):
    root, base, merge = repo
    c = gc.load(gc.make(root, 5, "small", "small"))
    c["test_cmd"] = f"{sys.executable} -m pytest -q -p no:cacheprovider"
    return root, c


def test_verify_true(repo_golden):
    root, c = case_for(repo_golden)
    assert gc.verify(root, c) == {"base_fails": True, "merge_passes": True}


def test_verify_vacuous(repo_golden):
    root, c = case_for(repo_golden)
    c["hidden_tests"] = [{"path": "tests/test_v.py", "text": "def test_v():\n    assert True\n"}]
    assert gc.verify(root, c)["base_fails"] is False


def test_cli_verify_exit(repo_golden, monkeypatch, capsys):
    root, c = case_for(repo_golden)
    monkeypatch.setattr(gc, "verify", lambda r, case: {"base_fails": False, "merge_passes": True})
    assert gc.main(["--root", str(root), "verify"]) == 1
    monkeypatch.setattr(gc, "verify", lambda r, case: {"base_fails": True, "merge_passes": True})
    assert gc.main(["--root", str(root), "verify"]) == 0


def test_private_text_refused(repo_golden, monkeypatch):
    root, base, merge = repo_golden
    real = gc._run

    def run(cmd, cwd=None, timeout=None):
        if cmd[0] == "gh" and cmd[1] == "issue":
            return 0, json.dumps({"title": "T7", "body": "see /Users/someone/private/notes.md"})
        return real(cmd, cwd, timeout) if cmd[0] != "gh" else (0, json.dumps({"mergeCommit": {"oid": merge}, "title": "t", "closingIssuesReferences": [{"number": 7}]}))
    monkeypatch.setattr(gc, "_run", run)
    with pytest.raises(gc.CaseError, match="home path"):
        gc.make(root, 1, "priv", "small")
    assert not (root / "bench" / "golden" / "priv").exists()


@pytest.mark.parametrize("text,kind", [("host my-mac.local", "hostname"), ("ghp_" + "a" * 25, "token"), ("/home/bob/x", "home path")])
def test_load_refuses_private(tmp_path, text, kind):
    d = tmp_path / "x"
    d.mkdir()
    case = {"id": "x", "size": "small", "topic": "golden-x", "base": "b", "merge": "m", "test_cmd": "t", "issues": [{"number": 1, "title": "t", "body": text}], "hidden_tests": []}
    (d / "case.json").write_text(json.dumps(case))
    with pytest.raises(gc.CaseError, match=kind):
        gc.load(d)


def test_private_text_no_false_positive():
    assert gc.private_text({"issues": [], "hidden_tests": [{"text": "Path.home(); threading.local(); self.local"}]}) is None


@pytest.mark.parametrize("over", [{"issues": [{"number": "../../x", "title": "t", "body": "b"}]},
                                  {"issues": [{"number": True, "title": "t", "body": "b"}]},
                                  {"issues": [{"number": 1, "title": "t"}]},
                                  {"issues": ["x"]}])
def test_load_refuses_bad_issue(tmp_path, over):
    with pytest.raises(gc.CaseError, match="issue"):
        gc.load(put_golden(tmp_path, "small", **over))


def test_load_requires_topic(tmp_path):
    d = put_golden(tmp_path, "small")
    j = json.loads((d / "case.json").read_text())
    del j["topic"]
    (d / "case.json").write_text(json.dumps(j))
    with pytest.raises(gc.CaseError, match="topic"):
        gc.load(d)


def test_verify_merge_with_skipped_test_fails(repo_golden, monkeypatch):
    root, c = case_for(repo_golden)
    real = gc._run
    monkeypatch.setattr(gc, "_run", lambda cmd, cwd=None, timeout=None: (0, "2 passed, 1 skipped in 1s") if "pytest" in cmd else real(cmd, cwd=cwd, timeout=timeout))
    assert gc.verify(root, c)["merge_passes"] is False


# --- from test_golden_case_base_patch_1681.py -----------------------------------------------------------------

PATCH = "diff --git a/tests/x.py b/tests/x.py\n--- a/tests/x.py\n+++ b/tests/x.py\n@@ -1 +1 @@\n-a\n+b\n"


def put_golden_case(root, **over):
    d = root / "bench" / "golden" / "small"
    d.mkdir(parents=True, exist_ok=True)
    (d / "case.json").write_text(json.dumps({**REQ, **over}), encoding="utf-8")
    return d


def git_golden_case_base(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_load_accepts_base_patch(tmp_path):
    assert gc.load(put_golden_case(tmp_path, base_patch=PATCH))["base_patch"] == PATCH


@pytest.mark.parametrize("bad", [7, "", "no diff here", "diff --git a/../x b/../x\n", "diff --git a//etc/x b//etc/x\n"])
def test_load_refuses_bad_base_patch(tmp_path, bad):
    with pytest.raises(gc.CaseError, match="base_patch"):
        gc.load(put_golden_case(tmp_path, base_patch=bad))


def test_private_text_scans_base_patch():
    case = {**REQ, "base_patch": "diff --git a/x b/x\n+/Users/someone/x\n"}
    other = {**REQ, "issues": [{"number": 1, "title": "t", "body": "/Users/someone/x"}]}
    assert gc.private_text(case) is not None and gc.private_text(case) == gc.private_text(other)


def _repo(tmp_path):
    git_golden_case_base(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "flag.txt").write_text("old\n")
    git_golden_case_base(tmp_path, "add", ".")
    git_golden_case_base(tmp_path, "commit", "-q", "-m", "base")
    base = git_golden_case_base(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "feat.py").write_text("X = 1\n")
    git_golden_case_base(tmp_path, "add", ".")
    git_golden_case_base(tmp_path, "commit", "-q", "-m", "merge")
    merge = git_golden_case_base(tmp_path, "rev-parse", "HEAD")
    hidden = "from pathlib import Path\n\n\ndef test_it():\n    import feat\n    assert Path('flag.txt').read_text() == 'new\\n'\n"
    case = {**REQ, "base": base, "merge": merge, "test_cmd": f"{sys.executable} -m pytest -q -p no:cacheprovider",
            "hidden_tests": [{"path": "tests/test_h.py", "text": hidden}]}
    return base, case


def test_verify_applies_base_patch(tmp_path):
    base, case = _repo(tmp_path)
    patch = "diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-old\n+new\n"
    assert gc.verify(tmp_path, {**case, "base_patch": patch}) == {"base_fails": True, "merge_passes": True}
    assert gc.verify(tmp_path, case)["merge_passes"] is False


def test_verify_refuses_a_patch_that_does_not_apply(tmp_path):
    base, case = _repo(tmp_path)
    patch = "diff --git a/nope.txt b/nope.txt\n--- a/nope.txt\n+++ b/nope.txt\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(gc.CaseError, match=f"^base_patch does not apply at {base}"):
        gc.verify(tmp_path, {**case, "base_patch": patch})


def _hdr(p, q=None):
    q = q or p
    return f"diff --git a/{p} b/{q}\n--- a/{p}\n+++ b/{q}\n@@ -1 +1 @@\n-a\n+b\n"


@pytest.mark.parametrize("bad", [
    PATCH + 'diff --git "a/../x" "b/../x"\n',
    'diff --git "a/x.py" "b/x.py"\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n',
    "diff --git a/x.py b/y.py\n--- a/x.py\n+++ b/y.py\n@@ -1 +1 @@\n-a\n+b\n",
])
def test_load_refuses_mixed_quoted_and_renamed_headers(tmp_path, bad):
    with pytest.raises(gc.CaseError, match="base_patch"):
        gc.load(put_golden_case(tmp_path, base_patch=bad))
    p = _hdr("dir with space/x.py")
    assert gc.load(put_golden_case(tmp_path, base_patch=p))["base_patch"] == p


def test_passes_applies_the_patch_at_the_base(tmp_path):
    base, case = _repo(tmp_path)
    case["hidden_tests"] = [{"path": "tests/test_h.py", "text": "from pathlib import Path\n\n\ndef test_it():\n    assert Path('flag.txt').read_text() == 'new\\n'\n"}]
    patch = "diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-old\n+new\n"
    assert gc._passes(tmp_path, base, {**case, "base_patch": patch}) is True
    assert gc._passes(tmp_path, base, case) is False


# --- from test_golden_cases_base_patch_1681.py ----------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
IDS = ["typical", "small"]
CLEAN = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


@pytest.mark.parametrize("cid", IDS)
def test_cases_carry_the_no_result_fix(cid):
    text = golden_case.load(ROOT / "bench/golden" / cid)["base_patch"]
    assert re.findall(r"^diff --git a/(\S+) b/", text, re.M) == ["tests/scripts/test_run_tests_no_result_trace.py"]
    lines = text.splitlines()
    assert '+    assert inc["command"] == cmd[:300]' in lines
    assert '+    assert inc["target"] == f"no test count; exit 0 from `{cmd[:200]}`; log {log}"' in lines


@pytest.mark.parametrize("cid", IDS)
@pytest.mark.parametrize("which", ["base", "merge"])
def test_base_patch_applies_at_base_and_merge(cid, which, tmp_path):
    case = golden_case.load(ROOT / "bench/golden" / cid)
    sha = case[which]
    if subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=ROOT, env=CLEAN).returncode != 0:
        inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, env=CLEAN, capture_output=True, text=True).stdout.strip()
        if inside != "true":
            pytest.skip("not a git checkout")
        shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=ROOT, env=CLEAN, capture_output=True, text=True).stdout.strip()
        if shallow == "true":
            pytest.skip(f"{sha} not in this shallow clone")
        pytest.fail(f"{sha} missing in a full clone")
    env = {**CLEAN, "GIT_INDEX_FILE": str(tmp_path / "idx")}
    subprocess.run(["git", "read-tree", sha], cwd=ROOT, env=env, check=True)
    cp = subprocess.run(["git", "apply", "--cached", "--check", "-"], cwd=ROOT, env=env, input=case["base_patch"], text=True, capture_output=True)
    assert cp.returncode == 0, cp.stderr


def test_release_doc_names_base_patch():
    doc = (ROOT / "docs/release.md").read_text()
    sec = doc.split("## Golden cases", 1)[1].split("\n## ", 1)[0]
    assert "`base_patch`" in sec and "#1681" in sec


# --- from test_golden_question_1632.py ------------------------------------------------------------------------

BATCH = {"questions": [{"header": "Evals", "question": "Ship without evals?",
                        "options": [{"label": "Yes", "description": "d"}, {"label": "No", "description": "d"}]}]}
KEPT = [{"header": "Evals", "question": "Ship without evals?", "options": ["Yes", "No"]}]


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_batch(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps(BATCH))
    assert golden.lead_question(str(p), tmp_path) == (KEPT, "")


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_bare_object(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"header": "H", "question": "Q?", "options": [{"label": "A"}]}))
    assert golden.lead_question(str(p), tmp_path) == ([{"header": "H", "question": "Q?", "options": ["A"]}], "")


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_missing_and_bad(tmp_path):
    missing = tmp_path / "none.json"
    qs, why = golden.lead_question(str(missing), tmp_path)
    assert qs == [] and str(missing) in why
    for text in ("not json", "[]", ""):
        p = tmp_path / "q.json"
        p.write_text(text)
        qs, why = golden.lead_question(str(p), tmp_path)
        assert qs == [] and why


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_caps(tmp_path):
    q = {"header": "H", "question": "x\n" * 500, "options": [{"label": f"o{i}"} for i in range(5)]}
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"questions": [q] * 5}))
    qs, why = golden.lead_question(str(p), tmp_path)
    assert why == "" and len(qs) == 4
    assert all(len(x["options"]) == 4 for x in qs)
    assert len(qs[0]["question"]) == 300 and "\n" not in qs[0]["question"]


@pytest.mark.usefixtures("_abort_clear")
def test_question_lines_forms():
    assert golden.question_lines({"question": KEPT}) == ["  question: Evals: Ship without evals? (options: Yes | No)"]
    assert golden.question_lines({"question": [{**KEPT[0], "header": ""}]}) == ["  question: Ship without evals? (options: Yes | No)"]
    assert golden.question_lines({"question": [{**KEPT[0], "options": []}]}) == ["  question: Evals: Ship without evals?"]
    assert golden.question_lines({}) == []


class Asking(Fake):
    def __init__(self, write):
        super().__init__()
        self.write = write

    def seal(self, case, src, work):
        c = super().seal(case, src, work)
        self.q = c / "question.json"
        if self.write:
            self.q.write_text(json.dumps(BATCH))
        return c

    def wait(self, clone, timeout_s=5400):
        return {"state": "needs_decision", "reason": str(self.q)}

    def cleanup(self, clone):
        self.q.unlink(missing_ok=True)
        super().cleanup(clone)


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_needs_decision_keeps_question(tmp_path):
    seal = Asking(True)
    row = golden._attempt(CASE, tmp_path, tmp_path / "w", 60, seal, 1, "")
    assert row["why"][0] == f"lead ended: needs_decision {seal.q}"
    assert row["question"] == KEPT


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_needs_decision_unreadable_warns(tmp_path):
    row = golden._attempt(CASE, tmp_path, tmp_path / "w", 60, Asking(False), 1, "")
    assert "question" not in row
    assert any(w.startswith("question not read: ") for w in row["warn"])


@pytest.mark.usefixtures("_abort_clear")
def test_main_prints_question_after_result(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [CASE])
    monkeypatch.setattr(golden, "run", lambda *a, **k: [{"case": "small", "passed": False, "why": ["x"], "question": KEPT}])
    assert golden.main(["run", "--ids", "small", "--root", str(tmp_path)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "  question: Evals: Ship without evals? (options: Yes | No)"
    assert len(lines) == 2


@pytest.mark.usefixtures("_abort_clear")
def test_release_golden_prints_question(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.golden_case, "cases", lambda root: [{"id": "small"}, {"id": "typical"}])
    rows = [{"case": "small", "passed": True, "started": True},
            {"case": "typical", "passed": False, "started": True, "why": ["lead ended: needs_decision /q.json"], "question": KEPT}]
    monkeypatch.setattr(release.golden, "run", lambda *a, **k: rows)
    monkeypatch.setattr(release.golden, "results_file", lambda root: tmp_path / "r.jsonl")
    assert release._golden(tmp_path, "minor") == 1
    err = capsys.readouterr().err.splitlines()
    assert err == ["golden typical red: lead ended: needs_decision /q.json",
                   "  question: Evals: Ship without evals? (options: Yes | No)"]


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_outside_clone(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (other / "q.json").write_text(json.dumps(BATCH))
    assert golden.lead_question(str(other / "q.json"), clone) == ([], f"question path outside the attempt: {other / 'q.json'}")
    link = clone / "link.json"
    link.symlink_to(other / "q.json")
    assert golden.lead_question(str(link), clone) == ([], f"question path outside the attempt: {link}")
    assert golden.lead_question("", clone) == ([], "no question path")


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_too_big(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(" " * 70000)
    qs, why = golden.lead_question(str(p), tmp_path)
    assert qs == [] and "65536" in why


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_skips_blank_items(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"questions": [{}, {"question": "  "}, {"header": "H", "question": "Q?\x07\x1b[31m", "options": [{"label": ""}, {"label": "A"}]}]}))
    assert golden.lead_question(str(p), tmp_path) == ([{"header": "H", "question": "Q? [31m", "options": ["A"]}], "")
    p.write_text(json.dumps({"questions": [{}]}))
    assert golden.lead_question(str(p), tmp_path) == ([], f"no questions in {p}")


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_deep_json(tmp_path, monkeypatch):
    p = tmp_path / "q.json"
    p.write_text("[" * 30000 + "]" * 30000)
    assert p.stat().st_size < golden.QUESTION_CAP
    qs, why = golden.lead_question(str(p), tmp_path)
    assert qs == [] and why
    real = json.loads  # Python 3.10 to 3.12 raise RecursionError on this input; 3.13 and later parse it

    def deep(raw, *a, **kw):
        if raw.startswith(b"[[[["):
            raise RecursionError("maximum recursion depth exceeded while decoding a JSON array")
        return real(raw, *a, **kw)
    monkeypatch.setattr(golden.json, "loads", deep)
    qs, why = golden.lead_question(str(p), tmp_path)
    assert qs == [] and why.startswith(f"cannot read {p}: ")


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_symlink_loop(tmp_path, monkeypatch):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.symlink_to(b)
    b.symlink_to(a)
    qs, why = golden.lead_question(str(a), tmp_path)
    assert qs == [] and why
    real = golden.Path.resolve  # Python 3.10 to 3.12 raise RuntimeError on a loop; later ones do not

    def loop(self, *args, **kw):
        if self.name == "a.json":
            raise RuntimeError(f"Symlink loop from {self}")
        return real(self, *args, **kw)
    monkeypatch.setattr(golden.Path, "resolve", loop)
    qs, why = golden.lead_question(str(a), tmp_path)
    assert qs == [] and why.startswith(f"cannot read {a}: ")


@pytest.mark.usefixtures("_abort_clear")
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs")
def test_lead_question_fifo_returns_at_once(tmp_path, monkeypatch):
    fifo = tmp_path / "q.json"
    os.mkfifo(fifo)
    assert golden.lead_question(str(fifo), tmp_path) == ([], f"not a regular file {fifo}")
    monkeypatch.setattr(golden.Path, "is_file", lambda self: True)  # the file became a FIFO after the check
    got = []
    t = threading.Thread(target=lambda: got.append(golden.lead_question(str(fifo), tmp_path)), daemon=True)
    t.start()
    t.join(5)
    if t.is_alive():  # unblock the reader so the thread ends
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
        t.join(5)
        pytest.fail("lead_question blocked on a FIFO")
    assert got == [([], f"not a regular file {fifo}")]


@pytest.mark.usefixtures("_abort_clear")
def test_lead_question_strips_surrogate_and_controls(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(r'{"questions": [{"header": "H\u009bx", "question": "A\ud800B\u0085C\u00adD\u200bE", "options": [{"label": "o\udfffp"}]}]}')
    qs, why = golden.lead_question(str(p), tmp_path)
    assert why == ""
    assert qs == [{"header": "H x", "question": "A B C D E", "options": ["o p"]}]


@pytest.mark.usefixtures("_abort_clear")
def test_main_prints_surrogate_question_on_utf8_stdout(tmp_path, monkeypatch):
    p = tmp_path / "q.json"
    p.write_text(r'{"questions": [{"question": "Ship\ud800 now?"}]}')
    kept, why = golden.lead_question(str(p), tmp_path)
    assert why == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [CASE])
    monkeypatch.setattr(golden, "run", lambda *a, **k: [{"case": "small", "passed": False, "why": ["x"], "question": kept}])
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="utf-8", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    assert golden.main(["run", "--ids", "small", "--root", str(tmp_path)]) == 1
    out.flush()
    assert raw.getvalue().decode("utf-8").splitlines()[-1] == "  question: Ship now?"


@pytest.mark.usefixtures("_abort_clear")
def test_attempt_reads_question_inside_clone(tmp_path):
    seal = Asking(True)
    seal.outside = tmp_path / "elsewhere.json"
    seal.outside.write_text(json.dumps(BATCH))
    seal.wait = lambda clone, timeout_s=5400: {"state": "needs_decision", "reason": str(seal.outside)}
    row = golden._attempt(CASE, tmp_path, tmp_path / "w", 60, seal, 1, "")
    assert "question" not in row
    assert f"question not read: question path outside the attempt: {seal.outside}" in row["warn"]


@pytest.mark.usefixtures("_abort_clear")
def test_question_lines_malformed_row():
    row = {"question": ["x", {"question": 3, "options": "A"}, {"header": "H", "question": "Q?", "options": ["A", 2]}]}
    assert golden.question_lines(row) == ["  question: 3", "  question: H: Q? (options: A | 2)"]
    assert golden.question_lines({"question": "x"}) == []


@pytest.mark.usefixtures("_abort_clear")
def test_main_interrupt_during_machine_check(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [CASE])
    called = []
    monkeypatch.setattr(golden, "run", lambda *a, **k: called.append(1) or [])

    def ready(label):
        raise KeyboardInterrupt
    monkeypatch.setattr("tools.golden.golden_remote", types.SimpleNamespace(ready=ready), raising=False)
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", str(tmp_path)]) == 130
    assert capsys.readouterr().err.strip() == "golden: stopped during the machine check; no attempt started"
    assert called == []


@pytest.mark.usefixtures("_abort_clear")
def test_release_interrupt_during_machine_check(fx, monkeypatch, capsys):
    from tools.golden import golden_remote

    def ready(label):
        raise KeyboardInterrupt
    monkeypatch.setattr(golden_remote, "ready", ready)
    assert go(fx, "minor", "--machine", "nope") == 130
    assert "stopped during the machine check: nothing is released" in capsys.readouterr().err
    assert fx["golden"] == [] and _no_publish(fx)


# --- from test_golden_remote_1040.py --------------------------------------------------------------------------

TREE = "/h/trees/superlite/golden/small-1-abc123"
CASE_GOLDEN_REMOTE = {"id": "small", "base": "abc", "test_cmd": "pytest"}
HOST_ROW = {"v": 1, "row": "golden", "case": "small", "attempt": 1, "passed": True, "why": [], "warn": [], "started": True,
            "lead_usd": 3.0, "total_usd": 3.5, "lead_turns": 60, "wall_min": 30.0, "patch": "small-1.patch", "plugin": ""}
PATCH_GOLDEN = b"diff --git a/a b/a\n"
PLUGIN = "1.5.244+076a39a"


class Env:
    def __init__(self, monkeypatch, tmp_path):
        self.calls, self.reads, self.results = [], {}, [None, (0, "ok")]
        self.start_args = self.push_args = self.run_args = None
        self.push_error = self.drop_error = None
        self.src, self.out_dir = tmp_path / "src", tmp_path / "out"
        self.src.mkdir()
        self.reads[f"{TREE}/.superlite/golden/row.json"] = [json.dumps(HOST_ROW).encode(), b""]
        self.reads[f"{TREE}/.superlite/golden/small-1.patch"] = [PATCH_GOLDEN, b""]
        mp = monkeypatch
        mp.setattr(gr, "POLL_S", 0)
        mp.setattr(gr, "_token", lambda: "abc123")
        mp.setattr(gr, "_PLUGINS", {})
        mp.setattr(gr, "_drop_ref", lambda src, ref: self.calls.append(("drop_ref", src, ref)))
        mp.setattr(gr.fr, "plugin", self.plugin)
        mp.setattr(gr.fr, "push", self.push)
        mp.setattr(gr.fr, "read", self.read)
        mp.setattr(gr.fr, "drop", self.drop)
        mp.setattr(gr.ra, "start_commit", self.start_commit)
        mp.setattr(gr.rw, "run_script", self.run_script)
        mp.setattr(gr.rw, "script_result", self.script_result)
        mp.setattr(gr.rw, "close_script", lambda label, ws: self.calls.append(("close", label, ws)))
        self.plugin_calls = []

    def plugin(self, *a):
        self.plugin_calls.append(a)
        return "/h/plugin"

    def start_commit(self, *a):
        self.start_args = a
        return "c0ffee"

    def push(self, *a):
        self.push_args = a
        if self.push_error:
            raise self.push_error
        return TREE

    def run_script(self, *a):
        self.run_args = a
        self.calls.append(("run",))
        return "w1"

    def script_result(self, label, out):
        self.calls.append(("result",))
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r

    def read(self, label, path, offset=0, timeout_s=30):
        chunks = self.reads.get(path)
        if not chunks:
            return b""
        c = chunks.pop(0) if len(chunks) > 1 else chunks[0]
        if isinstance(c, Exception):
            raise c
        return c

    def drop(self, *a):
        self.calls.append(("drop", *a))
        if self.drop_error:
            raise self.drop_error

    def go(self, case=None, earlier=(0.5,), abort=None, timeout_s=60):
        return gr.attempt("mxn", case or {**CASE_GOLDEN_REMOTE}, self.src, timeout_s, 1, PLUGIN, self.out_dir, list(earlier), abort or threading.Event())

    def script(self, earlier=" --earlier 0.5"):
        return (f"python3 /h/plugin/tools/_launch.py golden attempt --case {TREE}/.superlite/golden/case.json "
                f"--n 1 --timeout 60 --out-dir {TREE}/.superlite --row {TREE}/.superlite/golden/row.json{earlier}")


@pytest.fixture
def env_golden(monkeypatch, tmp_path):
    return Env(monkeypatch, tmp_path)


def not_run(why):
    return {"v": 1, "row": "golden", "case": "small", "attempt": 1, "passed": False, "why": [why], "warn": [], "lead_usd": 0.0,
            "total_usd": 0.0, "lead_turns": 0, "wall_min": 0.0, "started": False, "plugin": PLUGIN, "machine": "mxn"}


def test_ready_ok(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "")
    monkeypatch.setattr(gr, "sandbox", lambda m: "")
    assert gr.ready("mxn") == ""


def test_ready_no_remote_tree(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: None)
    assert gr.ready("mxn").startswith("no remote_tree command in ") and gr.ready("mxn").endswith("machine.json")


def test_ready_unknown_machine(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: (_ for _ in ()).throw(gr.fr.RemoteError(f"no enabled Herdr machine {m} (herdr machine list)")))
    assert gr.ready("nope") == "no enabled Herdr machine nope (herdr machine list)"


def test_ready_unreachable(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "unreachable: ssh timeout")
    assert gr.ready("down") == "unreachable: ssh timeout"


def test_ready_status_failed(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "herdr machine status failed: timeout")
    assert gr.ready("m") == "herdr machine status failed: timeout"


def test_attempt_round_trip(env_golden):
    row = env_golden.go()
    assert row == {**HOST_ROW, "plugin": PLUGIN, "machine": "mxn"}
    assert (env_golden.out_dir / "golden" / "small-1.patch").read_bytes() == PATCH_GOLDEN
    assert env_golden.start_args == (str(env_golden.src), "abc", [], {".superlite/golden/case.json": json.dumps({**CASE_GOLDEN_REMOTE}).encode("utf-8")},
                              "refs/superlite/golden/small-1-abc123")
    assert env_golden.push_args == ("mxn", str(env_golden.src), "golden/small-1-abc123", "c0ffee", [], 600)
    assert env_golden.run_args == ("mxn", TREE, env_golden.script(), TREE + "/.superlite/golden/attempt.out", "sl:golden small-1")
    assert ("close", "mxn", "w1") in env_golden.calls
    assert ("drop", "mxn", str(env_golden.src), "golden/small-1-abc123") in env_golden.calls
    assert ("drop_ref", env_golden.src, "refs/superlite/golden/small-1-abc123") in env_golden.calls


def test_attempt_no_earlier_flag(env_golden):
    env_golden.go(earlier=())
    assert env_golden.run_args[2] == env_golden.script(earlier="")
    assert "--earlier" not in env_golden.run_args[2]


def test_attempt_test_cmd_rides_along(env_golden):
    (env_golden.src / ".superlite").mkdir()
    (env_golden.src / ".superlite" / "test-cmd.json").write_bytes(b'{"a": 1}')
    env_golden.go()
    assert env_golden.start_args[3][".superlite/test-cmd.json"] == b'{"a": 1}'


def test_attempt_push_error_is_not_run(env_golden):
    env_golden.push_error = gr.fr.RemoteError("mxn unreachable: ssh")
    assert env_golden.go() == not_run("machine mxn: mxn unreachable: ssh")
    assert ("run",) not in env_golden.calls and not [c for c in env_golden.calls if c[0] == "drop"]


def test_attempt_host_exit_is_not_run(env_golden):
    env_golden.results = [(2, "x\ngolden: cannot read case y")]
    assert env_golden.go()["why"] == ["machine mxn: host attempt exit 2: golden: cannot read case y"]
    assert ("close", "mxn", "w1") in env_golden.calls and [c for c in env_golden.calls if c[0] == "drop"]


def test_attempt_abort_is_not_run(env_golden):
    env_golden.results = [None]
    ab = threading.Event()
    ab.set()
    assert env_golden.go(abort=ab)["why"] == ["machine mxn: aborted"]
    assert ("close", "mxn", "w1") in env_golden.calls


def test_attempt_deadline_is_not_run(env_golden, monkeypatch):
    monkeypatch.setattr(gr, "SLACK_S", 0)
    env_golden.results = [None]
    assert env_golden.go(timeout_s=0)["why"] == ["machine mxn: no result within 0 s"]


def test_attempt_read_errors_retried(env_golden):
    err = gr.fr.RemoteError("mxn unreachable: x")
    env_golden.results = [err, err, (0, "ok")]
    assert env_golden.go()["passed"] is True


def test_attempt_read_errors_give_up(env_golden):
    env_golden.results = [gr.fr.RemoteError("mxn unreachable: x")]
    row = env_golden.go()
    assert row["why"] == ["machine mxn: cannot read the host result: mxn unreachable: x"]
    assert len([c for c in env_golden.calls if c == ("result",)]) == gr.READ_TRIES == 5


def test_attempt_row_unreadable_is_not_run(env_golden):
    env_golden.reads[f"{TREE}/.superlite/golden/row.json"] = [b"not json", b""]
    assert env_golden.go()["why"][0].startswith("machine mxn: host row unreadable: ")


def test_attempt_patch_unreadable_warns(env_golden):
    env_golden.reads[f"{TREE}/.superlite/golden/small-1.patch"] = [gr.fr.RemoteError("gone")]
    row = env_golden.go()
    assert row["patch"] == "" and row["warn"][-1] == "no patch saved: cannot read it from mxn: gone"
    assert {k: v for k, v in row.items() if k not in ("patch", "warn")} == {k: v for k, v in {**HOST_ROW, "plugin": PLUGIN, "machine": "mxn"}.items() if k not in ("patch", "warn")}


def test_attempt_patch_bad_name_ignored(env_golden, tmp_path):
    env_golden.reads[f"{TREE}/.superlite/golden/row.json"] = [json.dumps({**HOST_ROW, "patch": "../x.patch"}).encode(), b""]
    row = env_golden.go()
    assert row["patch"] == "" and row["warn"][-1] == "no patch saved: bad name ../x.patch"
    assert not (env_golden.out_dir / "x.patch").exists() and not list((env_golden.out_dir / "golden").glob("*")) if (env_golden.out_dir / "golden").exists() else True


def test_attempt_drop_failure_is_one_stderr_line(env_golden, capsys):
    env_golden.drop_error = gr.fr.RemoteError("busy")
    assert env_golden.go()["passed"] is True
    assert capsys.readouterr().err == "golden: tree golden/small-1-abc123 kept on mxn: busy\n"


def test_plugin_tree_pushed_once_per_label(env_golden):
    env_golden.go()
    env_golden.reads[f"{TREE}/.superlite/golden/row.json"] = [json.dumps(HOST_ROW).encode(), b""]
    env_golden.reads[f"{TREE}/.superlite/golden/small-1.patch"] = [PATCH_GOLDEN, b""]
    env_golden.results = [(0, "ok")]
    env_golden.go()
    assert env_golden.plugin_calls == [("mxn", gr.rw.SUPERLITE_ROOT, 600)]


# --- from test_golden_results_main_925.py ---------------------------------------------------------------------

GREEN = {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": ""}


@pytest.fixture
def checkouts(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q", "-b", "main")
    git(main, "config", "user.email", "t@t")
    git(main, "config", "user.name", "t")
    (main / "README.md").write_text("x\n")
    git(main, "add", ".")
    git(main, "commit", "-qm", "init")
    wt = tmp_path / "wt"
    git(main, "worktree", "add", "-q", "-b", "b1", str(wt))
    return main.resolve(), wt.resolve()


def test_results_file_main_checkout(checkouts):
    main, _ = checkouts
    assert golden.results_file(main) == main / ".superlite" / "golden-results.jsonl"


def test_results_file_linked_worktree_goes_to_main(checkouts):
    main, wt = checkouts
    assert golden.results_file(wt) == main / ".superlite" / "golden-results.jsonl"
    assert golden.results_file(str(wt)) == main / ".superlite" / "golden-results.jsonl"


def test_results_file_outside_git_stays_at_root(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    assert golden.results_file(d) == d.resolve() / ".superlite" / "golden-results.jsonl"


def test_run_from_worktree_keeps_root_for_cases_and_plugin(checkouts, monkeypatch):
    main, wt = checkouts
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    roots, seen = [], []
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: roots.append(Path(root)) or [{**CASE, "id": "large"}])

    def fake_run(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        seen.append((Path(src), Path(out)))
        return [{"case": "large", "passed": True, "why": []}]
    monkeypatch.setattr(golden, "run", fake_run)
    assert golden.main(["run", "--ids", "large", "--root", str(wt)]) == 0
    assert roots == [wt]
    assert seen == [(wt, main / ".superlite" / "golden-results.jsonl")]


def test_run_from_worktree_saves_rows_and_patch_in_main(checkouts, monkeypatch, capsys):
    main, wt = checkouts
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [{**CASE, "base": "abc"}])
    fake = Fake()
    fake.patch = lambda tree, base: "diff --git a/a b/a\n"
    monkeypatch.setattr(golden, "golden_seal", fake)
    monkeypatch.setattr(golden, "hidden_run", lambda case, tree: GREEN)
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (0, "076a39a") if cmd[:2] == ["git", "rev-parse"] else (0, ""))
    assert golden.main(["run", "--ids", "small", "--no-rerun", "--root", str(wt)]) == 0
    rows = [json.loads(x) for x in (main / ".superlite" / "golden-results.jsonl").read_text().splitlines()]
    assert [(r["case"], r["passed"], r["patch"]) for r in rows] == [("small", True, "small-1.patch")]
    assert (main / ".superlite" / "golden" / "small-1.patch").read_text() == "diff --git a/a b/a\n"
    assert not (wt / ".superlite").exists()
    capsys.readouterr()
    assert golden.main(["history", "--root", str(wt)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 1 median lead $3.00 hidden 1.00 (noise from 5 runs)"


def test_history_from_worktree_reads_main(checkouts, capsys):
    main, wt = checkouts
    out = main / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "large", "lead_usd": v}) + "\n" for v in (2.0, 4.0)))
    (wt / ".superlite").mkdir()
    (wt / ".superlite" / "golden-results.jsonl").write_text(json.dumps({"row": "golden", "case": "large", "lead_usd": 9.0}) + "\n")
    assert golden.main(["history", "--root", str(wt)]) == 0
    assert capsys.readouterr().out.strip() == "large: runs 2 median lead $3.00 (noise from 5 runs)"


def test_release_golden_writes_main_results(checkouts, monkeypatch):
    main, wt = checkouts
    monkeypatch.setattr(release.golden_case, "cases", lambda root: [{"id": i} for i in ("small", "typical", "large")])
    seen = []

    def fake_gold(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        seen.append((Path(src), Path(out)))
        return [{"case": c["id"], "passed": True, "why": []} for c in cases]
    monkeypatch.setattr(release.golden, "run", fake_gold)
    assert release._golden(wt, "minor") == 0
    assert seen == [(wt, main / ".superlite" / "golden-results.jsonl")]


# --- from test_golden_sandbox_1633.py -------------------------------------------------------------------------

TREE_GOLDEN = "/h/.maxapp/trees/p"
WHY_SOCAT = "eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"


def test_sandbox_why_forms():
    assert gr.sandbox_why("os Linux\nmissing socat") == WHY_SOCAT
    assert gr.sandbox_why("os Linux\nmissing bwrap\nmissing socat\n").startswith("eval sandbox: bwrap, socat not installed")
    assert gr.sandbox_why("os Darwin\nmissing socat") == ""
    assert gr.sandbox_why("missing socat") == "eval sandbox check failed: the probe printed no OS name"
    assert gr.sandbox_why("os \nmissing socat") == "eval sandbox check failed: the probe printed no OS name"
    assert gr.sandbox_why("os Linux") == ""


def _fake(bin_dir, name, body):
    p = bin_dir / name
    p.write_text(f"#!/bin/sh\n{body}\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


def _wrapper(cwd):  # the wrapper fleet_remote_worker.run_script builds around the script
    return f"( cd {shlex.quote(str(cwd))} && {gr.SANDBOX_PROBE} )"


def _probe(tmp_path, uname_body, cwd=None):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    _fake(b, "uname", uname_body)
    _fake(b, "bwrap", "exit 0")
    env = {k: v for k, v in os.environ.items() if k != "PATH"}
    env["PATH"] = str(b)
    return subprocess.run(["/bin/sh", "-c", _wrapper(cwd or tmp_path)], capture_output=True, text=True, env=env)


def test_probe_shell_cases(tmp_path):
    assert _probe(tmp_path, "echo Linux").stdout == "os Linux\nmissing socat\n"
    assert _probe(tmp_path, "echo Darwin").stdout == "os Darwin\nmissing socat\n"
    assert "os " not in _probe(tmp_path, "echo Linux", cwd=tmp_path / "nope").stdout
    assert "os " not in _probe(tmp_path, "exit 1").stdout


class Fakes:
    def __init__(self, mp, results):
        self.results = list(results)
        self.reads = 0
        self.run_args: tuple = ()
        self.closed = []
        mp.setattr(gr, "_plugin_tree", lambda label: TREE_GOLDEN)
        mp.setattr(gr.rw, "run_script", self.run_script)
        mp.setattr(gr.rw, "script_result", self.script_result)
        mp.setattr(gr.rw, "close_script", lambda label, ws: self.closed.append((label, ws)))
        mp.setattr(gr, "PROBE_POLL_S", 0)

    def run_script(self, *a):
        self.run_args = a
        return "ws1"

    def script_result(self, label, out):
        self.reads += 1
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def test_sandbox_missing_socat(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux\nmissing socat")])
    assert gr.sandbox("mxn") == WHY_SOCAT
    label, cwd, script, out, title = f.run_args
    assert (label, cwd, script, title) == ("mxn", TREE_GOLDEN, gr.SANDBOX_PROBE, "sl:golden probe")
    assert f.closed == [("mxn", "ws1")]


def test_probe_name_is_long_random(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])
    gr.sandbox("mxn")
    assert re.fullmatch(re.escape(f"{TREE_GOLDEN}/.superlite/golden/") + r"probe-[0-9a-f]{32}\.out", f.run_args[3])


def test_sandbox_ok_and_other_os(monkeypatch):
    Fakes(monkeypatch, [(0, "os Linux")])
    assert gr.sandbox("mxn") == ""
    Fakes(monkeypatch, [(0, "os Darwin\nmissing socat")])
    assert gr.sandbox("mxn") == ""


def test_sandbox_polls_until_result(monkeypatch):
    f = Fakes(monkeypatch, [None, None, (0, "os Linux")])
    assert gr.sandbox("mxn") == ""
    assert f.reads == 3


def test_sandbox_reuses_poll(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])
    seen = []

    def poll(label, out, timeout_s, abort, poll_s=None, slack_s=None):
        seen.append((timeout_s, poll_s, slack_s))
        raise gr._NotRun("no result within 120 s")
    monkeypatch.setattr(gr, "_poll", poll)
    assert gr.sandbox("mxn") == "eval sandbox check failed: no result within 120 s"
    assert seen == [(gr.PROBE_S, gr.PROBE_POLL_S, 0)]
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_timeout_closes(monkeypatch):
    f = Fakes(monkeypatch, [None])
    monkeypatch.setattr(gr, "PROBE_S", 0)
    assert gr.sandbox("mxn") == "eval sandbox check failed: no result within 0 s"
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_nonzero_exit(monkeypatch):
    f = Fakes(monkeypatch, [(2, "sh: boom")])
    r = gr.sandbox("mxn")
    assert r.startswith("eval sandbox check failed: ") and "exit 2" in r
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_remote_errors(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])

    def boom(label):
        raise gr.fr.RemoteError("push failed")
    monkeypatch.setattr(gr, "_plugin_tree", boom)
    assert gr.sandbox("mxn") == "eval sandbox check failed: push failed"

    def herdr(*a):
        raise gr.hc.HerdrError("x", "down")
    monkeypatch.setattr(gr, "_plugin_tree", lambda label: TREE_GOLDEN)
    monkeypatch.setattr(gr.rw, "run_script", herdr)
    assert gr.sandbox("mxn").startswith("eval sandbox check failed: ")
    assert f.closed == []


def test_ready_runs_sandbox_last(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "")
    monkeypatch.setattr(gr, "sandbox", lambda m: WHY_SOCAT)
    assert gr.ready("mxn") == WHY_SOCAT
    called = []
    monkeypatch.setattr(gr.fr, "check", lambda m: "unreachable")
    monkeypatch.setattr(gr, "sandbox", lambda m: called.append(m) or "")
    assert gr.ready("mxn") == "unreachable" and called == []


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "")
    f = Fakes(monkeypatch, [(0, "os Linux\nmissing socat")])
    return f


def test_golden_cli_refuses_missing_socat(remote, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [{"id": "small"}])
    ran = []
    monkeypatch.setattr(golden, "run", lambda *a, **k: ran.append(1) or [])
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", str(tmp_path)]) == 2
    assert capsys.readouterr().err.strip() == f"golden: machine mxn: {WHY_SOCAT}"
    assert ran == []


def test_release_cli_refuses_missing_socat(remote, fx, capsys):
    assert go(fx, "minor", "--machine", "mxn") == 2
    assert f"refused: machine mxn: {WHY_SOCAT.split(' not')[0]} not installed" in capsys.readouterr().err
    assert fx["golden"] == [] and _no_publish(fx)


# --- from test_golden_seal.py ---------------------------------------------------------------------------------

ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git_golden(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def _gh_folder_gone():  # tests that reach _env leave no golden-gh-* folder in the system temp folder
    yield
    gs.drop_gh()


@pytest.fixture
def _abort_clear_golden():
    yield
    gs.ABORT.clear()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    git_golden(r, "init", "-q", "-b", "trunk")
    git_golden(r, "config", "user.email", "a@b.c")
    git_golden(r, "config", "user.name", "t")
    (r / "a.txt").write_text("1")
    git_golden(r, "add", "-A")
    git_golden(r, "commit", "-q", "-m", "base")
    base = git_golden(r, "rev-parse", "HEAD")
    (r / "a.txt").write_text("2")
    git_golden(r, "commit", "-qam", "later")
    return r, base


def case_for_golden(base):
    return {"id": "small", "topic": "golden-small", "base": base, "issues": [{"number": 866, "title": "t", "body": "b"}]}


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_no_remote(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    assert c == tmp_path / "w" / "small"
    assert git_golden(c, "remote") == ""
    assert git_golden(c, "rev-parse", "HEAD") == base
    assert git_golden(c, "branch", "--show-current") == "main"


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_existing_dir(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    (c / "junk.txt").write_text("x")
    c2 = gs.seal(case_for_golden(base), r, tmp_path / "w")
    assert c2 == c and not (c / "junk.txt").exists()


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_state(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    d = json.loads((c / ".superlite" / "backlog.json").read_text())
    assert d["repo"] == "" and d["approved_ship"] is None
    assert d["sealed"] == {"issue_dir": str(c / ".superlite" / "golden" / "issues")}
    assert d["titles"] == {"866": "t"}
    assert d["batches"] == [{"id": "B1", "topic": "golden-small", "issues": [866], "state": "planned", "files": []}]


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_issue_files(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    t = (c / ".superlite" / "golden" / "issues" / "866.md").read_text()
    assert t.startswith("# t\n") and "b" in t


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_copies_test_cmd(repo, tmp_path):
    r, base = repo
    (r / ".superlite").mkdir()
    (r / ".superlite" / "test-cmd.json").write_text('{"cmd": "x"}')
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    assert (c / ".superlite" / "test-cmd.json").read_text() == '{"cmd": "x"}'


BATCH_GOLDEN = {"id": "B1", "topic": "golden-small", "issues": [866], "files": []}
CTX = {"sl": "/p/sl", "backlog_md": "/p/backlog.md", "repo": "", "approved": None, "titles": {"866": "t"}, "summaries": [], "resume": False}


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_brief_frozen_issues():
    t = bb.lead_brief(BATCH_GOLDEN, {**CTX, "issue_dir": "/c/issues"})
    assert "Issues (sealed run without GitHub: read each issue from /c/issues/<n>.md; gh does not work here):" in t
    assert "gh issue view" not in t and "Ship: NOT approved" in t


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_brief_unchanged_without_issue_dir():
    t = bb.lead_brief(BATCH_GOLDEN, CTX)
    assert "gh issue view" in t and "sealed run" not in t
    assert bb.lead_brief(BATCH_GOLDEN, {**CTX, "issue_dir": None}) == t


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_start_unsealed_still_refused(bk, capsys):
    put(bk, b("B1", ["a.py"]), approved=None)
    assert run(capsys, "start") == (2, "BLOCKED: no ship approval yet (sl backlog decide --print)\n")


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_start_sealed_passes_gate(bk, capsys, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", types.SimpleNamespace(lead_brief=lambda batch, ctx: seen.append(ctx.get("issue_dir")) or "brief", pick_summaries=lambda batch, shipped: ([], 0)))
    put(bk, b("B1", ["a.py"]), approved=None)
    issues = bk.root / ".superlite" / "golden" / "issues"
    bs.update(bs.path(bk.root), lambda d: d.update({"sealed": {"issue_dir": str(issues)}}))
    rc, out = run(capsys, "start")
    assert rc == 0 and "no ship approval" not in out and "B1 running lead=W1" in out
    assert seen == [str(issues)]


def fake(monkeypatch, rc, out, calls=None, kws=None):
    def _run(cmd, cwd=None, timeout=None, **kw):
        if calls is not None:
            calls.append((cmd, cwd, timeout))
        if kws is not None:
            kws.append(kw)
        return rc, out
    monkeypatch.setattr(gs, "_run", _run)


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_start_parses(monkeypatch, tmp_path):
    line = "B1 running lead=W1 worktree=/t/small/.claude/worktrees/superlite-b1-golden-small"
    calls = []
    fake(monkeypatch, 0, line, calls)
    assert gs.start(tmp_path) == {"ok": True, "lead": "W1", "out": line}
    assert calls[0][0][-2:] == ["start", "B1"] and calls[0][1] == tmp_path
    gs.start(tmp_path, "C")
    assert calls[1][0][-2:] == ["--config", "C"]
    fake(monkeypatch, 2, "BLOCKED: B1 lead did not start")
    assert gs.start(tmp_path) == {"ok": False, "lead": None, "out": "BLOCKED: B1 lead did not start"}


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_wait_parses(monkeypatch, tmp_path):
    calls = []
    fake(monkeypatch, 0, "B1 parked: BLOCKED (ship not approved)", calls)
    assert gs.wait(tmp_path) == {"state": "parked", "reason": "BLOCKED (ship not approved)"}
    assert calls[0][0][-3:] == ["wait", "--timeout", "5400"]
    fake(monkeypatch, 0, "TIMEOUT")
    assert gs.wait(tmp_path, 1) == {"state": "timeout", "reason": ""}
    fake(monkeypatch, 124, "timeout")
    assert gs.wait(tmp_path, 1)["state"] == "timeout"
    fake(monkeypatch, 0, "B1 needs_decision question=Which?")
    assert gs.wait(tmp_path) == {"state": "needs_decision", "reason": "Which?"}


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_row_last_batch_row(tmp_path):
    assert gs.row(tmp_path) is None
    sd = tmp_path / ".superlite"
    sd.mkdir()
    rows = [{"row": "batch", "batch": "B1", "n": 1}, {"row": "other"}, {"row": "batch", "batch": "B1", "n": 2}]
    (sd / "batch-costs.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\nnot json\n")
    assert gs.row(tmp_path)["n"] == 2


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_worktree_from_state(tmp_path):
    assert gs.worktree(tmp_path) is None
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "backlog.json").write_text(json.dumps({"batches": [{"id": "B1", "worktree": "/t/wt"}]}))
    assert gs.worktree(tmp_path) == Path("/t/wt")


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_cleanup_missing_dir(monkeypatch, tmp_path):
    calls = []
    fake(monkeypatch, 0, "", calls)
    gs.cleanup(tmp_path / "gone")
    assert calls == []


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_cleanup_removes(monkeypatch, tmp_path):
    calls = []
    fake(monkeypatch, 0, "", calls)
    (tmp_path / "c").mkdir()
    gs.cleanup(tmp_path / "c")
    assert not (tmp_path / "c").exists() and calls[0][0][-4:-2] == ["stop", "--all"] and calls[0][0][-5] == "fleet"
    assert calls[0][0][-2:] == ["--plan", str(tmp_path / "c" / ".superlite")]


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_scrubs_later_history(repo, tmp_path):
    r, base = repo
    later = git_golden(r, "rev-parse", "HEAD")
    git_golden(r, "tag", "v-later")
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    assert git_golden(c, "for-each-ref", "--format=%(refname)") == "refs/heads/main"
    assert subprocess.run(["git", "cat-file", "-e", later], cwd=c, env=ENV).returncode != 0


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_run_env_drops_caller_state(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_STATE_DIR", "/main/.superlite")
    monkeypatch.setenv("GH_TOKEN", "x")
    monkeypatch.setenv("KEEP_ME", "1")
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw["env"])
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(gs.subprocess, "run", fake_run)
    gs._run(["true"], cwd=tmp_path)
    assert "SUPERLITE_STATE_DIR" not in seen and "GH_TOKEN" not in seen and seen["KEEP_ME"] == "1"


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_run_env_has_no_gh_login(monkeypatch, tmp_path):
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_HOST"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("GH_CONFIG_DIR", "/home/me/.config/gh")
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw["env"])
        seen["_existed_empty"] = Path(kw["env"]["GH_CONFIG_DIR"]).is_dir() and not any(Path(kw["env"]["GH_CONFIG_DIR"]).iterdir())
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(gs.subprocess, "run", fake_run)
    gs._run(["true"], cwd=tmp_path)
    gone = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_HOST")
    assert not any(k in seen for k in gone)
    assert seen["GH_CONFIG_DIR"] != "/home/me/.config/gh" and seen["_existed_empty"]
    gs.drop_gh()
    assert not Path(seen["GH_CONFIG_DIR"]).exists()


# (#1463)
@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_run_env_drops_main_session(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "main-sid")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "main-cc")
    monkeypatch.setenv("CLAUDE_PID", "4242")
    monkeypatch.setenv("KEEP_ME", "1")
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw["env"])
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(gs.subprocess, "run", fake_run)
    gs._run(["true"], cwd=tmp_path)
    assert not any(k in seen for k in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"))
    assert seen["KEEP_ME"] == "1"


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_clone_tools_see_no_session_of_main(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "main-sid")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "main-cc")
    monkeypatch.setenv("CLAUDE_PID", "4242")
    code = (f"import sys, json; sys.path.insert(0, {str(SCRIPTS.parents[2] / 'src')!r}); from superlite.core import state; from superlite.fleet import state as fleet_state; "
            "print(json.dumps({'sid': state.session_id(), 'owner': fleet_state.owner()}))")
    rc, out = gs._run([sys.executable, "-c", code], cwd=tmp_path)
    assert rc == 0, out
    assert json.loads(out.splitlines()[-1]) == {"sid": None, "owner": {}}


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_lead_cost_live(monkeypatch, tmp_path):
    assert gs.lead_cost(tmp_path) == 0.0
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "backlog.json").write_text(json.dumps({"batches": [{"id": "B1", "lead": "W1"}]}))
    monkeypatch.setattr("superlite.metrics.cost.build_row", lambda root, batch, end: {"lead": {"cost_usd": 2.5}} if batch["id"] == "B1" else {})
    assert gs.lead_cost(tmp_path) == 2.5


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_run_output_not_utf8_does_not_raise_golden():
    code, out = gs._run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xff\\xfeb')"])
    assert code == 0 and out.startswith("a") and out.endswith("b")


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_gh_config_folder_goes_at_the_end(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(gs.tempfile, "tempdir", None)
    monkeypatch.setattr(gs, "_GH_DIR", [])
    monkeypatch.setattr(gs, "_EXIT", [])
    registered = []
    monkeypatch.setattr(gs.atexit, "register", lambda fn, *a: registered.append(fn))
    d = Path(gs._env()["GH_CONFIG_DIR"])
    assert d.is_dir() and d.parent == tmp_path
    assert registered == [gs.drop_gh]  # removed at exit as well, once per process
    gs._env()
    assert registered == [gs.drop_gh]
    gs.cleanup(tmp_path / "gone")  # one folder per process: a cleanup keeps it
    fake(monkeypatch, 0, "")
    (tmp_path / "c").mkdir()
    gs.cleanup(tmp_path / "c")
    assert d.is_dir()
    gs.drop_gh()
    assert not d.exists() and list(tmp_path.glob("golden-gh-*")) == []
    d2 = Path(gs._env()["GH_CONFIG_DIR"])
    assert d2.is_dir()
    registered[0]()  # the exit hook
    assert not d2.exists()


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_patch_names_changed_and_new_files(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    (c / "a.txt").write_text("changed")
    (c / "new.txt").write_text("fresh")
    (c / ".superlite" / "state.json").write_text("{}")
    git_golden(c, "config", "user.email", "a@b.c")
    out = gs.patch(c, base)
    assert "a/a.txt" in out and "changed" in out and "new.txt" in out and "fresh" in out
    assert ".superlite" not in out
    assert git_golden(c, "status", "--porcelain", "--", "new.txt").startswith("??")  # the clone's own index stays untouched


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_patch_of_a_linked_worktree(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    git_golden(c, "config", "user.email", "a@b.c")
    git_golden(c, "config", "user.name", "t")
    wt = tmp_path / "linked"
    git_golden(c, "worktree", "add", "--detach", str(wt), base)
    (wt / "a.txt").write_text("changed")
    (wt / "new.txt").write_text("fresh")
    (wt / ".superlite").mkdir()
    (wt / ".superlite" / "state.json").write_text("{}")
    out = gs.patch(wt, base)
    assert "a/a.txt" in out and "changed" in out and "new.txt" in out and "fresh" in out
    assert ".superlite" not in out


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
@pytest.mark.parametrize("ignored", [True, False])
def test_patch_keeps_superlite_out_ignored_or_not(repo, tmp_path, ignored):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    git_golden(c, "config", "user.email", "a@b.c")
    git_golden(c, "config", "user.name", "t")
    wt = tmp_path / "linked"
    git_golden(c, "worktree", "add", "--detach", str(wt), base)
    if ignored:  # commit_task lists .superlite in the common dir's info/exclude
        common = Path(git_golden(wt, "rev-parse", "--git-common-dir"))
        common = common if common.is_absolute() else wt / common
        (common / "info").mkdir(exist_ok=True)
        with (common / "info" / "exclude").open("a") as f:
            f.write(".superlite\n")
    (wt / "a.txt").write_text("changed")
    (wt / "new.txt").write_text("fresh")
    (wt / ".superlite").mkdir()
    (wt / ".superlite" / "x.json").write_text("{}")
    out = gs.patch(wt, base)
    assert "a/a.txt" in out and "changed" in out and "new.txt" in out and "fresh" in out
    assert ".superlite" not in out


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_patch_error_names_the_failed_git_step(tmp_path):
    assert gs.patch(tmp_path / "missing", "deadbeef") == ""
    assert gs.patch_error(tmp_path / "missing")
    (tmp_path / "plain").mkdir()
    assert gs.patch(tmp_path / "plain", "deadbeef") == ""
    assert gs.patch_error(tmp_path / "plain").strip()


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_patch_git_failure_gives_empty_string(tmp_path):
    assert gs.patch(tmp_path / "missing", "deadbeef") == ""
    (tmp_path / "plain").mkdir()
    assert gs.patch(tmp_path / "plain", "deadbeef") == ""


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_patch_capped_at_two_mb(repo, tmp_path):
    r, base = repo
    c = gs.seal(case_for_golden(base), r, tmp_path / "w")
    (c / "big.txt").write_text("y" * 3_000_000)
    out = gs.patch(c, base)
    assert len(out.encode()) <= 2 * 1024 * 1024 + 10 and out.rstrip().endswith("... cut")


def _lead_wt(tmp_path, summaries):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    clone = tmp_path / "clone"
    (clone / ".superlite").mkdir(parents=True)
    (clone / ".superlite" / "backlog.json").write_text(json.dumps({"batches": [{"id": "B1", "worktree": str(wt)}]}))
    for i, (name, data) in enumerate(summaries):
        f = wt / ".superlite" / name
        f.write_text(json.dumps(data) if isinstance(data, dict) else data)
        os.utime(f, (1000 + i, 1000 + i))
    return clone


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_suite_reads_newest_full_summary(tmp_path):
    clone = _lead_wt(tmp_path, [
        ("test-summary-a.json", {"mode": "full", "passed": 5, "failed": 1}),
        ("test-summary-b.json", {"mode": "full", "passed": 9, "failed": 0, "seconds": 3}),
        ("test-summary.json", {"mode": "fast", "passed": 1, "failed": 0}),
        ("test-summary-c.json", "{torn"),
    ])
    assert gs.suite(clone) == {"passed": 9, "failed": 0}


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_suite_none_without_full_summary(tmp_path):
    assert gs.suite(tmp_path / "nowhere") is None
    clone = _lead_wt(tmp_path, [("test-summary.json", {"mode": "fast", "passed": 1, "failed": 0}),
                                ("test-summary-x.json", {"mode": "recorded", "passed": 1, "failed": 0})])
    assert gs.suite(clone) is None


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_suite_finds_archived_run_summary(tmp_path):
    clone = _lead_wt(tmp_path, [("test-summary.json", {"mode": "fast", "passed": 1, "failed": 0})])
    arch = clone / ".superlite" / "runs" / "x"
    arch.mkdir(parents=True)
    f = arch / "test-summary-old.json"
    f.write_text(json.dumps({"mode": "full", "passed": 7, "failed": 0}))
    os.utime(f, (500, 500))  # older than the newer fast summary in the worktree
    assert gs.suite(clone) == {"passed": 7, "failed": 0}
    newer = clone / ".superlite" / "runs" / "y"
    newer.mkdir()
    g = newer / "test-summary-new.json"
    g.write_text(json.dumps({"mode": "full", "passed": 8, "failed": 2}))
    os.utime(g, (2000, 2000))
    assert gs.suite(clone) == {"passed": 8, "failed": 2}


# (#1049)
@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_seal_leaves_the_gh_keychain_login_readable(monkeypatch, tmp_path):
    """Max's decision on #1049: a sealed golden run keeps the macOS keychain login readable to `gh auth token`.
    The seal is an empty GH_CONFIG_DIR plus empty token variables (gh treats "" as unset), never an invalid token."""
    from superlite.fleet import cli as fleet
    for k in fleet.GH_TOKENS:
        monkeypatch.delenv(k, raising=False)
    env = gs._env()
    assert not any(k in env for k in fleet.GH_TOKENS) and Path(env["GH_CONFIG_DIR"]).is_dir()
    assert fleet.gh_seal_env(env) == {**{k: "" for k in fleet.GH_TOKENS}, "GH_CONFIG_DIR": env["GH_CONFIG_DIR"],
                                     "SUPERLITE_FEEDBACK_FILING": "off"}
    assert fleet.gh_seal_env({"HOME": "/u"}) == {}
    gs.drop_gh()


# (#1489)
@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_gh_folder_one_per_process_1489(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(gs.tempfile, "tempdir", None)
    monkeypatch.setattr(gs, "_GH_DIR", [])
    monkeypatch.setattr(gs, "_EXIT", [])
    registered, seen = [], []
    monkeypatch.setattr(gs.atexit, "register", lambda fn, *a: registered.append(fn))
    mkdtemp = gs.tempfile.mkdtemp

    def slow(*a, **kw):
        time.sleep(0.05)
        return mkdtemp(*a, **kw)
    monkeypatch.setattr(gs.tempfile, "mkdtemp", slow)
    barrier = threading.Barrier(8)

    def go():
        barrier.wait(timeout=10)
        seen.append(gs._env()["GH_CONFIG_DIR"])
    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(seen) == 8 and len(set(seen)) == 1
    assert len(list(tmp_path.glob("golden-gh-*"))) == 1
    assert registered == [gs.drop_gh]


def _gone(pid):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_call_stops_the_whole_group_1489(tmp_path):
    pidfile = tmp_path / "pid"
    ev = threading.Event()

    def arm():
        end = time.monotonic() + 1
        while time.monotonic() < end and not (pidfile.exists() and pidfile.read_text().strip()):
            time.sleep(0.02)
        ev.set()
    timer = threading.Timer(0, arm)
    timer.start()
    t0 = time.monotonic()
    got = gs.call(["sh", "-c", f"sleep 60 & echo $! > '{pidfile}'; sleep 60"], stop=ev)
    timer.join()
    assert got == (130, "stopped") and time.monotonic() - t0 < 10
    assert _gone(int(pidfile.read_text()))


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_call_stop_set_before_start_1489(tmp_path):
    ev = threading.Event()
    ev.set()
    assert gs.call(["touch", str(tmp_path / "f")], stop=ev) == (130, "stopped")
    assert not (tmp_path / "f").exists()


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_call_with_stop_timeout_and_output_1489(tmp_path):
    ev = threading.Event()
    assert gs.call([sys.executable, "-c", "print('a')"], stop=ev) == (0, "a")
    t0 = time.monotonic()
    assert gs.call(["sleep", "60"], timeout=0.5, stop=ev) == (124, "timeout")
    assert time.monotonic() - t0 < 10
    assert gs.call([str(tmp_path / "missing")], stop=ev)[0] == 127
    assert gs.call([str(tmp_path / "missing")])[0] == 127


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_call_interrupt_ends_the_command_1489(monkeypatch):
    real = subprocess.Popen.communicate
    procs = []

    def communicate(self, *a, **kw):
        if not procs:
            procs.append(self)
            raise KeyboardInterrupt
        return real(self, *a, **kw)
    monkeypatch.setattr(subprocess.Popen, "communicate", communicate)
    with pytest.raises(KeyboardInterrupt):
        gs.call(["sleep", "60"], stop=threading.Event())
    assert procs[0].poll() is not None


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_start_and_wait_stop_on_abort_1489(monkeypatch, tmp_path):
    kws = []
    fake(monkeypatch, 130, "stopped", kws=kws)
    assert gs.wait(tmp_path) == {"state": "timeout", "reason": "stopped"}
    assert gs.start(tmp_path) == {"ok": False, "lead": None, "out": "stopped"}
    assert [k.get("stop") for k in kws] == [gs.ABORT, gs.ABORT]


def _stops(monkeypatch, results):
    calls = []

    def _run(cmd, cwd=None, timeout=None, stop=None, detach=False):
        calls.append((cmd[-4:], cwd, detach))
        return results.pop(0) if results else (0, "")
    monkeypatch.setattr(gs, "_run", _run)
    return calls


def _stop_of(d):
    return ["stop", "--all", "--plan", str(d / ".superlite")]


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_cleanup_stops_the_fleets_of_the_worktrees_1489(monkeypatch, tmp_path):
    c = tmp_path / "c"
    wts = [c / ".claude" / "worktrees" / n for n in ("w1", "w2", "w3")]
    for w in wts:
        (w / ".superlite").mkdir(parents=True)
    for w in (wts[0], wts[2]):
        (w / ".superlite" / "fleet.json").write_text("{}")
    calls = _stops(monkeypatch, [])
    gs.cleanup(c)
    assert calls == [(_stop_of(d), c, True) for d in (c, wts[0], wts[2])]
    assert not c.exists()


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
@pytest.mark.parametrize("first,runs", [((124, "timeout"), 2), ((0, ""), 1)])
def test_cleanup_stops_the_clone_again_after_a_failure_1489(monkeypatch, tmp_path, first, runs):
    c = tmp_path / "c"
    w = c / ".claude" / "worktrees" / "w1"
    (w / ".superlite").mkdir(parents=True)
    (w / ".superlite" / "fleet.json").write_text("{}")
    calls = _stops(monkeypatch, [first])
    gs.cleanup(c)
    want = [_stop_of(c), _stop_of(w)] + ([_stop_of(c)] if runs == 2 else [])
    assert [x[0] for x in calls] == want


@pytest.mark.usefixtures("_env", "_gh_folder_gone", "_abort_clear_golden")
def test_sealed_env_turns_feedback_filing_off(monkeypatch):
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    assert gs._env()["SUPERLITE_FEEDBACK_FILING"] == "off"


# --- from test_golden_seal_base_patch_1681.py -----------------------------------------------------------------

@pytest.fixture
def _env_golden(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR",
              "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    yield
    gs.drop_gh()


def case_for_golden_seal(base, **extra):
    return {"id": "small", "topic": "golden-small", "base": base,
            "issues": [{"number": 866, "title": "t", "body": "b"}], **extra}


@pytest.fixture
def bp(repo, tmp_path):
    r, base = repo
    s = tmp_path / "scratch"
    git_golden(tmp_path, "clone", "-q", str(r), str(s))
    git_golden(s, "checkout", "-q", base)
    (s / "a.txt").write_text("9")
    return git_golden(s, "diff") + "\n"


@pytest.mark.usefixtures("_env_golden")
def test_seal_applies_and_commits_base_patch(repo, bp, tmp_path):
    r, base = repo
    case = case_for_golden_seal(base, base_patch=bp)
    c = gs.seal(case, r, tmp_path / "w")
    assert git_golden(c, "rev-parse", "HEAD^") == base
    assert (c / "a.txt").read_text() == "9"
    assert git_golden(c, "log", "-1", "--format=%s") == "golden base patch"
    subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=c, env=ENV, check=True)
    assert git_golden(c, "for-each-ref", "--format=%(refname)") == "refs/heads/main"
    assert gs.sealed_base(c, case) == git_golden(c, "rev-parse", "HEAD")


@pytest.mark.usefixtures("_env_golden")
def test_seal_without_base_patch_keeps_base(repo, tmp_path):
    r, base = repo
    case = case_for_golden_seal(base)
    c = gs.seal(case, r, tmp_path / "w")
    assert git_golden(c, "rev-parse", "HEAD") == base
    assert gs.sealed_base(c, case) == base


@pytest.mark.usefixtures("_env_golden")
def test_patch_against_sealed_base_leaves_base_patch_out(repo, bp, tmp_path):
    r, base = repo
    case = case_for_golden_seal(base, base_patch=bp)
    c = gs.seal(case, r, tmp_path / "w")
    (c / "b.txt").write_text("x")
    out = gs.patch(c, gs.sealed_base(c, case))
    assert "b.txt" in out and "a.txt" not in out
    assert "a.txt" in gs.patch(c, base)


@pytest.mark.usefixtures("_env_golden")
def test_seal_refuses_a_base_patch_that_does_not_apply(repo, tmp_path):
    r, base = repo
    bad = ("diff --git a/missing.txt b/missing.txt\n--- a/missing.txt\n+++ b/missing.txt\n"
           "@@ -1 +1 @@\n-1\n+2\n")
    with pytest.raises(RuntimeError, match="^git apply"):
        gs.seal(case_for_golden_seal(base, base_patch=bad), r, tmp_path / "w")
    assert not (tmp_path / "w" / "small").exists()


@pytest.mark.usefixtures("_env_golden")
def test_sealed_base_falls_back_on_a_bad_file(repo, tmp_path):
    r, base = repo
    case = case_for_golden_seal(base)
    c = gs.seal(case, r, tmp_path / "w")
    f = c / ".superlite" / "golden" / "base"
    f.write_text("junk\n")
    assert gs.sealed_base(c, case) == base
    f.unlink()
    assert gs.sealed_base(c, case) == base


@pytest.mark.usefixtures("_env_golden")
def test_seal_ignores_global_hooks_and_signing(repo, bp, tmp_path, monkeypatch):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    marker = tmp_path / "marker"
    for h in ("pre-commit", "commit-msg"):
        f = hooks / h
        f.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
        f.chmod(0o755)
    cfg = tmp_path / "gitconfig"
    cfg.write_text(f"[commit]\n\tgpgsign = true\n[user]\n\tsigningkey = none\n[core]\n\thooksPath = {hooks}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    r, base = repo
    c = gs.seal(case_for_golden_seal(base, base_patch=bp), r, tmp_path / "w")
    assert not marker.exists()
    assert git_golden(c, "log", "-1", "--format=%G?") == "N"


# --- from test_release_bench_core9.py -------------------------------------------------------------------------

def sl(fx):
    return str(Path(fx["root"]) / "skills/subagent-driven-development/scripts/sl")


def bench(fx, sub=None):
    return [c for c in fx["cmds"] if c[:2] == [sl(fx), "bench"] and (sub is None or c[2] == sub)]


def test_bench_before_golden(fx, monkeypatch):
    real = release.golden.run
    monkeypatch.setattr(release.golden, "run", lambda *a, **k: fx["cmds"].append(["GOLDEN"]) or real(*a, **k))
    assert go(fx, "minor") == 0
    i = lambda c: fx["cmds"].index(c)  # noqa: E731
    run = [sl(fx), "bench", "run", "--tier", "release", "--reps", "3", "--resume"]
    assert i(run) < i([sl(fx), "bench", "gate", "--run", "r1"]) < i(["GOLDEN"])


def test_bench_run_is_live(fx):
    assert go(fx, "minor") == 0
    assert fx["live"] == [("run", True), ("gate", False), ("baseline", False)]


def test_run_live_inherits_stderr(monkeypatch, capfd):
    monkeypatch.setenv("GIT_DIR", "/nope")
    code = "import os,sys; print('out'); print('err', file=sys.stderr); print('GIT_DIR' in os.environ); sys.exit(3)"
    rc, out = release._run([sys.executable, "-c", code], live=True)
    assert rc == 3 and out.splitlines() == ["out", "False"]
    assert "err" in capfd.readouterr().err


def test_bench_step_uses_the_root_launcher(fx):
    assert go(fx, "minor") == 0
    own = tools.SL  # this checkout's launcher
    assert sl(fx) != own
    assert [c[2] for c in bench(fx)] == ["run", "gate", "baseline"]
    assert not [c for c in fx["cmds"] if c[:2] == [own, "bench"]]


def test_bench_unit(fx):
    assert release._bench(Path(fx["root"]), False, None, False) == (0, "r1")


def test_same_run_id_newer_run(fx, tmp_path):
    runs = tmp_path / "home" / "bench" / "runs"
    runs.mkdir(parents=True)
    (runs / "r2.json").write_text("{}")
    assert go(fx, "minor") == 0
    assert [c[-1] for c in bench(fx, "gate")] == ["r1"] and bench(fx, "baseline")[0][-2:] == ["--run", "r1"]


def test_alarm_exit_4(fx, capsys):
    fx["gate"] = 1
    assert go(fx, "minor") == 4
    err = capsys.readouterr().err
    assert "r1" in err and "--bench-run r1 --accept-flags" in err
    assert fx["golden"] == [] and _no_publish(fx)


def accepting(cmd):
    return 0 if "--accept" in cmd else 1


def test_accept_flags_alone_stops(fx):
    fx["gate"] = accepting
    assert go(fx, "minor", "--accept-flags") == 4
    assert "--accept" not in bench(fx, "gate")[0]


def test_accept_with_bench_run_passes(fx):
    fx["gate"] = accepting
    assert go(fx, "minor", "--accept-flags", "--bench-run", "r1") == 0
    assert "--accept" in bench(fx, "gate")[0]


def test_bench_run_runs_no_trial(fx):
    assert go(fx, "minor", "--bench-run", "r7") == 0
    assert not bench(fx, "run") and bench(fx, "gate")[0][-2:] == ["--run", "r7"]
    assert bench(fx, "baseline")[0][-2:] == ["--run", "r7"]


def test_bench_run_other_revision_refused(fx):
    fx["gate"] = 3
    assert go(fx, "minor", "--bench-run", "r7") == 2
    assert fx["golden"] == [] and _no_publish(fx)


def test_runner_cannot_start_refused(fx):
    fx["bench_run"] = (3, "")
    assert go(fx, "minor") == 2
    assert fx["golden"] == []


def test_patch_runs_no_bench(fx):
    assert go(fx, "patch") == 2
    assert not bench(fx)


def test_dry_run_no_baseline(fx):
    assert go(fx, "minor", "--dry-run") == 0
    assert bench(fx, "run") and bench(fx, "gate") and not bench(fx, "baseline")


def test_no_golden_skips_bench(fx):
    assert go(fx, "minor", "--dry-run", "--no-golden") == 0
    assert not bench(fx)


def test_ctrl_c_130(fx, monkeypatch):
    orig = release._run

    def stop(cmd, *a, **k):
        if cmd[1:3] == ["bench", "run"]:
            raise KeyboardInterrupt
        return orig(cmd, *a, **k)

    monkeypatch.setattr(release, "_run", stop)
    assert go(fx, "minor") == 130
    assert fx["golden"] == [] and not bench(fx, "baseline") and _no_publish(fx)


def test_baseline_added_before_commit(fx):
    assert go(fx, "minor") == 0
    c = fx["cmds"]
    add = ["git", "add", "bench/capabilities/baseline.json"]
    assert c.index(bench(fx, "baseline")[0]) < c.index(add) < c.index(["git", "commit", "-am", "Release v1.6.0"])


def test_baseline_failure_exit_3(fx):
    fx["baseline"] = 1
    assert go(fx, "minor") == 3
    assert not kinds(fx, "git", "commit")


def test_moved_after_bench_exit_2(fx, capsys):
    fx["count"] = "0\t1\n"
    assert go(fx, "minor") == 2
    assert bench(fx, "run") and _no_publish(fx)


def test_docs_step():
    doc = (SCRIPTS.parents[2] / "docs" / "release.md").read_text()
    assert "3. Bench: `sl bench run --tier release --reps 3 --resume`" in doc
    assert "`--bench-run" in doc
