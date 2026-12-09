"""#1694: sl backlog ship B merge keeps the --title and --body-file given earlier for the batch on a rerun and in merge --from-main."""
import json, sys
import pytest
from test_backlog_ship import sh, ship, b1, locked  # noqa: F401
from test_backlog_ship_from_main import fm, go, setb, SHIPPED  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog  # noqa: E402
import backlog_ship as bsh  # noqa: E402
import ship_lock  # noqa: E402

TITLE = "fix(x): y"
SLOW = {"maxapp ship": (4, "still running"),
        "gh pr view": (0, json.dumps({"number": 12, "state": "OPEN", "mergeStateStatus": "BEHIND", "statusCheckRollup": []}))}


def ships(sh):  # the merge runs; backlog_run._shipped's cleanup run has no --title
    return [c for c in sh.calls if c[:2] == ["maxapp", "ship"] and "--title" in c]


def titles(sh):
    return [c[c.index("--title") + 1] for c in ships(sh)]


def body(sh):
    return (sh.sd / "backlog" / "B1.pr-body.md").read_text()


def test_rerun_keeps_title(sh, capsys):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    assert ship(capsys, "B1", "merge", "--title", TITLE)[1].startswith("RERUN: sl backlog ship B1 merge ")
    assert ship(capsys, "B1", "merge")[1].startswith("RERUN: sl backlog ship B1 merge ")
    assert titles(sh) == [TITLE, TITLE] and b1(sh)["ship_title"] == TITLE


def test_new_title_replaces_stored(sh, capsys):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    ship(capsys, "B1", "merge", "--title", TITLE)
    ship(capsys, "B1", "merge", "--title", "fix(x): z")
    ship(capsys, "B1", "merge")
    assert titles(sh) == [TITLE, "fix(x): z", "fix(x): z"]


def test_no_title_default(sh, capsys):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    ship(capsys, "B1", "merge")
    assert titles(sh) == ["B1: #5"] and "ship_title" not in b1(sh)


def test_from_main_uses_lead_title(fm, capsys):
    sh = fm
    setb(sh, ship_title=TITLE)
    assert go(capsys)[0] == 0
    assert titles(sh) == [TITLE]


def test_body_file_reused(sh, capsys, tmp_path, monkeypatch):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "f.md").write_text("body A\n")
    ship(capsys, "B1", "merge", "--body-file", "f.md")
    assert b1(sh)["ship_body_file"] == str((tmp_path / "f.md").resolve())
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    (sh.wt / ".superlite" / "pr-body.md").write_text("body B\n")
    ship(capsys, "B1", "merge")
    assert "body A" in body(sh) and "body B" not in body(sh)


def test_gone_body_file_falls_back(sh, capsys, tmp_path):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    f = tmp_path / "f.md"
    f.write_text("body A\n")
    ship(capsys, "B1", "merge", "--body-file", str(f))
    f.unlink()
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    (sh.wt / ".superlite" / "pr-body.md").write_text("body B\n")
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 0 and out.splitlines()[0] == f"B1 body file {f.resolve()} is unreadable; used .superlite/pr-body.md"
    assert "body B" in body(sh) and len(ships(sh)) == 2


def test_given_unreadable_body_file_refused(sh, capsys, tmp_path):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    gone = tmp_path / "gone.md"
    assert ship(capsys, "B1", "merge", "--body-file", str(gone), "--title", TITLE) == (2, f"refused: cannot read {gone}\n")
    assert ships(sh) == [] and "ship_title" not in b1(sh) and "ship_body_file" not in b1(sh)


def test_refused_merge_stores_nothing(sh, capsys, tmp_path):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    (sh.wt / ".superlite" / "notes.md").write_text("Unverified: device check (#5)\n")
    f = tmp_path / "f.md"
    f.write_text("Closes #5\n")
    rc, out = ship(capsys, "B1", "merge", "--body-file", str(f), "--title", TITLE)
    assert rc == 2 and out.startswith("refused: #5 stays open")
    assert ships(sh) == [] and "ship_title" not in b1(sh) and "ship_body_file" not in b1(sh)


def test_unknown_option_exits_2(sh, capsys):
    locked(sh, capsys)
    with pytest.raises(SystemExit) as e:
        backlog.main(["ship", "B1", "merge", "--titel", "x"])
    assert e.value.code == 2 and "unrecognized arguments: --titel x" in capsys.readouterr().err
    assert sh.calls == []


def test_from_main_reads_lead_body_file(fm, capsys, tmp_path, monkeypatch):
    sh = fm
    lead_cwd = tmp_path / "lead"
    lead_cwd.mkdir()
    (lead_cwd / "f.md").write_text("body A\n")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    setb(sh, state="running")
    locked(sh, capsys)
    sh.replies.update(SLOW)
    sh.replies["maxapp ship -C"] = SLOW["maxapp ship"]  # fm's own key matches first
    monkeypatch.chdir(lead_cwd)
    assert ship(capsys, "B1", "merge", "--body-file", "f.md")[1].startswith("RERUN: ")
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    setb(sh, state="parked")
    monkeypatch.chdir(sh.root)
    sh.replies["maxapp ship -C"] = (0, SHIPPED)
    assert go(capsys)[0] == 0
    assert "body A" in body(sh)


def test_body_file_resolve_error_refused_and_lock_released(fm, capsys, tmp_path, monkeypatch):
    sh = fm
    loop = tmp_path / "loop.md"
    loop.symlink_to(loop)

    class LoopPath(type(loop)):  # Python 3.12 resolve() raises RuntimeError on a symlink loop; 3.13 does not
        def resolve(self, strict=False):
            if self.name == "loop.md":
                raise RuntimeError(f"Symlink loop from {str(self)!r}")
            return super().resolve(strict)

    monkeypatch.setattr(bsh, "Path", LoopPath)
    assert go(capsys, "--body-file", str(loop)) == (2, f"refused: cannot read {loop}\n")
    assert ship_lock.holder(sh.lock) is None and ships(sh) == [] and "ship_body_file" not in b1(sh)
