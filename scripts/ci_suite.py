#!/usr/bin/env python3
"""Runs the unit suite on GitHub Actions instead of on mxn, for `sl run_tests --full`.

`scripts/ci/maxapp` is the shim test-cmd.json names. A plain `remote [--timeout N] SUITE` goes to CI: push the
branch, wait for the run of .github/workflows/ci.yml, print the pytest lines run_tests parses. Everything else, and
every case CI cannot serve, goes to the real maxapp with the same ARGV. No automatic rerun, ever."""
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import Any, NoReturn  # O(1)

SUITE = "uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4"  # O(1)
JOB = "unit"  # O(1) the job id; GitHub names each shard `unit (K/N)` after its matrix value
WORKFLOW = "ci.yml"  # O(1)
APPEAR = 180.0  # O(1) seconds to wait for the pushed commit's run to show up
DEADLINE = 1200.0  # O(1) seconds from the start until the run must be complete
POLL = 15.0  # O(1)
CALL_TIMEOUT = 60  # O(1)
PUSH_TIMEOUT = 120  # O(1)
SHARDS = 4  # O(1) the shard count when no unit job names one
HERE = Path(__file__).resolve().parent  # O(1)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # O(1)
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")  # O(1) the timestamp GitHub puts on every log line
HEADER = re.compile(r"^=+ short test summary info =+$")  # O(1)
DETAIL = re.compile(r"^(FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")  # O(1)
GITHUB = re.compile(r"^(?:https://(?:[^@/]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?$")  # O(1)
ORDER = ("failed", "passed", "skipped", "xfailed", "xpassed", "errors")  # O(1) pytest's order, without deselected and warnings


class Fallback(Exception):  # O(1)
    """The reason CI cannot serve this run."""


def passthrough(argv: list[str]) -> NoReturn:  # O(p)
    """Replace this process with the first maxapp on PATH outside the shim's own folder."""
    for folder in os.environ.get("PATH", "").split(os.pathsep):  # O(p)
        if not folder or Path(folder).resolve() == HERE / "ci":  # O(1)
            continue  # O(1)
        cand = Path(folder) / "maxapp"  # O(1)
        if cand.is_file() and os.access(cand, os.X_OK) and cand.resolve().parent != HERE / "ci":  # O(1)
            os.execv(str(cand), [str(cand), *argv])  # O(1)
    print("ci_suite: no maxapp on PATH outside scripts/ci", file=sys.stderr)  # O(1)
    sys.exit(127)  # O(1)


def fall_back(reason: str, argv: list[str]) -> NoReturn:  # O(p)
    print(f"ci_suite: {reason}; running maxapp on mxn", file=sys.stderr, flush=True)  # O(1)
    passthrough(argv)  # O(p)


def shape(argv: list[str]) -> list[str] | None:  # O(1)
    """The words after `remote [--timeout N]`, or None when ARGV is not that shape."""
    if not argv or argv[0] != "remote":  # O(1)
        return None  # O(1)
    rest = argv[1:]  # O(1)
    if len(rest) >= 2 and rest[0] == "--timeout" and rest[1].isdigit():  # O(1)
        rest = rest[2:]  # O(1)
    return rest  # O(1)


def env_float(name: str, default: float) -> float:  # O(1)
    try:  # O(1)
        return float(os.environ[name])  # O(1)
    except (KeyError, ValueError):  # O(1)
        return default  # O(1)


def run(cmd: list[str], timeout: float = CALL_TIMEOUT, env: dict[str, str] | None = None) -> str:  # O(o)
    """stdout of a git or gh call; any failure is a Fallback."""
    try:  # O(1)
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)  # O(o)
    except (OSError, subprocess.TimeoutExpired) as exc:  # O(1)
        raise Fallback(f"{' '.join(cmd[:2])} failed ({type(exc).__name__})") from exc  # O(1)
    if res.returncode:  # O(1)
        raise Fallback(f"{cmd[0]} {' '.join(cmd[1:3])} failed ({res.returncode})")  # O(1)
    return res.stdout.decode("utf-8", "replace")  # O(o)


def job_log(repo: str, job_id: object) -> str:  # O(o)
    """A job's log. gh 2.103+ refuses terminal escape sequences unless told otherwise; an older gh has no such flag."""
    cmd = ["gh", "api", f"repos/{repo}/actions/jobs/{job_id}/logs"]  # O(1)
    try:  # O(1)
        res = subprocess.run([*cmd[:2], "--allow-escape-sequences", *cmd[2:]], capture_output=True, timeout=CALL_TIMEOUT)  # O(o)
    except (OSError, subprocess.TimeoutExpired) as exc:  # O(1)
        raise Fallback(f"gh api failed ({type(exc).__name__})") from exc  # O(1)
    if res.returncode == 0:  # O(1)
        return res.stdout.decode("utf-8", "replace")  # O(o)
    if b"unknown flag" in res.stderr:  # an older gh: retry once without it | O(1)
        return run(cmd)  # O(o)
    raise Fallback(f"gh api failed ({res.returncode})")  # O(1)


def probe(cmd: list[str]) -> subprocess.CompletedProcess[str]:  # O(o)
    """A git call whose exit code is the answer; a hang or a missing binary is a Fallback."""
    try:  # O(1)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=CALL_TIMEOUT)  # O(o)
    except (OSError, subprocess.TimeoutExpired) as exc:  # O(1)
        raise Fallback(f"{' '.join(cmd[:2])} failed ({type(exc).__name__})") from exc  # O(1)


def gh_json(cmd: list[str]) -> dict[str, Any]:  # O(o)
    try:  # O(1)
        data = json.loads(run(cmd))  # O(o)
    except ValueError as exc:  # O(1)
        raise Fallback(f"{' '.join(cmd[:3])} gave no JSON") from exc  # O(1)
    if not isinstance(data, dict):  # O(1)
        raise Fallback(f"{' '.join(cmd[:3])} gave no JSON object")  # O(1)
    return data  # O(1)


def clean_log(raw: str) -> list[str]:  # O(o)
    """A job log as plain lines: no BOM, carriage returns, ANSI codes or timestamps."""
    out = []  # O(1)
    for line in raw.replace("\ufeff", "").replace("\r", "").split("\n"):  # O(o)
        out.append(STAMP.sub("", ANSI.sub("", line)).rstrip())  # O(w)
    return out  # O(o)


def shard_result(lines: list[str], pattern: re.Pattern[str]) -> tuple[dict[str, int], float, list[str]] | None:  # O(o)
    """(counts, seconds, detail lines) from the last pytest summary line, or None when the log has none."""
    ends = [i for i, ln in enumerate(lines) if pattern.match(ln.strip())]  # O(o)
    if not ends:  # O(1)
        return None  # O(1)
    end = ends[-1]  # O(1)
    summary = lines[end].strip()  # O(1)
    counts: dict[str, int] = {}  # O(1)
    for num, word in re.findall(r"(\d+) ([a-z]+)", summary.split(" in ")[0]):  # O(w)
        word = "errors" if word == "error" else word  # O(1)
        counts[word] = counts.get(word, 0) + int(num)  # O(1)
    seconds = re.search(r" in (\d+(?:\.\d+)?)(?:s| seconds)", summary)  # O(w)
    detail: list[str] = []  # O(1)
    heads = [i for i in range(end) if HEADER.match(lines[i].strip())]  # O(o)
    if heads and any(counts.get(w) for w in ("failed", "errors", "skipped", "xfailed", "xpassed")):  # a pass-only shard has no block of its own | O(1)
        detail = [ln.strip() for ln in lines[heads[-1] + 1:end] if DETAIL.match(ln.strip())]  # O(o)
    return counts, float(seconds.group(1)) if seconds else 0.0, detail  # O(1)


def repo_name(url: str) -> str | None:  # O(1)
    m = GITHUB.match(url.strip())  # O(1)
    return str(m.group(1)) if m else None  # O(1)


def report(results: dict[int, tuple[dict[str, int], float, list[str]]], total: int, jobs: dict[int, dict[str, Any]], run_url: str) -> tuple[str, int]:  # O(o)
    """The stdout block and the exit code for a finished run."""
    sums = {w: 0 for w in ORDER}  # O(1)
    bad: list[str] = []  # O(1)
    rest: list[str] = []  # O(1)
    secs = 0.0  # O(1)
    seen: set[str] = set()  # file-level SKIPPED lines already listed: every shard collects the same module-level skip | O(1)
    for k in range(1, total + 1):  # O(s)
        if k not in results:  # O(1)
            job = jobs.get(k, {})  # O(1)
            why = job.get("conclusion") or job.get("status") or "missing"  # O(1)
            bad.append(f"ERROR ci::{JOB} {k}/{total} - {why}, no pytest summary: {job.get('url') or run_url}")  # O(1)
            sums["errors"] += 1  # O(1)
            continue  # O(1)
        counts, took, detail = results[k]  # O(1)
        job = jobs.get(k, {})  # O(1)
        if job.get("conclusion") not in (None, "", "success") and not counts.get("failed") and not counts.get("errors"):  # a red job with a green summary | O(1)
            bad.append(f"ERROR ci::{JOB} {k}/{total} - {job['conclusion']} after a green pytest summary: {job.get('url') or run_url}")  # O(1)
            sums["errors"] += 1  # O(1)
        for word in ORDER:  # O(1)
            sums[word] += counts.get(word, 0)  # O(1)
        secs = max(secs, took)  # O(1)
        for ln in detail:  # O(d)
            if ln.startswith("SKIPPED") and "::" not in ln.split(" - ")[0]:  # O(w)
                if ln in seen:  # O(1)
                    sums["skipped"] -= 1  # O(1)
                    continue  # O(1)
                seen.add(ln)  # O(1)
            (bad if ln.startswith(("FAILED", "ERROR")) else rest).append(ln)  # O(1)
    parts = [f"{n} {w[:-1] if w == 'errors' and n == 1 else w}" for w in ORDER if (n := sums[w])]  # O(1)
    line = f"{', '.join(parts) or '0 passed'} in {secs:.2f}s"  # O(1)
    out = "\n".join(["==== short test summary info ====", *bad, *rest, line]) + "\n"  # O(o)
    return out, 1 if sums["failed"] or sums["errors"] else 0  # O(1)


def ci(argv: list[str]) -> int:  # O(o)
    """Serve the suite from GitHub Actions; return the exit code, or raise Fallback."""
    if os.environ.get("SUPERLITE_CI_SUITE") == "off":  # O(1)
        raise Fallback("SUPERLITE_CI_SUITE=off")  # O(1)
    if not shutil.which("gh"):  # O(p)
        raise Fallback("no gh on PATH")  # O(p)
    start = time.monotonic()  # O(1)
    appear, deadline, poll = env_float("SUPERLITE_CI_APPEAR", APPEAR), env_float("SUPERLITE_CI_DEADLINE", DEADLINE), env_float("SUPERLITE_CI_POLL", POLL)  # O(1)
    cur = probe(["git", "symbolic-ref", "-q", "--short", "HEAD"])  # O(1)
    branch = cur.stdout.strip() if cur.returncode == 0 else ""  # O(1)
    if not branch:  # O(1)
        raise Fallback("detached HEAD")  # O(1)
    head = probe(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"])  # O(1)
    default = head.stdout.strip().removeprefix("origin/") if head.returncode == 0 and head.stdout.strip() else "main"  # O(1)
    if branch == default:  # O(1)
        raise Fallback(f"on the default branch {default}")  # O(1)
    if run(["git", "status", "--porcelain", "--untracked-files=normal"]).strip():  # O(o)
        raise Fallback("uncommitted or untracked files")  # O(o)
    sha = run(["git", "rev-parse", "HEAD"]).strip()  # O(1)
    if probe(["git", "cat-file", "-e", f"HEAD:.github/workflows/{WORKFLOW}"]).returncode:  # O(1)
        raise Fallback(f"no .github/workflows/{WORKFLOW} at HEAD")  # O(1)
    urls = [u for u in run(["git", "remote", "get-url", "--push", "--all", "origin"]).splitlines() if u.strip()]  # O(u)
    if len(urls) != 1:  # a second push URL would send the commit somewhere CI does not watch | O(1)
        raise Fallback(f"origin has {len(urls)} push URLs")  # O(1)
    repo = repo_name(urls[0])  # O(1)
    if not repo:  # O(1)
        raise Fallback("origin is not a github.com repository")  # O(1)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # O(e)
    run(["git", "push", "origin", "--no-follow-tags", f"{sha}:refs/heads/{branch}"], PUSH_TIMEOUT, env)  # never forced | O(o)
    pushed = time.monotonic()  # O(1)
    found: dict[str, Any] | None = None  # O(1)
    while found is None:  # O(r)
        data = gh_json(["gh", "api", "-X", "GET", f"repos/{repo}/actions/runs", "-f", f"head_sha={sha}", "-f", "event=push", "-f", f"branch={branch}"])  # O(o)
        runs = [r for r in data.get("workflow_runs", []) if str(r.get("path", "")).split("@")[0] == f".github/workflows/{WORKFLOW}"]  # O(r)
        if runs:  # O(1)
            found = max(runs, key=lambda r: (str(r.get("created_at", "")), int(r.get("id", 0))))  # O(r)
        elif time.monotonic() - start > deadline:  # O(1)
            raise Fallback("the CI run did not finish in time")  # O(1)
        elif time.monotonic() - pushed > appear:  # O(1)
            raise Fallback("no CI run appeared")  # O(1)
        else:  # O(1)
            time.sleep(poll)  # O(1)
    view: dict[str, Any] = {}  # O(1)
    while True:  # O(r)
        view = gh_json(["gh", "run", "view", str(found["id"]), "--repo", repo, "--json", "status,conclusion,attempt,jobs,url,headSha"])  # O(o)
        if view.get("status") == "completed":  # O(1)
            break  # O(1)
        if time.monotonic() - start > deadline:  # O(1)
            raise Fallback("the CI run did not finish in time")  # O(1)
        time.sleep(poll)  # O(1)
    print(f"ci_suite: run {view.get('url', '')} attempt {view.get('attempt', '')} sha {view.get('headSha', '')}", file=sys.stderr, flush=True)  # O(1)
    conclusion = view.get("conclusion")  # O(1)
    if conclusion == "cancelled":  # O(1)
        raise Fallback("the CI run was cancelled")  # O(1)
    if conclusion not in ("success", "failure"):  # O(1)
        raise Fallback(f"the CI run ended {conclusion}")  # O(1)
    sys.path.insert(0, str(HERE.parent / "skills" / "subagent-driven-development" / "scripts"))  # O(1)
    import testcmd  # noqa: PLC0415  # O(1)

    jobs: dict[int, dict[str, Any]] = {}  # O(1)
    total = 0  # O(1)
    for job in view.get("jobs", []):  # O(j)
        m = re.fullmatch(rf"{JOB} \((\d+)/(\d+)\)", str(job.get("name", "")))  # O(1)
        if m:  # O(1)
            jobs[int(m.group(1))] = job  # O(1)
            total = max(total, int(m.group(2)))  # O(1)
    total = total or SHARDS  # O(1)
    results: dict[int, tuple[dict[str, int], float, list[str]]] = {}  # O(1)
    for k, job in sorted(jobs.items()):  # O(j)
        raw = job_log(repo, job["databaseId"])  # O(o)
        got = shard_result(clean_log(raw), testcmd.PYTEST_SUMMARY)  # O(o)
        if got and k <= total:  # O(1)
            results[k] = got  # O(1)
    if conclusion == "failure" and not any(c.get("failed") or c.get("errors") for c, _, _ in results.values()):  # a shard whose tests never started is a CI setup failure, not a test result; a shard that reported failing tests keeps the CI verdict | O(j)
        for k, job in sorted(jobs.items()):  # O(j)
            pytest_step = next((st for st in job.get("steps") or [] if st.get("name") == "pytest"), None)  # O(t)
            if job.get("conclusion") in ("failure", "cancelled", "timed_out") and (not pytest_step or pytest_step.get("conclusion") in (None, "", "skipped")):  # O(1)
                raise Fallback(f"shard {k}/{total} failed before pytest")  # O(1)
    if conclusion == "success" and len(results) < total:  # a version-only run has jobs but no summaries | O(1)
        raise Fallback("the green CI run has no pytest summary in every shard")  # O(1)
    out, code = report(results, total, jobs, str(view.get("url", "")))  # O(o)
    sys.stdout.write(out)  # O(o)
    sys.stdout.flush()  # O(1)
    return 1 if conclusion != "success" else code  # O(1)


def main(argv: list[str]) -> int:  # O(o)
    words = shape(argv)  # O(1)
    if words is None or words != [SUITE]:  # O(1)
        if words is not None and len(words) == 1:  # O(1)
            print("ci_suite: command differs from SUITE; running maxapp on mxn", file=sys.stderr, flush=True)  # O(1)
        passthrough(argv)  # O(p)
    try:  # O(1)
        return ci(argv)  # O(o)
    except Fallback as exc:  # O(1)
        fall_back(str(exc), argv)  # O(p)


if __name__ == "__main__":  # O(1)
    sys.exit(main(sys.argv[1:]))  # O(o)
