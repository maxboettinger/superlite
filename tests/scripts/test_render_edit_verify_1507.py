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
    assert render_edit.main(["start", "Demo/driver.mjs", "--plan", str(r / "plan.md")]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify", "--plan", str(r / "plan.md")]) == 1
    assert capsys.readouterr().out.startswith("not sent Demo/driver.mjs: ignored by ")


def test_verify_outside_git(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert render_edit.main(["verify"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_usage_names_verify(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    assert render_edit.main(["bogus"]) == 2
    assert "verify" in capsys.readouterr().err
