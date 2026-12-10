"""#1309: `fleet spawn --note` takes a file path; help and the not-found error say so."""
from pathlib import Path
import pytest
from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world  # noqa: F401
import fleet  # noqa: E402


def test_spawn_help_says_note_is_a_file(capsys):
    with pytest.raises(SystemExit) as e:
        fleet.main(["spawn", "--help"])
    assert e.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "--note FILE" in out
    assert "path to a notes file appended as ## Coordinator notes to the review brief (--for-review or --package) or to a final reviewer's --brief F; inline text is not accepted" in out


def test_inline_note_text_error_says_file(world, capsys):
    fleet.main(["on"])
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--for-review", "T1", "--note", "check the X", "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert (f"error: note not found: {Path('check the X').resolve()}; --note takes the path of a notes file, not inline text: "
            "write the notes to a file (for example under .superlite/briefs/) and pass its path") in err
    assert len(world.fh.calls) == n
