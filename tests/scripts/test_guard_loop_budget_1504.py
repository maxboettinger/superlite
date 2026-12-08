"""#1504: a long for loop after a `cd` is judged inside the step budget; each unrolled copy judges its own value once."""
import io
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import main  # noqa: E402

SIGHTING = (
    "cd .superlite/fleet/reports; for f in D1 D2 D3 D4 D5 DS1 DS2 DS3 DS4 DS5 DS6 DS7 DS8 DS9 DS10 DS11 DS12 DS13 DS14 DS15 DS16 DS17 DS18 DS19; "
    "do echo \"== $f: $(grep -m1 -i '^Words after' $f.md) | $(grep -m1 -i '^Over target' $f.md)\"; "
    "grep -A3 '\"findings\": \\[{' $f.json 2>/dev/null | head -0; "
    "python3 -c \"import json,sys; d=json.load(open('$f.json')); [print('   F:', x.get('problem','')[:200]) for x in d.get('findings') or []]\" 2>/dev/null; done"
)


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in (".superlite/fleet/reports", "src"):
        (p / d).mkdir(parents=True)
    return str(p)


@pytest.fixture
def steps(monkeypatch):
    count = [0]
    orig = guard_judge._tick

    def tick(ctx):
        count[0] += 1
        orig(ctx)

    monkeypatch.setattr(guard_judge, "_tick", tick)
    return count


def _main(P, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_SECONDS", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    return code, capsys.readouterr().err


def _no_guard_error(tmp_path):  # main exits 0 after an internal error too; a pass must not come from one
    log = tmp_path / "sd" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


def test_sighting_loop_passes(P, tmp_path, monkeypatch, capsys):
    code, err = _main(P, tmp_path, monkeypatch, capsys, SIGHTING)
    assert code == 0, err
    _no_guard_error(tmp_path)


def test_steps_grow_linearly(P, tmp_path, monkeypatch, capsys, steps):
    def count(n):
        words = " ".join(f"w{i}" for i in range(n))
        steps[0] = 0
        code, err = _main(P, tmp_path, monkeypatch, capsys, f'cd .superlite; for f in {words}; do echo "$(grep x $f.md)"; done')
        assert code == 0, err
        _no_guard_error(tmp_path)
        return steps[0]

    four, sixteen = count(4), count(16)
    assert sixteen <= 5 * four, (four, sixteen)


def _text(n):
    unit = "Fix the guard, then rerun: (a) the loop; (b) the \\`sl\\` call, with commas. "
    return (unit * (n // len(unit) + 1))[:n]


@pytest.mark.parametrize("quote", ['"', "'"], ids=["double", "single"])
@pytest.mark.parametrize("opt", ["--text", "--note"])
def test_long_text_is_data(P, tmp_path, monkeypatch, capsys, opt, quote):
    body = _text(20000) if quote == '"' else _text(20000).replace("\\`", "`")
    t0 = time.process_time()
    code, err = _main(P, tmp_path, monkeypatch, capsys, f"sl fleet resume W1 {opt} {quote}{body}{quote} --plan .superlite")
    assert code == 0, err
    assert time.process_time() - t0 < 0.5
    _no_guard_error(tmp_path)


def test_sighting_two_lines_pass(P, tmp_path, monkeypatch, capsys):  # the #1504 payload: the long --text line, then the loop
    first = f'SL=/x/sl; $SL fleet resume W17 --text "{_text(600)}" --plan .superlite 2>&1 | tail -1'
    code, err = _main(P, tmp_path, monkeypatch, capsys, first + "\n" + SIGHTING)
    assert code == 0, err
    _no_guard_error(tmp_path)


def test_text_substitution_judged(P, tmp_path, monkeypatch, capsys):
    code, _ = _main(P, tmp_path, monkeypatch, capsys, 'sl fleet resume W1 --text "a $(rm -rf src) b"')
    assert code == 2


def test_loop_values_still_judged(P, tmp_path, monkeypatch, capsys):
    code, err = _main(P, tmp_path, monkeypatch, capsys, "cd .superlite; for f in a ../src/b; do printf x > $f.md; done")
    assert code == 2
    assert "src/b.md" in err  # the second value is the one that writes project code


@pytest.mark.parametrize("cmd", [
    "d=docs; d=src; for f in a b; do printf x > $d/$f.py; done",
    "d=src; d=.superlite; for f in a b; do printf x > $d/$f.py; done",  # only the earlier value writes project code
])
def test_reassigned_var_combos_kept(P, tmp_path, monkeypatch, capsys, cmd):
    code, err = _main(P, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2
    assert "src/a.py" in err


@pytest.mark.parametrize("cmd", [
    "for f in; do :; done; rm -rf src",
    "E=; for f in $E; do :; done; rm -rf src",
])
def test_empty_word_list_still_judges_the_rest(P, tmp_path, monkeypatch, capsys, cmd):  # a list that expands to nothing is not unrolled, so the walk does not crash and fail open
    code, err = _main(P, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2, err
    _no_guard_error(tmp_path)


def test_nested_same_var_steps_grow_linearly(P, tmp_path, monkeypatch, capsys, steps):  # an inner loop on the outer loop's variable keeps the outer values set aside
    def count(n):
        words = " ".join(f"w{i}" for i in range(n))
        steps[0] = 0
        code, err = _main(P, tmp_path, monkeypatch, capsys, f'for f in {words}; do for f in a b; do echo $f; done; echo "$(grep x $f.md)"; done')
        return steps[0], code, err

    four, sixteen = count(4), count(16)
    assert sixteen[0] <= 5 * four[0], (four[0], sixteen[0])
    assert four[1] == 0 and sixteen[1] == 0, (four[2], sixteen[2])
    _no_guard_error(tmp_path)
