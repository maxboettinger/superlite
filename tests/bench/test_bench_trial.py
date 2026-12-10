"""Trial launch in a sealed copy, with a fake `claude` on PATH, a fake `sl` and a patched collector."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_trial  # noqa: E402
from tools.golden import golden_seal  # noqa: E402
from tools.bench.bench_record import TrialRecord  # noqa: E402

FAKE_CLAUDE = """#!{py}
import json, os, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.0 (Claude Code)"); sys.exit(0)
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": {{k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID", "GH_CONFIG_DIR")}}, "cwd": os.getcwd()}}) + "\\n")
with open(os.environ["ORDER_LOG"], "a") as f:
    f.write("claude\\n")
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "login":
    print("Not logged in"); sys.exit(1)
if mode == "boom":
    sys.exit(3)
if mode == "interrupt":
    raise KeyboardInterrupt
print(json.dumps({{"type": "system", "subtype": "init", "session_id": "s1"}}))
if mode == "quote":
    print(json.dumps({{"type": "user", "message": {{"content": [{{"type": "tool_result", "content": "Not logged in"}}]}}}}))
print(json.dumps({{"type": "result", "is_error": False, "result": "done"}}))
"""

FAKE_SL = """#!{py}
import os, sys
with open(os.environ["ORDER_LOG"], "a") as f:
    f.write("placement " + " ".join(sys.argv[1:]) + "\\n")
"""

SETUP = """import os, subprocess
from pathlib import Path

def setup(work):
    with open(os.environ["ORDER_LOG"], "a") as f:
        f.write("setup\\n")
    (work / ".superlite").mkdir(exist_ok=True)
    (work / ".superlite" / "kept.txt").write_text("x")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "worktree", "add", "-q", str(work.parent / "wt2"), "-b", "w2"], cwd=work, env=env, check=True)
"""


def _script(path: Path, body: str) -> None:
    path.write_text(body.format(py=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def env(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _script(bin_dir / "claude", FAKE_CLAUDE)
    _script(bin_dir / "sl", FAKE_SL)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "claude.log"))
    monkeypatch.setenv("ORDER_LOG", str(tmp_path / "order.log"))
    monkeypatch.setattr(bench_trial, "SL", str(bin_dir / "sl"))
    monkeypatch.setattr(bench_trial.run_config, "resolve", lambda *a, **k: {"lead": {"model": "opus", "effort": "high"}})
    return tmp_path


class Calls:
    def __init__(self, status="success"):
        self.status = status
        self.collect = []
        self.cleaned = []
        self.cleaned_exists = []
        self.texts = []
        self.events = []


@pytest.fixture
def calls(env, monkeypatch):
    c = Calls()

    def fake_collect(stream, run_dirs, work, task, meta, weights, before=None):
        c.collect.append({"stream": stream, "run_dirs": run_dirs, "work": work, "meta": meta, "weights": weights, "before": before})
        c.events.append("collect")
        c.texts.append((Path(stream).read_text(), (Path(stream).parent / "stderr.txt").read_text()))
        return TrialRecord(meta.run_id, meta.slot[2], meta.slot[0], 1, 1, "light", meta.slot[1], meta.stamp, [], 1.0,
                           c.status, meta.invalid_reason, [])

    def fake_cleanup(clone):
        c.cleaned.append(Path(clone))
        c.cleaned_exists.append(Path(clone).exists())
        c.events.append("cleanup")

    monkeypatch.setattr(bench_trial.bench_collect, "collect_trial", fake_collect)
    monkeypatch.setattr(golden_seal, "cleanup", fake_cleanup)
    return c


def mk_task(base: Path, **over) -> Path:
    t = base / "task"
    (t / "start").mkdir(parents=True)
    (t / "start" / "README.md").write_text("hi")
    (t / "prompt.md").write_text("Build it.")
    spec = {"id": "t", "version": 1, "capability": 1, "tier": "light", "checkpoints": ["R1"], "required": [],
            "decision_keys": [], "allowed_tools": ["Bash", "Read"], "max_turns": 40, "time_limit_s": 1800, "fleet": False}
    spec.update(over)
    (t / "task.json").write_text(json.dumps(spec))
    return t


def _run(env, task, account=("a", "/acct/a")):
    return bench_trial.run_trial(task, ("t", 1, 1), "r1", REPO, account)


def _log(env):
    return [json.loads(x) for x in (env / "claude.log").read_text().splitlines()]


def test_make_work_one_commit(tmp_path):
    t = mk_task(tmp_path)
    work = bench_trial.make_work(t, tmp_path / "out")
    assert work == tmp_path / "out" / "work"
    git = lambda *a: subprocess.run(["git", *a], cwd=work, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                                    capture_output=True, text=True).stdout.strip()
    assert git("rev-list", "--count", "HEAD") == "1" and git("branch", "--show-current") == "main"
    assert git("remote") == "" and (work / "README.md").is_file()


def test_env_drops_caller_identity(monkeypatch):
    for k in ("T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.setenv(k, "x")
    e = bench_trial.trial_env("/acct/a")
    assert not {"T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID"} & set(e)
    assert e["GH_CONFIG_DIR"] == golden_seal._env()["GH_CONFIG_DIR"]


def test_default_dir_unset(env, calls, monkeypatch):
    default = str(Path.home() / ".claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/leak")
    assert "CLAUDE_CONFIG_DIR" not in bench_trial.trial_env(default)
    _run(env, mk_task(env), ("d", default))
    assert calls.collect[-1]["meta"].config_dir is None and _log(env)[-1]["env"]["CLAUDE_CONFIG_DIR"] is None
    _run(env, mk_task(env / "x"), ("a", "/acct/a"))
    assert calls.collect[-1]["meta"].config_dir == "/acct/a" and _log(env)[-1]["env"]["CLAUDE_CONFIG_DIR"] == "/acct/a"


def test_cmd_pins_sources(env, calls):
    _run(env, mk_task(env))
    a = _log(env)[0]["argv"]
    assert a[a.index("--setting-sources") + 1] == "" and a[a.index("--plugin-dir") + 1] == str(REPO)
    assert a[a.index("--allowedTools") + 1] == "Bash,Read" and a[a.index("--max-turns") + 1] == "40"
    assert a[a.index("--model") + 1] == "opus" and a[a.index("--effort") + 1] == "high"


def test_allowed_tools_joined(env, calls):
    _run(env, mk_task(env, allowed_tools=["Bash", "Read"]))
    a = _log(env)[0]["argv"]
    assert "Bash,Read" in a


def _fixture_plugin(base: Path, git: bool) -> Path:
    plugin = base / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "9.8.7"}))
    if git:
        genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        for args in (["init", "-q"], ["add", "-A"], [*ident, "commit", "-q", "-m", "x"]):
            subprocess.run(["git", *args], cwd=plugin, env=genv, check=True, capture_output=True)
    return plugin


def test_stamp_from_task(env):
    plugin = _fixture_plugin(env, git=True)
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=plugin, env=genv, capture_output=True, text=True).stdout.strip()
    s = bench_trial.stamp(plugin, mk_task(env))
    assert (s["turn_limit"], s["time_limit_s"], s["models"], s["claude_code"], s["backend"]) == (40, 1800, {"root": "opus"}, "2.1.0", "in-process")
    assert s["plugin"] == f"9.8.7+{sha}" and s["dirty"] is False
    assert bench_trial.stamp(plugin, mk_task(env / "f", fleet=True))["backend"] == "pane"


def test_stamp_without_git(env, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(env))
    plugin = _fixture_plugin(env, git=False)
    s = bench_trial.stamp(plugin, mk_task(env))
    # No repository: the bare version, and dirty is False (a failed `git status` counts as clean).
    assert s["plugin"] == "9.8.7" and s["dirty"] is False


def test_stream_outside_work(env, calls):
    calls.status = "failure"
    _run(env, mk_task(env))
    c = calls.collect[0]
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    assert c["stream"] == folder / "stream.jsonl" and (folder / "stderr.txt").is_file()
    assert not str(c["stream"]).startswith(str(c["work"]) + os.sep) and c["run_dirs"] == [c["work"] / ".superlite"]


def test_trial_folder_kept_unless_success(env, calls):
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    _run(env, mk_task(env))
    assert not folder.exists()
    calls.status = "failure"
    _run(env, mk_task(env / "y"))
    assert (folder / "stream.jsonl").is_file() and (folder / "stderr.txt").is_file()


def test_login_error_invalid(env, calls, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "login")
    _run(env, mk_task(env))
    assert calls.collect[0]["meta"].invalid_reason == "account"


def test_mark_in_green_stream_ignored(env, calls, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "quote")
    _run(env, mk_task(env))
    assert calls.collect[0]["meta"].invalid_reason is None


def test_fleet_setup_then_placement(env, calls, monkeypatch):
    t = mk_task(env, fleet=True)
    (t / "setup.py").write_text(SETUP)
    _run(env, t)
    order = (env / "order.log").read_text().splitlines()
    assert order[0] == "setup" and order[-1] == "claude" and len(order) == 4
    assert all(x.startswith("placement fleet placement local --plan ") for x in order[1:3])
    assert {x.rsplit(" ", 1)[1] for x in order[1:3]} == {str(calls.cleaned[0] / ".superlite"), str(calls.cleaned[0].parent / "wt2" / ".superlite")}
    # the trees after setup.py: a worktree the set-up made is never judged as the model's work
    before = calls.collect[0]["before"]
    assert before is not None and {Path(p).resolve() for p in before} == {calls.cleaned[0].resolve(), (calls.cleaned[0].parent / "wt2").resolve()}


def test_superlite_folder_kept(env, calls):
    t = mk_task(env)
    (t / "setup.py").write_text(SETUP)
    seen = []
    orig = bench_trial.bench_process.run_measured

    def spy(cmd, e, cwd, timeout, **kw):
        seen.append((cwd / ".superlite" / "kept.txt").is_file())
        return orig(cmd, e, cwd, timeout, **kw)

    bench_trial.bench_process.run_measured = spy
    try:
        _run(env, t)
    finally:
        bench_trial.bench_process.run_measured = orig
    assert seen == [True]


def test_order_collect_then_cleanup(env, calls):
    _run(env, mk_task(env))
    assert calls.events == ["collect", "cleanup"]


def test_cleanup_sees_the_workspace(env, calls):
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    _run(env, mk_task(env))
    assert calls.cleaned_exists == [True] and not folder.exists()


def test_stale_trial_folder_is_cleared(env, calls):
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    folder.mkdir(parents=True)
    (folder / "stream.jsonl").write_text(json.dumps({"type": "system", "subtype": "init", "session_id": "OLD"}) + "\n")
    (folder / "stderr.txt").write_text("OLD STDERR\n")
    _run(env, mk_task(env))
    stream, err = calls.texts[0]
    assert "OLD" not in stream and "OLD" not in err and '"s1"' in stream


def test_cleanup_on_error(env, calls, monkeypatch):
    monkeypatch.setattr(bench_trial.bench_collect, "collect_trial", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        _run(env, mk_task(env))
    assert len(calls.cleaned) == 1


def test_interrupt_skips_collect(env, calls, monkeypatch):
    monkeypatch.setattr(bench_trial.bench_process, "run_measured", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _run(env, mk_task(env))
    assert calls.collect == [] and len(calls.cleaned) == 1


def test_spawn_failure_invalid_record(env, calls, monkeypatch):
    monkeypatch.setattr(bench_trial.bench_process, "run_measured", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("claude")))
    rec = _run(env, mk_task(env))
    assert (rec.status, rec.invalid_reason) == ("invalid", "spawn") and calls.collect == [] and len(calls.cleaned) == 1


def test_exit_before_init_is_spawn(env, calls, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "boom")
    rec = _run(env, mk_task(env))
    assert (rec.status, rec.invalid_reason) == ("invalid", "spawn")


def test_placement_local_for_every_task(env, calls):
    _run(env, mk_task(env, fleet=False))
    order = (env / "order.log").read_text().splitlines()
    assert len(order) == 2 and order[0].startswith("placement fleet placement local --plan ") and order[1] == "claude"
