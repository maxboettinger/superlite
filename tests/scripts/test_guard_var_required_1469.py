"""#1469: `${VAR:?}` with a known non-empty value reads like `${VAR}`; the block for a script changed and run in one call names the next call."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import judge, main  # noqa: E402


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("S", raising=False)  # a name in the hook's environment is unknown, not empty


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x\n")
    return str(p)


def run(cmd, P, mode="active"):
    return judge(cmd, P, P, mode)


def _main(P, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    return code, capsys.readouterr().err.splitlines()


FORMS = ["${S:?}", "${S:?no scratch}", "${S:?set S first, e.g. /x/y}"]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("mode", ["active", "human"])
@pytest.mark.parametrize("cmd", [
    'S=/tmp/s; rm -f "FORM"/*',
    'S=/tmp/s; rm -f "FORM"/*; echo backlog.json',
    'S=/tmp/s; rm -rf "FORM/x"',
    "S=/tmp/s; rm -f FORM/x",
    'S=/tmp/s; echo y > "FORM/x"',
    'S=/tmp/s; echo backlog.json > "FORM/x"',
    'S=/tmp/s; cd "FORM" && touch x',
    'S=/tmp/s; D="FORM/d"; touch "$D/x"',
    "S='/tmp/a b'; rm -f \"FORM\"/x",
    'S=.superlite/scratch; echo y > "FORM/x"',
])
def test_known_value_passes(P, cmd, mode, form):
    assert run(cmd.replace("FORM", form), P, mode) is None


@pytest.mark.parametrize("name", ["HOME", "TMPDIR"])
def test_names_the_guard_reads_itself(P, name, monkeypatch):
    monkeypatch.setenv(name, "/tmp/s")
    assert run('rm -f "${NAME:?}"/x.log; echo backlog.json'.replace("NAME", name), P) is None
    monkeypatch.setenv(name, P + "/src")
    assert run('rm -f "${NAME:?}"/a.py'.replace("NAME", name), P).rel == "src/a.py"


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("cmd,kind", [
    ('S=.superlite; rm -f "FORM"/*', "protected"),
    ('S=.superlite; rm -f "FORM"/*; echo backlog.json', "protected"),
    ('S=.superlite; echo x > "FORM/orchestrator.json"', "protected"),
    ('S=src; rm -f "FORM"/*', "code"),
    ('S=src; echo x > "FORM/a.py"', "code"),
    ('S="$CLAUDE_PROJECT_DIR/src"; rm -f "FORM/a.py"', "code"),
    ('S=/tmp; rm -f "FORM/..$CLAUDE_PROJECT_DIR"/src/a.py', "code"),
])
def test_known_value_inside_stays_refused(P, cmd, kind, form):
    v = run(cmd.replace("FORM", form), P)
    plain = run(cmd.replace("FORM", "${S}"), P)
    assert v is not None and v.kind == kind
    assert (v.rel, v.abs) == (plain.rel, plain.abs)


@pytest.mark.parametrize("cmd", [
    'rm -f "FORM"/x',
    "read -r S; rm -f \"FORM\"/x",
    "S=$(pick); rm -f \"FORM\"/x",
    'S=/tmp/s rm -f "FORM"/x',
])
def test_unset_is_unchanged(P, cmd):
    v = run(cmd.replace("FORM", "${S:?}"), P)
    assert v is not None and (v.rel, v.kind, v.word) == ("?", "code", "${S:?}/x")
    v = run(cmd.replace("FORM", "${S:?}") + "; echo backlog.json", P)
    assert v is not None and (v.rel, v.kind, v.word) == ("?", "protected", "${S:?}/x")


def test_unset_glob_is_still_refused(P):
    assert run('rm -f "${S:?}"/*; echo backlog.json', P) is not None
    assert run('rm -f "${S:?}"/*', P) is not None


@pytest.mark.parametrize("assign", ["S=", 'S=""'])
def test_known_empty_is_unchanged(P, assign):
    v = run(assign + '; rm -f "${S:?}"/x', P)
    assert v is not None and (v.rel, v.word) == ("?", "${S:?}/x")


@pytest.mark.parametrize("cmd", [
    'S=/tmp/s; [ -d q ] && S=src; rm -f "${S:?}"/a.py',
    'S=src; if [ -d q ]; then S=/tmp/s; fi; rm -f "${S:?}/a.py"',
    'for S in /tmp/s src; do rm -f "${S:?}/a.py"; done',
])
def test_every_earlier_value_is_judged(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.kind == "code"


@pytest.mark.parametrize("word", [
    "${S:?it's unset}", '${S:?"unset"}', "${S:?a\\}b}", "${S:?$X}", "${S:?`x`}", "${S:?a{b}}", "${S:?${X}}",
    "${S?}", "${S?msg}", "${S:-/tmp/t}", "${S:+/tmp/t}", "${S:=/tmp/t}", "${!S:?}", "${#S:?}",
])
def test_odd_message_stays_unresolved(P, word):
    v = run('S=/tmp/s; echo y > "WORD/x"'.replace("WORD", word), P)
    assert v is not None and v.rel == "?"


def test_message_substitution_is_judged(P):
    v = run('S=/tmp/s; echo "${S:?$(echo x > src/a.py)}"', P)
    assert v is not None and v.rel == "src/a.py"


def test_unquoted_value_that_splits_stays_unresolved(P):
    v = run("S='/tmp/a src'; rm -f ${S:?}/x", P)
    assert v is not None and v.rel == "?"


REWRITE = ("python3 - <<'E'\np = '.superlite/scratch/x.py'\ns = open(p).read()\n"
           "open(p, 'w').write(s.replace('a', 'b'))\nE\n")


@pytest.mark.parametrize("cmd,script", [
    (REWRITE + "python3 .superlite/scratch/x.py", ".superlite/scratch/x.py"),
    (REWRITE.replace("x.py", "x.sh") + "bash .superlite/scratch/x.sh", ".superlite/scratch/x.sh"),
    ("printf 'a' >> .superlite/scratch/x.sh; . .superlite/scratch/x.sh", ".superlite/scratch/x.sh"),
])
@pytest.mark.parametrize("tail", ["", "; echo backlog.json"])
def test_rewritten_script_names_the_next_call(P, tmp_path, monkeypatch, capsys, cmd, script, tail):
    (Path(P) / script).write_text("a = 1\n")
    code, lines = _main(P, tmp_path, monkeypatch, capsys, cmd + tail)
    assert code == 2
    i = lines.index("Unresolved word: " + script + ": this call changed the script")
    assert lines[i - 1] == guard_judge.CHANGED_HINT
    assert lines[i + 1].startswith("Blocked command: ")
    assert guard_judge.UNRESOLVED_HINT not in lines


def test_hint_text():
    h = guard_judge.CHANGED_HINT
    assert "text is unknown" in h and "in the next Bash call" in h and "This call changed the script" in h
    assert "name the path literally" not in h


def test_next_call_passes(P):
    (Path(P) / ".superlite" / "scratch" / "x.py").write_text("print(1)\n")
    assert run(REWRITE, P) is None
    assert run("python3 .superlite/scratch/x.py", P) is None


def test_other_unresolved_hint_is_unchanged(P, tmp_path, monkeypatch, capsys):
    code, lines = _main(P, tmp_path, monkeypatch, capsys, "echo x > $S/f")
    i = lines.index("Unresolved word: $S/f")
    assert code == 2 and lines[i - 1] == guard_judge.UNRESOLVED_HINT


def test_changed_script_by_its_recorded_text_is_still_judged(P):
    good = "cat > .superlite/scratch/x.py <<'E'\nprint(1)\nE\npython3 .superlite/scratch/x.py"
    assert run(good, P) is None
    v = run(good.replace("print(1)", "open('src/a.py', 'w').write('x')"), P)
    assert v is not None and v.rel == "src/a.py"
