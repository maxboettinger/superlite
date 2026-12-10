"""B411 pins: docs/tools.md rows state #1323, #1295, #1319 and #1291 as shipped (#1343, #1344)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"


def row(name: str) -> str:
    rows = [r for r in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
            if r.startswith(f"| `{name}` |")]
    assert len(rows) == 1, name
    assert rows[0].count(" | ") == 1 and rows[0].endswith(" |"), name
    return rows[0]


def src(name: str) -> str:
    return (SCRIPTS / name).read_text(encoding="utf-8")


def test_commit_task_probe_hint_1323():
    r = row("commit_task")
    assert "a false positive: sl probe_run" not in r
    assert ("`Tn: probe files committed: F ... (a background probe_run wrote them; only if ruled no defect: "
            "sl probe_run --dismiss ID --plan P; a test for a fixed defect stays)`") in r
    assert "without a `test_probe_*.py` file among F the line ends `(a background probe_run wrote them)` (#1323)" in r
    code = src("../../../src/superlite/workflow/commit_task.py")
    assert "; only if ruled no defect: sl probe_run --dismiss " in code
    assert "; a test for a fixed defect stays" in code and "(a background probe_run wrote them{hint})" in code


def test_autocommit_run_id_and_scoped_clean_1295():
    r = row("autocommit")
    assert ("a run id reads `<plan stem>-<YYYYMMDD>-<8 hex>` (stem `run` without a plan), the hex a sha1 of the "
            "checkout root and the plan path, so checkouts never share refs") in r
    assert ("`clean`, also run at the end of `apply`, deletes only the refs below its own run "
            "(`refs/superlite/<run>/`) whose SHA `.superlite/checkpoints.json` records "
            "(`git update-ref -d <ref> <sha>`, guarded by that old value)") in r
    assert "without a state file it deletes no ref" in r
    assert r.index("there is no `--no-verify`") < r.index("(#1295)") < r.index("is a usage error (exit 2)")
    code = src("../../../src/superlite/gitops/autocommit.py")  # autocommit moved there (W2-B)
    assert "hexdigest()[:8]" in code and 'git("update-ref", "-d", r, sha, check=False)' in code
    assert 'stem = Path(plan).stem if plan else "run"' in code


def test_pt_review_keyword_spans_1319():
    r = row("pt_review")
    assert ("a span made only of modifiers and declaration keywords (`async let`, `static func`, `case let`, "
            "`export default`) declares no name") in r
    assert ("nor do `throws`, `rethrows`, `readonly` and `suspend` after a keyword prefix when they end the span "
            "or only `->` follows (`async throws -> Data`, `public readonly`)") in r
    assert "keeps its name (`func open()`, `var type: String`, `func suspend()`) (#1319))." in r
    assert r.index("a comparison) declare nothing") < r.index("(#1319)") < r.index("The packet diffs")
    assert 'NON_NAME_WORDS = frozenset({"throws", "rethrows", "readonly", "suspend"})' in src("../../../src/superlite/workflow/pt_review.py")


def test_backlog_ship_stuck_stop_1291():
    r = row("backlog_ship")
    assert ("a check run with a conclusion but a status other than `COMPLETED` is stuck and wins over the healthy "
            "wait (#1291): after a `maxapp ship` timeout on an open PR, `merge` and `merge --from-main` stop with "
            "exit 3 `BLOCKED: PR #N stuck check: <name> (status S, conclusion C); rerun: gh run rerun <id> -R <repo>`") in r
    assert "park the batch and release the ship lock, and count neither as a run nor as a wait" in r
    assert "`lock released, B parked: main runs the rerun, then sl backlog ship B merge --from-main`" in r
    assert r.index("is a healthy wait (a `RERUN:` line") < r.index("(#1291)") < r.index("`merge` closes the tracker side")
    code = src("../../../src/superlite/backlog/ship.py")
    for s in ("stuck check", "(status {status}, conclusion {conclusion})", "; rerun: ", "gh run rerun ",
              " on GitHub", " at {url}", "PR #{n} {stuck}",
              "lock released, {bid} parked: main runs the rerun, then sl backlog ship {bid} merge --from-main",
              "run sl backlog ship {bid} merge --from-main again"):
        assert s in code, s
