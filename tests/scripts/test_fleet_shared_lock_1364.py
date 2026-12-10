"""A path the lead brief lists as a shared machine-wide path passes the #1015 check (#1364)."""
import pytest
from helpers.fleet import io, fleet_io_world as world  # noqa: F401  (world is a fixture)
import backlog_brief as bb  # noqa: E402


@pytest.fixture
def shared(world, tmp_path):
    other = tmp_path / "other"; other.mkdir()
    (other / "x.lock").write_text(""); (other / "x.lock2").write_text("")
    briefs = world.sd / "briefs"; briefs.mkdir()
    (briefs / "lead.md").write_text(bb.REF_SHARED.format(items=str(other / "x.lock")) + "\n")
    return other


def _check(world, text):
    b = world.sd / "briefs" / "b.md"; b.write_text(text)
    return io.brief_refusal(world.sd, b, "implementer"), io.brief_outside(text, world.proj, world.sd)


def test_shared_lock_path_passes(world, shared):
    assert _check(world, f"Run under lockf {shared}/x.lock.\n") == (None, [])


def test_shared_lock_other_path_still_refused(world, shared):
    why, out = _check(world, f"Run under {shared}/x.lock and {shared}/x.lock2 now.\n")
    assert out == [f"{shared}/x.lock2"]
    assert why is not None and f"{shared}/x.lock2;" in why


def test_shared_lock_in_packet(world, shared):
    packet = f"# Review packet\n- incident T1: waited on {shared}/x.lock (flaky)\n"
    assert _check(world, packet) == (None, [])
