"""Static context sizes and alarm A3 for the capability benchmark."""

from pathlib import Path

SKILL_CAP = 20000
RATIO = 1.25


def context_bytes(root: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    start = root / "hooks" / "session-start"
    if start.is_file():
        out["session-start"] = start.stat().st_size
    for pattern in ("skills/*/SKILL.md", "agents/*.md"):
        for p in sorted(root.glob(pattern)):
            out[p.relative_to(root).as_posix()] = p.stat().st_size
    out["total"] = sum(out.values())
    return out


def a3_alarms(now: dict[str, int], base: dict[str, int] | None) -> list[str]:
    alarms = [
        f"{k} {v} bytes, cap {SKILL_CAP}"
        for k, v in sorted(now.items())
        if k.startswith("skills/") and k.endswith("/SKILL.md") and v >= SKILL_CAP
    ]
    if base and "total" in base and "total" in now and now["total"] > RATIO * base["total"]:
        alarms.append(f"total {now['total']} over {RATIO} x {base['total']}")
    return alarms
