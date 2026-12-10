"""Guard replay end to end: extract, freeze and eval on the real hooks of this checkout (#1533, D8)."""

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bench"))

from guard_replay import corpus, extract, freeze  # noqa: E402
from guard_replay import eval as guard_eval  # noqa: E402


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
