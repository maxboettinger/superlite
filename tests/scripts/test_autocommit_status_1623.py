"""autocommit status names the files apply leaves out and the files it commits at an earlier version (#1623)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import SCRIPTS  # noqa: E402
from helpers.gitops import make_repo, git, run  # noqa: E402
from test_autocommit_final_tree_1623 import cp, drop, private_then_pseudo  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402


def test_status_names_dropped_file(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    drop(repo, monkeypatch)
    r = run("autocommit", "status", cwd=repo)
    assert "apply leaves out of every commit: secret.txt (in an earlier checkpoint, not in the final tree)" in r.stdout


def test_status_names_replaced_file(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    r = run("autocommit", "status", cwd=repo)
    assert "apply commits an earlier version of: q.txt; apply --final-tree commits only the final content" in r.stdout
    assert "apply leaves out" not in r.stdout


def test_status_plain_run_unchanged(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    cp(repo, monkeypatch, "T1", ["a.txt"], a_txt="a\n")
    cp(repo, monkeypatch, "T2", ["b.txt"], b_txt="b\n")
    st = autocommit.load_state()
    want = [f"checkpoints for run {st['run']} (base {autocommit.base_of(st)[:10]}):"]
    want += [f"- {e['sha'][:10]} {e['title']} ({len(e['files'])} files)" for e in st["entries"]]
    assert autocommit.listing().split("\n") == want and len(want) == 3


def test_same_task_rewrite_is_not_replaced(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="private\n")
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="pseudo\n")
    assert autocommit.replaced_files(autocommit.load_state()) == []
    assert "earlier version" not in autocommit.listing()


def test_replaced_files_examples(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    assert autocommit.replaced_files(autocommit.load_state()) == ["q.txt"]
    (tmp_path / "two").mkdir()
    repo2 = make_repo(tmp_path / "two")
    cp(repo2, monkeypatch, "T1", ["a.txt"], a_txt="a\n")
    cp(repo2, monkeypatch, "T2", ["b.txt"], b_txt="b\n")
    assert autocommit.replaced_files(autocommit.load_state()) == []


def test_status_drops_replaced_line_when_a_file_is_dropped(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    drop(repo, monkeypatch)
    cp(repo, monkeypatch, "T3", ["q.txt"], q_txt="private\n")
    cp(repo, monkeypatch, "T4", ["q.txt"], q_txt="pseudo\n")
    assert autocommit.replaced_files(autocommit.load_state()) == ["q.txt"]
    r = run("autocommit", "status", cwd=repo)
    assert "apply leaves out of every commit: secret.txt" in r.stdout
    assert "earlier version" not in r.stdout


def test_replaced_file_when_a_later_group_returns_to_the_first_content(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="X\n")
    cp(repo, monkeypatch, "T2", ["q.txt"], q_txt="Y\n")
    cp(repo, monkeypatch, "T3", ["q.txt"], q_txt="X\n")
    assert autocommit.replaced_files(autocommit.load_state()) == ["q.txt"]
