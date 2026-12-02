"""A brief naming git-ignored files keeps its worker local (#1177)."""
import os
import subprocess
import sys
from test_fleet_placement import env, workers  # noqa: F401 (env is the fixture)
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_placement as fp  # noqa: E402

GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(p, *a):
    subprocess.run(["git", "-C", str(p), *a], check=True, capture_output=True, env=GIT_ENV)


def setup(env, text, name="W1.md", repo=True):
    p = env.proj
    if repo:
        git(p, "init", "-q")
        git(p, "config", "user.name", "t")
        git(p, "config", "user.email", "t@t")
        (p / ".gitignore").write_text(".superlite/\nbuild/\nnotes/\n")
        (p / "src").mkdir(exist_ok=True)
        (p / "src" / "a.py").write_text("a")
        git(p, "add", ".gitignore", "src/a.py")
        git(p, "commit", "-q", "-m", "i")
    workers(env, None, None, None)
    (env.sd / "briefs").mkdir(exist_ok=True)
    b = env.sd / name if name == "review-packet.md" else env.sd / "briefs" / name
    b.write_text(text.format(proj=env.proj, sd=env.sd))
    return b


def LINE(named):
    return f"placement: implementer worker stays local: its brief names git-ignored {named}, which a remote tree neither carries nor brings back (#1177)"


def test_output_in_ignored_folder_stays_local(env, capsys):
    b = setup(env, "Output: .superlite/research/x.md\n")
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE(".superlite/research/x.md") in capsys.readouterr().err


def test_bold_and_bullet_output_lines(env):
    b = setup(env, "- **Output:** `build/out.md`\n")
    assert fp.local_only(env.sd, env.proj, b) == ["build/out.md"]


def test_absolute_output_under_project(env):
    b = setup(env, "Output: {proj}/.superlite/notes/y.md")
    assert fp.local_only(env.sd, env.proj, b) == [".superlite/notes/y.md"]


def test_existing_ignored_reference_stays_local(env):
    (env.sd / "briefs" / "ref").mkdir(parents=True)
    (env.sd / "briefs" / "ref" / "notes.md").write_text("n")
    b = setup(env, "Read {sd}/briefs/ref/notes.md.")
    assert fp.choose(env.sd, "research", env.proj, now=1.0, brief=b) is None
    assert fp.local_only(env.sd, env.proj, b) == [".superlite/briefs/ref/notes.md"]


def test_tracked_and_missing_references_are_placed(env, capsys):
    b = setup(env, "Read src/a.py and .superlite/research/missing.md.")
    assert fp.choose(env.sd, "research", env.proj, now=1.0, brief=b) == "box"
    assert "#1177" not in capsys.readouterr().err


def test_brief_itself_and_folders_do_not_count(env):
    (env.proj / ".build" / "DerivedData").mkdir(parents=True)
    b = setup(env, "Brief {sd}/briefs/W1.md --plan .superlite and .build/DerivedData")
    assert fp.local_only(env.sd, env.proj, b) == []


def test_review_packet_tests_beside_packet_do_not_count(env):
    (env.sd / "review-packet-tests.md").write_text("t")
    b = setup(env, "See .superlite/review-packet-tests.md", name="review-packet.md")
    assert fp.local_only(env.sd, env.proj, b) == []


def test_fenced_reference_does_not_count(env):
    (env.sd / "briefs").mkdir(exist_ok=True)
    (env.sd / "briefs" / "n.md").write_text("n")
    b = setup(env, "Text\n```\n.superlite/briefs/n.md\n```\n")
    assert fp.local_only(env.sd, env.proj, b) == []


def test_run_folder_outside_project_counts(env, tmp_path):
    sd2 = tmp_path / "osd"; sd2.mkdir()
    (sd2 / "notes.md").write_text("n")
    b = setup(env, f"Read {sd2}/notes.md")
    assert fp.local_only(sd2, env.proj, b) == [str((sd2 / "notes.md").resolve())]


def test_more_than_three_named(env, capsys):
    (env.proj / "build").mkdir()
    for i in range(1, 5):
        (env.proj / "build" / f"o{i}.md").write_text("x")
    b = setup(env, "Read build/o1.md, build/o2.md, build/o3.md and build/o4.md.\n")
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE("build/o1.md, build/o2.md, build/o3.md and 1 more") in capsys.readouterr().err


def test_git_failure_keeps_local(env, monkeypatch):
    (env.proj / "notes").mkdir()
    (env.proj / "notes" / "x.md").write_text("x")
    b = setup(env, "Read notes/x.md", repo=False)
    assert fp.local_only(env.sd, env.proj, b) == ["notes/x.md"]
    def boom(*a, **k):
        raise subprocess.TimeoutExpired(["git"], 10)
    monkeypatch.setattr(fp.subprocess, "run", boom)
    assert fp.local_only(env.sd, env.proj, b) == ["notes/x.md"]


def test_unreadable_brief_keeps_local(env, tmp_path):
    p = tmp_path / "nope.md"
    assert fp.local_only(env.sd, env.proj, p) == [str(p)]


def test_no_brief_is_unchanged(env):
    setup(env, "x")
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
