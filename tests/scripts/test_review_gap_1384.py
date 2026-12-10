# tests/scripts/test_review_gap_1384.py
import json, os, subprocess
import pytest
from helpers.fleet import io, fleet_io_world as world  # noqa: F401  (world is a fixture; test_fleet_io puts SCRIPTS on sys.path)
import finish
import review_gap

def git(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                          check=True, capture_output=True, text=True, env=env).stdout.strip()

def commit(root, msg="c"):
    git(root, "commit", "--allow-empty", "-m", msg)
    return git(root, "rev-parse", "HEAD")

def init(root):
    root.mkdir(exist_ok=True); git(root, "init", "-q")
    return commit(root)

@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"; head = init(root); sd = tmp_path / "sd"; sd.mkdir()
    return root, sd, head

def test_record_writes_head(repo):
    root, sd, head = repo
    assert review_gap.record(sd, root, "FR1") == head
    d = json.loads((sd / "final-review.json").read_text())
    assert (d["head"], d["root"], d["label"]) == (head, str(root), "FR1") and isinstance(d["t"], int)

def test_line_counts_commits_after(repo):
    root, sd, head = repo
    review_gap.record(sd, root); commit(root); commit(root)
    assert review_gap.line(sd) == f"2 commits after the last final review ({head[:7]})"

def test_line_singular(repo):
    root, sd, head = repo
    review_gap.record(sd, root); commit(root)
    assert review_gap.line(sd) == f"1 commit after the last final review ({head[:7]})"

def test_line_none_without_record(repo):
    _, sd, _ = repo
    assert review_gap.gap(sd) is None and review_gap.line(sd) is None
    (sd / "final-review.json").write_text("not json")
    assert review_gap.line(sd) is None

def test_line_none_at_zero(repo):
    root, sd, _ = repo
    review_gap.record(sd, root)
    assert review_gap.line(sd) is None

def test_line_not_ancestor(repo):
    root, sd, _ = repo
    head = commit(root, "reviewed"); review_gap.record(sd, root)
    git(root, "reset", "-q", "--hard", "HEAD~1"); commit(root, "other")
    assert review_gap.line(sd) == f"the last final review ({head[:7]}) is not in HEAD's history"

def test_record_outside_git_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert review_gap.record(tmp_path, tmp_path) is None
    assert not (tmp_path / "final-review.json").exists()

def test_gap_root_gone_is_none(repo):
    root, sd, _ = repo
    review_gap.record(sd, root); root.rename(root.parent / "moved")
    assert review_gap.gap(sd) is None and review_gap.line(sd) is None

def send(world, role, cwd=None):
    p = world.sd / "fleet.json"; data = json.loads(p.read_text())
    data["workers"]["W2"].update(role=role, **({"launch": {"cwd": str(cwd)}} if cwd else {})); p.write_text(json.dumps(data))
    b = world.sd / "briefs" / "review-packet.md"; b.parent.mkdir(exist_ok=True); b.write_text("x\n")
    return io.send_brief(world.sd, "W2", str(b), "FR1")

def test_send_brief_final_reviewer_records_head(world):
    head = init(world.proj)
    send(world, "final-reviewer")
    d = json.loads((world.sd / "final-review.json").read_text())
    assert (d["head"], d["root"], d["label"]) == (head, str(world.sd.resolve().parent), "FR1")

def test_send_brief_records_in_the_launch_cwd(world, tmp_path):
    head = init(world.proj); init(tmp_path / "tree")
    send(world, "final-reviewer", tmp_path / "tree")
    d = json.loads((world.sd / "final-review.json").read_text())
    assert (d["head"], d["root"]) == (head, str(world.sd.resolve().parent))
    commit(world.proj)
    assert review_gap.line(world.sd) == f"1 commit after the last final review ({head[:7]})"

def test_send_brief_remote_launch_cwd_records_the_local_head(world, tmp_path):
    head = init(world.proj)
    send(world, "final-reviewer", tmp_path / "no-such-machine-tree")
    d = json.loads((world.sd / "final-review.json").read_text())
    assert (d["head"], d["root"]) == (head, str(world.sd.resolve().parent))

def test_send_brief_record_error_keeps_the_send(world, monkeypatch):
    def boom(*a): raise OSError("disk full")
    monkeypatch.setattr(review_gap, "record", boom)
    assert send(world, "final-reviewer") == "FR1"

def test_send_brief_implementer_records_nothing(world):
    init(world.proj)
    send(world, "implementer")
    assert not (world.sd / "final-review.json").exists()

def test_finish_review_lines(repo):
    root, sd, head = repo
    assert finish.review_lines(sd) == []
    review_gap.record(sd, root); commit(root); commit(root)
    assert finish.review_lines(sd) == [f"2 commits after the last final review ({head[:7]})"]
