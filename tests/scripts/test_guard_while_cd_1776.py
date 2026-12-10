"""#1776: a rolled loop after a `cd` is replayed from its own header, not the whole text from the project root."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_guard_cd_loop_1551 import P, _blocks, _main, _no_guard_error, _passes, steps  # noqa: E402,F401


def test_issue_while_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do printf x > a.md; break; done")


def test_until_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; until false; do printf x > a.md; break; done")


def test_and_chain_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite && while true; do printf x > a.md; break; done")


def test_newline_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite\nwhile true; do printf x > a.md; break; done")


def test_rolled_for_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in $(cat list); do printf x > a.md; done")


def test_nested_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do for f in a b; do printf x > $f.md; done; break; done")


def test_body_cd_inside_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite/fleet; while true; do printf x > a.md; cd ../fleet; break; done")


def test_write_after_while_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do echo hi; break; done; printf x > c.md")


def test_while_read_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; while read l; do printf x > a.md; done < in.txt")


def test_no_cd_root_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "while true; do printf x > a.md; break; done", "a.md")


def test_src_while_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd src; while true; do printf x > a.py; break; done", "src/a.py")


def test_cd_up_after_loop_then_write_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do cd ..; break; done; printf x > a.md", "a.md")


def test_nested_inner_cd_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do while true; do cd ../src; break; done; printf x > a.py; break; done", "src/a.py")


def test_until_body_cd_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; until false; do printf x > a.py; cd ../src; done", "src/a.py")


def test_rolled_for_body_cd_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in $(cat list); do printf x > a.py; cd ../src; done", "src/a.py")


def test_piped_loop_cd_up_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite/fleet; seq 2 | while read l; do printf x > a.md; cd ..; done")


def test_function_with_loop_blocks(P, tmp_path, monkeypatch, capsys):
    _blocks(P, tmp_path, monkeypatch, capsys, "f() { while true; do printf x > a.md; break; done; }; cd .superlite; f; cd ..; f", "a.md")


def test_no_fixed_point_blocks(P, tmp_path, monkeypatch, capsys):
    Path(P, ".superlite", *["n"] * 14).mkdir(parents=True)
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do cd n; printf x > a.md; done")


def test_steps_drop(P, tmp_path, monkeypatch, capsys, steps):
    code, err = _main(P, tmp_path, monkeypatch, capsys, 'cd .superlite; while true; do echo "$(grep x a.md)"; break; done')
    assert code == 0, err
    _no_guard_error(tmp_path)
    assert steps[0] < BEFORE_STEPS, steps[0]


BEFORE_STEPS = 78  # measured before #1776: the whole text was walked again from the folders the loop left


def test_nested_timed_loop_second_round_blocks(P, tmp_path, monkeypatch, capsys):  # F-T1-1: `time while` opens a block like `while`, so the outer loop keeps its own replay
    _blocks(P, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do time while false; do true; done; printf x > a.md; cd ..; done", "a.md")


def test_nested_rolled_loops_stay_in_budget(P, tmp_path, monkeypatch, capsys, steps):  # F-T1-2: a loop whose first pass leaves the folders and variables as they were is not walked again
    n = 12
    _passes(P, tmp_path, monkeypatch, capsys, "cd .superlite; " + "while false; do " * n + "true; " + "done; " * n)
    assert steps[0] < 200, steps[0]


def test_chain_skip_start_folder_is_not_replayed(P, tmp_path, monkeypatch, capsys):  # a chain that skips the loop leaves the shell in the project and runs nothing; the replay starts from the folders the body left
    _passes(P, tmp_path, monkeypatch, capsys, f"cd {P}/../o/p && git init -q && while true; do printf x > t1.py; break; done")
