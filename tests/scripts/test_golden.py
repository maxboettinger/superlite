# tests/scripts/test_golden.py
import json, os, subprocess, sys, threading, time, types
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden  # noqa: E402

ROW = {"lead": {"cost_usd": 3.0, "turns": 60, "wall_s": 1800}, "workers_total": {"cost_usd": 0.5},
       "tests": {"full": 1}, "grade": {"tasks": 1, "final_rounds": 1}}
HIDDEN = {"exit": 0, "passed": 3, "failed": 0, "skipped": 0, "errors": 0}
SUITE = {"passed": 10, "failed": 0}
FACTS = {"state": "parked", "reason": "BLOCKED (ship not approved)", "hidden": HIDDEN, "suite": SUITE, "row": ROW}
CASE = {"id": "small", "baseline": {"lead_usd": 3.1, "lead_turns": 60}, "test_cmd": "pytest -q",
        "hidden_tests": [{"path": "tests/t.py", "text": "x"}]}


@pytest.fixture(autouse=True)
def _abort_clear():
    yield
    golden.ABORT.clear()


def facts(**kw):
    return {**FACTS, **kw}


def row_with(**kw):
    return {**ROW, **kw}


def test_score_examples():
    assert golden.score(CASE, FACTS) == {"passed": True, "why": [], "warn": [], "lead_usd": 3.0, "total_usd": 3.5,
                                         "lead_turns": 60, "wall_min": 30.0, "hidden_share": 1.0, "suite": SUITE}
    red = {"exit": 1, "passed": 3, "failed": 2, "skipped": 0, "errors": 1}
    r = golden.score(CASE, facts(hidden=red))
    assert r["passed"] is True and r["why"] == [] and r["hidden_share"] == 0.5


def test_score_suite_red_fails():
    r = golden.score(CASE, facts(suite={"passed": 9, "failed": 1}))
    assert r["passed"] is False and r["why"] == ["suite red"]


@pytest.mark.parametrize("suite", [None, {"passed": 0, "failed": 0}])
def test_score_no_green_full_suite_fails(suite):
    r = golden.score(CASE, facts(suite=suite))
    assert r["passed"] is False and r["why"] == ["no green full suite run"]


def test_hidden_share_computed():
    assert golden.hidden_share({"passed": 3, "failed": 2, "errors": 1}) == 0.5
    assert golden.hidden_share({"passed": 0, "failed": 0, "errors": 0}) == 0.0
    assert golden.hidden_share({"passed": 1, "failed": 2, "errors": 0}) == 0.33
    assert golden.hidden_share(None) == 0.0


def test_score_warns_on_share_drop():
    low = {"exit": 1, "passed": 1, "failed": 3, "skipped": 0, "errors": 0}
    r = golden.score(CASE, facts(hidden=low, earlier=[0.75, 1.0]))
    assert r["passed"] is True and r["warn"] == ["hidden tests 0.25 below earlier runs (lowest 0.75)"]
    assert golden.score(CASE, facts(hidden=low, earlier=[]))["warn"] == []
    assert golden.score(CASE, facts(hidden=low, earlier=[0.25, 1.0]))["warn"] == []


def test_score_no_row():
    r = golden.score(CASE, facts(row=None))
    assert r["passed"] is False and r["why"] == ["no cost row"]


def test_score_timeout():
    r = golden.score(CASE, facts(state="timeout", reason="", hidden=None, suite=None))
    assert r["passed"] is False and r["why"] == ["timeout"]


def test_score_other_block():
    r = golden.score(CASE, facts(reason="BLOCKED: tests red"))
    assert r["why"] == ["lead ended: BLOCKED: tests red"]


def test_score_process_facts():
    r = golden.score(CASE, facts(row=row_with(grade={"tasks": 0, "final_rounds": 0}, tests={"full": 0})))
    assert r["why"] == ["no plan tasks", "no final review", "suite never ran"]


def test_score_warns():
    r = golden.score(CASE, facts(row=row_with(lead={"cost_usd": 7.0, "turns": 130, "wall_s": 60})))
    assert r["passed"] is True
    assert r["warn"] == ["lead cost 7.00 above 2x baseline 3.10", "lead turns 130 above 2x baseline 60"]
    assert golden.score({"id": "x"}, facts(row=row_with(lead={"cost_usd": 70, "turns": 900, "wall_s": 1})))["warn"] == []


def test_hidden_check(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (calls.append((cmd, cwd)) or (0, "1 passed in 0.1s")))
    assert golden.hidden_ok(CASE, tmp_path) is True
    assert (tmp_path / "tests/t.py").read_text() == "x"
    assert calls == [(["pytest", "-q", "tests/t.py"], tmp_path)]
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (1, "red"))
    assert golden.hidden_ok(CASE, tmp_path) is False


class Fake:
    def __init__(self, outcomes=None, start_ok=True, row_raises=False):
        self.outcomes = list(outcomes or [True])
        self.start_ok, self.row_raises = start_ok, row_raises
        self.clones, self.cleaned, self.works = [], [], []
        self.i = 0

    def seal(self, case, src, work):
        self.works.append(work)
        c = work / case["id"]
        c.mkdir(parents=True)
        self.clones.append(c)
        return c

    def start(self, clone, config=None):
        return {"ok": True, "lead": "W1", "out": ""} if self.start_ok else {"ok": False, "lead": None, "out": "BLOCKED: B1 lead did not start"}

    def wait(self, clone, timeout_s=5400):
        return {"state": "parked", "reason": "BLOCKED (ship not approved)"}

    def row(self, clone):
        if self.row_raises:
            raise RuntimeError("boom")
        return ROW

    def worktree(self, clone):
        return clone

    def suite(self, clone):
        return {"passed": 10, "failed": 0}

    def cleanup(self, clone):
        self.cleaned.append(clone)


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".claude-plugin").mkdir(parents=True)
    (repo / ".claude-plugin" / "plugin.json").write_text('{"version": "1.5.244"}')
    out = tmp_path / "out" / "results.jsonl"
    state = {"i": 0}

    def fake_run(cmd, cwd=None, timeout=None):
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, "076a39a"
        return 0, ""
    monkeypatch.setattr(golden, "_run", fake_run)
    return types.SimpleNamespace(repo=repo, out=out, mp=monkeypatch, state=state)


def flaky(env, results):  # each attempt's full suite is green or red
    it = iter(results)
    env.mp.setattr(Fake, "suite", lambda self, clone: {"passed": 10, "failed": 0 if next(it) else 2})
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": "t"})


def test_run_example(env):
    flaky(env, [True])
    rows = golden.run([CASE], env.repo, env.out, seal=Fake())
    assert rows == [{"v": 1, "row": "golden", "case": "small", "attempt": 1, "passed": True, "why": [], "warn": [],
                     "started": True, "lead_usd": 3.0, "total_usd": 3.5, "lead_turns": 60, "wall_min": 30.0, "plugin": "1.5.244+076a39a",
                     "hidden": {"exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0}, "hidden_share": 1.0,
                     "suite": {"passed": 10, "failed": 0}}]


def test_run_rerun_once(env):
    flaky(env, [False, True])
    rows = golden.run([CASE], env.repo, env.out, seal=Fake())
    assert [(r["attempt"], r["passed"]) for r in rows] == [(1, False), (2, True)]


def test_run_no_rerun(env):
    flaky(env, [False])
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())
    assert [(r["attempt"], r["passed"]) for r in rows] == [(1, False)]


def test_run_start_failure(env):
    fake = Fake(start_ok=False)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=fake)
    assert rows[0]["passed"] is False and rows[0]["why"] == ["lead did not start: BLOCKED: B1 lead did not start"]
    assert fake.cleaned == fake.clones and len(fake.clones) == 1


def test_run_start_failure_marked_and_not_rerun(env):
    fake = Fake(start_ok=False)
    rows = golden.run([CASE], env.repo, env.out, rerun=True, seal=fake)
    assert len(rows) == 1 and rows[0]["started"] is False and rows[0]["passed"] is False
    assert rows[0]["why"][0].startswith("lead did not start: ")


def test_history_skips_unstarted(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    rows = [{"row": "golden", "case": "small", "lead_usd": 2.0, "started": True},
            {"row": "golden", "case": "small", "lead_usd": 0.0, "started": False},
            {"row": "golden", "case": "small", "lead_usd": 4.0}]
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 2 median lead $3.00 (noise from 5 runs)"


def test_cli_not_run_line(cli, capsys):
    cli.ok["v"] = False
    cli.started = False
    assert golden.main(["run", "--ids", "small", "--root", cli.root]) == 1
    assert capsys.readouterr().out.strip() == "small: NOT RUN lead did not start: cap: 0"


def test_run_cleanup_always(env):
    fake = Fake(row_raises=True)
    flaky(env, [True])
    with pytest.raises(RuntimeError):
        golden.run([CASE], env.repo, env.out, seal=fake)
    assert fake.cleaned == fake.clones and len(fake.clones) == 1
    assert not fake.works[0].exists()


def test_run_parallel_isolated(env):
    flaky(env, [True, True])
    fake = Fake()
    golden.run([CASE, {**CASE, "id": "typical"}], env.repo, env.out, seal=fake)
    assert len(set(fake.clones)) == 2
    assert len({c.parent.parent for c in fake.clones}) == 1
    assert all(not c.exists() for c in fake.clones)
    assert not fake.clones[0].parent.parent.exists()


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


def test_cli_levels(cli):
    assert golden.main(["run", "--level", "minor", "--root", cli.root]) == 0
    assert golden.main(["run", "--level", "major", "--root", cli.root]) == 0
    assert golden.main(["run", "--ids", "large", "--root", cli.root]) == 0
    assert cli.seen == [["small", "typical"], ["small", "typical", "large"], ["large"]]
    assert golden.main(["run", "--ids", "nope", "--root", cli.root]) == 2


def test_cli_exit(cli):
    assert golden.main(["run", "--root", cli.root]) == 0
    cli.ok["v"] = False
    assert golden.main(["run", "--root", cli.root]) == 1


def test_cli_worker_refused(cli, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    assert golden.main(["run", "--root", cli.root]) == 2


def test_history(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0)))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 3 median lead $3.00 (noise from 5 runs)"


def test_history_noise_from_five_runs(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0, 3.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 4 median lead $3.00 (noise from 5 runs)"
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0, 3.0, 3.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 5 median lead $3.00 max/min 2.00"


@pytest.mark.parametrize("out,want", [("1 skipped in 0.1s", False), ("3 passed in 1s", True),
                                      ("2 passed, 1 skipped in 1s", False), ("", False)])
def test_hidden_needs_a_passed_test(tmp_path, monkeypatch, out, want):
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (0, out))
    assert golden.hidden_ok(CASE, tmp_path) is want


def test_hidden_text_written_as_utf8(tmp_path, monkeypatch):
    case = {**CASE, "hidden_tests": [{"path": "tests/t.py", "text": "x = 'caf\u00e9'\n"}]}
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (0, "1 passed"))
    real = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, data, encoding=None, **kw: real(self, data, encoding=encoding or "cp1252", **kw))
    golden.hidden_ok(case, tmp_path)
    assert (tmp_path / "tests/t.py").read_bytes() == b"x = 'caf\xc3\xa9'\n"


def test_hidden_check_has_timeout(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(golden, "_run", lambda cmd, cwd=None, timeout=None: (seen.append(timeout) or (0, "")))
    golden.hidden_ok(CASE, tmp_path)
    assert seen == [golden.TEST_TIMEOUT]


def test_score_parked_other_reason_and_error():
    assert golden.score(CASE, facts(reason="idle for 10 minutes"))["why"] == ["lead ended: idle for 10 minutes"]
    assert golden.score(CASE, facts(state="needs_decision", reason="Which?"))["why"] == ["lead ended: needs_decision Which?"]
    assert golden.score(CASE, facts(state="timeout", reason="", hidden=None, suite=None))["why"] == ["timeout"]


def test_hidden_tests_wait_for_lead(env):
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: {"state": "timeout", "reason": ""}
    env.mp.setattr(golden, "hidden_run", lambda case, wt: pytest.fail("hidden tests written while the lead may still run"))
    env.mp.setattr(golden, "SLICE_S", 10)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, timeout_s=10, seal=fake)
    assert rows[0]["why"] == ["timeout"] and fake.cleaned == fake.clones


def test_await_cost_cap_reads_live_cost(env):
    waits = []
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: waits.append(timeout_s) or {"state": "timeout", "reason": ""}
    fake.lead_cost = lambda clone: 100.0
    res = golden._await(fake, Path("c"), CASE, 5400)
    assert res["state"] == "timeout" and len(waits) == 1


def test_run_keeps_other_rows_on_error(env):
    flaky(env, [True, True])
    fake = Fake()
    real_row = fake.row
    fake.row = lambda clone: (_ for _ in ()).throw(RuntimeError("boom")) if clone.name == "small" else real_row(clone)
    with pytest.raises(RuntimeError):
        golden.run([CASE, {**CASE, "id": "typical"}], env.repo, env.out, rerun=False, seal=fake)
    assert [json.loads(x)["case"] for x in env.out.read_text().splitlines()] == ["typical"]


def test_timed_out_attempt_keeps_live_lead_cost(env):
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: {"state": "timeout", "reason": ""}
    fake.row = lambda clone: None
    fake.lead_cost = lambda clone: 9.0
    env.mp.setattr(golden, "SLICE_S", 10)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, timeout_s=10, seal=fake)
    assert rows[0]["why"] == ["timeout"] and rows[0]["lead_usd"] == 9.0 and rows[0]["total_usd"] == 9.0


def test_history_ignores_zero_cost_rows(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (0.0, 2.0, 4.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 2 median lead $3.00 (noise from 5 runs)"


def test_history_skips_malformed_line(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text('{"row": "golden", "case": "small", "lead_usd": 2.0}\n{torn line\n[1]\n')
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 1 median lead $2.00 (noise from 5 runs)"


def test_cli_run_error_exits_2(cli, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("git clone: no such repo")
    monkeypatch.setattr(golden, "run", boom)
    assert golden.main(["run", "--root", cli.root]) == 2
    assert "golden: git clone: no such repo" in capsys.readouterr().err


def test_run_output_not_utf8_does_not_raise():
    code, out = golden._run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xff\\xfeb')"])
    assert code == 0 and out.startswith("a") and out.endswith("b")


REAL_STOP = ("BLOCKED: #848 is built and reviewed, but shipping is not approved, so nothing is committed or merged. "
             "The full suite passed (10873 passed, 0 failed)")


LARGE_STOP = ("BLOCKED. Ship isn't approved. Both fixes are built, the full unit suite passes and the final reviewer approved; "
              "nothing is committed and nothing was")


@pytest.mark.parametrize("reason", [REAL_STOP, "BLOCKED (ship not approved)", "BLOCKED: ship is not yet approved",
                                    "BLOCKED: Ship approval missing", "BLOCKED: ship approval not given",
                                    LARGE_STOP, "Ship isn't approved", "not approved to ship", "no ship approval",
                                    "shipping is not approved"])
def test_score_ship_block_reasons_pass(reason):
    r = golden.score(CASE, facts(reason=reason))
    assert r["passed"] is True and r["why"] == []


@pytest.mark.parametrize("reason", ["BLOCKED: tests red", "idle", "BLOCKED: relationship graph broken",
                                    "BLOCKED: reviewer did not approve the plan"])
def test_score_non_ship_block_still_fails(reason):
    assert golden.score(CASE, facts(reason=reason))["why"] == [f"lead ended: {reason}"]


def red_run(cmd, cwd=None, timeout=None):
    return 1, "x" * 2000 + "\nFAILED t.py::a\n2 passed, 1 failed, 1 skipped, 3 errors in 1.0s"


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


def test_row_stores_red_hidden_facts_and_tail(env):
    row = run_hidden(env, red_run)
    assert row["hidden"] == {"exit": 1, "passed": 2, "failed": 1, "skipped": 1, "errors": 3}
    assert row["hidden_out"].endswith("3 errors in 1.0s") and len(row["hidden_out"]) == 1200


def test_row_stores_green_hidden_facts_without_tail(env):
    row = run_hidden(env, lambda cmd, cwd, timeout: (0, "4 passed in 1s"))
    assert row["hidden"] == {"exit": 0, "passed": 4, "failed": 0, "skipped": 0, "errors": 0}
    assert "hidden_out" not in row


def test_row_without_hidden_run_has_no_hidden_key(env):
    env.mp.setattr(golden, "SLICE_S", 10)
    fake = Fake()
    fake.wait = lambda clone, timeout_s=5400: {"state": "timeout", "reason": ""}
    row = golden.run([CASE], env.repo, env.out, rerun=False, timeout_s=10, seal=fake)[0]
    assert "hidden" not in row and "hidden_out" not in row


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


def test_attempt_empty_patch_writes_no_file(env):
    fake = Fake()
    fake.patch = lambda wt, base: ""
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": ""})
    row = golden.run([{**CASE, "base": "abc"}], env.repo, env.out, rerun=False, seal=fake)[0]
    assert row["patch"] == "" and not (env.out.parent / "golden").exists()
    assert "no patch saved" in row["warn"]


def test_attempt_empty_patch_warn_carries_the_git_reason(env):
    fake = Fake()
    fake.patch = lambda wt, base: ""
    fake.patch_error = lambda wt: "fatal: bad tree object"
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": ""})
    row = golden.run([{**CASE, "base": "abc"}], env.repo, env.out, rerun=False, seal=fake)[0]
    assert "no patch saved: fatal: bad tree object" in row["warn"]


def test_attempt_without_a_patch_function_has_no_patch_key(env):
    row = golden.run([{**CASE, "base": "abc"}], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert "patch" not in row and "no patch saved" not in row["warn"]


def test_run_red_hidden_tests_with_good_facts_pass(env):
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": False, "exit": 1, "passed": 3, "failed": 2, "skipped": 0, "errors": 1, "out": "red"})
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["passed"] is True and row["why"] == [] and row["hidden_share"] == 0.5
    assert row["hidden_out"] == "red" and row["suite"] == {"passed": 10, "failed": 0}


def test_run_suite_red_fails_the_attempt(env):
    flaky(env, [False])
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["passed"] is False and row["why"] == ["suite red"] and row["suite"] == {"passed": 10, "failed": 2}


def test_run_without_suite_summary_fails(env):
    fake = Fake()
    fake.suite = lambda clone: None
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=fake)[0]
    assert row["why"] == ["no green full suite run"] and "suite" not in row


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


def test_run_first_run_has_no_drop_warning(env):
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": False, "exit": 1, "passed": 0, "failed": 4, "skipped": 0, "errors": 0, "out": "r"})
    row = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake())[0]
    assert row["warn"] == [] and row["hidden_share"] == 0.0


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


def test_history_median_hidden_share(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": 2.0 + i, "hidden_share": s}) + "\n"
                           for i, s in enumerate((0.5, 1.0, 0.75))))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 3 median lead $3.00 hidden 0.75 (noise from 5 runs)"


# --- B291: golden attempt (host side) and --machine ---
import signal  # noqa: E402


def _attempt_args(tmp_path, repo, case=None, extra=()):
    f = tmp_path / "case.json"
    f.write_text(json.dumps(case or {**CASE, "base": "abc"}))
    d, r = tmp_path / "d", tmp_path / "r" / "row.json"
    return f, d, r, ["attempt", "--case", str(f), "--n", "2", "--timeout", "60", "--out-dir", str(d), "--row", str(r),
                     "--src", str(repo), *extra]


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


def test_attempt_cli_bad_case_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    argv = ["attempt", "--case", str(tmp_path / "nope.json"), "--out-dir", str(tmp_path), "--row", str(tmp_path / "r.json")]
    assert golden.main(argv) == 2
    assert capsys.readouterr().err.startswith("golden: cannot read case")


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


def test_run_machine_sends_attempts_to_remote(env, monkeypatch):
    calls = _remote(monkeypatch, [MROW])
    assert golden.run([CASE], env.repo, env.out, rerun=False, machine="mxn") == [MROW]
    assert calls == [("mxn", CASE, env.repo, 5400, 1, "1.5.244+076a39a", env.out.parent, [], golden.ABORT)]
    assert [json.loads(x) for x in env.out.read_text().splitlines()] == [MROW]


def test_run_machine_reruns_a_failed_attempt(env, monkeypatch):
    calls = _remote(monkeypatch, [{**MROW, "passed": False, "started": True}, MROW])
    rows = golden.run([CASE], env.repo, env.out, machine="mxn")
    assert [c[4] for c in calls] == [1, 2] and len(rows) == 2


def test_run_machine_not_run_stops_rerun(env, monkeypatch):
    calls = _remote(monkeypatch, [{**MROW, "passed": False, "started": False}])
    golden.run([CASE], env.repo, env.out, machine="mxn")
    assert len(calls) == 1


def test_main_machine_refused_when_not_ready(cli, monkeypatch, capsys):
    _remote(monkeypatch, [MROW], ready="unreachable: timeout")
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", cli.root]) == 2
    assert capsys.readouterr().err.strip() == "golden: machine mxn: unreachable: timeout"
    assert cli.seen == []


def test_main_machine_passes_machine_to_run(cli, monkeypatch):
    _remote(monkeypatch, [MROW])
    got = []

    def fake_run(cases, src, out, rerun=True, timeout_s=5400, seal=None, machine=None):
        got.append(machine)
        return [{"case": c["id"], "passed": True, "why": []} for c in cases]
    monkeypatch.setattr(golden, "run", fake_run)
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", cli.root]) == 0
    assert got == ["mxn"]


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


def test_lead_plugin_names_the_plugin_dir_of_the_lead(env, tmp_path):
    p = plugin_tree(tmp_path)
    clone = tmp_path / "clone"
    write_fleet(clone, {"W1": {"role": "lead", "state": "blocked", "launch": {"argv": ["--model", "opus"]}},
                        "W2": {"role": "lead", "launch": {"argv": ["--model", "opus", "--plugin-dir", str(p), "--allowedTools", "x"]}},
                        "W3": {"role": "research", "launch": {"argv": ["--agent", "superlite:researcher"]}}})
    assert golden.lead_plugin(clone) == "9.9.9+076a39a"


def test_lead_plugin_says_installed_without_a_plugin_dir(tmp_path):
    clone = tmp_path / "clone"
    write_fleet(clone, {"W1": {"role": "lead", "launch": {"argv": ["--model", "opus", "--permission-mode", "auto"]}}})
    assert golden.lead_plugin(clone) == "installed"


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


def test_run_row_without_a_lead_record_has_no_lead_plugin(env):
    flaky(env, [True])
    rows = golden.run([CASE], env.repo, env.out, seal=Fake())
    assert rows[0]["passed"] is True and "lead_plugin" not in rows[0]


def test_unstarted_row_has_no_lead_plugin(env):
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=Fake(start_ok=False))
    assert rows[0]["started"] is False and "lead_plugin" not in rows[0]


def test_score_unmeasured_workers_no_total():
    r = golden.score(CASE, facts(row=row_with(workers_total={"n": 2, "cost_usd": 0.5, "unmeasured": 1})))
    assert r["total_usd"] is None and r["lead_usd"] == 3.0 and r["passed"] is True
    assert golden.score(CASE, facts(row=row_with(workers_total={"n": 2})))["total_usd"] is None
    assert golden.score(CASE, facts(row=row_with(workers_total={"n": 0, "cost_usd": 0.0})))["total_usd"] == 3.0


def test_result_line_examples():
    ok = {"case": "small", "passed": True, "lead_usd": 3.0, "total_usd": None, "wall_min": 30.0,
          "hidden": {"passed": 3, "failed": 0, "errors": 0}, "why": [], "warn": []}
    assert golden.result_line(ok) == "small: PASS lead $3.00 total unmeasured 30.0 min, hidden 3/3"
    bad = {"case": "small", "passed": False, "lead_usd": 3.0, "total_usd": 3.5, "wall_min": 30.0,
           "why": ["suite red"], "warn": []}
    assert golden.result_line(bad) == "small: FAIL lead $3.00 total $3.50 30.0 min, hidden n/a; why: suite red"
    assert golden.result_line({**bad, "warn": ["w1"]}).endswith("; why: suite red; warn: w1")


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


def test_run_in_a_thread_sets_no_handler_1489(env):
    flaky(env, [True])
    before, seen, got = _handlers(), [], []
    fake = _seen_in_seal(Fake(), seen)
    t = threading.Thread(target=lambda: got.append(golden.run([CASE], env.repo, env.out, seal=fake)))
    t.start()
    t.join(timeout=20)
    assert got and got[0][0]["case"] == "small"
    assert seen == [before]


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


def test_hidden_run_ends_on_abort_1489():
    timer = threading.Timer(0.3, golden.ABORT.set)
    timer.start()
    t0 = time.monotonic()
    code, _ = golden._run(["sleep", "60"])
    timer.join()
    assert code == 130 and time.monotonic() - t0 < 10
