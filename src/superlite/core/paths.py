"""Where run artifacts are stored (W2.0, from report). L0: stdlib only; report re-exports."""
from __future__ import annotations

from pathlib import Path

def stored_paths(plan_path: str | Path) -> tuple[Path, Path]:
    """`<plan dir>/<plan basename>.build-report.md` and `.build-report.json`: one pair per build, next to the archived plan.
    Not `<plan>.report.md`: a plan task may own that name."""
    p = Path(plan_path)
    return p.with_name(p.stem + ".build-report.md"), p.with_name(p.stem + ".build-report.json")
