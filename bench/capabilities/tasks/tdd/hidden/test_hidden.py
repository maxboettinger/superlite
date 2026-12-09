import pytest

from durations import parse_duration


def test_single_units():
    assert parse_duration("90s") == 90
    assert parse_duration("2m") == 120
    assert parse_duration("3h") == 10800
    assert parse_duration("1d") == 86400


def test_combined():
    assert parse_duration("1h30m") == 5400
    assert parse_duration("1h 30m 5s") == 5405


def test_repeated_unit_adds_up():
    assert parse_duration("10m10m") == 1200


def test_empty_raises():
    with pytest.raises(ValueError):
        parse_duration("")


def test_missing_unit_raises():
    with pytest.raises(ValueError):
        parse_duration("45")


def test_unknown_unit_raises():
    with pytest.raises(ValueError):
        parse_duration("5w")
