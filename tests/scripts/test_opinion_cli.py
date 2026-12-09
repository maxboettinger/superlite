"""`sl opinion`: the CLI over the opinion modules, against the fake t3 and the fake codex."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import _codexfake
import _t3fake

SCRIPTS = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402
import opinion  # noqa: E402
import opinion_codex  # noqa: E402
import opinion_git  # noqa: E402
import opinion_records  # noqa: E402
import opinion_t3  # noqa: E402
import t3_client  # noqa: E402

GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
CLEARED = (*GIT_VARS, "T3CODE_THREAD_ID", "SUPERLITE_T3_SETTINGS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE",
           "SUPERLITE_STATE_DIR", "CLAUDE_CODE_ENTRYPOINT")
PLAN = "# Plan\n\nThe plan body.\n"
APPROVED = '{"verdict": "APPROVED", "findings": []}'


def finding(file: str, line: int, quote: str, **extra: Any) -> dict[str, Any]:
    return {"file": file, "line": line, "quote": quote, "problem": "p", "fix": "f", **extra}


class World:
    def __init__(self, tmp: Path, t3: _t3fake.T3World, codex: _codexfake.CodexWorld, root: Path, capsys: Any,
                 monkeypatch: Any) -> None:
        self.tmp, self.t3, self.codex, self.root, self.capsys, self.mp = tmp, t3, codex, root, capsys, monkeypatch
        self.sd = root / ".superlite"
        self.plan = root / "plan.md"
        self.packet = self.sd / "review-packet.md"
        self.t3home = tmp / "t3home"
        self.project = ""

    def git(self, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
        base = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True, env=env).stdout

    def main(self, *args: str) -> tuple[int, str, str]:
        self.capsys.readouterr()
        code = opinion.main(list(args))
        got = self.capsys.readouterr()
        return code, got.out, got.err

    def review(self, rnd: int, member: str = "sol") -> tuple[int, str, str]:
        return self.main("run", "--stage", "review", "--plan", str(self.plan), "--round", str(rnd),
                         "--input", str(self.packet), "--member", member)

    def t3_mode(self, instance: bool = True, register: bool = True, lead_in: Path | None = None) -> None:
        self.mp.setenv("SUPERLITE_HARNESS", "t3")
        settings = self.tmp / "settings.json"
        rows = {"codex": {"driver": "codex"}} if instance else {"claude": {"driver": "claudeAgent"}}
        settings.write_text(json.dumps({"providerInstances": rows}), encoding="utf-8")
        self.mp.setenv("SUPERLITE_T3_SETTINGS", str(settings))
        self.project = self.t3.add_project(str(self.root)) if register else ""
        if lead_in is not None:  # the lead's thread lives in another project than the reviewed repository
            lead_in.mkdir(exist_ok=True)
            lead_project = self.t3.add_project(str(lead_in))
        else:
            lead_project = self.project or self.t3.add_project(str(self.tmp / "lead-project"))
        out = subprocess.run([str(_t3fake.FAKE), "thread", "start", lead_project, "-", "--title", "lead", "--json"],
                             input="hi", capture_output=True, text=True, check=True, timeout=30).stdout
        self.mp.setenv("T3CODE_THREAD_ID", json.loads(out)["threadId"])

    def opinion_starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:3] == ["workflow", "start", "member-call"]]

    def thread_starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:2] == ["thread", "start"] and "--worktree" in c]

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(p.read_text()) for p in (self.sd / "opinions" / "threads").glob("*.json")]

    def opinion_refs(self) -> str:
        return self.git("for-each-ref", "refs/superlite/opinion/")


@pytest.fixture
def w(tmp_path: Path, monkeypatch: Any, capsys: Any) -> World:
    for name in CLEARED:
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    codex = _codexfake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    monkeypatch.setenv("SUPERLITE_HARNESS", "claude-code")
    monkeypatch.setenv("FAKE_CODEX_OUTPUT", APPROVED)
    monkeypatch.setenv("FAKE_T3_OUTPUT", APPROVED)
    for name in ("FAKE_T3_WF_END", "FAKE_T3_WF_ERROR", "FAKE_T3_OUTPUT_SOL", "FAKE_T3_OUTPUT_ASTRA"):
        monkeypatch.delenv(name, raising=False)
    root = (tmp_path / "r").resolve()
    root.mkdir()
    world = World(tmp_path, t3, codex, root, capsys, monkeypatch)
    world.git("init", "-q")
    # no .gitignore for .superlite/: opinion_git.tree_of fails on an ignored state folder (incident logged by T11)
    (root / "a.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    world.plan.write_text(PLAN, encoding="utf-8")
    world.git("add", "-A")
    world.git("commit", "-q", "-m", "base")
    world.sd.mkdir()
    world.packet.write_text("# Review packet\n", encoding="utf-8")
    monkeypatch.chdir(root)
    return world


@pytest.mark.parametrize(("var", "value", "profile"), [("SUPERLITE_HARNESS", "t3-child", "t3-child"),
                                                       ("SUPERLITE_HARNESS", "t3-unknown", "t3-unknown"),
                                                       ("SUPERLITE_FLEET_WORKER", "W1", "fleet-worker")])
def test_refused_profiles(w: World, var: str, value: str, profile: str) -> None:
    w.mp.setenv(var, value)
    for args in (["run", "--stage", "review", "--plan", str(w.plan), "--round", "1", "--input", str(w.packet), "--member", "sol"],
                 ["reject", "--plan", str(w.plan), "--id", "review-1-sol-1", "--why", "x"],
                 ["cleanup", "--plan", str(w.plan)]):
        code, _, err = w.main(*args)
        assert code == 2
        assert f"opinion: refused in {profile}: only a lead asks for opinions" in err
    assert w.codex.calls() == []


def test_claude_code_runs_codex_exec(w: World) -> None:
    code, out, _ = w.review(1, "astra,sol")
    assert code == 0
    calls = w.codex.calls()
    assert len(calls) == 2
    for c in calls:
        argv = c["argv"]
        assert argv[argv.index("-s") + 1] == "read-only"
        assert argv[argv.index("-C") + 1] == str(w.root)
    assert sorted(c["argv"][c["argv"].index("-m") + 1] for c in calls) == ["gpt-6.2-astra", "gpt-6.2-sol"]
    assert w.opinion_refs() == ""
    assert f"results: {w.sd / 'opinions' / 'review-1.json'}" in out.splitlines()


def test_t3_run_end_to_end_workflow(w: World) -> None:
    w.t3_mode()
    (w.root / "a.txt").write_text("alpha\nbeta\ndirty\n", encoding="utf-8")
    before = w.git("status", "--porcelain")
    code, out, err = w.review(1)
    assert code == 0, out + err
    [argv] = w.opinion_starts()
    payload = json.loads(argv[argv.index("--input") + 1])
    assert (payload["instance"], payload["project"]) == ("codex", str(w.root))
    assert re.fullmatch(r"[0-9a-f]{40}", payload["baseRef"])
    assert w.thread_starts() == []
    assert w.codex.calls() == []
    assert w.opinion_refs() == ""
    assert w.git("branch", "--list", "t3/*") == ""
    assert not [p for p in (w.t3home / "worktrees").rglob("*") if p.is_dir() and p.name.startswith("t3-")]
    assert [r["state"] for r in w.records()] == ["done"]
    assert w.git("status", "--porcelain") == before
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert f"report: {w.sd / 'opinions' / 'FR1-sol.json'}" in out.splitlines()
    assert not any(x.startswith("t3-stop:") for x in out.splitlines())


@pytest.mark.parametrize("case", ["no-instance", "unregistered", "no-checkout", "no-workflow", "snapshot"])
def test_fallbacks_to_codex_exec(w: World, case: str) -> None:
    if case != "unregistered":
        w.t3_mode(instance=case != "no-instance")
    why = {"no-instance": "no codex instance", "unregistered": f"No project is registered at {w.root}.", "no-checkout": f"no git checkout for {w.root}",
           "no-workflow": "No workflow named member-call is registered.", "snapshot": "snapshot failed: boom"}[case]
    if case == "unregistered":
        w.t3_mode(register=False)
    if case == "no-checkout":
        w.mp.setattr(opinion_t3, "repo_folder", lambda _root: None)
    if case == "no-workflow":
        w.mp.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    if case == "snapshot":
        def boom(*_a: Any, **_kw: Any) -> dict[str, str]:
            raise opinion_git.SnapshotError("boom")
        w.mp.setattr(opinion_git, "snapshot", boom)
    code, out, err = w.review(1)
    assert code == 0
    assert len(w.codex.calls()) == 1
    assert [x for x in err.splitlines() if "via codex exec" in x] == [f"opinion: sol via codex exec ({why})"]
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert w.opinion_refs() == ""
    assert all(r["state"] not in opinion_records.OPEN for r in w.records()) if w.sd.joinpath("opinions", "threads").is_dir() else True


def test_reviewing_another_repository_than_the_threads_project(w: World) -> None:
    w.t3_mode(lead_in=w.tmp / "project-a")
    code, out, err = w.review(1)
    assert code == 0, out + err
    [argv] = w.opinion_starts()
    assert json.loads(argv[argv.index("--input") + 1])["project"] == str(w.root)
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert [r["state"] for r in w.records()] == ["done"]
    assert w.opinion_refs() == ""
    assert not [p for p in (w.t3home / "worktrees").rglob("*") if p.is_dir() and p.name.startswith("t3-")]
    assert not any("is not a working tree" in x for x in (out + err).splitlines())


def test_checkpoint_failure_after_snapshot_leaves_no_ref(w: World) -> None:
    w.t3_mode()

    def boom(*_a: Any) -> dict[str, str]:
        raise opinion_git.SnapshotError("for-each-ref failed")
    w.mp.setattr(opinion_git, "checkpoint_refs", boom)
    code, _, err = w.review(1)
    assert code == 0
    assert "opinion: sol via codex exec (snapshot failed: for-each-ref failed)" in err.splitlines()
    assert w.opinion_refs() == ""
    assert [r["state"] for r in w.records()] == ["failed"]


def test_plan_members_read_one_copy(w: World) -> None:
    w.mp.setenv("FAKE_CODEX_OUTPUT", '{"verdict": "APPROVE", "findings": []}')
    code, out, _ = w.main("run", "--stage", "plan", "--plan", str(w.plan), "--input", str(w.plan), "--member", "astra,sol")
    assert code == 0
    copy = w.sd / "opinions" / "plan-1.md"
    assert copy.read_text(encoding="utf-8") == PLAN
    calls = w.codex.calls()
    assert len(calls) == 2
    assert all(str(copy) in c["stdin"] for c in calls)
    assert all(str(w.plan) + "\n" not in c["stdin"] for c in calls)
    assert f"results: {w.sd / 'opinions' / 'plan-1.json'}" in out.splitlines()
    assert not any(x.startswith("report:") for x in out.splitlines())


def test_review_brief_names_full_diff(w: World) -> None:
    full = w.sd / "review-full.diff"
    _, _, err = w.review(1)
    assert f"opinion: no {full}; build the packet with --full-diff" in err.splitlines()
    assert str(full) not in w.codex.calls()[0]["stdin"]
    full.write_text("diff --git a/a.txt b/a.txt\n", encoding="utf-8")
    _, _, err = w.review(2)
    assert "--full-diff" not in err
    stdin = w.codex.calls()[1]["stdin"]
    assert str(full) in stdin and str(w.packet) in stdin


def test_skip_lines_and_report_none(w: World) -> None:
    w.mp.setattr(opinion, "TIMEOUT_S", 1)
    w.mp.setenv("FAKE_CODEX_HANG", "1")
    code, out, _ = w.review(1)
    assert code == 0
    assert "opinion: sol skipped: timed out after 1 s" in out.splitlines()
    assert "report: none (sol skipped: timed out after 1 s)" in out.splitlines()
    w.mp.delenv("FAKE_CODEX_HANG")
    w.mp.setenv("FAKE_CODEX_OUTPUT", '{"verdict": 1}')
    code, out, _ = w.review(2)
    assert code == 0
    assert any(x.startswith("opinion: sol skipped: malformed output: ") for x in out.splitlines())
    assert any(x.startswith("report: none (sol skipped: malformed output: ") for x in out.splitlines())


def test_t3_timeout_holds_report(w: World) -> None:
    w.t3_mode()
    w.mp.setenv("FAKE_T3_WF_END", "hang")
    w.mp.setattr(opinion, "TIMEOUT_S", 1)
    w.mp.setattr(opinion_t3, "POLL_S", 0.1)
    code, out, _ = w.review(1)
    assert code == 0
    assert ["workflow", "cancel", "wf-1", "--json"] in w.t3.calls()
    assert "opinion: sol skipped: timed out after 1 s" in out.splitlines()
    assert "report: none (sol skipped: timed out after 1 s)" in out.splitlines()
    assert not any(x.startswith(("t3-stop:", "report: held")) for x in out.splitlines())
    assert [r["state"] for r in w.records()] == ["done"]  # the run's own cleanup closed the cancelled run
    assert w.opinion_refs() == ""
    assert not [p for p in (w.t3home / "worktrees").rglob("*") if p.is_dir() and p.name.startswith("t3-")]


def test_t3_failed_cancel_keeps_record_and_prints_stop_line(w: World) -> None:
    w.t3_mode()
    w.mp.setenv("FAKE_T3_WF_END", "hang")
    w.mp.setattr(opinion, "TIMEOUT_S", 1)
    w.mp.setattr(opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    w.mp.setattr(t3_client, "workflow_cancel", boom)
    code, out, _ = w.review(1)
    assert code == 0
    [rec] = w.records()
    assert rec["state"] == "pending" and rec["run_id"] == "wf-1"
    assert out.splitlines().count(f"t3-stop: call t3_thread_interrupt threadId={rec['thread']} stop=true") == 1
    assert w.opinion_refs() != ""


def test_two_ambiguous_starts_print_the_pending_line_once_and_hold_the_report(w: World) -> None:
    w.t3_mode()

    def silent(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise t3_client.T3Error("timeout", "t3 workflow start timed out")

    w.mp.setattr(t3_client, "workflow_start", silent)
    code, out, _ = w.review(1)
    assert code == 0
    [rec] = w.records()
    assert rec["state"] == "submitted"
    lines = out.splitlines()
    assert lines.count(f"t3-stop: pending sol nonce {rec['nonce']}") == 1
    assert "opinion: sol skipped: t3 workflow start timed out" in lines
    assert "report: none (sol skipped: t3 workflow start timed out)" in lines  # no report exists to route; the open record keeps the guard pending
    assert [x["state"] for x in w.records()] == ["submitted"]


def test_report_held_until_the_guard_runs(w: World) -> None:
    w.t3_mode()
    lead = os.environ["T3CODE_THREAD_ID"]
    real = t3_client.thread_show

    def show(thread: str, messages: int = 3) -> dict[str, Any]:
        if thread != lead:
            raise t3_client.T3Error("failed", "boom")
        return real(thread, messages)

    w.mp.setattr(t3_client, "thread_show", show)
    code, out, _ = w.review(1)
    assert code == 0
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    [rec] = w.records()
    assert rec["state"] == "pending"
    fr = w.sd / "opinions" / "FR1-sol.json"
    assert [x for x in out.splitlines() if x.startswith("report:")] == [
        f"report: held until `sl opinion cleanup --plan {w.plan} --wait` exits 0: {fr}"]
    w.mp.setattr(t3_client, "thread_show", real)
    code, out, _ = w.main("cleanup", "--plan", str(w.plan), "--wait")
    assert code == 0, out
    assert [r["state"] for r in w.records()] == ["done"]


def test_guard_reports_changed_dirty_file(w: World) -> None:
    w.t3_mode()
    (w.root / "a.txt").write_text("alpha\nbeta\ndirty\n", encoding="utf-8")
    real = t3_client.thread_show
    lead = os.environ["T3CODE_THREAD_ID"]

    def show(thread: str, messages: int = 3) -> dict[str, Any]:  # the run's own cleanup cannot reach the thread: the record stays open
        if thread != lead:
            raise t3_client.T3Error("failed", "boom")
        return real(thread, messages)

    w.mp.setattr(t3_client, "thread_show", show)
    assert w.review(1)[0] == 0
    (w.root / "a.txt").write_text("alpha\nbeta\nchanged\n", encoding="utf-8")
    w.mp.setattr(t3_client, "thread_show", real)
    code, out, _ = w.main("cleanup", "--plan", str(w.plan))
    assert code == 0
    assert "opinion: sol changed the checkout: a.txt" in out.splitlines()


def test_second_run_skips_open_member(w: World) -> None:
    w.t3_mode()
    rec = opinion_records.claim(w.sd, "sol", "review", {"root": str(w.root), "project": w.project, "run": "r"})
    assert rec is not None
    opinion_records.update(w.sd, rec["nonce"], state="submitted", key=rec["nonce"], input={"title": "x"})  # a run record whose caller is alive
    code, out, _ = w.review(1)
    assert code == 0
    assert "opinion: sol skipped: previous thread not finished" in out.splitlines()
    assert "report: none (sol skipped: previous thread not finished)" in out.splitlines()
    assert w.opinion_starts() == []
    assert w.thread_starts() == []
    assert w.codex.calls() == []


def test_worktree_prefix_stripped(w: World) -> None:
    w.t3_mode()
    wt = w.t3home / "worktrees" / w.root.name / "t3-fake-2"
    answer = {"verdict": "CHANGES_REQUESTED", "findings": [finding(f"{wt}/a.txt", 1, "alpha", tier=1)]}
    w.mp.setenv("FAKE_T3_OUTPUT_SOL", json.dumps(answer))
    code, out, err = w.review(1)
    assert code == 0, out + err
    assert "opinion: sol CHANGES_REQUESTED findings=1" in out.splitlines()
    results = json.loads((w.sd / "opinions" / "review-1.json").read_text())
    assert [f["file"] for f in results["members"]["sol"]["findings"]] == ["a.txt"]
    report = json.loads((w.sd / "opinions" / "FR1-sol.json").read_text())
    assert [f["file"] for f in report["findings"]] == ["a.txt"]


def test_report_passes_quote_screen(w: World) -> None:
    real = "def parse(text): return text.split()"
    (w.root / "b.py").write_text(real + "\n\n", encoding="utf-8")
    answer = {"verdict": "CHANGES_REQUESTED",
              "findings": [finding("b.py", 1, real, tier=1), finding("b.py", 2, "text that is nowhere in it", tier=1)]}
    w.mp.setenv("FAKE_CODEX_OUTPUT_SOL", json.dumps(answer))
    code, out, _ = w.review(1)
    assert code == 0
    fr = w.sd / "opinions" / "FR1-sol.json"
    assert f"report: {fr}" in out.splitlines()
    kept, notes = findings.screen(findings.collect([str(fr)], w.root), w.root, w.sd)
    assert [f["quote"] for f in kept] == [real]
    assert any(n.startswith("UNVERIFIED b.py:2") for n in notes)
    code, out, _ = w.main("reject", "--plan", str(w.plan), "--id", "review-1-sol-1", "--why", "quote is not in the diff")
    assert code == 0
    assert out.splitlines() == ["rejected review-1-sol-1"]
    assert real not in [f["quote"] for f in json.loads(fr.read_text())["findings"]]
    kept, _ = findings.screen(findings.collect([str(fr)], w.root), w.root, w.sd)
    assert kept == []


def test_round_rules(w: World) -> None:
    code, _, err = w.main("run", "--stage", "review", "--plan", str(w.plan), "--input", str(w.packet), "--member", "sol")
    assert code == 2 and "--round" in err
    code, _, err = w.main("run", "--stage", "plan", "--plan", str(w.plan), "--round", "1", "--input", str(w.plan),
                          "--member", "sol")
    assert code == 2 and "--round" in err
    assert w.codex.calls() == []
    assert w.review(1)[0] == 0
    code, _, err = w.review(1)
    assert code == 2
    assert f"opinion: review round 1 already ran ({w.sd / 'opinions' / 'review-1.json'})" in err.splitlines()
    assert len(w.codex.calls()) == 1


def test_running_review_holds_its_round_until_it_dies(w: World) -> None:
    second: list[tuple[int, str, str]] = []
    asked: list[str] = []

    def ask(model: str, *_a: Any) -> tuple[Any, str]:
        asked.append(model)
        if len(asked) == 1:  # the second run of round 1 starts while the first one's member still works
            second.append(w.review(1))
        return json.loads(APPROVED), ""
    w.mp.setattr(opinion_codex, "ask", ask)
    assert w.review(1)[0] == 0
    [(code, _, err)] = second
    assert code == 2
    assert f"opinion: review round 1 already ran ({w.sd / 'opinions' / 'review-1.json'})" in err.splitlines()
    assert len(asked) == 1

    def die(*_a: Any) -> tuple[Any, str]:
        raise RuntimeError("killed")
    w.mp.setattr(opinion_codex, "ask", die)
    with pytest.raises(RuntimeError):
        w.review(2)
    w.mp.setattr(opinion_codex, "ask", ask)
    w.mp.setattr(opinion_records, "pid_alive", lambda _pid: False)  # the killed run's process is gone
    assert w.review(2)[0] == 0


def test_overlapping_review_runs_take_different_numbers(w: World) -> None:
    dests: list[str] = []

    def ask(_model: str, _brief: str, _schema: Path, dest: Path, *_a: Any) -> tuple[Any, str]:
        dests.append(dest.name)
        if len(dests) == 1:  # the second run starts and ends while the first one's member still works
            assert w.review(2)[0] == 0
        return json.loads(APPROVED), ""
    w.mp.setattr(opinion_codex, "ask", ask)
    assert w.review(1)[0] == 0
    assert dests == ["out-review-1-sol.json", "out-review-2-sol.json"]
    assert sorted(p.name for p in (w.sd / "opinions").glob("review-*.json")) == ["review-1.json", "review-2.json"]


def test_full_diff_is_the_one_beside_the_packet(w: World) -> None:
    stale = w.sd / "review-full.diff"
    stale.write_text("diff --git a/old b/old\n", encoding="utf-8")
    elsewhere = w.tmp / "elsewhere"
    elsewhere.mkdir()
    w.packet = elsewhere / "review-packet.md"
    w.packet.write_text("# Review packet\n", encoding="utf-8")
    _, _, err = w.review(1)
    assert f"opinion: no {elsewhere / 'review-full.diff'}; build the packet with --full-diff" in err.splitlines()
    assert str(stale) not in w.codex.calls()[0]["stdin"]
    full = elsewhere / "review-full.diff"
    full.write_text("diff --git a/a.txt b/a.txt\n", encoding="utf-8")
    assert w.review(2)[0] == 0
    stdin = w.codex.calls()[1]["stdin"]
    assert str(full) in stdin and str(stale) not in stdin


def test_private_run_folder_reviews_the_launch_repository(w: World) -> None:
    w.t3_mode()
    w.mp.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")  # the snapshot runs, then codex exec answers
    w.mp.setenv("CLAUDE_PROJECT_DIR", str(w.root))
    w.sd = Path(os.environ["SUPERLITE_HOME"]) / "sessions" / "s1.d" / ".superlite"
    w.sd.mkdir(parents=True)
    w.plan = w.sd / "plan.md"
    w.plan.write_text(PLAN, encoding="utf-8")
    sources: list[Path] = []
    real = opinion_git.snapshot

    def snapshot(root: Path, sd: Path, nonce: str, **kw: Any) -> dict[str, str]:
        sources.append(root)
        return real(root, sd, nonce, **kw)
    w.mp.setattr(opinion_git, "snapshot", snapshot)
    code, out, err = w.review(1)
    assert code == 0, out + err
    assert sources == [w.root]
    [call] = w.codex.calls()
    assert call["argv"][call["argv"].index("-C") + 1] == str(w.root)


def test_t3_brief_names_the_thread_directory_not_the_lead_checkout(w: World) -> None:
    w.t3_mode()
    assert w.review(1)[0] == 0
    [thread] = [t for t in w.t3.state()["threads"].values() if t["title"] != "lead"]
    sent = thread["messages"][0]["text"]
    assert "Repository root: your current working directory." in sent
    assert f"Repository root: {w.root}" not in sent
    assert str(w.packet) in sent
    w.mp.setenv("SUPERLITE_HARNESS", "claude-code")
    assert w.review(2)[0] == 0
    assert f"Repository root: {w.root}." in w.codex.calls()[0]["stdin"]
