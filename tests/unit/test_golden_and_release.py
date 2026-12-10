"""Golden runner, golden cases, sealing, the remote attempt and the release flow (tools/golden, tools/release)."""

import json
import os
import signal
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest

from helpers.golden_fakes import CASE, Fake, ROW, _attempt_args, env, flaky
from tools.golden import golden, golden_case as gc, golden_remote as gr, golden_seal as gs
from tools.release import release
from _fixtures import HOST_VARS

@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "_sl_home"))
    for var in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    yield
    golden.ABORT.clear()
    gs.ABORT.clear()
    gs.drop_gh()  # no golden-gh-* folder stays in the system temp folder


# --- golden --------------------------------------------------------------------------------------------------------

HIDDEN = {"exit": 0, "passed": 3, "failed": 0, "skipped": 0, "errors": 0}
SUITE = {"passed": 10, "failed": 0}
FACTS = {"state": "parked", "reason": "BLOCKED (ship not approved)", "hidden": HIDDEN, "suite": SUITE, "row": ROW}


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


def test_run_start_failure(env):
    fake = Fake(start_ok=False)
    rows = golden.run([CASE], env.repo, env.out, rerun=False, seal=fake)
    assert rows[0]["passed"] is False and rows[0]["why"] == ["lead did not start: BLOCKED: B1 lead did not start"]
    assert fake.cleaned == fake.clones and len(fake.clones) == 1


def test_history_skips_unstarted(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    rows = [{"row": "golden", "case": "small", "lead_usd": 2.0, "started": True},
            {"row": "golden", "case": "small", "lead_usd": 0.0, "started": False},
            {"row": "golden", "case": "small", "lead_usd": 4.0}]
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert golden.main(["history", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "small: runs 2 median lead $3.00 (noise from 5 runs)"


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


def test_cli_exit(cli):
    assert golden.main(["run", "--root", cli.root]) == 0
    cli.ok["v"] = False
    assert golden.main(["run", "--root", cli.root]) == 1


def test_cli_worker_refused(cli, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    assert golden.main(["run", "--root", cli.root]) == 2


def test_history_noise_from_five_runs(tmp_path, capsys):
    out = tmp_path / ".superlite" / "golden-results.jsonl"
    out.parent.mkdir()
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0, 3.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 4 median lead $3.00 (noise from 5 runs)"
    out.write_text("".join(json.dumps({"row": "golden", "case": "small", "lead_usd": v}) + "\n" for v in (2.0, 3.0, 4.0, 3.0, 3.0)))
    golden.main(["history", "--root", str(tmp_path)])
    assert capsys.readouterr().out.strip() == "small: runs 5 median lead $3.00 max/min 2.00"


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


# --- case ----------------------------------------------------------------------------------------------------------

REQ = {"id": "small", "size": "small", "topic": "golden-small", "base": "b", "merge": "m", "issues": [], "test_cmd": "x", "hidden_tests": []}


def put(root, cid, **over):
    d = root / "bench" / "golden" / cid; d.mkdir(parents=True, exist_ok=True)
    (d / "case.json").write_text(json.dumps({**REQ, "id": cid, **over}), encoding="utf-8")
    return d


def test_load_missing_key(tmp_path):
    d = put(tmp_path, "small"); j = json.loads((d / "case.json").read_text()); del j["base"]
    (d / "case.json").write_text(json.dumps(j))
    with pytest.raises(gc.CaseError, match="base"):
        gc.load(d)


@pytest.mark.parametrize("p", ["../x.py", "/etc/x.py", "tests/../../x.py", "C:/x.py", "a\\b.py"])
def test_hidden_path_escape(tmp_path, p):
    d = put(tmp_path, "small", hidden_tests=[{"path": p, "text": "t"}])
    with pytest.raises(gc.CaseError):
        gc.load(d)


def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return r.stdout.strip()


HIDDEN_case = "def test_new():\n    import src.a as a\n    assert a.V == 2  # \u00e4\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "src").mkdir(); (tmp_path / "src" / "a.py").write_text("V = 1\n"); (tmp_path / "src" / "__init__.py").write_text("")
    git(tmp_path, "add", "."); git(tmp_path, "commit", "-q", "-m", "base"); base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "src" / "a.py").write_text("V = 2\n"); (tmp_path / "tests").mkdir(); (tmp_path / "tests" / "test_new.py").write_text(HIDDEN_case, encoding="utf-8")
    git(tmp_path, "add", "."); git(tmp_path, "commit", "-q", "-m", "merge"); merge = git(tmp_path, "rev-parse", "HEAD")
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


def test_make_from_pr(repo):
    root, base, merge = repo
    d = gc.make(root, 5, "small", "small")
    j = json.loads((d / "case.json").read_text(encoding="utf-8"))
    assert d == root / "bench" / "golden" / "small" and j["base"] == base and j["merge"] == merge
    assert j["hidden_tests"] == [{"path": "tests/test_new.py", "text": HIDDEN_case}]
    assert j["issues"] == [{"number": 7, "title": "T7", "body": "B7"}] and j["baseline"] == {}
    assert gc.load(d)["id"] == "small"


def test_make_no_new_tests(repo, tmp_path_factory, monkeypatch):
    root, base, merge = repo
    real = gc._run
    monkeypatch.setattr(gc, "_run", lambda cmd, cwd=None, timeout=None: (0, json.dumps({"mergeCommit": {"oid": base}, "closingIssuesReferences": []}))
                        if cmd[0] == "gh" else real(cmd, cwd, timeout))
    git(root, "commit", "-q", "--allow-empty", "-m", "x")
    # base^1 does not exist for the root commit; use merge-less pr: a commit that adds no tests
    (root / "src" / "b.py").write_text("x\n"); git(root, "add", "."); git(root, "commit", "-q", "-m", "nt")
    monkeypatch.setattr(gc, "_run", lambda cmd, cwd=None, timeout=None: (0, json.dumps({"mergeCommit": {"oid": git(root, 'rev-parse', 'HEAD')}, "closingIssuesReferences": []}))
                        if cmd[0] == "gh" else real(cmd, cwd, timeout))
    with pytest.raises(gc.CaseError, match="PR 9 adds no test file"):
        gc.make(root, 9, "x", "small")


def case_for(repo):
    root, base, merge = repo
    c = gc.load(gc.make(root, 5, "small", "small"))
    c["test_cmd"] = f"{sys.executable} -m pytest -q -p no:cacheprovider"
    return root, c


def test_verify_true(repo):
    root, c = case_for(repo)
    assert gc.verify(root, c) == {"base_fails": True, "merge_passes": True}


def test_verify_vacuous(repo):
    root, c = case_for(repo)
    c["hidden_tests"] = [{"path": "tests/test_v.py", "text": "def test_v():\n    assert True\n"}]
    assert gc.verify(root, c)["base_fails"] is False


def test_private_text_refused(repo, monkeypatch):
    root, base, merge = repo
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


# --- case_patch ----------------------------------------------------------------------------------------------------

def put_case_patch(root, **over):
    d = root / "bench" / "golden" / "small"; d.mkdir(parents=True, exist_ok=True)
    (d / "case.json").write_text(json.dumps({**REQ, **over}), encoding="utf-8")
    return d


def git_case_patch(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.parametrize("bad", [7, "", "no diff here", "diff --git a/../x b/../x\n", "diff --git a//etc/x b//etc/x\n"])
def test_load_refuses_bad_base_patch(tmp_path, bad):
    with pytest.raises(gc.CaseError, match="base_patch"):
        gc.load(put_case_patch(tmp_path, base_patch=bad))


def _repo(tmp_path):
    git_case_patch(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "flag.txt").write_text("old\n")
    git_case_patch(tmp_path, "add", "."); git_case_patch(tmp_path, "commit", "-q", "-m", "base"); base = git_case_patch(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "feat.py").write_text("X = 1\n")
    git_case_patch(tmp_path, "add", "."); git_case_patch(tmp_path, "commit", "-q", "-m", "merge"); merge = git_case_patch(tmp_path, "rev-parse", "HEAD")
    hidden = "from pathlib import Path\n\n\ndef test_it():\n    import feat\n    assert Path('flag.txt').read_text() == 'new\\n'\n"
    case = {**REQ, "base": base, "merge": merge, "test_cmd": f"{sys.executable} -m pytest -q -p no:cacheprovider",
            "hidden_tests": [{"path": "tests/test_h.py", "text": hidden}]}
    return base, case


def test_verify_applies_base_patch(tmp_path):
    base, case = _repo(tmp_path)
    patch = "diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-old\n+new\n"
    assert gc.verify(tmp_path, {**case, "base_patch": patch}) == {"base_fails": True, "merge_passes": True}
    assert gc.verify(tmp_path, case)["merge_passes"] is False


# --- question ------------------------------------------------------------------------------------------------------

BATCH = {"questions": [{"header": "Evals", "question": "Ship without evals?",
                        "options": [{"label": "Yes", "description": "d"}, {"label": "No", "description": "d"}]}]}
KEPT = [{"header": "Evals", "question": "Ship without evals?", "options": ["Yes", "No"]}]


def test_lead_question_batch(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps(BATCH))
    assert golden.lead_question(str(p), tmp_path) == (KEPT, "")


def test_lead_question_caps(tmp_path):
    q = {"header": "H", "question": "x\n" * 500, "options": [{"label": f"o{i}"} for i in range(5)]}
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"questions": [q] * 5}))
    qs, why = golden.lead_question(str(p), tmp_path)
    assert why == "" and len(qs) == 4
    assert all(len(x["options"]) == 4 for x in qs)
    assert len(qs[0]["question"]) == 300 and "\n" not in qs[0]["question"]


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


# --- remote --------------------------------------------------------------------------------------------------------

TREE = "/h/trees/superlite/golden/small-1-abc123"
CASE_remote = {"id": "small", "base": "abc", "test_cmd": "pytest"}
HOST_ROW = {"v": 1, "row": "golden", "case": "small", "attempt": 1, "passed": True, "why": [], "warn": [], "started": True,
            "lead_usd": 3.0, "total_usd": 3.5, "lead_turns": 60, "wall_min": 30.0, "patch": "small-1.patch", "plugin": ""}
PATCH = b"diff --git a/a b/a\n"
PLUGIN = "1.5.244+076a39a"


class Env:
    def __init__(self, monkeypatch, tmp_path):
        self.calls, self.reads, self.results = [], {}, [None, (0, "ok")]
        self.start_args = self.push_args = self.run_args = None
        self.push_error = self.drop_error = None
        self.src, self.out_dir = tmp_path / "src", tmp_path / "out"
        self.src.mkdir()
        self.reads[f"{TREE}/.superlite/golden/row.json"] = [json.dumps(HOST_ROW).encode(), b""]
        self.reads[f"{TREE}/.superlite/golden/small-1.patch"] = [PATCH, b""]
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
        return gr.attempt("mxn", case or {**CASE_remote}, self.src, timeout_s, 1, PLUGIN, self.out_dir, list(earlier), abort or threading.Event())
    def script(self, earlier=" --earlier 0.5"):
        return (f"python3 /h/plugin/tools/_launch.py golden attempt --case {TREE}/.superlite/golden/case.json "
                f"--n 1 --timeout 60 --out-dir {TREE}/.superlite --row {TREE}/.superlite/golden/row.json{earlier}")


@pytest.fixture
def env_remote(monkeypatch, tmp_path):
    return Env(monkeypatch, tmp_path)


def test_ready_ok(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "")
    monkeypatch.setattr(gr, "sandbox", lambda m: "")
    assert gr.ready("mxn") == ""


def test_attempt_round_trip(env_remote):
    row = env_remote.go()
    assert row == {**HOST_ROW, "plugin": PLUGIN, "machine": "mxn"}
    assert (env_remote.out_dir / "golden" / "small-1.patch").read_bytes() == PATCH
    assert env_remote.start_args == (str(env_remote.src), "abc", [], {".superlite/golden/case.json": json.dumps({**CASE_remote}).encode("utf-8")},
                              "refs/superlite/golden/small-1-abc123")
    assert env_remote.push_args == ("mxn", str(env_remote.src), "golden/small-1-abc123", "c0ffee", [], 600)
    assert env_remote.run_args == ("mxn", TREE, env_remote.script(), TREE + "/.superlite/golden/attempt.out", "sl:golden small-1")
    assert ("close", "mxn", "w1") in env_remote.calls
    assert ("drop", "mxn", str(env_remote.src), "golden/small-1-abc123") in env_remote.calls
    assert ("drop_ref", env_remote.src, "refs/superlite/golden/small-1-abc123") in env_remote.calls


def test_attempt_read_errors_retried(env_remote):
    err = gr.fr.RemoteError("mxn unreachable: x")
    env_remote.results = [err, err, (0, "ok")]
    assert env_remote.go()["passed"] is True


# --- sandbox -------------------------------------------------------------------------------------------------------

TREE_sandbox = "/h/.maxapp/trees/p"
WHY_SOCAT = "eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"


def test_sandbox_why_forms():
    assert gr.sandbox_why("os Linux\nmissing socat") == WHY_SOCAT
    assert gr.sandbox_why("os Linux\nmissing bwrap\nmissing socat\n").startswith("eval sandbox: bwrap, socat not installed")
    assert gr.sandbox_why("os Darwin\nmissing socat") == ""
    assert gr.sandbox_why("missing socat") == "eval sandbox check failed: the probe printed no OS name"
    assert gr.sandbox_why("os \nmissing socat") == "eval sandbox check failed: the probe printed no OS name"
    assert gr.sandbox_why("os Linux") == ""


class Fakes:
    def __init__(self, mp, results):
        self.results = list(results)
        self.reads = 0
        self.run_args: tuple = ()
        self.closed = []
        mp.setattr(gr, "_plugin_tree", lambda label: TREE_sandbox)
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
    assert (label, cwd, script, title) == ("mxn", TREE_sandbox, gr.SANDBOX_PROBE, "sl:golden probe")
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_remote_errors(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])
    def boom(label):
        raise gr.fr.RemoteError("push failed")
    monkeypatch.setattr(gr, "_plugin_tree", boom)
    assert gr.sandbox("mxn") == "eval sandbox check failed: push failed"
    def herdr(*a):
        raise gr.hc.HerdrError("x", "down")
    monkeypatch.setattr(gr, "_plugin_tree", lambda label: TREE_sandbox)
    monkeypatch.setattr(gr.rw, "run_script", herdr)
    assert gr.sandbox("mxn").startswith("eval sandbox check failed: ")
    assert f.closed == []


# --- seal ----------------------------------------------------------------------------------------------------------

ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git_seal(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo_seal(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    git_seal(r, "init", "-q", "-b", "trunk")
    git_seal(r, "config", "user.email", "a@b.c")
    git_seal(r, "config", "user.name", "t")
    (r / "a.txt").write_text("1")
    git_seal(r, "add", "-A")
    git_seal(r, "commit", "-q", "-m", "base")
    base = git_seal(r, "rev-parse", "HEAD")
    (r / "a.txt").write_text("2")
    git_seal(r, "commit", "-qam", "later")
    return r, base


def case_for_seal(base):
    return {"id": "small", "topic": "golden-small", "base": base, "issues": [{"number": 866, "title": "t", "body": "b"}]}


def test_seal_no_remote(repo_seal, tmp_path):
    r, base = repo_seal
    c = gs.seal(case_for_seal(base), r, tmp_path / "w")
    assert c == tmp_path / "w" / "small"
    assert git_seal(c, "remote") == ""
    assert git_seal(c, "rev-parse", "HEAD") == base
    assert git_seal(c, "branch", "--show-current") == "main"


def test_seal_scrubs_later_history(repo_seal, tmp_path):
    r, base = repo_seal
    later = git_seal(r, "rev-parse", "HEAD")
    git_seal(r, "tag", "v-later")
    c = gs.seal(case_for_seal(base), r, tmp_path / "w")
    assert git_seal(c, "for-each-ref", "--format=%(refname)") == "refs/heads/main"
    assert subprocess.run(["git", "cat-file", "-e", later], cwd=c, env=ENV).returncode != 0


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


def test_patch_names_changed_and_new_files(repo_seal, tmp_path):
    r, base = repo_seal
    c = gs.seal(case_for_seal(base), r, tmp_path / "w")
    (c / "a.txt").write_text("changed")
    (c / "new.txt").write_text("fresh")
    (c / ".superlite" / "state.json").write_text("{}")
    git_seal(c, "config", "user.email", "a@b.c")
    out = gs.patch(c, base)
    assert "a/a.txt" in out and "changed" in out and "new.txt" in out and "fresh" in out
    assert ".superlite" not in out
    assert git_seal(c, "status", "--porcelain", "--", "new.txt").startswith("??")  # the clone's own index stays untouched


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


def test_suite_reads_newest_full_summary(tmp_path):
    clone = _lead_wt(tmp_path, [
        ("test-summary-a.json", {"mode": "full", "passed": 5, "failed": 1}),
        ("test-summary-b.json", {"mode": "full", "passed": 9, "failed": 0, "seconds": 3}),
        ("test-summary.json", {"mode": "fast", "passed": 1, "failed": 0}),
        ("test-summary-c.json", "{torn"),
    ])
    assert gs.suite(clone) == {"passed": 9, "failed": 0}


# --- seal_patch ----------------------------------------------------------------------------------------------------

def git_seal_patch(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo_seal_patch(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    git_seal_patch(r, "init", "-q", "-b", "trunk")
    git_seal_patch(r, "config", "user.email", "a@b.c")
    git_seal_patch(r, "config", "user.name", "t")
    (r / "a.txt").write_text("1")
    git_seal_patch(r, "add", "-A")
    git_seal_patch(r, "commit", "-q", "-m", "base")
    base = git_seal_patch(r, "rev-parse", "HEAD")
    (r / "a.txt").write_text("2")
    git_seal_patch(r, "commit", "-qam", "later")
    return r, base


def case_for_seal_patch(base, **extra):
    return {"id": "small", "topic": "golden-small", "base": base,
            "issues": [{"number": 866, "title": "t", "body": "b"}], **extra}


@pytest.fixture
def bp(repo_seal_patch, tmp_path):
    r, base = repo_seal_patch
    s = tmp_path / "scratch"
    git_seal_patch(tmp_path, "clone", "-q", str(r), str(s))
    git_seal_patch(s, "checkout", "-q", base)
    (s / "a.txt").write_text("9")
    return git_seal_patch(s, "diff") + "\n"


def test_seal_applies_and_commits_base_patch(repo_seal_patch, bp, tmp_path):
    r, base = repo_seal_patch
    case = case_for_seal_patch(base, base_patch=bp)
    c = gs.seal(case, r, tmp_path / "w")
    assert git_seal_patch(c, "rev-parse", "HEAD^") == base
    assert (c / "a.txt").read_text() == "9"
    assert git_seal_patch(c, "log", "-1", "--format=%s") == "golden base patch"
    subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=c, env=ENV, check=True)
    assert git_seal_patch(c, "for-each-ref", "--format=%(refname)") == "refs/heads/main"
    assert gs.sealed_base(c, case) == git_seal_patch(c, "rev-parse", "HEAD")


def test_patch_against_sealed_base_leaves_base_patch_out(repo_seal_patch, bp, tmp_path):
    r, base = repo_seal_patch
    case = case_for_seal_patch(base, base_patch=bp)
    c = gs.seal(case, r, tmp_path / "w")
    (c / "b.txt").write_text("x")
    out = gs.patch(c, gs.sealed_base(c, case))
    assert "b.txt" in out and "a.txt" not in out
    assert "a.txt" in gs.patch(c, base)


# --- release -------------------------------------------------------------------------------------------------------

GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git_release(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo_release(tmp_path):
    bare, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=GIT_ENV, check=True)
    work.mkdir()
    git_release(work, "init", "-q", "-b", "main")
    git_release(work, "config", "user.email", "t@t"); git_release(work, "config", "user.name", "t")
    (work / "package.json").write_text(json.dumps({"version": "1.5.244"}))
    (work / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}))
    git_release(work, "add", "."); git_release(work, "commit", "-qm", "init")
    git_release(work, "remote", "add", "origin", str(bare)); git_release(work, "push", "-q", "origin", "main")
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


def test_preflight_behind(repo_release, tmp_path):
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], env=GIT_ENV, check=True)
    git_release(other, "config", "user.email", "t@t"); git_release(other, "config", "user.name", "t")
    (other / "f").write_text("x"); git_release(other, "add", "."); git_release(other, "commit", "-qm", "x"); git_release(other, "push", "-q", "origin", "main")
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


def test_notes_start_real_git(repo_release):
    """#1042: the commit subject is read through the annotated tag, as release_tag makes it."""
    git_release(repo_release, "tag", "-a", "v1.1.0", "-m", "superlite 1.1.0")
    git_release(repo_release, "commit", "-q", "--allow-empty", "-m", "Release v1.5.0")
    git_release(repo_release, "tag", "-a", "v1.5.0", "-m", "Version 1.5.0")
    git_release(repo_release, "commit", "-q", "--allow-empty", "-m", "fix: a patch; 1.5.3 (B1) (#7)")
    git_release(repo_release, "tag", "-a", "v1.5.3", "-m", "Version 1.5.3")
    assert release._notes_start(repo_release, ["v1.1.0", "v1.5.0", "v1.5.3"], "1.6.0") == "v1.5.0"
    assert release._notes_start(repo_release, ["v1.1.0", "v1.5.3"], "1.6.0") == "v1.5.3"
    assert release._notes_start(repo_release, [], "1.6.0") is None


def test_dry_run(fx, capsys):
    assert go(fx, "minor", "--dry-run") == 0
    assert "would release v1.6.0 (tag v1.6.0, stable -> v1.6.0)" in capsys.readouterr().out
    assert not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not kinds(fx, "git", "push") and not fx["tagcalls"]
    assert fx["golden"] == [["small", "typical"]]


def test_push_failure_exit_3(fx, capsys):
    fx["fail"] = "git push --atomic origin HEAD:main"
    assert go(fx, "minor") == 3
    err = capsys.readouterr().err
    assert "undo: git reset --hard origin/main && git tag -d v1.6.0" in err and "is pushed" not in err
    assert not kinds(fx, "gh")


def test_main_moved_during_golden_refused(fx, capsys, monkeypatch):
    real = release._golden
    def moved(root, level, machine=None):
        rc = real(root, level, machine); fx["count"] = "0\t2\n"; return rc
    monkeypatch.setattr(release, "_golden", moved)
    assert go(fx, "minor") == 2
    assert "main moved during the golden run" in capsys.readouterr().err
    assert not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not kinds(fx, "git", "push") and not fx["tagcalls"]
    fx["count"] = "0\t0\n"; monkeypatch.setattr(release, "_golden", real)
    assert go(fx, "minor") == 0  # lock was released


def test_existing_tag_refused(fx):
    fx["tags"] = "v1.6.0\n"
    assert go(fx, "minor") == 2 and not kinds(fx, "bash")


NOSLOT = "lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\nsecond line"


def _gold(rows):
    def gold(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        return [dict(rows[c["id"]], case=c["id"]) for c in cases if c["id"] in rows]
    return gold


def _noslot():
    return {"row": "golden", "attempt": 1, "passed": False, "started": False, "why": [NOSLOT]}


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


def test_validate_refuses_before_golden_1253(fx, capsys):
    fx["claude"], fx["claude_out"] = 1, VALIDATE_OUT
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert VALIDATE_REFUSAL in err
    assert "Provides:" not in err and "hooks: SessionStart" not in err and "ICON_MISSING" not in err
    assert fx["golden"] == [] and kinds(fx, "claude") == [VALIDATE] and _no_publish(fx)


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


def test_alarm_exit_4(fx, capsys):
    fx["gate"] = 1
    assert go(fx, "minor") == 4
    err = capsys.readouterr().err
    assert "r1" in err and "--bench-run r1 --accept-flags" in err
    assert fx["golden"] == [] and _no_publish(fx)


def accepting(cmd):
    return 0 if "--accept" in cmd else 1


def test_accept_with_bench_run_passes(fx):
    fx["gate"] = accepting
    assert go(fx, "minor", "--accept-flags", "--bench-run", "r1") == 0
    assert "--accept" in bench(fx, "gate")[0]


def test_ctrl_c_130(fx, monkeypatch):
    orig = release._run
    def stop(cmd, *a, **k):
        if cmd[1:3] == ["bench", "run"]:
            raise KeyboardInterrupt
        return orig(cmd, *a, **k)
    monkeypatch.setattr(release, "_run", stop)
    assert go(fx, "minor") == 130
    assert fx["golden"] == [] and not bench(fx, "baseline") and _no_publish(fx)
