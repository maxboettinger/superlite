#!/usr/bin/env python3
"""Runs the unit suite on GitHub Actions instead of on mxn, for `sl run_tests --full`.

`scripts/ci/maxapp` is the shim test-cmd.json names. A plain `remote [--timeout N] SUITE` goes to CI: push the
branch, wait for the run of .github/workflows/ci.yml, print the pytest lines run_tests parses. Everything else, and
every case CI cannot serve, goes to the real maxapp with the same ARGV. No automatic rerun, ever."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, NoReturn

SUITE = "uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4"
JOB = "unit"  # the job id; GitHub names each shard `unit (K/N)` after its matrix value
WORKFLOW = "ci.yml"
APPEAR = 180.0  # seconds to wait for the pushed commit's run to show up
DEADLINE = 1200.0  # seconds from the start until the run must be complete
POLL = 15.0
CALL_TIMEOUT = 60
PUSH_TIMEOUT = 120
SHARDS = 4  # the shard count when no unit job names one
HERE = Path(__file__).resolve().parent
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")  # the timestamp GitHub puts on every log line
HEADER = re.compile(r"^=+ short test summary info =+$")
DETAIL = re.compile(r"^(FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")
GITHUB = re.compile(r"^(?:https://(?:[^@/]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?$")
ORDER = ("failed", "passed", "skipped", "xfailed", "xpassed", "errors")  # pytest's order, without deselected and warnings


class Fallback(Exception):
    """The reason CI cannot serve this run."""


def passthrough(argv: list[str]) -> NoReturn:
    """Replace this process with the first maxapp on PATH outside the shim's own folder."""
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if not folder or Path(folder).resolve() == HERE / "ci":
            continue
        cand = Path(folder) / "maxapp"
        if cand.is_file() and os.access(cand, os.X_OK) and cand.resolve().parent != HERE / "ci":
            os.execv(str(cand), [str(cand), *argv])
    print("ci_suite: no maxapp on PATH outside scripts/ci", file=sys.stderr)
    sys.exit(127)


def fall_back(reason: str, argv: list[str]) -> NoReturn:
    print(f"ci_suite: {reason}; running maxapp on mxn", file=sys.stderr, flush=True)
    passthrough(argv)


def shape(argv: list[str]) -> list[str] | None:
    """The words after `remote [--timeout N]`, or None when ARGV is not that shape."""
    if not argv or argv[0] != "remote":
        return None
    rest = argv[1:]
    if len(rest) >= 2 and rest[0] == "--timeout" and rest[1].isdigit():
        rest = rest[2:]
    return rest


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


def run(cmd: list[str], timeout: float = CALL_TIMEOUT, env: dict[str, str] | None = None) -> str:
    """stdout of a git or gh call; any failure is a Fallback."""
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fallback(f"{' '.join(cmd[:2])} failed ({type(exc).__name__})") from exc
    if res.returncode:
        raise Fallback(f"{cmd[0]} {' '.join(cmd[1:3])} failed ({res.returncode})")
    return res.stdout.decode("utf-8", "replace")


def job_log(repo: str, job_id: object) -> str:
    """A job's log. gh 2.103+ refuses terminal escape sequences unless told otherwise; an older gh has no such flag."""
    cmd = ["gh", "api", f"repos/{repo}/actions/jobs/{job_id}/logs"]
    try:
        res = subprocess.run([*cmd[:2], "--allow-escape-sequences", *cmd[2:]], capture_output=True, timeout=CALL_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fallback(f"gh api failed ({type(exc).__name__})") from exc
    if res.returncode == 0:
        return res.stdout.decode("utf-8", "replace")
    if b"unknown flag" in res.stderr:  # an older gh: retry once without it
        return run(cmd)
    raise Fallback(f"gh api failed ({res.returncode})")


def probe(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """A git call whose exit code is the answer; a hang or a missing binary is a Fallback."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=CALL_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fallback(f"{' '.join(cmd[:2])} failed ({type(exc).__name__})") from exc


def gh_json(cmd: list[str]) -> dict[str, Any]:
    try:
        data = json.loads(run(cmd))
    except ValueError as exc:
        raise Fallback(f"{' '.join(cmd[:3])} gave no JSON") from exc
    if not isinstance(data, dict):
        raise Fallback(f"{' '.join(cmd[:3])} gave no JSON object")
    return data


def clean_log(raw: str) -> list[str]:
    """A job log as plain lines: no BOM, carriage returns, ANSI codes or timestamps."""
    out = []
    for line in raw.replace("\ufeff", "").replace("\r", "").split("\n"):
        out.append(STAMP.sub("", ANSI.sub("", line)).rstrip())
    return out


def shard_result(lines: list[str], pattern: re.Pattern[str]) -> tuple[dict[str, int], float, list[str]] | None:
    """(counts, seconds, detail lines) from the last pytest summary line, or None when the log has none."""
    ends = [i for i, ln in enumerate(lines) if pattern.match(ln.strip())]
    if not ends:
        return None
    end = ends[-1]
    summary = lines[end].strip()
    counts: dict[str, int] = {}
    for num, word in re.findall(r"(\d+) ([a-z]+)", summary.split(" in ")[0]):
        word = "errors" if word == "error" else word
        counts[word] = counts.get(word, 0) + int(num)
    seconds = re.search(r" in (\d+(?:\.\d+)?)(?:s| seconds)", summary)
    detail: list[str] = []
    heads = [i for i in range(end) if HEADER.match(lines[i].strip())]
    if heads and any(counts.get(w) for w in ("failed", "errors", "skipped", "xfailed", "xpassed")):  # a pass-only shard has no block of its own
        detail = [ln.strip() for ln in lines[heads[-1] + 1:end] if DETAIL.match(ln.strip())]
    return counts, float(seconds.group(1)) if seconds else 0.0, detail


def repo_name(url: str) -> str | None:
    m = GITHUB.match(url.strip())
    return str(m.group(1)) if m else None


def report(results: dict[int, tuple[dict[str, int], float, list[str]]], total: int, jobs: dict[int, dict[str, Any]], run_url: str) -> tuple[str, int]:
    """The stdout block and the exit code for a finished run."""
    sums = {w: 0 for w in ORDER}
    bad: list[str] = []
    rest: list[str] = []
    secs = 0.0
    seen: set[str] = set()  # file-level SKIPPED lines already listed: every shard collects the same module-level skip
    for k in range(1, total + 1):
        if k not in results:
            job = jobs.get(k, {})
            why = job.get("conclusion") or job.get("status") or "missing"
            bad.append(f"ERROR ci::{JOB} {k}/{total} - {why}, no pytest summary: {job.get('url') or run_url}")
            sums["errors"] += 1
            continue
        counts, took, detail = results[k]
        job = jobs.get(k, {})
        if job.get("conclusion") not in (None, "", "success") and not counts.get("failed") and not counts.get("errors"):  # a red job with a green summary
            bad.append(f"ERROR ci::{JOB} {k}/{total} - {job['conclusion']} after a green pytest summary: {job.get('url') or run_url}")
            sums["errors"] += 1
        for word in ORDER:
            sums[word] += counts.get(word, 0)
        secs = max(secs, took)
        for ln in detail:
            if ln.startswith("SKIPPED") and "::" not in ln.split(" - ")[0]:
                if ln in seen:
                    sums["skipped"] -= 1
                    continue
                seen.add(ln)
            (bad if ln.startswith(("FAILED", "ERROR")) else rest).append(ln)
    parts = [f"{n} {w[:-1] if w == 'errors' and n == 1 else w}" for w in ORDER if (n := sums[w])]
    line = f"{', '.join(parts) or '0 passed'} in {secs:.2f}s"
    out = "\n".join(["==== short test summary info ====", *bad, *rest, line]) + "\n"
    return out, 1 if sums["failed"] or sums["errors"] else 0


def ci(argv: list[str]) -> int:
    """Serve the suite from GitHub Actions; return the exit code, or raise Fallback."""
    if os.environ.get("SUPERLITE_CI_SUITE") == "off":
        raise Fallback("SUPERLITE_CI_SUITE=off")
    if not shutil.which("gh"):
        raise Fallback("no gh on PATH")
    start = time.monotonic()
    appear, deadline, poll = env_float("SUPERLITE_CI_APPEAR", APPEAR), env_float("SUPERLITE_CI_DEADLINE", DEADLINE), env_float("SUPERLITE_CI_POLL", POLL)
    cur = probe(["git", "symbolic-ref", "-q", "--short", "HEAD"])
    branch = cur.stdout.strip() if cur.returncode == 0 else ""
    if not branch:
        raise Fallback("detached HEAD")
    head = probe(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    default = head.stdout.strip().removeprefix("origin/") if head.returncode == 0 and head.stdout.strip() else "main"
    if branch == default:
        raise Fallback(f"on the default branch {default}")
    if run(["git", "status", "--porcelain", "--untracked-files=normal"]).strip():
        raise Fallback("uncommitted or untracked files")
    sha = run(["git", "rev-parse", "HEAD"]).strip()
    if probe(["git", "cat-file", "-e", f"HEAD:.github/workflows/{WORKFLOW}"]).returncode:
        raise Fallback(f"no .github/workflows/{WORKFLOW} at HEAD")
    urls = [u for u in run(["git", "remote", "get-url", "--push", "--all", "origin"]).splitlines() if u.strip()]
    if len(urls) != 1:  # a second push URL would send the commit somewhere CI does not watch
        raise Fallback(f"origin has {len(urls)} push URLs")
    repo = repo_name(urls[0])
    if not repo:
        raise Fallback("origin is not a github.com repository")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    run(["git", "push", "origin", "--no-follow-tags", f"{sha}:refs/heads/{branch}"], PUSH_TIMEOUT, env)  # never forced
    pushed = time.monotonic()
    found: dict[str, Any] | None = None
    while found is None:
        data = gh_json(["gh", "api", "-X", "GET", f"repos/{repo}/actions/runs", "-f", f"head_sha={sha}", "-f", "event=push", "-f", f"branch={branch}"])
        runs = [r for r in data.get("workflow_runs", []) if str(r.get("path", "")).split("@")[0] == f".github/workflows/{WORKFLOW}"]
        if runs:
            found = max(runs, key=lambda r: (str(r.get("created_at", "")), int(r.get("id", 0))))
        elif time.monotonic() - start > deadline:
            raise Fallback("the CI run did not finish in time")
        elif time.monotonic() - pushed > appear:
            raise Fallback("no CI run appeared")
        else:
            time.sleep(poll)
    view: dict[str, Any] = {}
    while True:
        view = gh_json(["gh", "run", "view", str(found["id"]), "--repo", repo, "--json", "status,conclusion,attempt,jobs,url,headSha"])
        if view.get("status") == "completed":
            break
        if time.monotonic() - start > deadline:
            raise Fallback("the CI run did not finish in time")
        time.sleep(poll)
    print(f"ci_suite: run {view.get('url', '')} attempt {view.get('attempt', '')} sha {view.get('headSha', '')}", file=sys.stderr, flush=True)
    conclusion = view.get("conclusion")
    if conclusion == "cancelled":
        raise Fallback("the CI run was cancelled")
    if conclusion not in ("success", "failure"):
        raise Fallback(f"the CI run ended {conclusion}")
    sys.path.insert(0, str(HERE.parent / "skills" / "subagent-driven-development" / "scripts"))
    import testcmd  # noqa: PLC0415

    jobs: dict[int, dict[str, Any]] = {}
    total = 0
    for job in view.get("jobs", []):
        m = re.fullmatch(rf"{JOB} \((\d+)/(\d+)\)", str(job.get("name", "")))
        if m:
            jobs[int(m.group(1))] = job
            total = max(total, int(m.group(2)))
    total = total or SHARDS
    results: dict[int, tuple[dict[str, int], float, list[str]]] = {}
    for k, job in sorted(jobs.items()):
        raw = job_log(repo, job["databaseId"])
        got = shard_result(clean_log(raw), testcmd.PYTEST_SUMMARY)
        if got and k <= total:
            results[k] = got
    if conclusion == "failure" and not any(c.get("failed") or c.get("errors") for c, _, _ in results.values()):  # a shard whose tests never started is a CI setup failure, not a test result; a shard that reported failing tests keeps the CI verdict
        for k, job in sorted(jobs.items()):
            pytest_step = next((st for st in job.get("steps") or [] if st.get("name") == "pytest"), None)
            if job.get("conclusion") in ("failure", "cancelled", "timed_out") and (not pytest_step or pytest_step.get("conclusion") in (None, "", "skipped")):
                raise Fallback(f"shard {k}/{total} failed before pytest")
    if conclusion == "success" and len(results) < total:  # a version-only run has jobs but no summaries
        raise Fallback("the green CI run has no pytest summary in every shard")
    out, code = report(results, total, jobs, str(view.get("url", "")))
    sys.stdout.write(out)
    sys.stdout.flush()
    return 1 if conclusion != "success" else code


def main(argv: list[str]) -> int:
    words = shape(argv)
    if words is None or words != [SUITE]:
        if words is not None and len(words) == 1:
            print("ci_suite: command differs from SUITE; running maxapp on mxn", file=sys.stderr, flush=True)
        passthrough(argv)
    try:
        return ci(argv)
    except Fallback as exc:
        fall_back(str(exc), argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
