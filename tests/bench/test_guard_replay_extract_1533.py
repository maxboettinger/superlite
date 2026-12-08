"""Fidelity filter and extract CLI of the guard replay corpus (#1533, D2)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus, extract, replay  # noqa: E402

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


def outcome(*refusals, crash=None, hook=HOOK):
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
        table = {"pkill -f x": outcome(refusal("pkill -f x"))}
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


def run_main(events, folder, *extra):
    return extract.main(["--events", str(events), "--dir", str(folder), "--seed", "1", *extra])


@pytest.mark.parametrize(
    ("item", "result", "cause"),
    [
        (entry(), outcome(refusal()), "eligible"),
        (
            entry(),
            outcome(refusal(), refusal(rule="backlog-main-only", hook="block-coordinator-edits")),
            "out-of-scope-refusal",
        ),
        (entry(), outcome(refusal(), hook="rewrite-test-runs"), "out-of-scope-refusal"),
        (entry(), corpus.Outcome((), ()), "no-refusal"),
        (entry(), outcome(refusal(rule="worker-ps")), "rule-changed"),
        (entry(), outcome(), "rule-changed"),
        (
            entry("rg a|b src", "research-bash", "not on the allowlist: rg a|b src"),
            outcome(
                refusal("not on the allowlist: rg a", "research-bash", "researcher-bash"), hook="researcher-bash"
            ),
            "target-changed",
        ),
        (entry(), outcome(refusal(), crash="block-unsafe-kill: exit 1"), "hook-crash"),
    ],
)
def test_fidelity_causes(item, result, cause):
    kept, report = extract.fidelity([item], run=fake({item.fixture.command: result}))
    assert kept == ([item] if cause == "eligible" else [])
    assert report == {(item.rule, cause): 1}


def test_fidelity_keeps_input_order_with_jobs():
    entries = [entry(f"pkill p{i}") for i in range(20)]
    table = {e.fixture.command: outcome(refusal(e.target)) for e in entries}
    kept, report = extract.fidelity(entries, run=fake(table), jobs=4)
    assert kept == entries
    assert report == {("kill-pattern", "eligible"): 20}


def test_main_writes_corpus_and_report(tmp_path, runner, capsys):
    folder = tmp_path / "data"
    assert run_main(write_events(tmp_path), folder) == 0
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
        assert run_main(write_events(tmp_path), folder) == 0
    finally:
        os.umask(old)
    assert (folder / "extract-report.json").stat().st_mode & 0o777 == 0o600
    assert not [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_dry_run_writes_nothing(tmp_path, runner, capsys):
    events = write_events(tmp_path)
    assert run_main(events, tmp_path / "real") == 0
    written = capsys.readouterr().err
    folder = tmp_path / "dry"
    folder.mkdir()
    assert run_main(events, folder, "--dry-run") == 0
    assert capsys.readouterr().err == written
    assert list(folder.iterdir()) == []


def test_refuses_frozen_folder(tmp_path, runner):
    events = write_events(tmp_path)
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    assert run_main(events, folder) == 2
    assert [p.name for p in folder.iterdir()] == ["manifest.json"]
    assert run_main(events, folder, "--force") == 0
    assert (folder / "corpus.jsonl").is_file()


def test_no_event_files(tmp_path):
    assert run_main(tmp_path / "missing.jsonl", tmp_path / "data") == 2
    assert not (tmp_path / "data").exists()


def test_refuses_dir_inside_checkout(tmp_path, runner):
    events = write_events(tmp_path)
    root = tmp_path / "checkout"
    (root / "data").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(root / "data")
    for folder in (root / "data", link):
        for extra in ((), ("--force",)):
            assert run_main(events, folder, "--root", str(root), *extra) == 2
    assert list((root / "data").iterdir()) == []


def test_refuses_dir_inside_invoking_checkout(tmp_path, runner, monkeypatch):
    events = write_events(tmp_path)
    invoking = tmp_path / "invoking"
    invoking.mkdir()
    monkeypatch.setattr(corpus, "ROOT", invoking)
    other = tmp_path / "other"
    other.mkdir()
    for extra in ((), ("--force",)):
        assert run_main(events, invoking / "data", "--root", str(other), *extra) == 2
    assert list(invoking.iterdir()) == []


def test_fidelity_needs_a_refusing_run_of_the_entry_hook():
    item = entry()
    logged_only = corpus.Outcome((corpus.HookRun(HOOK, 0, 5.0, False, None),), (refusal(),))
    kept, report = extract.fidelity([item], run=fake({item.fixture.command: logged_only}))
    assert kept == []
    assert report == {(item.rule, "no-refusal"): 1}
