"""disk floor pin in a fleet lead, re-measure before refusing, nothing-to-clean line (GitHub #1374)."""
import os
import plistlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import trees  # noqa: E402

PIN_LINE = ("disk: SUPERLITE_DISK_FLOOR_GB=8 ignored: this fleet session keeps the 20 GB floor it started with; "
            "pass a gate by fixing its cause or asking main (#1374)")


def _reads(monkeypatch, *values):
    seq = list(values)
    monkeypatch.setattr(trees, "free_gb", lambda p: seq.pop(0) if len(seq) > 1 else seq[0])  # the last reading repeats
    slept = []
    monkeypatch.setattr(trees.time, "sleep", slept.append)
    return slept


def test_floor_of():
    assert trees.floor_of({}) == 20.0
    assert trees.floor_of({"SUPERLITE_DISK_FLOOR_GB": "8"}) == 8.0
    assert trees.floor_of({"SUPERLITE_DISK_FLOOR_GB": "x"}) == 20.0


def test_lowered_floor_clamped_in_lead(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "8")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees, "_PIN_NOTED", False, raising=False)
    assert trees.disk_levels() == (20.0, 50.0)
    assert trees.disk_levels() == (20.0, 50.0)
    assert capsys.readouterr().err.count(PIN_LINE) == 1
    _reads(monkeypatch, 15)
    assert trees.disk_gate(tmp_path)[0] == "refuse"
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_MIN_GB")
    assert trees.disk_levels() == (8.0, 50.0)


def test_pin_zero_and_higher_floor(monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "8")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "0")
    assert trees.disk_levels()[0] == 8.0
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "30")
    assert trees.disk_levels()[0] == 30.0


def test_transient_low_reading_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "0")
    monkeypatch.setenv("SUPERLITE_DISK_REMEASURE_S", "5")
    slept = _reads(monkeypatch, 19.9, 42)
    assert trees.disk_gate(tmp_path) == ("ok", "")
    assert slept == [5.0]


def test_still_low_refuses_with_old_line(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20")
    _reads(monkeypatch, 19.9, 19.9)
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    assert trees.disk_gate(tmp_path) == ("refuse", f"disk: 19.9 GB free on {tmp_path.resolve()}, below the 20 GB floor; run sl trees clean (trees, orphaned Xcode DerivedData) and free space, then rerun")


def test_nothing_to_clean_line(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20")
    _reads(monkeypatch, 19.9, 19.9)
    assert trees.disk_gate(tmp_path) == ("refuse", f"disk: 19.9 GB free on {tmp_path.resolve()}, below the 20 GB floor; sl trees clean has nothing to remove here (no idle trees, no orphaned Xcode DerivedData): free space outside superlite, then rerun")


def test_cleanable_counts(tmp_path, monkeypatch):
    assert trees.cleanable(tmp_path) == 0
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    assert trees.cleanable(tmp_path) == 1
    marker = tmp_path / ".superlite" / "trees" / f"T1.busy.{os.getpid()}"
    marker.write_text("")
    assert trees.cleanable(tmp_path) == 0
    home = Path(os.environ["SUPERLITE_DERIVED_DATA_HOME"])
    dd = home / "App-aaa"
    dd.mkdir(parents=True)
    with open(dd / "info.plist", "wb") as fh:
        plistlib.dump({"WorkspacePath": str(tmp_path / ".superlite" / "trees" / "T9" / "App.xcodeproj")}, fh)
    assert trees.cleanable(tmp_path) == 1


def test_orphaned_derived_data_is_the_one_rule(tmp_path):
    base = tmp_path / "dd"
    (base / "ModuleCache.noindex").mkdir(parents=True)
    (base / "Old-x.superlite-trash").mkdir()
    (base / "Gone-y").mkdir()
    with open(base / "Gone-y" / "info.plist", "wb") as fh:
        plistlib.dump({"WorkspacePath": str(tmp_path / ".superlite" / "trees" / "T9" / "App.xcodeproj")}, fh)
    (base / "Live-z").mkdir()
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    with open(base / "Live-z" / "info.plist", "wb") as fh:
        plistlib.dump({"WorkspacePath": str(tmp_path / ".superlite" / "trees" / "T1" / "App.xcodeproj")}, fh)
    assert [(d.name, t) for d, t in trees._orphaned_derived_data(base)] == [("Gone-y", False), ("Old-x.superlite-trash", True)]


def test_nan_floor_does_not_switch_off_the_pinned_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "nan")
    assert trees.floor_of({"SUPERLITE_DISK_FLOOR_GB": "nan"}) == 20.0
    _reads(monkeypatch, 15)
    assert trees.disk_gate(tmp_path)[0] == "refuse"


def test_unset_floor_takes_the_pin_without_an_ignored_line(monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_GB")
    monkeypatch.setattr(trees, "_PIN_NOTED", False)
    for pin in ("8", "40"):  # the floor main lowered or raised; the lead's own env holds none
        monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", pin)
        assert trees.disk_levels()[0] == float(pin)
    assert capsys.readouterr().err == ""


def test_infinite_remeasure_wait_is_the_default(monkeypatch):
    for raw in ("inf", "nan", "-1", "x"):
        monkeypatch.setenv("SUPERLITE_DISK_REMEASURE_S", raw)
        assert trees.remeasure_s() == 5.0
