"""skills/systematic-debugging/scripts/hitl-loop.template.sh: exit 2 without a terminal; with one, prompts go to
stderr and every captured answer comes back as one KEY=VALUE line on stdout."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "skills" / "systematic-debugging" / "scripts" / "hitl-loop.template.sh"
EDIT_BELOW = "# --- edit below"
EDIT_ABOVE = "# --- edit above"

# the first bash on PATH, plus the one in the system folder: macOS ships bash 3.2, where an empty array under
# `set -u` fails; `which` finds nothing in /bin on Windows, and test_hooks_bash32 bans a literal /bin/bash path
BASHES = list(dict.fromkeys(os.path.realpath(p) for p in (shutil.which("bash"), shutil.which("bash", path="/bin")) if p))

posix_only = pytest.mark.skipif(os.name == "nt", reason="pty is POSIX only")


def run_on_tty(bash, script, answers, timeout=20):
    """Run `script` with a pty as stdin and pipes for stdout and stderr; the answers are typed ahead."""
    import pty
    master, slave = pty.openpty()
    p = None
    try:
        p = subprocess.Popen([bash, str(script)], stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
        os.write(master, "".join(a + "\n" for a in answers).encode())
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out, err
    finally:
        if p is not None and p.poll() is None:
            p.kill()
            p.communicate()
        os.close(master)
        os.close(slave)


def edited_copy(tmp_path, steps):
    """The template with the lines between its two edit markers replaced by `steps`, as the agent edits it."""
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    top = next(i for i, ln in enumerate(lines) if ln.startswith(EDIT_BELOW))
    bottom = next(i for i, ln in enumerate(lines) if ln.startswith(EDIT_ABOVE))
    copy = tmp_path / "hitl-loop.sh"
    copy.write_text("\n".join(lines[:top + 1] + ["", *steps, ""] + lines[bottom:]) + "\n", encoding="utf-8")
    return copy


@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_exits_2_when_stdin_is_not_a_terminal(bash):
    for stdin_kw in ({"stdin": subprocess.DEVNULL}, {"input": "y\n\ny\n"}):
        r = subprocess.run([bash, str(TEMPLATE)], capture_output=True, text=True, timeout=20, **stdin_kw)
        assert r.returncode == 2, stdin_kw
        assert r.stdout == "", stdin_kw
        assert "needs a terminal" in r.stderr, stdin_kw


@posix_only
@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_prints_each_captured_answer_as_key_value_on_stdout(bash):
    code, out, err = run_on_tty(bash, TEMPLATE, ["", "y", "boom"])
    assert code == 0, err
    assert out == "ERRORED=y\nERROR_MSG=boom\n"
    assert ">>> Open the app" in err and "Did it show an error?" in err  # the prompts are on stderr, not stdout


@posix_only
@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_answer_is_printed_back_verbatim(bash):
    answer = r"TypeError: a=1 of 'x' \n  done"
    code, out, err = run_on_tty(bash, TEMPLATE, ["", "", answer])
    assert code == 0, err
    assert out == f"ERRORED=\nERROR_MSG={answer}\n"


@posix_only
@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_a_copy_without_captures_prints_nothing_and_exits_0(bash, tmp_path):
    copy = edited_copy(tmp_path, ['step "Reproduce it."'])
    code, out, err = run_on_tty(bash, copy, [""])
    assert code == 0, err
    assert out == ""
    assert ">>> Reproduce it." in err
