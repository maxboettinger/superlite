"""trees.drop_references drops reference layouts with the test stem as a folder segment (#1307)."""
from __future__ import annotations

import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import trees  # noqa: E402

CARD = "Tests/CardTests.swift"
LIST = "Tests/ListTests.swift"
SNAP = "Tests/__Snapshots__/"


@pytest.fixture
def tree(tmp_path):
    for p in (CARD, LIST):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("t")
    return tmp_path


def make(tree, p):
    f = tree / p
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("png")
    return f


def test_drops_stem_folder(tree):
    f = make(tree, SNAP + "CardTests/a.png")
    assert trees.drop_references(tree, [CARD], ["Tests/**/*"]) == [SNAP + "CardTests/a.png"]
    assert not f.exists()


def test_drops_device_then_stem(tree):
    make(tree, SNAP + "iPhone/CardTests/b.png")
    assert trees.drop_references(tree, [CARD], ["Tests/**/*"]) == [SNAP + "iPhone/CardTests/b.png"]


def test_drops_stem_then_device(tree):
    make(tree, SNAP + "CardTests/macOS/c.png")
    assert trees.drop_references(tree, [CARD], ["Tests/**/*"]) == [SNAP + "CardTests/macOS/c.png"]


def test_keeps_other_test_file_folder(tree):
    f = make(tree, SNAP + "ListTests/CardTests/d.png")
    assert trees.drop_references(tree, [CARD], ["Tests/**/*"]) == []
    assert f.exists()


def test_drops_when_both_recorded(tree):
    make(tree, SNAP + "ListTests/CardTests/d.png")
    assert trees.drop_references(tree, [CARD, LIST], ["Tests/**/*"]) == [SNAP + "ListTests/CardTests/d.png"]


def test_selector_keeps_other_test_file_folder(tree):
    other = make(tree, SNAP + "ListTests/CardTests/d.png")
    make(tree, SNAP + "CardTests/a.png")
    assert trees.drop_references(tree, [CARD + "::testCard"], ["Tests/**/*"]) == [SNAP + "CardTests/a.png"]
    assert other.exists()


def test_drops_when_both_recorded_by_selector(tree):
    make(tree, SNAP + "ListTests/CardTests/d.png")
    got = trees.drop_references(tree, [CARD + "::testCard", LIST + "::Suite::testList"], ["Tests/**/*"])
    assert got == [SNAP + "ListTests/CardTests/d.png"]


def test_keeps_unowned(tree):
    f = make(tree, SNAP + "CardTests/a.png")
    assert trees.drop_references(tree, [CARD], [CARD]) == []
    assert f.exists()


def test_keeps_other_folder_same_stem(tree):
    f = make(tree, "Other/__Snapshots__/CardTests/e.png")
    assert trees.drop_references(tree, [CARD], ["**/*"]) == []
    assert f.exists()


def test_keeps_stem_in_file_name_only(tree):
    f = make(tree, SNAP + "iPhone/CardTests.png")
    assert trees.drop_references(tree, [CARD], ["Tests/**/*"]) == []
    assert f.exists()
