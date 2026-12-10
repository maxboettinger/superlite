"""commit_task import check: another task's planned NotImplementedError stub is a note, not a block (#1174)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_pix_v2 import commit, repo_with, task  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import git, write  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import commit_task  # noqa: E402

ROOT = HERE.parent.parent
MSG = "NotImplementedError: T5: register_read is not implemented"
NOTE = f"{MSG} (import reaches T5's stub, not blocking)"
WARN = f"import warning pkg/errors.py:2 {NOTE}"


def stub_tree(tmp_path, message):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/reader.py", f"def register_read():\n    raise NotImplementedError({message})\n")
    write(tmp_path, "pkg/errors.py", "from pkg.reader import register_read\n_ = register_read()\n")


def run_check(tmp_path, message, stubs):
    stub_tree(tmp_path, message)
    notes = []
    errs = commit_task.import_errors(["pkg/errors.py"], [], root=tmp_path, notes=notes, stubs=stubs)
    return errs, notes


def test_other_task_stub_is_a_note(tmp_path):
    errs, notes = run_check(tmp_path, '"T5: register_read is not implemented"', {"T5"})
    assert errs == []
    assert notes == [("stub", "pkg/errors.py", 2, NOTE)]


def test_bare_id_stub_is_a_note(tmp_path):
    errs, notes = run_check(tmp_path, '"T5"', {"T5"})
    assert errs == []
    assert notes == [("stub", "pkg/errors.py", 2, "NotImplementedError: T5 (import reaches T5's stub, not blocking)")]


def test_id_not_in_stubs_blocks(tmp_path):
    errs, notes = run_check(tmp_path, '"T5: register_read is not implemented"', {"T6"})
    assert errs == [("pkg/errors.py", 2, MSG)]
    assert notes == []


def test_no_id_blocks(tmp_path):
    for arg, text in (('"not yet"', "NotImplementedError: not yet"), ("", "NotImplementedError: ")):
        errs, notes = run_check(tmp_path, arg, {"T5"})
        assert errs == [("pkg/errors.py", 2, text)]
        assert notes == []


def test_id_prefix_must_be_whole(tmp_path):
    for arg, text in (('"T55: x"', "NotImplementedError: T55: x"), ('"T5b"', "NotImplementedError: T5b")):
        errs, notes = run_check(tmp_path, arg, {"T5"})
        assert errs == [("pkg/errors.py", 2, text)]
        assert notes == []


def test_without_stubs_unchanged(tmp_path):
    errs, notes = run_check(tmp_path, '"T5: register_read is not implemented"', None)
    assert errs == [("pkg/errors.py", 2, MSG)]
    assert notes == []


def stub_repo(tmp_path, t1_owns, t5_owns):
    repo = repo_with(tmp_path, task(1, t1_owns), task(5, t5_owns))
    write(repo, "pkg/__init__.py", "")
    write(repo, "pkg/reader.py", 'def register_read():\n    raise NotImplementedError("T5: register_read is not implemented")\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def test_commit_other_pending_stub_commits(tmp_path):
    repo = stub_repo(tmp_path, ["pkg/errors.py"], ["pkg/reader.py"])
    write(repo, "pkg/errors.py", "from pkg.reader import register_read\n_ = register_read()\n")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(r.stdout.strip()) == 40  # the commit sha
    assert r.stderr.count(WARN) == 1, r.stderr


def test_commit_committed_stub_blocks(tmp_path):
    repo = stub_repo(tmp_path, ["pkg/errors.py"], ["pkg/reader.py"])
    write(repo, "pkg/errors.py", "from pkg.reader import register_read\n_ = register_read()\n")
    led = repo / ".superlite" / "progress.md"
    led.parent.mkdir(exist_ok=True)
    led.write_text("# Progress ledger\n\n- commit T5 abcdef1234 t5\n", encoding="utf-8")
    r = commit(repo, "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"import pkg/errors.py:2 {MSG}" in r.stdout
    assert "T1 FAILED" in r.stdout + r.stderr
    assert "stub, not blocking" not in r.stderr


def test_commit_own_stub_blocks(tmp_path):
    repo = stub_repo(tmp_path, ["pkg/errors.py"], ["pkg/reader.py", "pkg/user.py"])
    write(repo, "pkg/user.py", "from pkg.reader import register_read\n_ = register_read()\n")
    r = commit(repo, "T5")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T5 FAILED" in r.stdout + r.stderr
    assert "stub, not blocking" not in r.stderr


def test_docs_tools_names_stub_note():
    rows = [ln for ln in (ROOT / "docs/tools.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith("| `commit_task` import check (#1068)")]
    assert len(rows) == 1 and "(import reaches Tn's stub, not blocking)" in rows[0]
