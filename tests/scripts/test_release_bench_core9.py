# tests/scripts/test_release_bench_core9.py: the bench step of `sl release` (CORE-9), with a fake sibling `sl`.
import os, sys
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import tools  # noqa: E402
from tools.release import release  # noqa: E402
from test_release import fx, go, kinds, repo, _no_publish  # noqa: E402,F401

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
