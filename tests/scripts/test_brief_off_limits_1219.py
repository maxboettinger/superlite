"""#1219: a brief line that starts with `Do not touch:` or `Off-limits:` names a path the worker must not open, so the
#1015 brief check skips it; the refusal names that route and the fenced-block exemption."""
import pytest
from test_fleet_brief_outside_1015 import roots  # noqa: F401
import fleet
import fleet_io

ROUTE = ('or drop the path (#1015); a path the worker must not read or write may stay on a line that starts with '
         '"Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)')


@pytest.mark.parametrize("line", [
    "Do not touch: {p}\n", "Off-limits: {p}\n", "- Do not touch: {p} (the live store)\n", "* off-limits: {p}\n",
    "> DO NOT TOUCH: {p}\n", "1. Off-limits: {p}\n", "**Do not touch:** {p}\n", "**Off-limits**: {p}\n",
    "  Do not touch : {p}\n", "Off-limits: {p}\r\n",
])
def test_marker_line_is_skipped(roots, line):
    assert fleet.outside_paths(line.format(p=f"{roots.other}/spec.md"), roots.proj, roots.sd) == []


@pytest.mark.parametrize("line", [
    "Read {p} first; do not touch: the rest\n", "Never open {p}\n", "Do not touch {p}\n", "Touch: {p}\n",
    "Off limits: {p}\n",
])
def test_other_lines_still_count(roots, line):
    p = f"{roots.other}/spec.md"
    assert fleet.outside_paths(line.format(p=p), roots.proj, roots.sd) == [p]


def test_only_the_marker_line_is_skipped(roots):
    p = f"{roots.other}/spec.md"
    assert fleet.outside_paths(f"Do not touch: {p}\nRead {p} for the schema.\n", roots.proj, roots.sd) == [p]


def test_marker_inside_a_fence_changes_nothing(roots):
    p = f"{roots.other}/spec.md"
    assert fleet.outside_paths(f"```\nDo not touch: {p}\n```\nRead {p}\n", roots.proj, roots.sd) == [p]


def test_brief_with_an_off_limits_line_is_accepted(roots):
    brief = roots.sd / "briefs" / "w.md"; brief.parent.mkdir(parents=True)
    brief.write_text(f"# Writer\nOutput: docs/x.md\nDo not touch: {roots.other}/spec.md (the live store)\n")
    assert fleet_io.brief_refusal(roots.sd, brief, role="writer") is None


def test_refusal_names_the_marker_and_fence_routes(roots):
    brief = roots.sd / "briefs" / "w.md"; brief.parent.mkdir(parents=True)
    brief.write_text(f"# Writer\nNever open {roots.other}/spec.md\n")
    err = fleet_io.brief_refusal(roots.sd, brief, role="writer")
    assert err.startswith("error: brief ") and err.endswith(ROUTE)


def test_lint_line_check_skips_the_marker(roots):
    p = f"{roots.other}/spec.md"
    assert fleet_io.brief_outside(f"- Off-limits: {p}", roots.proj, roots.sd) == []
    assert fleet_io.brief_outside(f"- Read {p}", roots.proj, roots.sd) == [p]
