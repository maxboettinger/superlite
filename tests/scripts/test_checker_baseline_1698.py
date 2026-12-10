"""#1698: a checker command check starts on a tree whose only changes are checkpointed task files."""
import os
import shlex
import subprocess
import sys
from pathlib import Path

from test_autocommit import checkpoint, git, make_repo, run, write

ROOT = Path(__file__).resolve().parents[2]
TASK_A = "def parse(t):\n    return t.split()\n"
REC = ("import os, pathlib\n"
       "pathlib.Path('generated').mkdir(exist_ok=True)\n"
       "pathlib.Path('generated/started').write_text('1')\n"
       "pathlib.Path('generated/load.json').write_text('{}')\n"
       "pathlib.Path('src/a.py').write_text('a = 2\\n')\n"
       "os.remove('bin/run.sh')\n")


def baseline(repo):
    r = run("autocommit", "baseline", "--plan", "plan.md", cwd=repo)
    return r.returncode, r.stdout.splitlines()


def put_back(repo, lines):  # the forms agents/checker.md Command checks names, one command per line, in order
    q = shlex.quote
    for line in lines:
        word, _, rest = line.partition(" ")
        if word == "restore":
            rev, _, path = rest.partition(":")
            subprocess.run(["bash", "-c", f"mkdir -p {q(str((repo / path).parent))}"], check=True)
            subprocess.run(["bash", "-c", f"git -C {q(str(repo))} cat-file --filters {q(rev + ':' + path)} > {q(str(repo / path))}"], check=True)
        elif word == "chmod":
            flag, _, path = rest.partition(" ")
            subprocess.run(["chmod", flag, str(repo / path)], check=True)
        else:
            assert word == "delete", line
            subprocess.run(["rm", str(repo / rest)], check=True)


def test_command_check_starts_on_checkpointed_tree(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "a = 0\n")
    write(repo, "bin/run.sh", "#!/bin/sh\necho hi\n")
    (repo / "bin" / "run.sh").chmod(0o755)
    write(repo, "rec.py", REC)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "files")
    write(repo, "src/a.py", TASK_A)
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    assert checkpoint(repo, "T1").returncode == 0
    assert git(repo, "status", "--porcelain") != ""
    rc, out = baseline(repo)
    assert rc == 0, out
    head_line = out[0]
    ran = subprocess.run([sys.executable, "rec.py"], cwd=repo)
    assert ran.returncode == 0 and (repo / "generated" / "started").exists()
    rc, out = baseline(repo)
    assert rc == 1 and out[0] == head_line
    assert [x.split(" ")[0] for x in out[1:]] == ["restore", "chmod", "delete", "delete", "restore"]
    put_back(repo, out[1:])
    assert baseline(repo) == (0, [head_line])
    assert (repo / "src" / "a.py").read_text() == TASK_A
    assert os.access(repo / "bin" / "run.sh", os.X_OK)
    assert not (repo / "generated" / "load.json").exists()


def test_checker_md_names_the_baseline():
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Command checks", 1)[1].split("\n## ", 1)[0]
    for part in ("`<abs sl> autocommit baseline --plan PLAN`", "checkpoint", "NOT REACHABLE", "`restore <rev>:<path>`",
                 "`git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>`", "`chmod -x <ROOT>/<path>`",
                 "`delete <path>`", "`rm <ROOT>/<path>`", "`staged <path>`", "`symlink <path>`", "`blocked <path>`", "exit 2",
                 "`Not put back: <path>`"):
        assert part in sec, part
    assert "status --porcelain` must print nothing" not in sec
    fleet = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    line = next(x for x in fleet.splitlines() if x.startswith("- Checker command check (#1157): "))
    assert "autocommit baseline --plan $PLAN` exits 0" in line and "no busy implementer, fixer or reviewer" in line


def test_checker_build_uses_baseline_1869():
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Build", 1)[1].split("\n## ", 1)[0]
    assert "Run `<abs sl> autocommit baseline --plan PLAN` before the first build and after each build" in sec
    assert "Build changed: unknown (<why>)" in sec
    assert "Build changed: <path>" in sec
    assert "status --porcelain" not in sec


def test_baseline_sees_build_rewrite_of_checkpointed_file_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    rc1, out1 = baseline(repo)
    porcelain1 = git(repo, "status", "--porcelain")
    write(repo, "src/a.py", "a = 3\n")
    rc2, out2 = baseline(repo)
    porcelain2 = git(repo, "status", "--porcelain")
    assert porcelain1 == porcelain2
    assert rc1 == 0 and rc2 == 1, (out1, out2)
    new = [x for x in out2 if x not in out1]
    assert len(new) == 1
    assert new[0].startswith("restore ") and new[0].endswith(":src/a.py"), new


def test_checker_build_hashes_listed_paths_1869():
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Build", 1)[1].split("\n## ", 1)[0]
    assert "git -C <ROOT> hash-object -- <path>" in sec
    assert "git -C <ROOT> ls-files -- <path>" in sec


def test_baseline_misses_second_rewrite_hash_sees_it_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    write(repo, "src/a.py", "a = 2\n")
    rc1, out1 = baseline(repo)
    hash1 = git(repo, "hash-object", "src/a.py")
    write(repo, "src/a.py", "a = 3\n")
    rc2, out2 = baseline(repo)
    hash2 = git(repo, "hash-object", "src/a.py")
    assert rc1 == 1 and rc2 == 1 and out1 == out2, (out1, out2)
    assert hash1 != hash2


def test_checker_build_reports_either_side_difference_1869():
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Build", 1)[1].split("\n## ", 1)[0]
    assert "when one run lists a line for it that the other lacks" in sec
    assert "when its noted state changed: it appeared, disappeared or got another hash" in sec
    assert "Leave out a path that only `delete <path>` lines name and that `git -C <ROOT> ls-files -- <path>` does not print" in sec
    assert "whether it exists and, if it does, its `git -C <ROOT> hash-object -- <path>`" in sec
    assert "Give no `Build changed` line for a path `git -C <ROOT> ls-files" not in sec


def test_baseline_loses_line_when_build_recreates_deleted_file_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    (repo / "src" / "a.py").unlink()
    rc1, out1 = baseline(repo)
    assert rc1 == 1 and any(x.startswith("restore ") and x.endswith(":src/a.py") for x in out1), out1
    write(repo, "src/a.py", TASK_A)
    rc2, out2 = baseline(repo)
    lost = [x for x in out1 if x not in out2]
    assert len(lost) == 1 and lost[0].endswith(":src/a.py"), (out1, out2)


def test_untracked_checkpointed_file_rewrite_keeps_restore_line_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    assert git(repo, "ls-files", "--", "src/a.py") == ""
    write(repo, "src/a.py", "a = 2\n")
    rc1, out1 = baseline(repo)
    write(repo, "src/a.py", "a = 3\n")
    rc2, out2 = baseline(repo)
    assert rc1 == 1 and rc2 == 1
    assert git(repo, "ls-files", "--", "src/a.py") == ""
    assert any(x.startswith("restore ") and x.endswith(":src/a.py") for x in out2), out2


def test_deleted_file_written_back_changed_content_same_line_state_differs_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    (repo / "src" / "a.py").unlink()
    rc1, out1 = baseline(repo)
    existed1 = (repo / "src" / "a.py").exists()
    write(repo, "src/a.py", "a = 9\n")
    rc2, out2 = baseline(repo)
    existed2 = (repo / "src" / "a.py").exists()
    assert rc1 == 1 and rc2 == 1 and out1 == out2, (out1, out2)
    assert any(x.startswith("restore ") and x.endswith(":src/a.py") for x in out1)
    assert (existed1, existed2) == (False, True)
