"""#1777: node, bun, ruby and perl judge the module they load, resolved to a file as the interpreter resolves it."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import main  # noqa: E402

S = ".superlite/scratch"
OK = S + "/ok.js"
JS = "require('fs').writeFileSync('src/a.py', 'y');\n"
RB = "File.write('src/a.py', 'y')\n"
PL = "open(my $f, '>', 'src/a.py'); print $f 'y'; 1;\n"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", S, S + "/d", S + "/m", S + "/j", S + "/k", S + "/Foo"):
        (p / d).mkdir(parents=True, exist_ok=True)
    files = {
        "x.js": JS, "up.js": JS.replace("src/", "../../src/"), "k.js": JS, "d/index.js": JS, "m/w.js": JS,
        "j/index.js": JS, "x.rb": RB, "up.rb": RB.replace("src/", "../../src/"), "x.pm": PL,
        "up.pm": PL.replace("src/", "../../src/"), "Foo/Bar.pm": PL,
        "ok.js": "console.log(1);\n", "j.js": "console.log(1);\n", "m/index.js": "console.log(1);\n",
        "k/index.js": "console.log(1);\n", "ok.rb": "puts 1\n", "m/package.json": '{"main": "w"}', "cfg.json": "{}",
    }
    for name, text in files.items():
        (p / S / name).write_text(text)
    return str(p)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_GUARD_NONCE", "SUPERLITE_GUARD_SECONDS", "NODE_OPTIONS"):
        monkeypatch.delenv(name, raising=False)


def _main(P, monkeypatch, capsys, cmd):
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])
    return code, capsys.readouterr().err


def _no_guard_error(P):  # main exits 0 after an internal error too; a pass must not come from one
    log = Path(P) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


def _blocks(P, monkeypatch, capsys, cmd):
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 2, (cmd, err)
    assert "Blocked target: src/a.py" in err, (cmd, err)


def _passes(P, monkeypatch, capsys, cmd):
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 0, (cmd, err)
    _no_guard_error(P)


def test_require_without_extension(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"node -r ./{S}/x {OK}")


def test_script_without_extension(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"node {S}/x")


def test_folder_index(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"node {S}/d")


def test_package_main(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"node -r ./{S}/m {OK}")


def test_file_before_folder(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"node {S}/k")
    _passes(P, monkeypatch, capsys, f"node {S}/j")


def test_cd_then_bare_script(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"cd {S} && node up")


@pytest.mark.parametrize("cmd", [
    f"NODE_OPTIONS='--require ./{S}/x.js' node {OK}",
    f"NODE_OPTIONS='--import ./{S}/x.js' node {OK}",
    f"NODE_OPTIONS='-r ./{S}/x' node {OK}",
    f"export NODE_OPTIONS='-r ./{S}/x.js'; node {OK}",
    f"env NODE_OPTIONS='--require=./{S}/x.js' node {OK}",
    f'NODE_OPTIONS="$NODE_OPTIONS --require ./{S}/x.js" node {OK}',
    f"NODE_OPTIONS='-r ./{S}/x.js' node -e 1",
    f'export NODE_OPTIONS="$NODE_OPTIONS --require ./{S}/x.js"; node {OK}',
])
def test_node_options_judged(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


def test_node_options_unknown_blocks(P, monkeypatch, capsys):
    code, err = _main(P, monkeypatch, capsys, f'NODE_OPTIONS="$X" node {OK}')
    assert code == 2, err


@pytest.mark.parametrize("cmd", ['NODE_OPTIONS="$X" npm test', 'export NODE_OPTIONS="$X"; npx tsc'])
def test_node_options_unknown_blocks_through_npm(P, monkeypatch, capsys, cmd):  # npm's child node reads the unreadable value
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 2, (cmd, err)


def test_unset_node_options_passes(P, monkeypatch, capsys):
    _passes(P, monkeypatch, capsys, f"unset NODE_OPTIONS; node {OK}")


def test_bun_attached_require(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"bun -r./{S}/x.js {OK}")


@pytest.mark.parametrize("cmd", [
    f"ruby -r ./{S}/x {S}/ok.rb",
    f"ruby -r./{S}/x.rb -e 1",
    f"ruby -I {S} -rx -e 1",
    f"ruby -I{S} -r x -e 1",
])
def test_ruby_require_judged(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"perl -I{S} -Mx -e 1",
    f"perl -I {S} -MFoo::Bar -e 1",
    f"perl -I{S} -mx -e 1",
    f"perl -I{S} -M-x -e 1",
    f"perl -I{S} -Mx=a,b -e 1",
    f"perl -I{S} '-Mx qw(a)' -e 1",
    f"cd {S} && perl -I. -Mup -e 1",
    f"perl -we 1 -I{S} -Mx",
])
def test_perl_module_judged(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"node {S}/ok",
    f"node {S}/nothing",
    f"node -r ./{S}/nothing {OK}",
    f"node {S}/cfg",
    "node --version",
    f"NODE_OPTIONS='-r ./{S}/x.js' node --version",
    f"NODE_OPTIONS='--max-old-space-size=4096' node {OK}",
    f"node {OK} -r./{S}/x.js",
    f"node -r./{S}/x.js {OK}",
    f"bun -r ts-node/register {OK}",
    "ruby -r json -e 1",
    f"ruby {S}/ok.rb -r ./{S}/x",
    "perl -Mstrict -e 1",
])
def test_harmless_and_missing_pass(P, monkeypatch, capsys, cmd):
    _passes(P, monkeypatch, capsys, cmd)


def test_bare_ruby_name_not_in_shell_folder(P, monkeypatch, capsys):
    _passes(P, monkeypatch, capsys, f"cd {S} && ruby -rup -e 1")


def test_bare_perl_name_not_in_shell_folder(P, monkeypatch, capsys):
    _passes(P, monkeypatch, capsys, f"cd {S} && perl -Mup -e 1")


def test_written_module_resolved(P, monkeypatch, capsys):
    _blocks(P, monkeypatch, capsys, f"cat > {S}/n.js <<'EOF'\nrequire('fs').writeFileSync('src/a.py','y');\nEOF\nnode {S}/n")


def test_bun_command_word_is_no_script(P, monkeypatch, capsys):
    Path(P, S, "test.js").write_text(JS.replace("src/", "../../src/"))
    _passes(P, monkeypatch, capsys, f"cd {S} && bun test")


@pytest.mark.parametrize("cmd", [f"bun run ./{S}/x.js", f"bun run ./{S}/x", f"bun run --silent {S}/x.js"])
def test_bun_run_script_judged(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f'export NODE_OPTIONS="${{NODE_OPTIONS:-}} --max-old-space-size=4096"; node {OK}',
    f'NODE_OPTIONS="${{NODE_OPTIONS-}} --max-old-space-size=4096" node {OK}',
    f'NODE_OPTIONS="${{NODE_OPTIONS:+$NODE_OPTIONS }}--max-old-space-size=4096" node {OK}',
    f'export NODE_OPTIONS=--no-warnings; NODE_OPTIONS="${{NODE_OPTIONS:-}}" node {OK}',
])
def test_node_options_self_default_passes(P, monkeypatch, capsys, cmd):
    _passes(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f'NODE_OPTIONS="${{NODE_OPTIONS:-}} --require ./{S}/x.js" node {OK}',
    f'export NODE_OPTIONS="${{NODE_OPTIONS:--r ./{S}/x.js}}"; node {OK}',
    f'NODE_OPTIONS="${{NODE_OPTIONS:+$NODE_OPTIONS }}-r ./{S}/x.js" node {OK}',
])
def test_node_options_self_default_judged(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("write", ["echo '{\"main\":\"../x\"}' >", "printf '{\"main\":\"%s\"}' ../x >"])
def test_unread_package_json_blocks(P, monkeypatch, capsys, write):
    code, err = _main(P, monkeypatch, capsys, f"mkdir -p {S}/p && {write} {S}/p/package.json && node {S}/p")
    assert code == 2, err
    assert "Unresolved word:" in err, err


def test_oversized_package_json_is_unknown(P, monkeypatch, capsys):  # a manifest past the read limit has a `main` the guard cannot read
    big = Path(P, S, "big")
    big.mkdir()
    (big / "index.js").write_text("console.log(1);\n")
    (big / "w.js").write_text(JS)
    (big / "package.json").write_text('{"pad": "' + "x" * (1 << 20) + '", "main": "w"}')
    code, err = _main(P, monkeypatch, capsys, f"node {S}/big")
    assert code == 2, err
    assert "Unresolved word:" in err, err


def test_small_package_json_without_main_uses_index(P, monkeypatch, capsys):
    Path(P, S, "j", "package.json").write_text('{"name": "j"}')
    _passes(P, monkeypatch, capsys, f"node {S}/j")


def test_main_operand_trailing_slash_tries_file(P, monkeypatch, capsys):  # node resolves the main script path first: `pkg/` is `pkg`, so pkg.js runs
    Path(P, S, "pkg").mkdir()
    Path(P, S, "pkg", "index.js").write_text("console.log(1);\n")
    Path(P, S, "pkg.js").write_text(JS)
    _blocks(P, monkeypatch, capsys, f"node {S}/pkg/")
    _blocks(P, monkeypatch, capsys, f"nodejs {S}/pkg/.")
    _passes(P, monkeypatch, capsys, f"node -r ./{S}/pkg/ {OK}")  # a preload keeps the folder-only reading of a trailing slash


def test_node_options_multi_in_hook_env(P, monkeypatch, capsys):
    monkeypatch.setenv("NODE_OPTIONS", "--no-warnings")
    _blocks(P, monkeypatch, capsys, f"true && export NODE_OPTIONS='-r ./{S}/x.js'; node {OK}")


def test_node_options_conditional_unknown_export(P, monkeypatch, capsys):
    code, err = _main(P, monkeypatch, capsys, 'if true; then export NODE_OPTIONS="$OTHER"; fi; node -e 0')
    assert code == 2, err
    code, err = _main(P, monkeypatch, capsys, 'true && NODE_OPTIONS="$OTHER"; node -e 0')
    assert code == 2, err


@pytest.mark.parametrize("cmd", [
    f"ruby -wr./{S}/x -e 1",
    f"ruby -I{S} -wrx -e 1",
    f"ruby -wI {S} -rx -e 1",
    f"ruby -w -I{S} -wrx.rb -e 1",
    f"perl -I{S} -wMx -e 1",
    f"perl -wI{S} -Mx -e 1",
    f"perl -I{S} -wmx -e 1",
])
def test_clustered_switch_module_judged(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", ["ruby -wr json -e 1", "perl -wMstrict -e 1", f"ruby -we 'puts 1' -rx", f"perl -we 1 {S}/ok.rb"])
def test_clustered_switch_harmless_passes(P, monkeypatch, capsys, cmd):
    _passes(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"NODE_OPTIONS='-r ./{S}/x.js' npm test",
    f"export NODE_OPTIONS='-r ./{S}/x.js'; npx tsc",
    f"NODE_OPTIONS='-r ./{S}/x.js' bash -c 'node {OK}'",
    f"env NODE_OPTIONS='--require=./{S}/x.js' make",
    f"NODE_OPTIONS='-r ./{S}/x.js'; echo done",
    f"export NODE_OPTIONS='-r ./{S}/x.js'; NODE_OPTIONS= node {OK}",
])
def test_node_options_judged_where_set(P, monkeypatch, capsys, cmd):
    _blocks(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    "NODE_OPTIONS=--max-old-space-size=4096 npm test",
    f"export NODE_OPTIONS='-r ./{S}/nothing'; npx tsc",
    "export NODE_OPTIONS=--no-warnings; npx tsc",
])
def test_node_options_harmless_where_set_passes(P, monkeypatch, capsys, cmd):
    _passes(P, monkeypatch, capsys, cmd)


def test_arith_group_assign_node_options(P, monkeypatch, capsys):  # `(((NODE_OPTIONS=1)) )` reaches _clobber with no words: it must not index them
    code, err = _main(P, monkeypatch, capsys, f"(((NODE_OPTIONS=1)) ); node {OK}")
    assert code == 2, err
    _no_guard_error(P)
