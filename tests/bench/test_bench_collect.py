"""Trial assembly: node merge across stream, session transcripts and run folders, call merge, hidden tests, checks, scoring."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_collect  # noqa: E402
from tools.bench import bench_events  # noqa: E402
from tools.bench import bench_process  # noqa: E402
from tools.bench.bench_record import Call, NodeRecord, TrialMeta, Usage  # noqa: E402
from tools.bench.bench_rollup import rollup  # noqa: E402

MODEL = "claude-opus-5-5"
NULL = Usage(None, None, None, None, None, None)


def _u(**kw):
    u = {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 100, "output_tokens": 5}
    u.update(kw)
    return u


def _asst(mid, parent=None, content=None, **usage):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"id": mid, "model": MODEL, "content": content or [{"type": "text", "text": "x"}], "usage": _u(**usage)}}


def _agent(tid, sub="general-purpose"):
    return [{"type": "tool_use", "id": tid, "name": "Agent", "input": {"prompt": "go", "subagent_type": sub}}]


def _init(sid="s1", plugin="/p"):
    return {"type": "system", "subtype": "init", "session_id": sid, "model": MODEL, "cwd": "/w",
            "plugins": [{"name": "superlite", "path": str(plugin)}]}


def _result(sid="s1", **mu):
    r = {"type": "result", "session_id": sid, "is_error": False, "num_turns": 1}
    if mu:
        r["modelUsage"] = {MODEL: mu}
    return r


def _write(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def _line(mid, content=None, model=MODEL, **usage):
    """A transcript line: final usage, one per message id."""
    return {"type": "assistant", "message": {"id": mid, "model": model, "content": content or [{"type": "text", "text": "x"}],
                                             "usage": _u(**usage)}}


def _sub(session: Path, aid: str, rows, meta=None) -> None:
    d = session.parent / session.stem / "subagents"
    _write(d / f"agent-{aid}.jsonl", rows)
    if meta is not None:
        (d / f"agent-{aid}.meta.json").write_text(json.dumps(meta), encoding="utf-8")


def _by(nodes):
    return {n.id: n for n in nodes}


def _task(tmp: Path, name="t-demo", check=None, hidden=None) -> Path:
    t = tmp / "tasks" / name
    t.mkdir(parents=True)
    (t / "task.json").write_text(json.dumps({"id": name, "version": 3, "capability": 1, "tier": "light"}), encoding="utf-8")
    (t / "checks.py").write_text(check or (
        "from tools.bench.bench_record import Checkpoint\n"
        "def check(workspace, stream, nodes, hidden):\n"
        "    return [Checkpoint('R1', True, 1.0, 1.0, True)]\n"), encoding="utf-8")
    if hidden is not None:
        (t / "hidden").mkdir()
        for k, v in hidden.items():
            (t / "hidden" / k).write_text(v, encoding="utf-8")
    return t


def _meta(plugin, process=None, reason=None, config_dir=None):
    return TrialMeta("r1", ("t-demo", 1, 2), {"plugin": "1.0+abc"}, process, reason, str(plugin), config_dir)


@pytest.fixture
def fast_runner(monkeypatch):
    """The hidden runner through this interpreter's pytest: same arguments, no `uv` download."""
    real = bench_collect._hidden_cmd

    def cmd(hidden, junit):
        full = real(hidden, junit)
        return [sys.executable, *full[full.index("python") + 1:]]

    monkeypatch.setattr(bench_collect, "_hidden_cmd", cmd)


@pytest.fixture
def trial(tmp_path, monkeypatch):
    """A stream with init and one root call, a work folder and a plugin checkout; find_transcript finds nothing."""
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    stream = _write(tmp_path / "stream.jsonl", [_init(plugin=plugin), _asst("m1"), _result()])
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: None)
    return stream, work, plugin


# merge_calls and node counts


def test_same_id_stream_and_transcript():
    nodes = [NodeRecord("root", None, 0, "root", "headless", None), NodeRecord("w1", "root", 2, "worker", "agent", None)]
    parts = [{"m1": Call("root", 4, Usage(10, 0, 0, 100, None, None))}, {"m1": Call("w1", 2, Usage(10, 0, 0, 90, 410, None))}]
    assert bench_collect.merge_calls(parts, nodes) == {"m1": Call("w1", 2, Usage(10, 0, 0, 100, 410, None))}


def test_same_depth_earlier_source_wins():
    nodes = [NodeRecord("a", None, 1, "x", "agent", None), NodeRecord("b", None, 1, "x", "agent", None)]
    parts = [{"m1": Call("a", 0, Usage(1, 0, 0, 0, None, None))}, {"m1": Call("b", 0, Usage(2, 0, 0, 0, 7, None))}]
    assert bench_collect.merge_calls(parts, nodes) == {"m1": Call("a", 0, Usage(2, 0, 0, 0, 7, None))}


def test_call_counts(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", cache_read_input_tokens=50), _asst("m2", cache_read_input_tokens=0),
                                      _asst("m3", cache_read_input_tokens=60), _result()])
    nodes, _, _ = bench_collect.collect_nodes(s, [])
    root = _by(nodes)["s1"]
    assert (root.api_calls, root.cache_misses, root.intake_tokens) == (3, 1, 60)


def test_node_usage_from_calls(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1")), _result()])
    nodes, _, _ = bench_collect.collect_nodes(s, [])
    assert _by(nodes)["tu1"].usage == NULL
    assert _by(nodes)["s1"].usage.fresh_input == 10


# session transcripts


def test_session_fills_output(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", output_tokens=258)])
    nodes, _, _ = bench_collect.collect_nodes(s, [], t)
    assert _by(nodes)["s1"].usage.output == 258


def test_session_nodes_merge_by_id(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1", "general-purpose")), _asst("m2", parent="tu1"),
                                      _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", content=_agent("tu1"))])
    _sub(t, "a1", [_line("m2", model="claude-sub-1")], {"toolUseId": "tu1", "agentType": "superlite:researcher"})
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"tu1": {"role": "implementer", "collected": 2000}}}), encoding="utf-8")
    nodes, _, _ = bench_collect.collect_nodes(s, [run], t)
    assert sorted(n.id for n in nodes) == ["s1", "tu1"]
    child = _by(nodes)["tu1"]
    assert (child.role, child.launch, child.handoff_in_chars) == ("general-purpose", "agent", 2)
    assert (child.model, child.collected, child.parent, child.depth) == (MODEL, 2000, "s1", 1)


def test_missing_session_unknown(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result(inputTokens=10, cacheCreationInputTokens=0,
                                                                      cacheReadInputTokens=100, outputTokens=7)])
    nodes, session, totals = bench_collect.collect_nodes(s, [])
    root = _by(nodes)["s1"]
    assert root.usage.output is None
    assert (root.usage.fresh_input, root.usage.cache_write_5m, root.usage.cache_write_1h, root.usage.cache_read) == (10, 0, 0, 100)
    assert session is not None and session.output == 7
    assert (totals.unknown_nodes, totals.weighted_tokens, totals.accounting_gap) == (1, None, 0.0)


def test_node_without_meta_joins_stream_child(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1")), _asst("m3", parent="tu1"), _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", content=_agent("tu1"))])
    _sub(t, "a81", [_line("m3", output_tokens=99, model="claude-sub-9")])
    nodes, _, _ = bench_collect.collect_nodes(s, [], t)
    assert sorted(n.id for n in nodes) == ["s1", "tu1"]
    child = _by(nodes)["tu1"]
    assert (child.usage.output, child.model, child.api_calls) == (99, MODEL, 1)


def test_parent_from_session(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1")), _asst("m6", parent="tu2"), _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", content=_agent("tu1"))])
    _sub(t, "a1", [_line("m5", content=_agent("tu2"))], {"toolUseId": "tu1"})
    _sub(t, "a2", [_line("m6")], {"toolUseId": "tu2"})
    nodes, _, _ = bench_collect.collect_nodes(s, [], t)
    nested = _by(nodes)["tu2"]
    assert (nested.parent, nested.depth) == ("tu1", 2)


def test_fleet_node_under_root(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result()])
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"L1": {"role": "lead", "sent": 1}}}), encoding="utf-8")
    nodes, _, _ = bench_collect.collect_nodes(s, [run])
    assert (_by(nodes)["L1"].parent, _by(nodes)["L1"].depth) == ("s1", 1)


def test_collect_nodes_run_folder_only(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"L1": {"role": "lead", "sent": 1}}}), encoding="utf-8")
    nodes, session, totals = bench_collect.collect_nodes(None, [run])
    assert [n.id for n in nodes] == ["L1"] and _by(nodes)["L1"].parent is None
    assert session is None and totals.unknown_nodes == 1


def test_session_gap_applied(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result(inputTokens=10, cacheCreationInputTokens=0,
                                                                      cacheReadInputTokens=103, outputTokens=5)])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1")])
    nodes, _, totals = bench_collect.collect_nodes(s, [], t)
    assert totals.accounting_gap == pytest.approx(3 / 103)
    assert (totals.usage, totals.weighted_tokens, totals.unknown_nodes) == (NULL, None, len(nodes))


# collect_trial


def test_trial_finds_transcript(tmp_path, trial, monkeypatch):
    stream, work, plugin = trial
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", output_tokens=258)])
    asked, got = [], []
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: asked.append(a) or t)
    real = bench_collect.collect_nodes
    monkeypatch.setattr(bench_collect, "collect_nodes", lambda st, rd, se=None: got.append(se) or real(st, rd, se))
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin, config_dir="/cfg"), {})
    assert asked == [("s1", work, "/cfg")] and got == [t]
    assert _by(rec.nodes)["s1"].usage.output == 258
    assert rec.session is None


def test_record_fields(tmp_path, trial):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin), {})
    assert (rec.run_id, rec.task, rec.repeat, rec.attempt, rec.task_version, rec.capability, rec.tier) == (
        "r1", "t-demo", 1, 2, 3, 1, "light")
    assert (rec.score, rec.status, rec.invalid_reason) == (1.0, "success", None)
    assert rec.stamp["loaded_plugin"] == str(plugin)


def test_session_stored(tmp_path, monkeypatch):
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    stream = _write(tmp_path / "s.jsonl", [_init(plugin=plugin), _asst("m1"), _result(inputTokens=10, outputTokens=5)])
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: None)
    rec = bench_collect.collect_trial(stream, [], tmp_path, _task(tmp_path), _meta(plugin), {})
    assert rec.session is not None and (rec.session.fresh_input, rec.session.output) == (10, 5)


def test_checks_loaded_by_path(tmp_path, trial):
    stream, work, plugin = trial
    check = ("from tools.bench.bench_record import Checkpoint\n"
             "def check(workspace, stream, nodes, hidden):\n"
             "    return [Checkpoint(__name__, True, 1.0, 1.0, False)]\n")
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=check), _meta(plugin), {})
    assert rec.checkpoints[0].id == "bench_task_t-demo_checks"
    assert "bench_task_t-demo_checks" not in sys.modules


def test_check_gets_transcripts(tmp_path, trial):
    stream, work, plugin = trial
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"w1": {"role": "implementer"}, "w2": {"role": "implementer"}}}),
                                    encoding="utf-8")
    t1 = _write(tmp_path / "tx" / "w1s.jsonl", [_line("m9")])
    stops = [{"ev": "stop", "agent_id": "w1", "transcript": str(t1), "t": 5},
             {"ev": "stop", "agent_id": "w2", "transcript": str(tmp_path / "tx" / "gone.jsonl"), "t": 6}]
    _write(run / "metrics.jsonl", stops)
    out = tmp_path / "seen.json"
    five = ("import json\nfrom tools.bench.bench_record import Checkpoint\n"
            "def check(workspace, stream, nodes, hidden, transcripts):\n"
            f"    open({str(out)!r}, 'w').write(json.dumps(transcripts))\n"
            "    return [Checkpoint('C1', True, 1.0, 1.0, True)]\n")
    rec = bench_collect.collect_trial(stream, [run], work, _task(tmp_path, "five", check=five), _meta(plugin), {})
    assert json.loads(out.read_text()) == {"w1": t1.read_text()}
    assert rec.status == "success"
    four = bench_collect.collect_trial(stream, [run], work, _task(tmp_path, "four"), _meta(plugin), {})
    assert four.status == "success"


def test_collect_s_recorded(tmp_path, trial):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin), {})
    assert isinstance(rec.collect_s, float) and rec.collect_s >= 0


def test_collector_error_nulls(tmp_path, trial, monkeypatch, capsys):
    stream, work, plugin = trial

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(bench_collect, "collect_nodes", boom)
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin), {})
    assert "boom" in capsys.readouterr().err
    assert rec.nodes and all(n.usage == NULL for n in rec.nodes)
    totals = rollup(rec.nodes, {}, rec.session)
    assert (totals.usage, totals.weighted_tokens) == (NULL, None)
    assert (rec.status, rec.score) == ("success", 1.0)


def test_root_process_in_totals(tmp_path, trial):
    stream, work, plugin = trial
    proc = {"cpu_s": 1.5, "peak_mem_bytes": 7, "method": "exit"}
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin, process=proc), {})
    root = _by(rec.nodes)["s1"]
    assert (root.cpu_s, root.peak_mem_bytes, root.method) == (1.5, 7, "exit")
    totals = rollup(rec.nodes, {}, rec.session)
    assert (totals.cpu_s, totals.peak_mem_bytes) == (1.5, 7)


def test_foreign_plugin_invalid(tmp_path, trial):
    stream, work, _ = trial
    other = tmp_path / "other"
    other.mkdir()
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(other), {})
    assert (rec.status, rec.score, rec.invalid_reason) == ("invalid", None, "plugin")


def test_invalid_reason_passes(tmp_path, trial):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin, reason="account"), {})
    assert (rec.status, rec.invalid_reason) == ("invalid", "account")


_RAISING_CHECK = ("def check(workspace, stream, nodes, hidden):\n"
                  "    raise AttributeError('boom')\n")


def test_raising_check_invalid(tmp_path, trial, capsys):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=_RAISING_CHECK), _meta(plugin), {})
    assert (rec.status, rec.invalid_reason, rec.checkpoints, rec.score) == ("invalid", "check error", [], None)
    assert capsys.readouterr().err == "bench collect: check: AttributeError: boom\n"


def test_raising_check_keeps_earlier_reason(tmp_path, trial):
    stream, work, _ = trial
    other = tmp_path / "other"
    other.mkdir()
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=_RAISING_CHECK), _meta(other), {})
    assert (rec.status, rec.invalid_reason, rec.checkpoints) == ("invalid", "plugin", [])


def test_raising_check_message_cut(tmp_path, trial, capsys):
    stream, work, plugin = trial
    check = ("def check(workspace, stream, nodes, hidden):\n"
             "    yield None\n"
             "    raise ValueError('y' * 500)\n")
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=check), _meta(plugin), {})
    assert (rec.status, rec.checkpoints) == ("invalid", [])
    assert capsys.readouterr().err == f"bench collect: check: ValueError: {'y' * 200}\n"


# hidden tests


def test_hidden_cmd_shape(tmp_path):
    cmd = bench_collect._hidden_cmd(tmp_path / "hidden", tmp_path / "j.xml")
    assert cmd == ["uv", "run", "--no-project", "--with", "pytest", "python", "-m", "pytest", str(tmp_path / "hidden"), "-q",
                   "-p", "no:cacheprovider", f"--junitxml={tmp_path / 'j.xml'}"]
    assert bench_collect.HIDDEN_TIMEOUT_S == 900


def test_no_hidden_folder(tmp_path):
    assert bench_collect.run_hidden(_task(tmp_path), tmp_path) == {}


def test_hidden_results(tmp_path, fast_runner, capfd):
    task = _task(tmp_path, hidden={"pytest.ini": "[pytest]\npython_files = h_*.py\npython_functions = a b c\n",
                                   "h_one.py": "def a():\n    pass\ndef b():\n    pass\ndef c():\n    assert False\n"})
    work = tmp_path / "work"
    work.mkdir()
    assert bench_collect.run_hidden(task, work) == {"a": True, "b": True, "c": False}
    out = capfd.readouterr().out
    assert "passed" not in out and "failed" not in out


def test_hidden_gets_work_on_path(tmp_path, fast_runner):
    task = _task(tmp_path, hidden={"test_mod.py": "import solution\ndef test_x():\n    assert solution.V == 1\n"})
    work = tmp_path / "work"
    work.mkdir()
    (work / "solution.py").write_text("V = 1\n", encoding="utf-8")
    assert bench_collect.run_hidden(task, work) == {"test_x": True}


def _gone(pgid: int, within: float) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.1)
    return False


@pytest.mark.skipif(os.name == "nt", reason="process groups are POSIX")
def test_hidden_timeout_no_credit(tmp_path, trial, fast_runner, monkeypatch):
    stream, work, plugin = trial
    hang = ("import subprocess, time\n"
            "def test_hang():\n"
            "    subprocess.Popen(['sleep', '30'])\n"
            "    time.sleep(60)\n")
    task = _task(tmp_path, hidden={"test_hang.py": hang})
    monkeypatch.setattr(bench_collect, "HIDDEN_TIMEOUT_S", 1)
    pids: list[int] = []
    real_popen = subprocess.Popen

    class Spy(real_popen):  # type: ignore[misc,valid-type]
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            pids.append(self.pid)

    monkeypatch.setattr(bench_process.subprocess, "Popen", Spy)
    assert bench_collect.run_hidden(task, work) == {}
    assert pids and _gone(pids[0], 5)
    rec = bench_collect.collect_trial(stream, [], work, task, _meta(plugin), {})
    assert rec.status != "invalid" and rec.invalid_reason is None
    assert all(_gone(p, 5) for p in pids)


def test_hidden_runner_missing_invalid(tmp_path, trial, monkeypatch):
    stream, work, plugin = trial
    task = _task(tmp_path, hidden={"test_h.py": "def test_a():\n    pass\n"})
    monkeypatch.setattr(bench_collect.bench_process, "run_measured",
                        lambda *a, **k: {"returncode": 0, "cpu_s": 0.0, "peak_mem_bytes": 0, "method": "exit", "timed_out": False})
    rec = bench_collect.collect_trial(stream, [], work, task, _meta(plugin), {})
    assert (rec.status, rec.invalid_reason, rec.score) == ("invalid", "hidden runner", None)


def test_hidden_runner_oserror_invalid(tmp_path, trial, monkeypatch):
    stream, work, plugin = trial
    task = _task(tmp_path, hidden={"test_h.py": "def test_a():\n    pass\n"})

    def missing(*a, **k):
        raise FileNotFoundError("uv")

    monkeypatch.setattr(bench_collect.bench_process, "run_measured", missing)
    rec = bench_collect.collect_trial(stream, [], work, task, _meta(plugin), {})
    assert (rec.status, rec.invalid_reason) == ("invalid", "hidden runner")


# trial_trees: the tree that holds the work

FLEET_EXEC = REPO / "bench" / "capabilities" / "tasks" / "fleet-exec"


def _g(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout


def _repo(path: Path, start: Path | None = None) -> Path:
    """A repository on `main` with one start commit, as `bench_trial.make_work` leaves it."""
    if start is not None:
        shutil.copytree(start, path)
    path.mkdir(parents=True, exist_ok=True)
    _g(path, "init", "-q", "-b", "main")
    _g(path, "add", "-A")
    _g(path, "commit", "-q", "--allow-empty", "-m", "start")
    return path


def _tree(work: Path, name: str) -> Path:
    """A worktree the model makes with `sl worktree ensure`: `<work>/.claude/worktrees/superlite-<name>`."""
    wt = work / ".claude" / "worktrees" / f"superlite-{name}"
    _g(work, "worktree", "add", "-q", str(wt), "-b", f"superlite/{name}")
    return wt


def _commit(tree: Path, name: str, text: str = "x\n") -> None:
    (tree / name).write_text(text, encoding="utf-8")
    _g(tree, "add", name)
    _g(tree, "commit", "-q", "-m", name)


def _res(paths) -> list[Path]:
    return [Path(p).resolve() for p in paths]


def test_trial_trees_ended_run(tmp_path):
    work = _repo(tmp_path / "work")
    wt = _tree(work, "textkit")
    _commit(wt, "a.py")
    _commit(wt, "b.py")
    (wt / ".superlite").mkdir()
    judged, run_dirs, archive = bench_collect.trial_trees(work, [work])
    assert judged.resolve() == wt.resolve()
    assert _res(run_dirs) == _res([work / ".superlite", wt / ".superlite"])
    assert archive.resolve() == (work / ".superlite" / "runs").resolve()


def _test_tree(checkout: Path, name: str) -> Path:
    """A detached test tree as `run_tests` makes it: `<checkout>/.superlite/trees/<name>`."""
    tt = checkout / ".superlite" / "trees" / name
    _g(checkout, "worktree", "add", "-q", "--detach", str(tt))
    return tt


def test_trial_trees_skips_test_tree_of_session_tree(tmp_path):
    work = _repo(tmp_path / "work")
    wt = _tree(work, "textkit")
    _commit(wt, "a.py")
    _commit(wt, "b.py")
    tt = _test_tree(wt, "worker-x")
    _commit(tt, "c.py")
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work])
    assert judged.resolve() == wt.resolve()
    assert (tt / ".superlite").resolve() not in set(_res(run_dirs))
    assert all(".superlite/trees" not in str(d) for d in _res(run_dirs))


def test_trial_trees_skips_test_tree_of_work(tmp_path):
    work = _repo(tmp_path / "work")
    tt = _test_tree(work, "worker-x")
    _commit(tt, "c.py")
    (tt / ".superlite").mkdir(exist_ok=True)
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work])
    assert judged == work
    assert _res(run_dirs) == _res([work / ".superlite"])


def test_trial_trees_tree_from_setup(tmp_path):
    work = _repo(tmp_path / "work")
    wt = _tree(work, "plan")
    _commit(wt, "a.py")
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work, wt])
    assert judged == work and _res(run_dirs) == _res([work / ".superlite"])


def test_trial_trees_uncommitted_work(tmp_path):
    work = _repo(tmp_path / "work")
    idle = _tree(work, "idle")
    (idle / ".superlite").mkdir()
    (idle / ".superlite" / "metrics.jsonl").write_text("{}\n")
    busy = _tree(work, "busy")
    (busy / "slugify.py").write_text("x\n")
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work])
    assert judged.resolve() == busy.resolve()
    assert set(_res(run_dirs)) == set(_res([work / ".superlite", idle / ".superlite", busy / ".superlite"]))


def test_trial_trees_most_commits_wins(tmp_path):
    work = _repo(tmp_path / "work")
    one, two = _tree(work, "one"), _tree(work, "two")
    _commit(two, "a.py")
    _commit(two, "b.py")
    _commit(one, "c.py")
    assert bench_collect.trial_trees(work, [work])[0].resolve() == two.resolve()


def _fleet_stop(wid: str, t: int, transcript: Path) -> dict:
    return {"ev": "stop", "t": t, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": str(transcript)}


def test_collect_trial_judges_worktree(tmp_path, fast_runner, monkeypatch):
    """The first live fleet-exec trial: the model built both tasks in a worktree it made, ran `orchestrator end` (the
    stop records moved to `<work>/.superlite/runs/<id>`) and `fleet off` (no `fleet.json` left); `<work>` stayed at the
    start commit."""
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    work = _repo(tmp_path / "work", FLEET_EXEC / "start")
    wt = _tree(work, "textkit")
    _commit(wt, "slugify.py", "import re\n\ndef slugify(s):\n    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')\n")
    _commit(wt, "wordcount.py", "import re\nfrom collections import Counter\n\n"
                                "def word_count(s):\n    return dict(Counter(re.findall(r'[a-z0-9]+', s.lower())))\n")
    gone = tmp_path / "tx" / "gone.jsonl"
    dest = work / ".superlite" / "runs" / "20261209-224525-superlite-textkit"
    stops = [_fleet_stop("W3", 3000, gone), _fleet_stop("W2", 4000, gone), _fleet_stop("W4", 5000, gone)]
    _write(dest / "metrics.jsonl", stops)
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt)}), encoding="utf-8")
    reports = wt / ".superlite" / "fleet" / "reports"
    reports.mkdir(parents=True)
    for label, wid, role, status in (("T1", "W3", "implementer", "DONE"), ("T2", "W2", "implementer", "DONE"),
                                     ("review-section-slugify", "W4", "package-reviewer", "APPROVED")):
        (reports / f"{label}.json").write_text(json.dumps({"id": wid, "label": label, "role": role, "status": status}))
    stream = _write(tmp_path / "stream.jsonl", [_init(plugin=plugin), _asst("m1"), _result()])
    asked = []
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: asked.append(a))
    rec = bench_collect.collect_trial(stream, [work / ".superlite"], work, FLEET_EXEC, _meta(plugin), {}, before=[work])
    assert {c.id: c.passed for c in rec.checkpoints} == {"F1": True, "F2": True, "F3": True, "F4": True}
    assert (rec.score, rec.status) == (1.0, "success")
    assert [a[1] for a in asked] == [work]  # the root transcript is found from the folder the session started in
    assert _by(rec.nodes)["r2:W2"].launch == "fleet" and _by(rec.nodes)["r2:W3"].stopped == 3000  # a new tree's run


NESTED = REPO / "bench" / "capabilities" / "tasks" / "nested-delegation"


def _cwd_session(path: Path, cwd: Path, mid: str) -> Path:
    """A session transcript whose rows record `cwd`, as Claude Code writes them."""
    return _write(path, [{"type": "mode", "mode": "normal"},
                         {"type": "user", "cwd": str(cwd), "message": {"role": "user", "content": "go"}},
                         {"type": "assistant", "cwd": str(cwd), "message": {"id": mid, "model": MODEL, "content": [{"type": "text", "text": "x"}],
                                                                           "usage": _u()}}])


def _report(folder: Path, label: str, wid: str, role: str, status: str) -> None:
    d = folder / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{label}.json").write_text(json.dumps({"status": status, "id": wid, "label": label, "role": role, "source": "transcript",
                                                 "report": f".superlite/fleet/reports/{label}.md"}), encoding="utf-8")


def test_collect_trial_nested_after_fleet_off(tmp_path, fast_runner, monkeypatch):
    """The second live nested-delegation trial: the plan worktree existed at launch, the root ran `fleet stop W1; fleet
    off` (no `fleet.json` names the lead's run folder), the lead ran `fleet stop --all`, `finish` and `orchestrator end`
    (its stop records moved to `<work>/.superlite/runs/<id>`): the lead's workers are still found, so C4 passes."""
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    work = _repo(tmp_path / "work", NESTED / "start")
    wt = work / ".claude" / "worktrees" / "nested-plan"
    _g(work, "worktree", "add", "-q", str(wt), "-b", "nested-plan")
    rsd, lsd = work / ".superlite", wt / ".superlite"
    tx = tmp_path / "projects"
    lead = _cwd_session(tx / "lead.jsonl", wt, "lm1")
    _write(rsd / "metrics.jsonl", [{"ev": "stop", "t": 9000, "agent_id": "W1", "type": "fleet:lead", "transcript": str(lead),
                                    "last": "Status: DONE", "bg": False}])
    _report(rsd, "lead-nested-plan", "W1", "lead", "DONE_WITH_CONCERNS")
    _report(lsd, "T1", "W1", "implementer", "DONE")
    _report(lsd, "T2", "W1", "implementer", "DONE")
    _report(lsd, "review-cart", "W2", "package-reviewer", "APPROVED")
    dest = rsd / "runs" / "20261209-233619-nested-plan"
    _write(dest / "metrics.jsonl", [{"ev": "stop", "t": 1000 + i, "agent_id": w, "type": f"fleet:{a}",
                                     "transcript": str(_cwd_session(tx / f"{w}.jsonl", wt, f"m{w}")), "last": "", "bg": False}
                                    for i, (w, a) in enumerate((("W1", "superlite:implementer"), ("W2", "superlite:package-reviewer")))])
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt)}), encoding="utf-8")
    stream = _write(tmp_path / "stream.jsonl", [_init(plugin=plugin), _asst("m1"), _result()])
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: None)
    rec = bench_collect.collect_trial(stream, [rsd], work, NESTED, _meta(plugin), {}, before=[work, wt])
    assert {c.id: c.passed for c in rec.checkpoints}["C4"] is True
    ids = _by(rec.nodes)
    assert (ids["W1"].launch, ids["W1"].depth, ids["W1"].parent) == ("lead", 1, "s1")
    assert {n.id for n in rec.nodes if n.parent == "W1"} == {"W1/W1", "W1/W2"} and ids["W1/W2"].depth == 2


def _fleet_json(sd: Path, workers: dict) -> None:
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"workers": workers}), encoding="utf-8")


def test_trial_lead_of_new_tree_owns_other_new_tree(tmp_path):
    """A lead started from new tree A runs in new tree B: B is read once, through the lead."""
    work = _repo(tmp_path / "work")
    a, b = _tree(work, "a"), _tree(work, "b")
    _fleet_json(a / ".superlite", {"L1": {"role": "lead", "lead_sd": str(b / ".superlite"), "sent": 1}})
    _fleet_json(b / ".superlite", {"W1": {"role": "implementer", "sent": 2}})
    tx = _cwd_session(tmp_path / "tx" / "w1.jsonl", b, "bm1")
    _write(b / ".superlite" / "metrics.jsonl", [_fleet_stop("W1", 3000, tx)])
    _, run_dirs, archive = bench_collect.trial_trees(work, [work])
    nodes, _, _ = bench_collect.collect_nodes(None, run_dirs, None, archive)
    lead = next(n for n in nodes if n.launch == "lead")
    workers = [n for n in nodes if n.launch == "fleet"]
    assert len(workers) == 1 and workers[0].parent == lead.id and workers[0].stopped == 3000
    assert list(bench_collect._transcripts(run_dirs, archive).values()).count(tx.read_text(encoding="utf-8")) == 1


def test_trial_same_worker_id_in_two_runs(tmp_path):
    """The work folder's run and a new tree's run both hold `W1`: two nodes, the new tree's scoped `r2:`."""
    work = _repo(tmp_path / "work")
    wt = _tree(work, "a")
    t1 = _write(tmp_path / "tx" / "one.jsonl", [_line("a1", input_tokens=11)])
    t2 = _write(tmp_path / "tx" / "two.jsonl", [_line("b1", input_tokens=22)])
    for sd, t in ((work / ".superlite", t1), (wt / ".superlite", t2)):
        _fleet_json(sd, {"W1": {"role": "implementer", "sent": 1}})
        _write(sd / "metrics.jsonl", [_fleet_stop("W1", 3000, t)])
    _, run_dirs, archive = bench_collect.trial_trees(work, [work])
    nodes, _, _ = bench_collect.collect_nodes(None, run_dirs, None, archive)
    ids = _by(nodes)
    assert {"W1", "r2:W1"} <= set(ids)
    assert (ids["W1"].usage.fresh_input, ids["r2:W1"].usage.fresh_input) == (11, 22)
    texts = bench_collect._transcripts(run_dirs, archive)
    assert texts == {"W1": t1.read_text(encoding="utf-8"), "r2:W1": t2.read_text(encoding="utf-8")}


def test_trial_two_leads_claim_one_run_folder(tmp_path):
    """The work folder's lead (through `lead_sd`) and a new tree's lead (through its transcript's working directory) both
    run in tree C: the work folder's run owns C, so C's one stopped worker is one node with one transcript and F1 fails."""
    work = _repo(tmp_path / "work")
    a, c = _tree(work, "a"), _tree(work, "c")
    _fleet_json(work / ".superlite", {"L1": {"role": "lead", "lead_sd": str(c / ".superlite"), "sent": 1}})
    lead = _cwd_session(tmp_path / "tx" / "lead.jsonl", c, "lm1")
    _write(a / ".superlite" / "metrics.jsonl", [{"ev": "stop", "t": 2000, "agent_id": "L1", "type": "fleet:lead",
                                                 "transcript": str(lead)}])
    _fleet_json(c / ".superlite", {"W1": {"role": "implementer", "sent": 2}})
    tx = _cwd_session(tmp_path / "tx" / "w1.jsonl", c, "cm1")
    _write(c / ".superlite" / "metrics.jsonl", [_fleet_stop("W1", 3000, tx)])
    _, run_dirs, archive = bench_collect.trial_trees(work, [work])
    nodes, _, _ = bench_collect.collect_nodes(None, run_dirs, None, archive)
    assert [(n.id, n.parent) for n in nodes if n.launch == "fleet"] == [("L1/W1", "L1")]
    assert {n.id for n in nodes if n.launch == "lead"} == {"L1", "r2:L1"}  # the later lead stays a node
    texts = bench_collect._transcripts(run_dirs, archive)
    assert texts == {"r2:L1": lead.read_text(encoding="utf-8"), "L1/W1": tx.read_text(encoding="utf-8")}
    checks = bench_events.load_module(FLEET_EXEC / "checks.py")
    assert {cp.id: cp.passed for cp in checks.check(work, "", nodes, {})}["F1"] is False
