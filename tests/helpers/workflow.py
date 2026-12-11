"""Shared helpers: plan, orchestrator, workflow and metrics scaffolding."""

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import types
import pytest

from helpers import SCRIPTS, TESTS_SCRIPTS, make_plan
from helpers.fleet import world
from helpers.run_scripts import ENV, git, make_repo, run, write
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from superlite.metrics import cost as batch_cost
from superlite.metrics import usage as metrics
from hook_cmd import hook_argv
from superlite.workflow import finish


# --- from test_batch_cost_680.py ------------------------------------------------------------------------------

TOK0 = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "thinking": 0}

WAKE0 = {"report": 0, "busy": 0, "timeout": 0, "test_wait": 0, "lock": 0, "prompt": 0}

Q0 = {"tasks": 0, "first_time_pass": 0, "package_findings": 0, "final_rounds": 0, "final_verdicts": [], "fixer_rounds": 0}

REAL = os.environ.get("SUPERLITE_REAL") == "1"


def _usage(turns, model="opus"):
    t = dict(TOK0, input=turns, output=100 * turns, thinking=10 * turns)
    return {"turns": turns, "tokens": t, "cost_usd": 0.01 * turns, "model": model, "first": 1.0, "last": 31.0, "wall_s": 30.0,
            "kinds": {"wait": {"turns": turns, "cost_usd": 0.01 * turns}}}


def _fake_snapshot(sd, prices=None):  # fake batch_grade.snapshot: reads a marker file
    p = os.path.join(str(sd), "marker.json")
    if not os.path.isfile(p):
        return {"workers": {}, "tests": {"full": 0, "full_min": 0.0, "fast": 0, "fast_min": 0.0}, "quality": dict(Q0)}
    return json.load(open(p))


def _fake_grade(q, b):
    return dict(Q0, **q, ci_red=0, ship_reruns=0, ship_waits=0, questions=0, points=0, letter="A")


@pytest.fixture
def bc(monkeypatch):
    if not REAL:
        w = types.ModuleType("batch_waits")
        w.lead_kind = lambda blocks: "wait"
        w.waits = lambda p: {"wakeups": dict(WAKE0, report=1), "blocked_wait_s": 5.0}
        g = types.ModuleType("batch_grade")
        g.snapshot, g.grade = _fake_snapshot, _fake_grade
        monkeypatch.setattr(batch_cost, "batch_waits", w)  # batch_cost is superlite.metrics.cost: its own names, not sys.modules (W2-B)
        monkeypatch.setattr(batch_cost, "batch_grade", g)
        monkeypatch.setattr(metrics, "session_usage", lambda path, **k: _usage(2 if "a" in os.path.basename(str(path)) else 3), raising=False)
    mod = batch_cost
    yield mod


def _root(tmp_path, stops=(), argv=None):
    root = tmp_path / "main"
    sd = root / ".superlite"; sd.mkdir(parents=True)
    (sd / "metrics.jsonl").write_text("".join(json.dumps(s) + "\n" for s in stops))
    w = {"role": "lead", "tier": "opus"}
    if argv:
        w["launch"] = {"argv": argv}
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W3": w}}))
    return root


# --- from test_commit_never_silent.py -------------------------------------------------------------------------

PLAN = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T5
```

### T5 parser · Complexity 2 · Est. context 20k
**Owns:** src/a.py
"""


def setup(tmp_path, baseline=None, name="run"):
    """A repo whose plan has T5 owning src/a.py; `baseline` is the run's stable.json `baseline_dirty` (None: no run file)."""
    (tmp_path / name).mkdir()
    repo = make_repo(tmp_path / name)
    write(repo, "plan.md", PLAN)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    if baseline is not None:
        write(repo, ".superlite/stable.json", json.dumps({"baseline_dirty": baseline}))
    return repo


def commit(repo, *args, env=None):
    return run("commit_task", "T5", *args, "--plan", "plan.md", cwd=repo, env=env or ENV)


def log_text(repo):
    f = repo / ".superlite" / "incidents.jsonl"
    return f.read_text(encoding="utf-8") if f.is_file() else ""


# --- from test_final_review_check.py --------------------------------------------------------------------------

HOOK = hook_argv("final-review-check")

_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"

BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")


def final_review_check_git(cwd, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True,
                   capture_output=True)


def commit_files(cwd, names, lines=1, msg="c"):
    for n in names:
        p = Path(cwd) / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n" * lines)
    final_review_check_git(cwd, "add", "-A")
    final_review_check_git(cwd, "commit", "-m", msg)


@pytest.fixture
def repo(tmp_path):
    final_review_check_git(tmp_path, "init", "-b", "main")
    commit_files(tmp_path, ["base.txt"])
    final_review_check_git(tmp_path, "switch", "-c", "feat")
    return tmp_path


def final_review_check_run(proj, payload=None, env=None, hook=HOOK):
    e = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_STATE_DIR": "", **(env or {})}
    e.pop("SUPERLITE_FINAL_REVIEW", None) if not env or "SUPERLITE_FINAL_REVIEW" not in env else None
    return subprocess.run([BASH, *hook], input=json.dumps(payload or {}), capture_output=True,
                          text=True, env=e)


def big(repo):
    commit_files(repo, [f"src/f{i}.py" for i in range(6)])


def final_review_check_metrics(repo, rec):
    d = repo / ".superlite"
    d.mkdir(exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps(rec) + "\n")


# --- from test_finish_closeout.py -----------------------------------------------------------------------------


def run_folder(root, incidents, commit="T1 abc1234567 slug"):
    """<root>/.superlite with a run marker, a ledger and an incident log; <root>/docs/plans/plan.md -> the plan path."""
    sl = root / ".superlite"
    sl.mkdir(parents=True)
    (sl / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    (sl / "progress.md").write_text(f"- commit {commit}\n", encoding="utf-8")
    (sl / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in incidents), encoding="utf-8")
    plan = root / "docs" / "plans" / "plan.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# plan\n", encoding="utf-8")
    return plan


def finish_out(capsys, *args):
    assert finish.main(list(args)) == 0
    return capsys.readouterr().out


# --- from test_lint_frozen_sent_1315.py -----------------------------------------------------------------------

PROD = "f(x: int) -> int"


def plan(tmp_path, ids=("T1", "T2"), produces=PROD):
    return make_plan(tmp_path, [{"id": i, "time": 2, **({"produces": produces} if i == "T1" else {})} for i in ids])


# --- from test_metrics_history.py -----------------------------------------------------------------------------

SONNET = "claude-sonnet-5-5"

HAIKU = "claude-haiku-5-5"


def transcript(path, turns, model=SONNET):
    """turns: [(task heading text, [(tool name, text)] , status text)] -> an agent JSONL."""
    lines, n = [], 0
    for i, (head, tools, final) in enumerate(turns):
        t0 = 1_700_000_000 + i * 100
        lines.append({"type": "user", "timestamp": f"2026-10-18T10:{(t0 // 60) % 60:02d}:{t0 % 60:02d}Z", "message": {"role": "user", "content": head}})
        for k, (name, txt) in enumerate(tools + [(None, final)]):
            n += 1
            content = [{"type": "tool_use", "id": f"tu{n}", "name": name, "input": {"x": 1}}] if name else [{"type": "text", "text": txt}]
            lines.append({"type": "assistant", "timestamp": f"2026-10-18T10:{((t0 + 10 * (k + 1)) // 60) % 60:02d}:{(t0 + 10 * (k + 1)) % 60:02d}Z",
                          "message": {"id": f"m{n}", "model": model, "content": content,
                                      "usage": {"input_tokens": 100, "output_tokens": 200, "cache_read_input_tokens": 1000,
                                                "cache_creation_input_tokens": 500}}})
            if name:  # a repeated snapshot of the same message id must not double count
                lines.append(dict(lines[-1]))
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def setup_run(tmp_path, p=None):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    ta, tb = tmp_path / "a1.jsonl", tmp_path / "b1.jsonl"
    transcript(ta, [("Implement T1 slug", [("Bash", ""), ("Edit", "")], "Status: DONE. tests pass"),
                    ("Implement T2 feed", [("Bash", "")], "Status: DONE. ok")], model=HAIKU)  # one reused haiku agent, two tasks
    transcript(tb, [("Implement T9 big", [("Bash", ""), ("Bash", ""), ("Edit", "")], "Status: BLOCKED. need decision")])
    rows = [{"ev": "launch", "t": 1_700_000_000_000, "agent_id": "a1", "type": "superlite:implementer-haiku", "model": "haiku", "desc": "T1 slug"},
            {"ev": "launch", "t": 1_700_000_005_000, "agent_id": "b1", "type": "superlite:implementer", "model": "sonnet", "desc": "T9 big"},
            {"ev": "stop", "t": 1_700_000_190_000, "agent_id": "a1", "type": "superlite:implementer-haiku", "transcript": str(ta), "last": "Status: DONE"},
            {"ev": "stop", "t": 1_700_000_080_000, "agent_id": "b1", "type": "superlite:implementer", "transcript": str(tb), "last": "Status: BLOCKED"}]
    (sl / "metrics.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    (sl / "pool.json").write_text(json.dumps({"agents": [{"id": "a1", "tasks": ["T1", "T2"], "tier": "haiku"}, {"id": "b1", "tasks": ["T9"]}]}), encoding="utf-8")
    return sl


# --- from test_orchestrator_end_archive_843.py ----------------------------------------------------------------


def orchestrator_end_archive_git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                   check=True, capture_output=True, env=env)


def make_run(tmp_path, brief="# Lead brief: B7 (topic)\n", stable=True):
    main = tmp_path / "main"
    main.mkdir()
    orchestrator_end_archive_git(main, "init", "-q")
    (main / "f").write_text("x")
    orchestrator_end_archive_git(main, "add", "f")
    orchestrator_end_archive_git(main, "commit", "-qm", "c")
    wt = tmp_path / "wt"
    orchestrator_end_archive_git(main, "worktree", "add", "-q", str(wt), "-b", "feat")
    plans = wt / "docs" / "plans"
    plans.mkdir(parents=True)
    plan = plans / "p.md"
    plan.write_text("# plan\n")
    (plans / "p.build-report.md").write_text("report")
    (plans / "p.build-report.json").write_text("{}")
    sd = wt / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    if stable:
        (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    (sd / "progress.md").write_text("p")
    (sd / "metrics.jsonl").write_text("{}\n")
    if brief:
        (sd / "briefs" / "lead.md").write_text(brief)
    (sd / "briefs" / "T1.md").write_text("t1")
    return main, wt, sd, plan


# --- from test_packet_inline.py -------------------------------------------------------------------------------

HERE = TESTS_SCRIPTS

SCRIPT = "pt_review"  # a packaged tool: [python, ENTRY, SCRIPT]

SPEC = ("# Spec: double the value\n\n`a.py` doubles z. Ruling: keep the module flat.\n\n"
        "## Review Focus\n\n- a: numeric\n- FOCUS-LINE check the doubling\n")


def packet_inline_git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def packet_inline_repo(tmp_path: Path) -> Path:
    packet_inline_git(tmp_path, "init", "-q")
    packet_inline_git(tmp_path, "config", "user.name", "T")
    packet_inline_git(tmp_path, "config", "user.email", "t@example.com")
    packet_inline_git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("packet.md\nspec.md\nprev.md\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC, encoding="utf-8")
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "a" / "core.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    packet_inline_git(tmp_path, "add", "-A")
    packet_inline_git(tmp_path, "commit", "-qm", "base")
    (tmp_path / "a" / "core.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    return tmp_path


def packet_inline_run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, "packet", "--root", str(repo), "--out", str(repo / "packet.md"),
                           "--wait-timeout", "1", *args], capture_output=True, text=True, timeout=60)


def inline(repo: Path, *extra: str) -> str:
    base = packet_inline_git(repo, "rev-parse", "HEAD")
    r = packet_inline_run(repo, "--inline", "--spec", str(repo / "spec.md"), "--base", base, *extra)
    assert r.returncode == 0, r.stderr
    return (repo / "packet.md").read_text(encoding="utf-8")


# --- from test_plan_lead_stop_archive_1418.py -----------------------------------------------------------------


@pytest.fixture
def lead(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    main, wt, sd, plan = make_run(tmp_path, brief="# Lead brief: plan p.md\n")
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": datetime.now().isoformat(timespec="seconds")}))

    def record(**kw):
        w = {"state": "ready", "role": "lead", "pane_id": "w9:p1", "name": "lead-1", "lead_sd": str(sd),
             "worktree": str(wt), "plan": str(plan), **kw}
        w = {k: v for k, v in w.items() if v is not None}
        (world.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": w}}))

    record()
    return type("L", (), {"main": main, "wt": wt, "sd": sd, "plan": plan, "record": staticmethod(record),
                          "runs": main / ".superlite" / "runs",
                          "report": plan.with_name("p.build-report.md")})


# --- from test_routing.py -------------------------------------------------------------------------------------

MECH = ("**Kind:** mechanical\n**Components:** 1\n**LOC owned:** 60\n**Tests:** fast\n"
        "Tests: `test_{n}` asserts `{n}(2) == 4`.\n")


def task(tid, mech, mins, produces=None, consumes=None):
    body = MECH.format(n=tid.lower()) if mech else "**Components:** 3\n**LOC owned:** 300\n**Tests:** slow\n"
    lines = [f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k", f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py",
             f"**Est. time:** {mins} min", body.rstrip()]
    if produces:
        lines.append(f"**Produces:** {produces}")
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    return "\n".join(lines) + "\n\n"


def routing_plan(tmp_path, tasks, edges, name="plan.md"):
    head = ("# Plan\n**Goal:** x.\n**Tech stack:** Python\n\nGlobal constraints (from SPEC): stdlib only.\n\n```mermaid\n%% taskgraph\nflowchart LR\n"
            + "".join(f"  {a} --> {b}\n" for a, b in edges) + "```\n\n")
    p = tmp_path / name
    p.write_text(head + "".join(tasks), encoding="utf-8")
    return p


def mech_plan(tmp_path, n, name="plan.md"):
    """n independent mechanical tasks (1.5 min) beside one long design task T9, so none of them is on the critical path."""
    return routing_plan(tmp_path, [task(f"T{i}", True, 1.5) for i in range(1, n + 1)] + [task("T9", False, 6)], [], name=name)


# --- from test_review_hold_741.py -----------------------------------------------------------------------------

REVIEW_HOLD_PLAN = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

## Package: core (lib)

### T1 first · Complexity 3 · Est. context 30k
**Owns:** src/a.py

### T2 second · Complexity 3 · Est. context 30k
**Owns:** src/a.py, src/b.py

### T3 third · Complexity 3 · Est. context 30k
**Owns:** src/b.py

### T4 alone · Complexity 6 · Est. context 30k
**Owns:** src/z.py
"""


# --- from test_spawn_free.py ----------------------------------------------------------------------------------

SPAWN_FREE_ENV = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SL", "SUPERLITE_PYTHON")}

SPAWN_FREE_ENV["SUPERLITE_BASH"] = str(HERE / "no-such-bash")  # a spawn through sl would fail

SPAWN_FREE_ENV["SUPERLITE_PROBE_RUN"] = str(HERE / "no_such_probe.py")

SPAWN_FREE_ENV["SUPERLITE_AUTOCOMMIT"] = "1"  # these tests assert real commits


def spawn_free_run(script, *args, cwd=None):
    return subprocess.run([sys.executable, str(ENTRY), script, *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=SPAWN_FREE_ENV, encoding="utf-8")


def spawn_free_git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def spawn_free_write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


# --- from test_wave0.py ---------------------------------------------------------------------------------------

HEAD = """# Plan
**Goal:** build it.
{stack}

Global constraints (from SPEC): {constraints}

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

"""

TASK = """### {tid} {title} · Complexity 3 · Est. context 30k
**Owns:** {owns}
**Est. time:** 2 min
{extra}**Produces:** {produces}

"""


def wave0_plan(tmp_path, stack, constraints, tasks, name="plan.md"):
    text = HEAD.format(stack=stack, constraints=constraints) + "".join(
        TASK.format(extra=t.get("extra", ""), **{k: t[k] for k in ("tid", "title", "owns", "produces")}) for t in tasks)
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p

PY = [{"tid": "T1", "title": "slug", "owns": "src/pkg/slug.py, tests/test_slug.py", "produces": "pkg.slug.slugify(text: str) -> str"},
      {"tid": "T2", "title": "feed", "owns": "src/pkg/feed.py, tests/test_feed.py", "produces": "pkg.feed.build(items: list[str]) -> str",
       "extra": "**Consumes:** pkg.slug.slugify(text: str) -> str\n"}]
