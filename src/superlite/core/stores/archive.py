"""The run archive: where finished runs are kept and their manifests (W2.0, from run_archive, which re-exports them)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from superlite.core import git, jsonfile

MANIFEST = "run.json"


def archive_dir(sd: Path) -> Path:
    sd = Path(sd)
    start = sd
    while not start.exists() and start.parent != start:
        start = start.parent
    try:
        rc, out, _ = git.git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    except OSError:
        return sd / "runs"
    common = Path(out) if not rc and out else None
    if common is None or common.name != ".git":  # a bare repo has no main checkout
        return sd / "runs"
    return common.parent.resolve() / ".superlite" / "runs"


def read_manifest(run: Path) -> dict[str, Any]:
    return jsonfile.read_object(Path(run) / MANIFEST)


def runs(archive: Path) -> list[dict[str, Any]]:
    try:
        dirs = [p for p in Path(archive).iterdir() if p.is_dir()]
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(dirs, key=lambda q: q.name, reverse=True):
        out.append({**read_manifest(p), "id": p.name, "dir": p})
    return out


def _same(a: str | Path, b: str | Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, TypeError, ValueError):
        return False


def run_dirs(sd: Path) -> list[Path]:
    sd = Path(sd)
    if not sd.is_dir():
        return []
    found: dict[Path, Path] = {}
    for r in runs(sd / "runs"):
        if r.get("reopened"):
            continue
        if not r.get("worktree") or _same(r["worktree"], sd.parent):
            found[r["dir"].resolve()] = r["dir"]
    for r in runs(archive_dir(sd)):
        if not r.get("reopened") and r.get("worktree") and _same(r["worktree"], sd.parent):
            found.setdefault(r["dir"].resolve(), r["dir"].resolve())
    return sorted(found.values(), key=lambda q: q.name)
