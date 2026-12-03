import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SD))
import build_prime  # noqa: E402
import corrections  # noqa: E402

HEADER = corrections.HEADER
FILE = corrections.FILE


def genv():
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(root, *a):
    p = subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, env=genv())
    assert p.returncode == 0, p.stderr
    return p.stdout


def put(d, *lines):
    p = Path(d) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(HEADER + "".join("- " + ln + "\n" for ln in lines), encoding="utf-8")


def repo(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q", "-b", "main")
    git(main, "config", "user.email", "t@example.com")
    git(main, "config", "user.name", "T")
    git(main, "config", "commit.gpgsign", "false")
    (main / "f.txt").write_text("x\n")
    git(main, "add", "f.txt")
    git(main, "commit", "-q", "-m", "init")
    wt = tmp_path / "wt"
    git(main, "worktree", "add", "-q", "-b", "feat", str(wt))
    return main, wt


def test_main_checkout_of_a_linked_worktree(tmp_path):
    main, wt = repo(tmp_path)
    assert corrections.main_checkout(wt).resolve() == main.resolve()
    assert corrections.main_checkout(main) is None


def test_relative_gitdir(tmp_path):
    main, _ = repo(tmp_path)
    wt2 = tmp_path / "wt2"
    wt2.mkdir()
    (wt2 / ".git").write_bytes(b"gitdir: ../main/.git/worktrees/wt2\r\n")
    assert corrections.main_checkout(wt2).resolve() == main.resolve()


def test_not_a_worktree_gives_none(tmp_path):
    main, _ = repo(tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert corrections.main_checkout(plain) is None
    for i, body in enumerate([f"gitdir: {main}/.git/modules/sub", f"gitdir: {main}/.git/worktrees/a/b",
                              "nonsense", f"gitdir: {tmp_path}/nomain/.git/worktrees/x"]):
        d = tmp_path / f"d{i}"
        d.mkdir()
        (d / ".git").write_text(body + "\n")
        assert corrections.main_checkout(d) is None


def test_section_adds_the_main_checkouts_uncommitted_line(tmp_path):
    main, wt = repo(tmp_path)
    put(main, "Use uv", "German UI")
    put(wt, "Use uv")
    assert corrections.section(wt) == "## Corrections (binding, from the user)\n\n- Use uv\n- German UI"


def test_section_from_main_only(tmp_path):
    main, wt = repo(tmp_path)
    put(main, "Use uv")
    assert corrections.section(wt).endswith("- Use uv")


def test_duplicates_by_key_are_dropped(tmp_path):
    main, wt = repo(tmp_path)
    put(wt, "Use uv")
    put(main, "use  UV", "Ship daily", "Ship daily")
    assert corrections.section(wt).split("\n")[2:] == ["- Use uv", "- Ship daily"]


def test_oversize_main_file_adds_nothing(tmp_path):
    main, wt = repo(tmp_path)
    put(main, *[f"line {i} " + "x" * 80 for i in range(30)])
    assert (main / FILE).stat().st_size > 2048
    assert corrections.section(wt) is None
    put(wt, "Own")
    assert corrections.section(wt).endswith("\n\n- Own")


def test_main_checkout_itself_unchanged(tmp_path):
    main, wt = repo(tmp_path)
    put(main, "M")
    put(wt, "W")
    assert corrections.section(main).endswith("\n\n- M")


def test_lines_list_add_rm_stay_on_the_own_file(tmp_path, capsys):
    main, wt = repo(tmp_path)
    put(main, "A")
    put(wt, "B")
    before = (main / FILE).read_bytes()
    assert corrections.lines(wt) == ["B"]
    assert corrections.main(["list", "--root", str(wt)]) == 0
    assert capsys.readouterr().out.strip() == "1. B"
    corrections.add(wt, "C", commit=False)
    assert corrections.lines(wt) == ["B", "C"]
    assert (main / FILE).read_bytes() == before


def test_prime_and_brief_see_the_main_line(tmp_path):
    main, wt = repo(tmp_path)
    put(main, "A")
    assert "- A" in build_prime.corrections_section(wt)
