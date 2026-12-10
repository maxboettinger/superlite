"""A bare --timeout of 1000 to 59999 is refused: it meant 1.8 s for `1800` (#1314)."""
import pytest
from helpers.fleet import io, fleet_io_world as world  # noqa: F401


@pytest.mark.parametrize("v", ["1000", "1800", "59999"])
def test_bare_ambiguous_refused(v):
    with pytest.raises(ValueError) as e:
        io.parse_timeout(v)
    assert str(e.value) == f"--timeout {v} is ambiguous (a bare 1000 to 59999 is refused): write {v}s for {v} seconds or {int(v) * 1000} for the same in ms (#1314)"


def test_edges():
    for v, ms in [("999", 999000), ("60000", 60000), ("0", 0), ("1800s", 1800000), ("1800ms", 1800), ("30m", 1800000)]:
        assert io.parse_timeout(v) == ms


def test_wait_cli_refuses(world, capsys):
    assert io.main(["wait", "--timeout", "1800", "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert err == "error: " + "--timeout 1800 is ambiguous (a bare 1000 to 59999 is refused): write 1800s for 1800 seconds or 1800000 for the same in ms (#1314)" + "\n"
    assert world.fh.calls == [] if hasattr(world.fh, "calls") else True
