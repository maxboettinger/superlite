import json

import pytest

from test_rewrite_test_runs import denied, proj, run  # noqa: F401

WRAPPED = {
    "test": "maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q'",
    "test_file": "uv run --group dev python -m pytest {files} -q",
}


def configure(proj, test, test_file=None):
    cfg = {"test": test}
    if test_file:
        cfg["test_file"] = test_file
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    return proj


@pytest.fixture
def project(proj):
    return configure(proj, WRAPPED["test"], WRAPPED["test_file"])


@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 30 bun install --frozen-lockfile >/dev/null 2>&1 && bunx tsc -p tsconfig.json",
    "maxapp remote --timeout 30 uv sync >/dev/null",
    "uv run --group dev ruff check . >/dev/null 2>&1",
])
def test_wrapped_install_passes(project, cmd):
    r = run(project, cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q' >/dev/null",
    "maxapp remote --timeout 40 uv run pytest -q >/dev/null 2>&1",
    "maxapp remote 'bun install && bun test' >/dev/null",
    "uv run --group dev python -m pytest tests >/dev/null",
])
def test_wrapped_runner_hidden_denied(project, cmd):
    denied(run(project, cmd))


def test_wrapper_loop(project):
    denied(run(project, "until maxapp remote --timeout 40 'uv run pytest -q'; do sleep 5; done"))
    r = run(project, "until maxapp remote --timeout 30 curl -sf localhost:3000 >/dev/null; do sleep 2; done")
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


def test_unknown_inner_uses_configured_command(proj):
    configure(proj, "maxapp remote --timeout 40 ./scripts/ci.sh")
    denied(run(proj, "maxapp remote ./scripts/ci.sh >/dev/null"))
    r = run(proj, "maxapp remote --timeout 30 bun install >/dev/null")
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


@pytest.mark.parametrize("inner", ["'./scripts/ci.sh'", '"./scripts/ci.sh"'])
def test_quoted_single_word_inner_run_unquoted_denied(proj, inner):
    configure(proj, f"maxapp remote {inner}")
    denied(run(proj, "maxapp remote ./scripts/ci.sh >/dev/null"))


def test_plain_runner_unchanged(proj):
    configure(proj, "./scripts/test.sh -q")
    denied(run(proj, "./scripts/test.sh >/dev/null"))
    configure(proj, "xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16'")
    denied(run(proj, "xcodebuild test -scheme App >/dev/null"))


@pytest.mark.parametrize("cmd", [
    "echo 'x && pytest' >/dev/null",
    "git commit -m 'fix && vitest run' >/dev/null",
])
def test_separator_inside_quotes_is_no_runner(project, cmd):
    r = run(project, cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


def test_cut_quote_rejoined_is_denied(project):
    denied(run(project, "maxapp remote 'bun install && bun test' >/dev/null"))
    denied(run(project, "remote-run exec 'a && npx vitest run >/dev/null'"))
