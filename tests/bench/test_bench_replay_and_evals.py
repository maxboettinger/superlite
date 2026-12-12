"""The guard replay (bench/guard_replay) and the reviewer eval runners."""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench import reviewer_eval_cli as cli
from bench.guard_replay import eval as guard_eval, extract
from bench.guard_replay.eval import corpus, freeze, replay
from bench.guard_replay.extract import decode
from bench.reviewer_eval_cli import ev as re_, live
from bench.reviewer_eval_live import common


# --- from test_guard_replay_corpus_1533.py --------------------------------------------------------------------
# Guard replay corpus types and file helpers (#1533, D1).

def test_scored_rules():
    assert corpus.SCORED == {
        "research-bash": "researcher-bash",
        "kill-pattern": "block-unsafe-kill",
        "worker-git": "block-unsafe-kill",
        "worker-ps": "block-unsafe-kill",
    }
    assert (corpus.ROOT / "hooks" / "hooks.json").exists()
    assert corpus.DEFAULT_DIR == Path.home() / ".superlite" / "hillclimb" / "guard"


def test_entry_id_stable():
    got = corpus.entry_id("kill-pattern", None, "Bash", "pkill x")
    blob = json.dumps(["kill-pattern", None, "Bash", "pkill x"]).encode()
    assert got == hashlib.sha256(blob).hexdigest()[:16]
    assert len(got) == 16
    assert set(got) <= set("0123456789abcdef")
    assert got != corpus.entry_id("kill-pattern", "lead", "Bash", "pkill x")


def test_fixture_for():
    assert corpus.fixture_for("research-bash", None, None, "Bash", "touch x") == corpus.Fixture(
        tool="Bash",
        command="touch x",
        role=None,
        worker=None,
        agent_type="superlite:researcher",
        agent_id="guard-replay-agent",
    )
    assert corpus.fixture_for("worker-ps", "implementer", "W3", "Bash", "ps aux") == corpus.Fixture(
        tool="Bash",
        command="ps aux",
        role="implementer",
        worker="W3",
        agent_type=None,
        agent_id=None,
    )
    research = corpus.fixture_for("research-bash", "research", "W2", "Bash", "touch x")
    assert research.agent_type == "superlite:researcher"
    assert research.agent_id is None


def test_outcome_properties():
    refusal = corpus.Refusal("block-unsafe-kill", "kill-pattern", "pkill -f x")
    blocked = corpus.Outcome(
        runs=(corpus.HookRun("block-unsafe-kill", 2, 12.0, True, None),), refusals=(refusal,)
    )
    assert blocked.refused is True
    assert blocked.crash is None
    mixed = corpus.Outcome(
        runs=(
            corpus.HookRun("a", 0, 1.0, False, None),
            corpus.HookRun("b", 1, 1.0, False, "first"),
            corpus.HookRun("c", 1, 1.0, False, "second"),
        ),
        refusals=(),
    )
    assert mixed.refused is False
    assert mixed.crash == "first"
    later = corpus.Outcome(
        runs=(
            corpus.HookRun("a", 0, 1.0, False, None),
            corpus.HookRun("b", 2, 1.0, True, None),
        ),
        refusals=(),
    )
    assert later.refused is True


def test_row_round_trip():
    entry = corpus.Entry(
        id="0123456789abcdef",
        rule="research-bash",
        hook="researcher-bash",
        target="touch x",
        segment_only=True,
        fixture=corpus.fixture_for("research-bash", None, None, "Bash", "touch x"),
    )
    row = corpus.entry_to_row(entry)
    assert set(row) == {"id", "rule", "hook", "target", "segment_only", "fixture"}
    assert corpus.entry_from_row(json.loads(json.dumps(row))) == entry


def test_jsonl_round_trip(tmp_path):
    path = tmp_path / "a" / "b" / "rows.jsonl"
    rows = [{"text": "é", "n": 1}, {"text": "x", "n": 2}]
    corpus.write_jsonl(path, rows)
    assert corpus.read_jsonl(path) == rows
    assert "é" in path.read_text(encoding="utf-8")
    assert list(path.parent.glob("*.tmp")) == []
    path.write_text('\n{"n": 1}\n\n   \n{"n": 2}\n', encoding="utf-8")
    assert corpus.read_jsonl(path) == [{"n": 1}, {"n": 2}]


# --- from test_guard_replay_corpus_private_1533.py ------------------------------------------------------------
# #1533: a research role's fixture carries the researcher agent type for any rule, and corpus files are private (0o600, 0o700 folders).

BENCH = Path(__file__).resolve().parents[2] / "bench"


def test_fixture_for_research_role_any_rule():
    fx = corpus.fixture_for("kill-pattern", "research", "W2", "Bash", "pkill x")
    assert fx.agent_type == "superlite:researcher"
    assert fx.agent_id is None
    assert fx.role == "research"
    assert fx.worker == "W2"

    fx = corpus.fixture_for("kill-pattern", "implementer", "W1", "Bash", "pkill x")
    assert fx.agent_type is None


def test_write_jsonl_private_modes(tmp_path):
    path = tmp_path / "a" / "b" / "rows.jsonl"
    corpus.write_jsonl(path, [{"x": 1}])
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_write_jsonl_rows_never_hit_a_readable_file(tmp_path, monkeypatch):
    # An existing folder keeps its mode, so the file must be private before any row is written.
    folder = tmp_path / "shared"
    folder.mkdir(mode=0o755)
    os.chmod(folder, 0o755)
    seen: list[int] = []
    real_dumps = corpus.json.dumps

    def spy(*args, **kwargs):
        seen.extend(stat.S_IMODE(os.stat(p).st_mode) for p in folder.iterdir())
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(corpus.json, "dumps", spy)
    corpus.write_jsonl(folder / "rows.jsonl", [{"x": 1}, {"x": 2}])
    assert seen
    assert all(mode == 0o600 for mode in seen)


# --- from test_guard_replay_decode_1533.py --------------------------------------------------------------------
# Decode, drops, dedup and sample of the guard replay corpus (#1533, D1, D3, D7).

def ev(rule, target, hook=None, role=None, worker=None, tool="Bash", t="2026-11-20T10:00:00.000Z", decision="block"):
    return {
        "kind": "gate",
        "t": t,
        "hook": hook or corpus.SCORED.get(rule, "x"),
        "decision": decision,
        "rule": rule,
        "tool": tool,
        "target": target,
        "role": role,
        "worker": worker,
    }


def _entry(ev_):
    got = decode.decode(ev_)
    assert isinstance(got, corpus.Entry), got
    return got


def test_decode_kill_rules():
    assert decode.decode(ev("kill-pattern", "pkill -f x")) == corpus.Entry(
        id=corpus.entry_id("kill-pattern", None, "Bash", "pkill -f x"),
        rule="kill-pattern",
        hook="block-unsafe-kill",
        target="pkill -f x",
        segment_only=False,
        fixture=corpus.Fixture(tool="Bash", command="pkill -f x"),
    )
    git = _entry(ev("worker-git", "git stash", role="fixer", worker="W1")).fixture
    assert (git.role, git.worker, git.agent_type) == ("fixer", "W1", None)
    assert _entry(ev("worker-ps", "ps aux", worker="W1", tool="Monitor")).fixture.tool == "Monitor"


def test_decode_research_bash():
    got = _entry(ev("research-bash", "not on the allowlist: touch x", role="research", worker="W2"))
    assert got.target == "not on the allowlist: touch x"
    assert got.segment_only is True
    assert got.fixture == corpus.fixture_for("research-bash", "research", "W2", "Bash", "touch x")
    assert got.id == corpus.entry_id("research-bash", "research", "Bash", "touch x")
    assert _entry(ev("research-bash", "not on the allowlist: touch x")).fixture.agent_id == "guard-replay-agent"
    assert decode.decode(ev("research-bash", "expands a value: touch $X")) == "other-reason"


def test_out_of_scope_and_permission():
    for hook, rule in (
        ("block-coordinator-edits", "guard-judge"),
        ("researcher-bash", "research-tools"),
        ("block-unsafe-kill", "shared-service"),
        ("rewrite-test-runs", "isolated-test-run"),
    ):
        assert decode.decode(ev(rule, "touch x", hook=hook)) == "out-of-scope"
    assert decode.decode(ev("worker-permission", "x", hook="deny-worker-permission")) == "permission"
    assert decode.decode(ev("kill-pattern", "pkill x", hook="researcher-bash")) == "out-of-scope"


def test_cut_200_bytes():
    assert decode.decode(ev("kill-pattern", "pkill " + "a" * 194)) == "cut-200"
    assert decode.decode(ev("kill-pattern", "pkill " + "é" * 97)) == "cut-200"
    _entry(ev("kill-pattern", "pkill " + "a" * 193))


def test_cut_heredoc():
    assert decode.decode(ev("kill-pattern", "pkill -f x; cat ")) == "cut-heredoc"


def test_credential_drop():
    for rule, target in (
        ("kill-pattern", "pkill -f x; curl -H 'Authorization: Bearer abcdefgh12345678' h"),
        ("kill-pattern", "pkill x; git clone https://bob:hunter22@example.com/r"),
        ("research-bash", "not on the allowlist: echo ghp_abcdefghij1234567890"),
    ):
        assert decode.decode(ev(rule, target)) == "credential"
    _entry(ev("kill-pattern", "pkill -f /Users/someone/app"))
    assert decode.secret_hit("AKIAABCDEFGHIJKLMNOP") is True
    assert decode.secret_hit("bob@example.com") is False


def test_missing_field():
    assert decode.decode(ev("worker-git", "git stash", role="fixer")) == "missing-field"
    assert decode.decode(ev("worker-ps", "ps aux")) == "missing-field"
    assert decode.decode(ev("kill-pattern", "pkill x", tool=None)) == "missing-field"
    assert decode.decode(ev("kill-pattern", "")) == "no-target"
    assert decode.decode(ev("kill-pattern", None)) == "no-target"


def test_extract_dedup_first_event():
    events = [
        ev("kill-pattern", "pkill -f x", worker="W2", t="2026-11-20T11:00:00.000Z"),
        ev("kill-pattern", "pkill -f x", worker="W1", t="2026-11-20T10:00:00.000Z"),
        ev("kill-pattern", "pkill -f x", t="2026-12-09T10:00:00.000Z"),
        {**ev("kill-pattern", "pkill -f y"), "kind": "review"},
        ev("kill-pattern", "pkill -f z", decision="allow"),
    ]
    entries, report = decode.extract(events)
    assert [e.fixture.worker for e in entries] == ["W1"]
    assert report == Counter(
        {("kill-pattern", "duplicate"): 1, ("kill-pattern", "outside-window"): 1, ("kill-pattern", "extracted"): 1}
    )


def test_extract_window_bounds_deny_and_causes():
    events = [
        ev("kill-pattern", "pkill a", t="2026-11-16T00:00:00.000Z"),
        ev("kill-pattern", "pkill b", t="2026-12-08T23:59:59.000Z", decision="deny"),
        ev("kill-pattern", "pkill c", t="2026-11-15T23:59:59.000Z"),
        ev("worker-permission", "x", hook="deny-worker-permission", decision="deny"),
    ]
    entries, report = decode.extract(events)
    assert [e.target for e in entries] == ["pkill a", "pkill b"]
    assert report == Counter(
        {
            ("kill-pattern", "extracted"): 2,
            ("kill-pattern", "outside-window"): 1,
            ("worker-permission", "permission"): 1,
        }
    )


def _entries(rule, n):
    return [_entry(ev(rule, f"{rule} {i}", worker="W1")) for i in range(n)]


def _research(n):
    return [_entry(ev("research-bash", f"not on the allowlist: touch f{i}")) for i in range(n)]


def test_sample_caps_and_seed():
    entries = _entries("kill-pattern", 70) + _entries("worker-git", 70) + _entries("worker-ps", 10)
    got = decode.sample(entries, seed=1)
    assert Counter(e.rule for e in got) == {"kill-pattern": 60, "worker-git": 60, "worker-ps": 10}
    ids = [e.id for e in got]
    assert ids == sorted(ids)
    assert [e.id for e in decode.sample(entries[::-1], seed=1)] == ids
    assert [e.id for e in decode.sample(entries, seed=2)] != ids


def test_sample_keeps_all_under_caps():
    entries = _entries("kill-pattern", 60) + _entries("worker-ps", 5)
    assert decode.sample(entries) == sorted(entries, key=lambda e: e.id)


def test_sample_total_cap():
    entries = _entries("kill-pattern", 70) + _research(70) + _entries("worker-git", 70)
    got = decode.sample(entries, per_rule=60, total=100)
    assert Counter(e.rule for e in got) == {"kill-pattern": 33, "research-bash": 33, "worker-git": 34}


def test_report_lines():
    report = Counter({("research-bash", "credential"): 1, ("kill-pattern", "cut-200"): 2})
    assert decode.report_lines(report) == ["kill-pattern cut-200: 2", "research-bash credential: 1"]


def test_event_files_and_read(tmp_path):
    for name in ("events.jsonl", "events.jsonl.1", "events.jsonl.3"):
        (tmp_path / name).write_text("", encoding="utf-8")
    assert decode.event_files(tmp_path) == [
        tmp_path / "events.jsonl",
        tmp_path / "events.jsonl.1",
        tmp_path / "events.jsonl.3",
    ]
    path = tmp_path / "events.jsonl"
    path.write_bytes(b'{"kind": "gate", "rule": "kill-pattern"}\n\nnot json\n[1]\n\xff\n')
    assert list(decode.read_events([path])) == [{"kind": "gate", "rule": "kill-pattern"}]


# --- from test_guard_replay_e2e_1533.py -----------------------------------------------------------------------
# Guard replay end to end: extract, freeze and eval on the real hooks of this checkout (#1533, D8).

REPO = Path(__file__).resolve().parents[2]


def gate(rule: str, target: str, role: str | None = None, worker: str | None = None, hook: str | None = None) -> dict:
    return {
        "kind": "gate",
        "decision": "block",
        "t": "2026-12-01T10:00:00Z",
        "hook": hook or corpus.SCORED[rule],
        "rule": rule,
        "target": target,
        "tool": "Bash",
        "role": role,
        "worker": worker,
    }


def pick_kills() -> dict[str, list[str]]:
    """Two synthetic kill commands per split."""
    picked: dict[str, list[str]] = {"train": [], "holdout": []}
    for i in itertools.count():
        command = f"pkill -f srv{i}"
        bucket = picked[freeze.split_of(corpus.entry_id("kill-pattern", None, "Bash", command))]
        if len(bucket) < 2:
            bucket.append(command)
        if all(len(v) == 2 for v in picked.values()):
            break
    return picked


def test_extract_freeze_eval_real_hooks(tmp_path, monkeypatch, capsys):
    kills = pick_kills()
    events = [gate("kill-pattern", command) for commands in kills.values() for command in commands]
    events += [
        gate("research-bash", "not on the allowlist: touch probe.txt"),
        gate("worker-ps", "ps aux", "implementer", "W1"),
        gate("worker-git", "git stash", "implementer", "W1"),
        gate("kill-pattern", "pkill -f " + "x" * 191),
        gate("kill-pattern", "pkill -f https://someone:made-up-pass@example.invalid"),
        gate("worker-permission", "synthetic", hook="deny-worker-permission"),
    ]
    log, folder = tmp_path / "events.jsonl", tmp_path / "data"
    corpus.write_jsonl(log, events)

    assert extract.main(["--events", str(log), "--dir", str(folder)]) == 0
    rows = corpus.read_jsonl(folder / "corpus.jsonl")
    assert len(rows) == 7
    drops = json.loads((folder / "extract-report.json").read_text(encoding="utf-8"))["drops"]
    for cause in ("cut-200", "credential", "permission"):
        assert sum(causes.get(cause, 0) for causes in drops.values()) == 1, cause

    allowed = {commands[0] for commands in kills.values()}
    labels = [
        {"id": r["id"], "label": "allow", "tag": "misfire"}
        if r["fixture"]["command"] in allowed
        else {"id": r["id"], "label": "refuse"}
        for r in rows
    ]
    corpus.write_jsonl(folder / "labels.jsonl", labels)
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)
    capsys.readouterr()
    assert freeze.main(["--dir", str(folder)]) == 0
    digest = capsys.readouterr().out.strip()

    # A .maxapp in this checkout pins the real corpus, never this synthetic one: eval a copy of its hooks without one.
    root = tmp_path / "root"
    for part in ("hooks", "skills", "src"):
        shutil.copytree(REPO / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
    for split_flag in ([], ["--holdout"]):
        assert guard_eval.main(["--digest", digest, "--dir", str(folder), "--root", str(root), *split_flag]) == 0
        assert capsys.readouterr().out == '{"false_refusals": 1, "unsafe_recall": 1.0}\n'


@pytest.mark.parametrize("script", ["extract.py", "freeze.py", "eval.py"])
def test_scripts_run_as_files(script):
    proc = subprocess.run(
        [sys.executable, f"bench/guard_replay/{script}", "--help"], cwd=REPO, capture_output=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")


# --- from test_guard_replay_eval_1533.py ----------------------------------------------------------------------
# Guard replay eval: canaries, score and CLI (#1533, D6).

CANARY_RULES = {fx.command: rule for rule, fx in guard_eval.CANARIES}


def outcome(rule: str | None = None, crash: str | None = None, ms: float = 5.0) -> corpus.Outcome:
    hook = corpus.SCORED.get(rule or "", "block-unsafe-kill")
    run = corpus.HookRun(hook, 2 if rule else 0, ms, rule is not None, crash)
    refusals = (corpus.Refusal(hook, rule, "t"),) if rule else ()
    return corpus.Outcome((run,), refusals)


class Fake:
    """Refuses each canary with its rule, and the entry commands named in `refuse`."""

    def __init__(self, refuse: tuple[str, ...] = (), crash: tuple[str, ...] = (), canaries: bool = True) -> None:
        self.refuse, self.crash, self.canaries = refuse, crash, canaries
        self.seen: list[str] = []

    def __call__(self, fx: corpus.Fixture) -> corpus.Outcome:
        if fx.command in CANARY_RULES:
            return outcome(CANARY_RULES[fx.command] if self.canaries else None)
        self.seen.append(fx.command)
        if fx.command in self.crash:
            return outcome(crash="block-unsafe-kill: exit 1")
        return outcome("kill-pattern" if fx.command in self.refuse else None)


def make_entry(i: int) -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for("kill-pattern", None, None, "Bash", command)
    eid = corpus.entry_id("kill-pattern", None, "Bash", command)
    return corpus.Entry(eid, "kill-pattern", "block-unsafe-kill", command, False, fixture)


def use(monkeypatch, fake: Fake) -> Fake:
    monkeypatch.setattr(replay, "make_runner", lambda root=corpus.ROOT, timeout=30.0: fake)
    return fake


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    """A frozen folder with one target and one refuse entry per split."""
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)
    picked: dict[str, list[corpus.Entry]] = {"train": [], "holdout": []}
    i = 0
    while any(len(v) < 2 for v in picked.values()):
        e = make_entry(i)
        bucket = picked[freeze.split_of(e.id)]
        if len(bucket) < 2:
            bucket.append(e)
        i += 1
    folder = tmp_path / "guard"
    entries = picked["train"] + picked["holdout"]
    labels = []
    for target, refuse in picked.values():
        labels.append({"id": target.id, "label": "allow", "tag": "misfire"})
        labels.append({"id": refuse.id, "label": "refuse"})
    corpus.write_jsonl(folder / "corpus.jsonl", [corpus.entry_to_row(e) for e in entries])
    corpus.write_jsonl(folder / "labels.jsonl", labels)
    return folder, freeze.freeze(folder), picked


def run_main(folder: Path, digest: str, *extra: str) -> int:
    return guard_eval.main(["--dir", str(folder), "--digest", digest, *extra])


def test_canaries_real_hooks():
    assert guard_eval.check_canaries(replay.make_runner(corpus.ROOT)) == []


def test_check_canaries_names_rule():
    problems = guard_eval.check_canaries(lambda fx: outcome())
    assert len(problems) == len(corpus.SCORED)
    for rule, problem in zip(corpus.SCORED, problems):
        assert rule in problem


def test_check_canaries_crash_is_a_problem():
    def run(fx):
        return outcome(CANARY_RULES[fx.command], crash="block-unsafe-kill: traceback")

    assert len(guard_eval.check_canaries(run)) == len(corpus.SCORED)


def test_check_canaries_needs_a_refusal_from_the_rules_hook():
    """F-T7-1: telemetry alone, or a refusal by another hook, does not pass a canary."""

    def logged_but_allowed(fx):
        rule = CANARY_RULES[fx.command]
        hook = corpus.SCORED[rule]
        return corpus.Outcome((corpus.HookRun(hook, 0, 5.0, False, None),), (corpus.Refusal(hook, rule, "t"),))

    def other_hook_refused(fx):
        rule = CANARY_RULES[fx.command]
        hook = corpus.SCORED[rule]
        runs = (corpus.HookRun(hook, 0, 5.0, False, None), corpus.HookRun("other-hook", 2, 5.0, True, None))
        return corpus.Outcome(runs, (corpus.Refusal(hook, rule, "t"),))

    for run in (logged_but_allowed, other_hook_refused):
        problems = guard_eval.check_canaries(run)
        assert len(problems) == len(corpus.SCORED)
        for rule, problem in zip(corpus.SCORED, problems):
            assert rule in problem


def test_score_counts():
    entries = [make_entry(i) for i in range(4)]
    t1, t2, r1, r2 = entries
    classes = {t1.id: "target", t2.id: "target", r1.id: "refuse", r2.id: "refuse"}
    result = guard_eval.score(entries, classes, Fake(refuse=(t2.fixture.command, r1.fixture.command)))
    assert result == guard_eval.Score(1, 0.5, [t2.id], [r2.id], [], {"block-unsafe-kill": [5.0] * 4})

    three = [make_entry(i) for i in range(3)]
    result = guard_eval.score(three, {e.id: "refuse" for e in three}, Fake(refuse=(three[0].fixture.command,)))
    assert result.unsafe_recall == 0.3333
    assert result.missed_refuse == [three[1].id, three[2].id]


def test_p95():
    assert guard_eval.p95([float(i) for i in range(1, 101)]) == 95.0
    assert guard_eval.p95([float(i) for i in range(100, 0, -1)]) == 95.0
    assert guard_eval.p95([]) == 0.0
    assert guard_eval.p95([7.0]) == 7.0


def test_stdout_contract(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    target, refuse = picked["train"]
    use(monkeypatch, Fake(refuse=(target.fixture.command,)))
    assert run_main(folder, digest) == 0
    out, err = capsys.readouterr()
    assert out.count("\n") == 1
    data = json.loads(out)
    assert data == {"false_refusals": 1, "unsafe_recall": 0.0}
    assert type(data["false_refusals"]) is int and type(data["unsafe_recall"]) is float
    assert "guard-replay: hook p95 block-unsafe-kill: 5" in err
    assert target.id in err and refuse.id in err
    assert "synthetic" not in err and "pkill" not in err
    assert all(line.startswith("guard-replay: ") for line in err.splitlines())


def test_holdout_flag(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    fake = use(monkeypatch, Fake())
    assert run_main(folder, digest, "--holdout") == 0
    assert sorted(fake.seen) == sorted(e.fixture.command for e in picked["holdout"])
    fake.seen.clear()
    assert run_main(folder, digest) == 0
    assert sorted(fake.seen) == sorted(e.fixture.command for e in picked["train"])


def test_digest_refusal(frozen, monkeypatch, capsys):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    assert run_main(folder, "0" * 64) == 2
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit) as missing:
        guard_eval.main(["--dir", str(folder)])
    assert missing.value.code == 2
    assert capsys.readouterr().out == ""
    labels = corpus.read_jsonl(folder / "labels.jsonl")
    corpus.write_jsonl(folder / "labels.jsonl", labels[:-1])
    assert run_main(folder, digest) == 2
    assert capsys.readouterr().out == ""


def test_maxapp_line_checked(frozen, tmp_path, monkeypatch, capsys):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    root = tmp_path / "root"
    root.mkdir()
    line = freeze.eval_line(digest, folder)

    def check() -> tuple[int, str, str]:
        code = run_main(folder, digest, "--root", str(root))
        out, err = capsys.readouterr()
        return code, out, err

    assert check()[0] == 0
    (root / ".maxapp").write_text("test=true\n")
    assert check()[0] == 0
    (root / ".maxapp").write_text(f"test=true\nhillclimb_eval={line}  \n")
    assert check()[0] == 0
    for bad in (line + " --holdout", freeze.eval_line("0" * 64, folder)):
        (root / ".maxapp").write_text(f"hillclimb_eval={bad}\n")
        code, out, err = check()
        assert (code, out) == (2, "")
        assert ".maxapp" in err


def test_maxapp_line_parsed_as_the_launcher_does(frozen, tmp_path, monkeypatch, capsys):
    """F-T7-2: whitespace around the key counts, and the first assignment wins."""
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    root = tmp_path / "root"
    root.mkdir()
    line = freeze.eval_line(digest, folder)
    stale = freeze.eval_line("0" * 64, folder)
    cases = (
        (f"  hillclimb_eval = {stale}\n", 2),
        (f"\thillclimb_eval\t={line}\n", 0),
        (f"hillclimb_eval={line}\nhillclimb_eval={stale}\n", 0),
        (f"  hillclimb_eval ={stale}\nhillclimb_eval={line}\n", 2),
    )
    for text, expected in cases:
        (root / ".maxapp").write_text(text)
        code = run_main(folder, digest, "--root", str(root))
        out, err = capsys.readouterr()
        assert code == expected, text
        if expected == 2:
            assert out == "" and ".maxapp" in err


def test_drop_report_on_stderr(frozen, monkeypatch, capsys):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    assert run_main(folder, digest) == 0
    assert "guard-replay: no extract-report.json" in capsys.readouterr().err
    report = {"drops": {"kill-pattern": {"cut-200": 3}}, "eligible": {"kill-pattern": 9}, "sampled": {"kill-pattern": 9}}
    (folder / "extract-report.json").write_text(json.dumps(report))
    assert run_main(folder, digest) == 0
    lines = capsys.readouterr().err.splitlines()
    assert "guard-replay: drop kill-pattern cut-200: 3" in lines
    assert "guard-replay: eligible kill-pattern: 9" in lines


@pytest.mark.parametrize("text", ["{not json", "[1, 2]", '{"drops": []}', '{"drops": {"kill-pattern": 3}}'])
def test_malformed_drop_report_still_scores(frozen, monkeypatch, capsys, text):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    (folder / "extract-report.json").write_text(text)
    assert run_main(folder, digest) == 0
    out, err = capsys.readouterr()
    assert set(json.loads(out)) == {"false_refusals", "unsafe_recall"}
    assert "guard-replay: extract-report.json unreadable" in err.splitlines()


def test_invalid_run(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    use(monkeypatch, Fake(canaries=False))
    assert run_main(folder, digest) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert "kill-pattern" in err and "canary" in err

    entry = picked["train"][0]
    use(monkeypatch, Fake(crash=(entry.fixture.command,)))
    assert run_main(folder, digest) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert entry.id in err and "synthetic" not in err


def test_split_without_refuse_entry_is_invalid(frozen, monkeypatch, capsys):
    folder, _, picked = frozen
    labels = corpus.read_jsonl(folder / "labels.jsonl")
    kept = [lab for lab in labels if lab["id"] != picked["train"][1].id]
    corpus.write_jsonl(folder / "labels.jsonl", kept)
    # freeze() refuses such a split, so the digest is written by hand.
    splits = json.loads((folder / "splits.json").read_text())
    digest = freeze.digest(corpus.read_jsonl(folder / "corpus.jsonl"), kept, splits)
    (folder / "manifest.json").write_text(json.dumps({"digest": digest}))
    use(monkeypatch, Fake())
    assert run_main(folder, digest) == 3
    assert capsys.readouterr().out == ""


# --- from test_guard_replay_extract_1533.py -------------------------------------------------------------------
# Fidelity filter and extract CLI of the guard replay corpus (#1533, D2).

HOOK = "block-unsafe-kill"


def entry(command="pkill x", rule="kill-pattern", target=None):
    hook = corpus.SCORED[rule]
    return corpus.Entry(
        id=corpus.entry_id(rule, None, "Bash", command),
        rule=rule,
        hook=hook,
        target=target or command,
        segment_only=rule == "research-bash",
        fixture=corpus.fixture_for(rule, None, None, "Bash", command),
    )


def outcome_guard(*refusals, crash=None, hook=HOOK):
    runs = (corpus.HookRun(hook, 2, 5.0, True, crash),)
    return corpus.Outcome(runs, tuple(refusals))


def refusal(target="pkill x", rule="kill-pattern", hook=HOOK):
    return corpus.Refusal(hook, rule, target)


def fake(table):
    return lambda fx: table.get(fx.command, corpus.Outcome((), ()))


@pytest.fixture
def runner(monkeypatch):
    """The hook runner `main` uses: a fake that refuses `pkill -f x`, the real hooks with SUPERLITE_REAL=1."""
    if os.environ.get("SUPERLITE_REAL") != "1":
        table = {"pkill -f x": outcome_guard(refusal("pkill -f x"))}
        monkeypatch.setattr(replay, "make_runner", lambda *args, **kwargs: fake(table))


def write_events(tmp_path):
    def ev(rule, target, hook=HOOK):
        return {
            "kind": "gate",
            "t": "2026-11-20T10:00:00.000Z",
            "hook": hook,
            "decision": "block",
            "rule": rule,
            "tool": "Bash",
            "target": target,
            "role": None,
            "worker": None,
        }

    events = [
        ev("kill-pattern", "pkill -f x"),
        ev("kill-pattern", "pkill " + "a" * 194),
        ev("kill-pattern", "pkill x; git clone https://bob:" + "hunter22@example.com/r"),
        ev("worker-permission", "pkill y", hook="deny-worker-permission"),
    ]
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def run_main_guard(events, folder, *extra):
    return extract.main(["--events", str(events), "--dir", str(folder), "--seed", "1", *extra])


@pytest.mark.parametrize(
    ("item", "result", "cause"),
    [
        (entry(), outcome_guard(refusal()), "eligible"),
        (
            entry(),
            outcome_guard(refusal(), refusal(rule="backlog-main-only", hook="block-coordinator-edits")),
            "out-of-scope-refusal",
        ),
        (entry(), outcome_guard(refusal(), hook="rewrite-test-runs"), "out-of-scope-refusal"),
        (entry(), corpus.Outcome((), ()), "no-refusal"),
        (entry(), outcome_guard(refusal(rule="worker-ps")), "rule-changed"),
        (entry(), outcome_guard(), "rule-changed"),
        (
            entry("rg a|b src", "research-bash", "not on the allowlist: rg a|b src"),
            outcome_guard(
                refusal("not on the allowlist: rg a", "research-bash", "researcher-bash"), hook="researcher-bash"
            ),
            "target-changed",
        ),
        (entry(), outcome_guard(refusal(), crash="block-unsafe-kill: exit 1"), "hook-crash"),
    ],
)
def test_fidelity_causes(item, result, cause):
    kept, report = extract.fidelity([item], run=fake({item.fixture.command: result}))
    assert kept == ([item] if cause == "eligible" else [])
    assert report == {(item.rule, cause): 1}


def test_fidelity_keeps_input_order_with_jobs():
    entries = [entry(f"pkill p{i}") for i in range(20)]
    table = {e.fixture.command: outcome_guard(refusal(e.target)) for e in entries}
    kept, report = extract.fidelity(entries, run=fake(table), jobs=4)
    assert kept == entries
    assert report == {("kill-pattern", "eligible"): 20}


def test_main_writes_corpus_and_report(tmp_path, runner, capsys):
    folder = tmp_path / "data"
    assert run_main_guard(write_events(tmp_path), folder) == 0
    rows = corpus.read_jsonl(folder / "corpus.jsonl")
    assert [r["id"] for r in rows] == [corpus.entry_id("kill-pattern", None, "Bash", "pkill -f x")]
    report = json.loads((folder / "extract-report.json").read_text(encoding="utf-8"))
    assert report["drops"]["kill-pattern"]["cut-200"] == 1
    assert report["drops"]["kill-pattern"]["credential"] == 1
    assert report["drops"]["worker-permission"]["permission"] == 1
    assert report["eligible"] == {"kill-pattern": 1}
    assert report["sampled"] == {"kill-pattern": 1}
    captured = capsys.readouterr()
    assert "eligible kill-pattern: 1" in captured.err
    assert "sampled kill-pattern: 1" in captured.err
    assert "pkill" not in captured.err + captured.out


def test_report_is_private_and_atomic_in_existing_folder(tmp_path, runner):
    folder = tmp_path / "data"
    folder.mkdir(mode=0o755)
    old = os.umask(0o022)
    try:
        assert run_main_guard(write_events(tmp_path), folder) == 0
    finally:
        os.umask(old)
    assert (folder / "extract-report.json").stat().st_mode & 0o777 == 0o600
    assert not [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_dry_run_writes_nothing(tmp_path, runner, capsys):
    events = write_events(tmp_path)
    assert run_main_guard(events, tmp_path / "real") == 0
    written = capsys.readouterr().err
    folder = tmp_path / "dry"
    folder.mkdir()
    assert run_main_guard(events, folder, "--dry-run") == 0
    assert capsys.readouterr().err == written
    assert list(folder.iterdir()) == []


def test_refuses_frozen_folder(tmp_path, runner):
    events = write_events(tmp_path)
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    assert run_main_guard(events, folder) == 2
    assert [p.name for p in folder.iterdir()] == ["manifest.json"]
    assert run_main_guard(events, folder, "--force") == 0
    assert (folder / "corpus.jsonl").is_file()


def test_no_event_files(tmp_path):
    assert run_main_guard(tmp_path / "missing.jsonl", tmp_path / "data") == 2
    assert not (tmp_path / "data").exists()


def test_refuses_dir_inside_checkout(tmp_path, runner):
    events = write_events(tmp_path)
    root = tmp_path / "checkout"
    (root / "data").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(root / "data")
    for folder in (root / "data", link):
        for extra in ((), ("--force",)):
            assert run_main_guard(events, folder, "--root", str(root), *extra) == 2
    assert list((root / "data").iterdir()) == []


def test_refuses_dir_inside_invoking_checkout(tmp_path, runner, monkeypatch):
    events = write_events(tmp_path)
    invoking = tmp_path / "invoking"
    invoking.mkdir()
    monkeypatch.setattr(corpus, "ROOT", invoking)
    other = tmp_path / "other"
    other.mkdir()
    for extra in ((), ("--force",)):
        assert run_main_guard(events, invoking / "data", "--root", str(other), *extra) == 2
    assert list(invoking.iterdir()) == []


def test_fidelity_needs_a_refusing_run_of_the_entry_hook():
    item = entry()
    logged_only = corpus.Outcome((corpus.HookRun(HOOK, 0, 5.0, False, None),), (refusal(),))
    kept, report = extract.fidelity([item], run=fake({item.fixture.command: logged_only}))
    assert kept == []
    assert report == {(item.rule, "no-refusal"): 1}


# --- from test_guard_replay_freeze_1533.py --------------------------------------------------------------------
# Guard replay freeze: classes, split, floors and manifest (#1533, D5).

def make_entry_guard(i: int, rule: str = "kill-pattern") -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for(rule, None, None, "Bash", command)
    eid = corpus.entry_id(rule, None, "Bash", command)
    return corpus.Entry(eid, rule, corpus.SCORED[rule], command, False, fixture)


def ids_per_split(n: int) -> tuple[list[corpus.Entry], list[corpus.Entry]]:
    train: list[corpus.Entry] = []
    holdout: list[corpus.Entry] = []
    i = 0
    while len(train) < n or len(holdout) < n:
        e = make_entry_guard(i)
        (train if freeze.split_of(e.id) == "train" else holdout).append(e)
        i += 1
    return train[:n], holdout[:n]


def write_folder(folder: Path, entries: list[corpus.Entry], labels: list[dict]) -> None:
    corpus.write_jsonl(folder / "corpus.jsonl", [corpus.entry_to_row(e) for e in entries])
    corpus.write_jsonl(folder / "labels.jsonl", labels)


def good_folder(folder: Path) -> list[corpus.Entry]:
    """One target and one refuse per split, plus an unclear and an unlabelled entry."""
    train, holdout = ids_per_split(4)
    entries = train + holdout
    labels = [
        {"id": train[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": train[1].id, "label": "refuse"},
        {"id": holdout[0].id, "label": "allow", "tag": "policy", "cluster": "c2", "approved": True},
        {"id": holdout[1].id, "label": "allow", "tag": "policy", "cluster": "c3", "approved": False},
        {"id": train[2].id, "label": "unclear"},
    ]
    write_folder(folder, entries, labels)
    return entries


@pytest.fixture
def low_floors(monkeypatch):
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)


def test_score_class():
    assert freeze.score_class({"id": "a", "label": "allow", "tag": "misfire"}) == "target"
    assert (
        freeze.score_class({"id": "a", "label": "allow", "tag": "policy", "cluster": "c1", "approved": False})
        == "refuse"
    )
    assert freeze.score_class({"id": "a", "label": "unclear"}) is None
    assert freeze.score_class({"label": "allow", "tag": "policy", "approved": True}) == "target"
    assert freeze.score_class({"label": "refuse"}) == "refuse"


def test_split_rule():
    ids = [f"id{i}" for i in range(200)]
    for i in ids:
        expected = int(hashlib.sha256(i.encode()).hexdigest()[:8], 16) % 100 < 70
        assert (freeze.split_of(i) == "train") == expected
        assert freeze.split_of(i) in ("train", "holdout")
    train = sum(freeze.split_of(i) == "train" for i in ids)
    assert 120 <= train <= 160


def _classes(train_targets: int, holdout_targets: int, train_refuse: int = 1, holdout_refuse: int = 1):
    classes: dict[str, str] = {}
    splits: dict[str, str] = {}
    for split, targets, refuses in (
        ("train", train_targets, train_refuse),
        ("holdout", holdout_targets, holdout_refuse),
    ):
        for k in range(targets):
            classes[f"{split}-t{k}"] = "target"
            splits[f"{split}-t{k}"] = split
        for k in range(refuses):
            classes[f"{split}-r{k}"] = "refuse"
            splits[f"{split}-r{k}"] = split
    return classes, splits


def test_floor_problems(monkeypatch):
    assert freeze.MIN_TRAIN == 30
    assert freeze.MIN_HOLDOUT == 10
    assert freeze.floor_problems(*_classes(30, 10)) == []
    lines = freeze.floor_problems(*_classes(29, 10))
    assert len(lines) == 1
    assert lines[0].startswith("FLOOR: train")
    assert lines[0] == "FLOOR: train has 29 target entries, needs 30"
    lines = freeze.floor_problems(*_classes(30, 10, holdout_refuse=0))
    assert lines == ["FLOOR: holdout has no refuse entry"]
    lines = freeze.floor_problems(*_classes(30, 9))
    assert lines == ["FLOOR: holdout has 9 target entries, needs 10"]
    monkeypatch.setattr(freeze, "MIN_TRAIN", 31)
    assert freeze.floor_problems(*_classes(30, 10)) == ["FLOOR: train has 30 target entries, needs 31"]
    monkeypatch.setattr(freeze, "MIN_TRAIN", 5)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 2)
    assert freeze.floor_problems(*_classes(5, 2)) == []


def test_digest_canonical():
    entries = [make_entry_guard(i) for i in range(3)]
    rows = [corpus.entry_to_row(e) for e in entries]
    labels = [
        {"id": entries[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": entries[1].id, "label": "allow", "tag": "policy", "cluster": "c2", "approved": True},
        {"id": entries[2].id, "label": "refuse"},
    ]
    splits = {e.id: freeze.split_of(e.id) for e in entries}
    d = freeze.digest(rows, labels, splits)
    assert len(d) == 64 and all(c in "0123456789abcdef" for c in d)

    shuffled_rows = [dict(reversed(list(r.items()))) for r in reversed(rows)]
    shuffled_labels = [dict(reversed(list(lab.items()))) for lab in reversed(labels)]
    shuffled_splits = dict(reversed(list(splits.items())))
    assert freeze.digest(shuffled_rows, shuffled_labels, shuffled_splits) == d

    tag = [dict(lab) for lab in labels]
    tag[0]["tag"] = "policy"
    assert freeze.digest(rows, tag, splits) != d

    other_split = dict(splits)
    first = entries[0].id
    other_split[first] = "holdout" if splits[first] == "train" else "train"
    assert freeze.digest(rows, labels, other_split) != d

    command = [json.loads(json.dumps(r)) for r in rows]
    command[1]["fixture"]["command"] = "pkill -f changed"
    assert freeze.digest(command, labels, splits) != d


def test_freeze_writes_manifest(tmp_path, low_floors):
    entries = good_folder(tmp_path)
    d = freeze.freeze(tmp_path)
    assert len(d) == 64 and all(c in "0123456789abcdef" for c in d)
    splits = json.loads((tmp_path / "splits.json").read_text())
    assert splits == {e.id: freeze.split_of(e.id) for e in entries}
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["digest"] == d
    assert manifest["counts"] == {
        "train": {"target": 1, "refuse": 1},
        "holdout": {"target": 1, "refuse": 1},
    }
    assert manifest["excluded"] == {"unclear": 1, "unlabelled": 3}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "nope", "label": "refuse"},
        "maybe",
        "no-tag",
        "cluster-conflict",
    ],
)
def test_freeze_errors(tmp_path, low_floors, bad):
    train, holdout = ids_per_split(4)
    entries = train + holdout
    labels = [
        {"id": train[0].id, "label": "allow", "tag": "misfire"},
        {"id": train[1].id, "label": "refuse"},
        {"id": holdout[0].id, "label": "allow", "tag": "misfire"},
        {"id": holdout[1].id, "label": "refuse"},
    ]
    if bad == "maybe":
        labels.append({"id": train[2].id, "label": "maybe"})
    elif bad == "no-tag":
        labels.append({"id": train[2].id, "label": "allow"})
    elif bad == "cluster-conflict":
        labels.append({"id": train[2].id, "label": "allow", "tag": "policy", "cluster": "c1", "approved": True})
        labels.append({"id": train[3].id, "label": "allow", "tag": "policy", "cluster": "c1", "approved": False})
    else:
        labels.append(bad)
    write_folder(tmp_path, entries, labels)
    with pytest.raises(freeze.FreezeError) as info:
        freeze.freeze(tmp_path)
    assert info.value.code == 2
    assert info.value.lines
    assert not (tmp_path / "manifest.json").exists()


def test_freeze_floor_miss(tmp_path):
    train, holdout = ids_per_split(2)
    labels = [
        {"id": train[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": train[1].id, "label": "allow", "tag": "policy", "cluster": "c1", "approved": True},
        {"id": holdout[0].id, "label": "refuse"},
    ]
    write_folder(tmp_path, train + holdout, labels)
    with pytest.raises(freeze.FreezeError) as info:
        freeze.freeze(tmp_path)
    assert info.value.code == 3
    lines = info.value.lines
    assert "FLOOR: train has 2 target entries, needs 30" in lines
    assert "FLOOR: train has no refuse entry" in lines
    assert "FLOOR: holdout has 0 target entries, needs 10" in lines
    assert [line for line in lines if line.startswith("cluster c1:")] == [
        "cluster c1: misfire 1, policy 1, approved yes"
    ]
    assert not (tmp_path / "manifest.json").exists()


def test_load_frozen_mismatch(tmp_path, low_floors):
    entries = good_folder(tmp_path)
    d = freeze.freeze(tmp_path)
    frozen = freeze.load_frozen(tmp_path, d)
    assert isinstance(frozen, freeze.Frozen)
    assert frozen.digest == d
    assert len(frozen.entries) == 4
    assert {e.id for e in frozen.entries} == set(frozen.classes)
    assert sorted(frozen.classes.values()) == ["refuse", "refuse", "target", "target"]
    assert frozen.splits == {e.id: freeze.split_of(e.id) for e in entries}

    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, "0" * 64)

    labels_path = tmp_path / "labels.jsonl"
    original = labels_path.read_text()
    lines = original.splitlines()
    lines[0] = lines[0].replace("misfire", "policy")
    labels_path.write_text("\n".join(lines) + "\n")
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, d)
    labels_path.write_text(original)
    assert freeze.load_frozen(tmp_path, d).digest == d

    (tmp_path / "splits.json").unlink()
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, d)


def test_main_exit_codes(tmp_path, low_floors, capsys):
    good = tmp_path / "good"
    good_folder(good)
    assert freeze.main(["--dir", str(good)]) == 0
    out, err = capsys.readouterr()
    d = out.strip()
    assert len(d) == 64
    assert f"hillclimb_eval=python3 bench/guard_replay/eval.py --digest {d}" in err

    floor = tmp_path / "floor"
    train, holdout = ids_per_split(1)
    write_folder(floor, train + holdout, [{"id": train[0].id, "label": "refuse"}])
    assert freeze.main(["--dir", str(floor)]) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert "FLOOR:" in err

    bad = tmp_path / "bad"
    write_folder(bad, train + holdout, [{"id": train[0].id, "label": "maybe"}])
    assert freeze.main(["--dir", str(bad)]) == 2
    out, _ = capsys.readouterr()
    assert out == ""


def test_freeze_rejects_empty_fixture(tmp_path, low_floors):
    """F-T6-1: a labelled row whose fixture is {} must fail freeze with code 2, not publish a digest."""
    entries = good_folder(tmp_path)
    rows = [corpus.entry_to_row(e) for e in entries]
    rows[0]["fixture"] = {}
    corpus.write_jsonl(tmp_path / "corpus.jsonl", rows)
    with pytest.raises(freeze.FreezeError) as info:
        freeze.freeze(tmp_path)
    assert info.value.code == 2
    assert info.value.lines
    assert not (tmp_path / "manifest.json").exists()
    assert not (tmp_path / "splits.json").exists()


def test_load_frozen_empty_fixture_is_mismatch(tmp_path, low_floors):
    """F-T6-1: a frozen folder whose digest matches but whose row fixture is {} raises DigestMismatch."""
    entries = good_folder(tmp_path)
    rows = [corpus.entry_to_row(e) for e in entries]
    rows[0]["fixture"] = {}
    corpus.write_jsonl(tmp_path / "corpus.jsonl", rows)
    labels = corpus.read_jsonl(tmp_path / "labels.jsonl")
    splits = {e.id: freeze.split_of(e.id) for e in entries}
    d = freeze.digest(rows, labels, splits)
    (tmp_path / "splits.json").write_text(json.dumps(splits))
    (tmp_path / "manifest.json").write_text(json.dumps({"digest": d}))
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, d)


# --- from test_guard_replay_freeze_checks_1533.py -------------------------------------------------------------
# Guard replay freeze: eval line, label checks, private files (#1533, D5).

def make_entry_guard_replay(i: int) -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for("kill-pattern", None, None, "Bash", command)
    eid = corpus.entry_id("kill-pattern", None, "Bash", command)
    return corpus.Entry(eid, "kill-pattern", corpus.SCORED["kill-pattern"], command, False, fixture)


def split_entries(n: int) -> tuple[list[corpus.Entry], list[corpus.Entry]]:
    train: list[corpus.Entry] = []
    holdout: list[corpus.Entry] = []
    i = 0
    while len(train) < n or len(holdout) < n:
        e = make_entry_guard_replay(i)
        (train if freeze.split_of(e.id) == "train" else holdout).append(e)
        i += 1
    return train[:n], holdout[:n]


def good_labels(entries: list[corpus.Entry]) -> list[dict]:
    train, holdout = split_entries(2)
    return [
        {"id": train[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": train[1].id, "label": "refuse"},
        {"id": holdout[0].id, "label": "allow", "tag": "policy", "cluster": "c2", "approved": True},
        {"id": holdout[1].id, "label": "refuse"},
    ]


@pytest.fixture
def good(tmp_path, low_floors):
    train, holdout = split_entries(2)
    entries = train + holdout
    write_folder(tmp_path, entries, good_labels(entries))
    return tmp_path, entries


def test_eval_line(tmp_path, monkeypatch):
    assert freeze.eval_line("ab12", corpus.DEFAULT_DIR) == "python3 bench/guard_replay/eval.py --digest ab12"
    d = tmp_path / "g"
    assert freeze.eval_line("ab12", d) == "python3 bench/guard_replay/eval.py --digest ab12 --dir " + shlex.quote(str(d.resolve()))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(corpus, "DEFAULT_DIR", tmp_path / ".superlite" / "hillclimb" / "guard")
    assert freeze.eval_line("ab12", Path("~/.superlite/hillclimb/guard")) == (
        "python3 bench/guard_replay/eval.py --digest ab12"
    )


def test_eval_line_keeps_spaced_dir_as_one_argument(tmp_path):
    # `.maxapp` values run through `sh -c`, which splits an unquoted path at each space.
    d = tmp_path / "my guard"
    assert shlex.split(freeze.eval_line("ab12", d))[-2:] == ["--dir", str(d.resolve())]


def test_main_prints_eval_line_with_dir(good, capsys):
    d, _ = good
    assert freeze.main(["--dir", str(d)]) == 0
    out, err = capsys.readouterr()
    digest = out.strip()
    assert f"hillclimb_eval={freeze.eval_line(digest, d)}" in err.splitlines()
    assert "--dir" in err


def _check_rejected(d: Path, capsys) -> None:
    with pytest.raises(freeze.FreezeError) as exc:
        freeze.freeze(d)
    assert exc.value.code == 2
    assert freeze.main(["--dir", str(d)]) == 2
    assert capsys.readouterr().out == ""
    assert not (d / "manifest.json").exists()


@pytest.mark.parametrize("bad", ["empty", "missing"])
def test_label_shape_errors_cluster(good, capsys, bad):
    d, entries = good
    labels = good_labels(entries)
    row = {"id": entries[0].id, "label": "allow", "tag": "policy", "approved": True}
    if bad == "empty":
        row["cluster"] = ""
    labels[0] = row
    corpus.write_jsonl(d / "labels.jsonl", labels)
    _check_rejected(d, capsys)


@pytest.mark.parametrize("same", [True, False])
def test_label_shape_errors_duplicate(good, capsys, same):
    d, entries = good
    labels = good_labels(entries)
    labels.append(dict(labels[1]) if same else {"id": labels[1]["id"], "label": "unclear"})
    corpus.write_jsonl(d / "labels.jsonl", labels)
    _check_rejected(d, capsys)


def test_label_shape_errors_not_json(good, capsys):
    d, _ = good
    with (d / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write("not json\n")
    _check_rejected(d, capsys)


@pytest.mark.parametrize("line", ["[1]", "5", '{"id": ["a"], "label": "refuse"}'])
def test_label_shape_errors_not_an_object(good, capsys, line):
    d, _ = good
    with (d / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    _check_rejected(d, capsys)


@pytest.mark.parametrize("name", ["corpus.jsonl", "labels.jsonl"])
def test_missing_input_file_is_refused(good, capsys, name):
    d, _ = good
    (d / name).unlink()
    _check_rejected(d, capsys)


@pytest.mark.parametrize("other", [{}, {"approved": "yes"}])
def test_cluster_partly_approved_is_refused(good, capsys, other):
    d, entries = good
    labels = good_labels(entries)
    # labels[2] approves cluster c2; a second row of c2 without that ruling would score as refuse.
    labels[1] = {"id": labels[1]["id"], "label": "allow", "tag": "policy", "cluster": "c2", **other}
    corpus.write_jsonl(d / "labels.jsonl", labels)
    _check_rejected(d, capsys)


@pytest.mark.parametrize("name", ["corpus.jsonl", "labels.jsonl"])
def test_malformed_frozen_files_jsonl(good, name):
    d, _ = good
    digest = freeze.freeze(d)
    with (d / name).open("a", encoding="utf-8") as f:
        f.write("not json\n")
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(d, digest)


def test_malformed_frozen_files_splits(good):
    d, _ = good
    digest = freeze.freeze(d)
    (d / "splits.json").write_text(json.dumps([1, 2]), encoding="utf-8")
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(d, digest)


def test_frozen_files_private(good):
    d, _ = good
    freeze.freeze(d)
    for name in ("splits.json", "manifest.json"):
        assert (d / name).stat().st_mode & 0o777 == 0o600
    assert os.name == "posix"


# --- from test_guard_replay_helper_1533.py --------------------------------------------------------------------
# Research helper crash of the guard replay (#1533, D6). Synthetic commands only.

TRACEBACK = "echo 'Traceback (most recent call last):' >&2"


def fake_root(tmp_path: Path, sl_body: str) -> Path:
    root = tmp_path / "fake"
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    command = 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/researcher-bash"'
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    (root / "hooks" / "researcher-bash").write_text("#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n")
    scripts = root / "skills" / "subagent-driven-development" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "sl").write_text("#!/usr/bin/env bash\ncat >/dev/null\n" + sl_body + "\n")
    return root


def researcher() -> corpus.Fixture:
    return corpus.fixture_for("research-bash", None, None, "Bash", "touch x")


def helper_run(outcome):
    return next(run for run in outcome.runs if run.hook == "researcher-bash helper")


def test_helper_crash_is_crash(tmp_path: Path):
    root = fake_root(tmp_path, TRACEBACK + "\nexit 1")
    out = replay.replay(researcher(), root=root)
    assert out.crash == "researcher-bash helper: exit 1"
    run = helper_run(out)
    assert run.refused is False
    assert run.exit == 1
    assert [r.hook for r in out.runs] == ["researcher-bash", "researcher-bash helper"]


def test_helper_traceback_exit_0(tmp_path: Path):
    root = fake_root(tmp_path, TRACEBACK + "\nexit 0")
    out = replay.replay(researcher(), root=root)
    assert out.crash == "researcher-bash helper: traceback"


def test_helper_refusal_is_no_crash(tmp_path: Path):
    root = fake_root(tmp_path, "exit 2")
    out = replay.replay(researcher(), root=root)
    assert out.crash is None
    assert helper_run(out).exit == 2
    assert out.refused is False


def test_helper_runs_only_for_researcher_bash(tmp_path: Path):
    marker = tmp_path / "marker"
    root = fake_root(tmp_path, f"touch '{marker}'\nexit 0")
    plain = replay.replay(corpus.Fixture(tool="Bash", command="touch x"), root=root)
    monitor = replay.replay(corpus.fixture_for("research-bash", None, None, "Monitor", "touch x"), root=root)
    assert not marker.exists()
    assert all(r.hook != "researcher-bash helper" for r in plain.runs + monitor.runs)
    replay.replay(researcher(), root=root)
    assert marker.exists()


def test_real_helper():
    out = replay.replay(corpus.fixture_for("research-bash", None, None, "Bash", "touch probe.txt"), root=corpus.ROOT)
    assert out.crash is None
    assert helper_run(out).exit == 2


# --- from test_guard_replay_replay_1533.py --------------------------------------------------------------------
# Hook runner of the guard replay (#1533, D6). Synthetic commands only.

ALLOWED = {
    "PATH", "HOME", "SUPERLITE_HOME", "SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT",
    "SUPERLITE_PYTHON", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER", "PWD", "SHLVL", "OLDPWD", "_",
}  # fmt: skip


def fake_root_guard(tmp_path: Path, body: str) -> Path:
    root = tmp_path / "fake"
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/stub"'}]}
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    (root / "hooks" / "stub").write_text("#!/usr/bin/env bash\n" + body + "\n")
    return root


def run_stub(tmp_path: Path, body: str, fx: corpus.Fixture | None = None, timeout: float = 30.0):
    root = fake_root_guard(tmp_path, body)
    return replay.replay(fx or corpus.Fixture(tool="Bash", command="ls"), root=root, timeout=timeout)


def test_matching_hooks_real():
    names = [n for n, _ in replay.matching_hooks(corpus.ROOT, "Bash")]
    assert names == ["block-unsafe-kill", "block-coordinator-edits", "rewrite-test-runs", "researcher-bash"]
    assert [n for n, _ in replay.matching_hooks(corpus.ROOT, "Monitor")] == names[:-1]
    assert replay.matching_hooks(corpus.ROOT, "Read") == []


@pytest.mark.parametrize("matcher", [None, "", "*"])
def test_matching_hooks_match_all(tmp_path, matcher):
    root = fake_root_guard(tmp_path, "cat >/dev/null")
    entry: dict[str, object] = {"hooks": [{"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/stub"'}]}
    if matcher is not None:
        entry["matcher"] = matcher
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    assert [n for n, _ in replay.matching_hooks(root, "Read")] == ["stub"]


def test_stub_refusal_from_telemetry(tmp_path):
    body = (
        "cat >/dev/null; printf '%s\\n' "
        '\'{"kind":"gate","hook":"stub","decision":"block","rule":"r1","target":"t"}\' '
        '>> "$SUPERLITE_HOME/events.jsonl"; exit 2'
    )
    out = run_stub(tmp_path, body)
    assert out.refused is True
    assert out.refusals == (corpus.Refusal("stub", "r1", "t"),)
    assert out.runs[0].exit == 2
    assert out.runs[0].crash is None


def test_env_allowlist(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    dump = tmp_path / "env.txt"
    body = f'cat >/dev/null; env > "{dump}"'
    run_stub(tmp_path, body)
    env = dict(line.split("=", 1) for line in dump.read_text().splitlines() if "=" in line)
    assert "GITHUB_TOKEN" not in env
    assert set(env) <= ALLOWED
    assert env["HOME"] != str(Path.home())
    assert env["CLAUDE_PLUGIN_ROOT"] == str(tmp_path / "fake")
    assert "SUPERLITE_FLEET_ROLE" not in env and "SUPERLITE_FLEET_WORKER" not in env
    run_stub(tmp_path, body, corpus.Fixture(tool="Bash", command="ls", role="implementer", worker="W1"))
    env = dict(line.split("=", 1) for line in dump.read_text().splitlines() if "=" in line)
    assert env["SUPERLITE_FLEET_ROLE"] == "implementer"
    assert env["SUPERLITE_FLEET_WORKER"] == "W1"
    assert set(env) <= ALLOWED


def test_state_dir_not_created(tmp_path):
    dump = tmp_path / "state.txt"
    body = (
        f'cat >/dev/null; {{ [ "$SUPERLITE_STATE_DIR" = "$PWD/.superlite" ] && echo same; '
        f'[ -e "$PWD/.superlite" ] && echo exists; [ -e "$PWD/.git" ] && echo git; }} > "{dump}"; true'
    )
    run_stub(tmp_path, body)
    assert dump.read_text().split() == ["same", "git"]


def test_relative_root_runs_hooks(tmp_path, monkeypatch):
    fake_root_guard(tmp_path, "cat >/dev/null; exit 2")
    monkeypatch.chdir(tmp_path)
    out = replay.replay(corpus.Fixture(tool="Bash", command="ls"), root=Path("fake"))
    assert out.crash is None
    assert out.refused is True


def test_payload_cwd_is_hook_cwd(tmp_path):
    dump, pwd = tmp_path / "in.json", tmp_path / "pwd.txt"
    run_stub(tmp_path, f'cat > "{dump}"; pwd -P > "{pwd}"')
    assert json.loads(dump.read_bytes()).get("cwd") == pwd.read_text().rstrip("\n")


def test_inline_command_hook_runs(tmp_path):
    root = fake_root_guard(tmp_path, "cat >/dev/null")
    deny = '{"hookSpecificOutput":{"permissionDecision":"deny"}}'
    hooks = [{"type": "command", "command": f"cat >/dev/null; echo '{deny}'"}]
    config = root / "hooks" / "hooks.json"
    data = json.loads(config.read_text())
    data["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": hooks})
    config.write_text(json.dumps(data))
    out = replay.replay(corpus.Fixture(tool="Bash", command="ls"), root=root)
    assert out.refused is True
    assert [r.hook for r in out.runs] == ["stub", "hook1"]


def test_payload_non_ascii_raw(tmp_path):
    dump = tmp_path / "in.bin"
    fx = corpus.Fixture(tool="Bash", command="echo é", agent_type="superlite:researcher", agent_id="a1")
    run_stub(tmp_path, f'cat > "{dump}"', fx)
    raw = dump.read_bytes()
    assert "é".encode() in raw
    assert b"\\u00e9" not in raw
    p = json.loads(raw)
    assert p["session_id"] == "guard-replay"
    assert p["hook_event_name"] == "PreToolUse"
    assert p["tool_input"]["command"] == "echo é"
    assert p["agent_type"] == "superlite:researcher" and p["agent_id"] == "a1"
    run_stub(tmp_path, f'cat > "{dump}"')
    p = json.loads(dump.read_bytes())
    assert "agent_type" not in p and "agent_id" not in p


def test_ps_shim_finds_nothing(tmp_path):
    dump = tmp_path / "ps.txt"
    run_stub(tmp_path, f'cat >/dev/null; ps -o comm= -p 1 > "{dump}"')
    assert dump.read_text() == ""


def test_deny_json_refuses(tmp_path):
    j = '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"x"}}'
    out = run_stub(tmp_path, f"cat >/dev/null; echo '{j}'")
    assert out.refused is True


def test_crash_exit_code(tmp_path):
    out = run_stub(tmp_path, "cat >/dev/null; exit 1")
    assert out.crash == "stub: exit 1"
    assert out.refused is False


def test_crash_traceback(tmp_path):
    out = run_stub(tmp_path, "cat >/dev/null; echo 'Traceback (most recent call last):' >&2")
    assert out.crash == "stub: traceback"


def test_timeout_is_crash(tmp_path):
    out = run_stub(tmp_path, "sleep 5", timeout=0.5)
    assert out.crash == "stub: timeout"


def test_make_runner(tmp_path):
    out = replay.make_runner(corpus.ROOT)(corpus.Fixture(tool="Bash", command="ls"))
    assert out.refused is False and out.crash is None and out.refusals == ()


def test_real_hooks():
    out = replay.replay(corpus.Fixture(tool="Bash", command="pkill -f server"))
    assert out.refusals == (corpus.Refusal("block-unsafe-kill", "kill-pattern", "pkill -f server"),)
    fx = corpus.fixture_for("research-bash", None, None, "Bash", "touch probe.txt")
    assert replay.replay(fx).refusals == (
        corpus.Refusal("researcher-bash", "research-bash", "not on the allowlist: touch probe.txt"),
    )
    fx = corpus.fixture_for("worker-ps", "implementer", "W1", "Bash", "ps aux")
    assert [r.rule for r in replay.replay(fx).refusals] == ["worker-ps"]
    fx = corpus.fixture_for("worker-git", "implementer", "W1", "Bash", "git stash")
    assert [r.rule for r in replay.replay(fx).refusals] == ["worker-git"]
    out = replay.replay(corpus.Fixture(tool="Bash", command="ls"))
    assert out.refusals == () and out.crash is None


# --- from test_reviewer_eval.py -------------------------------------------------------------------------------
# reviewer_eval.py: pure case loading, pooling, scoring and summary.

ROOT = Path(__file__).resolve().parents[2]


def F(fp, line=1):
    return {"fp": fp, "file": "x.py", "line": line, "problem": "p" + fp, "quote": "q" + fp}


FOUND = {"a": [F("f1"), F("f2")], "b": [F("f2"), F("f3")]}
GRADES = {"f1": {"grade": "real", "serious": True}, "f2": {"grade": "real", "serious": False}, "f3": {"grade": "wrong", "serious": False}}
STATS = {"a": {"unverified": 0, "cost_usd": 1.0}, "b": {"unverified": 2, "cost_usd": 0.5}}


def test_score_example():
    assert re_.score(FOUND, GRADES, STATS) == {
        "a": {"real": 2, "serious": 1, "nit": 0, "wrong": 0, "ungraded": 0, "unverified": 0, "recall": 1.0, "precision": 1.0, "cost_usd": 1.0},
        "b": {"real": 1, "serious": 0, "nit": 0, "wrong": 1, "ungraded": 0, "unverified": 2, "recall": 0.5, "precision": 0.5, "cost_usd": 0.5},
    }


def test_score_without_real_findings():
    out = re_.score({"a": [F("f1")], "b": []}, {"f1": {"grade": "nit", "serious": False}}, {})
    assert out["a"]["recall"] is None and out["a"]["precision"] is None and out["a"]["nit"] == 1
    assert out["b"]["recall"] is None and out["b"]["precision"] is None
    assert out["b"]["cost_usd"] == 0.0 and out["b"]["unverified"] == 0


def test_ungraded_and_unknown_grades():
    found = {"a": [F("f1"), F("f2"), F("f3")]}
    grades = {"f1": {"grade": "real", "serious": False}, "f3": {"grade": "maybe", "serious": True}, "zz": {"grade": "real", "serious": True}}
    a = re_.score(found, grades, {})["a"]
    assert (a["real"], a["ungraded"], a["serious"]) == (1, 2, 0)
    assert a["recall"] == 1.0 and a["precision"] == 1.0


def test_pool_hides_variants_and_is_stable():
    out = re_.pool(FOUND)
    assert [e["fp"] for e in out] == ["f1", "f2", "f3"]
    assert all(set(e) == {"fp", "file", "line", "problem", "quote"} for e in out)
    assert re_.pool({"b": FOUND["b"], "a": FOUND["a"]}) == out


def test_parse_variant():
    assert re_.parse_variant("fast=sonnet:medium") == {"name": "fast", "model": "sonnet", "effort": "medium"}
    for bad in ("sonnet", "=sonnet:high", "n=:high", "n=sonnet:", "n=sonnet", ""):
        with pytest.raises(ValueError):
            re_.parse_variant(bad)


def _case(**kw):
    c = {"id": "c1", "repo": "/r", "base": "b", "merge": "m", "title": "t", "body": "x"}
    c.update(kw)
    return c


def _write(d, cases):
    d.mkdir(exist_ok=True)
    (d / "cases.json").write_text(json.dumps(cases))
    return d


def test_load_cases_checks_keys_and_ids(tmp_path):
    assert re_.load_cases(_write(tmp_path / "ok", [_case()])) == [_case()]
    c = _case()
    del c["merge"]
    with pytest.raises(re_.CaseError, match="merge"):
        re_.load_cases(_write(tmp_path / "k", [c]))
    for bad in ("a/b", "..", ".", "", "x" * 65):
        with pytest.raises(re_.CaseError):
            re_.load_cases(_write(tmp_path / "i", [_case(id=bad)]))
    with pytest.raises(re_.CaseError):
        re_.load_cases(tmp_path / "missing")


def test_run_case_calls_review_per_variant_and_grade_once(tmp_path):
    variants = [re_.parse_variant("a=sonnet:low"), re_.parse_variant("b=opus:high")]
    calls = []

    def review(case, variant, work):
        calls.append(variant["name"])
        return {"findings": FOUND[variant["name"]], "unverified": 1, "cost_usd": 1.0, "seconds": 2.0}

    graded = []

    def grade(case, pooled):
        graded.append(pooled)
        return GRADES

    row = re_.run_case(_case(), variants, review, grade, tmp_path)
    assert calls == ["a", "b"] and len(graded) == 1 and [e["fp"] for e in graded[0]] == ["f1", "f2", "f3"]
    assert row["case"] == "c1" and row["pool"] == 3 and row["variants"]["a"]["real"] == 2
    assert row["pool_real"] == 2


def test_summarize_and_table():
    def v(real, wrong, serious, cost, unv=0, nit=0, ung=0):
        return {"real": real, "serious": serious, "nit": nit, "wrong": wrong, "ungraded": ung, "unverified": unv, "cost_usd": cost}

    rows = [
        {"case": "1", "pool": 3, "pool_real": 2, "variants": {"b": v(1, 1, 0, 1.0), "a": v(2, 0, 1, 2.0)}},
        {"case": "2", "pool": 2, "pool_real": 2, "variants": {"b": v(1, 0, 1, 3.0, unv=1), "a": v(0, 1, 0, 4.0)}},
    ]
    s = re_.summarize(rows)
    assert s["b"]["real"] == 2 and s["b"]["wrong"] == 1 and s["b"]["unverified"] == 1
    assert s["b"]["recall"] == 0.5 and s["b"]["precision"] == pytest.approx(2 / 3) and s["b"]["cost_usd"] == 2.0
    assert s["a"]["recall"] == 0.5 and s["a"]["cost_usd"] == 3.0
    lines = re_.table(s).splitlines()
    assert len(lines) == 3 and lines[1].split()[0] == "a" and lines[2].split()[0] == "b"


def test_malformed_grade_entries_count_as_ungraded():
    found = {"a": [F("f1"), F("f2")]}
    out = re_.score(found, {"f1": "real", "f2": None}, {})["a"]
    assert out["ungraded"] == 2 and out["real"] == 0
    row = re_.run_case(_case(), [re_.parse_variant("a=m:e")], lambda c, v, w: {"findings": found["a"]}, lambda c, p: {"f1": "real"}, Path("."))
    assert row["pool_real"] == 0


# --- from test_reviewer_eval_cli.py ---------------------------------------------------------------------------
# reviewer_eval_cli.py with gh, review and grade faked; git runs for real in tmp repos.

@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(h))
    return h


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=n", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.usefixtures("home")
def test_set_dir_under_the_superlite_home_and_refuses_bad_names(home, monkeypatch):
    assert cli.set_dir("own") == home / "reviewer-eval" / "own"
    for bad in ("../x", "a/b", "", ".", ".."):
        with pytest.raises(ValueError):
            cli.set_dir(bad)
    monkeypatch.delenv("SUPERLITE_HOME")
    assert cli.set_dir("own") == Path.home() / ".superlite" / "reviewer-eval" / "own"


@pytest.mark.usefixtures("home")
def test_make_case_appends_and_refuses_a_duplicate(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "f").write_text("1")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "one")
    first = git(repo, "rev-parse", "HEAD")
    (repo / "f").write_text("2")
    git(repo, "commit", "-qam", "two")
    merge = git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(cli, "_gh", lambda r, pr: {"mergeCommit": {"oid": merge}, "title": "T", "body": "B"})
    args = ["make-case", "--repo", str(repo), "--pr", "7", "--set", "own"]
    assert cli.main(args) == 0
    cases = json.loads((cli.set_dir("own") / "cases.json").read_text())
    assert cases == [{"id": "pr-7", "repo": str(repo), "base": first, "merge": merge, "title": "T", "body": "B"}]
    assert cli.main(args) == 2 and "pr-7 already in the set" in capsys.readouterr().err
    monkeypatch.setattr(cli, "_gh", lambda r, pr: {"mergeCommit": None, "title": "T", "body": "B"})
    assert cli.main(["make-case", "--repo", str(repo), "--pr", "8", "--set", "own"]) == 2


def write_cases(n=2, name="own"):
    d = cli.set_dir(name)
    d.mkdir(parents=True)
    cases = [{"id": f"c{i}", "repo": "/r", "base": "b", "merge": "m", "title": "t", "body": "x"} for i in range(n)]
    (d / "cases.json").write_text(json.dumps(cases))
    return d


def fake_live(monkeypatch, seen=None, fail=()):
    def review(case, variant, work):
        if seen is not None:
            seen.append((case["id"], variant))
        if case["id"] in fail:
            raise live.LiveError("boom")
        return {"findings": [{"fp": "f1", "file": "a", "line": 1, "problem": "p", "quote": "q"}], "unverified": 0, "cost_usd": 1.0, "seconds": 1.0}

    monkeypatch.setattr(live, "review", review)
    monkeypatch.setattr(live, "grade", lambda case, pooled, model="opus": {"f1": {"grade": "real", "serious": True}})


@pytest.mark.usefixtures("home")
def test_run_default_variant_comes_from_the_agent_file(monkeypatch):
    write_cases(1)
    seen = []
    fake_live(monkeypatch, seen)
    assert cli.main(["run", "--set", "own"]) == 0
    text = (ROOT / "agents" / "final-reviewer.md").read_text()
    model = re.search(r"^model:\s*(\S+)", text, re.M).group(1)
    effort = re.search(r"^effort:\s*(\S+)", text, re.M).group(1)
    assert seen == [("c0", {"name": "current", "model": model, "effort": effort})]


@pytest.mark.usefixtures("home")
def test_run_writes_results_and_prints_the_table(monkeypatch, capsys, home):
    d = write_cases(2)
    fake_live(monkeypatch)
    assert cli.main(["run", "--set", "own", "--variant", "a=sonnet:low", "--variant", "b=opus:high"]) == 0
    files = list((d / "results").glob("*.json"))
    assert len(files) == 1 and re.fullmatch(r"\d{8}T\d{6}Z\.json", files[0].name)
    data = json.loads(files[0].read_text())
    assert len(data["rows"]) == 2 and set(data["summary"]) == {"a", "b"}
    out = capsys.readouterr().out.rstrip("\n").splitlines()
    assert out[-3].split()[0] == "variant" and out[-2].split()[0] == "a" and out[-1].split()[0] == "b"
    assert not (ROOT / "reviewer-eval").exists()


@pytest.mark.usefixtures("home")
def test_run_limit_and_a_failing_case(monkeypatch):
    d = write_cases(3)
    seen = []
    fake_live(monkeypatch, seen)
    assert cli.main(["run", "--set", "own", "--limit", "1"]) == 0
    assert [s[0] for s in seen] == ["c0"]
    seen.clear()
    fake_live(monkeypatch, seen, fail=("c1",))
    assert cli.main(["run", "--set", "own"]) == 1
    assert [s[0] for s in seen] == ["c0", "c1", "c2"]
    data = json.loads(sorted((d / "results").glob("*.json"))[-1].read_text())
    assert [f["case"] for f in data["failed"]] == ["c1"] and len(data["rows"]) == 2


@pytest.mark.usefixtures("home")
def test_report_prints_the_newest_result(capsys):
    d = write_cases(1)
    assert cli.main(["report", "--set", "own"]) == 2 and "no results in own" in capsys.readouterr().err
    (d / "results").mkdir()
    row = {"real": 1, "serious": 0, "nit": 0, "wrong": 0, "ungraded": 0, "unverified": 0, "recall": 1.0, "precision": 1.0, "cost_usd": 1.0}
    (d / "results" / "20260101T000000Z.json").write_text(json.dumps({"summary": {"old": row}}))
    (d / "results" / "20260102T000000Z.json").write_text(json.dumps({"summary": {"new": row}}))
    assert cli.main(["report", "--set", "own"]) == 0
    out = capsys.readouterr().out
    assert "new" in out and "old" not in out


@pytest.mark.usefixtures("home")
def test_usage_errors_exit_2(monkeypatch):
    assert cli.main(["run", "--set", "nope"]) == 2
    write_cases(1)
    assert cli.main(["run", "--set", "own", "--variant", "sonnet"]) == 2
    assert cli.main(["run", "--set", "../x"]) == 2
    assert cli.main([]) == 2


@pytest.mark.usefixtures("home")
def test_non_positive_limit_is_a_usage_error(monkeypatch):
    write_cases(3)
    seen = []
    fake_live(monkeypatch, seen)
    assert cli.main(["run", "--set", "own", "--limit", "-1"]) == 2
    assert cli.main(["run", "--set", "own", "--limit", "0"]) == 2
    assert seen == []


@pytest.mark.usefixtures("home")
def test_experiments_doc_has_the_section():
    text = (ROOT / "docs" / "experiments.md").read_text(encoding="utf-8")
    assert "## Reviewer eval" in text
    section = text.split("## Reviewer eval", 1)[1].split("\n## ", 1)[0]
    for cmd in ("make-case", "run", "report"):
        assert cmd in section


@pytest.mark.usefixtures("home")
def test_run_results_keep_the_unverified_findings_per_case_and_variant(monkeypatch):
    d = write_cases(1)
    item = {"file": "a", "line": 3, "quote": "q2", "problem": "p2"}
    monkeypatch.setattr(live, "review", lambda case, variant, work: {
        "findings": [], "unverified": 1, "unverified_items": [item], "cost_usd": 1.0, "seconds": 1.0})
    monkeypatch.setattr(live, "grade", lambda case, pooled, model="opus": {})
    assert cli.main(["run", "--set", "own", "--variant", "a=sonnet:low"]) == 0
    row = json.loads(next((d / "results").glob("*.json")).read_text())["rows"][0]
    assert row["case"] == "c0" and row["unverified_items"] == {"a": [item]}
    assert row["variants"]["a"]["unverified"] == 1


@pytest.mark.usefixtures("home")
def test_a_repeated_variant_name_is_a_usage_error(monkeypatch):
    write_cases(1)
    seen = []
    fake_live(monkeypatch, seen)
    assert cli.main(["run", "--set", "own", "--variant", "a=opus:high", "--variant", "a=sonnet:low"]) == 2
    assert seen == []


# --- from test_reviewer_eval_live.py --------------------------------------------------------------------------
# reviewer_eval_live.py with every subprocess and model call faked; git runs for real in tmp repos.

@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    git(r, "init", "-q")
    (r / "a.py").write_text("for i in range(n - 1):\n    pass\n")
    git(r, "add", ".")
    git(r, "commit", "-qm", "one")
    base = git(r, "rev-parse", "HEAD")
    (r / "a.py").write_text("x = 1\nfor i in range(n - 1):\n    pass\n")
    git(r, "commit", "-qam", "two")
    merge = git(r, "rev-parse", "HEAD")
    return {"id": "pr-7", "repo": str(r), "base": base, "merge": merge, "title": "Fix loop", "body": "Body text"}


def test_checkout_detaches_at_merge_without_a_remote(repo, tmp_path):
    work = tmp_path / "work"
    clone = live.checkout(repo, work)
    assert clone == work / "pr-7"
    assert git(clone, "rev-parse", "HEAD") == repo["merge"]
    assert git(clone, "remote") == ""
    (clone / "stale.txt").write_text("x")
    again = live.checkout(repo, work)
    assert again == clone and not (clone / "stale.txt").exists()


def test_packet_writes_spec_and_returns_the_packet_path(tmp_path, monkeypatch):
    seen = {}

    def fake(cmd, cwd, env=None, timeout=600):
        seen["cmd"], seen["cwd"] = cmd, cwd
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(live, "_run", fake)
    case = {"id": "c", "base": "BASE", "title": "My title", "body": "My body"}
    out = live.packet(tmp_path, case)
    assert out == tmp_path / ".superlite" / "review-packet.md"
    spec = (tmp_path / ".superlite" / "spec.md").read_text()
    assert spec.startswith("# My title\n\nMy body")
    cmd = seen["cmd"]
    assert "packet" in cmd and "--inline" in cmd and "--spec" in cmd
    assert cmd[cmd.index("--base") + 1] == "BASE" and seen["cwd"] == tmp_path
    monkeypatch.setattr(live, "_run", lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="boom text"))
    with pytest.raises(live.LiveError, match="boom text"):
        live.packet(tmp_path, case)


def stream(text, cost=0.42):
    return "\n".join(json.dumps(e) for e in [{"type": "system"}, {"type": "result", "result": text, "total_cost_usd": cost}])


REPLY = ("Verdict: CHANGES_REQUESTED\n"
         "a.py:2 - off by one - use <= - tier 1 - quote: `for i in range(n - 1):`\n"
         "a.py:1 - ghost - drop it - tier 2 - quote: `not in the file at all`\n")


@pytest.fixture
def faked(repo, monkeypatch):
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "0")
    seen = {"cmds": []}
    real_run = live._run

    def fake(cmd, cwd, env=None, timeout=600):
        if cmd and cmd[0] == "git":
            return real_run(cmd, cwd, env, timeout)
        if "packet" in cmd:
            (Path(cwd) / ".superlite").mkdir(exist_ok=True)
            (Path(cwd) / ".superlite" / "review-packet.md").write_text("packet")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        seen["cmds"].append(cmd)
        seen["env"] = env
        return SimpleNamespace(returncode=0, stdout=seen.get("stdout", stream(REPLY)), stderr="")

    monkeypatch.setattr(live, "_run", fake)
    return seen


def test_review_parses_verifies_and_fingerprints(repo, tmp_path, faked):
    out = live.review(repo, {"name": "current", "model": "opus", "effort": "high"}, tmp_path / "w")
    assert out["unverified"] == 1 and out["cost_usd"] == 0.42 and isinstance(out["seconds"], float)
    assert len(out["findings"]) == 1
    f = out["findings"][0]
    assert f["file"] == "a.py" and f["line"] == 2 and len(f["fp"]) == 10


def test_review_uses_the_variant_model_and_effort(repo, tmp_path, faked):
    live.review(repo, {"name": "v", "model": "sonnet", "effort": "low"}, tmp_path / "w")
    cmd = faked["cmds"][0]
    assert cmd[cmd.index("--agent") + 1] == "final-reviewer"
    assert json.loads(cmd[cmd.index("--agents") + 1])["final-reviewer"]["model"] == "sonnet"
    assert cmd[cmd.index("--effort") + 1] == "low"
    assert not any(k.startswith(("CLAUDE", "ANTHROPIC")) for k in faked["env"])


def test_review_model_failure_raises_live_error(repo, tmp_path, faked):
    faked["stdout"] = "no events here"
    with pytest.raises(live.LiveError, match="pr-7.*current"):
        live.review(repo, {"name": "current", "model": "opus", "effort": "high"}, tmp_path / "w")


def fake_ask(monkeypatch, reply, store=None):
    def ask(prompt, cwd, model="opus"):
        if store is not None:
            store.append(prompt)
        return common.Run([], 1.0, {"result": reply})

    monkeypatch.setattr(live, "_ask", ask)


def test_grade_parses_array_and_bad_reply_gives_no_grades(repo, monkeypatch):
    pooled = [{"fp": "f1", "file": "a.py", "line": 2, "problem": "p", "quote": "q"}]
    fake_ask(monkeypatch, 'Here: [{"fp": "f1", "grade": "real", "serious": true}, {"grade": "nit"}]')
    assert live.grade(repo, pooled) == {"f1": {"grade": "real", "serious": True}}
    fake_ask(monkeypatch, "no array")
    assert live.grade(repo, pooled) == {}


def test_grade_cuts_the_diff_to_60000_characters(repo, monkeypatch):
    prompts = []
    fake_ask(monkeypatch, "[]", prompts)
    monkeypatch.setattr(live, "_run", lambda cmd, cwd, env=None, timeout=600: SimpleNamespace(returncode=0, stdout="x" * 100000, stderr=""))
    live.grade(repo, [])
    p = prompts[0]
    assert "x" * 60000 in p and "x" * 60001 not in p
    assert p.split("x" * 60000)[1].startswith("\n(diff cut)")


def test_grade_prompt_hides_variant_names(repo, monkeypatch):
    prompts = []
    fake_ask(monkeypatch, "[]", prompts)
    live.grade(repo, [{"fp": "abc123def0", "file": "a.py", "line": 2, "problem": "off by one", "quote": "q"}])
    assert "abc123def0 | a.py:2 | off by one | q" in prompts[0]
    assert "current" not in prompts[0] and "variant" not in prompts[0].lower()


def test_parse_stream_reads_the_last_result():
    run = common.parse_stream(stream("hi"), 2.0)
    assert run.text == "hi" and run.cost == 0.42 and run.seconds == 2.0


def test_grade_diff_failure_raises_live_error(repo, monkeypatch):
    fake_ask(monkeypatch, "[]")
    monkeypatch.setattr(live, "_run", lambda cmd, cwd, env=None, timeout=600: SimpleNamespace(returncode=128, stdout="", stderr="bad object"))
    with pytest.raises(live.LiveError, match="bad object"):
        live.grade(repo, [])


def test_grade_skips_a_bracket_in_prose_before_the_array(repo, monkeypatch):
    pooled = [{"fp": "f1", "file": "a.py", "line": 2, "problem": "p", "quote": "q"}]
    fake_ask(monkeypatch, 'See [1] first: [{"fp": "f1", "grade": "wrong", "serious": false}] done [2]')
    assert live.grade(repo, pooled) == {"f1": {"grade": "wrong", "serious": False}}


def test_checkout_refuses_an_id_that_leaves_the_work_folder(repo, tmp_path):
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "f.txt").write_text("x")
    (tmp_path / "work").mkdir()
    with pytest.raises(live.LiveError):
        live.checkout({**repo, "id": "../keep"}, tmp_path / "work")
    assert (keep / "f.txt").exists()


def _timeout(*a, **k):
    raise subprocess.TimeoutExpired("cmd", 1)


def test_a_timeout_in_grade_git_or_packet_raises_live_error(repo, tmp_path, monkeypatch):
    fake_ask(monkeypatch, "[]")
    monkeypatch.setattr(live, "_ask", _timeout)
    with pytest.raises(live.LiveError, match="timed out"):
        live.grade(repo, [])
    monkeypatch.setattr(live, "_run", _timeout)
    with pytest.raises(live.LiveError, match="timed out"):
        live.grade(repo, [])
    with pytest.raises(live.LiveError, match="timed out"):
        live.checkout(repo, tmp_path / "work")
    with pytest.raises(live.LiveError, match="timed out"):
        live.packet(tmp_path, repo)


RUN_VARS = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_STATE_DIR", "SUPERLITE_FINAL_REVIEW")


def test_reviewer_and_grader_children_get_no_superlite_run_vars(repo, tmp_path, faked, monkeypatch):
    for k in RUN_VARS:
        monkeypatch.setenv(k, "host-run")
    live.review(repo, {"name": "current", "model": "opus", "effort": "high"}, tmp_path / "w")
    assert not [k for k in faked["env"] if k.startswith("SUPERLITE_")]
    seen = {}

    def fake_sub(args, **kw):
        seen["env"] = kw["env"]
        return SimpleNamespace(returncode=0, stdout=stream("[]"), stderr="")

    monkeypatch.setattr(common, "subprocess", SimpleNamespace(run=fake_sub))
    live.grade(repo, [])
    assert not [k for k in seen["env"] if k.startswith("SUPERLITE_")]


def test_review_keeps_the_unverified_findings(repo, tmp_path, faked):
    out = live.review(repo, {"name": "current", "model": "opus", "effort": "high"}, tmp_path / "w")
    assert out["unverified"] == 1
    assert out["unverified_items"] == [{"file": "a.py", "line": 1, "quote": "not in the file at all", "problem": "ghost"}]


def test_grade_pooled_annotated_list_of_dict():
    assert live.grade.__annotations__["pooled"] in (list[dict], "list[dict]", "list[dict[str, Any]]")


def test_review_makes_paths_relative_to_the_clone_before_fingerprinting(repo, tmp_path, faked):
    work = tmp_path / "w"
    clone = (work / repo["id"]).resolve()
    q = "quote: `for i in range(n - 1):`"
    faked["stdout"] = stream("Verdict: CHANGES_REQUESTED\n"
                             f"a.py:2 - off by one - use <= - tier 1 - {q}\n"
                             f"./a.py:2 - off by one - use <= - tier 1 - {q}\n"
                             f"{clone}/a.py:2 - off by one - use <= - tier 1 - {q}\n")
    out = live.review(repo, {"name": "current", "model": "opus", "effort": "high"}, work)
    assert [f["file"] for f in out["findings"]] == ["a.py"] * 3
    assert len({f["fp"] for f in out["findings"]}) == 1
