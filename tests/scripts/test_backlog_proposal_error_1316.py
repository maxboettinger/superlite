# tests/scripts/test_backlog_proposal_error_1316.py: #1316 a broken proposal block names its JSON error
import json
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_checks as bc  # noqa: E402

BAD = '```json\n{"batches": [{"files": ["\\.github"]}]}\n```'


def _msg(t):
    try:
        json.loads(t)
    except ValueError as e:
        return str(e)


GOOD = '```json\n{"batches": []}\n```'


def test_error_names_escape_and_position():
    e = bc.proposal_error(BAD)
    assert e.startswith("Invalid \\escape: line 1 column")


def test_valid_block_wins():
    for t in (BAD + "\n" + GOOD, GOOD + "\n" + BAD):
        assert bc.proposal_from(t) == {"batches": []} and bc.proposal_error(t) is None


def test_last_broken_block_named():
    a = '```json\n{"batches": [\n```'
    b = '```json\n{"batches": 1,}\n```'
    ea, eb = _msg('{"batches": [\n'), _msg('{"batches": 1,}\n')
    assert ea != eb
    assert bc.proposal_error(a + "\n" + b) == eb
    assert bc.proposal_error(b + "\n" + a) == ea


def test_block_without_batches_ignored():
    assert bc.proposal_error('```json\n{"x": [\n```') is None


def test_bare_json_text():
    assert bc.proposal_error('{"batches": [') == "Expecting value: line 1 column 14 (char 13)"


def test_no_json():
    assert bc.proposal_error("no json here") is None
    assert bc.proposal_error("") is None


def test_unfenced_text_counts_only_from_a_brace():
    assert bc.proposal_error('BLOCKED: I found no issues to put in "batches".') is None
    assert bc.proposal_error('\n  {"batches": [').startswith("Expecting value: line 2")


def test_recursion_gives_none():
    assert bc.proposal_error("```json\n" + "[" * 100000 + ' "batches": None\n```') is None
