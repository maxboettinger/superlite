"""#987: fleet_roles holds a researcher's Bash command to RESEARCH_BASH and RESEARCH_DENY."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import fleet_roles as fr  # noqa: E402
from helpers.fleet import world  # noqa: E402,F401
from helpers.fleet import fleet_io_world as io_world  # noqa: E402,F401

_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
HEAD = "Blocked: the researcher runs only read-only commands (hooks/researcher-bash, #987): "
LIST = ("Allowed, alone or joined by &&, ||, ;, & or |: git log, git show, git diff, git status, git blame, "
        "git ls-files, git rev-parse, git merge-base, git cat-file, git worktree list, git apply --check, ls, "
        "xcrun simctl list, gh issue view, gh issue list, gh pr view, gh pr list, gh pr diff, gh pr checks, gh run view, "
        "gh run list, gh release view, gh release list, gh repo view, gh search, cd, gh api, grep, git grep, find; "
        "before a git subcommand other than apply --check and grep one of -C <dir>, -c core.quotepath=off or --no-pager; "
        "never --output; git apply --check only with read-only options "
        "(no --apply, --no-check, --build-fake-ancestor, --3way or --reject); gh never with --web or -w; gh api only as "
        "a GET (no -X or --method other than GET, no -f, -F, --field, --raw-field or --input); grep without --filter, "
        "--save-config, --pager, --view, -Q or --query; git grep without -O; find without actions (-exec, -execdir, -ok, "
        "-okdir, -delete, -fprint, -fprint0, -fprintf, -fls); no $(...), backticks, <(...), variables, subshells, "
        "heredocs or redirects into a file (2>/dev/null, 2>&1 and < file are fine).")
TAIL = "A refused command is an answer: say what you could not check and never retry it another way."

ALLOWED = [
    "", "git log", "git log --oneline -5", "git status --short", "git show HEAD~1:docs/hooks.md",
    "git diff main...HEAD -- hooks/", "git log --grep='a|b' -3", "git log -5 2>/dev/null", "git log -5 2>&1",
    "git log -1 &>/dev/null", "git log -1 && git status", "git log -1; ls hooks", "git diff HEAD~1 | git apply --check",
    "git apply --check < x.patch", "ls", "ls -la hooks ~", "ls src/*.py", "xcrun simctl list devices",
    "git worktree list --porcelain", "git cat-file -p HEAD", "git log -1  # why", "git log \\\n -1",
    "git log HEAD@{1}", "git log --oneline -3", "git log -- src/*.py",
    "git apply --check -p1 --stat x.patch", "git apply --check --reverse --whitespace=nowarn x.patch",
    "git apply --check -- --3way.patch",
    "git -C /repo log --oneline -8 -- .github/workflows/ci.yml", "git -C /repo ls-files", "git -C /repo rev-parse HEAD",
    "git -c core.quotepath=off ls-files --error-unmatch docs/hooks.md", "git -C /dev/null status > /dev/null",
    "git --no-pager log -1", "git -C ~/x worktree list", "git -C other log",
    "cd /repo/Packages/PixAppKit && git log --oneline -5", "cd src && ls", "cd",
]

REFUSED = [
    ("touch x", "not on the allowlist: touch x"),
    ("git log -1 && rm -rf src", "not on the allowlist: rm -rf src"),
    ("git log | head -5", "not on the allowlist: head -5"),
    ("git checkout main", "not on the allowlist: git checkout main"),
    ("FOO=1 git log", "not on the allowlist: FOO=1 git log"),
    ("git worktree add x", "not on the allowlist: git worktree add x"),
    ("git apply x.patch", "not on the allowlist: git apply x.patch"),
    ("python3 -c 'print(1)'", "not on the allowlist: python3 -c print(1)"),
    ("git diff --output=x.patch", "writes a file (--output): git diff --output=x.patch"),
    ("git log --output x HEAD", "writes a file (--output): git log --output x HEAD"),
    ("git apply --check --apply x.patch", "applies a patch (--apply): git apply --check --apply x.patch"),
    ('git show "$(rm -rf x)"', "runs a substitution: git show $(rm -rf x)"),
    ("git log `id`", "runs a substitution: git log `id`"),
    ("git diff <(cat a)", "runs a substitution: git diff <(cat a)"),
    ("git log $X", "expands a value: git log $X"),
    ("(git log)", "runs a subshell: (git log)"),
    ("git log <<EOF\nx\nEOF", "reads a heredoc or here-string: git log << EOF"),
    ("git log <<< x", "reads a heredoc or here-string: git log <<< x"),
    ("git diff > x.patch", "redirects into a file: git diff > x.patch"),
    ("git log >> log.txt", "redirects into a file: git log >> log.txt"),
    ("git log >&x.txt", "redirects into a file: git log >& x.txt"),
    ("git log 2>err.txt", "redirects into a file: git log > err.txt"),
    ("ls <> f", "redirects into a file: ls <> f"),
    ("git apply --check --ap x.patch", "applies a patch (--apply): git apply --check --ap x.patch"),
    ("git apply --check --appl=1 x.patch", "applies a patch (--apply): git apply --check --appl=1 x.patch"),
    ("git diff --outp=x", "writes a file (--output): git diff --outp=x"),
    ("git apply --check --build-fake-ancestor=idx x.patch",
     "writes a file (--build-fake-ancestor): git apply --check --build-fake-ancestor=idx x.patch"),
    ("git apply --check --build=idx x.patch", "writes a file (--build-fake-ancestor): git apply --check --build=idx x.patch"),
    ("git apply --check --no-check x.patch", "applies a patch (--no-check): git apply --check --no-check x.patch"),
    ("git apply --check --no-ch x.patch", "applies a patch (--no-check): git apply --check --no-ch x.patch"),
    ("git apply --check --3way x.patch", "git apply option off the read-only list: git apply --check --3way x.patch"),
    ("git apply --check --reject x.patch", "git apply option off the read-only list: git apply --check --reject x.patch"),
    ("git apply --check -Rv x.patch", "git apply option off the read-only list: git apply --check -Rv x.patch"),
    ("git diff *", "expands a value: git diff *"),
    ("git log {--output=x,HEAD}", "expands a value: git log {--output=x,HEAD}"),
    ("git apply --check {--apply,x.patch}", "expands a value: git apply --check {--apply,x.patch}"),
    ('git -C x commit -m "a log b"', "not on the allowlist: git -C x commit -m a log b"),
    ("git -C x commit -m log", "-C takes one word, and no later word may name a git read subcommand: git -C x commit -m log"),
    ("git -C . log -- status", "-C takes one word, and no later word may name a git read subcommand: git -C . log -- status"),
    ("git -C x apply p.diff", "not on the allowlist: git -C x apply p.diff"),
    ("git -C x apply --check p.diff", "not on the allowlist: git -C x apply --check p.diff"),
    ("git -c user.name=x commit -m y", "not on the allowlist: git -c user.name=x commit -m y"),
    ("git -c core.fsmonitor=y status", "not on the allowlist: git -c core.fsmonitor=y status"),
    ("git -C x -c core.fsmonitor=y status", "-C takes one word, and no later word may name a git read subcommand: git -C x -c core.fsmonitor=y status"),
    ("git -C x log --output=f", "writes a file (--output): git -C x log --output=f"),
    ("git --no-pager -C x log", "not on the allowlist: git --no-pager -C x log"),
    ("git --git-dir=.git log", "not on the allowlist: git --git-dir=.git log"),
    ("git -C src/* log", "expands a value: git -C src/* log"),
    ("cd $(pwd)", "runs a substitution: cd $(pwd)"), ('cd "$X"', "expands a value: cd $X"),
    ("cd x > f", "redirects into a file: cd x > f"), ("cd x && rm -rf y", "not on the allowlist: rm -rf y"),
]


def test_judge_stays_linear_on_many_paths():
    import time
    cmd = "git -C . ls-files -- " + " ".join("p%d.py" % i for i in range(2000))
    t0 = time.perf_counter()
    assert fr.research_bash_refusal(cmd) is None
    assert time.perf_counter() - t0 < 0.5


def test_inner_star_takes_one_or_more_words():
    assert fr._matches(["git", "*", "--output*"], ["git", "--output=x"]) is False
    assert fr._matches(["git", "*", "--output*"], ["git", "log", "-p", "--output=x"]) is True
    assert fr._matches(["git", "-C", "*", "log", "*"], ["git", "-C", "x", "log"]) is True
    assert fr._matches(["ls", "*"], ["ls"]) is True


def test_every_dash_c_allow_rule_has_its_one_word_deny_rule():
    dash_c = [r for r in fr.RESEARCH_BASH if r.startswith("Bash(git -C * ")]
    assert len(dash_c) == 20
    for rule in dash_c:
        assert rule.replace("Bash(git -C * ", "Bash(git -C * * ", 1) in fr.RESEARCH_DENY, rule


def payload(command, agent="superlite:researcher", tool="Bash"):
    p = {"session_id": "s1", "tool_name": tool, "tool_input": {"command": command}}
    if agent is not None:
        p["agent_type"] = agent
    return json.dumps(p)


def sl(args, text):
    return subprocess.run([BASH, str(SCRIPTS / "sl"), *args], input=text, capture_output=True, text=True)


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed(command):
    assert fr.research_bash_refusal(command) is None


@pytest.mark.parametrize("command,reason", REFUSED)
def test_refused(command, reason):
    assert fr.research_bash_refusal(command) == reason


def test_lexer_error_refuses(monkeypatch):
    import guard_lex

    def boom(text):
        raise RuntimeError("x")

    monkeypatch.setattr(guard_lex, "split", boom)
    assert fr.research_bash_refusal("git log") == "could not read the command (RuntimeError)"


def test_hook_passes_an_allowed_command():
    assert fr.research_hook(payload("git log -1")) == (0, "")


def test_hook_blocks_with_the_reason_and_the_list():
    code, msg = fr.research_hook(payload("touch x"))
    assert code == 2
    assert msg.splitlines() == [HEAD + "not on the allowlist: touch x.", LIST, TAIL]


@pytest.mark.parametrize("text", [
    payload("rm -rf x", agent="superlite:implementer"),
    payload("rm -rf x", agent=None),
    payload("rm -rf x", agent="researcher"),
    payload("rm -rf x", tool="Read"),
    json.dumps({"agent_type": "superlite:researcher", "tool_name": "Bash", "tool_input": {"command": 5}}),
    json.dumps({"agent_type": "superlite:researcher", "tool_name": "Bash", "tool_input": "rm -rf x"}),
    json.dumps(["superlite:researcher"]),
    '{"agent_type": "superlite:researcher", ',
    "",
])
def test_hook_passes_every_other_payload(text):
    assert fr.research_hook(text) == (0, "")


def test_cli_reads_the_payload_from_stdin():
    r = sl(["fleet_roles", "research-bash"], payload("git diff > x.patch"))
    assert (r.returncode, r.stdout) == (2, "")
    assert r.stderr.splitlines()[0] == HEAD + "redirects into a file: git diff > x.patch."
    ok = sl(["fleet_roles", "research-bash"], payload("git status"))
    assert (ok.returncode, ok.stdout, ok.stderr) == (0, "", "")


def test_cli_without_the_subcommand_is_usage():
    r = sl(["fleet_roles"], "")
    assert r.returncode == 2
    assert "usage: fleet_roles.py research-bash (hook payload on stdin)" in r.stderr


ON_PATH = {"pytest", "hyperfine", "time", "t3", "python3", "xcrun", "gh", "git", "ls", "maxapp", "fakecli"}
CMD_HEAD = "warning: the brief asks for commands a research worker cannot run: "
CMD_TAIL = ("; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
            "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
            "the output file), and put their output, or a file holding it, into the research brief (#1610)")


@pytest.fixture
def which(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in ON_PATH else None)


def cmd_warning(text, sd=None):
    return [w for w in fr.brief_warnings(text, "research", True, sd=sd) if "(#1610)" in w]


@pytest.mark.parametrize("text,cmds", [
    ("Run `gh issue list --state open`, `git grep -n foo`, `pytest -x tests/a.py` and time it with `hyperfine 'sl x'`.",
     ["gh issue list --state open", "git grep -n foo", "pytest -x tests/a.py", "hyperfine 'sl x'"]),
    ("Read `t3 thread list --help`, `t3 workflow show 12 --json` and `time sl fleet status`.",
     ["t3 thread list --help", "t3 workflow show 12 --json", "time sl fleet status"]),
    ("Steps: 1. Run tests/scripts/remote_check.sh on the remote host.", ["tests/scripts/remote_check.sh"]),
    ("Execute the test script scripts/bench.py, then report.", ["scripts/bench.py"]),
    ("```bash\n$ pytest -q\n# a comment\ngit log -1\n```", ["pytest -q", "git log -1"]),
    ("~~~\npytest -q\n~~~", ["pytest -q"]),
    ("```python\nimport os\npytest -q\n```", []),
    ("Run `pytest`.", ["pytest"]),
    ("The `pytest` fixture and `scripts/x.py` file.", []),
    ("Read `skills/x/fleet_roles.py:353`, `brief_warnings`, `Status: DONE`, `--web`, `not on the allowlist`, `f(x)`.", []),
    ("Do not run `pytest -x`; never run scripts/x.sh. No `hyperfine x` either.", []),
    ("Do not edit files; run `pytest -q`.", ["pytest -q"]),
    ("Run `pytest -q` twice: `pytest -q`.", ["pytest -q"]),
    ("an `unclosed span\n```bash\npytest -q", ["pytest -q"]),
    ("Find why the CI run failed in `tests/scripts/test_x.py`.", []),
    ("The run time of `pytest` grew.", []),
    ("Run: `pytest`", ["pytest"]),
    ("Time it with `hyperfine`.", ["hyperfine"]),
])
def test_brief_commands(which, text, cmds):
    assert fr.brief_commands(text) == cmds


def test_command_warning_text(which):
    got = cmd_warning("Run `gh issue list`, `pytest -x tests/a.py` and `hyperfine 'sl x'`.")
    assert got == [CMD_HEAD + "`pytest -x tests/a.py` (not on the allowlist), `hyperfine 'sl x'` (not on the allowlist)" + CMD_TAIL]


def test_command_warning_comes_last(which):
    got = fr.brief_warnings("Use WebSearch, ssh mac2, then run `pytest -q`.", "research", False)
    assert [w[-7:] for w in got] == ["(#1363)", "(#1385)", "(#1610)"]


def test_command_warning_caps_at_five(which):
    text = " ".join("Run `pytest -k t%d`." % i for i in range(7))
    got = cmd_warning(text)
    assert len(got) == 1 and got[0].count("(not on the allowlist)") == 5 and ", and 2 more;" in got[0]


@pytest.mark.parametrize("text", [
    "Run `git log -1`, `ls hooks`, `gh pr view 5` and `git -C /repo show HEAD`.",
    "Run `git show <sha>:docs/x.md` and `git log <base>..HEAD`.",
    "Read `fleet_roles.py` and answer.",
])
def test_no_warning_for_allowed_commands(which, text):
    assert cmd_warning(text) == []


@pytest.mark.parametrize("role", ["implementer", "checker", "writer", "fixer", "lead"])
def test_other_roles_get_no_command_warning(which, role):
    assert [w for w in fr.brief_warnings("Run `pytest -q`.", role, True) if "(#1610)" in w] == []


def test_executable_absolute_path_counts(which, tmp_path):
    tool = tmp_path / "sl"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    assert fr.brief_commands(f"Use `{tool} fleet placement` and `{tmp_path}/notes.md here`.") == [f"{tool} fleet placement"]


def test_copied_standing_note_and_worker_rules_are_skipped(which, tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    rule = "Simulators: run `xcrun simctl erase <udid>` first; copy this sentence into every worker brief."
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Run the unit layer only through `python3 scripts/test_layers.py run unit`.", rule, ""]))
    brief = "\n".join(["Run the unit layer only through `python3 scripts/test_layers.py run unit`.", rule, "Run `pytest -q`."])
    assert "`python3 scripts/test_layers.py run unit`" in cmd_warning(brief)[0]
    got = cmd_warning(brief, sd=sd)
    assert len(got) == 1 and "`pytest -q`" in got[0] and "python3" not in got[0] and "xcrun simctl erase" not in got[0]


def _best_of_3(fn, text):
    import time
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        fn(text)
        best = min(best, time.perf_counter() - t0)
    return best


def _assert_linear(fn, make, n):
    """Growth, not wall time: doubling the input at most triples the time (quadratic work is about 4x)."""
    t1 = _best_of_3(fn, make(n))
    t2 = _best_of_3(fn, make(2 * n))
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)


def test_brief_commands_is_linear():
    _assert_linear(fr.brief_commands, lambda n: "Run `pytest -q x` and read `a.py`. " * n + "\n", 10000)


def test_brief_check_cli_warns_and_skips_the_note(world, capsys, which):
    import backlog_brief as bb
    import fleet
    (world.sd / "briefs").mkdir(exist_ok=True)
    (world.sd / "briefs" / "lead.md").write_text("\n".join([bb.NOTE_HEAD, "    Run `fakecli workflow show 1` first.", ""]))
    b = world.sd / "briefs" / "R1.md"
    b.write_text(f"Output: {world.sd}/briefs/R1-out.md\nRun `fakecli workflow show 1` first.\nRun `fakecli thread list --json`.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    err = capsys.readouterr().err
    assert "(#1610)" in err and "`fakecli thread list --json`" in err and "workflow show" not in err


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


@pytest.mark.parametrize("text,cmds", [
    ("Run `t3 thread list --help` and `t3 workflow show 12 --json`.", ["t3 thread list --help", "t3 workflow show 12 --json"]),
    ("```bash\nt3 thread list\npytest\n```", ["t3 thread list", "pytest"]),
    ("```console\n$ t3 thread list\nthread 1 open\n```", ["t3 thread list"]),
    ("```shell-session\n$ ls\npytest results\n```", ["ls"]),
    ("Read `t3 thread list --help`.", []),
    ("Run `--web` and `f(x)`.", []),
    ("Execute check.sh, then report.", ["check.sh"]),
    ("Run the test script on the remote host.", ["Run the test script"]),
    ("Run the test suite on mxn.", ["Run the test suite"]),
    ("Run the test script tests/x.sh on mxn.", ["tests/x.sh"]),
    ("Run pytest -q tests/a.py and report.", ["pytest -q tests/a.py"]),
    ("Do not run: `pytest -q`.", []),
    ("If no baseline exists, run `pytest -q`.", ["pytest -q"]),
    ("Don't run the tests.", []),
    ("Run the command `t3 thread list`.", ["t3 thread list"]),
    ("Find why the CI run failed in `tests/scripts/test_x.py`.", []),
    ("Run `t3 a`, `t3 b`, `t3 c` and `t3 d`.", ["t3 a", "t3 b", "t3 c", "t3 d"]),
    ("Run `pytest`, `hyperfine` and `make`.", ["pytest", "hyperfine", "make"]),
    ("Do not run `pytest -q`, `hyperfine x` or `make y`.", []),
    ("Do not run `pytest -q`; run `make y`.", ["make y"]),
])
def test_brief_commands_without_path(no_path, text, cmds):
    assert fr.brief_commands(text) == cmds


@pytest.mark.parametrize("cmd", ["git grep -n foo", "grep -rn foo skills", "find . -name x", "gh api repos/o/r"])
def test_hook_only_reads_warn_for_fleet_workers(which, cmd):
    assert cmd_warning(f"Run `{cmd}`.") == [CMD_HEAD + f"`{cmd}` (not on a fleet worker's allowlist)" + CMD_TAIL]


@pytest.mark.parametrize("cmd,why", [
    ("git grep -n foo", "not on a fleet worker's allowlist: git grep -n foo"),
    ("git log -1 && ls", None),
    ("pytest -q", "not on the allowlist: pytest -q"),
    ("git diff > x.patch", "redirects into a file: git diff > x.patch"),
])
def test_fleet_research_refusal(cmd, why):
    assert fr.fleet_research_refusal(cmd) == why


def test_placeholders_stay_quiet_and_redirects_warn(which):
    assert cmd_warning("Run `git show <sha>:docs/x.md` and `git log -- <abs file>`.") == []
    assert "`git log < in.txt > out.txt` (redirects into a file)" in cmd_warning("Run `git log < in.txt > out.txt`.")[0]


def test_rewrapped_note_and_rule_without_suffix_are_skipped(which, tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "briefs" / "lead.md").write_text("\n".join([
        bb.NOTE_HEAD, "    Run the unit layer only through", "    `python3 scripts/test_layers.py run unit`.",
        "Builds: the verdict is `maxapp test x`; copy this sentence into every worker brief.", ""]))
    brief = ("Note: Run the unit layer only through `python3 scripts/test_layers.py run unit`. "
             "Builds: the verdict is `maxapp test x`. Run `pytest -q`.")
    assert "maxapp" in cmd_warning(brief)[0]
    got = cmd_warning(brief, sd=sd)
    assert len(got) == 1 and "`pytest -q`" in got[0] and "python3" not in got[0] and "maxapp" not in got[0]


def test_backtick_runs_stay_linear(which):
    fr.brief_warnings("", "research", True)
    _assert_linear(lambda t: fr.brief_warnings(t, "research", True),
                   lambda n: "`" * n + " pytest -q " + "``" * (n // 2) + "\n", 100000)


def _copied_note_brief(sd):
    import backlog_brief as bb
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / "lead.md").write_text("\n".join([bb.NOTE_HEAD, "    Run `fakecli workflow show 1` first.", ""]))
    b = sd / "briefs" / "R1.md"
    b.write_text(f"Output: {sd}/briefs/R1-out.md\nRun `fakecli workflow show 1` first.\nRun `fakecli thread list --json`.\n")
    return b


def _one_line(err):
    lines = [ln for ln in err.splitlines() if "(#1610)" in ln]
    assert len(lines) == 1 and "`fakecli thread list --json`" in lines[0] and "workflow show" not in lines[0]


def test_spawn_brief_skips_copied_note(world, capsys, monkeypatch, which):
    import fleet
    import fleet_io
    fleet.main(["on"])
    capsys.readouterr()
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    b = _copied_note_brief(world.sd)
    assert fleet.main(["spawn", "--brief", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    _one_line(capsys.readouterr().err)


def test_send_brief_skips_copied_note(io_world, capsys, which):
    import json
    from helpers.fleet import io
    from test_fleet_send_brief_rules_1363 import research
    research(io_world, io_world.proj.resolve() / ".superlite" / "briefs" / "R1-out.md")
    b = _copied_note_brief(io_world.sd)
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    _one_line(capsys.readouterr().err)
    assert json.loads((io_world.sd / "fleet.json").read_text())["workers"]["W1"]["role"] == "research"
