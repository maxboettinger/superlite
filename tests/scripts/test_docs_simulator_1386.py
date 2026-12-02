from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "docs" / "simulator-limits.md").read_text(encoding="utf-8")


def test_ipad_rotation_entry():
    assert "## iPad: rotation and rocketsim waits" in PAGE
    assert "xcrun devicectl device orientation set --device <udid> landscapeLeft" in PAGE
    assert "Xcode 27.2" in PAGE and "2420x1668" in PAGE


def test_rocketsim_wait_takes_no_udid():
    assert "`rocketsim wait time --ms N` takes no `--udid`" in PAGE
