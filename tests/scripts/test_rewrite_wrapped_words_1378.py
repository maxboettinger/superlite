import json

import pytest

from test_rewrite_test_runs import denied, proj, run  # noqa: F401


def configure(proj, test):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": test}))
    return proj


CONFIGS = [
    "maxapp remote --timeout 40 'bun run verify'",
    'maxapp remote --timeout 40 "bun run verify"',
    "maxapp remote 'bun install --frozen-lockfile && bun run verify'",
    "maxapp remote 'cd web; bun run verify'",
    "maxapp remote 'CI=1 bun run verify --ci'",
    "maxapp remote 'bash -lc \"bun run verify\"'",
    "maxapp remote 'bun run verify | tee out.log'",
]


@pytest.mark.parametrize("test", CONFIGS)
@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 30 bun install --frozen-lockfile >/dev/null 2>&1",
    "maxapp remote 'bun install' >/dev/null 2>&1 && maxapp remote 'bunx prettier --check . && bun run typecheck && bun run lint'",
    "maxapp remote 'bun install >/dev/null 2>&1 && bunx prettier --check . && bun run typecheck && bun run lint && bun run docs:check'",
    "until maxapp remote 'bun run typecheck'; do sleep 5; done",
])
def test_call_without_the_test_passes(proj, test, cmd):
    r = run(configure(proj, test), cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


@pytest.mark.parametrize("test", CONFIGS)
@pytest.mark.parametrize("cmd", [
    "maxapp remote 'bun run verify' >/dev/null",
    'maxapp remote --timeout 40 "bun run verify" >/dev/null 2>&1',
    "maxapp remote bun run verify >/dev/null",
    "maxapp remote 'bun install && bun run verify' >/dev/null",
    "until maxapp remote 'bun run verify'; do sleep 5; done",
])
def test_configured_test_hidden_is_denied(proj, test, cmd):
    denied(run(configure(proj, test), cmd))


@pytest.mark.parametrize("cmd,hit", [
    ("maxapp remote bun run verify:docs >/dev/null", False),
    ("maxapp remote bun run verify>/dev/null", True),
    ("maxapp remote 'bun run verify;true' >/dev/null", True),
])
def test_word_boundary(proj, cmd, hit):
    r = run(configure(proj, CONFIGS[0]), cmd)
    if hit:
        denied(r)
    else:
        assert r.returncode == 0 and r.stderr == "", r.stderr


@pytest.mark.parametrize("cmd", ["maxapp remote ./scripts/ci.sh >/dev/null", "maxapp remote ./scripts/ci.sh slow >/dev/null"])
def test_path_word_stands_alone(proj, cmd):
    denied(run(configure(proj, "maxapp remote './scripts/ci.sh fast'"), cmd))


def test_the_issue_call_passes_with_a_known_inner_runner(proj):
    configure(proj, "maxapp remote --timeout 40 'bun install && bun run test'")
    for cmd in ("maxapp remote --timeout 30 bun install >/dev/null 2>&1", "maxapp remote 'bun install' >/dev/null 2>&1 && maxapp remote 'bun run typecheck'"):
        r = run(proj, cmd)
        assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


def test_option_value_before_the_quote_is_not_a_word(proj):
    configure(proj, "maxapp remote --host mxn 'bun run verify'")
    for cmd in ("maxapp remote --host mxn 'bun run verify' >/dev/null", "maxapp remote 'bun run verify' >/dev/null", "maxapp remote --host mxn 'bun run verify' > /dev/null 2>&1"):
        denied(run(proj, cmd))
    r = run(proj, "maxapp remote --host mxn 'bun install' >/dev/null")
    assert r.returncode == 0 and r.stderr == "", r.stderr


def test_quoted_argument_after_the_unquoted_command_keeps_the_command(proj):
    configure(proj, "maxapp remote --timeout 40 bun run verify --grep \"smoke\"")
    denied(run(proj, "maxapp remote bun run verify >/dev/null"))
    configure(proj, "maxapp remote --host mxn 'bun run verify'")
    denied(run(proj, "maxapp remote --host mxn 'bun run verify' >/dev/null"))
