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
# Complexity notation:
#   R = runs in the archive, F = files in one run
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import sys  # O(1)
import time  # O(1)
import unicodedata  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

HERE = Path(__file__).resolve().parent  # O(1)
if str(HERE) not in sys.path:  # O(1)
    sys.path.insert(0, str(HERE))  # O(1)

import jsonfile  # noqa: E402  | O(1)
import worktree  # noqa: E402  | O(1)

MANIFEST = "run.json"  # O(1)
KEEP_FULL = 30  # O(1)
FINAL_REVIEWS = "final-reviews.jsonl"  # O(1)
KEEP_REVIEWS = 100  # O(1)
FINAL_LOCK = "final-reviews.lock"  # the writers' stable lock file; the data file is replaced atomically at the cap | O(1)
KEEP_ALWAYS = ("run.json", "progress.md", "metrics.jsonl", "incidents.jsonl", "build-report.md",  # O(1)
               "build-report.json")  # O(1)
COPIES = ("plan.md", "build-report.md", "build-report.json")  # O(1)


def archive_dir(sd: Path) -> Path:  # O(1)
    sd = Path(sd)  # O(1)
    start = sd  # O(1)
    while not start.exists() and start.parent != start:  # O(depth)
        start = start.parent  # O(1)
    try:  # O(1)
        rc, out, _ = worktree.git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")  # O(1) + spawn
    except OSError:  # O(1)
        return sd / "runs"  # O(1)
    common = Path(out) if not rc and out else None  # O(1)
    if common is None or common.name != ".git":  # O(1) a bare repo has no main checkout
        return sd / "runs"  # O(1)
    return common.parent.resolve() / ".superlite" / "runs"  # O(1)


def _slug(label: str) -> str:  # O(1)
    return re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-")[:40]  # O(len)


def _make(parent: Path, base: str) -> Path:  # O(1)
    parent.mkdir(parents=True, exist_ok=True)  # O(1)
    n = 1  # O(1)
    while True:  # O(clashes)
        p = parent / (base if n == 1 else f"{base}-{n}")  # O(1)
        try:  # O(1)
            p.mkdir()  # O(1)
            return p  # O(1)
        except FileExistsError:  # O(1)
            n += 1  # O(1)


def new_run(sd: Path, label: str | None = None) -> Path:  # O(1)
    base = time.strftime("%Y%m%d-%H%M%S")  # O(1)
    slug = _slug(label) if label else ""  # O(len)
    if slug:  # O(1)
        base += "-" + slug  # O(1)
    try:  # O(1)
        return _make(archive_dir(sd), base)  # O(clashes)
    except OSError:  # O(1)
        return _make(Path(sd) / "runs", base)  # O(clashes)


def write_manifest(run: Path, info: dict[str, Any]) -> Path:  # O(1)
    p = Path(run) / MANIFEST  # O(1)
    p.write_text(json.dumps(info, indent=2, default=str) + "\n")  # O(size)
    return p  # O(1)


def read_manifest(run: Path) -> dict[str, Any]:  # O(1)
    return jsonfile.read_object(Path(run) / MANIFEST)  # O(size)


def runs(archive: Path) -> list[dict[str, Any]]:  # O(1)
    try:  # O(1)
        dirs = [p for p in Path(archive).iterdir() if p.is_dir()]  # O(R)
    except OSError:  # O(1)
        return []  # O(1)
    out: list[dict[str, Any]] = []  # O(1)
    for p in sorted(dirs, key=lambda q: q.name, reverse=True):  # O(R log R)
        out.append({**read_manifest(p), "id": p.name, "dir": p})  # O(F)
    return out  # O(R)


def _same(a: str | Path, b: str | Path) -> bool:  # O(1)
    try:  # O(1)
        return Path(a).resolve() == Path(b).resolve()  # O(1)
    except (OSError, TypeError, ValueError):  # O(1)
        return False  # O(1)


def run_dirs(sd: Path) -> list[Path]:  # O(R log R)
    sd = Path(sd)  # O(1)
    if not sd.is_dir():  # O(1)
        return []  # O(1)
    found: dict[Path, Path] = {}  # O(1)
    for r in runs(sd / "runs"):  # O(R)
        if r.get("reopened"):  # O(1)
            continue  # O(1)
        if not r.get("worktree") or _same(r["worktree"], sd.parent):  # O(1)
            found[r["dir"].resolve()] = r["dir"]  # O(1)
    for r in runs(archive_dir(sd)):  # O(R)
        if not r.get("reopened") and r.get("worktree") and _same(r["worktree"], sd.parent):  # O(1)
            found.setdefault(r["dir"].resolve(), r["dir"].resolve())  # O(1)
    return sorted(found.values(), key=lambda q: q.name)  # O(R log R)


def _trim(run: Path) -> bool:  # O(1)
    cut = False  # O(1)
    try:  # O(1)
        entries = list(run.iterdir())  # O(F)
    except OSError:  # O(1)
        return False  # O(1)
    for p in entries:  # O(F)
        if p.name in KEEP_ALWAYS or (p.name.startswith("test-summary") and p.suffix == ".json"):  # O(1)
            continue  # O(1)
        try:  # O(1)
            if p.is_symlink() or not p.is_dir():  # O(1)
                p.unlink()  # O(1)
            else:  # O(1)
                shutil.rmtree(p)  # O(size)
            cut = True  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
    return cut  # O(1)


def prune(archive: Path, keep: int = KEEP_FULL) -> int:  # O(1)
    n = 0  # O(1)
    for r in runs(archive)[max(keep, 0):]:  # O(R)
        if not r["dir"].is_symlink() and _trim(r["dir"]):  # O(F)
            n += 1  # O(1)
    return n  # O(1)


def _is_log(name: str) -> bool:  # O(1)
    return name == "progress.md" or name.endswith((".jsonl", ".log"))  # O(1)


def _drop(p: Path) -> bool:  # O(size)
    try:  # O(1)
        if p.is_symlink() or not p.is_dir():  # O(1)
            p.unlink()  # O(1)
        else:  # O(1)
            shutil.rmtree(p)  # O(size)
    except OSError:  # O(1)
        return False  # O(1)
    return True  # O(1)


def _merge(src: Path, dst: Path) -> bool:  # O(size)
    """Put src at dst without following links; True when src is gone afterwards."""  # O(1)
    if not dst.is_symlink() and not dst.exists():  # O(1)
        try:  # O(1)
            shutil.move(str(src), str(dst))  # O(size)
        except OSError:  # O(1)
            return False  # O(1)
        return True  # O(1)
    if src.is_symlink():  # O(1)
        return _drop(src)  # O(1)
    if dst.is_symlink() or src.is_dir() != dst.is_dir():  # O(1) the live entry stays; the archived one stays too
        return False  # O(1)
    if src.is_dir() and dst.is_dir():  # O(1)
        try:  # O(1)
            kids = list(src.iterdir())  # O(F)
        except OSError:  # O(1)
            return False  # O(1)
        ok = all([_merge(k, dst / k.name) for k in kids])  # O(size)
        try:  # O(1)
            src.rmdir()  # O(1)
        except OSError:  # O(1)
            return False  # O(1)
        return ok  # O(1)
    if src.is_file() and dst.is_file() and _is_log(src.name):  # O(1)
        tmp = dst.with_name(f".{dst.name}.restore-{os.getpid()}.tmp")  # O(1)
        try:  # O(1)
            old, new = src.read_bytes(), dst.read_bytes()  # O(size)
            tmp.write_bytes(old + (b"" if old.endswith(b"\n") or not old else b"\n") + new)  # O(size)
            os.replace(tmp, dst)  # O(1)
        except OSError:  # O(1)
            tmp.unlink(missing_ok=True)  # O(1)
            return False  # O(1)
    return _drop(src)  # O(size)


def restore(run: Path, sd: Path) -> list[str]:  # O(size)
    """Merge the archive folder `run` back into `sd` (undoes one `orchestrator end`); return the sorted names put back."""  # O(1)
    run, sd = Path(run), Path(sd)  # O(1)
    if not run.is_dir() or run.is_symlink():  # O(1)
        return []  # O(1)
    skip = {MANIFEST, "leftovers", *COPIES}  # O(1)
    try:  # O(1)
        sd.mkdir(parents=True, exist_ok=True)  # O(1)
        entries = [p for p in run.iterdir() if p.name not in skip]  # O(F)
        left = run / "leftovers"  # O(1)
        if left.is_dir() and not left.is_symlink():  # O(1)
            entries += list(left.iterdir())  # O(F)
    except OSError:  # O(1)
        return []  # O(1)
    done = sorted({p.name for p in entries if _merge(p, sd / p.name)})  # O(size)
    try:  # O(1)
        (run / "leftovers").rmdir()  # O(1)
    except OSError:  # O(1)
        pass  # O(1)
    try:  # O(1)
        if all(p.name == MANIFEST or p.name in COPIES for p in run.iterdir()):  # O(F)
            shutil.rmtree(run)  # O(F)
        else:  # O(1) a half archive stops counting as a run
            info = read_manifest(run)  # O(size)
            info["reopened"] = time.strftime("%Y-%m-%dT%H:%M:%S")  # O(1)
            info["files"] = sorted(p.name for p in run.iterdir() if p.name != MANIFEST)  # O(F log F)
            write_manifest(run, info)  # O(size)
    except OSError:  # O(1)
        pass  # O(1)
    return done  # O(F)


def _plan_folders(root: Path) -> list[Path]:  # O(D)
    """Existing plans folders of the checkout: docs/superpowers/plans, docs/plans, then docs/*/plans by name."""  # O(1)
    docs = Path(root) / "docs"  # O(1)
    first = [docs / "superpowers" / "plans", docs / "plans"]  # O(1)
    try:  # O(1)
        rest = sorted(p / "plans" for p in docs.iterdir() if p.is_dir())  # O(D log D)
    except OSError:  # O(1)
        rest = []  # O(1)
    seen: list[Path] = []  # O(1)
    for p in first + rest:  # O(D)
        if p.is_dir() and p not in seen:  # O(1)
            seen.append(p)  # O(1)
    return seen  # O(D)


def _count_md(d: Path) -> int:  # O(F)
    try:  # O(1)
        return sum(1 for p in d.glob("*.md"))  # O(F)
    except OSError:  # O(1)
        return 0  # O(1)


def plans_dir(root: Path) -> Path:  # O(D*F)
    """docs/superpowers/plans if a folder, else docs/plans if a folder, else the docs/*/plans folder with the most .md files (ties: name order), else `<root>/docs/plans`; creates nothing."""  # O(1)
    found = _plan_folders(Path(root))  # O(D)
    for d in found[:2]:  # O(1) the two named folders keep their priority
        if d in (Path(root) / "docs" / "superpowers" / "plans", Path(root) / "docs" / "plans"):  # O(1)
            return d  # O(1)
    if found:  # O(1)
        return max(found, key=lambda d: (_count_md(d), -found.index(d)))  # O(D*F)
    return Path(root) / "docs" / "plans"  # O(1)


def _same_bytes(a: Path, b: Path) -> bool:  # O(size)
    try:  # O(1)
        return a.read_bytes() == b.read_bytes()  # O(size)
    except OSError:  # O(1)
        return False  # O(1)


def _slug_topic(plan: Path) -> str:  # O(size)
    """Lowercase dash slug (at most 60, cut on a dash) of the plan's first `# ` heading; "" without one."""  # O(1)
    try:  # O(1)
        lines = plan.read_text(encoding="utf-8").splitlines()  # O(size)
    except (OSError, ValueError):  # O(1)
        return ""  # O(1)
    head = next((ln[2:] for ln in lines if ln.startswith("# ")), "")  # O(lines)
    folded = unicodedata.normalize("NFKD", head).casefold()  # O(len)
    folded = "".join(c for c in unicodedata.normalize("NFKD", folded) if not unicodedata.combining(c))  # O(len)
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")  # O(len)
    if len(slug) > 60:  # O(1)
        cut = slug[:60]  # O(1)
        slug = cut[:cut.rfind("-")] if slug[60] != "-" and "-" in cut else cut  # O(1)
    return slug.strip("-")  # O(1)


def archive_target(plan: str, sd: str, today: str | None = None) -> tuple[Path | None, str, str]:  # O(size)
    """(folder, stem, "") for the plan's archive; (None, "", reason) when it is not archived. Creates nothing."""  # O(1)
    import autocommit  # O(1) lazy: autocommit is a sibling script

    try:  # O(1)
        if not plan or not Path(plan).is_file():  # O(1)
            return None, "", "no plan file"  # O(1)
        src = Path(plan).resolve()  # O(1)
        if autocommit.clean_value(autocommit.header_fields(src).get("archive", "")).lower() == "none":  # O(size)
            return None, "", "plan header **Archive:** none"  # O(1)
        root = Path(sd).resolve().parent  # O(1)
        if src.is_relative_to(root) and ".superlite" not in src.relative_to(root).parts:  # O(1)
            return src.parent, src.stem, ""  # O(1) a plan in the checkout keeps its archive beside it
        if not _plan_folders(root):  # O(D)
            return None, "", "no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans)"  # O(1)
        dest = plans_dir(root)  # O(D*F)
        stem = src.stem  # O(1)
        if not re.match(r"\d{4}-\d{2}-\d{2}-", stem):  # O(1)
            stem = (today or time.strftime("%Y-%m-%d")) + "-" + ((_slug_topic(src) if stem == "plan" else "") or stem)  # O(size)
        base, n = stem, 1  # O(1)
        while (dest / f"{stem}.md").exists() and not _same_bytes(src, dest / f"{stem}.md"):  # O(clashes)
            n += 1  # O(1)
            stem = f"{base}-{n}"  # O(1)
        return dest, stem, ""  # O(1)
    except (OSError, ValueError):  # O(1)
        return None, "", "plan unreadable"  # O(1)


def keep_in_plans(plan: str, sd: str, today: str | None = None) -> list[str]:  # O(F)
    """Copy the plan, its build report and progress.md into the plans folder; return the paths written."""  # O(1) fails open on OSError
    written: list[str] = []  # O(1)
    try:  # O(1)
        sdp = Path(sd)  # O(1)
        if sdp.name != ".superlite":  # O(1)
            return []  # O(1)
        dest, stem, _ = archive_target(plan, sd, today)  # O(size)
        if dest is None:  # O(1)
            return []  # O(1)
        root = sdp.resolve().parent  # O(1)
        src = Path(plan).resolve()  # O(1)
        pairs: list[tuple[Path, str]] = []  # O(1)
        if src.parent != dest.resolve():  # O(1) a plan outside the plans folder is copied in
            pairs = [(src, f"{stem}.md"), (src.with_name(src.stem + ".build-report.md"), f"{stem}.build-report.md"),  # O(1)
                     (src.with_name(src.stem + ".build-report.json"), f"{stem}.build-report.json")]  # O(1)
        pairs.append((sdp.resolve() / "progress.md", f"{stem}.progress.md"))  # O(1)
        for s, name in pairs:  # O(1) iterations
            if not s.is_file():  # O(1)
                continue  # O(1)
            shutil.copyfile(s, dest / name)  # O(size)
            written.append((dest / name).resolve().relative_to(root).as_posix())  # O(1)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    return written  # O(F)


def keep_followup(sd: str) -> tuple[str, list[str]]:  # O(R + size)
    """Copy progress.md beside the newest archived run's plan as `<stem>.followup[-N].progress.md`; (plan, [path]) or ("", [])."""  # O(1) fails open
    try:  # O(1)
        sdp = Path(sd)  # O(1)
        prog = sdp.resolve() / "progress.md"  # O(1)
        root = sdp.resolve().parent  # O(1)
        if not prog.is_file():  # O(1)
            return "", []  # O(1)
        import autocommit  # O(1) lazy: autocommit is a sibling script

        for run in reversed(run_dirs(sdp)):  # O(R) newest name first
            plan = str(read_manifest(run).get("plan") or "")  # O(size)
            if not plan:  # O(1) an inline run has no plan: look at the next older run
                continue  # O(1)
            src = Path(plan).resolve()  # O(1)
            if (not src.is_file() or not src.is_relative_to(root) or ".superlite" in src.relative_to(root).parts  # O(1)
                    or autocommit.clean_value(autocommit.header_fields(src).get("archive", "")).lower() == "none"):  # O(size)
                return "", []  # O(1) the newest planned run decides: never an older one
            n = 1  # O(1)
            while True:  # O(clashes)
                dest = src.parent / (f"{src.stem}.followup.progress.md" if n == 1 else f"{src.stem}.followup-{n}.progress.md")  # O(1)
                if not dest.exists():  # O(1)
                    shutil.copyfile(prog, dest)  # O(size)
                    break  # O(1)
                if _same_bytes(prog, dest):  # O(size)
                    break  # O(1)
                n += 1  # O(1)
            return plan, [dest.relative_to(root).as_posix()]  # O(1)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    return "", []  # O(1)


def _reviewer_stops(path: Path) -> list[dict[str, Any]]:  # O(size)
    """The qualifying final-reviewer stop objects of one jsonl file; invalid or mistyped lines and unreadable files give nothing."""  # O(1)
    out: list[dict[str, Any]] = []  # O(1)
    try:  # O(1)
        text = path.read_text(encoding="utf-8", errors="replace")  # O(size)
    except OSError:  # O(1)
        return out  # O(1)
    for line in text.split("\n"):  # splitlines would cut inside a JSON string at U+2028 | O(lines)
        if not line:  # O(1)
            continue  # O(1)
        try:  # O(1)
            o = json.loads(line)  # O(len)
        except (ValueError, RecursionError):  # O(1)
            continue  # O(1)
        if not isinstance(o, dict) or o.get("ev") != "stop":  # O(1)
            continue  # O(1)
        typ, t = o.get("type"), o.get("t")  # O(1)
        if not isinstance(o.get("agent_id"), str) or not isinstance(typ, str) or isinstance(t, bool) or not isinstance(t, (int, float)):  # O(1)
            continue  # O(1)
        if typ == "superlite:final-reviewer" or (typ == "fleet:superlite:final-reviewer" and isinstance(o.get("last"), str) and "Verdict:" in o["last"]):  # O(len)
            out.append(o)  # O(1)
    return out  # O(lines)


def _dump(rows: list[dict[str, Any]]) -> str:  # O(n)
    return "".join(json.dumps(o, ensure_ascii=False) + "\n" for o in rows)  # O(n)


def _write_kept(dest: Path, old: list[dict[str, Any]], new: list[dict[str, Any]]) -> None:  # O(n log n)
    """Append new to dest, or rewrite the newest KEEP_REVIEWS rows when over the cap; the caller holds the lock."""  # O(1)
    if len(old) + len(new) > KEEP_REVIEWS:  # O(1)
        rows = sorted(old + new, key=lambda o: o["t"])[-KEEP_REVIEWS:]  # O(n log n)
        tmp = dest.with_name(dest.name + ".tmp")  # O(1)
        tmp.write_text(_dump(rows), encoding="utf-8")  # O(n)
        os.replace(tmp, dest)  # O(1)
    else:  # O(1)
        with open(dest, "a", encoding="utf-8") as f:  # O(1)
            f.write(_dump(new))  # O(n)


def keep_final_reviews(sd: Path, branch: str = "") -> int:  # O(size)
    """Append the qualifying final-reviewer stops of sd/metrics.jsonl and sd/remote/*/metrics.jsonl that sd/final-reviews.jsonl lacks, each with `branch` (a source `branch` wins); newest KEEP_REVIEWS kept; lines added."""  # O(1) fails open
    try:  # O(1)
        sd = Path(sd)  # O(1)
        dest = sd / FINAL_REVIEWS  # O(1)
        key = lambda o: (o.get("agent_id"), o.get("t"), o.get("type"))  # noqa: E731 | O(1)
        cand: list[dict[str, Any]] = []  # O(1)
        for src in [sd / "metrics.jsonl", *sorted(sd.glob("remote/*/metrics.jsonl"))]:  # O(workers)
            cand += _reviewer_stops(src)  # O(size)
        if not cand:  # O(1)
            return 0  # O(1)
        with jsonfile.locked(sd / FINAL_LOCK):  # a stable sidecar: the cap rewrite replaces dest's inode | O(1)
            old = _reviewer_stops(dest)  # O(size)
            seen = {key(o) for o in old}  # O(size)
            new: list[dict[str, Any]] = []  # O(1)
            for o in cand:  # O(size)
                if key(o) not in seen:  # O(1)
                    seen.add(key(o))  # O(1)
                    new.append({**o, "branch": o.get("branch", branch)})  # O(1)
            if not new:  # O(1)
                return 0  # O(1)
            _write_kept(dest, old, new)  # O(n log n)
        return len(new)  # O(1)
    except (OSError, ValueError):  # O(1)
        return 0  # O(1)


def keep_review(sd: Path, wid: str, verdict: str, branch: str) -> bool:  # O(size)
    """Append one collected-verdict line for fleet worker wid; False on OSError."""  # O(1)
    row = {"ev": "stop", "t": int(time.time() * 1000), "agent_id": wid, "type": "fleet:superlite:final-reviewer", "last": f"Verdict: {verdict} (collected by fleet wait)", "branch": branch}  # O(1)
    try:  # O(1)
        dest = Path(sd) / FINAL_REVIEWS  # O(1)
        with jsonfile.locked(Path(sd) / FINAL_LOCK):  # O(1)
            _write_kept(dest, _reviewer_stops(dest), [row])  # O(n log n)
        return True  # O(1)
    except OSError:  # O(1)
        return False  # O(1)


def branch_of(sd: Path) -> str:  # O(1) git
    """The checked-out branch of the checkout holding sd; "" when detached or unknown."""  # O(1)
    try:  # O(1)
        import state  # O(1) lazy: state is a sibling script
        rc, out, _ = worktree.git(state.project(sd), "rev-parse", "--abbrev-ref", "HEAD")  # a private folder takes the launch checkout | O(1) git
    except OSError:  # O(1)
        return ""  # O(1)
    return "" if rc or out == "HEAD" else out  # O(1)
