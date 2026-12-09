"""#1507: `sl render_edit verify` names each recorded throwaway a `maxapp remote` run would leave behind."""
from __future__ import annotations

import os
import subprocess

from test_render_edit_547 import repo  # puts the scripts folder on sys.path

import render_edit  # noqa: E402


def _exclude(r, *lines):
    p = r / ".git" / "info" / "exclude"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(x + "\n" for x in lines), encoding="utf-8")


def _env(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)


def test_verify_nothing_recorded(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    repo(tmp_path, monkeypatch)
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "nothing recorded\n"


def test_verify_new_file_sent(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/driver.mjs\n"


def test_verify_names_ignore_rule(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "# local", "driver.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out == "not sent Demo/driver.mjs: ignored by .git/info/exclude:2:driver.mjs\n"


def test_verify_tracked_file_sent_despite_exclude(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 0
    (r / "Demo" / "Seed.swift").write_text("let a = 2\n", encoding="utf-8")
    _exclude(r, "Seed.swift")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/Seed.swift\n"


def test_verify_absent_and_mixed(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/a.mjs", "Demo/b.mjs", "Demo/c.mjs"]) == 0
    (r / "Demo" / "a.mjs").write_text("a\n", encoding="utf-8")
    (r / "Demo" / "b.mjs").write_text("b\n", encoding="utf-8")
    (r / ".gitignore").write_text("b.mjs\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out == (
        "sent Demo/a.mjs\n"
        "not sent Demo/b.mjs: ignored by .gitignore:1:b.mjs\n"
        "absent Demo/c.mjs\n")


def test_verify_glob_name_literal(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/a[b].mjs"]) == 0
    (r / "Demo" / "a[b].mjs").write_text("x\n", encoding="utf-8")
    (r / "Demo" / "ab.mjs").write_text("y\n", encoding="utf-8")
    _exclude(r, "Demo/ab.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/a[b].mjs\n"


def test_verify_plan_flag_reads_that_run(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    run = tmp_path / "bound"
    run.mkdir()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(run))
    assert render_edit.main(["start", "Demo/ok.mjs"]) == 0  # the default folder: a sent file
    (r / ".superlite" / "stable.json").write_text("{}", encoding="utf-8")  # the plan's run folder
    monkeypatch.delenv("SUPERLITE_STATE_DIR")
    assert render_edit.main(["start", "Demo/driver.mjs", "--plan", str(r / "plan.md")]) == 0
    (r / "Demo" / "ok.mjs").write_text("x\n", encoding="utf-8")
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")
    capsys.readouterr()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(run))
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/ok.mjs\n"
    assert render_edit.main(["verify", "--plan", str(r / "plan.md")]) == 1
    assert capsys.readouterr().out.startswith("not sent Demo/driver.mjs: ignored by ")


def test_verify_linked_worktree_common_exclude(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(r), "worktree", "add", "-q", "--detach", str(wt)], check=True)
    (wt / ".superlite").mkdir()
    monkeypatch.chdir(wt)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (wt / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")  # the common .git/info/exclude
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("not sent Demo/driver.mjs: ignored by ")
    assert "info/exclude:1:driver.mjs" in out


def test_verify_unreadable_record_fails(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    (r / ".superlite" / "render-edits.json").write_text('{"files": {"Demo/a.mj', encoding="utf-8")
    assert render_edit.main(["verify"]) == 2
    err = capsys.readouterr().err
    assert "cannot read" in err and "render-edits.json" in err
    (r / ".superlite" / "render-edits.json").write_text('{"files": {}}', encoding="utf-8")
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "nothing recorded\n"


def test_verify_nested_repository_sent(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    sub = r / "Demo" / "sub"
    sub.mkdir()
    subprocess.run(["git", "-C", str(sub), "init", "-q"], check=True)
    assert render_edit.main(["start", "Demo/sub/x.mjs"]) == 0
    (sub / "x.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/sub/x.mjs\n"
    _exclude(r, "Demo/sub/")
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out.startswith("not sent Demo/sub/x.mjs: ignored by ")


def test_verify_carriage_return_name(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/c\rr.mjs"]) == 0
    (r / "Demo" / "c\rr.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/c\rr.mjs\n"


def test_verify_outside_git(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert render_edit.main(["verify"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_usage_names_verify(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    assert render_edit.main(["bogus"]) == 2
    assert "verify" in capsys.readouterr().err


def test_verify_nested_repository_sent_despite_exclude_line(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    sub = r / "Demo" / "sub"
    sub.mkdir()
    subprocess.run(["git", "-C", str(sub), "init", "-q"], check=True)
    assert render_edit.main(["start", "Demo/sub/x.mjs"]) == 0
    (sub / "x.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "Demo/sub/x.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/sub/x.mjs\n"


def test_verify_ancestor_lookup_failure_exit_2(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")
    real = render_edit._gitb

    def fake(root, *args, **kw):
        if "--cached" not in args and "ls-files" in args:
            return subprocess.CompletedProcess(args, 128, b"", b"fatal: x")
        return real(root, *args, **kw)

    monkeypatch.setattr(render_edit, "_gitb", fake)
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 2
    assert "git ls-files failed" in capsys.readouterr().err


def test_verify_rejects_bad_arguments(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    repo(tmp_path, monkeypatch)
    for bad in (["verify", "--plan"], ["verify", "--plna", "x"], ["verify", "extra"]):
        assert render_edit.main(bad) == 2
        assert render_edit.USAGE in capsys.readouterr().err
