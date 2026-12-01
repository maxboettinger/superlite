"""#1322: a ../x token that names no existing file is text, not an outside path."""
from test_fleet_brief_outside_1015 import roots  # noqa: F401
import fleet  # noqa: E402


def test_parent_token_naming_no_file_is_text(roots):
    assert fleet.outside_paths("no ../package.json at x line 18\n", roots.proj, roots.sd) == []


def test_parent_token_naming_a_file_counts(roots):
    (roots.tmp / "package.json").write_text("{}")
    assert fleet.outside_paths("no ../package.json at x line 18\n", roots.proj, roots.sd) == ["../package.json"]


def test_parent_token_naming_a_folder_counts(roots):
    assert fleet.outside_paths("see ../other/\n", roots.proj, roots.sd) == ["../other"]


def test_new_file_in_parent_folder_is_text(roots):
    assert fleet.outside_paths("write ../other/new.md\n", roots.proj, roots.sd) == []


def test_absolute_new_file_still_counts(roots):
    assert fleet.outside_paths(f"write {roots.other}/new.md\n", roots.proj, roots.sd) == [f"{roots.other}/new.md"]
