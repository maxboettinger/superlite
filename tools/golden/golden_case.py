"""Golden case files: list, create and verify golden cases under bench/golden/<id>/case.json (T3)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SIZES = ("small", "typical", "large")
ORDER = {s: i for i, s in enumerate(SIZES)}
REQUIRED = ("id", "size", "topic", "base", "merge", "issues", "test_cmd", "hidden_tests")
TEST_CMD = "uv run --no-project --with pytest python -m pytest -q -p no:cacheprovider"


PRIVATE = (("a home path", re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\Users\\)[\w.-]+")),
           ("a token", re.compile(r"\b(?:gh[pousr]_\w{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{20,}|xox[abp]-[\w-]{10,}|AKIA[0-9A-Z]{16})\b")),
           ("a hostname", re.compile(r"\b[\w]+(?:\.[\w-]+)*\.ts\.net\b|\b[A-Za-z0-9]+-[\w-]*\.(?:local|lan)\b|\b[A-Za-z]+\d[\w-]*\.(?:local|lan)\b", re.I)))


class CaseError(ValueError):
    """A golden case file is missing, malformed or unsafe."""


def private_text(case: dict[str, Any]) -> str | None:
    """The kind of private content (home path, token, hostname) in the case's issues and hidden tests, else None."""
    parts = [x for it in case.get("issues", []) if isinstance(it, dict) for x in (it.get("title"), it.get("body"))]
    parts += [h.get("text") for h in case.get("hidden_tests", []) if isinstance(h, dict)]
    parts.append(case.get("base_patch"))
    for kind, rx in PRIVATE:
        if any(isinstance(t, str) and rx.search(t) for t in parts):
            return kind
    return None


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    try:
        r = subprocess.run(cmd, cwd=None if cwd is None else str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _safe_path(p: object) -> bool:
    if not isinstance(p, str) or not p or p.startswith(("/", "\\")) or "\\" in p or (len(p) > 1 and p[1] == ":"):
        return False
    return ".." not in p.split("/") and "" not in p.split("/")


def _check_patch(f: Path, patch: object) -> None:
    heads = [ln for ln in patch.splitlines() if ln.startswith("diff --git ")] if isinstance(patch, str) else []
    if not heads:
        raise CaseError(f"{f}: base_patch is not a non-empty git diff")
    for ln in heads:
        rest = ln[len("diff --git a/"):] if ln.startswith("diff --git a/") else ""
        half = (len(rest) - 3) // 2  # the two paths around " b/" have equal length
        p = rest[:half] if half > 0 else ""
        if rest != f"{p} b/{p}" or not _safe_path(p):
            raise CaseError(f"{f}: base_patch path unsafe: {ln}")


def load(case_dir: Path) -> dict[str, Any]:
    f = Path(case_dir) / "case.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except OSError as e:
        raise CaseError(f"{f}: {e}") from e
    except ValueError as e:
        raise CaseError(f"{f}: bad JSON: {e}") from e
    if not isinstance(d, dict):
        raise CaseError(f"{f}: not a JSON object")
    for k in REQUIRED:
        if k not in d:
            raise CaseError(f"{f}: missing key {k}")
    if not isinstance(d["topic"], str) or not d["topic"]:  # seal names the batch after it
        raise CaseError(f"{f}: topic is not a non-empty string")
    if not isinstance(d["issues"], list):
        raise CaseError(f"{f}: issues is not a list")
    for it in d["issues"]:  # seal uses the number as a file name
        if (not isinstance(it, dict) or not isinstance(it.get("number"), int) or isinstance(it.get("number"), bool)
                or not isinstance(it.get("title"), str) or not isinstance(it.get("body"), str)):
            raise CaseError(f"{f}: issue entry malformed (needs int number, str title, str body): {it!r}")
    if not isinstance(d["hidden_tests"], list):
        raise CaseError(f"{f}: hidden_tests is not a list")
    for h in d["hidden_tests"]:
        if not isinstance(h, dict) or not isinstance(h.get("text"), str) or not _safe_path(h.get("path")):
            raise CaseError(f"{f}: hidden test path unsafe or entry malformed: {h.get('path') if isinstance(h, dict) else h!r}")
    if "base_patch" in d:
        _check_patch(f, d["base_patch"])
    bad = private_text(d)
    if bad:
        raise CaseError(f"{f}: case text holds {bad}")
    d.setdefault("baseline", {})
    d["dir"] = str(Path(case_dir).resolve())
    return d


def cases(root: Path) -> list[dict[str, Any]]:
    base = Path(root) / "bench" / "golden"
    if not base.is_dir():
        return []
    out = [load(p) for p in base.iterdir() if (p / "case.json").is_file()]
    return sorted(out, key=lambda c: (ORDER.get(c["id"], len(ORDER)), c["id"]))


def _git(root: str | Path, *args: str) -> str:
    rc, out = _run(["git", *args], cwd=root)
    if rc != 0:
        raise CaseError(f"git {' '.join(args)} failed: {out.strip()}")
    return out


def _gh_json(root: str | Path, *args: str) -> dict[str, Any]:
    rc, out = _run(["gh", *args], cwd=root)
    try:
        if rc != 0:
            raise ValueError(out.strip())
        return json.loads(out)
    except ValueError as e:
        raise CaseError(f"gh {' '.join(args[:3])} failed: {e}") from e


def _baseline(root: Path, batch: str | None) -> dict[str, Any]:
    if not batch:
        return {}
    from superlite.metrics import cost as batch_cost
    from superlite.reporting import scoreboard
    rows = [r for r in batch_cost.read_rows(root) if r.get("row") == "batch" and r.get("batch") == batch]
    if not rows:
        raise CaseError(f"no batch row for {batch}")
    lead, wt = rows[-1].get("lead") or {}, rows[-1].get("workers_total") or {}
    lu = float(lead.get("cost_usd", 0) or 0)
    total = None if scoreboard.workers_unmeasured(rows[-1]) else round(lu + float(wt.get("cost_usd", 0) or 0), 6)
    return {"lead_usd": lu, "total_usd": total,
            "lead_turns": int(lead.get("turns", 0) or 0), "wall_min": round(float(lead.get("wall_s", 0) or 0) / 60, 1)}


def make(root: Path, pr: int, case_id: str, size: str, batch: str | None = None) -> Path:
    root = Path(root)
    if size not in SIZES:
        raise CaseError(f"size must be one of {', '.join(SIZES)}, got {size}")
    if not _safe_path(case_id) or "/" in case_id:
        raise CaseError(f"bad case id {case_id!r}")
    view = _gh_json(root, "pr", "view", str(pr), "--json", "mergeCommit,title,closingIssuesReferences")
    merge = (view.get("mergeCommit") or {}).get("oid")
    if not merge:
        raise CaseError(f"PR {pr} has no merge commit")
    base = _git(root, "rev-parse", f"{merge}^1").strip()
    status = _git(root, "diff", "--name-status", base, merge, "--", "tests/")
    paths = [ln.split("\t", 1)[1] for ln in status.splitlines() if ln.startswith("A\t")]
    if not paths:
        raise CaseError(f"PR {pr} adds no test file")
    hidden = [{"path": p, "text": _git(root, "show", f"{merge}:{p}")} for p in paths]
    issues: list[dict[str, Any]] = []
    for ref in view.get("closingIssuesReferences") or []:
        n = ref["number"]
        iv = _gh_json(root, "issue", "view", str(n), "--json", "title,body")
        issues.append({"number": n, "title": iv.get("title", ""), "body": iv.get("body", "")})
    case = {"id": case_id, "size": size, "topic": f"golden-{case_id}", "base": base, "merge": merge, "issues": issues,
            "test_cmd": TEST_CMD, "hidden_tests": hidden, "baseline": _baseline(root, batch)}
    bad = private_text(case)
    if bad:
        raise CaseError(f"case {case_id} refused: its text holds {bad}")
    d = root / "bench" / "golden" / case_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "case.json").write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return d


def tests_green(code: int, out: str) -> bool:  # the one pass check of verify and of a golden run
    passed = re.search(r"(\d+) passed", out)  # a skipped module exits 0 without running a test
    skipped = re.search(r"(\d+) skipped", out)
    return code == 0 and bool(passed) and int(passed.group(1)) > 0 and not (skipped and int(skipped.group(1)) > 0)


def _passes(root: Path, sha: str, case: dict[str, Any]) -> bool:
    tmp = Path(tempfile.mkdtemp(prefix="golden-verify-"))
    try:
        clone = tmp / "clone"
        for cmd in (["git", "clone", "-q", "--no-checkout", str(root), str(clone)], ["git", "checkout", "-q", sha]):
            rc, out = _run(cmd, cwd=clone if cmd[1] == "checkout" else None)
            if rc != 0:
                raise CaseError(f"{' '.join(cmd[:2])} {sha}: {out.strip()}")
        if case.get("base_patch"):
            pf = tmp / "base.patch"
            pf.write_text(case["base_patch"], encoding="utf-8", newline="\n")
            rc, out = _run(["git", "apply", str(pf)], cwd=clone)
            if rc != 0:
                raise CaseError(f"base_patch does not apply at {sha}: {out.strip()}")
        paths: list[str] = []
        for h in case["hidden_tests"]:
            if not _safe_path(h["path"]):
                raise CaseError(f"hidden test path unsafe: {h['path']}")
            f = clone / h["path"]
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(h["text"], encoding="utf-8", newline="\n")
            paths.append(h["path"])
        rc, out = _run([*shlex.split(case["test_cmd"]), *paths], cwd=clone, timeout=900)
        return tests_green(rc, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify(root: Path, case: dict[str, Any]) -> dict[str, bool]:
    return {"base_fails": not _passes(Path(root), case["base"], case), "merge_passes": _passes(Path(root), case["merge"], case)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="golden_case", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--pr", type=int, required=True)
    m.add_argument("--id", required=True)
    m.add_argument("--size", required=True, choices=SIZES)
    m.add_argument("--batch")
    v = sub.add_parser("verify")
    v.add_argument("id", nargs="?")
    sub.add_parser("list")
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346)
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    root = Path(a.root)
    try:
        if a.cmd == "make":
            print(make(root, a.pr, a.id, a.size, a.batch))
            return 0
        cs = cases(root)
        if a.cmd == "list":
            for c in cs:
                print(f"{c['id']}\t{c['size']}")
            return 0
        if a.id:
            cs = [c for c in cs if c["id"] == a.id]
            if not cs:
                print(f"golden_case: no case {a.id}", file=sys.stderr)
                return 2
        bad = 0
        for c in cs:
            r = verify(root, c)
            print(f"{c['id']}\tbase_fails={r['base_fails']}\tmerge_passes={r['merge_passes']}")
            bad += not all(r.values())
        return 1 if bad else 0
    except CaseError as e:
        print(f"golden_case: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
