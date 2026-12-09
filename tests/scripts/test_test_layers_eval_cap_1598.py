"""#1598: run evals refuses a plugin folder over claude plugin eval's entry cap."""
import os

from test_test_layers import cli, repo, tl  # noqa: F401


def fill(d, n):
    os.makedirs(d, exist_ok=True)
    for i in range(n):
        (d / f"f{i}").write_text("")


def run_main(repo, tmp_path, *layers_and_overrides, root=None):
    return tl.main(["run", *layers_and_overrides[0], "--root", str(root or repo), "--state", str(tmp_path / "s.json"), "--command-override", *layers_and_overrides[1]])


def test_plugin_entries_counts_files_and_folders(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "c.txt").write_text("")
    (tmp_path / "d.txt").write_text("")
    assert tl.plugin_entries(tmp_path) == (4, {"a": 3, "d.txt": 1})


def test_skips_git_and_node_modules(tmp_path):
    fill(tmp_path / ".git" / "objects", 100)
    fill(tmp_path / "node_modules" / "p", 100)
    fill(tmp_path / "sub" / "node_modules" / "q", 10)
    (tmp_path / "keep.txt").write_text("")
    assert tl.plugin_entries(tmp_path) == (2, {"keep.txt": 1, "sub": 1})


def test_ignored_folders_count(tmp_path):
    fill(tmp_path / "__pycache__", 5)
    fill(tmp_path / ".superlite" / "runs" / "r1", 5)
    fill(tmp_path / ".claude" / "worktrees" / "w", 5)
    total, tops = tl.plugin_entries(tmp_path)
    assert total == 22
    assert (tops["__pycache__"], tops[".superlite"], tops[".claude"]) == (6, 8, 8)


def test_symlinked_folder_not_followed(tmp_path):
    fill(tmp_path / "real", 10)
    os.symlink(tmp_path / "real", tmp_path / "link")
    assert tl.plugin_entries(tmp_path)[0] == 12


def test_over_cap_refuses_before_start_run(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tl, "EVAL_ENTRY_CAP", 20)
    fill(repo / ".superlite" / "runs" / "r1", 30)
    seen = []
    monkeypatch.setattr(tl.layer_store, "start_run", lambda state, layer, *a, **k: seen.append(layer))
    assert run_main(repo, tmp_path, ["evals"], ["evals=touch ran.flag"]) == 1
    out = capsys.readouterr()
    assert "evals: not run (" in out.out
    assert "entries; claude plugin eval refuses a plugin folder with more than 20)" in out.out
    assert ".superlite 3" in out.err and "fresh worktree" in out.err
    assert not (repo / "ran.flag").exists()
    assert "evals" not in seen


def test_under_cap_runs(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tl, "EVAL_ENTRY_CAP", 10000)
    assert run_main(repo, tmp_path, ["evals"], ["evals=touch ran.flag"]) == 0
    assert (repo / "ran.flag").exists()
    assert "evals: green" in capsys.readouterr().out


def test_cap_only_gates_evals(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tl, "EVAL_ENTRY_CAP", 20)
    fill(repo / ".superlite" / "runs" / "r1", 30)
    assert run_main(repo, tmp_path, ["evals", "headless"], ["headless=true", "evals=touch ran.flag"]) == 1
    out = capsys.readouterr().out
    assert "headless: green" in out and "evals: not run (" in out
    assert not (repo / "ran.flag").exists()


def test_largest_folders_listed_top_five(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tl, "EVAL_ENTRY_CAP", 5)
    plug = tmp_path / "plug"
    for name, n in zip("abcdefg", (7, 6, 5, 4, 3, 2, 1)):
        fill(plug / name, n)
    assert run_main(None, tmp_path, ["evals"], ["evals=true"], root=plug) == 1
    err = capsys.readouterr().err
    assert "largest: a 8, b 7, c 6, d 5, e 4\n" in err
    assert "f " not in err.split("largest:")[1].splitlines()[0] and "g " not in err.split("largest:")[1].splitlines()[0]
    assert "__pycache__ folders: 0" in err
