"""#1246: every finish prints exactly one `stamp:` line: the run to make, or `stamp: none (<why>)`."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from test_finish_archive_commit_1175 import git, head, hook, line, quiet, repo, run  # noqa: F401
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402

N1 = "stamp: none (no ship gate: {root}/.maxapp sets no test_paths and no smoke_plan with ui_paths)"
N2 = ("stamp: no archive commit; maxapp ship needs a stamp for HEAD's exact tree: run maxapp test in {root} unless they "
      "already ran green on it, and commit nothing after it (#1246)")
N3 = "stamp: none (no archive commit: this run's tasks are checkpoints; finish names the run after sl autocommit apply)"
S2 = "stamp: the archives are not committed; commit them, then run maxapp test in {root} and commit nothing after it (#1246)"


def n1(root):
    return N1.format(root=root.resolve())


def checkpoints(root):
    (root / ".superlite" / "checkpoints.json").write_text(json.dumps(
        {"run": "r1", "entries": [{"task": "T1", "title": "t", "files": ["a.py"]}]}), encoding="utf-8")
    (root / "a.py").write_text("a\n", encoding="utf-8")


def run_no_plan(root, capsys):
    (root / ".superlite" / "plan.md").unlink(missing_ok=True)
    sd = root / ".superlite"
    finish.main(["--ledger", str(sd / "progress.md"), "--log", str(sd / "incidents.jsonl")])
    got = capsys.readouterr()
    return got.out + got.err


def test_every_finish_prints_one_stamp_line(repo, capsys):  # noqa: F811
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == n1(repo)
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == n1(repo)
    assert line(run_no_plan(repo, capsys), "stamp:") == n1(repo)


def test_no_gate_wins(repo, capsys):  # noqa: F811
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == n1(repo)
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == n1(repo)
    (repo / ".maxapp").write_text("smoke_plan=x\n", encoding="utf-8")
    (repo / ".superlite" / "progress.md").write_text("- Ruling: y\n", encoding="utf-8")
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == n1(repo)
    (repo / ".maxapp").unlink()
    checkpoints(repo)
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == n1(repo)
    (repo / ".superlite" / "checkpoints.json").unlink()
    (repo / ".superlite" / "progress.md").write_text("- Ruling: z\n", encoding="utf-8")
    hook(repo, "echo nope\nexit 1\n")
    _, out = run(repo, capsys)
    assert "not committed: nope" in out
    assert line(out, "stamp:") == n1(repo)


def test_unchanged_with_gate_prints_n2(repo, capsys):  # noqa: F811
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    run(repo, capsys)
    _, out = run(repo, capsys)
    assert "(already committed: no change)" in out
    assert line(out, "stamp:") == N2.format(root=repo.resolve())


def test_failed_commit_with_gate_prints_s2(repo, capsys):  # noqa: F811
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    hook(repo, "echo nope\nexit 1\n")
    _, out = run(repo, capsys)
    assert "not committed: nope" in out
    assert line(out, "stamp:") == S2.format(root=repo.resolve())


def test_checkpoints_with_gate_print_n3(repo, capsys):  # noqa: F811
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    checkpoints(repo)
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == N3
    lines = out.splitlines()
    assert lines[[i for i, ln in enumerate(lines) if ln.startswith("archived: ")][0] + 1] == N3


def test_no_archive_prints_stamp_line(repo, capsys):  # noqa: F811
    out = run_no_plan(repo, capsys)
    assert line(out, "archived: ") is None
    lines = out.splitlines()
    i = lines.index(n1(repo))
    assert lines[i + 1] == ""
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    out = run_no_plan(repo, capsys)
    assert line(out, "archived: ") is None
    assert line(out, "stamp:") == N2.format(root=repo.resolve())


def test_summary_without_archive_prints_no_stamp(repo):  # noqa: F811
    sd = repo / ".superlite"
    out = finish.summary(str(sd / "progress.md"), str(sd / "incidents.jsonl"), plan=str(sd / "plan.md"), archive=False)
    assert "stamp:" not in out


def test_stamp_line_texts(repo):  # noqa: F811
    assert finish.stamp_line(repo, "", "none") == N1.format(root=repo)
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    assert finish.stamp_line(repo, "", "unchanged") == N2.format(root=repo)


def test_tools_finish_row_names_stamp_none():
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("| `finish` |"))
    assert "stamp: none (<why>)" in row and "#1246" in row
