"""#1551: a loop after a `cd` is replayed from the folder the `cd` leads to, not from the project root."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import main  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/fleet", "docs"):
        (p / d).mkdir(parents=True)
    return str(p)


@pytest.fixture
def steps(monkeypatch):
    count = [0]
    orig = guard_judge._tick

    def tick(ctx):
        count[0] += 1
        orig(ctx)

    monkeypatch.setattr(guard_judge, "_tick", tick)
    return count


def _main(P, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_SECONDS", raising=False)
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    return code, capsys.readouterr().err


def _no_guard_error(tmp_path):  # main exits 0 after an internal error too; a pass must not come from one
    log = tmp_path / "sd" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


def _passes(P, tmp_path, monkeypatch, capsys, cmd):
    code, err = _main(P, tmp_path, monkeypatch, capsys, cmd)
    assert code == 0, err
    _no_guard_error(tmp_path)


def _blocks(P, tmp_path, monkeypatch, capsys, cmd, target=None):
    code, err = _main(P, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2, err
    if target is not None:
        assert f"Blocked target: {target}" in err, err


def test_issue_semicolon_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in a b; do printf x > $f.md; done")


def test_issue_and_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite && for f in a b; do printf x > $f.md; done")


def test_issue_newline_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite\nfor f in a b; do printf x > $f.md; done")


def test_write_after_loop_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in a b; do echo hi; done; printf x > c.md")


def test_unrolled_cd_up_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite/fleet; for f in a b; do printf x > $f.md; cd ..; done")


def test_loop_values_still_judged(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in a ../src/b; do printf x > $f.md; done", "src/b.md")


def test_loop_cd_up_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite/fleet; while true; do printf x > a.md; cd ..; done", "a.md")


def test_unrolled_cd_up_then_write_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in a b; do cd ..; done; printf x > a.md")


def test_src_loop_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd src; for f in a b; do printf x > $f.py; done", "src/a.py")


def test_while_body_cd_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do printf x > a.py; cd ../src; done")


def test_trailing_cd_after_while_blocks(P, tmp_path, monkeypatch, capsys):  # a later iteration writes src/a.md
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do printf x > a.md; cd ../src; done; cd ../docs")


def test_two_loops_pass(P, tmp_path, monkeypatch, capsys):  # the second loop never runs the first again (#1776)
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do printf x > a.md; break; done; cd ../src; while true; do cd ../.superlite; done")


def test_two_loops_body_cd_blocks(P, tmp_path, monkeypatch, capsys):  # iteration 2 of the first loop writes src/a.md
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do printf x > a.md; cd ../src; done; cd ../docs; while true; do cd ..; done", "src/a.md")


def test_steps_drop(P, tmp_path, monkeypatch, capsys, steps):
    code, err = _main(P, tmp_path, monkeypatch, capsys, 'cd .superlite; for f in a b c d; do echo "$(grep x $f.md)"; done')
    assert code == 0, err
    _no_guard_error(tmp_path)
    assert steps[0] < BEFORE_STEPS, steps[0]


BEFORE_STEPS = 232  # measured before #1551: the unrolled loop was walked a second time from the end folder
