"""docs/hooks.md and docs/testing.md describe the T3 harness profile."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_hooks_doc_profiles():
    t = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    for word in ("**Harness profile.**", "`t3`", "`t3-child`", "`t3-unknown`", "superlite_harness_check",
                 "--messages 0", "[T3 Code:", "`harness`", "t3_background_wait", "`resume`"):
        assert word in t, word


def test_testing_doc_t3_layer():
    t = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    for word in ("T3 acceptance", "t3 thread start", "Let's make a react todo list", "brainstorming",
                 "delegated T3 child", "after the merge", "main checkout"):
        assert word in t, word
