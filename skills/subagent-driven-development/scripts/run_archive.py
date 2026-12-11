#!/usr/bin/env python3
"""Run archive: finished runs live in the main checkout's `.superlite/runs/<id>/`, so they outlive a worktree.

API:
  MANIFEST, KEEP_FULL, KEEP_ALWAYS   manifest file name, runs kept whole, files prune never removes
  COPIES                             plan and build report copies `end` writes into a run; restore leaves them
  archive_dir(sd)                    <main checkout>/.superlite/runs (sd/runs outside git)
  new_run(sd, label=None)            a fresh, never-existing run folder (falls back to sd/runs when the archive is unwritable)
  write_manifest(run, info)          writes run/run.json
  read_manifest(run)                 the manifest dict, {} when missing or invalid
  runs(archive)                      manifests (plus "id", "dir") newest name first
  run_dirs(sd)                       run folders that belong to the checkout of sd, oldest first (legacy sd/runs included); skips a manifest with `reopened`
  prune(archive, keep)               trims runs older than the newest `keep` to their ledger files; returns runs trimmed
  restore(run, sd)                   merges an archived run back into sd, removes the archive when nothing but run.json and COPIES remain, else marks run.json `reopened` with the `files` left; returns the sorted names put back
  plans_dir(root)                    docs/superpowers/plans, else docs/plans, else the docs/*/plans folder with the most .md files, else <root>/docs/plans; creates nothing
  archive_target(plan, sd, today)    (folder, stem, "") for the plan's archive, or (None, "", reason): no plans folder, or `**Archive:** none` in the plan header
  keep_in_plans(plan, sd, today)     copies the plan, its build report and progress.md into archive_target's folder (the plan's own folder when it is a plans folder); returns the paths written
  keep_followup(sd)                  copies progress.md beside the newest archived run's plan as <stem>.followup[-N].progress.md; (plan, paths)
  FINAL_REVIEWS, KEEP_REVIEWS        kept final-reviewer stops file name, most lines kept
  keep_final_reviews(sd, branch)     appends the final-reviewer stops of sd/metrics.jsonl and sd/remote/*/metrics.jsonl to sd/final-reviews.jsonl (newest 100) with the branch; lines added
  keep_review(sd, wid, verdict, branch)  appends one collected verdict line; False on OSError
  branch_of(sd)                      the checked-out branch of sd's checkout, "" when detached
Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import jsonfile  # noqa: E402
import worktree  # noqa: E402

MANIFEST = "run.json"
KEEP_FULL = 30
FINAL_REVIEWS = "final-reviews.jsonl"
KEEP_REVIEWS = 100
FINAL_LOCK = "final-reviews.lock"  # the writers' stable lock file; the data file is replaced atomically at the cap
KEEP_ALWAYS = ("run.json", "progress.md", "metrics.jsonl", "incidents.jsonl", "build-report.md",
               "build-report.json")
COPIES = ("plan.md", "build-report.md", "build-report.json")


def archive_dir(sd: Path) -> Path:
    sd = Path(sd)
    start = sd
    while not start.exists() and start.parent != start:
        start = start.parent
    try:
        rc, out, _ = worktree.git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    except OSError:
        return sd / "runs"
    common = Path(out) if not rc and out else None
    if common is None or common.name != ".git":  # a bare repo has no main checkout
        return sd / "runs"
    return common.parent.resolve() / ".superlite" / "runs"


def _slug(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-")[:40]


def _make(parent: Path, base: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        p = parent / (base if n == 1 else f"{base}-{n}")
        try:
            p.mkdir()
            return p
        except FileExistsError:
            n += 1


def new_run(sd: Path, label: str | None = None) -> Path:
    base = time.strftime("%Y%m%d-%H%M%S")
    slug = _slug(label) if label else ""
    if slug:
        base += "-" + slug
    try:
        return _make(archive_dir(sd), base)
    except OSError:
        return _make(Path(sd) / "runs", base)


def write_manifest(run: Path, info: dict[str, Any]) -> Path:
    p = Path(run) / MANIFEST
    p.write_text(json.dumps(info, indent=2, default=str) + "\n")
    return p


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


def _trim(run: Path) -> bool:
    cut = False
    try:
        entries = list(run.iterdir())
    except OSError:
        return False
    for p in entries:
        if p.name in KEEP_ALWAYS or (p.name.startswith("test-summary") and p.suffix == ".json"):
            continue
        try:
            if p.is_symlink() or not p.is_dir():
                p.unlink()
            else:
                shutil.rmtree(p)
            cut = True
        except OSError:
            pass
    return cut


def prune(archive: Path, keep: int = KEEP_FULL) -> int:
    n = 0
    for r in runs(archive)[max(keep, 0):]:
        if not r["dir"].is_symlink() and _trim(r["dir"]):
            n += 1
    return n


def _is_log(name: str) -> bool:
    return name == "progress.md" or name.endswith((".jsonl", ".log"))


def _drop(p: Path) -> bool:
    try:
        if p.is_symlink() or not p.is_dir():
            p.unlink()
        else:
            shutil.rmtree(p)
    except OSError:
        return False
    return True


def _merge(src: Path, dst: Path) -> bool:
    """Put src at dst without following links; True when src is gone afterwards."""
    if not dst.is_symlink() and not dst.exists():
        try:
            shutil.move(str(src), str(dst))
        except OSError:
            return False
        return True
    if src.is_symlink():
        return _drop(src)
    if dst.is_symlink() or src.is_dir() != dst.is_dir():  # the live entry stays; the archived one stays too
        return False
    if src.is_dir() and dst.is_dir():
        try:
            kids = list(src.iterdir())
        except OSError:
            return False
        ok = all([_merge(k, dst / k.name) for k in kids])
        try:
            src.rmdir()
        except OSError:
            return False
        return ok
    if src.is_file() and dst.is_file() and _is_log(src.name):
        tmp = dst.with_name(f".{dst.name}.restore-{os.getpid()}.tmp")
        try:
            old, new = src.read_bytes(), dst.read_bytes()
            tmp.write_bytes(old + (b"" if old.endswith(b"\n") or not old else b"\n") + new)
            os.replace(tmp, dst)
        except OSError:
            tmp.unlink(missing_ok=True)
            return False
    return _drop(src)


def restore(run: Path, sd: Path) -> list[str]:
    """Merge the archive folder `run` back into `sd` (undoes one `orchestrator end`); return the sorted names put back."""
    run, sd = Path(run), Path(sd)
    if not run.is_dir() or run.is_symlink():
        return []
    skip = {MANIFEST, "leftovers", *COPIES}
    try:
        sd.mkdir(parents=True, exist_ok=True)
        entries = [p for p in run.iterdir() if p.name not in skip]
        left = run / "leftovers"
        if left.is_dir() and not left.is_symlink():
            entries += list(left.iterdir())
    except OSError:
        return []
    done = sorted({p.name for p in entries if _merge(p, sd / p.name)})
    try:
        (run / "leftovers").rmdir()
    except OSError:
        pass
    try:
        if all(p.name == MANIFEST or p.name in COPIES for p in run.iterdir()):
            shutil.rmtree(run)
        else:  # a half archive stops counting as a run
            info = read_manifest(run)
            info["reopened"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            info["files"] = sorted(p.name for p in run.iterdir() if p.name != MANIFEST)
            write_manifest(run, info)
    except OSError:
        pass
    return done


def _plan_folders(root: Path) -> list[Path]:
    """Existing plans folders of the checkout: docs/superpowers/plans, docs/plans, then docs/*/plans by name."""
    docs = Path(root) / "docs"
    first = [docs / "superpowers" / "plans", docs / "plans"]
    try:
        rest = sorted(p / "plans" for p in docs.iterdir() if p.is_dir())
    except OSError:
        rest = []
    seen: list[Path] = []
    for p in first + rest:
        if p.is_dir() and p not in seen:
            seen.append(p)
    return seen


def _count_md(d: Path) -> int:
    try:
        return sum(1 for p in d.glob("*.md"))
    except OSError:
        return 0


def plans_dir(root: Path) -> Path:
    """docs/superpowers/plans if a folder, else docs/plans if a folder, else the docs/*/plans folder with the most .md files (ties: name order), else `<root>/docs/plans`; creates nothing."""
    found = _plan_folders(Path(root))
    for d in found[:2]:  # the two named folders keep their priority
        if d in (Path(root) / "docs" / "superpowers" / "plans", Path(root) / "docs" / "plans"):
            return d
    if found:
        return max(found, key=lambda d: (_count_md(d), -found.index(d)))
    return Path(root) / "docs" / "plans"


def _same_bytes(a: Path, b: Path) -> bool:
    try:
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _slug_topic(plan: Path) -> str:
    """Lowercase dash slug (at most 60, cut on a dash) of the plan's first `# ` heading; "" without one."""
    try:
        lines = plan.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    head = next((ln[2:] for ln in lines if ln.startswith("# ")), "")
    folded = unicodedata.normalize("NFKD", head).casefold()
    folded = "".join(c for c in unicodedata.normalize("NFKD", folded) if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(slug) > 60:
        cut = slug[:60]
        slug = cut[:cut.rfind("-")] if slug[60] != "-" and "-" in cut else cut
    return slug.strip("-")


def archive_target(plan: str, sd: str, today: str | None = None) -> tuple[Path | None, str, str]:
    """(folder, stem, "") for the plan's archive; (None, "", reason) when it is not archived. Creates nothing."""
    import autocommit  # lazy: autocommit is a sibling script

    try:
        if not plan or not Path(plan).is_file():
            return None, "", "no plan file"
        src = Path(plan).resolve()
        if autocommit.clean_value(autocommit.header_fields(src).get("archive", "")).lower() == "none":
            return None, "", "plan header **Archive:** none"
        root = Path(sd).resolve().parent
        if src.is_relative_to(root) and ".superlite" not in src.relative_to(root).parts:
            return src.parent, src.stem, ""  # a plan in the checkout keeps its archive beside it
        if not _plan_folders(root):
            return None, "", "no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans)"
        dest = plans_dir(root)
        stem = src.stem
        if not re.match(r"\d{4}-\d{2}-\d{2}-", stem):
            stem = (today or time.strftime("%Y-%m-%d")) + "-" + ((_slug_topic(src) if stem == "plan" else "") or stem)
        base, n = stem, 1
        while (dest / f"{stem}.md").exists() and not _same_bytes(src, dest / f"{stem}.md"):
            n += 1
            stem = f"{base}-{n}"
        return dest, stem, ""
    except (OSError, ValueError):
        return None, "", "plan unreadable"


def keep_in_plans(plan: str, sd: str, today: str | None = None) -> list[str]:
    """Copy the plan, its build report and progress.md into the plans folder; return the paths written."""  # fails open on OSError
    written: list[str] = []
    try:
        sdp = Path(sd)
        if sdp.name != ".superlite":
            return []
        dest, stem, _ = archive_target(plan, sd, today)
        if dest is None:
            return []
        root = sdp.resolve().parent
        src = Path(plan).resolve()
        pairs: list[tuple[Path, str]] = []
        if src.parent != dest.resolve():  # a plan outside the plans folder is copied in
            pairs = [(src, f"{stem}.md"), (src.with_name(src.stem + ".build-report.md"), f"{stem}.build-report.md"),
                     (src.with_name(src.stem + ".build-report.json"), f"{stem}.build-report.json")]
        pairs.append((sdp.resolve() / "progress.md", f"{stem}.progress.md"))
        for s, name in pairs:
            if not s.is_file():
                continue
            shutil.copyfile(s, dest / name)
            written.append((dest / name).resolve().relative_to(root).as_posix())
    except (OSError, ValueError):
        pass
    return written


def keep_followup(sd: str) -> tuple[str, list[str]]:
    """Copy progress.md beside the newest archived run's plan as `<stem>.followup[-N].progress.md`; (plan, [path]) or ("", [])."""  # fails open
    try:
        sdp = Path(sd)
        prog = sdp.resolve() / "progress.md"
        root = sdp.resolve().parent
        if not prog.is_file():
            return "", []
        import autocommit  # lazy: autocommit is a sibling script

        for run in reversed(run_dirs(sdp)):  # newest name first
            plan = str(read_manifest(run).get("plan") or "")
            if not plan:  # an inline run has no plan: look at the next older run
                continue
            src = Path(plan).resolve()
            if (not src.is_file() or not src.is_relative_to(root) or ".superlite" in src.relative_to(root).parts
                    or autocommit.clean_value(autocommit.header_fields(src).get("archive", "")).lower() == "none"):
                return "", []  # the newest planned run decides: never an older one
            n = 1
            while True:
                dest = src.parent / (f"{src.stem}.followup.progress.md" if n == 1 else f"{src.stem}.followup-{n}.progress.md")
                if not dest.exists():
                    shutil.copyfile(prog, dest)
                    break
                if _same_bytes(prog, dest):
                    break
                n += 1
            return plan, [dest.relative_to(root).as_posix()]
    except (OSError, ValueError):
        pass
    return "", []


def _reviewer_stops(path: Path) -> list[dict[str, Any]]:
    """The qualifying final-reviewer stop objects of one jsonl file; invalid or mistyped lines and unreadable files give nothing."""
    out: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.split("\n"):  # splitlines would cut inside a JSON string at U+2028
        if not line:
            continue
        try:
            o = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(o, dict) or o.get("ev") != "stop":
            continue
        typ, t = o.get("type"), o.get("t")
        if not isinstance(o.get("agent_id"), str) or not isinstance(typ, str) or isinstance(t, bool) or not isinstance(t, (int, float)):
            continue
        if typ == "superlite:final-reviewer" or (typ == "fleet:superlite:final-reviewer" and isinstance(o.get("last"), str) and "Verdict:" in o["last"]):
            out.append(o)
    return out


def _dump(rows: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(o, ensure_ascii=False) + "\n" for o in rows)


def _write_kept(dest: Path, old: list[dict[str, Any]], new: list[dict[str, Any]]) -> None:
    """Append new to dest, or rewrite the newest KEEP_REVIEWS rows when over the cap; the caller holds the lock."""
    if len(old) + len(new) > KEEP_REVIEWS:
        rows = sorted(old + new, key=lambda o: o["t"])[-KEEP_REVIEWS:]
        tmp = dest.with_name(dest.name + ".tmp")
        tmp.write_text(_dump(rows), encoding="utf-8")
        os.replace(tmp, dest)
    else:
        with open(dest, "a", encoding="utf-8") as f:
            f.write(_dump(new))


def keep_final_reviews(sd: Path, branch: str = "") -> int:
    """Append the qualifying final-reviewer stops of sd/metrics.jsonl and sd/remote/*/metrics.jsonl that sd/final-reviews.jsonl lacks, each with `branch` (a source `branch` wins); newest KEEP_REVIEWS kept; lines added."""  # fails open
    try:
        sd = Path(sd)
        dest = sd / FINAL_REVIEWS
        key = lambda o: (o.get("agent_id"), o.get("t"), o.get("type"))  # noqa: E731
        cand: list[dict[str, Any]] = []
        for src in [sd / "metrics.jsonl", *sorted(sd.glob("remote/*/metrics.jsonl"))]:
            cand += _reviewer_stops(src)
        if not cand:
            return 0
        with jsonfile.locked(sd / FINAL_LOCK):  # a stable sidecar: the cap rewrite replaces dest's inode
            old = _reviewer_stops(dest)
            seen = {key(o) for o in old}
            new: list[dict[str, Any]] = []
            for o in cand:
                if key(o) not in seen:
                    seen.add(key(o))
                    new.append({**o, "branch": o.get("branch", branch)})
            if not new:
                return 0
            _write_kept(dest, old, new)
        return len(new)
    except (OSError, ValueError):
        return 0


def keep_review(sd: Path, wid: str, verdict: str, branch: str) -> bool:
    """Append one collected-verdict line for fleet worker wid; False on OSError."""
    row = {"ev": "stop", "t": int(time.time() * 1000), "agent_id": wid, "type": "fleet:superlite:final-reviewer", "last": f"Verdict: {verdict} (collected by fleet wait)", "branch": branch}
    try:
        dest = Path(sd) / FINAL_REVIEWS
        with jsonfile.locked(Path(sd) / FINAL_LOCK):
            _write_kept(dest, _reviewer_stops(dest), [row])
        return True
    except OSError:
        return False


def branch_of(sd: Path) -> str:
    """The checked-out branch of the checkout holding sd; "" when detached or unknown."""
    try:
        import state  # lazy: state is a sibling script
        rc, out, _ = worktree.git(state.project(sd), "rev-parse", "--abbrev-ref", "HEAD")  # a private folder takes the launch checkout
    except OSError:
        return ""
    return "" if rc or out == "HEAD" else out
