"""None words in a worker's report read as no entry (#1305)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import fleet_report as fr  # noqa: E402

NONE_TRUE = ["none", "none.", "None.", "(none).", "n/a.", "-", "None;", "**none.**", "`none`"]
NONE_FALSE = ["none - see T3", "nonexistent file", ""]


def block(obj):
    return "```json\n" + json.dumps(obj) + "\n```"


@pytest.mark.parametrize("word", NONE_TRUE)
def test_none_helper(word):
    assert fr._none(word) is True


@pytest.mark.parametrize("word", NONE_FALSE)
def test_none_helper_rejects(word):
    assert fr._none(word) is False


@pytest.mark.parametrize("word", NONE_TRUE)
def test_labelled_concerns_none_is_zero(word):
    assert fr.parse(f"Status: DONE\nConcerns: {word}\n")["concerns"] == []


def test_json_concerns_filtered():
    base = {"status": "DONE", "files": [], "tests": "", "summary": "s", "findings": []}
    assert fr.parse(block({**base, "concerns": ["none."]}))["concerns"] == []
    assert fr.parse("Concerns: real\n" + block({**base, "concerns": ["none."]}))["concerns"] == []
    assert fr.parse(block({**base, "concerns": ["None.", "real one"]}))["concerns"] == ["real one"]


def test_json_without_concerns_falls_back_to_labelled():
    obj = {"status": "DONE", "files": [], "tests": "", "summary": "s", "findings": []}
    assert fr.parse("Concerns: real one\n" + block(obj))["concerns"] == ["real one"]


def test_labelled_files_none():
    assert fr.parse("Status: DONE\nFiles changed: none.\n")["files"] == []
