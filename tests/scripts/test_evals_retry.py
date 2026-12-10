import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import evals_retry  # noqa: E402


def case(name, score, runs):
    agg = {} if score is None else {"score": score}
    return {"name": name, "aggregates": agg, "arms": {"with": [{"passed": p} for p in runs]}}


def result(cases, partial=False, threshold=1.0):
    return {"partial": partial, "suite": {"threshold": threshold}, "cases": cases}


def test_disagreeing_cases_are_retried():
    r = result([case("a", 0.5, [True, False]), case("ok", 1.0, [True, True]), case("b", 0.5, [False, True])])
    assert evals_retry.retry_cases(r) == (["a", "b"], "")


def test_no_retry_reasons():
    dis = case("a", 0.5, [True, False])
    assert evals_retry.retry_cases(result([dis, case("z", 0.0, [False, False])])) == ([], "z failed every run")
    assert evals_retry.retry_cases(result([case("ok", 1.0, [True, True])])) == ([], "no failing case")
    assert evals_retry.retry_cases(result([case("m", 0.6, [True, False])], threshold=0.5)) == ([], "no failing case")
    assert evals_retry.retry_cases(result([case("n", None, [True, False])])) == ([], "n failed every run")
    assert evals_retry.retry_cases(result([dis], partial=True)) == ([], "partial run")


def test_unsafe_case_name_is_not_retried():
    r = result([case("x; rm -rf /", 0.5, [True, False])])
    assert evals_retry.retry_cases(r) == ([], "unsafe case name: x; rm -rf /")


def test_cli_exit_codes(tmp_path, capsys):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(result([case("a", 0.5, [True, False]), case("b", 0.5, [False, True])])))
    assert evals_retry.main([str(p)]) == 0
    cap = capsys.readouterr()
    assert cap.out == "a\nb\n"
    p.write_text(json.dumps(result([case("a", 0.0, [False, False])])))
    assert evals_retry.main([str(p)]) == 1
    cap = capsys.readouterr()
    assert cap.out == "" and "a failed every run" in cap.err
    assert evals_retry.main([str(tmp_path / "missing.json")]) == 2
    p.write_text("not json")
    assert evals_retry.main([str(p)]) == 2


FAKE = """#!/usr/bin/env python3
import json, os, sys, tempfile
from pathlib import Path
base = Path(__file__).parent
with open(base / "calls.log", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
target = Path(sys.argv[3])
files = sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file() or p.is_symlink())
(base / "target.log").write_text(str(target) + "\\n" + "\\n".join(files) + "\\n")
(base / "modes.log").write_text("".join(f"{os.lstat(target / f).st_mode & 0o777:o} {f}\\n" for f in files))
(base / "links.log").write_text("".join(f"{f} {os.readlink(target / f)}\\n" for f in files if (target / f).is_symlink()))
lines = (base / "queue.txt").read_text().splitlines()
head, rest = lines[0], lines[1:]
(base / "queue.txt").write_text("\\n".join(rest) + ("\\n" if rest else ""))
code, _, payload = head.partition("|")
k = 0
while '"@KEEP@"' in payload:
    k += 1
    d = Path(tempfile.mkdtemp(prefix="e-", dir=str(Path("/") / "tmp")))
    (d / "out").mkdir()
    (d / "out" / "trace.jsonl").write_text(json.dumps({"n": k}))
    (d / "sealed").mkdir()
    (d / "sealed").chmod(0)
    d.chmod(0o500)
    with open(base / "kept.log", "a") as f:
        f.write(str(d) + "\\n")
    payload = payload.replace('"@KEEP@"', json.dumps(str(d / "out" / "trace.jsonl")), 1)
if payload:
    out = sys.argv[sys.argv.index("--json") + 1]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(payload)
sys.exit(int(code))
"""

DIS = json.dumps(result([case("ai-asks-once", 0.5, [True, False])]))
ALL = json.dumps(result([case("ai-asks-once", 0.0, [False, False])]))


def run_sh(tmp_path, queue, git=True, bare=False):
    (tmp_path / "scripts").mkdir()
    for n in ("evals.sh", "evals_retry.py", "evals_traces.py"):
        shutil.copy(ROOT / "scripts" / n, tmp_path / "scripts" / n)
    (tmp_path / ".gitignore").write_text(".claude/worktrees/\n.superlite/\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text(FAKE)
    (fake / "claude").chmod(0o755)
    (fake / "queue.txt").write_text("\n".join(queue) + "\n")
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if git:
        subprocess.run(["git", "init", "-q", *(["--bare"] if bare else [])], cwd=tmp_path, env=genv, check=True)
    env = dict(genv, PATH=f"{fake}{os.pathsep}{genv['PATH']}")
    r = subprocess.run(["bash", str(tmp_path / "scripts/evals.sh"), "--runs", "1"], env=env,
                       capture_output=True, text=True, cwd=tmp_path)
    log = fake / "calls.log"
    calls = log.read_text().splitlines() if log.exists() else []
    return r, calls


def test_evals_sh_retries_once_and_turns_green(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS}", "0"])
    assert r.returncode == 0, r.stderr
    assert len(calls) == 2
    assert "--runs 1 --case ai-asks-once --json evals/results/retry-ai-asks-once.json" in calls[1]
    assert "evals: retry once: ai-asks-once (its runs disagreed)" in r.stderr


def test_evals_sh_no_retry_paths(tmp_path):
    (tmp_path / "a").mkdir()
    r, calls = run_sh(tmp_path / "a", [f"1|{ALL}"])
    assert r.returncode == 1 and len(calls) == 1
    (tmp_path / "b").mkdir()
    r, calls = run_sh(tmp_path / "b", ["2"])
    assert r.returncode == 2 and len(calls) == 1
    (tmp_path / "c").mkdir()
    r, calls = run_sh(tmp_path / "c", [f"1|{DIS}", "1"])
    assert r.returncode == 1 and len(calls) == 2
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "evals" / "results").mkdir(parents=True)
    (tmp_path / "d" / "evals" / "results" / "last.json").write_text(DIS)
    r, calls = run_sh(tmp_path / "d", ["1"])
    assert r.returncode == 1 and len(calls) == 1


DIS2 = json.dumps(result([case("ai-asks-once", 0.5, [True, False]), case("debug-flow", 0.5, [False, True])]))


def test_evals_sh_retries_every_case_after_a_red_retry(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", "1", "0"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 3
    assert "--case ai-asks-once --json evals/results/retry-ai-asks-once.json" in calls[1]
    assert "--case debug-flow --json evals/results/retry-debug-flow.json" in calls[2]
    assert "evals: still red after one retry: ai-asks-once" in r.stderr


def test_evals_sh_stops_at_a_retry_that_crashes(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", "2"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 2


RETRY_RED = json.dumps(result([case("ai-asks-once", 0.0, [False, False])]))
RETRY_GREEN = json.dumps(result([case("debug-flow", 1.0, [True, True])]))


def test_evals_sh_red_retry_leaves_only_that_case_red(tmp_path):
    import test_layers
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", f"1|{RETRY_RED}", f"0|{RETRY_GREEN}"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 3
    assert test_layers.evals_red(tmp_path / "evals" / "results") == ["ai-asks-once"]


def commit_all(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, env=env, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   cwd=tmp_path, env=env, check=True)


def run_sh_committed(tmp_path, queue, setup, umask=None):
    """Run evals.sh after `setup` made files and they were committed; setup may return a post-commit hook."""
    (tmp_path / "scripts").mkdir()
    for n in ("evals.sh", "evals_retry.py", "evals_traces.py"):
        shutil.copy(ROOT / "scripts" / n, tmp_path / "scripts" / n)
    (tmp_path / ".gitignore").write_text(".claude/worktrees/\n.superlite/\n")
    env0 = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env0, check=True)
    after = setup(tmp_path)
    commit_all(tmp_path)
    if after:
        after(tmp_path)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text(FAKE)
    (fake / "claude").chmod(0o755)
    (fake / "queue.txt").write_text("\n".join(queue) + "\n")
    env = dict(env0, PATH=f"{fake}{os.pathsep}{env0['PATH']}")
    r = subprocess.run(["bash", str(tmp_path / "scripts/evals.sh"), "--runs", "1"], env=env,
                       capture_output=True, text=True, cwd=tmp_path,
                       preexec_fn=(lambda: os.umask(umask)) if umask is not None else None)
    log = fake / "calls.log"
    return r, (log.read_text().splitlines() if log.exists() else []), fake


def test_evals_sh_runs_on_a_copy_of_the_listed_files(tmp_path):
    def setup(p):
        (p / "a.txt").write_text("a")
        return lambda q: [(q / "b.txt").write_text("b"),
                          (q / ".claude/worktrees/w").mkdir(parents=True),
                          (q / ".claude/worktrees/w/x.txt").write_text("x"),
                          (q / ".superlite/runs").mkdir(parents=True),
                          (q / ".superlite/runs/r.txt").write_text("r")]
    r, calls, fake = run_sh_committed(tmp_path, ["0"], setup)
    assert r.returncode == 0, r.stderr
    target, *files = (fake / "target.log").read_text().splitlines()
    assert target != str(tmp_path) and not Path(target).exists()
    for f in ("a.txt", "b.txt", ".gitignore", "scripts/evals.sh", "scripts/evals_retry.py", "scripts/evals_traces.py"):
        assert f in files
    assert not [f for f in files if f.startswith((".claude/", ".superlite/"))]


def test_evals_sh_skips_a_deleted_last_file(tmp_path):
    def setup(p):
        (p / "zz.txt").write_text("z")
        return lambda q: (q / "zz.txt").unlink()
    r, calls, fake = run_sh_committed(tmp_path, ["0"], setup)
    assert r.returncode == 0, r.stderr
    assert len(calls) == 1
    assert "zz.txt" not in (fake / "target.log").read_text().splitlines()


def test_evals_sh_writes_results_into_the_checkout(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS}", "0"])
    assert r.returncode == 0, r.stderr
    assert all("--keep-temp" in c for c in calls)
    m = re.search(rf"--output-dir {re.escape(str(tmp_path))}/evals/results/(\d{{4}}-\d\d-\d\dT\d\d-\d\d-\d\dZ-\d+)(?: |$)", calls[0])
    assert m, calls[0]
    assert f"--output-dir {tmp_path}/evals/results/{m.group(1)}-retry-ai-asks-once" in calls[1]


def test_evals_sh_retry_ignores_a_stale_retry_json(tmp_path):
    d = Path(tempfile.mkdtemp(prefix="e-", dir=str(Path("/") / "tmp")))
    try:
        (d / "out").mkdir()
        (d / "out" / "trace.jsonl").write_text("{}")
        stale = {"name": "ai-asks-once", "aggregates": {"score": 0.0},
                 "arms": {"with": [{"passed": False, "tracePath": str(d / "out" / "trace.jsonl")}]}}
        res = tmp_path / "evals" / "results"
        res.mkdir(parents=True)
        (res / "retry-ai-asks-once.json").write_text(json.dumps(result([stale])))
        r, calls = run_sh(tmp_path, [f"1|{DIS}", "2"])
        assert r.returncode == 1, r.stderr
        assert len(calls) == 2
        assert d.exists()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_evals_sh_copy_keeps_modes_and_skips_nested_repos(tmp_path):
    def setup(p):
        (p / "hooks").mkdir()
        (p / "hooks" / "h").write_text("h")
        (p / "hooks" / "h").chmod(0o755)
        (p / "skills").mkdir()
        (p / "skills" / "s.md").write_text("s")
        (p / "skills" / "s.md").chmod(0o644)
        os.symlink("skills/s.md", p / "l.md")
        os.symlink("missing", p / "d.md")
        os.symlink("skills", p / "k")
        (p / ".gitignore").write_text(".claude/worktrees/\n")

        def after(q):
            (q / "nested").mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            subprocess.run(["git", "init", "-q"], cwd=q / "nested", env=env, check=True)
            (q / "nested" / "f").write_text("f")
            (q / ".superlite" / "runs").mkdir(parents=True)
            (q / ".superlite" / "runs" / "r.txt").write_text("r")
        return after
    r, calls, fake = run_sh_committed(tmp_path, ["0"], setup, umask=0o077)
    assert r.returncode == 0, r.stderr
    modes = dict(line.split(" ", 1)[::-1] for line in (fake / "modes.log").read_text().splitlines())
    assert modes["hooks/h"] == "755" and modes["skills/s.md"] == "644"
    files = (fake / "target.log").read_text().splitlines()[1:]
    assert "k/s.md" not in files and "nested/f" not in files and ".superlite/runs/r.txt" not in files
    links = dict(line.split(" ", 1) for line in (fake / "links.log").read_text().splitlines())
    assert links == {"l.md": "skills/s.md", "d.md": "missing", "k": "skills"}
    # links are kept as links with their original targets
    assert not [f for f in files if f.startswith("k/")]


def test_evals_sh_refuses_outside_a_git_checkout(tmp_path):
    r, calls = run_sh(tmp_path, ["0"], git=False)
    assert r.returncode == 2 and calls == []
    assert "is not a git checkout" in r.stderr
    assert not (tmp_path / "evals" / "results").exists()


def test_evals_sh_refuses_in_a_bare_repository(tmp_path):
    r, calls = run_sh(tmp_path, ["0"], bare=True)
    assert r.returncode == 2 and calls == []
    assert "is not a git checkout" in r.stderr
    assert not (tmp_path / "evals" / "results").exists()


def kept_case(runs_with, runs_without):
    run = lambda p: {"passed": p, "tracePath": "@KEEP@"}  # noqa: E731
    return {"name": "ai-asks-once", "aggregates": {"score": 0.0},
            "arms": {"with": [run(p) for p in runs_with], "without": [run(p) for p in runs_without]}}


def gone(fake):
    return [d for d in (fake / "kept.log").read_text().splitlines() if Path(d).exists()]


def test_evals_sh_keeps_traces_of_failed_with_runs(tmp_path):
    K = json.dumps(result([kept_case([False, False], [False])]))
    r, calls = run_sh(tmp_path, [f"1|{K}"])
    assert r.returncode == 1, r.stderr
    (stamp,) = (tmp_path / "evals" / "results").glob("2*")
    tr = stamp / "traces"
    assert (tr / "ai-asks-once-with-1.jsonl").read_text() == '{"n": 1}'
    assert (tr / "ai-asks-once-with-2.jsonl").read_text() == '{"n": 2}'
    assert len(list(tr.iterdir())) == 2
    assert gone(tmp_path / "bin") == []
    assert "evals: kept 2 traces of failed with-plugin runs in" in r.stderr


def test_evals_sh_cleans_kept_folders_after_a_cost_ceiling_stop(tmp_path):
    P = json.dumps(dict(result([kept_case([True, False], [])]), partial=True))
    r, calls = run_sh(tmp_path, [f"2|{P}"])
    assert r.returncode == 2, r.stderr
    assert len(calls) == 1
    (stamp,) = (tmp_path / "evals" / "results").glob("2*")
    assert (stamp / "traces" / "ai-asks-once-with-2.jsonl").exists()
    assert not (stamp / "traces" / "ai-asks-once-with-1.jsonl").exists()
    assert gone(tmp_path / "bin") == []
