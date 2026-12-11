"""#1370: pt_review contract drops a leading self/cls on both sides of a method's signature."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"
_spec = importlib.util.spec_from_file_location("pt_review_1370", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review_1370"] = pt_review
_spec.loader.exec_module(pt_review)

CODE = '''class Codec:
    def decode(self, a: bytes) -> list[int]:
        return list(a)

    @classmethod
    def build(cls, n: int) -> int:
        return n


def free(a: int) -> int:
    return a
'''


def check(root: Path, produces: str) -> list[str]:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "codec.py").write_text(CODE, encoding="utf-8")
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 codec · Complexity 3\n**Owns:** src/pkg/codec.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- codec: state\n", encoding="utf-8")
    out, _ = pt_review.check_interfaces(pt_review.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out]


def test_method_with_self_matches(tmp_path):
    assert check(tmp_path, "pkg.codec.Codec.decode(self, a: bytes) -> list[int]") == []


def test_method_without_self_still_matches(tmp_path):
    assert check(tmp_path, "pkg.codec.Codec.decode(a: bytes) -> list[int]") == []


def test_classmethod_with_cls_matches(tmp_path):
    assert check(tmp_path, "pkg.codec.Codec.build(cls, n: int) -> int") == []


def test_function_unchanged(tmp_path):
    assert check(tmp_path, "pkg.codec.free(a: int) -> int") == []


def test_wrong_param_after_self_still_reported(tmp_path):
    msgs = check(tmp_path, "pkg.codec.Codec.decode(self, b: bytes) -> list[int]")
    assert any("missing parameter 'b'" in m for m in msgs) and any("extra parameter 'a'" in m for m in msgs)
    assert not any("'self'" in m for m in msgs)


def test_annotation_after_self_compared(tmp_path):
    msgs = check(tmp_path, "pkg.codec.Codec.decode(self, a: str) -> list[int]")
    assert len(msgs) == 1 and "parameter 'a' annotated bytes, planned str" in msgs[0]


def test_drop_self_helper():
    assert pt_review._drop_self([{"name": "self"}, {"name": "a"}]) == [{"name": "a"}]
    assert pt_review._drop_self([{"name": "cls"}]) == []
    assert pt_review._drop_self([{"name": "a"}, {"name": "self"}]) == [{"name": "a"}, {"name": "self"}]
    assert pt_review._drop_self([]) == []
