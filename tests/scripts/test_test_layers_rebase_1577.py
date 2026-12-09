"""#1577: a file whose content equals the default branch's does not stale a layer."""
import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from test_test_layers import SCRIPT, cli, git, repo, stale_names, stamp_all, store_file, tl  # noqa: F401

BASE = {"scripts/x.py": "x\n", "scripts/own.py": "o\n"}
OVERRIDE = {"unit": "unit=true", "headless": "headless=true", "tui": "tui=true", "evals": "evals=true"}


@pytest.fixture(autouse=True)
def no_fleet(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)


def put(root, files):
    for path, data in files.items():
        p = Path(root) / path
        if data is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())


def commit(root, files, msg):
    put(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", msg)


def head(root):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def set_origin(root, commit_sha, name="main", symbolic=True):
    git(root, "update-ref", f"refs/remotes/origin/{name}", commit_sha)
    if symbolic:
        git(root, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{name}")


def move_main(root, base, files):
    """Commit the main-side change in a scratch worktree off base and point origin/main at it."""
    wt = Path(root).parent / "scratch-wt"
    git(root, "worktree", "add", "-q", "-b", "scratch", str(wt), base)
    commit(wt, files, "main")
    sha = head(wt)
    git(root, "worktree", "remove", "--force", str(wt))
    git(root, "branch", "-D", "scratch")
    set_origin(root, sha)


def green(root, *layers):
    stamp_all(root)
    for layer in layers or ("unit",):
        assert cli(root, "run", layer, "--command-override", OVERRIDE[layer]).returncode == 0


def scene(root, main_files, base_files=None, rebase=True, layers=None):
    """base commit, one own commit, green runs, main moves, one real rebase."""
    commit(root, {**BASE, **(base_files or {})}, "base")
    base = head(root)
    commit(root, {"scripts/own.py": "own\n"}, "own")
    green(root, *(layers or ("unit",)))
    move_main(root, base, main_files)
    if rebase:
        git(root, "rebase", "-q", "origin/main")
    return base


def line(root, layer):
    return next(ln for ln in cli(root, "status").stdout.splitlines() if ln.startswith(layer + " "))


def test_default_ref_prefers_origin_head(repo, tmp_path):
    sha = head(repo)
    set_origin(repo, sha)
    assert tl.default_ref(repo) == "origin/main"
    git(repo, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    assert tl.default_ref(repo) == "origin/main"
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    set_origin(repo, sha, "master", symbolic=False)
    assert tl.default_ref(repo) == "origin/master"
    git(repo, "update-ref", "-d", "refs/remotes/origin/master")
    assert tl.default_ref(repo) is None
    plain = tmp_path / "plain"
    plain.mkdir()
    assert tl.default_ref(plain) is None


def test_dangling_origin_head(repo):
    commit(repo, BASE, "base")
    green(repo)
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/gone")
    assert tl.default_ref(repo) is None
    put(repo, {"scripts/x.py": "changed\n"})
    assert stale_names(repo) == ["unit"]


def test_rebase_onto_newer_main_stays_green(repo):
    scene(repo, {"scripts/x.py": "main\n", "tests/scripts/test_new.py": "def test_a(): pass\n"})
    r = cli(repo, "check")
    assert (r.returncode, r.stdout) == (0, "")
    ln = line(repo, "unit")
    assert ln.startswith("unit green ") and ln.endswith("(2 files as on origin/main)")


def test_branch_edit_after_rebase_is_named_alone(repo):
    scene(repo, {"scripts/x.py": "main\n", "tests/scripts/test_new.py": "def test_a(): pass\n"})
    put(repo, {"scripts/own.py": "edited\n"})
    r = cli(repo, "check")
    assert r.returncode == 2
    assert r.stdout.splitlines() == ["unit stale: scripts/own.py"]


def test_hook_sees_sixth_rest_file(repo, tmp_path):
    scene(repo, {"scripts/x.py": "main\n"}, base_files={f"scripts/r{i}.py": "r\n" for i in range(1, 7)})
    names = [f"scripts/r{i}.py" for i in range(1, 7)]
    put(repo, {n: "edit\n" for n in names})
    old = time.time() - 7200
    for n in names[:5]:
        os.utime(repo / n, (old, old))
    transcript = tmp_path / "t.jsonl"
    start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    transcript.write_text(json.dumps({"timestamp": start}) + "\n")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"transcript_path": str(transcript)}))
    assert json.loads(r.stdout)["decision"] == "block" and "unit" in json.loads(r.stdout)["reason"]
    assert sorted(tl.stale_changes(repo, store_file(repo))["unit"]) == sorted(names)


def test_main_deleted_file_is_equal(repo):
    scene(repo, {"scripts/x.py": None})
    assert cli(repo, "check").returncode == 0
    assert line(repo, "unit").endswith("(1 files as on origin/main)")


def test_branch_reverts_to_main_content(repo):
    scene(repo, {"scripts/x.py": "main\n"}, rebase=False)
    main_bytes = subprocess.run(["git", "show", "origin/main:scripts/x.py"], cwd=repo, capture_output=True, check=True).stdout
    put(repo, {"scripts/x.py": main_bytes})
    assert stale_names(repo) == []


def test_file_differs_from_main_stays_stale(repo):
    commit(repo, BASE, "base")
    set_origin(repo, head(repo))
    green(repo)
    put(repo, {"scripts/x.py": "edited\n"})
    r = cli(repo, "check")
    assert r.returncode == 2 and r.stdout.splitlines() == ["unit stale: scripts/x.py"]


def test_newline_path_deleted_on_branch_stays_stale(repo):
    commit(repo, {**BASE, "scripts/n\nl.py": "n\n"}, "base")
    set_origin(repo, head(repo))
    green(repo)
    put(repo, {"scripts/n\nl.py": None})
    r = cli(repo, "check")
    assert r.returncode == 2 and r.stdout.startswith("unit stale: ")


def test_manifest_version_bump_after_rebase_green(repo):
    plugin = '{"name":"p","version":"%s"}\n'
    scene(repo, {".claude-plugin/plugin.json": plugin % "1.0.1", "hooks/h": "main\n"},
          base_files={".claude-plugin/plugin.json": plugin % "1.0.0"}, layers=("unit", "headless"))
    put(repo, {".claude-plugin/plugin.json": plugin % "1.0.2"})
    assert "headless" not in stale_names(repo)


def test_tui_keyword_file_equal_to_main(repo):
    scene(repo, {"skills/k.md": "intro\nagent_summary one\nagent_summary 2\n"},
          base_files={"skills/k.md": "intro\nagent_summary one\nagent_summary two\n"}, layers=("unit", "tui"))
    assert "tui" not in stale_names(repo)


def test_tui_last_keyword_removed_on_main(repo):
    scene(repo, {"skills/k.md": "intro\n"}, base_files={"skills/k.md": "intro\nagent_summary one\n"}, layers=("unit", "tui"))
    assert "tui" not in stale_names(repo)


def test_tui_last_keyword_removed_on_branch_only(repo):
    commit(repo, {**BASE, "skills/k.md": "intro\nagent_summary one\n"}, "base")
    set_origin(repo, head(repo))
    green(repo, "unit", "tui")
    put(repo, {"skills/k.md": "intro\n"})
    assert "tui" in stale_names(repo)


def test_stamped_baseline_stays_stamped(repo):
    commit(repo, {**BASE, "evals/c/case.yaml": "a\n"}, "base")
    base = head(repo)
    for layer in ("unit", "headless", "tui"):
        assert cli(repo, "stamp", layer, "--ruling", "r").returncode == 0
    assert cli(repo, "stamp", "evals", "--ruling", "r", "--red", "case-a").returncode == 0
    commit(repo, {"scripts/own.py": "own\n"}, "own")
    move_main(repo, base, {"evals/c/case.yaml": "b\n"})
    git(repo, "rebase", "-q", "origin/main")
    ln = line(repo, "evals")
    assert ln.startswith("evals stamped ") and "red: case-a" in ln and "(1 files as on origin/main)" in ln
    assert "evals" not in stale_names(repo)


def test_no_origin_keeps_old_rule(repo):
    commit(repo, BASE, "base")
    green(repo)
    put(repo, {"scripts/x.py": "edited\n"})
    r = cli(repo, "check")
    assert r.returncode == 2 and r.stdout.splitlines() == ["unit stale: scripts/x.py"]


def test_untracked_equal_to_main(repo):
    commit(repo, BASE, "base")
    base = head(repo)
    put(repo, {"scripts/u.py": "u\n"})
    green(repo)
    move_main(repo, base, {"scripts/u.py": "u\n"})
    assert stale_names(repo) == []


def test_path_with_space_and_unicode(repo):
    scene(repo, {"scripts/a b.py": "main\n", "scripts/ü.py": "main\n"},
          base_files={"scripts/a b.py": "a\n", "scripts/ü.py": "u\n"})
    assert cli(repo, "check").returncode == 0
    assert line(repo, "unit").endswith("(2 files as on origin/main)")


def test_hook_silent_after_rebase(repo):
    scene(repo, {"scripts/x.py": "main\n"})
    r = cli(repo, "check", "--hook", stdin=json.dumps({"transcript_path": ""}))
    assert (r.returncode, r.stdout) == (0, "")


def test_store_unchanged_by_check(repo):
    scene(repo, {"scripts/x.py": "main\n"})
    before = store_file(repo).read_bytes()
    cli(repo, "check")
    cli(repo, "status")
    assert store_file(repo).read_bytes() == before


def test_wait_detail_stays_on_one_line():
    assert tl.still_running("tests: no result yet after 540 s (pid 4242 still\nrunning); run again: x") is None


def test_docs_name_the_rules():
    text = (SCRIPT.parents[1] / "docs" / "testing.md").read_text(encoding="utf-8")
    for phrase in ("origin/HEAD", "as on", "20000", "past its predicted"):
        assert phrase in text, phrase
