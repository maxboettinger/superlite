"""pt_review packet --full-diff: the run's whole diff, unclipped, in review-full.diff next to the packet (phase 2d)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SCRIPTS))
import pt_review  # noqa: E402
from test_packet_fast_forward import ff_shared  # noqa: E402, F401

SPEC = "# Spec: double\n\n## Review Focus\n\n- a: numeric\n"
ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", env=ENV)
    assert r.returncode == 0, r.stderr
    return r.stdout


def make(tmp_path: Path, text: str) -> tuple[Path, str]:
    """A repo with spec.md (ignored) and a.py committed as `text`; returns (repo, base sha)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "T")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text("spec.md\n", encoding="utf-8")
    (repo / "spec.md").write_text(SPEC, encoding="utf-8")
    (repo / "a.py").write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return repo, git(repo, "rev-parse", "HEAD").strip()


def packet(repo: Path, base: str, out: Path, *extra: str) -> None:
    r = subprocess.run([sys.executable, str(SCRIPTS / "pt_review.py"), "packet", "--root", str(repo), "--out", str(out),
                        "--wait-timeout", "0", "--inline", "--spec", str(repo / "spec.md"), "--base", base, *extra],
                       capture_output=True, text=True, timeout=120, env=ENV)
    assert r.returncode == 0, r.stdout + r.stderr


def file_hunk(full: str, f: str) -> str:
    """The `diff --git a/f b/f` block of a full diff, up to the next file's block."""
    start = full.index(f"diff --git a/{f} b/{f}")
    nxt = full.find("\ndiff --git ", start + 1)
    return full[start: nxt + 1 if nxt != -1 else len(full)]


def test_full_diff_only_when_asked(tmp_path):
    repo, base = make(tmp_path, "X = 1\n")
    (repo / "a.py").write_text("X = 2\n", encoding="utf-8")
    out = tmp_path / "pk" / "packet.md"
    packet(repo, base, out)
    assert out.exists()
    assert not (out.parent / "review-full.diff").exists()
    packet(repo, base, out, "--full-diff")
    full = (out.parent / "review-full.diff").read_text(encoding="utf-8")
    assert "diff --git a/a.py b/a.py" in full and "-X = 1\n+X = 2\n" in full


def test_full_diff_keeps_long_deleted_line(tmp_path):
    long = "x" * 1000
    repo, base = make(tmp_path, long + "\n")
    (repo / "a.py").write_text("short\n", encoding="utf-8")
    out = tmp_path / "pk" / "packet.md"
    packet(repo, base, out, "--full-diff")
    assert "-" + long + "\n" not in out.read_text(encoding="utf-8")
    assert "-" + long + "\n" in (out.parent / "review-full.diff").read_text(encoding="utf-8")


def test_full_diff_moved_file_after_fast_forward(ff_shared):  # noqa: F811
    repo, _ = ff_shared
    rr = pt_review.run_ranges(repo, "HEAD")
    assert rr is not None and rr.of("src/b.py") != rr.rng  # src/b.py is the moved file
    full = pt_review.full_diff(repo, "HEAD")
    want = git(repo, "diff", "-U3", *rr.of("src/b.py"), "--", "src/b.py")
    assert file_hunk(full, "src/b.py") == want
    assert "+MERGED = 1" not in full


def test_full_diff_lists_201st_untracked_file(tmp_path):
    repo, base = make(tmp_path, "X = 1\n")
    names = [f"new/f{i:03}.py" for i in range(201)]
    for n in names:
        p = repo / n
        p.parent.mkdir(exist_ok=True)
        p.write_text(f"N = '{n}'\n", encoding="utf-8")
    out = repo / "out" / "packet.md"
    packet(repo, base, out, "--full-diff")
    full = (out.parent / "review-full.diff").read_text(encoding="utf-8")
    assert all(f"diff --git a/{n} b/{n}" in full for n in names)
    assert "spec.md" not in full
    assert "out/packet.md" not in full


def test_full_diff_keeps_both_sides_of_committed_rename(tmp_path):
    """F-T6-1: a committed rename shows the source's deletion and the destination's addition, not only the latter."""
    repo, base = make(tmp_path, "X = 1\nY = 2\nZ = 3\n")
    git(repo, "mv", "a.py", "b.py")
    git(repo, "commit", "-qm", "rename")
    full = pt_review.full_diff(repo, base)
    gone = file_hunk(full, "a.py")
    assert "deleted file mode" in gone and "-X = 1\n" in gone
    born = file_hunk(full, "b.py")
    assert "new file mode" in born and "+X = 1\n" in born
