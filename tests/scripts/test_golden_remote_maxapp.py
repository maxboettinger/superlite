# tests/scripts/test_golden_remote_maxapp.py: a remote golden attempt copies test-cmd.json; the CI shim path becomes plain `maxapp`
import json
import os
import subprocess
import sys
from pathlib import Path

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden_remote as gr  # noqa: E402

SRC = Path("/x")
SHIM = "/x/scripts/ci/maxapp"


def cfg(**kw):
    return json.dumps(kw, indent=2).encode("utf-8")


def port(data, src=SRC):
    return gr.portable_test_cmd(data, gr.shim_paths(src))


def test_shim_becomes_bare_maxapp():
    got = port(cfg(test=f"{SHIM} remote --timeout 40 'uv run pytest'"))
    assert json.loads(got) == {"test": "maxapp remote --timeout 40 'uv run pytest'"}


def test_prefix_and_test_file_keep_every_other_byte():
    data = cfg(test=f"LABEL='two words' {SHIM} remote --timeout 40 'uv run pytest'", test_file=f"{SHIM} remote --timeout 40 uv run pytest {{files}}", other=[1, "é"])
    want = data.replace(f"{SHIM} remote".encode(), b"maxapp remote")
    assert port(data) == want
    assert json.loads(port(data))["test"].startswith("LABEL='two words' maxapp remote")


def test_repeated_path_in_an_assignment_keeps_the_label():
    got = json.loads(port(cfg(test=f"LABEL={SHIM} {SHIM} remote 'pytest'")))
    assert got["test"] == f"LABEL={SHIM} maxapp remote 'pytest'"


def test_relative_and_other_checkout_shims_stay():
    for word in ("./scripts/ci/maxapp", "/y/scripts/ci/maxapp"):
        data = cfg(test=f"{word} remote 'pytest'")
        assert port(data) == data


def test_other_maxapp_unchanged():
    for word in ("./tools/maxapp", "/opt/maxapp"):
        data = cfg(test=f"{word} remote --timeout 40 'x'")
        assert port(data) == data


def test_quoted_shim_word_stays():
    data = cfg(test=f"'{SHIM}' remote 'pytest'")
    assert port(data) == data


def test_other_commands_unchanged():
    data = cfg(test="uv run pytest", test_file="uv run pytest {files}", n=3)
    assert port(data) == data


def test_invalid_json_unchanged():
    for data in (b"{not json", b"[1, 2]", b'"x"', b"\xff\xfe"):
        assert port(data) == data


def test_seeded_worktree_uses_main_shim(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "c"], ["worktree", "add", "-q", str(wt)]):
        subprocess.run(["git", "-C", str(main), *args], check=True, capture_output=True, env=env)
    main_shim = str(main.resolve() / "scripts" / "ci" / "maxapp")
    got = json.loads(gr.portable_test_cmd(cfg(test=f"{main_shim} remote 'pytest'"), gr.shim_paths(wt)))
    assert got == {"test": "maxapp remote 'pytest'"}
    third = cfg(test="/y/scripts/ci/maxapp remote 'pytest'")
    assert gr.portable_test_cmd(third, gr.shim_paths(wt)) == third
    own = str(wt / "scripts" / "ci" / "maxapp")
    assert json.loads(gr.portable_test_cmd(cfg(test=f"{own} remote 'x'"), gr.shim_paths(wt))) == {"test": "maxapp remote 'x'"}
