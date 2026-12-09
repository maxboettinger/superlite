"""#1588: a commit after the full run that changed only plan, spec or not_code paths asks for no rerun."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from test_run_scripts import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402

LEDGER = "- tests full passed=5 failed=0 skipped=0 seconds=9.0\n"
QUIET = "- committed after this full run, no test input changed: DC1 (plan, spec or not_code paths only; no rerun needed)"
WARN = "- committed after this full run: T4 (it does not cover them; rerun sl run_tests --full)"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(cwd), *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def repo(tmp_path):
    r = tmp_path.resolve() / "r"
    (r / "docs" / "plans").mkdir(parents=True)
    git(r, "init", "-q", "-b", "main")
    (r / "docs" / "plans" / "p.md").write_text("**Spec:** `docs/specs/s.md` (approved)\n\n## Tasks\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return r


def commit(r, *names):
    for n in names:
        p = r / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(p.read_text(encoding="utf-8") + "x\n" if p.exists() else "x\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "c")
    return git(r, "rev-parse", "HEAD")


def split(tmp_path, r, *ids_shas):
    ledger = tmp_path / "progress.md"
    ledger.write_text(LEDGER + "".join(f"- commit {i} {s}\n" for i, s in ids_shas), encoding="utf-8")
    return ledger, finish.after_split(ledger, r, r / "docs" / "plans" / "p.md")


def summary(tmp_path, r, *ids_shas):
    sd = r / ".superlite"
    sd.mkdir(exist_ok=True)
    ledger = sd / "progress.md"
    ledger.write_text(LEDGER + "".join(f"- commit {i} {s}\n" for i, s in ids_shas), encoding="utf-8")
    return finish.summary(ledger, tmp_path / "none.jsonl", tmp_path / "lint.jsonl", str(r / "docs" / "plans" / "p.md"),
                          sl_dir=sd)


def test_docs_only_commit_needs_no_rerun(tmp_path):
    r = repo(tmp_path)
    sha = commit(r, "docs/plans/p.md")
    assert split(tmp_path, r, ("DC1", sha))[1] == ([], ["DC1"])
    out = summary(tmp_path, r, ("DC1", sha))
    assert QUIET in out and "rerun sl run_tests --full)" not in out


def test_spec_and_beside_files_are_quiet(tmp_path):
    r = repo(tmp_path)
    sha = commit(r, "docs/specs/s.md", "docs/plans/p.build-report.md")
    assert split(tmp_path, r, ("DC1", sha))[1] == ([], ["DC1"])


def test_not_code_glob_is_quiet(tmp_path):
    r = repo(tmp_path)
    (r / ".superlite").mkdir()
    (r / ".superlite" / "test-cmd.json").write_text('{"test": "true", "not_code": ["docs/**"]}', encoding="utf-8")
    commit(r, "README.md")  # the config is committed before the run's full test
    sha = commit(r, "docs/x.md")
    assert split(tmp_path, r, ("DC1", sha))[1] == ([], ["DC1"])


def test_code_commit_keeps_warning(tmp_path):
    r = repo(tmp_path)
    sha = commit(r, "src/a.py")
    assert split(tmp_path, r, ("T4", sha))[1] == (["T4"], [])
    assert WARN in summary(tmp_path, r, ("T4", sha))


def test_unlisted_sha_keeps_warning(tmp_path):
    r = repo(tmp_path)
    assert split(tmp_path, r, ("DC1", "abc1234"))[1] == (["DC1"], [])


def test_mixed_ids_print_both_lines(tmp_path):
    r = repo(tmp_path)
    code = commit(r, "src/a.py")
    quiet = commit(r, "docs/plans/p.md")
    out = summary(tmp_path, r, ("T4", code), ("DC1", quiet))
    assert WARN in out and QUIET in out
    assert out.index(WARN) < out.index(QUIET)


def test_same_stem_test_file_keeps_warning(tmp_path):
    r = tmp_path.resolve() / "r"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "p.md").write_text("# plan\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    ledger = tmp_path / "progress.md"

    def after(*names):
        sha = commit(r, *names)
        ledger.write_text(LEDGER + f"- commit DC1 {sha}\n", encoding="utf-8")
        return finish.after_split(ledger, r, r / "p.md")

    assert after("p.test.js") == (["DC1"], [])
    assert after("p.build-report.md", "p.build-report.json", "p.progress.md", "p.followup.progress.md",
                 "p.followup-2.progress.md") == ([], ["DC1"])
    assert after("p.followup-x.progress.md") == (["DC1"], [])


def test_plan_only_commit_in_app_subfolder_is_quiet(tmp_path):
    top = tmp_path.resolve() / "mono"
    r = top / "app"
    (r / "docs" / "plans").mkdir(parents=True)
    git(top, "init", "-q", "-b", "main")
    (r / "docs" / "plans" / "p.md").write_text("# plan\n", encoding="utf-8")
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "init")
    sha = commit(top, "app/docs/plans/p.md")
    ledger = tmp_path / "progress.md"
    ledger.write_text(LEDGER + f"- commit DC1 {sha}\n", encoding="utf-8")
    assert finish.after_split(ledger, r, r / "docs" / "plans" / "p.md") == ([], ["DC1"])
