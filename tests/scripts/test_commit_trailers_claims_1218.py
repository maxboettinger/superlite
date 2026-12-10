"""#1218: the run's attribution trailers are stored once and end `autocommit apply` and the finish archive commit."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

import test_autocommit as ac
from helpers import gitops  # `ac.run` reads ENV there: the fixture patches it there
from test_finish_archive_commit_1175 import quiet, repo  # noqa: F401 (fixtures: clean git env, a finish checkout)
from test_finish_archive_commit_1175 import plan_subject, run as run_finish

sys.path.insert(0, str(ac.SCRIPTS))
import autocommit  # noqa: E402

SESSION, AUTHOR = "Claude-Session: https://x/1", "Co-Authored-By: A <a@b.c>"


@pytest.fixture(autouse=True)
def child_env(monkeypatch):
    hidden = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
    monkeypatch.setattr(gitops, "ENV", {k: v for k, v in gitops.ENV.items() if k not in hidden})


def sl(root, *args):
    return ac.run("autocommit", *args, cwd=root)


def store(root, *lines):
    r = sl(root, "trailers", *(x for line in lines for x in ("--trailer", line)))
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def config_path(root):
    return root / ".superlite" / "autocommit.json"


def config(root):
    return json.loads(config_path(root).read_text(encoding="utf-8"))


def write_config(root, text):
    config_path(root).parent.mkdir(parents=True, exist_ok=True)
    config_path(root).write_text(text, encoding="utf-8")


def message(root, rev):
    """The commit's message, byte for byte."""
    raw = subprocess.run(["git", "cat-file", "commit", rev], cwd=root, env=gitops.ENV, capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout
    return raw.split("\n\n", 1)[1]


def test_store_and_read(tmp_path):
    root = ac.make_repo(tmp_path)
    assert store(root, SESSION, AUTHOR) == f"trailers stored: {SESSION}; {AUTHOR}\n"
    assert config(root) == {"autocommit": False, "trailers": [SESSION, AUTHOR]}
    shown = f"trailers: {SESSION}; {AUTHOR}"
    r = sl(root, "trailers")
    assert (r.returncode, r.stdout) == (0, shown + "\n")
    status = sl(root, "status").stdout.splitlines()
    assert status[0].startswith("autocommit: ") and status[1] == shown


def test_store_replaces_the_list(tmp_path):
    root = ac.make_repo(tmp_path)
    store(root, "A: 1")
    store(root, "B:2")
    assert config(root) == {"autocommit": False, "trailers": ["B: 2"]}


def test_on_off_keep_trailers(tmp_path):
    root = ac.make_repo(tmp_path)
    store(root, "A: 1")
    assert sl(root, "on").returncode == 0
    assert config(root) == {"autocommit": True, "trailers": ["A: 1"]}
    store(root, "A: 1")
    assert config(root) == {"autocommit": True, "trailers": ["A: 1"]}
    assert sl(root, "off").returncode == 0
    assert config(root) == {"autocommit": False, "trailers": ["A: 1"]}


def test_clear(tmp_path):
    root = ac.make_repo(tmp_path)
    store(root, "A: 1")
    r = sl(root, "trailers", "--clear")
    assert (r.returncode, r.stdout) == (0, "trailers cleared\n")
    assert config(root) == {"autocommit": False}
    assert "trailers: none" in sl(root, "status").stdout.splitlines()
    before = config_path(root).read_bytes()
    r = sl(root, "trailers", "--clear", "--trailer", "A: 1")
    assert r.returncode == 2 and r.stderr.startswith("trailers: --clear takes no --trailer\n")
    assert config_path(root).read_bytes() == before


@pytest.mark.parametrize("args, error", [
    (("--trailer", "no colon"), "trailers: --trailer takes one line"),
    (("--trailer", "B: 2", "--trailer", "no colon"), "trailers: --trailer takes one line"),
    (("--trailer",), "trailers: --trailer needs a value"),
    (("--no-squash",), "trailers: unknown option --no-squash"),
    (("--no-squash", "--trailer", "B: 2"), "trailers: unknown option --no-squash"),
    (("--nope",), "trailers: unknown option --nope"),
])
def test_bad_trailer_leaves_file(tmp_path, args, error):
    root = ac.make_repo(tmp_path)
    r = sl(root, "trailers", *args)
    assert r.returncode == 2 and error in r.stderr, r.stderr
    assert "apply:" not in r.stderr and "usage:" in r.stderr
    assert not config_path(root).exists()
    store(root, "A: 1")
    before = config_path(root).read_bytes()
    assert sl(root, "trailers", *args).returncode == 2
    assert config_path(root).read_bytes() == before


def test_usage_names_trailers(tmp_path):
    r = sl(ac.make_repo(tmp_path), "nope")
    assert r.returncode == 2 and "trailers [--trailer" in r.stderr


def test_stored_trailers_drop_nul_item(tmp_path):
    write_config(tmp_path, json.dumps({"trailers": ["A: 1\u0000x", "B: 2"]}))
    assert autocommit.stored_trailers(tmp_path) == ["B: 2"]


def test_with_stored_merges(tmp_path):
    assert autocommit.with_stored(["C: 3"], tmp_path) == ["C: 3"]
    autocommit.set_trailers(["A: 1", "B: 2"], tmp_path)
    assert config(tmp_path) == {"autocommit": False, "trailers": ["A: 1", "B: 2"]}
    assert autocommit.with_stored(["B: 2", "C: 3", "C: 3"], tmp_path) == ["A: 1", "B: 2", "C: 3", "C: 3"]


def test_stored_trailers_corrupt(tmp_path):
    assert autocommit.stored_trailers(tmp_path) == []
    for text in ("{", "[]", "{\"autocommit\": true}", "{\"trailers\": \"A: 1\"}"):
        write_config(tmp_path, text)
        assert autocommit.stored_trailers(tmp_path) == [], text
    write_config(tmp_path, json.dumps({"autocommit": False, "trailers": [SESSION]}))
    assert autocommit.stored_trailers(str(tmp_path)) == [SESSION]
    write_config(tmp_path, json.dumps({"trailers": [" A:1 ", 3, None, "no colon", "B: 2\nC: 3"]}))
    assert autocommit.stored_trailers(tmp_path) == ["A: 1"]


@pytest.mark.parametrize("opening", ["[", "{\"a\":"])
def test_too_deeply_nested_config_reads_as_corrupt(tmp_path, monkeypatch, opening):
    write_config(tmp_path, opening * 100_000)
    assert autocommit.stored_trailers(tmp_path) == []
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SUPERLITE_AUTOCOMMIT", raising=False)
    assert autocommit.is_on() is False


def apply_two_tasks(tmp_path, *args):
    root = ac.make_repo(tmp_path)
    ac.two_tasks(root)
    store(root, "A: 1")
    base = ac.git(root, "rev-parse", "HEAD")
    r = ac.run("autocommit", "apply", *args, cwd=root)
    assert r.returncode == 0, r.stdout + r.stderr
    made = ac.git(root, "rev-list", f"{base}..HEAD").split()
    assert len(made) == 2
    return [message(root, sha) for sha in made]


def test_apply_uses_stored(tmp_path):
    for text in apply_two_tasks(tmp_path):
        assert text.endswith("\n\nA: 1\n"), text


def test_apply_dedups_stored_and_given(tmp_path):
    for text in apply_two_tasks(tmp_path, "--trailer", "A: 1", "--trailer", "B: 2"):
        assert text.split("\n")[1:] == ["", "A: 1", "B: 2", ""], text


def test_finish_archive_commit_uses_stored(repo, capsys):  # noqa: F811
    autocommit.set_trailers(["A: 1"], repo)
    code, out = run_finish(repo, capsys, "--trailer", "A: 1")
    assert code == 0, out
    assert message(repo, "HEAD") == plan_subject() + "\n\nA: 1\n"


def test_finish_in_app_folder_uses_checkout_trailers(repo, capsys):  # noqa: F811
    """A monorepo app's run folder: `autocommit trailers --plan` stores at the checkout's top, finish reads there."""
    app = repo / "app"
    (app / ".superlite").mkdir(parents=True)
    (app / "docs" / "plans").mkdir(parents=True)  # the app folder is the archive root (#1560)
    for name in ("progress.md", "plan.md"):
        (repo / ".superlite" / name).rename(app / ".superlite" / name)
    r = sl(repo, "trailers", "--plan", str(app / ".superlite" / "plan.md"), "--trailer", "A: 1")
    assert r.returncode == 0, r.stdout + r.stderr
    code, out = run_finish(app, capsys)
    assert code == 0, out
    assert message(repo, "HEAD") == plan_subject() + "\n\nA: 1\n"
