"""Static context sizes and alarm A3 for the capability benchmark."""

from pathlib import Path  # O(1)

SKILL_CAP = 20000  # O(1)
RATIO = 1.25  # O(1)


def context_bytes(root: Path) -> dict[str, int]:  # O(files)
    out: dict[str, int] = {}  # O(1)
    start = root / "hooks" / "session-start"  # O(1)
    if start.is_file():  # O(1)
        out["session-start"] = start.stat().st_size  # O(1)
    for pattern in ("skills/*/SKILL.md", "agents/*.md"):  # O(1)
        for p in sorted(root.glob(pattern)):  # O(files)
            out[p.relative_to(root).as_posix()] = p.stat().st_size  # O(1)
    out["total"] = sum(out.values())  # O(files)
    return out  # O(1)


def a3_alarms(now: dict[str, int], base: dict[str, int] | None) -> list[str]:  # O(items)
    alarms = [  # O(items)
        f"{k} {v} bytes, cap {SKILL_CAP}"  # O(1)
        for k, v in sorted(now.items())  # O(items)
        if k.startswith("skills/") and k.endswith("/SKILL.md") and v >= SKILL_CAP  # O(1)
    ]
    if base and "total" in base and "total" in now and now["total"] > RATIO * base["total"]:  # O(1)
        alarms.append(f"total {now['total']} over {RATIO} x {base['total']}")  # O(1)
    return alarms  # O(1)
