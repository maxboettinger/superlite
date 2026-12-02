from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()


def row(name):
    return next(l for l in TOOLS if l.startswith(f"| `{name}`"))


def test_run_tests_env_remote_1405():
    r = row("run_tests")
    for s in ("as a `K=V ` prefix of its one quoted command word", "`export K=V; ` before a compound command",
              "no command word or several words exit 2", "takes no maxapp test stamp", "`--base-skips` passes it to its base run"):
        assert s in r, s


def test_run_tests_env_verdict_1413():
    r = row("run_tests")
    for s in ("summary mode `env` with an `env` key", "no unit stamp", "no test-summary-full.json",
              "no verified incident", "closes no failure", "`; --env K: not the suite verdict`",
              "`-- ARGS` reach a maxapp remote command inside its one quoted word"):
        assert s in r, s


def test_fleet_rows_1385():
    text = "\n".join(TOOLS)
    for s in ("`fleet wait --pid N`", "pid N exited", "`pid:N`", "`concerns`",
              "DONE_WITH_CONCERNS without concerns", "remote read", "research and checker briefs"):
        assert s in text, s
