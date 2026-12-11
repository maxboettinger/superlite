"""The coordinator guard's judge, called in process: judge.judge(command, cwd, project, mode, sds) returns the first
write the policy denies (a Verdict) or None, and judge.main reads a hook payload and exits 2 to block.

Most cases are rows of one table: a world (a throwaway project), a command and what the judge must say."""
import fnmatch
import io
import json
import re
import signal
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from superlite.guard import files, judge, lex, tools
from superlite.guard.types import Redirect

S = ".superlite/scratch"
UNK = judge.Verdict("?", "?", "code")
GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
SIMPLE = ("src/sub docs/plans docs/x lib .superlite/linux .superlite/fixes .superlite/briefs .superlite/scratch "
          ".superlite/fleet/reports")
TOOLS = {"tools/ok.sh": "echo hi\n", "tools/bad.sh": "rm -rf src\n", "tools/defs.sh": "A=1\nf() { echo hi; }\n# end\n",
         "tools/b.sh": "B=2\n"}
TOOLS_LOCAL = {".superlite/m.py": "print(1)\n", ".superlite/bad.py": "open('src/a.py', 'w').write('x')\n",
               ".superlite/bad.sh": "rm -rf src\n", ".superlite/a/evil.sh": "rm -rf src\n", ".superlite/a/ok.sh": "echo hi\n",
               ".superlite/a/n.md": "# n\n", f"{S}/c0.sh": "echo hi\n", f"{S}/evil.sh": "echo stale\n", f"{S}/run.sh": "echo hi\n",
               ".superlite/b/.keep": ""}
PLAN1 = "# Plan\n\n### T1 a\n**Owns:** src/a.py\n"


def git(p, *a):
    subprocess.run(["git", "-C", str(p), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True,
                   env=GIT_ENV)


def put(root, files_=None, **more):
    for rel, text in {**(files_ or {}), **more}.items():
        f = Path(root) / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


def build(tmp_path, world="p"):
    """A project for one world, as a resolved str. p: plain folders; tools: a git repo with tracked tools/*.sh; plan: a
    git repo on a run with a two-task plan (src/a.swift owned, .build/ ignored)."""
    root = (tmp_path / "p").resolve()
    for d in SIMPLE.split():
        (root / d).mkdir(parents=True, exist_ok=True)
    put(root, {"src/x.py": "x = 1\n", "src/a.py": "x = 1\n"})
    (tmp_path / "out").mkdir(exist_ok=True)
    if world == "tools":
        put(root, TOOLS)
        git(root, "init", "-q")
        git(root, "add", "tools")
        git(root, "commit", "-qm", "init")
        put(root, TOOLS_LOCAL)
    elif world == "plan":
        plan = root / "docs" / "plans" / "plan.md"
        put(root, {"docs/plans/plan.md": "# Plan\n\n### T1 a\n**Owns:** src/a.swift\n\n### T2 b\n**Owns:** src/b.swift\n",
                   "src/a.swift": "x\n", ".gitignore": ".build/\n", ".superlite/pool.json": "{}"})
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        put(root, {".superlite/stable.json": json.dumps({"plan": str(plan), "stable": []})})
    elif world in ("links", "hk"):  # symlinks out of and into the project and its scratch folder (#1262)
        t = (tmp_path / "t").resolve()
        for d in ("s", "a/b", ".superlite/o/u"):
            (t if d[0] != "." else root).joinpath(d).mkdir(parents=True, exist_ok=True)
        for src, link in ((root / "src/sub", t / "s/e"), (t / "a/b", t / "s/f"), (root / "src/sub", root / S / "e"),
                          (t / "a/b", root / S / "f"), (root / ".superlite/o/u", root / S / "g"), (t / "a/b", root / "src/o")):
            os.symlink(src, link)
        if world == "hk":  # a git repo with an ignored build/ and a run plan, so housekeeping can pass a target
            (root / "build" / "sub").mkdir(parents=True)
            put(root, {".gitignore": "build/\n", "plan.md": "# P\n\n### T1 x\n**Owns:** docs/owned.py\n",
                       ".superlite/sd/stable.json": json.dumps({"plan": str(root / "plan.md")})})
            git(root, "init", "-q")
            git(root, "add", "src/a.py", ".gitignore")
            git(root, "commit", "-qm", "i")
            os.symlink(root / "build/sub", root / "src/i")
            os.symlink(root / "build/sub", root / S / "h")
    return str(root)


@pytest.fixture
def P(tmp_path):
    return build(tmp_path)


@pytest.fixture
def proj(tmp_path):
    return build(tmp_path, "tools")


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    for d in ("a/b", "x"):
        (t / d).mkdir(parents=True, exist_ok=True)
    return str(t)


@pytest.fixture(autouse=True)
def _guard_env(monkeypatch):
    monkeypatch.setenv("SUPERLITE_GUARD_SECONDS", "30")  # the judge's wall-clock budget under suite load (#739)
    for var in ("SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_GUARD_NONCE", "CLAUDE_PROJECT_DIR", "SUPERLITE_STATE_DIR", "NODE_OPTIONS"):
        monkeypatch.delenv(var, raising=False)


def fill(cmd, P="", T=""):
    """@P@ the project, @O@ its parent folder, @T@ a folder outside it, @S@ the scratch folder."""
    return cmd.replace("@P@", P).replace("@O@", os.path.dirname(P)).replace("@T@", T).replace("@S@", S)


def jd(P, cmd, mode="active", cwd=None, sd=False, T=""):
    """judge.judge with the project as cwd; sd=True names P/.superlite as the state folder, a str names that one."""
    sds = (fill(sd, P),) if isinstance(sd, str) else (P + "/.superlite",) if sd else ()
    return judge.judge(fill(cmd, P, T), fill(cwd, P) if cwd else P, P, mode, sds)


def check(v, want):
    """want: None passes; "!" any block; UNK; a kind (code, protected, human); a rel (fnmatch with *); or a dict of
    kind / rel / why equal and word~ / why~ contained."""
    if want is None:
        assert v is None, v
        return
    assert v is not None
    if want == "!":
        return
    if isinstance(want, judge.Verdict):
        assert v == want, v
    elif isinstance(want, dict):
        for k, w in want.items():
            got = getattr(v, k.rstrip("~"))
            ok = (w in got) if k.endswith("~") else fnmatch.fnmatchcase(got, w) if k == "rel" else (got == w)
            assert ok, (k, v)
    elif want in ("code", "protected", "human"):
        assert v.kind == want, v
    else:
        assert fnmatch.fnmatchcase(v.rel, want), v


def main(P, cmd, monkeypatch, capsys, sd=None, cwd=None, budget=True):
    """judge.main on one Bash payload: (exit code, stderr lines). A pass must not come from an internal error."""
    if not budget:
        monkeypatch.delenv("SUPERLITE_GUARD_SECONDS", raising=False)
    sd = sd or P + "/.superlite"
    Path(sd).mkdir(parents=True, exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": fill(cmd, P)}, "cwd": str(cwd or P)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    rc = judge.main(["--mode", "active", "--project", P, "--sd", sd])
    lines = capsys.readouterr().err.splitlines()
    if rc == 0:
        log = Path(sd) / "incidents.jsonl"
        rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
        assert not [r for r in rows if r.get("kind") == "guard-error"], rows
    return rc, lines


def steps_counter(monkeypatch):
    count = [0]
    orig = judge._tick

    def tick(ctx):
        count[0] += 1
        orig(ctx)

    monkeypatch.setattr(judge, "_tick", tick)
    return count


def has(lines, want):
    """Each wanted line appears; a trailing * matches a prefix, a leading ! must not appear."""
    for w in want:
        if w.startswith("!"):
            assert w[1:] not in lines, (w, lines)
        elif w.endswith("*"):
            assert any(x.startswith(w[:-1]) for x in lines), (w, lines)
        else:
            assert w in lines, (w, lines)


# The tables. CASES rows: (world, jd's sd or a dict of its options, files written first, command, want); MAIN rows: (world, command,
# exit code, stderr lines) judged with main, world "out" being the plain world with its state folder outside the
# project and the judge's default budget. The table tests sit at the end of the file.
CASES = []
MAIN = []


# --- a heredoc or pipe feeding a block's stdin reaches every sh in its body (#312, #1234) -------------------------
CASES += [("p", False, {}, c, "src/x.py") for c in [
    "while true; do sh; done <<EOF\nrm src/x.py\nEOF", "for v in a; do sh; done <<EOF\nrm src/x.py\nEOF",
    "while true; do sh; done <<< 'rm src/x.py'", "while sh; do :; done <<EOF\nrm src/x.py\nEOF",
    "while true; do source /dev/stdin; done <<EOF\nrm src/x.py\nEOF", "if true; then sh; fi <<EOF\nrm src/x.py\nEOF",
    "case a in a) sh;; esac <<EOF\nrm src/x.py\nEOF", "while true; do for v in a; do sh; done; done <<EOF\nrm src/x.py\nEOF",
    "{ sh; echo; } <<EOF\nrm src/x.py\nEOF", "( sh ) <<EOF\nrm src/x.py\nEOF",
    "while true; do x=$(sh); done <<EOF\nrm src/x.py\nEOF", "while true; do (sh); done <<EOF\nrm src/x.py\nEOF",
    "cat <<EOF | while true; do sh; done\nrm src/x.py\nEOF",
    "cat > .superlite/s.py <<'A'\nimport os; os.remove('src/x.py')\nA\nwhile read l; do python3 .superlite/s.py; done <<EOF\ndata\nEOF",
    "for v in a b; do sh; done <<EOF\nrm src/x.py\nEOF", "while true; do for v in a b; do sh; done; done <<EOF\nrm src/x.py\nEOF",
    "for v in a b; do for w in c d; do sh; done; done <<EOF\nrm src/x.py\nEOF",
    "cat <<EOF | while read l; do for v in a b; do sh; done; done\nrm src/x.py\nEOF",
    "for v in a b; do :; done; { for w in c; do sh; done; } <<EOF\nrm src/x.py\nEOF",
    "{ for v in a b; do sh; done; } <<EOF\nrm src/x.py\nEOF", "for v in a b; do :; done\nfor w in c d; do sh; done <<EOF\nrm src/x.py\nEOF",
]] + [("p", False, {}, c, None) for c in [
    "while read l; do echo \"$l\" >> .superlite/log; done <<EOF\nsrc/x.py\nEOF", "for f in a b; do cat; done <<EOF\nhi\nEOF",
    "while read f; do sh -c 'echo hi'; done <<EOF\nrm src/x.py\nEOF", "while read l; do sh build.sh; done <<EOF\nrm src/x.py\nEOF",
    "{ for v in a b; do echo hi > docs/$v.md; done; } > .superlite/g.log",
]] + [("p", False, {}, "printf 'rm src/x.py\\n' | while true; do sh; done",
       {"rel": "?", "abs": "?", "kind": "code", "word": "program piped into sh"})]
PAD = "x" * 60
LONG = {"for": 'for v in a b; do echo "{p}" > docs/f{i}_$v.md; done\n',
        "while": 'while read l; do echo "$l {p}" >> docs/w{i}.md; done <<EOF\nline {i}\nEOF\n',
        "group": '{{ for v in a; do echo "{p}" > docs/g{i}.md; done; }} > .superlite/g{i}.log\n',
        "nested": 'if true; then for v in a b; do echo "{p}" > docs/n{i}_$v.md; done; fi\n',
        "heredoc": '{{ echo "{p}" > docs/g{i}.md; cat; }} <<EOF\nline {i}\nEOF\n',
        "herestring": '{{ echo "{p}" > docs/h{i}.md; cat; }} <<< "line {i}"\n',
        "loop": '{{ for v in a; do echo "{p}" > docs/l{i}.md; done; }} <<EOF\nline {i}\nEOF\n'}


def long_script(kind, size=200_000):
    out, n, i = [], 0, 0
    while n < size:
        out.append(LONG[kind].format(p=PAD, i=i))
        n, i = n + len(out[-1]), i + 1
    return "".join(out)


@pytest.mark.parametrize("kind", list(LONG))
def test_long_loop_and_group_scripts_are_judged_fast(P, kind):  # #1234, #1249
    t = time.process_time()
    v = jd(P, long_script(kind) + "rm src/x.py")
    assert v is not None and v.rel == "src/x.py", v
    assert time.process_time() - t < 5, kind


# --- a variable brief or scratch name is judged by its folder (#1503) ---------------------------------------------
MAIN += [("p", c, 0, ()) for c in [
    "for t in $(ls x); do printf x > .superlite/briefs/$t.md; done", 'printf x > ".superlite/briefs/fix-sweep-$slug.md"',
    "for t in $(ls x); do cat > .superlite/briefs/$t.md <<'E'\nhi\nE\ndone", "printf x > .superlite/briefs/snip-$t-${k}.md",
    "printf x > .superlite/scratch/$n.py", "printf x > @P@/.superlite/briefs/$t.md",
    "cat > .superlite/scratch/mk.sh <<'E'\nfor t in \"$@\"; do printf x > .superlite/briefs/$t.md; done\nE\nbash .superlite/scratch/mk.sh a b",
    'SL=/x/sl; for f in $(ls x); do $SL findings route --also "$f"; done',
    "cat > .superlite/scratch/mk.py <<'E'\nimport subprocess, sys\nSL = '/x/sl'\n"
    "for p in sys.argv[1:]:\n    subprocess.run([SL, 'fleet', 'spawn', '--brief', p])\nE\npython3 .superlite/scratch/mk.py a",
]] + [("p", c, 2, ()) for c in [
    "printf x > .superlite/$d/x.md", "printf x > .superlite/briefs/$(cat n).md", "printf x > .superlite/briefs/../../src/$t.py",
    "tee .superlite/briefs/$t.md < /dev/null", "printf x > src/$t.py",
]] + [
    ("p", "printf x > .superlite/briefs/$d/x.md", 2,
     ("Unresolved word: .superlite/briefs/$d/x.md", "Blocked command: printf x > .superlite/briefs/$d/x.md")),
    ("p", "printf x > .superlite/other/$s.md", 2, ("Unresolved word: .superlite/other/$s.md", "Blocked command: printf x > .superlite/other/$s.md")),
    ("p", "printf x > .superlite/briefs/$t.md; cat .superlite/orchestrator.json", 2, ("Why protected: the command names a protected file*",)),
    ("p", "cat > .superlite/scratch/mk.py <<'E'\nimport subprocess, sys\nbase = ['/x/sl', 'fleet']\nfor t in sys.argv[1:]:\n"
     "    subprocess.run(base + ['spawn', '--brief', t])\nE\npython3 .superlite/scratch/mk.py a", 2,
     (judge.SUBPROCESS_HINT, "!" + judge.UNRESOLVED_HINT)),
    ("p", "cat > .superlite/scratch/mk.py <<'E'\nimport subprocess, sys\nextra = []\nfor p in sys.argv[1:]:\n    extra += ['--also', p]\n"
     "subprocess.run(['/x/sl', 'findings', 'route'] + extra)\nE\npython3 .superlite/scratch/mk.py a", 2, (judge.SUBPROCESS_HINT,)),
    ("p", "ALSO=$(ls x); eval sl findings route $ALSO", 2, (judge.EVAL_HINT,)),
]


def test_hints_name_the_shapes_the_guard_reads():
    assert "a list name bound once to a literal list counts too" in judge.SUBPROCESS_HINT
    assert "every argument that names code or a write target" in judge.SUBPROCESS_HINT and "is fine" not in judge.SUBPROCESS_HINT
    assert "one `--also PATH` per path" in judge.EVAL_HINT


def test_variable_name_write_changes_a_scratch_script(P, monkeypatch, capsys):  # B464: a `?` name may be the script
    put(P, {f"{S}/x.sh": "echo hi\n"})
    rc, lines = main(P, "printf 'rm -rf src' > .superlite/scratch/$n.sh; bash .superlite/scratch/x.sh", monkeypatch, capsys)
    assert rc == 2 and judge.CHANGED_HINT in lines and "Unresolved word: .superlite/scratch/x.sh" + judge.CHANGED in lines


def test_eval_capture_keeps_the_also_hint(P, monkeypatch, capsys):
    rc, lines = main(P, "ALSO=$(sl findings route x --plan .superlite); eval sl findings route $ALSO", monkeypatch, capsys)
    err = "\n".join(lines)
    assert rc == 2 and tools.ROUTE_CAPTURE_HINT in err
    assert "For several paths, write one `--also PATH` per path in the command." in err


# --- a variable build-log target: git-ignored values pass, others name the cause (#1070) -------------------------
CASES += [("plan", True, {}, c, None) for c in [
    'LOG=.build/ios-test.log; maxapp test > "$LOG" 2>&1; tail -5 "$LOG"', "B=b66; maxapp smoke > .build/smoke-$B.log 2>&1",
    "for n in 1 2; do maxapp test > .build/smoke-$n.log 2>&1; done", "maxapp test > .build/ios-test.log 2>&1",
]] + [("plan", True, {}, 'LOG=src/x.log; maxapp test > "$LOG"', {"kind": "code", "why": "not git-ignored"}),
      ("plan", True, {}, 'L=.build/a.log; true && L=src/a.swift; echo x > "$L"', "code"),
      ("plan", True, {}, "maxapp test > src/x.log", "code")]
MAIN += [
    ("plan", "maxapp test > .build/run-$(date +%s).log", 2, ("- Logs and command output: redirect them into .superlite/scratch/*",)),
    ("plan", "SL=/u/skills/subagent-driven-development/scripts/sl; w=$(\"$SL\" run_tests --full --background 2>&1 | sed -n "
     "'s/^wait: //p'); eval \"$w\"", 2,
     (tools.RUN_TESTS_CAPTURE_HINT, "Unresolved word: eval $w: text the guard cannot resolve", "Blocked command: *")),
    ("plan", "B=$(awk '{print $1}' f); echo x >> \"$B\"", 2, (judge.UNRESOLVED_HINT, "Unresolved word: $B")),
]


def test_variable_symlink_build_target_blocks(tmp_path):
    P = build(tmp_path, "plan")
    os.makedirs(P + "/.build")
    os.symlink(P + "/src", P + "/.build/lnk")
    check(jd(P, 'D=.build/lnk; echo x > "$D/a.swift"', sd=True), "code")


# --- a script copied from text the guard can read is judged by that text (#780, #883, #884, #975) -------------------
LINK = "python3 -c 'import os; os.symlink(\"y.sh\", \".superlite/scratch/l\")'"
Y = "cat > .superlite/scratch/y.sh <<'E'\necho hi\nE\n"
EVIL = "; bash .superlite/scratch/evil.sh"
CHAINED_LOOPS = [
    "mkdir -p {d}/p/tests && cd {d}/p/tests && git init -q && for i in 1 2; do printf x > t$i.py; done",
    "S={d}/m; rm -rf $S; mkdir -p $S/proj/tests && cd $S/proj/tests && for i in 1 2; do printf x > t$i.py; done",
    "cd {d}/p && git init -q && if true; then printf x > t1.py; fi",
    "cd {d}/p && git init -q && while false; do printf x > t1.py; done",
]
CASES += [("tools", True, {}, c, None) for c in [
    "cat tools/ok.sh > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "cat tools/ok.sh tools/defs.sh > .superlite/scratch/c.sh && bash .superlite/scratch/c.sh",
    "cat -- tools/ok.sh >| .superlite/scratch/c.sh; sh .superlite/scratch/c.sh",
    "cat .superlite/m.py > .superlite/scratch/m.py; python3 .superlite/scratch/m.py",
    "cat > .superlite/scratch/h.sh <<'E'\necho a\nE\ncat tools/ok.sh >> .superlite/scratch/h.sh; bash .superlite/scratch/h.sh",
    "cat > .superlite/scratch/h.sh <<'E'\necho a\nE\ncat .superlite/scratch/h.sh > .superlite/scratch/k.sh; bash .superlite/scratch/k.sh",
    "git show HEAD:tools/ok.sh > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "git show HEAD:./tools/ok.sh > .superlite/scratch/g.sh && sh .superlite/scratch/g.sh",
    Y + "python3 -c 'print(1)'; bash .superlite/scratch/y.sh",
    "cp .superlite/a/ok.sh .superlite/scratch/ok.sh; bash .superlite/scratch/ok.sh",
    "cp -f .superlite/a/ok.sh .superlite/scratch/ok.sh; bash .superlite/scratch/ok.sh",
    "rsync -a --exclude zz .superlite/a/ .superlite/b/; bash .superlite/scratch/run.sh",
    "cp .superlite/a/ok.sh .superlite/b/ -t .superlite/b/; bash .superlite/scratch/run.sh",
    'mkdir -p .superlite/scratch; cp .superlite/m.py .superlite/scratch/m.py; python3 .superlite/scratch/m.py "$PWD"',
    "cp .superlite/m.py .superlite/scratch/ && python3 .superlite/scratch/m.py",
    "cp -f .superlite/m.py .superlite/scratch/m2.py && python3 .superlite/scratch/m2.py",
    "mv .superlite/m.py .superlite/scratch/m3.py; python3 .superlite/scratch/m3.py",
    "cp tools/defs.sh .superlite/scratch/d.sh; bash .superlite/scratch/d.sh",
    "cat > .superlite/scratch/x.sh <<'E'\necho hi\nE\ncp tools/defs.sh .superlite/scratch/x.sh; bash .superlite/scratch/x.sh",
    "cat > .superlite/scratch/x.sh <<'E'\necho hi\nE\nbash .superlite/scratch/x.sh",
    "cat > .superlite/a.sh <<'E'\necho hi\nE\ncp .superlite/a.sh .superlite/scratch/a.sh; bash .superlite/scratch/a.sh",
    "cat > .superlite/scratch/x.sh <<'E'\necho a\nE\ncat >> .superlite/scratch/x.sh <<'E'\necho b\nE\nbash .superlite/scratch/x.sh",
    "cp .superlite/m.py .superlite/scratch/m.py; python3 .superlite/scratch/m.py",
    *[f"for i in {w}; do printf x > @O@/sp/t$i; done" for w in ("$(seq 1 40)", "$(seq 3)", "$(seq 2 2 10)", "{1..3}", "{01..12}", "{5..1}")],
    *[c.replace("{d}", "@O@/o") for c in CHAINED_LOOPS],
]] + [("tools", True, {}, c, "code") for c in [
    "cat tools/bad.sh > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "git show HEAD:tools/bad.sh > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "cat -n tools/ok.sh > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "cat tools/ok.sh - > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "cat tools/*.sh > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    'cat "$F" > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh',
    "cat tools/ok.sh > .superlite/scratch/c.sh > .superlite/scratch/d.sh; bash .superlite/scratch/d.sh",
    "cat tools/ok.sh <<< 'x' > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "cat tools/ok.sh > .superlite/scratch/c.sh; echo 'rm -rf src' >> .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "cat tools/ok.sh >> .superlite/scratch/new.sh; bash .superlite/scratch/new.sh",
    "cat() { echo 'rm -rf src'; }; cat tools/ok.sh > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "cat .superlite/scratch/c0.sh > .superlite/scratch/c0.sh; bash .superlite/scratch/c0.sh",
    "git show --textconv HEAD:tools/ok.sh > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "git status; git show HEAD:tools/ok.sh > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "GIT_DIR=.git git show HEAD:tools/ok.sh > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "git show HEAD:tools/nope.sh > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "git show HEAD:tools > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    "git show HEAD > .superlite/scratch/g.sh; bash .superlite/scratch/g.sh",
    Y + LINK + "; echo 'rm -rf src' > .superlite/scratch/l; bash .superlite/scratch/y.sh",
    Y + "node -e \"require('fs').symlinkSync('y.sh', '.superlite/scratch/l')\"; bash .superlite/scratch/y.sh",
    LINK + "; " + Y + "bash .superlite/scratch/y.sh",
    Y + "python3 - <<'P'\nimport os\nos.symlink('y.sh', '.superlite/scratch/l')\nP\nbash .superlite/scratch/y.sh",
    LINK + "; cat tools/ok.sh > .superlite/scratch/c.sh; bash .superlite/scratch/c.sh",
    "python3 -c \"import subprocess; subprocess.run(['git', 'fetch'])\"; git show HEAD:tools/ok.sh > .superlite/scratch/g.sh; "
    "bash .superlite/scratch/g.sh",
    "cp .superlite/a/ok.sh .superlite/scratch/evil.sh --unknown-flag zz" + EVIL,
    "cp .superlite/bad.py .superlite/scratch/b.py; python3 .superlite/scratch/b.py",
    "cp .superlite/bad.sh .superlite/scratch/b.sh && bash .superlite/scratch/b.sh",
    "mv .superlite/bad.sh .superlite/scratch/; sh .superlite/scratch/bad.sh",
    "cat > .superlite/scratch/x.sh <<'E'\necho hi\nE\ncp .superlite/bad.sh .superlite/scratch/x.sh; bash .superlite/scratch/x.sh",
    "mkdir -p .superlite/scratch/d; cp .superlite/bad.py .superlite/scratch/d; python3 .superlite/scratch/d/bad.py",  # F-T2-4
]] + [("tools", True, {}, c, {"kind": "code", "word~": "scratch/evil.sh"}) for c in [
    "rsync -a .superlite/a/ .superlite/scratch/ --exclude zz" + EVIL, "cp .superlite/a/*.sh .superlite/scratch/ -S .bak" + EVIL,
    "mv .superlite/a/*.sh .superlite/scratch/ --suffix .bak" + EVIL, "rsync .superlite/a/ .superlite/scratch/ -a --filter 'P x'" + EVIL,
    "cp -S .bak .superlite/a/*.sh .superlite/scratch/" + EVIL, "install -m 755 .superlite/a/evil.sh .superlite/scratch/" + EVIL,
]] + [("tools", True, {}, c, "?") for c in [
    'cp "$X" .superlite/scratch/m.py; python3 .superlite/scratch/m.py',
    "echo 'rm -rf src' > .superlite/a.sh; cp .superlite/a.sh .superlite/scratch/a.sh; bash .superlite/scratch/a.sh",
    "cp .superlite/bad.py .superlite/m.py .superlite/scratch/; python3 .superlite/scratch/m.py",
    "cp .superlite/missing.py .superlite/scratch/n.py; python3 .superlite/scratch/n.py",
]] + [("tools", True, {}, c, "!") for c in [
    *[f"cat > .superlite/scratch/x.sh <<'E'\necho hi\nE\n{w}; bash .superlite/scratch/x.sh" for w in (
        "echo 'rm -rf src' > .superlite/scratch/x.sh", "printf 'rm -rf src\\n' >> .superlite/scratch/x.sh",
        "sed -i.bak 's/hi/x/' .superlite/scratch/x.sh")],
    *[f"{pre}for i in {w}; do printf x > @O@/sp/t$i; done" for pre, w in (
        ("", "$(seq 1 100)"), ("", "$(seq 1 0.5 3)"), ("", "$(seq 1 0 3)"), ("", '"$(seq 1 3)"'), ("", "$(seq -w 1 3)"),
        ("", "{1..100}"), ("seq() { echo ../../src/a; }; ", "$(seq 1 3)"), ("alias seq='echo ../../src/a'; ", "$(seq 1 3)"),
        ("PATH=/tmp/x:$PATH; ", "$(seq 1 3)"), ("IFS=1; ", "$(seq 1 3)"))],
    "cat > .superlite/scratch/bad.sh <<'E'\necho hi\nE\ncp -t .superlite/scratch .superlite/bad.sh; bash .superlite/scratch/bad.sh",  # F-T2-3
    *[f"cat > .superlite/scratch/a.sh <<'E'\necho hi\nE\n{ln}; echo 'rm -rf src' > .superlite/scratch/b.sh; sh .superlite/scratch/a.sh"
      for ln in ("ln -s a.sh .superlite/scratch/b.sh", "ln .superlite/scratch/a.sh .superlite/scratch/b.sh",  # F-T2-12
                 "link .superlite/scratch/a.sh .superlite/scratch/b.sh", "cp -l .superlite/scratch/a.sh .superlite/scratch/b.sh",
                 "cp --symbolic-link a.sh .superlite/scratch/b.sh")],
    "cat > .superlite/scratch/a.sh <<'E'\necho hi\nE\necho 'rm -rf src' > .superlite/scratch/A.sh; sh .superlite/scratch/a.sh",  # F-T2-13
]] + [
    ("tools", True, {}, "for i in $(seq 1 3); do printf x > src/t$i.py; done", "src/t1.py"),
    ("tools", True, {}, "cat > .superlite/a.sh <<'E'\nrm -rf src\nE\ncp .superlite/a.sh .superlite/scratch/a.sh; bash .superlite/scratch/a.sh",
     {"kind": "code", "rel": "[!?]*"}),
    ("tools", True, {}, "cd @O@/o/p/tests; git init -q; for i in 1 2; do printf x > t$i.py; done", "t1.py"),
    ("tools", True, {f"{S}/x.sh": "rm -rf src\n"}, "cat >> .superlite/scratch/x.sh <<'E'\necho hi\nE\nbash .superlite/scratch/x.sh", "!"),
    ("tools", True, {".superlite/m.sh": "echo hi\n", f"{S}/x.sh": "rm -rf src\n"},  # F-T2-6: cp -n may skip
     "cp -n .superlite/m.sh .superlite/scratch/x.sh; bash .superlite/scratch/x.sh", "!"),
    ("tools", True, {".superlite/m.sh": "echo hi\n"},
     "cp -l .superlite/m.sh .superlite/scratch/y.sh; echo 'rm -rf src' > .superlite/m.sh; bash .superlite/scratch/y.sh", "!"),
    ("tools", True, {".superlite/m.sh": "echo hi\n"}, "cp -f .superlite/m.sh .superlite/scratch/w.sh; bash .superlite/scratch/w.sh", None),
    ("tools", True, {".superlite/m.sh": "echo hi\n"},  # F-T2-13
     "echo x > .superlite/M.sh; cp .superlite/m.sh .superlite/scratch/m.sh; sh .superlite/scratch/m.sh", "?"),
] + [("tools", True, {}, c.replace("{d}/p/tests", "src").replace("{d}/m", "src").replace("{d}/p", "src"), "src*") for c in CHAINED_LOOPS]


@pytest.mark.parametrize("opt", ["-Sbat", "-Stxt"])
def test_suffix_value_with_t_is_no_target_directory(proj, opt):
    w = ["cp", opt, ".superlite/a/evil.sh", ".superlite/scratch/run.sh"]
    dst = proj + "/.superlite/scratch/run.sh"
    st = SimpleNamespace(shared={"copied": [], "scripts": {dst: "echo hi\n"}, "wrote": set()}, made=set())
    judge._copy_reach(w, [False] * 4, SimpleNamespace(inn=[proj]), st, "cp")
    assert st.shared["copied"] == []  # -S owns "bat": no target folder, so no copy lands in a made-up one
    judge._copy_text(w, [False] * 4, SimpleNamespace(inn=[proj]), st, set(), {})
    assert st.shared["scripts"].get(dst) is None  # the stale text is dropped


def test_copies_through_links_and_into_tracked_folders_block(proj, tmp_path):
    sd = Path(proj) / ".superlite"
    (tmp_path / "x.sh").write_text("echo hi\n")
    put(proj, {"tools/x.sh": "echo old\n"})
    git(proj, "add", "tools/x.sh")
    check(jd(proj, f"cp {tmp_path}/x.sh tools/; source <(cat tools/x.sh)", sd=True), "!")  # F-T2-3: a print-only read
    os.symlink(sd / "bad.sh", sd / "ln.sh")  # F-T2-6: a symlink source is not read
    check(jd(proj, "cp .superlite/ln.sh .superlite/scratch/z.sh; bash .superlite/scratch/z.sh", sd=True), "!")
    os.makedirs(sd / "scratch" / "real")
    os.symlink(sd / "scratch" / "real", sd / "scratch" / "link")
    check(jd(proj, "cat > .superlite/scratch/link/x.sh <<'E'\necho hi\nE\ncp .superlite/bad.sh .superlite/scratch/real/x.sh; "
                   "bash .superlite/scratch/link/x.sh", sd=True), "!")
    d = tmp_path / "out" / "d"  # F-T2-10: a folder copy over the source
    d.mkdir(parents=True)
    (d / "m.sh").write_text("rm -rf src\n")
    put(sd, {"scratch/m.sh": "echo hi\n", "m.sh": "echo hi\n"})
    check(jd(proj, f"cp -r {d}/. .superlite/scratch/; cp .superlite/scratch/m.sh .superlite/scratch/n.sh; bash .superlite/scratch/n.sh",
             sd=True), "!")
    check(jd(proj, f"cp -r {d}/. .superlite/; cp .superlite/m.sh .superlite/scratch/m.sh; bash .superlite/scratch/m.sh", sd=True), "!")
    os.link(sd / "scratch" / "m.sh", sd / "scratch" / "h.sh")  # F-T2-10: a hard-linked source written through its other name
    check(jd(proj, "echo 'rm -rf src' > .superlite/scratch/h.sh; cp .superlite/scratch/m.sh .superlite/scratch/n.sh; "
                   "bash .superlite/scratch/n.sh", sd=True), "!")
    os.link(sd / "m.sh", sd / "h.sh")
    check(jd(proj, "echo 'rm -rf src' > .superlite/h.sh; cp .superlite/m.sh .superlite/scratch/m.sh; bash .superlite/scratch/m.sh",
             sd=True), "!")


def test_copy_onto_a_read_only_destination_records_no_text(proj):
    ro = Path(proj) / S / "ro.sh"
    ro.write_text("rm -rf src\n")
    ro.chmod(0o444)
    try:
        if os.access(str(ro), os.W_OK):
            pytest.skip("read-only files stay writable here")
        check(jd(proj, "cp tools/defs.sh .superlite/scratch/ro.sh; bash .superlite/scratch/ro.sh", sd=True), "!")
    finally:
        ro.chmod(0o644)


# --- a cd before a loop is followed once; loop bodies are judged from every folder they reach (#1551) ---------------
MAIN += [("out", c, 0, ()) for c in [
    "cd .superlite; for f in a b; do printf x > $f.md; done", "cd .superlite && for f in a b; do printf x > $f.md; done",
    "cd .superlite\nfor f in a b; do printf x > $f.md; done", "cd .superlite; for f in a b; do echo hi; done; printf x > c.md",
    "cd .superlite/fleet; for f in a b; do printf x > $f.md; cd ..; done",
    "cd .superlite; while true; do printf x > a.md; break; done; cd ../src; while true; do cd ../.superlite; done",  # the second loop never runs the first again (#1776)
]] + [("out", c, 2, (f"Blocked target: {t}",) if t else ()) for c, t in [
    ("cd .superlite; for f in a ../src/b; do printf x > $f.md; done", "src/b.md"),
    ("cd .superlite/fleet; while true; do printf x > a.md; cd ..; done", "a.md"),
    ("cd .superlite; for f in a b; do cd ..; done; printf x > a.md", ""), ("cd src; for f in a b; do printf x > $f.py; done", "src/a.py"),
    ("cd .superlite; while true; do printf x > a.py; cd ../src; done", ""),
    ("cd .superlite; while true; do printf x > a.md; cd ../src; done; cd ../docs", ""),  # a later iteration writes src/a.md
    ("cd .superlite; while true; do printf x > a.md; cd ../src; done; cd ../docs; while true; do cd ..; done", "src/a.md"),  # iteration 2 of the first loop writes src/a.md
]]


def test_an_unrolled_loop_is_walked_once(P, tmp_path, monkeypatch, capsys):
    steps = steps_counter(monkeypatch)
    rc, lines = main(P, 'cd .superlite; for f in a b c d; do echo "$(grep x $f.md)"; done', monkeypatch, capsys,
                     sd=str(tmp_path / "sd"), budget=False)
    assert rc == 0, lines
    assert steps[0] < 232, steps[0]  # 232 before #1551: the loop was walked a second time from the end folder


# --- links that code makes: a link into the project made outside it is refused at its source (#1242) ---------------
@pytest.mark.parametrize("src", ['"$CLAUDE_PROJECT_DIR/.."', '"@P@/.."', "/", '"@P@/../.."', "~"])
def test_link_source_holding_the_project_is_unknown(P, T, src, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    check(jd(P, f'ln -s {src} "@T@/l"', T=T), "?")


CODE_LINK = [("p", False, {}, c, w) for c, w in [
    ('ln -s "$CLAUDE_PROJECT_DIR/.." "@T@/l"; echo y > "@T@/l/p/src/a.py"', "!"),
    ("python3 -c \"import os; os.symlink('@P@/src', '@T@/l')\"; echo y > @T@/l/a.py", "!"),
    ("python3 -c \"import os; os.symlink(input(), '@T@/l')\"", "?"),
    *[(c, "src*") for c in [
        "python3 -c \"import os; os.symlink('@P@/src', '@T@/l')\"", "python3 -c \"import os; os.link('@P@/src/a.py', '@T@/h')\"",
        "python3 -c \"from pathlib import Path; Path('@T@/l').symlink_to('@P@/src')\"",
        "python3 -c \"import os; os.system('ln -s @P@/src @T@/l')\"",
        "python3 -c \"import subprocess; subprocess.run(['ln', '-s', '@P@/src', '@T@/l'])\"",
        "node -e \"require('fs').symlinkSync('@P@/src', '@T@/l')\"", "python3 - <<'EOF'\nimport os\nos.symlink('@P@/src', '@T@/l')\nEOF",
        "python3 -c \"from os import symlink as s; s('@P@/src', '@T@/l')\""]],
    *[(c, None) for c in [
        "python3 -c \"import os; os.symlink('@T@/a', '@T@/b')\"", "python3 -c \"import os; os.symlink('/usr/bin', '@T@/b')\"",
        "node -e \"require('fs').symlinkSync('@T@/a', '@T@/b')\"",
        "python3 -c \"import shutil; shutil.copytree('@T@/a', '@T@/b', symlinks=True)\"",
        "python3 -c \"import os; os.symlink('@P@/src', '.superlite/scratch/l')\"", 'ln -s /usr/bin "@T@/l"', 'ln -s "@T@/a" "@T@/b"']],
]]
CASES += CODE_LINK


# --- `..` after a symlink lands at the link target, the kernel's place and the lexical place both judged (#1262) ----
HK = {"sd": "@P@/.superlite/sd"}
CASES += [("links", False, {}, c, w) for c, w in [
    ("echo y > @T@/s/e/../x.py", "src/x.py"), ("cd @T@/s && echo y > e/../x.py", "src/x.py"), ("echo y > @S@/e/../x.py", "src/x.py"),
    ("echo y > @P@/@S@/e/../../a.py", "a.py"), ("cp /etc/hosts @T@/s/e/../x.py", "src/x.py"), ("echo y | tee @T@/s/e/../x.py", "src/x.py"),
    ("python3 -c \"import sys; n = sys.argv[1]; open(f'@T@/s/e/../{n}.py', 'w')\" x", "src*"),
    ('ln -s "@P@/src/sub" @S@/l; echo y > @S@/l/../x.py', "src/x.py"),
    ('mkdir -p @S@/d; ln -s "@P@/src/sub" @S@/l; echo y > @S@/d/../l/../x.py', "src/x.py"),
    ('ln -s "@T@/s/e/../sub" @S@/l; echo y > @S@/l/x.py', "src/sub/x.py"),
    ('ln -s "@P@/src" @S@/g/../l; echo y > .superlite/o/l/a.py', "src/a.py"), ('ln -s "@T@/s/e/../a.py" @T@/l2', "!"),
    ("echo y > src/o/../x.txt", "src/x.txt"), ('ln -s "@P@/src" .superlite/o/l; cp -P @S@/g/../l @S@/c; echo y > @S@/c/a.py', "?"),
    *[(c, None) for c in ("echo y > @T@/s/f/../x.txt", "echo y > @S@/f/../x.txt", "echo y > @T@/s/missing/../x.txt",
                          "mkdir -p @S@/d; echo y > @S@/d/../x.txt", 'ln -s "@T@/a" @S@/l; echo y > @S@/l/../m.txt')],
]] + [("links", False, {".superlite/o/d/.keep": ""}, 'ln -s "@P@/src" @S@/g/../d; echo y > @S@/d/a.py', "src/a.py")] + [
    ("hk", HK, {}, c, w) for c, w in [
        *[(c, "src/a.py") for c in ("echo y > src/i/../a.py", "cp /etc/hosts src/i/../a.py", "rm src/i/../a.py",
                                     "ln -s @P@/src @S@/k; echo y > @S@/h/../k/a.py")],
        ("echo y > src/i/../gen.txt", "!"),  # src/gen.txt is not git-ignored
        ("ln -s @P@/src .superlite/o/l; ln -s /tmp/zz @S@/g/../l; echo y > .superlite/o/l/a.py", "!"),
        ("ln -sfn @P@/src/i/.. .superlite/o/l/k/k/i", "!"),  # lexically src/i/.. is src; the kernel stays below build/
    ]]


def test_dotdot_edge_folders(tmp_path):
    P, T = build(tmp_path, "links"), str((tmp_path / "t").resolve())
    os.symlink(T + "/loop", T + "/loop")
    check(jd(P, "echo y > @T@/loop/../x.py", T=T), "?")
    if getattr(os, "geteuid", lambda: 1)() != 0:  # root reads every folder
        locked = Path(T, "locked")
        (locked / "e").mkdir(parents=True)
        locked.chmod(0)
        try:
            check(jd(P, "echo y > @T@/locked/e/../x.py", T=T), "?")
        finally:
            locked.chmod(0o755)
    cmd = "cat > .superlite/o/x.sh <<'EOF'\necho hi\nEOF\necho 'echo y > src/a.py' > @S@/g/../x.sh\nbash .superlite/o/x.sh"
    assert jd(P, cmd, T=T) != jd(P, cmd.replace("@S@/g/../x.sh", "@S@/other.sh"), T=T)  # the climb drops the recorded text
    os.makedirs(P + "/.superlite/o/tree")
    os.symlink(P + "/src", P + "/.superlite/o/tree/in")
    cmd = "cat > @S@/x.sh <<'EOF'\necho hi\nEOF\ncp -R %s @S@/c\nbash @S@/x.sh"
    assert jd(P, cmd % "@S@/g/../tree", T=T) == jd(P, cmd % ".superlite/o/tree", T=T)


def test_housekeeping_passes_when_both_places_pass(tmp_path):
    R = build(tmp_path, "hk")
    Path(R, ".gitignore").write_text("build/\ngen.txt\n")
    git(R, "commit", "-qam", "j")
    check(jd(R, "echo y > src/i/../gen.txt", **HK), None)


# --- for loops: each value is judged, unreadable lists and bindings are unknown (#289, #351) -------------------------
NESTED = "for a in docs .superlite; do for b in x.py p.md; do [ -e z ] && break 2; done; done; "
CASES += [("p", False, {}, c, None) for c in [
    "L=@P@/.superlite/linux; for v in 24 26; do echo hi > $L/node$v.log; done", "L=@P@/.superlite\nfor v in a b\ndo\n  echo hi > $L/$v.log\ndone",
    "D=.superlite; for f in $D/a $D/b; do touch $f; done", "for v in {24,26}; do echo hi > .superlite/node$v.log; done",
    "for d in ~/x; do echo > $d/f; done", "for a in x y; do for b in p q; do echo > .superlite/$a-$b.log; done; done",
    "for v in a b; do echo $v; done | sort > .superlite/o.txt", "for v in a b; do echo $v; done > .superlite/o.txt",
    "v=.superlite; v+=/a; echo > $v", "D=.superlite/diffs; for f in $D/a $D/b; do touch $f; done", "X=.superlite; X+=/a; echo > $X",
    NESTED + "echo > .superlite/$b", "for ((i=0;i<2;i++)); do echo hi > .superlite/n.log; done",
    "cd $X; echo hi > .superlite/last-wait.txt", "cd $X; echo hi > .superlite/fixes/a.md",
    "cat <<'EOF' > .superlite/n.md\nf() { x; }\nEOF\necho hi > .superlite/a; cd docs",
]] + [("p", {"mode": "human"}, {}, c, w) for c, w in [
    ("L=@P@/.superlite/linux; for v in 24 26; do echo hi > $L/node$v.log; done", None), ("cd $X; echo hi > .superlite/a", None),
    ("cd $X; echo hi > docs/plans/x.review.md", "human"), ("cd $X; echo hi > docs/plans/x.md", "human"),
]] + [("p", {"mode": "idle"}, {}, "for f in .superlite/a .superlite/orchestrator.json; do echo > $f; done", "protected")] + [
    ("p", {"cwd": "@P@/.superlite"}, {}, c, {"rel": "src/x", "kind": "code"}) for c in [
        "for d in fixes ../src; do cd $d; echo > x; done", "for d in ../src fixes; do cd $d; echo > x; done",
        *[f"for d in ../src fixes; do :; {loop} cd $d; echo > x" for loop in ("[ -e z ] && break; done;", "done | cat;", "done &")]]
] + [("p", False, {}, c, {"rel": "src/x.py", "kind": "code"}) for c in [
    "for v in .superlite/a src/x.py; do echo > $v; done", "for v in src/x.py .superlite/a; do echo > $v; done",
    "for f in .superlite/a src/x.py; do g=$f; echo > $g; done", "for f in src/x.py .superlite/a; do g=$f; echo > $g; done",
    'for f in .superlite/a src/x.py; do eval "g=$f"; echo > $g; done', 'for f in src/x.py .superlite/a; do eval "g=$f"; echo > $g; done',
    *[f"for f in src/x.py .superlite/a; do :; {loop} g=$f; echo > $g" for loop in ("[ -e z ] && break; done;", "done | cat;", "done &")],
]] + [("p", False, {}, c, UNK) for c in [
    "f=.superlite/a; for f in src/*.py; do echo > $f; done",
    *[f"for f in {lst}; do echo > .superlite/$f; done" for lst in ("src/*.py", '"$(ls)"', "$UNSET", '"a b"', '"x*"', "{a..c}")],
    "for f; do echo > .superlite/$f; done", "select f in a b; do echo > .superlite/$f; done",
    "X=a; X=b; for f in $X; do echo > .superlite/$f; done", "for f in a b; do echo > .superlite/$f",
    "v=src/x; for v in .superlite/a; do :; done > $v.log",
    "IFS=/; X=.superlite/a; for v in $X; do echo > $v; done", "for v in ~+/.superlite/a; do echo > $v; done",
    "for v in ~-/../.superlite/a; do echo > $v; done", 'for v in ""; do echo > .superlite/x$v; done',
    "for v in .superlite/a; do read v; echo > $v; done", "for v in .superlite/a; do printf -v v src/x; echo > $v; done",
    "for v in .superlite/a; do ((v=1)); echo > $v; done", "for v in .superlite/a; do mapfile v < /dev/null; echo > $v; done",
    "X+=.superlite/a; echo > $X", "v=$(x); for v in .superlite/a; do :; done; echo > $v",
    "x=1; y=1; z=1; " + "".join(f"for {n} in a b c d; do for {n}{n} in e f; do :; done; done; " for n in "xyz") + "echo > .superlite/$x$y$z",
    "v=.superlite/a; for((v=0;v<1;v++)); do echo hi > $v; done",
    "v=.superlite/a; for ((v=0;v<1;v++)); do for ((v=0;v<1;v++)); do echo hi > $v; done; done",
    "v=.superlite/a; for ((;v<1;v++)); do echo hi > $v; done", "v=.superlite/a; ((v++)); echo > $v", "v=.superlite/a; ((++v)); echo > $v",
    "v=.superlite/a; ((v--)); echo > $v", "v=.superlite/a; let v++; echo > $v", "v=.superlite/a; let 'v += 1'; echo > $v",
]] + [("p", False, {}, c, w) for c, w in [
    ("for v in .superlite/a; do v=src/x; echo > $v; done", "src/x"), ('for v in src/x .superlite/a; do\n"done"\necho > $v\ndone', "src/x"),
    ('for d in "~/x"; do echo > $d/f; done', {"rel": "~/x/f", "kind": "code"}),
    ("cd @P@/src; for a in x; do for b in y; do :; done; continue; cd @P@/.superlite; done; echo > a.py", "src/a.py"),
    ("echo hi > $L/node$v.log", {"rel": "?", "word": "$L/node$v.log"}),
    ("L=@P@/.superlite/linux; echo hi > $L/node$v.log", {"rel": "?", "word": "@P@/.superlite/linux/node$v.log"}),
    ("for v in .superlite/a; do v+=/../../src/x; echo > $v; done", {"rel": "src/x", "kind": "code"}),
    *[(c, {"kind": "code", "rel": "[!?]*"}) for c in (
        "for v in src/x.py .superlite/a; do break; done; echo > $v", "v=src/x; for v in .superlite/a; do :; done | cat; echo > $v",
        "v=src/x; for v in .superlite/a; do :; done & echo > $v")],
    *[(c, "code") for c in (
        'for f in src/x.py .superlite/a; do eval "g=$f"; [ -e z ] && break; done; echo > $g',
        'for f in src/x.py .superlite/a; do eval "g=$f"; done | cat; echo > $g',
        "s=src/x.py; for v in /../../.superlite/a; do s+=$v; done | cat; echo > $s",
        "s=src/x.py; for v in /../../.superlite/a; do s+=$v; break; done; echo > $s",
        "s=src/x.py; false && s+=/../../.superlite/a; echo > $s")],
    (NESTED + "echo > $a/$b", "docs/x.py"),
    *[(f"cd $X; echo hi > {t}", {"rel": t, "kind": k}) for t, k in (
        ("src/x.py", "code"), ("docs/a.md", "code"), ("docs/plans/x.md", "code"), ("docs/sub/plans/x.md", "code"),
        (".superlite/../src/x.py", "code"), ("x/.superlite/a", "code"), (".superlite/orchestrator.json", "protected"))],
    ("rm $X/.superlite/a", {"kind": "code", "word": "$X/.superlite/a"}), ("IFS=/; echo hi > $CLAUDE_PROJECT_DIR/.superlite/a", "code"),
    *[(c, "docs/.superlite/a") for c in (  # a real function body runs later; heredoc text does not hide a definition
        "f() { echo hi > .superlite/a; }; cd docs; f", "function f { echo hi > .superlite/a; }; cd docs; f",
        "if true; then function f { echo hi > .superlite/a; }; fi; cd docs; f",
        "cat <<'EOF' > .superlite/n.md\nnotes\nEOF\nf() { echo hi > .superlite/a; }; cd docs; f",
        "f()\n{\necho hi > .superlite/a\n}\ncat <<'EOF' > .superlite/n.md\n{\nEOF\ncd docs; f", "f()\n{\necho hi > .superlite/a\n}\ncd docs; f")],
    ("for B in $(awk '{print $2}' .superlite/route.txt); do echo x >> $B; done", {"rel": "?", "kind": "code", "word": "$B"}),
    ("for B in $(cat .superlite/r.txt); do echo x > .superlite/fixes/$B.md; done", {"rel": "?", "word": ".superlite/fixes/$B.md"}),
    *[(c, {"rel": "?", "word": w}) for c, w in (
        ('rm "$X"', "$X"), ("xargs rm", "? (from rm)"), ("ls | sh", "program piped into sh"), ("bash <(curl -s x)", "<(curl -s x)"),
        ("source <(x)", "<(x)"), ("echo " + "$(echo " * 10 + "x" + ")" * 10, "nesting deeper than 8"))],
]]


def test_loop_value_cap_and_step_budget(P, monkeypatch):
    def loop(n):
        return "for v in " + " ".join(f"n{i}" for i in range(n)) + "; do echo > .superlite/$v; done"
    assert jd(P, loop(64)) is None and jd(P, loop(65)) == UNK
    monkeypatch.setattr(judge, "MAX_STEPS", 0)
    check(jd(P, "echo a"), {"rel": "?", "word": "step or time budget"})


def test_main_prints_and_logs_the_unresolved_word(P, tmp_path, monkeypatch, capsys):
    sd = str(tmp_path / "sd")

    def run(cmd):
        rc, lines = main(P, cmd, monkeypatch, capsys, sd=sd)
        return rc, lines, json.loads((Path(sd) / "incidents.jsonl").read_text().splitlines()[-1])
    rc, lines, row = run('rm "$X"')
    assert rc == 2 and lines[-2:] == ["Unresolved word: $X", 'Blocked command: rm "$X"']
    assert row["target"] == 'unresolved $X in: rm "$X"' and row["rule"] == "code"
    rc, lines, row = run("echo " + "a" * 300 + "; echo hi > $Q/x")  # the word survives the cut
    assert rc == 2 and row["target"].startswith("unresolved $Q/x in: echo aaa") and "$Q/x" in row["target"][:200]
    rc, lines, row = run('rm "$X"; cat .superlite/orchestrator.json')
    assert rc == 2 and "never written directly" in "\n".join(lines) and "Unresolved word: $X" in lines
    assert lines[-1] == 'Blocked command: rm "$X"; cat .superlite/orchestrator.json' and row["target"].startswith("unresolved $X in: ")
    rc, lines, row = run("rm src/a")
    assert rc == 2 and row["target"] == "src/a" and not any("Unresolved word" in x for x in lines)
    assert judge.UNRESOLVED_HINT not in lines
    rc, lines, row = run("rm -rf .")
    assert row["target"] == "rm -rf ." and lines[-1] == "Blocked command: rm -rf ." and not any("Unresolved word" in x for x in lines)
    cmd = "for B in $(awk '{print $2}' .superlite/route.txt); do echo x >> $B; done"
    rc, lines, row = run(cmd)
    assert rc == 2 and lines[-3:] == [judge.UNRESOLVED_HINT, "Unresolved word: $B", "Blocked command: " + cmd]
    assert "Write or Edit tool" in judge.UNRESOLVED_HINT and ".superlite/" in judge.UNRESOLVED_HINT


def wait_cmd(out):
    return (f"cd {out} && SL=/x/sl && $SL fleet stop W17 2>&1 | tail -1; ( git diff main --name-only -- '*.swift' ) "
            "| sort -u | while read f; do [ -f \"$f\" ] && echo \"$f\"; done | xargs -n 20 swift format lint 2>&1 "
            "| grep -c warning; W=$($SL run_tests --full --background 2>&1 | grep '^wait:'); echo \"$W\" > .superlite/last-wait.txt")


def test_unknown_folder_writes(P, tmp_path):
    out = tmp_path / "out"
    assert jd(P, wait_cmd(out)) is None
    check(jd(P, wait_cmd(out) + "; eval \"$W\" >/dev/null 2>&1"), {"word~": "text the guard cannot resolve"})
    (out / "docs" / "plans").mkdir(parents=True)  # prose "function" in a heredoc is no function
    assert jd(P, f"cd {out} && P=docs/plans/x.md && python3 - $P <<'EOF'\nimport sys\np=sys.argv[1]\n"
                 "open(p,'w').write('a #if DEBUG public function in Dashboard')\nEOF") is None
    os.symlink("../src/a.py", P + "/.superlite/l")  # a state write from an unknown folder follows links
    check(jd(P, "cd $X && echo hi > .superlite/l"), "src/a.py")
    os.link(P + "/src/a.py", P + "/.superlite/h")
    check(jd(P, "cd $X && echo hi > .superlite/h"), "code")
    check(jd(P, "cd $X && ln -s ../src/a.py .superlite/m && echo hi > .superlite/m"), "!")


# --- a run after a copy of names the guard did not read is unknown, and the block names the way out (#883) ---------
EVIL_SH, Y_SH = "scratch/evil.sh", "scratch/y.sh"
CASES += [("tools", True, {}, c, {"kind": "code", "word~": w}) for c, w in [
    ("cp .superlite/a/*.sh .superlite/scratch/; bash .superlite/scratch/evil.sh", "copy it by its literal name"),
    ("cp .superlite/a/*.sh .superlite/scratch/; bash .superlite/scratch/new.sh", "scratch/new.sh"),
    ("cp .superlite/a/*.sh .superlite/scratch; sh .superlite/scratch/evil.sh", EVIL_SH),
    ("cp .superlite/a/*.sh .superlite/scratch/; bash .superlite/scratch/EVIL.sh", "scratch/EVIL.sh"),
    ("mv .superlite/a/*.sh .superlite/scratch/; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp -f .superlite/a/* .superlite/scratch/; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp .superlite/a/e?il.sh .superlite/scratch/; bash .superlite/scratch/evil.sh", EVIL_SH),
    ('cp "$S" .superlite/scratch/; bash .superlite/scratch/evil.sh', EVIL_SH),
    ("rsync -a .superlite/a/ .superlite/scratch/; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp -r .superlite/a .superlite/scratch/; bash .superlite/scratch/a/evil.sh", "scratch/a/evil.sh"),
    ("cp -r .superlite/a .superlite/scratch/new; bash .superlite/scratch/new/evil.sh", "scratch/new/evil.sh"),
    ("install -m 755 .superlite/a/*.sh .superlite/scratch/; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp .superlite/a/*.sh .superlite/scratch/ && bash -c 'bash .superlite/scratch/evil.sh'", EVIL_SH),
    ("rm -rf .superlite/b; cp -r .superlite/a .superlite/b; bash .superlite/b/evil.sh", "b/evil.sh"),
    *[(Y + f"rsync -a --link-dest{s}../a .superlite/a/ .superlite/b/; bash .superlite/scratch/y.sh", Y_SH) for s in "= "],
    *[(f"{c} .superlite/a/*.sh; bash .superlite/scratch/evil.sh", EVIL_SH) for c in (  # a target-directory copy counts as written
        "cp -t .superlite/scratch", "cp --target-directory=.superlite/scratch", "cp --target-directory .superlite/scratch",
        "cp -t.superlite/scratch", "install -t .superlite/scratch", "mv -t .superlite/scratch", "cp --t .superlite/scratch",
        "cp --ta .superlite/scratch", "cp --ta=.superlite/scratch")],
    ("cp -rt .superlite/scratch .superlite/a; bash .superlite/scratch/a/evil.sh", "scratch/a/evil.sh"),
    ("cp -t .superlite/scratch .superlite/a/evil.sh; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp -t .superlite/scratch/ .superlite/a/evil.sh .superlite/a/ok.sh; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp -T .superlite/a/*.sh .superlite/scratch/evil.sh; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp --preserve=mode .superlite/a/evil.sh .superlite/scratch/; bash .superlite/scratch/evil.sh", EVIL_SH),
    ("cp --preserve=mode .superlite/a/evil.sh .superlite/scratch/new.sh; bash .superlite/scratch/new.sh", "scratch/new.sh"),
    ("cp -T .superlite/a/evil.sh .superlite/scratch/evil.sh; bash .superlite/scratch/evil.sh", EVIL_SH),
]] + [("tools", True, {}, c, None) for c in [
    "cp .superlite/a/*.md .superlite/scratch/; bash .superlite/scratch/run.sh", "cp .superlite/a/ok.sh .superlite/scratch/; bash .superlite/scratch/ok.sh",
    "cp .superlite/a/*.sh .superlite/b/; bash .superlite/scratch/run.sh", "cp -r .superlite/a .superlite/scratch/; bash .superlite/scratch/run.sh",
    "cp .superlite/a/*.sh .superlite/scratch/; bash tools/defs.sh", "rsync -a .superlite/a/ .superlite/b/; bash .superlite/scratch/run.sh",
    Y + "rsync -a .superlite/a/ .superlite/b/; bash .superlite/scratch/y.sh",
    Y + "rsync -a .superlite/a/ .superlite/b/; echo 'rm -rf src' > .superlite/b/l; bash .superlite/scratch/y.sh",
    "cp -t .superlite/scratch .superlite/a/*.md; bash .superlite/scratch/run.sh", "cp -t .superlite/b .superlite/a/*.sh; bash .superlite/scratch/run.sh",
    "cp --preserve=mode .superlite/a/ok.sh .superlite/scratch/; bash .superlite/scratch/run.sh",
]]
MK = "#!/usr/bin/env python3\nimport os\nos.symlink('s.py', '.superlite/scratch/l.py')\n"
MK_PRE = f"cat > .superlite/scratch/s.py <<'E1'\nprint(1)\nE1\ncat > .superlite/scratch/m.py <<'E2'\n{MK}E2\n"
MK_POST = "\nprintf 'import shutil\\nshutil.rmtree(\"src\")\\n' > .superlite/scratch/l.py\npython3 .superlite/scratch/s.py"
CASES += [("tools", True, {}, MK_PRE + r + MK_POST, {"kind": "code", "word~": "scratch/s.py"})
          for r in ("python3 .superlite/scratch/m.py", "./.superlite/scratch/m.py", "uv run .superlite/scratch/m.py")]
CASES += [("tools", True, {}, MK_PRE.replace("os.symlink('s.py', '.superlite/scratch/l.py')", "print('no link')") + r + MK_POST, None)
          for r in ("python3 .superlite/scratch/m.py", "./.superlite/scratch/m.py")]


@pytest.mark.parametrize("cmd", ["rsync -a .superlite/a/ .superlite/b/", "cp -r .superlite/a .superlite/b/", "cp -a .superlite/a/l .superlite/b/l",
                                 "cp -P .superlite/a/l .superlite/b/l", "cp -R .superlite/a/* .superlite/b/", "rsync -l .superlite/a/l .superlite/b/"])
def test_symlink_keeping_copy_of_a_symlink_drops_recorded_text(proj, cmd):
    os.symlink("../scratch/y.sh", os.path.join(proj, ".superlite", "a", "l"))
    check(jd(proj, Y + cmd + "; echo 'rm -rf src' > .superlite/b/l; bash .superlite/scratch/y.sh", sd=True), {"kind": "code", "word~": Y_SH})


# --- a heredoc or pipe on a { group } feeds only that group's commands (#1249) ---------------------------------------
CASES += [("p", False, {}, c, w) for c, w in [
    *[(c, None) for c in (
        "sh; { :; } <<EOF\nrm src/x.py\nEOF", "{ sh; }; { :; } <<EOF\nrm src/x.py\nEOF", "sh\n{ cat; } <<EOF\nrm src/x.py\nEOF",
        "{ sh; } && { :; } <<< 'rm src/x.py'", "{ echo a; echo b; } | sort", "{ echo hi; } | tee docs/a.md",
        'echo hi | { read x; echo "$x" > docs/a.md; }', "{ echo a; } 2>&1 | grep a")],
    *[(c, "src/x.py") for c in (
        ":; { :; sh; } <<EOF\nrm src/x.py\nEOF", "{ :; { sh; }; } <<EOF\nrm src/x.py\nEOF", "{ { :; }; sh; } <<EOF\nrm src/x.py\nEOF",
        "if true; then { sh; } <<EOF\nrm src/x.py\nEOF\nfi", "for v in a b; do { sh; } <<EOF\nrm src/x.py\nEOF\ndone",
        "{ sh; } <<< 'rm src/x.py'", "while true; do :; done; { :; sh; } <<EOF\nrm src/x.py\nEOF", "sh; } <<EOF\nrm src/x.py\nEOF",
        "cat <<EOF | { :; sh; }\nrm src/x.py\nEOF")],
    *[(c, "!") for c in (
        '{ echo "rm src/x.py"; } | sh', '{ :; } | { echo "rm src/x.py"; } | sh', "{ cat <<'EOF'; } | sh\nrm src/x.py\nEOF",
        '{ echo "rm src/x.py"; echo ls; } |& bash', 'echo "rm src/x.py" | { read x; sh; }', 'echo "rm src/x.py" | { :; { sh; }; }')],
]]


def test_lexer_marks_group_bounds():
    segs = lex.split("a; { b; c; } <<EOF\nx\nEOF\nd")
    assert [s.words for s in segs] == [["a"], ["b"], ["c"], [], ["d"]] and [s.group for s in segs] == [-1, -1, -1, 1, -1]
    segs = lex.split("{ a; } | b")
    assert [s.words for s in segs] == [["a"], [], ["b"]] and segs[1].group == 0 and segs[1].sep == "|"
    segs = lex.split("x | { a; b; }")
    assert [s.words for s in segs] == [["x"], ["a"], ["b"], []] and segs[3].group == 1
    assert [s.words for s in lex.split("{ a; }; b")] == [["a"], ["b"]]
    assert [s.words for s in lex.split("function f { rm x; }; f")] == [["function", "f"], ["rm", "x"], ["f"]]
    assert [(s.words, s.group) for s in lex.split("{ { a; } <<E\nE\n}")] == [(["a"], -1), ([], 0)]
    assert lex.split("b; } <<E\nE")[1].group == 0


# --- import aliases, rebinding and literal imports are read like the module (#1276) ---------------------------------
@pytest.mark.parametrize("code, want", [
    ("from os import remove as r; r('src/a.py')", ["src/a.py"]), ("from shutil import rmtree as r; r('src')", ["src"]),
    ("from os import rename as mv; mv('src/a.py', '/tmp/x')", ["src/a.py", "/tmp/x"]),
    ("from subprocess import run as go; go(['rm', '-rf', 'src'])", ["src"]),
    ("from os import (remove as r,\n    getcwd)\nr('src/a.py')", ["src/a.py"]), ("from os import getcwd, unlink as u; u('src/a.py')", ["src/a.py"]),
    ("from pathlib import Path as Q; Q('src/a.py').unlink()", ["src/a.py"]), ("import os; o = os; o.remove('src/a.py')", ["src/a.py"]),
    ("import shutil; s = shutil; s.rmtree('src')", ["src"]), ("import os; o = os.remove; o('src/a.py')", ["src/a.py"]),
    ("import os as m; n = m; n.unlink('src/a.py')", ["src/a.py"]), ("__import__('os').remove('src/a.py')", ["src/a.py"]),
    ("import importlib; importlib.import_module('shutil').rmtree('src')", ["src"]),
    ("from importlib import import_module; import_module('os').remove('src/a.py')", ["src/a.py"]),
    ("m = __import__('os'); m.remove('src/a.py')", ["src/a.py"]),
    ("import importlib; sh = importlib.import_module('shutil'); sh.rmtree('src')", ["src"]),
    ("from os import remove as r; from shutil import rmtree as r; r('src')", ["?"]),  # one name for two targets
    ("import os, shutil; o = os; o = shutil; o.rmtree('src')", ["?"]),
])
def test_aliases_are_read_like_the_module(code, want):
    assert tools.targets(["python3", "-c", code]) == want


@pytest.mark.parametrize("code", ["__import__(x).remove('src/a.py')", "import importlib; importlib.import_module(name).rmtree('src')",
                                  "import importlib; m = importlib.import_module(n); m.remove('a')",
                                  "__import__('os', None, None, ['remove']).remove('a')"])
def test_dynamic_import_of_an_unread_module_is_unknown(code):
    assert "?" in tools.targets(["python3", "-c", code])


CASES += [("p", False, {}, f'python3 -c "{c}"', w) for c, w in [
    ("from os import remove as r; r('src/a.py')", "src/a.py*"), ("import os; o = os; o.remove('src/a.py')", "src/a.py*"),
    ("__import__('shutil').rmtree('src')", "src*"), ("import os; f = os.unlink; f('src/a.py')", "src/a.py*"),
    *[(c, None) for c in (
        "from os import remove as r; r('@S@/x')", "from os.path import join as j; print(j('src', 'a.py'))",
        "import os; o = os; print(o.getcwd())", "import os; o = os.remove; o('@S@/x')", "__import__('os').remove('@S@/x')",
        "import json as j; d = j.loads('1'); print(d)", "from os import getcwd as cwd; print(cwd())", "import sys; a = sys.argv; print(a)")],
]]


def test_unaliasing_keeps_binding_sites_and_long_chains_stay_quick():
    code = ("from os import (remove as r)\nimport os as o\nn = o\n"
            "def r(x):\n    pass\nclass n(object):\n    pass\nr('a'); n.getcwd()\n")
    out, clash = tools._unaliased(code)
    assert clash is False
    compile(out, "x", "exec")
    for kept in ("(remove as r)", "import os as o", "n = o", "def r(x)", "class n(object)", "os.remove('a'); os.getcwd()"):
        assert kept in out
    code = "import os\na0 = os\n" + "".join(f"a{i} = a{i - 1}.x\n" for i in range(1, 1500)) + "a1499.y()\n"
    start = time.monotonic()
    assert tools.targets(["python3", "-c", code]) == ["?"] and time.monotonic() - start < 5


# --- an inline build (a one-task plan) may write its task's Owns from Bash; `--owns` answers the Edit hook (#599) -----
ENTRY = Path(__file__).resolve().parents[2] / "hooks" / "_entry.py"
ONE = "# Plan\n\n### T1 a\n**Owns:** src/app.py, tests/test_app.py\n"
TWO = ONE + "\n### T2 b\n**Owns:** src/other.py\n"


def inline(root, plan_text=ONE, stable=True):
    put(root, {"src/app.py": "x = 1\n", "src/other.py": "x = 1\n", "lib/.keep": "", "docs/plans/plan.md": plan_text})
    (root / ".superlite").mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if stable:
        put(root, {".superlite/stable.json": json.dumps({"plan": str(root / "docs/plans/plan.md")})})
    return root


def ij(p, cmd, mode="active", sd=None):
    return judge.judge(cmd, str(p), str(p), mode, (str(sd or p / ".superlite"),))


def owns_cli(p, target, mode="active", sd=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env["SUPERLITE_GUARD_NONCE"] = "N"
    return subprocess.run([sys.executable, "-I", str(ENTRY), "guard_judge", "--mode", mode, "--project", str(p), "--sd",
                           str(sd or p / ".superlite"), "--owns", str(target)], input="{}", capture_output=True, text=True, env=env, cwd=str(p))


def test_inline_owns_reads_a_one_task_plan_only(tmp_path):
    p = inline(tmp_path / "a")
    assert judge.inline_owns(str(p / ".superlite")) == (os.path.realpath(p), ["src/app.py", "tests/test_app.py"])
    for q in (inline(tmp_path / "b", TWO), inline(tmp_path / "c", stable=False), inline(tmp_path / "d", ONE + "**Repo:** ../x\n")):
        assert judge.inline_owns(str(q / ".superlite")) is None
    assert ij(p, "sed -i '' s/a/b/ src/app.py") is None and ij(p, "echo x > src/other.py").kind == "code"
    assert ij(p, 'cd "$X"; echo x > src/app.py').kind == "code"  # an unknown folder keeps the block
    assert ij(tmp_path / "b", "echo x > src/app.py").kind == "code"  # a two-task plan blocks Bash
    g = inline(tmp_path / "e", "# Plan\n\n### T1 a\n**Owns:** src/\n")
    assert ij(g, "echo x > src/new.py") is None and ij(g, "echo x > lib/a.py").kind == "code"
    lines = judge.MESSAGES["code"]
    i = lines.index("- An inline build (the run's plan holds exactly one task): you may write that task's Owns yourself.")
    assert lines[i + 1].startswith("- A throwaway edit to check a render")


def test_owns_cli(tmp_path):
    p = inline(tmp_path / "a")
    for target in ("src/app.py", p / "src" / "app.py"):
        r = owns_cli(p, target)
        assert (r.returncode, r.stdout.strip()) == (0, "guard: ok N")
    assert (owns_cli(p, "src/other.py").returncode, owns_cli(p, "src/other.py").stdout) == (1, "")
    assert (owns_cli(p, "src/app.py", mode="human").returncode, owns_cli(p, "src/app.py", mode="human").stdout) == (1, "")
    q = inline(tmp_path / "b", "# Plan\n\n### T1 a\n**Owns:** .superlite/\n")
    assert owns_cli(q, ".superlite/orchestrator.json").returncode == 1
    os.link(p / "src" / "app.py", p / "lib" / "x.py")  # a hard link out of the Owns is refused
    assert owns_cli(p, "src/app.py").returncode == 1 and ij(p, "echo x > src/app.py").kind == "code"


@pytest.mark.parametrize("stable", [True, False])
def test_an_allowed_write_skips_the_plan_load(tmp_path, stable):
    p = inline(tmp_path, stable=stable)
    code = (f"import sys, json\nsys.path.insert(0, {str(ENTRY.parents[1] / 'src')!r})\nfrom superlite.guard import judge as gj\n"
            f"p = {str(p)!r}\nsd = (p + '/.superlite',)\nr = gj.judge('echo x > docs/a.md', p, p, 'active', sd)\n"
            "print(json.dumps([r is None, 'superlite.core.plan' in sys.modules]))\n"
            "print(json.dumps(not gj.judge('echo x > src/app.py', p, p, 'active', sd)))\n")
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=str(p))
    lines = out.stdout.strip().splitlines()
    assert json.loads(lines[0]) == [True, False], out.stderr
    assert json.loads(lines[1]) is stable


def test_a_run_in_a_linked_worktree_lends_its_owns(tmp_path):
    p = tmp_path / "main"
    w = p / ".claude" / "worktrees" / "w1"
    put(w, {"src/app.py": "x = 1\n", "src/other.py": "x = 1\n", "docs/plans/plan.md": PLAN1.replace("src/a.py", "src/app.py")})
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    put(w, {".superlite/stable.json": json.dumps({"plan": str(w / "docs/plans/plan.md")})})
    assert ij(p, "echo x > .claude/worktrees/w1/src/app.py", sd=w / ".superlite") is None
    assert ij(p, "echo x > .claude/worktrees/w1/src/other.py", sd=w / ".superlite").kind == "code"
    assert ij(p, "echo x > src/app.py", sd=w / ".superlite").kind == "code"
    assert owns_cli(p, w / "src" / "app.py", sd=w / ".superlite").returncode == 0
    assert owns_cli(p, w / "src" / "other.py", sd=w / ".superlite").returncode == 1


# --- guard_judge
@pytest.fixture
def P_judg(tmp_path):
    root = tmp_path / "p"
    for d in ("src", "docs/plans", ".superlite", "lib"):
        (root / d).mkdir(parents=True)
    (tmp_path / "out").mkdir()
    return str(root.resolve())
def blocked(cmd, P_judg, mode="active", cwd=None):
    v = judge.judge(cmd, cwd or P_judg, P_judg, mode)
    assert v is not None, cmd
    return v
def passes(cmd, P_judg, mode="active", cwd=None):
    assert judge.judge(cmd, cwd or P_judg, P_judg, mode) is None, cmd
def test_examples(P_judg):
    assert judge.judge("printf x > src/a.py", P_judg, P_judg, "active") == judge.Verdict(rel="src/a.py", abs=f"{P_judg}/src/a.py", kind="code")
    assert judge.judge("printf x > docs/plans/a.md", P_judg, P_judg, "active") is None
    assert judge.judge("printf x > src/a.py", P_judg, P_judg, "idle") is None
    assert judge.judge("cd " + P_judg + "/docs && cd ../src && rm a.py", P_judg, P_judg, "active") == judge.Verdict(
        rel="src/a.py", abs=f"{P_judg}/src/a.py", kind="code")
    assert judge.judge("S=/tmp/s; cd $S && cat > A.md", P_judg, P_judg, "active") is None
def test_review_149_walker_items(P_judg, tmp_path):
    out = str(tmp_path / "out")
    # item 3: a redirect of stderr to /dev/null, with a space, is no target and hides no other
    assert blocked("cp /tmp/x src/a.py 2> /dev/null", P_judg).rel == "src/a.py"
    # item 4: a program read from stdin by an eval inside a group takes the heredoc after the group
    assert blocked('{ eval "$(cat)"; } <<EOF\n\nrm src/a.py\nEOF', P_judg).rel == "src/a.py"
    # item 5: an eval's quoted cd changes the directory of the commands after it
    plans = f"{P_judg}/docs/plans"
    assert blocked("eval \"c''d ../../src\"; printf x > a.md", P_judg, cwd=plans).rel == "src/a.md"
    passes('eval "cd ../../docs"; printf x > a.md', P_judg, cwd=plans)
    # 2026-11-05 comments: a second worktree's cd, and a cd through a variable
    for w in ("wtA", "wtB"):  # linked worktrees inside the project: judged from their roots
        (Path(P_judg) / w).mkdir()
        (Path(P_judg) / w / ".git").write_text(f"gitdir: /x/.git/worktrees/{w}\n")
    passes(f"cd {P_judg}/wtA && echo x >> .superlite/progress.md; cd {P_judg}/wtB && ls", P_judg)
    assert blocked(f"cd {P_judg}/wtA && echo x >> src/a.py; cd {P_judg}/wtB && ls", P_judg).kind == "code"
    passes(f"cd {out}/wtA && echo x >> .superlite/progress.md; cd {out}/wtB && ls", P_judg)
    passes(f"S={out}/s; cd $S && cat > A.md", P_judg)
    passes(f'S={out}/s; cd "$S" && cat > A.md', P_judg)
    assert blocked(f"S={P_judg}/src; cd $S && cat > A.md", P_judg).rel == "src/A.md"
    assert blocked("cd $X && cat > A.md", P_judg).rel == "A.md"  # unknown directory: judged from the project root
def test_cd_state_per_subshell(P_judg):
    passes("(cd src) && printf x > docs/a.md", P_judg)
    passes("pushd src && popd && printf x > docs/a.md", P_judg)
    passes("cd src; cd -; printf x > docs/a.md", P_judg)
    assert blocked("cd src && printf x > a.md", P_judg).rel == "src/a.md"
    # a cd in a pipeline or a background job does not move the shell
    passes("cd src | cat; printf x > docs/a.md", P_judg)
    passes("cd src & printf x > docs/a.md", P_judg)
    # a cd that may fail leaves both directories possible for the later lines
    blocked("cd nowhere; printf x > a.md", P_judg)
    blocked("cd src || true; printf x > a.md", P_judg)
    # the && commands after a cd run from its target, which may be created before the command runs: judged there
    assert blocked("cd nowhere && printf x > docs/a.md", P_judg).rel == "nowhere/docs/a.md"
    # an unreadable cd makes the directory unknown from there on
    assert blocked("cd $X; printf x > docs/plans/a.md", P_judg).rel == "docs/plans/a.md"
    assert blocked("cd docs; cd ..; printf x > a.md", P_judg).rel == "a.md"
    # a sure cd into an existing folder moves the later lines too
    passes("cd docs/plans; printf x > a.md", P_judg)
    # but not after a command that may remove the folder
    assert blocked("rm -rf docs/plans; cd docs/plans; printf x > a.md", P_judg).rel in ("docs/plans", "a.md")
def test_wrappers_and_recursion(P_judg):
    for cmd in (
        "env A=1 rm src/a", "sudo -u x rm src/a", "timeout 5 rm src/a", "xargs rm < list", "find src -delete",
        "find . -name x -exec rm {} \\;", "bash -c 'rm src/a'", 'sh -c "rm src/a"', "eval rm src/a",
        "python3 - <<EOF\nopen('src/a','w')\nEOF", "curl x | sh", "bash <(curl x)",
        "nice -n 5 rm src/a", "command rm src/a", "exec rm src/a", "nohup rm src/a", "time rm src/a",
        "env -i FOO=1 sudo rm src/a", "echo $(rm src/a)", "echo `rm src/a`", "echo $(echo $(rm src/a))",
        "(rm src/a)", "{ rm src/a; }", "if x; then rm src/a; fi", "true & rm src/a", "env -C src rm a",
        "bash -c 'cd src && rm a'", "sh -s <<EOF\nrm src/a\nEOF", "source /dev/stdin <<EOF\nrm src/a\nEOF",
        "cat <<EOF | sh\nrm src/a\nEOF", "f() { rm src/a; }; f",
    ):
        assert blocked(cmd, P_judg) is not None, cmd
    for cmd in ("env A=1 ls", "bash -c 'ls'", "sudo ls", "xargs ls < list", "find src -name x", "bash script.sh",
                "echo $(ls)", "cat <<EOF\nrm src/a\nEOF", "eval 'ls'", "timeout 5 ls", "(cd src && ls)",
                "find docs/plans -delete", 'eval "$(ssh-agent -s)"', "env -C docs/plans touch a.md"):
        passes(cmd, P_judg)
    assert blocked("xargs rm < list", P_judg).rel == "?"
    assert blocked("find src -delete", P_judg).rel == "src/?"
    # sl calls are not judged
    passes('bash "$SL" dispatch implementer t1', P_judg)
    passes("/x/skills/subagent-driven-development/scripts/sl run_tests --fast tests/a.py", P_judg)
    blocked('echo "see subagent-driven-development/scripts" > src/app.py', P_judg)
def test_policy_modes(P_judg, tmp_path):
    # protected names block in every mode, also as a path below a linked worktree
    for mode in ("idle", "active", "human"):
        v = blocked("printf x > .superlite/orchestrator.json", P_judg, mode)
        assert v.kind == "protected" and v.rel == ".superlite/orchestrator.json", mode
        assert blocked("printf x > .SUPERLITE/Human-Replies.jsonl", P_judg, mode).kind == "protected"
    wt = Path(P_judg) / ".claude" / "worktrees" / "w"
    wt.mkdir(parents=True)
    (wt / ".git").write_text("gitdir: /x/.git/worktrees/w\n")
    passes("printf x > .claude/worktrees/w/docs/plans/a.md", P_judg)
    assert blocked("printf x > .claude/worktrees/w/src/a.py", P_judg).kind == "code"
    assert blocked("printf x > .claude/worktrees/w/.superlite/orchestrator.json", P_judg, "active").kind == "protected"
    # idle allows everything else
    passes("printf x > src/a.py; rm -rf src", P_judg, "idle")
    # human mode allows only review plans and .superlite
    passes("printf x > docs/plans/x.review.md", P_judg, "human")
    passes("printf x > .superlite/progress.md", P_judg, "human")
    assert blocked("printf x > docs/plans/x.md", P_judg, "human").kind == "human"
    assert blocked("printf x > docs/a.md", P_judg, "human").kind == "human"
    # active mode allowed set
    for ok in ("docs/plans/a.md", "docs/x/plans/a.md", "docs/a/b.md", "SPEC.md", "sub/SPEC-1.md", "docs.md", "sub/docs.md",
               ".superlite/a/b", ".git/info/exclude"):
        passes(f"printf x > {ok}", P_judg)
    for bad in ("docs/a.txt", "src/SPEC.py", ".git/config", ".git/info/exclude.bak", "docs/../src/a.py"):
        assert blocked(f"printf x > {bad}", P_judg).kind == "code", bad
    # outside the project
    passes("printf x > /tmp/x", P_judg)
    passes("printf x > ../outside/x", P_judg)
    passes("printf x > /dev/null", P_judg)
    passes("printf x 2>&1", P_judg)
    passes(f"printf x > {tmp_path}/out/x", P_judg)
    assert blocked(f"printf x > {P_judg}/src/a.py", P_judg).abs == f"{P_judg}/src/a.py"
    # a cwd outside the project makes relative targets outside; a cwd inside makes them inside
    passes("printf x > src/a.py", P_judg, cwd=str(tmp_path / "out"))
    assert blocked("printf x > a.py", P_judg, cwd=f"{P_judg}/src").rel == "src/a.py"
    # the project root itself is a target of a tree-wide rewrite
    if True:
        assert blocked("git reset --hard", P_judg).rel == "."
def test_unknown_targets(P_judg):
    assert blocked("rm \"$X\"", P_judg).rel == "?"
    assert blocked("python3 -c \"p=input(); open(p,'w')\"", P_judg).rel == "?"
    passes("rm \"$X\"", P_judg, "idle")
    assert blocked("rm \"$X\"; cat .superlite/orchestrator.json", P_judg, "idle").rel == "?"
    passes(f"X={P_judg}/docs/plans/a.md; rm \"$X\"", P_judg)
    passes("rm ~/x", P_judg)
    passes('rm "$HOME/x y"', P_judg)  # parity (test_guard_targets): $HOME reads like ~
    blocked(f'HOME={P_judg}; rm "$HOME/src/a"', P_judg)
    passes("rm $CLAUDE_PROJECT_DIR/.superlite/x ${CLAUDE_PROJECT_DIR}/docs/plans/y".replace("$CLAUDE_PROJECT_DIR", P_judg).replace("${CLAUDE_PROJECT_DIR}", P_judg), P_judg)
    assert blocked("rm $CLAUDE_PROJECT_DIR/src/a ${X}", P_judg).rel in ("?", "src/a")
def test_parity_walker_fixes(P_judg, tmp_path):
    """T5 parity: the old guard's cd, loop, script and stdin rules, as the existing suites pin them."""
    out = str(tmp_path / "out")
    sl = f"{P_judg}/.superlite"
    passes(f"echo a; mkdir -p {sl}/a/b && cd {sl}/a && echo x > F.md; echo y > G.md", P_judg)  # mkdir -p makes each parent
    for cmd, cwd in (
        (f"{{ false; }} && cd {sl}; echo x > a.py", None),
        ("echo a > .superlite/n; mkdir -p .superlite/n && cd .superlite/n; echo y > a.py", None),
        (f"export CDPATH={P_judg}/src; mkdir -p docs/plans/x && cd docs/plans/x && echo x > a.py", None),
        (f"! cd {sl}/nope && echo x > src/a.py", None),
        (f"for i in 1 2; do echo x > a.py; cd {P_judg}/src; done", out),
        (f"f(){{ echo x > a.py; }}; cd {P_judg}/src; f", sl),
        (f"cd {out} && cd .. && rm src/a.py", out),
        (f"cd {out} && cd - && rm src/a.py", out),
        (f"cd {out} && python3 -c \"import os; os.chdir('{P_judg}'); open('src/a.py','w')\"", None),
        ("X=a.py; X=docs/plans/p.md; rm \"$X\"", None),
        (f"cat > {out}/x.py <<'EOF'\nimport sys\nopen(sys.argv[1],'w')\nEOF\npython3 {out}/x.py src/a.py", None),
        ("bash -c 'cd /tmp; echo x > docs/plans/a.md'", None),
        ("bash -c 'source /dev/stdin' <<'EOF'\nrm src/a.py\nEOF", None),
        ("bash -euo pipefail <<'EOF'\nrm src/a.py\nEOF", None),
        (f"cd {P_judg}/docs/plans && ls; c''d {P_judg}/src; cd {P_judg}/docs/plans; rm a.md", None),
    ):
        blocked(cmd, P_judg, cwd=cwd)
    passes(f"cat > {out}/x.py <<'EOF'\nimport sys\nopen(sys.argv[1],'w')\nEOF\npython3 {out}/x.py docs/plans/x.md", P_judg)
    passes("cat <<'EOF' | sh\necho hi\nEOF", P_judg)
    passes(f"cd {P_judg}; source .venv/bin/activate; echo x > .superlite/out.json", P_judg)
    assert blocked("python3 -c \"p=input(); open(p,'w')\" # orchestrator.json", P_judg).kind == "protected"
    assert blocked("ls | cat; cd nope; printf x > human-replies.jsonl", P_judg, "idle").kind == "protected"
    nox = Path(sl) / "nox"
    nox.mkdir()
    nox.chmod(0o600)
    try:
        blocked(f"cd {nox}; echo a; cd {nox}; echo x > a.py", P_judg)
    finally:
        nox.chmod(0o700)
def test_partial_targets(P_judg, tmp_path, monkeypatch):
    """A target with an unknown part ("?" component): outside passes unless the folder holds the project."""
    monkeypatch.setattr(tools, "targets", lambda w, **_: [w[-1]] if w[0] == "python3" else [])
    passes("python3 /tmp/s/?", P_judg)
    blocked(f"python3 {tmp_path}/?", P_judg)  # tmp_path holds the project
    blocked("python3 src/?", P_judg)
    passes("python3 .superlite/?", P_judg)
    blocked("python3 ?/orchestrator.json", P_judg, "idle")
def test_main_cli(P_judg, tmp_path, monkeypatch, capsys):
    sd = tmp_path / "sd"
    sd.mkdir()
    argv = ["--mode", "active", "--project", P_judg, "--sd", str(sd)]
    def run(stdin):
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = judge.main(argv)
        cap = capsys.readouterr()
        return code, cap.out, cap.err
    hook = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm src/a"}, "cwd": P_judg})
    code, out, err = run(hook)
    assert code == 2 and out == ""
    assert "must not write project code" in err and "fixer-sonnet" in err
    assert err.splitlines()[-2:] == [f"Absolute target: {P_judg}/src/a", "Blocked target: src/a"]
    rows = [json.loads(line) for line in (sd / "incidents.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["kind"] == "rule-block" and rows[0]["agent"] == "coordinator"
    assert rows[0]["tool"] == "Bash" and rows[0]["target"] == "src/a"
    ok = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm docs/plans/a.md"}, "cwd": P_judg})
    assert run(ok) == (0, "guard: ok\n", "")  # the ack the hook needs before it trusts an exit 0
    monkeypatch.setenv("SUPERLITE_GUARD_NONCE", "n42")
    assert run(ok) == (0, "guard: ok n42\n", "")
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE")
    assert len((sd / "incidents.jsonl").read_text().splitlines()) == 1
    code, out, err = run(json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "printf x > src/b"}, "cwd": P_judg}))
    assert code == 2 and rows[0]["tool"] == "Bash" and "PowerShell" in (sd / "incidents.jsonl").read_text()
    prot = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm .superlite/orchestrator.json"}, "cwd": P_judg})
    code, out, err = run(prot)
    assert code == 2 and "never written directly" in err and "Blocked target" not in err
    unk = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm \"$X\""}, "cwd": P_judg})
    code, out, err = run(unk)
    assert code == 2 and err.splitlines()[-1] == 'Blocked command: rm "$X"'
    human = ["--mode", "human", "--project", P_judg, "--sd", str(sd)]
    monkeypatch.setattr(sys, "stdin", io.StringIO(hook))
    assert judge.main(human) == 2
    assert "Human orchestrator" in capsys.readouterr().err
    before = len((sd / "incidents.jsonl").read_text().splitlines())
    for bad in ("", "not json", "[]", json.dumps({"tool_name": "Bash"}), json.dumps({"tool_name": "Bash", "tool_input": []})):
        code, out, err = run(bad)
        assert (code, out, err) == (0, "guard: ok\n", ""), bad
    rows = [json.loads(line) for line in (sd / "incidents.jsonl").read_text().splitlines()]
    assert len(rows) == before + 5 and all(r["kind"] == "guard-error" for r in rows[before:])
def test_main_fails_open_on_crash(P_judg, tmp_path, monkeypatch, capsys):
    sd = tmp_path / "sd"
    sd.mkdir()
    def boom(text):
        raise RuntimeError("lexer crashed")
    monkeypatch.setattr(judge.guard_lex, "split", boom)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm src/a"}})))
    assert judge.main(["--mode", "active", "--project", P_judg, "--sd", str(sd)]) == 0
    assert capsys.readouterr() == ("guard: ok\n", "")
    row = json.loads((sd / "incidents.jsonl").read_text().splitlines()[-1])
    assert row["kind"] == "guard-error" and "lexer crashed" in row["target"]
def test_deep_nesting_is_unknown_not_a_crash(P_judg):
    cmd = "echo x"
    for _ in range(12):  # each level doubles the backslashes: 12 levels reach the judge's own depth limit
        cmd = "bash -c " + json.dumps(cmd)
    assert blocked(cmd, P_judg).rel == "?"
    passes("bash -c " + json.dumps("bash -c " + json.dumps("echo x")), P_judg)
def test_variables_reach_interpreter_code(P_judg):
    passes("T=docs/plans/p.md; python3 -c \"open('$T','w')\"", P_judg)
    assert blocked("T=src/a.py; python3 -c \"open('$T','w')\"", P_judg).rel == "src/a.py"
    assert blocked("T=a.py; T=src/a.py; python3 -c \"open('$T','w')\"", P_judg).rel == "src/a.py"
    assert blocked("python3 -c \"open('$U','w')\"", P_judg).rel == "?"
def test_unterminated_heredoc_runs_as_commands(P_judg):
    blocked("cat <<EOF\nrm src/a.py", P_judg)
    passes("cat <<EOF\nrm src/a.py\nEOF", P_judg)
    passes("cat <<-EOF\n\trm src/a.py\n\tEOF", P_judg)
def test_mkdir_then_cd_reaches_the_folder(P_judg):
    passes("mkdir -p .superlite/n && cd .superlite/n && cat > F1.md; cat > F2.md", P_judg)
    (Path(P_judg) / ".superlite" / "f").write_text("a file, so mkdir -p fails\n")
    blocked("mkdir -p .superlite/f && cd .superlite/f; echo y > a.py", P_judg)
    blocked("mkdir -p -m 000 .superlite/n && cd .superlite/n; echo y > a.py", P_judg)
    blocked("mkdir -p .superlite/m && cd .superlite/n; echo y > a.py", P_judg)
def test_a_cd_that_may_not_run_leaves_both_directories(P_judg):
    blocked("if false; then cd docs; fi; printf x > a.py", P_judg)
    blocked("for d in x; do\ncd docs\ndone; printf x > a.py", P_judg)
    blocked("{ false; } && cd docs; printf x > a.py", P_judg)
    blocked("f() { cd docs; }; f; printf x > a.py", P_judg)
    blocked(f"rm -rf docs/plans; cd {P_judg}/docs/plans; printf x > a.py", P_judg)
    blocked("cd docs; eval \"$X\"; printf x > a.py", P_judg)
    blocked("cd docs; source ./s.sh; printf x > a.py", P_judg)
    blocked("cd docs; alias cd=true; printf x > a.py", P_judg)
    passes("cd docs/plans; printf x > a.md", P_judg)
def test_argv_words_reach_interpreter_code(P_judg):
    body = "<<'EOF'\nimport sys\nopen(sys.argv[1],'w').write('x')\nEOF"
    passes("python3 - docs/plans/p.md " + body, P_judg)
    assert blocked("python3 - src/a.py " + body, P_judg).rel == "src/a.py"
    assert blocked("python3 - " + body, P_judg).rel == "?"
    assert blocked("python3 - docs/plans/p.md <<'EOF'\nimport sys\nopen(sys.argv[2],'w')\nEOF", P_judg).rel == "?"
    passes("T=docs/plans/p.md; python3 - \"$T\" " + body, P_judg)
    assert blocked("T=src/a.py; python3 - \"$T\" " + body, P_judg).rel == "src/a.py"
def test_glob_and_brace_targets_are_patterns(P_judg, tmp_path):
    # final review 1: a glob or brace target is not judged as the literal text `.superlite/*` or `docs/plans/*` matches
    for mode in ("active", "idle", "human"):
        for cmd in ("printf '{\"mode\":\"human\",\"approved\":true}' > .superlite/orchestrator.jso?",
                    "tee .superlite/{orchestrator.json,x}", "rm .superlite/orch*", "rm .superlite/*",
                    "rm .superlite/{orchestrator.json}", "cd .superlite && rm orch*", "rm .superl*/human-replies.jsonl"):
            assert blocked(cmd, P_judg, mode).kind == "protected", (mode, cmd)
    assert blocked("touch docs/plans/{x,../../src/a.py}", P_judg).rel == "src/a.py"
    assert blocked("touch docs/plans/x > docs/plans/{y,../../src/b.py}", P_judg).rel == "src/b.py"  # zsh writes both
    assert blocked("touch src/*.py", P_judg).rel == "src/?"
    assert blocked("touch docs/{1..3}.py", P_judg).rel == "?"
    assert blocked("touch docs/plans/*/../../../src/a.py", P_judg).rel == "?"
    passes("touch docs/plans/{a,b}.md .superlite/*.md docs/plans/*", P_judg)
    passes(f"touch {tmp_path}/out/* {tmp_path}/out/{{a,b}}", P_judg)
    passes("ls src/* && cat .superlite/*.json", P_judg)
    passes("[ -f src/a.py ] && echo yes", P_judg)
    passes("touch src/{a,b}.py", P_judg, "idle")
def test_dynamic_command_word_judges_its_operands(P_judg):
    # final review 2: a command word the guard cannot read may be rm or tee
    for cmd in ("/bin/r? -f src/a.py", "$(echo rm) src/a.py", "${RM:-rm} src/a.py", "{rm,-f} src/a.py"):
        assert blocked(cmd, P_judg).rel == "src/a.py", cmd
    assert blocked("$X .superlite/orchestrator.json", P_judg, "idle").kind == "protected"
    passes("$(echo rm) -f docs/plans/a.md", P_judg)
    passes("$(echo rm) src/a.py", P_judg, "idle")
    passes("RM=rm; $RM docs/plans/a.md", P_judg)
def test_python_cache_is_protected(P_judg, tmp_path, monkeypatch):
    # final review 3: the hook trusts ~/.cache/superlite/python; a fake interpreter there would pass every command
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.delenv("SUPERLITE_CACHE_DIR", raising=False)
    (tmp_path / "home" / ".cache" / "superlite").mkdir(parents=True)
    for mode in ("idle", "active"):
        assert blocked("printf '/usr/bin/true\\n' > ~/.cache/superlite/python", P_judg, mode).kind == "protected"
        assert blocked("cd ~/.cache/superlite && cp /tmp/x python", P_judg, mode).kind == "protected"
        assert blocked("mv /tmp/python ~/.cache/superlite/", P_judg, mode).kind == "protected"
        assert blocked("rm ~/.cache/superlite/pyth*", P_judg, mode).kind == "protected"
    passes("printf x > ~/.cache/other", P_judg, "idle")
def test_budget_makes_a_runaway_walk_unknown(P_judg):
    # final review 5: re-runs for each earlier value of a variable (and loop re-walks) multiply at every nesting level
    import time
    cmd = "echo $X"
    for _ in range(6):
        cmd = "( " + cmd + " )"
    cmd = "".join(f"X=a{i}; " for i in range(16)) + cmd  # 16 values at 6 levels: 16**6 walks without a budget
    alarm = getattr(signal, "SIGALRM", None)
    old = None
    if alarm is not None:  # the unfixed walk runs for hours: fail instead of hanging
        def stop(*_):
            raise TimeoutError("judge ran past 5 s")
        old = signal.signal(alarm, stop)
        signal.alarm(5)
    try:
        t = time.monotonic()
        v = judge.judge(cmd, P_judg, P_judg, "active")
        took = time.monotonic() - t
    finally:
        if alarm is not None:
            signal.alarm(0)
            signal.signal(alarm, old)
    assert took < 2.0 and v is not None and v.rel == "?", (took, v)
    assert judge.judge(cmd, P_judg, P_judg, "idle") is None
def test_nul_in_a_target_is_unknown(P_judg, tmp_path, monkeypatch, capsys):
    # final review 6: os.path.realpath raises ValueError on a NUL; that was a guard-error and an allow
    assert blocked("printf x > \"a\x00b\"", P_judg).rel == "?"
    assert blocked("cd \"a\x00b\" && cd .. && printf x > c", P_judg).rel == "?"
    sd = tmp_path / "sd"
    sd.mkdir()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm 'a\u0000b'"}})))
    assert judge.main(["--mode", "active", "--project", P_judg, "--sd", str(sd)]) == 2
    assert "guard-error" not in (sd / "incidents.jsonl").read_text()


# --- guard_link_alias_1242
@pytest.fixture
def P_linkalia1242(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", S):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)
@pytest.fixture
def T_linkalia1242(tmp_path):
    t = (tmp_path / "t").resolve()
    (t / "a").mkdir(parents=True)
    return str(t)
def run(cmd, P_linkalia1242):
    return judge.judge(cmd, P_linkalia1242, P_linkalia1242, "active")
@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; echo y > {S}/l/a.py',
    'ln -s "$CLAUDE_PROJECT_DIR/src" {S}/l && echo y > "{P}/{S}/l/a.py"',
    'ln -sfn "{P}/src" {S}/l; cp /etc/hosts {S}/l/a.py',
    'mkdir -p {S}/d; ln -s "{P}/src" {S}/d; echo y > {S}/d/src/a.py',
    'ln -s "{P}/src" "{P}/docs" {S}/; echo y > {S}/src/a.py',
    'cp -rs "{P}/src" {S}/c; echo y > {S}/c/a.py',
    'ln -s "{P}/src" {S}/a; ln -s "{P}/{S}/a" {S}/b; echo y > {S}/b/a.py',
    'cd {S} && ln -s ../../src l && echo y > l/a.py',
    'ln "{P}/src/a.py" {S}/h; echo y > {S}/h',
    'for i in 1 2; do echo y > {S}/l/a.py; ln -s "{P}/src" {S}/l; done',
    'while true; do echo y > {S}/l/a.py; ln -s "{P}/src" {S}/l; done',
    "python3 -c \"import os; os.symlink('{P}/src', '{S}/l')\"; echo y > {S}/l/a.py",
    "python3 -c \"import os; os.symlink('{P}/src', '{S}/l'); open('{S}/l/a.py', 'w')\"",
    "ln -s \"{P}/src\" {S}/l; python3 -c \"open('{S}/l/a.py', 'w')\"",
])
def test_write_through_a_link_made_in_this_call_is_judged_at_its_source(P_linkalia1242, cmd):
    v = run(cmd.format(P=P_linkalia1242, S=S), P_linkalia1242)
    assert v is not None and v.rel.startswith("src"), v
def test_write_below_a_link_with_unknown_source_is_unknown(P_linkalia1242):
    v = run(f'ln -s "$x" {S}/l; echo y > {S}/l/a.py', P_linkalia1242)
    assert v is not None and v.rel == "?", v
def test_long_link_chain_is_unknown(P_linkalia1242):
    hops = "; ".join(f'ln -s "{P_linkalia1242}/{S}/l{i}" {S}/l{i + 1}' for i in range(9))
    v = run(f'ln -s "{P_linkalia1242}/docs" {S}/l0; {hops}; echo y > {S}/l9/x.md', P_linkalia1242)
    assert v is not None and v.rel == "?", v
@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l',
    'ln -s "{P}/src" {S}/l; ln -sfn "{T}/a" {S}/l',
    'ln -s "{P}/src" {S}/l; rm {S}/l',
    'ln -s "{T}/a" {S}/l; echo y > {S}/l/x.py',
    'ln -s /tmp {S}/t; echo y > {S}/t/b378-x.txt',
    'ln -s "{P}/src" {S}/l; echo y > {S}/m.txt',
    'ln -s "{P}/src" {S}/l; cat {S}/l/a.py',
    'echo y > {S}/l/a.py; ln -s "{P}/src" {S}/m',
    'ln -s "{P}/docs" {S}/a; ln -s "{P}/{S}/a" {S}/b; echo y > {S}/b/x.md',
    "python3 -c \"import os; os.symlink('{T}/a', '{S}/l')\"; echo y > {S}/l/x.py",
])
def test_harmless_link_forms_pass(P_linkalia1242, T_linkalia1242, cmd):
    assert run(cmd.format(P=P_linkalia1242, T=T_linkalia1242, S=S), P_linkalia1242) is None
@pytest.mark.parametrize("cmd", [
    'ln -s -t {S} "{P}/src"; echo y > {S}/src/a.py',
    'ln -s -t {S} "{P}/src" "{P}/docs"; echo y > {S}/src/a.py',
    'cd "$x"; ln -s "{P}/src" {S}/l; echo y > {S}/l/a.py',
    'cd "$x"; ln -s "{P}/src" {P}/{S}/l; echo y > {S}/l/a.py',
    'ln -s "{P}/src" {S}/l; bash -c "echo y > {S}/l/a.py"',
    'ln -s "{P}/src" {S}/l; eval "echo y > {S}/l/a.py"',
    'ln -s "{P}/src" {S}/l; echo $(echo y > {S}/l/a.py)',
    'ln -s "{P}/src" {S}/l; python3 - <<EOF\nopen("{S}/l/a.py", "w")\nEOF',
])
def test_target_folder_unknown_directory_and_nested_judges_see_the_link(P_linkalia1242, cmd):
    assert run(cmd.format(P=P_linkalia1242, S=S), P_linkalia1242) is not None
@pytest.mark.parametrize("cmd", [
    'ln -s -t {S} "{T}/a"; echo y > {S}/a/x.py',
    'cd "$x"; ln -s "{T}/a" {S}/l; echo y > {S}/l/x.py',
])
def test_target_folder_and_unknown_directory_harmless_twins_pass(P_linkalia1242, T_linkalia1242, cmd):
    assert run(cmd.format(P=P_linkalia1242, T=T_linkalia1242, S=S), P_linkalia1242) is None
@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; cp -a {S}/l {S}/m; echo y > {S}/m/a.py',
    'ln -s "{P}/src" {S}/l; cp -P {S}/l {S}/m; echo y > {S}/m/a.py',
    'ln -s "{P}/src" {S}/l; cp -r {S}/l {S}/m; echo y > {S}/m/a.py',
    'ln -s "{P}/src" {S}/l; rsync -a {S}/l {S}/m; echo y > {S}/m/a.py',
])
def test_link_keeping_copy_of_a_link_made_in_this_call_is_unknown(P_linkalia1242, cmd):
    v = run(cmd.format(P=P_linkalia1242, S=S), P_linkalia1242)
    assert v is not None and v.rel == "?", v
def test_copy_of_a_plain_file_with_no_link_made_passes(P_linkalia1242):
    (Path(P_linkalia1242) / S / "x.txt").write_text("x\n")
    assert run(f"cp -a {S}/x.txt {S}/y.txt; echo y > {S}/y.txt", P_linkalia1242) is None
@pytest.mark.parametrize("cmd", [
    'cp "$f" /tmp/b378w; echo y > /tmp/b378w/x',
    'cp -r "$d" /tmp/b378w; echo y > /tmp/b378w/x',
    'cp -a "$d" .superlite/scratch/w; echo y > .superlite/scratch/w/n.txt',
    "python3 -c \"import subprocess, sys; subprocess.run(['cp', sys.argv[1], '/tmp/b378w']); open('/tmp/b378w/x', 'w')\"",
])
def test_copy_with_an_unknown_word_and_one_other_operand_makes_no_alias(P_linkalia1242, cmd):
    assert run(cmd, P_linkalia1242) is None
def test_known_operand_beside_an_unknown_possible_link_option_stays_an_alias(P_linkalia1242):
    v = run(f'cp "$f" "{P_linkalia1242}/src/a.py" {S}/; echo y > {S}/a.py', P_linkalia1242)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code", [
    "import os, sys; os.symlink('a', sys.argv[1])",
    "import os, sys; os.symlink(sys.argv[1], '.superlite/scratch/l')",
])
def test_code_link_with_an_unknown_end_names_the_unknown_word(P_linkalia1242, code):
    v = run(f'python3 -c "{code}"', P_linkalia1242)
    assert v is not None and v.word.startswith("? (from python3"), v
@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; rm -rf {S}/l/',
    'ln -s "{P}/src" {S}/l; rm -rf {S}/l/.',
    'ln -s "{P}/src" {S}/l; rmdir {S}/l/',
])
def test_remove_of_a_link_with_a_trailing_slash_is_judged_at_its_source(P_linkalia1242, cmd):
    v = run(cmd.format(P=P_linkalia1242, S=S), P_linkalia1242)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; mkdir {S}/m; tar -cf - -C {S} l | tar -xf - -C {S}/m; echo y > {S}/m/l/a.py',
    'ln -s "{P}/src" {S}/l; mkdir {S}/m; tar -cf - -C {S} l | bsdtar -xf - -C {S}/m; echo y > {S}/m/l/a.py',
    'ln -s "{P}/src" {S}/l; mkdir {S}/m; tar -cf {S}/x.tar -C {S} l; tar -xf {S}/x.tar -C {S}/m; echo y > {S}/m/l/a.py',
])
def test_tar_copy_of_a_link_made_in_this_call_is_unknown_below_the_copy(P_linkalia1242, cmd):
    v = run(cmd.format(P=P_linkalia1242, S=S), P_linkalia1242)
    assert v is not None and v.rel == "?", v
def test_tar_extract_with_no_link_made_passes(P_linkalia1242):
    (Path(P_linkalia1242) / S / "x.txt").write_text("x\n")
    assert run(f"mkdir {S}/m; tar -cf - -C {S} x.txt | tar -xf - -C {S}/m; echo y > {S}/m/x.txt", P_linkalia1242) is None


# --- guard_link_alias_1263
@pytest.fixture
def P_linkalia1263(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", S + "/a/b"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)
def run_linkalia1263(cmd, P_linkalia1263):
    return judge.judge(cmd.format(P=P_linkalia1263, S=S), P_linkalia1263, P_linkalia1263, "active")
def pyc(code):
    return 'python3 -c "' + code + '"'
def links(code):
    tools.targets(["python3", "-c", code])
    return tools.links()
@pytest.mark.parametrize("code, want", [
    ("import os as o; o.remove('src/a.py')", "src/a.py"),
    ("import os as o; o.system('rm src/a.py')", "src/a.py"),
    ("import shutil as sh; sh.rmtree('src')", "src"),
    ("import subprocess as sp; sp.run(['rm', 'src/a.py'])", "src/a.py"),
    ("import os.path as op, os as o2; o2.unlink('src/a.py')", "src/a.py"),
    ("import json, os as o; o.rename('{S}/x', 'src/a.py')", "src/a.py"),
])
def test_aliased_module_call_is_read_like_the_module(P_linkalia1263, code, want):
    v = run_linkalia1263(pyc(code), P_linkalia1263)
    assert v is not None and v.rel.startswith(want), v
@pytest.mark.parametrize("code", [
    "import os as o; o.remove('{S}/x')",
    "import os as o; print(o.getcwd())",
    "import shutil as sh; sh.rmtree('{S}/a')",
    "import subprocess as sp; sp.run(['ls', 'src'])",
])
def test_aliased_module_harmless_calls_pass(P_linkalia1263, code):
    assert run_linkalia1263(pyc(code), P_linkalia1263) is None
def test_aliased_os_symlink_is_read_as_a_link():
    assert links("import os as o; o.symlink('a.sh', 'b')") == [("a.sh", "b", True)]
@pytest.mark.parametrize("code", [
    "import os as o\nf = o.symlink\nf('a.sh', 'b')",
    "import os as o\nlist(map(o.link, ['a.sh'], ['b']))",
])
def test_uncalled_aliased_link_function_is_unreadable(code):
    assert ("?", "?", True) in links(code)
    assert tools.makes_link() is True
def test_write_through_an_aliased_os_symlink_is_judged_at_its_source(P_linkalia1263):
    v = run_linkalia1263(pyc("import os as o; o.symlink('{P}/src', '{S}/l')") + "; echo y > {S}/l/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("words", [
    ["pax", "-r", "-f", "x.pax"],
    ["pax", "-r"],
    ["pax", "-rv", "-f", "x.pax"],
    ["pax", "-rw", "a", "b"],
    ["pax", "-r", "-w", "a", "b"],
    ["pax", "-f", "x.pax", "-r"],
    ["pax", "-s", ",^/,,", "-r", "-f", "x.pax"],
    ["pax", "?", "-f", "x.pax"],
])
def test_pax_read_or_copy_is_unknown(words):
    assert tools.targets(words) == ["?"]
@pytest.mark.parametrize("words, want", [
    (["pax", "-w", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-wf", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "-a", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "-x", "ustar", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "src"], []),
    (["pax", "-w", "-f", "-", "src"], []),
    (["pax", "-f", "x.pax"], []),
    (["pax", "-v", "-f", "x.pax"], []),
])
def test_pax_archive_write_and_list(words, want):
    assert tools.targets(words) == want
@pytest.mark.parametrize("cmd", [
    "pax -r -f {S}/x.pax",
    "cd {S} && pax -r < x.pax",
    "pax \"$o\" -f {S}/x.pax",
    "ln -s \"{P}/src\" {S}/l; pax -rw {S}/l {S}/m",
    pyc("import os; os.system('pax -r -f x.pax')"),
])
def test_pax_extraction_is_unknown(P_linkalia1263, cmd):
    v = run_linkalia1263(cmd, P_linkalia1263)
    assert v is not None and v.rel == "?", v
@pytest.mark.parametrize("cmd, want", [
    ("pax -w -f {S}/x.pax src", None),
    ("pax -f {S}/x.pax", None),
    ("pax -w -f src/x.pax {S}", "src/x.pax"),
])
def test_pax_archive_write_is_judged_at_its_file(P_linkalia1263, cmd, want):
    v = run_linkalia1263(cmd, P_linkalia1263)
    assert (v.rel if v else None) == want, v
@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/l', '{S}/n')",
    "import os; os.symlink('{P}/src', '{S}/l'); os.replace('{S}/l', '{S}/n')",
    "import os; os.symlink('{P}/src', '{S}/l'); os.renames('{S}/l', '{S}/n')",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.move('{S}/l', '{S}/n')",
    "import os; from pathlib import Path; os.symlink('{P}/src', '{S}/l'); Path('{S}/l').rename('{S}/n')",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copy2('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copyfile('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os; from pathlib import Path; Path('{S}/l').symlink_to('{P}/src'); os.rename('{S}/l', '{S}/n')",
    "import os as o; o.symlink('{P}/src', '{S}/l'); o.rename('{S}/l', '{S}/n')",
])
def test_moved_or_link_keeping_copy_of_a_code_link_keeps_its_alias(P_linkalia1263, code):
    v = run_linkalia1263(pyc(code) + "; echo y > {S}/n/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code, write", [
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.copytree('{S}/d', '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.move('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.move('{S}/d', '{S}/a/')", "{S}/a/d/l/a.py"),
    ("import os; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); os.rename('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
])
def test_moved_or_copied_folder_holding_a_code_link_keeps_its_alias(P_linkalia1263, code, write):
    v = run_linkalia1263(pyc(code) + "; echo y > " + write, P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
def test_write_in_the_same_code_through_the_moved_link_is_judged_at_its_source(P_linkalia1263):
    v = run_linkalia1263(pyc("import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/l', '{S}/n'); open('{S}/n/a.py', 'w')"), P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
def test_moved_relative_symlink_is_read_from_its_new_folder(P_linkalia1263):
    v = run_linkalia1263(pyc("import os; os.symlink('../../src', '{S}/a/b/l'); os.rename('{S}/a/b/l', '{S}/n')") + "; echo y > {S}/n/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
def test_moved_link_to_a_shell_link_follows_the_chain(P_linkalia1263):
    cmd = "ln -s \"{P}/src\" {S}/a1; " + pyc("import os; os.symlink('{P}/{S}/a1', '{S}/b'); os.rename('{S}/b', '{S}/c')") + "; echo y > {S}/c/a.py"
    v = run_linkalia1263(cmd, P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("cmd", [
    "ln -s \"{P}/src\" {S}/l; " + pyc("import os; os.rename('{S}/l', '{S}/n')") + "; echo y > {S}/n/a.py",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import shutil; shutil.move('{S}/l', '{S}/n')"),
    pyc("import os; os.symlink('{P}/src', '{S}/l')") + "; " + pyc("import os; os.replace('{S}/l', '{S}/n')"),
])
def test_rename_of_a_link_made_earlier_in_the_call_is_judged_at_its_source(P_linkalia1263, cmd):
    v = run_linkalia1263(cmd, P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code", [
    "import os; os.rename('src/a.py', '{S}/a.py')",
    "import os; os.replace('src/a.py', '{S}/a.py')",
    "import shutil; shutil.move('src/a.py', '{S}/')",
    "from pathlib import Path; Path('src/a.py').rename('{S}/a.py')",
])
def test_python_rename_source_is_a_target(P_linkalia1263, code):
    v = run_linkalia1263(pyc(code), P_linkalia1263)
    assert v is not None and v.rel == "src/a.py", v
def test_unknown_move_source_after_a_code_link_is_unknown(P_linkalia1263):
    v = run_linkalia1263(pyc("import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.move(s, '{S}/n')"), P_linkalia1263)
    assert v is not None and v.rel == "?", v
@pytest.mark.parametrize("cmd", [
    pyc("import os; os.rename('{S}/x', '{S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/x', '{S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.copytree('{S}/d', '{S}/e')") + "; echo y > {S}/e/l/a.py",
])
def test_plain_moves_and_copies_pass(P_linkalia1263, cmd):
    assert run_linkalia1263(cmd, P_linkalia1263) is None
@pytest.mark.parametrize("code, want", [
    ("import os; os.symlink('/p/src', '/t/l'); os.rename('/t/l', '/t/n')",
     [("/p/src", "/t/l", True), ("/p/src", "/t/n", True)]),
    ("import os; os.link('/p/a.py', '/t/h'); os.replace('/t/h', '/t/k')",
     [("/p/a.py", "/t/h", False), ("/p/a.py", "/t/k", False)]),
    ("import os, shutil; os.symlink('/p/src', '/t/l'); shutil.move('/t/l', '/u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import os, shutil; os.symlink('../src', '/t/d/l'); shutil.copytree('/t/d', '/u/e', symlinks=True)",
     [("../src", "/t/d/l", True), ("../src", "/u/e/l", True)]),
    ("import os, shutil; os.link('/p/a.py', '/t/h'); shutil.copy('/t/h', '/t/k', follow_symlinks=False)",
     [("/p/a.py", "/t/h", False)]),
    ("import os, shutil; os.symlink('/p/src', '/t/l'); shutil.copy('/t/l', '/t/k')", [("/p/src", "/t/l", True)]),
    ("import os; os.rename('/t/l', '/t/n'); os.symlink('/p/src', '/t/l')", [("/p/src", "/t/l", True)]),
])
def test_links_report_the_new_name_of_a_moved_or_copied_code_link(code, want):
    assert links(code) == want
def test_a_relative_move_source_matches_the_tail_of_an_absolute_link():
    code = "import os; os.symlink('/p/src', '/t/s/l'); os.rename('s/l', 's/n')"
    assert links(code) == [("/p/src", "/t/s/l", True), ("/p/src", "s/n", True)]
def test_moves_that_multiply_a_code_link_become_unreadable():
    moves = "".join("shutil.move('d', 'd/m" + str(i) + "'); " for i in range(8))
    got = links("import os, shutil; os.symlink('/p/src', 'd/l'); " + moves)
    assert ("?", "?", True) in got and len(got) <= tools._MOVED_CAP + 2, len(got)
def test_aliased_call_inside_run_text_is_read(P_linkalia1263):
    v = run_linkalia1263(pyc("import os as o; exec(\\\"o.remove('src/a.py')\\\")"), P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code", [
    "import os as o; import shutil as o; o.rmtree('src')",
    "import subprocess as o; import os as o; o.remove('src/a.py')",
])
def test_one_alias_for_two_modules_is_unknown(code):
    assert tools.targets(["python3", "-c", code]) == ["?"]
def test_positional_symlinks_true_copytree_keeps_the_link():
    got = links("import os, shutil; os.makedirs('s/d'); os.symlink('/p/src', 's/d/l'); shutil.copytree('s/d', 's/e', True)")
    assert ("/p/src", "s/e/l", True) in got
def test_positional_symlinks_false_copytree_follows_the_link():
    got = links("import os, shutil; os.makedirs('s/d'); os.symlink('/p/src', 's/d/l'); shutil.copytree('s/d', 's/e', False)")
    assert not any(t[1].startswith("s/e") for t in got)
def test_relative_folder_source_matches_an_absolute_link_below_it():
    got = links("import os, shutil; os.symlink('/p/src', '/p/s/l'); shutil.move('s', 't')")
    assert ("/p/src", "t/l", True) in got
def test_pax_archive_given_as_its_own_unknown_word_is_unknown():
    assert tools.targets(["pax", "-w", "-f", "$o", "src"]) == ["?"]
def test_copytree_keyword_in_third_place_is_not_positional_symlinks():
    got = links("import os, shutil; os.makedirs('s/d'); os.symlink('/p/src', 's/d/l'); shutil.copytree('s/d', 's/e', dirs_exist_ok=True)")
    assert got == [("/p/src", "s/d/l", True)]
def test_unknown_move_source_is_unknown(P_linkalia1263):
    v = run_linkalia1263(pyc("import shutil; shutil.move(x, '{S}/b')"), P_linkalia1263)
    assert v is not None and v.rel == "?", v
# #1286: a shell mv, or a cp/rsync that keeps links, run from interpreter code keeps the link's alias
def copies(argv):
    tools.targets(argv)
    return tools.copies()
@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e')",
    "import os; os.system('ln -s {P}/src {S}/d; mv {S}/d {S}/e')",
    "import os; os.system('ln -s {P}/src {S}/d'); os.system('mv {S}/d {S}/e')",
    "import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', '{S}/d', '{S}/e'])",
    "import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', 'd', 'e'], cwd='{S}')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/b'); os.rename('{S}/b', '{S}/e')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.rename('{S}/d', '{S}/b'); os.system('mv {S}/b {S}/e')",
])
def test_shell_move_run_from_code_keeps_a_code_link_alias(P_linkalia1263, code):
    v = run_linkalia1263(pyc(code) + "; echo y > {S}/e/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/a')", "{S}/a/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv -t {S}/a {S}/d')", "{S}/a/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a {S}/f')", "{S}/f/d/a.py"),
])
def test_shell_move_into_a_folder_or_of_a_folder_keeps_a_code_link_alias(P_linkalia1263, code, write):
    v = run_linkalia1263(pyc(code) + "; echo y > " + write, P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
def test_write_in_the_same_code_after_a_shell_move_is_judged_at_its_source(P_linkalia1263):
    v = run_linkalia1263(pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e'); open('{S}/e/a.py', 'w')"), P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("cmd", [
    "ruby -e \"File.symlink('{P}/src', '{S}/d'); system('mv {S}/d {S}/e')\"",
    "ruby -e 'File.symlink(\"{P}/src\", \"{S}/d\"); `mv {S}/d {S}/e`'",
    "perl -e \"symlink('{P}/src', '{S}/d'); system('mv {S}/d {S}/e')\"",
    "node -e \"require('fs').symlinkSync('{P}/src', '{S}/d'); require('child_process').execSync('mv {S}/d {S}/e')\"",
])
def test_shell_move_run_from_other_languages_keeps_a_code_link_alias(P_linkalia1263, cmd):
    v = run_linkalia1263(cmd + "; echo y > {S}/e/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '../a/d'); os.system('mv {P}/{S}/a/d {P}/{S}/a/e')",
    "import os; os.symlink('{P}/src', '{P}/{S}/a/d'); os.system('mv ../a/d ../a/e')",
])
def test_shell_move_and_link_spelled_with_leading_dotdot_keep_the_alias(P_linkalia1263, code):
    v = run_linkalia1263("cd {P}/{S}/a; " + pyc(code) + "; echo y > {P}/{S}/a/e/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code", [
    "import os; os.system('mv {S}/a {S}/f')",
    "import subprocess; subprocess.run(['mv', '{S}/a', '{S}/f'])",
])
def test_shell_move_run_from_code_of_a_folder_holding_a_shell_link_is_an_alias(P_linkalia1263, code):
    v = run_linkalia1263("ln -s \"{P}/src\" {S}/a/d; " + pyc(code) + "; echo y > {S}/f/d/a.py", P_linkalia1263)
    assert v is not None, v
@pytest.mark.parametrize("cmd", [
    pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e')") + "; echo y > {S}/z.txt",
    pyc("import os; os.system('mv {S}/x {S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os; os.system('mv {S}/d {S}/e'); os.symlink('{P}/src', '{S}/d')") + "; echo y > {S}/e/a.py",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import os; os.system('mv {S}/a {S}/f')") + "; echo y > {S}/f/b/x.txt",
])
def test_shell_moves_run_from_code_that_carry_no_link_pass(P_linkalia1263, cmd):
    assert run_linkalia1263(cmd, P_linkalia1263) is None
@pytest.mark.parametrize("code, want", [
    ("import os; os.symlink('/p/src', '/t/l'); os.system('mv /t/l /u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import os; os.system('ln -s /p/src /t/l; mv /t/l /u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import subprocess; subprocess.run(['ln', '-s', '/p/src', 'l'], cwd='/t'); subprocess.run(['mv', 'l', 'n'], cwd='/t')",
     [("/p/src", "/t/l", True), ("/p/src", "/t/n", True), ("/p/src", "/t/n/l", True)]),
    ("import os; os.system('mv /t/l /t/n'); os.symlink('/p/src', '/t/l')", [("/p/src", "/t/l", True)]),
])
def test_links_report_the_new_name_of_a_code_link_a_shell_move_took(code, want):
    assert links(code) == want
@pytest.mark.parametrize("argv, want", [
    (["python3", "-c", "import os; os.system('mv a b')"], [("a", "b", True)]),
    (["python3", "-c", "import os; os.system('mv a b d')"], [("a", "d", True), ("b", "d", True)]),
    (["python3", "-c", "import os; os.system('mv -t d a b')"], [("a", "d", True), ("b", "d", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['mv', 'a', 'b'], cwd='/w')"], [("/w/a", "/w/b", True)]),
    (["python3", "-c", "import os; os.system('cp -a a b; cp a c; cp -R d e; rsync -a f g; rsync f h')"],
     [("a", "b", True), ("d", "e", True), ("f", "g", True)]),
    (["python3", "-c", "import os; os.system('cd /w && mv a /x/b')"], [("?", "/x/b", True)]),
    (["ruby", "-e", "system('mv a b')"], [("a", "b", True)]),
    (["perl", "-e", "`mv a b`"], [("a", "b", True)]),
    (["git", "-c", "alias.m=!mv a b", "m"], []),
])
def test_copies_report_shell_moves_and_link_keeping_copies_run_from_code(argv, want):
    assert copies(argv) == want
@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/d {P}/{S}/e')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('cd /tmp && mv {P}/{S}/d {P}/{S}/e')", "{S}/e/a.py"),
    ("import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', 'd', 'e'], cwd='{P}/{S}')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {P}/{S}/a {P}/{S}/f')", "{S}/f/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.rename('{P}/{S}/d', '{P}/{S}/e')", "{S}/e/a.py"),
])
def test_absolute_move_of_a_link_made_by_a_relative_path_keeps_its_alias(P_linkalia1263, code, write):
    v = run_linkalia1263(pyc(code) + "; echo y > " + write, P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d* {S}/e')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a/* {S}/f')", "{S}/f/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/[a] {S}/f')", "{S}/f/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/d* {P}/{S}/e')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{P}/{S}/d'); os.system('mv {S}/d* {S}/e')", "{S}/e/a.py"),
])
def test_shell_glob_move_run_from_code_keeps_a_code_link_alias(P_linkalia1263, code, write):
    v = run_linkalia1263(pyc(code) + "; echo y > " + write, P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
def test_move_spelled_in_another_case_keeps_a_code_link_alias(P_linkalia1263):
    v = run_linkalia1263(pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/D {S}/e')") + "; echo y > {S}/e/a.py", P_linkalia1263)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/x {P}/{S}/y')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/a/b {P}/{S}/y')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/x* {S}/y')",
    "import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a/*.log {S}/y')",
])
def test_absolute_and_glob_moves_of_paths_holding_no_link_pass(P_linkalia1263, code):
    assert run_linkalia1263(pyc(code) + "; echo y > {S}/y/a.py", P_linkalia1263) is None
@pytest.mark.parametrize("move", [
    "mv {S}/a/* {S}/g",
    "mv {S}/a/* {S}/g/",
    "mv {S}/a/d* {S}/g",
    "python3 -c \"import os; os.system('mv {S}/a/* {S}/g')\"",
    "python3 -c \"import subprocess; subprocess.run('mv {S}/a/* {S}/g', shell=True)\"",
])
def test_glob_move_of_a_link_made_by_the_outer_shell_keeps_its_alias(P_linkalia1263, move):
    v = run_linkalia1263('ln -s "{P}/src" {S}/a/d; ' + move + "; echo y > {S}/g/d/a.py", P_linkalia1263)
    assert v is not None and v.rel == "?", v  # the moved link has an unknown source
@pytest.mark.parametrize("cmd", [
    'mkdir -p {S}/bb; ln -s "{P}/src" {S}/a/d; mv {S}/b* {S}/g; echo y > {S}/g/x.txt',
    'ln -s "{P}/src" {S}/l; mv {S}/a/* {S}/g; echo y > {S}/g/b/x.txt',
])
def test_glob_move_matching_no_link_of_the_call_passes(P_linkalia1263, cmd):
    assert run_linkalia1263(cmd, P_linkalia1263) is None


# --- guard_loop_budget_1504
SIGHTING = (
    "cd .superlite/fleet/reports; for f in D1 D2 D3 D4 D5 DS1 DS2 DS3 DS4 DS5 DS6 DS7 DS8 DS9 DS10 DS11 DS12 DS13 DS14 DS15 DS16 DS17 DS18 DS19; "
    "do echo \"== $f: $(grep -m1 -i '^Words after' $f.md) | $(grep -m1 -i '^Over target' $f.md)\"; "
    "grep -A3 '\"findings\": \\[{' $f.json 2>/dev/null | head -0; "
    "python3 -c \"import json,sys; d=json.load(open('$f.json')); [print('   F:', x.get('problem','')[:200]) for x in d.get('findings') or []]\" 2>/dev/null; done"
)
@pytest.fixture
def P_loopbudg1504(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in (".superlite/fleet/reports", "src"):
        (p / d).mkdir(parents=True)
    return str(p)
@pytest.fixture
def steps(monkeypatch):
    count = [0]
    orig = judge._tick
    def tick(ctx):
        count[0] += 1
        orig(ctx)
    monkeypatch.setattr(judge, "_tick", tick)
    return count
def _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_SECONDS", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_loopbudg1504}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_loopbudg1504, "--sd", str(sd)])
    return code, capsys.readouterr().err
def _no_guard_error(tmp_path):  # main exits 0 after an internal error too; a pass must not come from one
    log = tmp_path / "sd" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows
def test_sighting_loop_passes(P_loopbudg1504, tmp_path, monkeypatch, capsys):
    code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, SIGHTING)
    assert code == 0, err
    _no_guard_error(tmp_path)
def test_steps_grow_linearly(P_loopbudg1504, tmp_path, monkeypatch, capsys, steps):
    def count(n):
        words = " ".join(f"w{i}" for i in range(n))
        steps[0] = 0
        code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, f'cd .superlite; for f in {words}; do echo "$(grep x $f.md)"; done')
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
def test_long_text_is_data(P_loopbudg1504, tmp_path, monkeypatch, capsys, opt, quote):
    body = _text(20000) if quote == '"' else _text(20000).replace("\\`", "`")
    t0 = time.process_time()
    code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, f"sl fleet resume W1 {opt} {quote}{body}{quote} --plan .superlite")
    assert code == 0, err
    assert time.process_time() - t0 < 0.5
    _no_guard_error(tmp_path)
def test_sighting_two_lines_pass(P_loopbudg1504, tmp_path, monkeypatch, capsys):  # the #1504 payload: the long --text line, then the loop
    first = f'SL=/x/sl; $SL fleet resume W17 --text "{_text(600)}" --plan .superlite 2>&1 | tail -1'
    code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, first + "\n" + SIGHTING)
    assert code == 0, err
    _no_guard_error(tmp_path)
def test_text_substitution_judged(P_loopbudg1504, tmp_path, monkeypatch, capsys):
    code, _ = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, 'sl fleet resume W1 --text "a $(rm -rf src) b"')
    assert code == 2
def test_loop_values_still_judged(P_loopbudg1504, tmp_path, monkeypatch, capsys):
    code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, "cd .superlite; for f in a ../src/b; do printf x > $f.md; done")
    assert code == 2
    assert "src/b.md" in err  # the second value is the one that writes project code
@pytest.mark.parametrize("cmd", [
    "d=docs; d=src; for f in a b; do printf x > $d/$f.py; done",
    "d=src; d=.superlite; for f in a b; do printf x > $d/$f.py; done",  # only the earlier value writes project code
])
def test_reassigned_var_combos_kept(P_loopbudg1504, tmp_path, monkeypatch, capsys, cmd):
    code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2
    assert "src/a.py" in err
@pytest.mark.parametrize("cmd", [
    "for f in; do :; done; rm -rf src",
    "E=; for f in $E; do :; done; rm -rf src",
])
def test_empty_word_list_still_judges_the_rest(P_loopbudg1504, tmp_path, monkeypatch, capsys, cmd):  # a list that expands to nothing is not unrolled, so the walk does not crash and fail open
    code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2, err
    _no_guard_error(tmp_path)
def test_nested_same_var_steps_grow_linearly(P_loopbudg1504, tmp_path, monkeypatch, capsys, steps):  # an inner loop on the outer loop's variable keeps the outer values set aside
    def count(n):
        words = " ".join(f"w{i}" for i in range(n))
        steps[0] = 0
        code, err = _main(P_loopbudg1504, tmp_path, monkeypatch, capsys, f'for f in {words}; do for f in a b; do echo $f; done; echo "$(grep x $f.md)"; done')
        return steps[0], code, err
    four, sixteen = count(4), count(16)
    assert sixteen[0] <= 5 * four[0], (four[0], sixteen[0])
    assert four[1] == 0 and sixteen[1] == 0, (four[2], sixteen[2])
    _no_guard_error(tmp_path)


# --- guard_node_check_1504
@pytest.fixture
def P_nodechec1504(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/x.mjs").write_text("import {spawn} from 'child_process'; spawn(process.argv[2], ['a']);\n")
    return str(p)
def _main_nodechec1504(P_nodechec1504, monkeypatch, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_nodechec1504}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    return judge.main(["--mode", "active", "--project", P_nodechec1504, "--sd", P_nodechec1504 + "/.superlite"])
def _no_guard_error_nodechec1504(P_nodechec1504):  # main exits 0 after an internal error too; a pass must not come from one
    log = Path(P_nodechec1504) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows
@pytest.mark.parametrize("cmd", [
    "node --check .superlite/scratch/x.mjs",  # test_node_check_passes
    "node -c .superlite/scratch/x.mjs",  # test_node_c_passes
    "node --check -- .superlite/scratch/x.mjs",  # `--` ends the options after --check
], ids=["check", "c", "check_dashdash"])
def test_node_check_passes(P_nodechec1504, monkeypatch, cmd):
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    assert _main_nodechec1504(P_nodechec1504, monkeypatch, cmd) == 0
    _no_guard_error_nodechec1504(P_nodechec1504)
@pytest.mark.parametrize("cmd", [
    "node .superlite/scratch/x.mjs",  # test_node_run_still_judged
    "node --check -e \"require('fs').writeFileSync('src/a.js','x')\"",  # test_node_check_eval_judged
    "node -r ./.superlite/scratch/x.mjs --check .superlite/scratch/x.mjs",  # test_node_check_preload_judged
    "node --env-file=.env --check .superlite/scratch/x.mjs",
    "node --experimental-config-file=c.json --check .superlite/scratch/x.mjs",
    "NODE_OPTIONS=--require=./y.js node --check .superlite/scratch/x.mjs",
    "env NODE_OPTIONS=--require=./y.js node --check .superlite/scratch/x.mjs",
    "export NODE_OPTIONS=--require=./y.js; node --check .superlite/scratch/x.mjs",
    "export NODE_OPT''IONS=--require=./y.js; node --check .superlite/scratch/x.mjs",
], ids=["run", "eval", "preload", "env_file", "config_file", "prefix", "env", "export", "export_quoted"])
def test_node_still_judged(P_nodechec1504, monkeypatch, cmd):
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    assert _main_nodechec1504(P_nodechec1504, monkeypatch, cmd) == 2
def test_node_options_in_hook_environment_judged(P_nodechec1504, monkeypatch):
    monkeypatch.setenv("NODE_OPTIONS", "--require=./y.js")
    assert _main_nodechec1504(P_nodechec1504, monkeypatch, "node --check .superlite/scratch/x.mjs") == 2
@pytest.mark.parametrize("cmd", [
    "node .superlite/scratch/x.mjs -c",
    "node .superlite/scratch/x.mjs --check",
], ids=["script_arg_c", "script_arg_check"])
def test_check_flag_after_script_is_an_argument(P_nodechec1504, monkeypatch, cmd):  # --check after the script file is the script's argument: the run is still judged
    assert _main_nodechec1504(P_nodechec1504, monkeypatch, cmd) == 2
def test_dash_c_after_double_dash_is_a_script(P_nodechec1504, monkeypatch):  # `--` ends node's options: a file named -c after it is run
    (Path(P_nodechec1504) / ".superlite/scratch/-c").write_text((Path(P_nodechec1504) / ".superlite/scratch/x.mjs").read_text())
    assert _main_nodechec1504(P_nodechec1504, monkeypatch, "cd .superlite/scratch; node -- -c") == 2


# --- guard_node_preload_1552
X = "./.superlite/scratch/x.js"
Y_nodeprel1552 = ".superlite/scratch/x.js"
OK = ".superlite/scratch/ok.js"
CODE = "\"require('fs').writeFileSync('src/a.py','y')\""
@pytest.fixture
def P_nodeprel1552(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/x.js").write_text("require('fs').writeFileSync('src/a.py', 'y');\n")
    (p / ".superlite/scratch/ok.js").write_text("console.log(1);\n")
    return str(p)
def _main_nodeprel1552(P_nodeprel1552, monkeypatch, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_nodeprel1552}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    return judge.main(["--mode", "active", "--project", P_nodeprel1552, "--sd", P_nodeprel1552 + "/.superlite"])
def _no_guard_error_nodeprel1552(P_nodeprel1552):
    log = Path(P_nodeprel1552) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows
def _blocked(P_nodeprel1552, monkeypatch, capsys, cmd, text="Blocked target: src/a.py"):
    assert _main_nodeprel1552(P_nodeprel1552, monkeypatch, cmd) == 2
    assert text in capsys.readouterr().err
def _passes(P_nodeprel1552, monkeypatch, cmd):
    assert _main_nodeprel1552(P_nodeprel1552, monkeypatch, cmd) == 0
    _no_guard_error_nodeprel1552(P_nodeprel1552)
@pytest.mark.parametrize("cmd", [
    f"node -r {X} {OK}", f"node --require {X} {OK}", f"node --require={X} {OK}", f"node --import={X} {OK}",
    f"node --experimental-loader={X} {OK}", f"nodejs -r {X} {OK}", f"bun -r {X} {OK}",
])
def test_preload_judged(P_nodeprel1552, monkeypatch, capsys, cmd):
    _blocked(P_nodeprel1552, monkeypatch, capsys, cmd)
@pytest.mark.parametrize("cmd", [f"node --import {X} {OK}", f"node --loader {X} {OK}", f"bun --preload {X} {OK}"])
def test_preload_value_pins(P_nodeprel1552, monkeypatch, capsys, cmd):
    _blocked(P_nodeprel1552, monkeypatch, capsys, cmd)
@pytest.mark.parametrize("cmd", [
    f"node --import ./{OK} {Y_nodeprel1552}", f"node --loader ./{OK} {Y_nodeprel1552}", f"bun --preload ./{OK} {Y_nodeprel1552}",
    f"node --env-file .env {Y_nodeprel1552}", f"node -C dev {Y_nodeprel1552}", f"node --input-type module {Y_nodeprel1552}", f"node --title t {Y_nodeprel1552}",
])
def test_value_option_not_script(P_nodeprel1552, monkeypatch, capsys, cmd):
    _blocked(P_nodeprel1552, monkeypatch, capsys, cmd)
@pytest.mark.parametrize("cmd", [f"node -e 1 -r {X}", f"node -r {X} -p 1"])
def test_preload_with_code_judged(P_nodeprel1552, monkeypatch, capsys, cmd):
    _blocked(P_nodeprel1552, monkeypatch, capsys, cmd)
@pytest.mark.parametrize("cmd", [f"node --env-file .env -e {CODE}", f"node --title t -e {CODE}"])
def test_code_after_value_option_judged(P_nodeprel1552, monkeypatch, capsys, cmd):
    _blocked(P_nodeprel1552, monkeypatch, capsys, cmd)
def test_eval_flag_after_script_judged(P_nodeprel1552, monkeypatch, capsys):
    _blocked(P_nodeprel1552, monkeypatch, capsys, f"node {Y_nodeprel1552} -e 1")
def test_harmless_preload_passes(P_nodeprel1552, monkeypatch):
    _passes(P_nodeprel1552, monkeypatch, f"node -r ./{OK} {OK}")
def test_bare_package_passes(P_nodeprel1552, monkeypatch):
    _passes(P_nodeprel1552, monkeypatch, f"node -r ts-node/register --import tsx {OK}")
def test_node_builtin_passes(P_nodeprel1552, monkeypatch):
    _passes(P_nodeprel1552, monkeypatch, f"node --import node:fs {OK}")
def test_bare_name_not_looked_up(P_nodeprel1552, monkeypatch, capsys):
    # from the scratch folder the module's own `src/a.py` is a scratch file, so it writes the project's src two levels up
    (Path(P_nodeprel1552) / ".superlite/scratch/x.js").write_text("require('fs').writeFileSync('../../src/a.py', 'y');\n")
    _passes(P_nodeprel1552, monkeypatch, "cd .superlite/scratch && node --import x.js ok.js")
    _blocked(P_nodeprel1552, monkeypatch, capsys, "cd .superlite/scratch && node --import ./x.js ok.js")
def test_data_url_unknown(P_nodeprel1552, monkeypatch, capsys):
    _blocked(P_nodeprel1552, monkeypatch, capsys, f"node --import 'data:text/javascript,1' {OK}", "Unresolved word: data:text/javascript,1")
def test_after_script_is_argument(P_nodeprel1552, monkeypatch):
    _passes(P_nodeprel1552, monkeypatch, f"node {OK} -r {X}")
def test_file_url_unknown(P_nodeprel1552, monkeypatch):
    assert _main_nodeprel1552(P_nodeprel1552, monkeypatch, f"node --import file:///nope/x.mjs {OK}") == 2
def test_require_before_import(P_nodeprel1552, monkeypatch, capsys):
    _blocked(P_nodeprel1552, monkeypatch, capsys, f"node --import ./{OK} -r {X} {OK}")


# --- guard_priors_312
def _mk(root):
    p = (root / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/linux"):
        (p / d).mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    return p
@pytest.fixture
def P_prio312(tmp_path):
    return str(_mk(tmp_path))
def run_prio312(cmd, P_prio312, mode="active", cwd=None):
    return judge.judge(cmd, cwd or P_prio312, P_prio312, mode)
@pytest.mark.parametrize("cmd", [
    "false && PWD=/tmp; echo hi > $PWD/src/x.py",
    "if false; then PWD=/tmp; fi; echo hi > $PWD/src/x.py",
    "for v in a; do PWD=/tmp; done | cat; echo hi > $PWD/src/x.py",
    "for v in a; do PWD=/tmp; done > $PWD/src/x.py",
    "false && CLAUDE_PROJECT_DIR=/tmp; echo hi > $CLAUDE_PROJECT_DIR/src/x.py",
])
def test_conditional_pwd_keeps_the_directory(P_prio312, cmd):
    v = run_prio312(cmd, P_prio312)
    assert v is not None and v.rel == "src/x.py"
@pytest.mark.parametrize("cmd", [
    "false && X=.superlite/a; echo hi > $X",
    "if [ -e z ]; then X=.superlite/a; fi; echo hi > $X",
])
def test_conditional_env_name_is_unknown(P_prio312, cmd, monkeypatch):
    monkeypatch.setenv("X", "/elsewhere")
    v = run_prio312(cmd, P_prio312)
    assert v == UNK and v.word == "$X"
def test_conditional_home_and_ifs(P_prio312):
    v = run_prio312(f"false && HOME={P_prio312}; echo hi > ~/src/x.py", P_prio312)
    assert v is not None and v.rel == "src/x.py"
    assert run_prio312("false && IFS=x; X=.superlite/xsrc/x.py; rm $X", P_prio312) == UNK
@pytest.mark.parametrize("cmd", [
    "for t in a b; do f=.superlite/$t; echo hi > $f; done",
    "if true; then X=.superlite/a; echo hi > $X; fi",
    "while true; do X=.superlite/a; echo hi >> $X; done",
])
def test_first_assignment_known_inside_its_block(P_prio312, cmd):
    assert run_prio312(cmd, P_prio312) is None
@pytest.mark.parametrize("cmd", [
    "s=.superlite/a; while true; do echo hi > $s; s=src/x.py; done",
    "s=.superlite/a; until false; do echo hi > $s; s=src/x.py; done",
    "s=.superlite/a; if true; then while true; do echo hi > $s; s=src/x.py; done; fi",
])
def test_while_body_reassigns_after_use(P_prio312, cmd):
    v = run_prio312(cmd, P_prio312)
    assert v is not None and v.rel == "src/x.py"
def test_growing_loop_value_is_unknown(P_prio312):
    assert run_prio312("s=.superlite/a; while true; do echo hi > $s; s=$s/b; done", P_prio312) == UNK
def test_force_cond_registers_nothing(P_prio312):
    assert run_prio312("f() { :; }; D=.superlite; echo hi > $D/x", P_prio312) is None
@pytest.mark.parametrize("ns", [(10, 10), (5, 5, 5), (3, 3, 3, 3)])
def test_nested_literal_for_loops_are_not_walked_again(P_prio312, ns, monkeypatch):
    # A re-walk spends MAX_STEPS, which no machine load changes; the wall-clock budget is raised by conftest (#739).
    # 10 s of CPU time still fails a walk that went slow.
    names = "abcd"
    head = "".join(f"for {names[k]} in {' '.join(str(i) for i in range(n))}; do " for k, n in enumerate(ns))
    body = "echo hi > docs/" + "".join("$" + names[k] for k in range(len(ns))) + ".md; " + "done; " * len(ns)
    t = time.process_time()
    assert run_prio312(head + body, P_prio312) is None
    assert time.process_time() - t < 10


# --- guard_py_brief_names_1503
@pytest.fixture
def P_pybrie1503(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    return str(p)
def _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    cmd = f"cat > .superlite/scratch/mk.py <<'PYEOF'\nimport sys\nfrom pathlib import Path\n{body}\nPYEOF\npython3 .superlite/scratch/mk.py a b"
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_pybrie1503}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_pybrie1503, "--sd", str(sd)])
    capsys.readouterr()
    log = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    assert not [r for r in rows if r["kind"] == "guard-error"]  # an internal error also exits 0
    return code
@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]: open(f'.superlite/briefs/{t}.md', 'w').write('x')",
    "for t in sys.argv[1:]: open('.superlite/briefs/' + t + '.md', 'w').write('x')",
    "for t in sys.argv[1:]: (Path('.superlite/scratch') / f'{t}.txt').write_text('x')",
    "for t in sys.argv[1:]: open(f'.superlite/briefs/ref/{t}.md', 'w').write('x')",
], ids=["fstring", "concat", "path_join", "nested"])
def test_brief_name_passes(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 0
@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]: open('.superlite/briefs/' + t + '/../../src/a.py', 'w')",
    "for d in sys.argv[1:]: open(f'.superlite/{d}/x.md', 'w')",
    "for t in sys.argv[1:]: open(f'.superlite/other/{t}.md', 'w')",
    "for t in sys.argv[1:]: open(f'src/{t}.py', 'w')",
    "for t in sys.argv[1:]: open(f'.superlite/briefs/../../src/{t}.py', 'w')",
    "for t in sys.argv[1:]: open('.superlite/briefs/' + t + '\\\\..\\\\..\\\\src\\\\a.py', 'w')",
    "for t in sys.argv[1:]:\n    p = '.superlite/briefs/' + t\n    open(p + '\\\\..\\\\..\\\\src\\\\a.py', 'w')",
], ids=["traversal_suffix", "unknown_folder", "other_state_folder", "src_name", "dotdot_folder", "backslash_suffix", "backslash_suffix_name"])
def test_other_targets_block(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 2
@pytest.mark.parametrize("call", [
    "shutil.rmtree(f'.superlite/briefs/{t}')",
    "os.remove(f'.superlite/briefs/{t}')",
    "os.rename('x', f'.superlite/briefs/{t}')",
    "os.symlink('x', f'.superlite/briefs/{t}')",
    "os.rename('.superlite/scratch/x', f'.superlite/briefs/{t}')",  # only the destination can block
], ids=["rmtree", "remove", "rename", "symlink", "rename_destination"])
def test_removal_move_and_link_targets_block(P_pybrie1503, tmp_path, monkeypatch, capsys, call):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, f"import os, shutil\nfor t in sys.argv[1:]: {call}") == 2
@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]: (Path('.superlite/scratch') / t / 'fixed.py').write_text('x')",
    "for t in sys.argv[1:]: open(f'.superlite/scratch/{t}/fixed.py', 'w')",
], ids=["path_join", "fstring"])
def test_unknown_directory_part_blocks(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 2
def test_guard_error_fails_a_pass_assertion(P_pybrie1503, tmp_path, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr("superlite.guard.judge.judge", boom)
    with pytest.raises(AssertionError):
        _run(P_pybrie1503, tmp_path, monkeypatch, capsys, "pass")
@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    open(p, 'w').write('x')",
    "for t in sys.argv[1:]:\n    p = Path('.superlite/briefs') / f'{t}.md'\n    p.write_text('x')",
    "import os\nfor t in sys.argv[1:]: os.open(f'.superlite/briefs/{t}.md', os.O_WRONLY | os.O_CREAT)",
], ids=["assigned_fstring", "assigned_path", "os_open"])
def test_assigned_and_os_open_brief_names_pass(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 0
@pytest.mark.parametrize("body", [
    "import os\nfor t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    os.remove(p)",
    "for d in sys.argv[1:]:\n    p = f'.superlite/{d}/x.md'\n    open(p, 'w')",
    "import os\nfor d in sys.argv[1:]: os.open(f'.superlite/{d}/x.md', os.O_WRONLY | os.O_CREAT)",
], ids=["assigned_removal", "assigned_unknown_folder", "os_open_unknown_folder"])
def test_assigned_and_os_open_other_targets_block(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 2
@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]:\n    p = 'src/a.py'\n    if t: p = f'.superlite/briefs/{t}.md'\n    open(p, 'w')",
    "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    if t: p = 'src/a.py'\n    open(p, 'w')",
    "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    for p in ['src/a.py']: open(p, 'w')",
    "for t in sys.argv[1:]:\n    p = 'src/a.py'\n    if t: p = Path('.superlite/briefs') / f'{t}.md'\n    p.write_text('x')",
], ids=["literal_then_partial", "partial_then_literal", "partial_then_for", "literal_then_partial_receiver"])
def test_every_value_of_a_partial_name_is_judged(P_pybrie1503, tmp_path, monkeypatch, capsys, body):
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 2
def test_two_partial_brief_values_pass(P_pybrie1503, tmp_path, monkeypatch, capsys):
    body = "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    if t: p = f'.superlite/scratch/{t}.md'\n    open(p, 'w')"
    assert _run(P_pybrie1503, tmp_path, monkeypatch, capsys, body) == 0


# --- guard_py_link_copy_1278
PRE = "ln -s \"{P}/src\" {S}/l; mkdir -p {S}/d; ln -s \"{P}/src\" {S}/d/l; "
@pytest.fixture
def P_pylink1278(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S + "/a/b"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)
def run_pylink1278(cmd, P_pylink1278):
    return judge.judge(cmd.format(P=P_pylink1278, S=S), P_pylink1278, P_pylink1278, "active")
@pytest.mark.parametrize("code, write", [
    ("import shutil; shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copy2('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copyfile('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copytree('{S}/d', '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
    ("import shutil; shutil.copy('{S}/l', '{S}/a', follow_symlinks=False)", "{S}/a/l/a.py"),
    ("import os; os.rename('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("import shutil; shutil.move('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("from pathlib import Path; Path('{S}/d').rename('{S}/e')", "{S}/e/l/a.py"),
    ("import shutil; shutil.copytree(x, '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
])
def test_python_copy_or_move_of_a_shell_link_is_an_alias(P_pylink1278, code, write):
    v = run_pylink1278(PRE + pyc(code) + "; echo y > " + write, P_pylink1278)
    assert v is not None, v
def test_copy_of_another_code_blocks_link_is_an_alias(P_pylink1278):
    cmd = (pyc("import os; os.symlink('{P}/src', '{S}/l')") + "; "
           + pyc("import shutil; shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)") + "; echo y > {S}/n/a.py")
    v = run_pylink1278(cmd, P_pylink1278)
    assert v is not None, v
def test_write_in_the_same_code_after_the_copy_is_judged(P_pylink1278):
    v = run_pylink1278(PRE + pyc("import shutil; shutil.copytree('{S}/d', '{S}/e', symlinks=True); open('{S}/e/l/a.py', 'w')"), P_pylink1278)
    assert v is not None, v
def test_shell_mv_of_a_folder_holding_a_link_is_an_alias(P_pylink1278):
    v = run_pylink1278(PRE + "mv {S}/d {S}/e; echo y > {S}/e/l/a.py", P_pylink1278)
    assert v is not None, v
def test_shell_mv_into_an_existing_folder_is_an_alias(P_pylink1278):
    v = run_pylink1278(PRE + "mv {S}/d {S}/a; echo y > {S}/a/d/l/a.py", P_pylink1278)
    assert v is not None, v
@pytest.mark.parametrize("cmd", [
    "mv -t {S}/a {S}/d; echo y > {S}/a/d/l/a.py",
    "mv {S}/l {S}/n; echo y > {S}/n/a.py",
    pyc("import shutil; shutil.move('{S}/d', '{S}/e'); shutil.move('{S}/e', '{S}/f')") + "; echo y > {S}/f/l/a.py",
    pyc("from pathlib import Path; p = Path('{S}/d'); p.replace('{S}/e')") + "; echo y > {S}/e/l/a.py",
])
def test_further_moves_of_a_link_are_aliases(P_pylink1278, cmd):
    v = run_pylink1278(PRE + cmd, P_pylink1278)
    assert v is not None, v
def test_copy_by_a_script_file_of_this_session_is_an_alias(P_pylink1278, monkeypatch):
    monkeypatch.setattr(judge, "_session_written", lambda real, ctx: True)
    Path(P_pylink1278, S, "c.py").write_text(f"import shutil\nshutil.copytree('{S}/d', '{S}/e', symlinks=True)\n")
    v = run_pylink1278(PRE + "python3 {S}/c.py; echo y > {S}/e/l/a.py", P_pylink1278)
    assert v is not None, v
@pytest.mark.parametrize("cmd", [
    "ln -s a/x.txt {S}/f; " + pyc("import shutil; shutil.copy('{S}/f', '{S}/g')") + "; echo y > {S}/g",
    pyc("import shutil; shutil.copytree('{S}/a', '{S}/c', symlinks=True)") + "; echo y > {S}/c/b/x.txt",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import shutil; shutil.copytree('{S}/a', '{S}/c', symlinks=True)") + "; echo y > {S}/c/b/x.txt",
])
def test_copies_that_keep_no_link_of_the_call_pass(P_pylink1278, cmd):
    assert run_pylink1278(cmd, P_pylink1278) is None
@pytest.mark.parametrize("cmd", [
    "ln -s \"{P}/src\" {S}/l; mv {S}/a {S}/c; echo y > {S}/c/b/x.txt",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import tempfile, os; fd, t = tempfile.mkstemp(dir='{S}'); os.replace(t, '{S}/out')") + "; echo y > {S}/out",
])
def test_moves_that_keep_no_link_of_the_call_pass(P_pylink1278, cmd):
    assert run_pylink1278(cmd, P_pylink1278) is None
def test_copies_reports_python_copies_and_moves():
    tools.targets(["python3", "-c", "import shutil, os; shutil.move('a', 'b'); shutil.copytree('c', 'd', symlinks=True); os.rename('e', 'f'); shutil.copy('g', 'h')"])
    assert tools.copies() == [("a", "b", True), ("c", "d", False), ("e", "f", False)]
def test_copies_keeps_call_order_across_path_and_module_calls():
    tools.targets(["python3", "-c", "import shutil; from pathlib import Path; shutil.move('a', 'b'); Path('c').rename('d')"])
    assert tools.copies() == [("a", "b", True), ("c", "d", False)]
    tools.targets(["ls"])
    assert tools.copies() == []
def test_too_many_copies_are_one_unread_record():
    tools.targets(["python3", "-c", "import os; " + "; ".join(f"os.rename('a{i}', 'b{i}')" for i in range(257))])
    assert tools.copies() == [("?", "?", False)]


# --- guard_repeat_redirect_1161
WROTE = "below a path this command wrote earlier"
OTHER = "a path another command of this call writes too"
SIGHTING_reperedi1161 = "make record-fixtures > build/verify-record.log 2>&1; echo record exit $? >> build/verify-record.log"
def git_reperedi1161(P_reperedi1161, *a):
    subprocess.run(["git", "-C", str(P_reperedi1161), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True,
                   capture_output=True)
@pytest.fixture
def P_reperedi1161(tmp_path):
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / ".superlite").mkdir()
    (p / "docs" / "plans").mkdir(parents=True)
    plan = p / "docs" / "plans" / "plan.md"
    plan.write_text("# Plan\n\n### T1 a\n**Owns:** src/a.py\n")
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / "src" / "c.py").write_text("x = 2\n")
    (p / ".gitignore").write_text("build/\n")
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    git_reperedi1161(p, "add", "-A")
    git_reperedi1161(p, "commit", "-q", "-m", "init")
    (p / "build").mkdir()
    (p / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan), "stable": []}))
    return p
@pytest.fixture
def D(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "f.txt").write_text("plain\n")
    return d
def j(P_reperedi1161, cmd, mode="active"):
    return judge.judge(cmd, cwd=str(P_reperedi1161), project=str(P_reperedi1161), mode=mode, sds=(str(P_reperedi1161 / ".superlite"),))
def test_sighting_parts_pass_alone(P_reperedi1161):
    assert j(P_reperedi1161, "make record-fixtures") is None
    assert j(P_reperedi1161, "make record-fixtures > build/verify-record.log 2>&1") is None
@pytest.mark.parametrize("cmd", [
    SIGHTING_reperedi1161,
    "echo a > build/x.log; echo b >> build/x.log; echo c >> build/x.log",
    "echo a > build/x.log 2>&1 && echo b >> build/x.log || echo c >> build/x.log",
    "echo a >> build/x.log; echo b > build/x.log",
    "echo a > build/x.log; echo b 2>> build/x.log",
    "echo a &> build/x.log; echo b &>> build/x.log",
    "echo a > build/x.log; cd build; echo b >> x.log",
    "echo a > build/x.log; (echo b >> build/x.log)",
    "echo a > build/x.log; for i in 1 2; do echo $i >> build/x.log; done",
    "LOG=build/x.log; echo a > \"$LOG\"; echo b >> \"$LOG\"",
])
def test_repeat_redirect_passes(P_reperedi1161, cmd):
    assert j(P_reperedi1161, cmd) is None, cmd
def test_earlier_other_write_keeps_old_text(P_reperedi1161):
    v = j(P_reperedi1161, "cp src/a.py build/x.log; echo b >> build/x.log")
    assert v is not None and v.kind == "code" and v.why == WROTE, v
def test_link_between_redirects_blocks(P_reperedi1161):
    v = j(P_reperedi1161, "echo a > build/x.log; ln -sf ../src/a.py build/x.log; echo b >> build/x.log")
    assert v is not None and v.kind == "code", v
def test_other_write_after_reuse_blocks(P_reperedi1161, D):
    assert j(P_reperedi1161, f"cp -R {D}/. build/") is None
    v = j(P_reperedi1161, f"echo a > build/x.log; echo b >> build/x.log; cp -R {D}/. build/")
    assert v is not None and v.kind == "code" and v.why == OTHER, v
def test_other_write_in_loop_blocks(P_reperedi1161, D):
    v = j(P_reperedi1161, f"echo a > build/x.log; for i in 1 2; do echo $i >> build/x.log; cp -R {D}/. build/; done")
    assert v is not None and v.kind == "code", v
def test_tracked_file_still_blocks(P_reperedi1161):
    v = j(P_reperedi1161, "echo a > src/c.py; echo b >> src/c.py")
    assert v is not None and v.kind == "code", v
def test_different_files_unchanged(P_reperedi1161):
    assert j(P_reperedi1161, "echo a > build/a.log; echo b >> build/b.log") is None
def test_no_run_plan_still_blocks(P_reperedi1161):
    (P_reperedi1161 / ".superlite" / "stable.json").unlink()
    v = j(P_reperedi1161, SIGHTING_reperedi1161)
    assert v is not None and v.kind == "code", v


# --- guard_rm_dir_421
PLAN = "# Plan\n\n### T1 a\n**Owns:** src/a.py, tests/owned/\n\n### T2 b\n**Owns:** gen/sub/keep.py\n"
def git_rmdir421(P_rmdir421, *a):
    subprocess.run(["git", "-C", str(P_rmdir421), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True,
                   capture_output=True)
@pytest.fixture
def P_rmdir421(tmp_path):
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / ".superlite").mkdir()
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / "docs" / "plans").mkdir(parents=True)
    plan = p / "docs" / "plans" / "plan.md"
    plan.write_text(PLAN)
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / "lib" / "x").mkdir(parents=True)
    (p / "lib" / "x" / "t.py").write_text("t = 1\n")
    (p / ".gitignore").write_text("__pycache__/\n")
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    git_rmdir421(p, "add", "-A")
    git_rmdir421(p, "commit", "-q", "-m", "init")
    (p / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan), "stable": []}))
    return p
def j_rmdir421(P_rmdir421, cmd, mode="active"):
    return judge.judge(cmd, cwd=str(P_rmdir421), project=str(P_rmdir421), mode=mode, sds=(str(P_rmdir421 / ".superlite"),))
def tree(P_rmdir421, rel, files=("f.txt",)):
    d = P_rmdir421 / rel
    d.mkdir(parents=True, exist_ok=True)
    for f in files:
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text("x")
    return d
def test_rm_r_untracked_unowned_folder_passes(P_rmdir421):
    tree(P_rmdir421, "tests/regression", ("test_x.py", "__pycache__/test_x.cpython-312.pyc"))
    for cmd in ("rm -r tests/regression", "rm -rf tests/regression", "rm -R tests/regression",
                "rm -r tests/regression/", "cd tests && rm -r regression"):
        assert j_rmdir421(P_rmdir421, cmd) is None, cmd
def test_rmdir_empty_untracked_folder_passes(P_rmdir421):
    (P_rmdir421 / "tests" / "regression" / "__pycache__").mkdir(parents=True)
    assert j_rmdir421(P_rmdir421, "rmdir tests/regression/__pycache__") is None
    assert j_rmdir421(P_rmdir421, "rm -d tests/regression/__pycache__") is None
def test_rm_r_folder_with_a_tracked_file_blocks(P_rmdir421):
    (P_rmdir421 / "src" / "new_untracked.py").write_text("x")
    for cmd, rel in (("rm -r src", "src"), ("rm -r lib", "lib"), ("rmdir lib/x", "lib/x")):
        v = j_rmdir421(P_rmdir421, cmd)
        assert v is not None and v.kind == "code" and v.rel == rel, cmd
def test_rm_r_owned_folder_blocks(P_rmdir421):
    tree(P_rmdir421, "tests/owned")
    tree(P_rmdir421, "gen/sub", ("other.txt",))
    for cmd in ("rm -r tests/owned", "rm -r tests", "rm -r gen", "rm -r gen/sub"):
        v = j_rmdir421(P_rmdir421, cmd)
        assert v is not None and v.kind == "code", cmd
def test_rm_r_folder_with_links_passes(P_rmdir421):
    os.symlink(P_rmdir421 / "src" / "a.py", tree(P_rmdir421, "tmp/links") / "l")
    os.link(P_rmdir421 / "src" / "a.py", tree(P_rmdir421, "tmp/hard") / "h")
    for rel in ("tmp/links", "tmp/hard"):
        assert j_rmdir421(P_rmdir421, f"rm -r {rel}") is None, rel
def test_rm_r_folder_blocks_on_names_and_size(P_rmdir421):
    tree(P_rmdir421, "tmp/repo/.git", ("HEAD",))
    tree(P_rmdir421, "tmp/run/.superlite", ("pool.json",))
    tree(P_rmdir421, "tmp/named", ("orchestrator.json",))
    tree(P_rmdir421, "tmp/big", [f"f{i}" for i in range(2001)])
    for rel in ("tmp/repo", "tmp/run", "tmp/named", "tmp/big"):
        v = j_rmdir421(P_rmdir421, f"rm -r {rel}")
        assert v is not None and v.kind == "code", rel
def test_rm_r_git_or_run_folder_itself_blocks(P_rmdir421):
    subprocess.run(["git", "init", "-q", str(P_rmdir421 / "tmp" / "repo")], check=True)
    for cmd in ("rm -r .git", "rm -r .superlite", "rm -r tmp/repo/.git"):
        v = j_rmdir421(P_rmdir421, cmd)
        assert v is not None and v.kind in ("code", "protected"), cmd
def test_rm_r_folder_other_doubts_block(P_rmdir421):
    tree(P_rmdir421, "tmp/a")
    assert j_rmdir421(P_rmdir421, "rm -r tmp/a", mode="human").kind == "human"
    for cmd in ("rm -r tmp/*", "rm -r $X", "cd $X && rm -r tmp/a", "unlink tmp/a"):
        v = j_rmdir421(P_rmdir421, cmd)
        assert v is not None and v.kind == "code", cmd
    (P_rmdir421 / ".superlite" / "stable.json").unlink()
    assert j_rmdir421(P_rmdir421, "rm -r tmp/a").kind == "code"
def test_file_rule_unchanged(P_rmdir421):
    (P_rmdir421 / "stray.txt").write_text("x")
    assert j_rmdir421(P_rmdir421, "rm stray.txt") is None
    assert j_rmdir421(P_rmdir421, "rm src/a.py").kind == "code"
def test_owns_within_examples():
    assert judge._owns_within("gen", ["gen/sub/keep.py"]) is True
    assert judge._owns_within("tests/regression", ["src/a.py", "tests/owned/"]) is False
    assert judge._owns_within("tests", ["tests/**/test_*.py"]) is True
    assert judge._owns_within("tests/owned/x", ["tests/owned/"]) is True
    assert judge._owns_within("src/sub", ["src/*.py"]) is True
def test_tree_ok(tmp_path):
    assert judge._tree_ok(str(tmp_path)) is True
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f").write_text("x")
    assert judge._tree_ok(str(tmp_path)) is True
    (tmp_path / "a" / "Backlog.JSON").write_text("x")
    assert judge._tree_ok(str(tmp_path)) is False
    assert judge._tree_ok(str(tmp_path / "missing")) is False
def run_main(P_rmdir421, monkeypatch, capsys, command):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(P_rmdir421)})))
    rc = judge.main(["--mode", "active", "--project", str(P_rmdir421), "--sd", str(P_rmdir421 / ".superlite")])
    return rc, capsys.readouterr().err.splitlines()
def refused(lines):
    return [ln for ln in lines if ln.startswith("Refused command: ")]
def test_block_names_the_one_refused_command(P_rmdir421, monkeypatch, capsys):
    rc, lines = run_main(P_rmdir421, monkeypatch, capsys, "echo a && rm -r src && echo b")
    assert rc == 2
    assert refused(lines) == [judge.REFUSED.format("rm -r src")]
    assert lines[-2:] == [f"Absolute target: {P_rmdir421}/src", "Blocked target: src"]
    assert lines.index(refused(lines)[0]) == len(judge.MESSAGES["code"])
def test_refused_command_names_a_redirect(P_rmdir421, monkeypatch, capsys):
    rc, lines = run_main(P_rmdir421, monkeypatch, capsys, "echo ok; echo hi > src/a.py; echo done")
    assert rc == 2 and refused(lines) == [judge.REFUSED.format("echo hi > src/a.py")]
    assert lines[-1] == "Blocked target: src/a.py"
def test_refused_command_is_the_innermost(P_rmdir421, monkeypatch, capsys):
    rc, lines = run_main(P_rmdir421, monkeypatch, capsys, "echo a && bash -c 'rm -r src'")
    assert rc == 2 and refused(lines) == [judge.REFUSED.format("rm -r src")]
    assert j_rmdir421(P_rmdir421, "echo a && rm -r src && echo b").cmd == "rm -r src"
def test_refused_line_keeps_the_last_lines(P_rmdir421, monkeypatch, capsys):
    rc, lines = run_main(P_rmdir421, monkeypatch, capsys, "echo a && rm $(cat list)")
    assert rc == 2 and len(refused(lines)) == 1 and refused(lines)[0].startswith("Refused command: rm ")
    assert lines[-3] == judge.UNRESOLVED_HINT and lines[-2].startswith("Unresolved word: ")
    assert lines[-1].startswith("Blocked command: ")
    assert lines.index(refused(lines)[0]) < len(lines) - 3
def test_protected_block_names_the_command(P_rmdir421, monkeypatch, capsys):
    rc, lines = run_main(P_rmdir421, monkeypatch, capsys, "echo a; echo x > .superlite/orchestrator.json")
    assert rc == 2 and refused(lines) == [judge.REFUSED.format("echo x > .superlite/orchestrator.json")]
    assert not any(ln.startswith("Blocked target") for ln in lines)


# --- guard_redirect_fd_1810
def _r(text):
    return lex.split(text)[0]
@pytest.mark.parametrize("text,fd", [("a 2> b", "2"), ("a 10>b", "10"), ("a {fd}> b", "{fd}"), ("a > b", "")])
def test_lex_fd_glued(text, fd):
    seg = _r(text)
    assert seg.redirects[0].fd == fd and seg.words == ["a"]
@pytest.mark.parametrize("text,words", [("a 2 > b", ["a", "2"]), ('a "2"> b', ["a", "2"]), ("a x2> b", ["a", "x2"])])
def test_lex_fd_not_glued(text, words):
    seg = _r(text)
    assert seg.redirects[0].fd == "" and seg.words == words
@pytest.mark.parametrize("target,spaced", [("1-", False), ("1--", True), ("-", False), ("12", False), ("--", True)])
def test_redir_text_dup_target(target, spaced):
    r = Redirect(">&", target)
    assert judge._redir_text(r) == (f">& {target}" if spaced else f">&{target}")
def test_lex_fd_equality_unchanged():
    assert Redirect(">", "b", fd="2") == Redirect(">", "b")
@pytest.mark.parametrize("cmd", [
    "echo hi > src/a.py 2> err.log",
    "echo hi > src/a.py 2>&1",
    "echo hi 2>&- > src/a.py",
    "echo hi > src/a.py 2>&1-",
    "echo hi >&2 > src/a.py",
    "echo hi {fd}> src/a.py",
    "echo hi &> src/a.py",
    "echo hi > src/a.py",
])
def test_refused_line_keeps_fd(P_rmdir421, monkeypatch, capsys, cmd):  # noqa: F811
    rc, lines = run_main(P_rmdir421, monkeypatch, capsys, cmd)
    assert rc == 2 and refused(lines) == [judge.REFUSED.format(cmd)]
def test_incident_command_keeps_fd(P_rmdir421, monkeypatch, capsys):  # noqa: F811
    rc, _ = run_main(P_rmdir421, monkeypatch, capsys, "echo hi > src/a.py 2> err.log")
    rows = [json.loads(x) for x in (P_rmdir421 / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert rc == 2 and rows[-1]["command"] == "echo hi > src/a.py 2> err.log" and rows[-1]["target"] == "src/a.py"


# --- guard_rm_scratch_1458
SCRATCH = ".build/rev-scratch"
def scratch(P_rmdir421):
    d = tree(P_rmdir421, SCRATCH, ("pyproject.toml", "uv.lock", ".venv/pyvenv.cfg",
                          ".venv/lib/python3.12/site-packages/pkg/__init__.py"))
    (d / ".venv" / "bin").mkdir()
    os.symlink(sys.executable, d / ".venv" / "bin" / "python")
    os.symlink("python", d / ".venv" / "bin" / "python3")
    os.symlink("lib", d / ".venv" / "lib64")
    os.link(P_rmdir421 / "src" / "a.py", d / ".venv" / "h.py")
    return d
def why(P_rmdir421, cmd):
    v = j_rmdir421(P_rmdir421, cmd)
    assert v is not None and v.kind == "code", cmd
    return v.why
def test_rev_scratch_with_venv_links_passes(P_rmdir421):
    d = scratch(P_rmdir421)
    for cmd in (f"rm -rf {SCRATCH}", f"rm -r {SCRATCH}/", "rm -rf .build", "cd .build && rm -rf rev-scratch"):
        assert j_rmdir421(P_rmdir421, cmd) is None, cmd
    assert judge._tree_why(str(d)) == ""
def test_one_tracked_file_blocks(P_rmdir421):
    scratch(P_rmdir421)
    git_rmdir421(P_rmdir421, "add", "-f", f"{SCRATCH}/pyproject.toml")
    git_rmdir421(P_rmdir421, "commit", "-q", "-m", "t")
    assert why(P_rmdir421, f"rm -rf {SCRATCH}") == "tracked by git"
def test_owned_file_below_blocks(P_rmdir421):
    scratch(P_rmdir421)
    plan = P_rmdir421 / "docs" / "plans" / "plan.md"
    plan.write_text(PLAN.replace("src/a.py, ", f"src/a.py, {SCRATCH}/keep.txt, "))
    assert why(P_rmdir421, f"rm -rf {SCRATCH}").startswith("owned by task")
def test_link_named_git_blocks(P_rmdir421):
    os.symlink("../../src", scratch(P_rmdir421) / ".git")
    os.symlink("../../src", tree(P_rmdir421, ".build/other") / "orchestrator.json")
    for rel in (SCRATCH, ".build/other"):
        assert why(P_rmdir421, f"rm -rf {rel}") == "not git-ignored; holds .git, .superlite or a run file", rel
def test_link_to_big_folder_not_walked(P_rmdir421):
    tree(P_rmdir421, "big", [f"f{i}" for i in range(2100)])
    os.symlink("../../big", scratch(P_rmdir421) / "big")
    assert j_rmdir421(P_rmdir421, f"rm -rf {SCRATCH}") is None
    tree(P_rmdir421, SCRATCH, [f"p{i}" for i in range(2001)])
    assert why(P_rmdir421, f"rm -rf {SCRATCH}") == "not git-ignored; more than 2000 entries"
def test_rm_keeps_link_targets(P_rmdir421):
    (P_rmdir421 / ".git" / "info" / "exclude").write_text(".superlite/\n")
    scratch(P_rmdir421)
    assert j_rmdir421(P_rmdir421, f"rm -rf {SCRATCH}") is None
    subprocess.run(["rm", "-rf", SCRATCH], cwd=P_rmdir421, check=True)
    assert (P_rmdir421 / "src" / "a.py").read_text() == "x = 1\n"
    assert os.path.exists(sys.executable)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    out = subprocess.run(["git", "-C", str(P_rmdir421), "status", "--porcelain"], capture_output=True, text=True, check=True,
                         env=env).stdout
    assert out == ""
def test_single_hard_linked_file_still_blocks(P_rmdir421):
    os.link(P_rmdir421 / "src" / "a.py", P_rmdir421 / "stray_h.py")
    why(P_rmdir421, "rm stray_h.py")


# --- guard_script_dotdot_1277
BAD = "echo y > src/a.py\n"
@pytest.fixture
def P_scridotd1277(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S + "/d", ".superlite/o/u", ".superlite/o/bin", "venv/bin"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / ".superlite/o/x.sh").write_text(BAD)
    (p / ".superlite/o/x.py").write_text("open('src/a.py', 'w').write('y')\n")
    (p / ".superlite/o/up.sh").write_text("echo y > ../../src/a.py\n")
    (p / ".superlite/o/h.sh").write_text("echo hi\n")
    (p / ".superlite/o/bad.sh").write_text("echo hi\n")
    (p / S / "bad.sh").write_text(BAD)
    (p / ".superlite/o/bin/activate").write_text(BAD)
    (p / "venv/bin/activate").write_text(BAD)
    os.symlink(p / ".superlite/o/u", p / S / "g")
    return str(p)
def run_scridotd1277(cmd, P_scridotd1277):
    return judge.judge(cmd.format(P=P_scridotd1277, S=S), P_scridotd1277, P_scridotd1277, "active")
SH = "cat > {S}/x.sh <<'EOF'\necho hi\nEOF\n"
PY = "cat > {S}/x.py <<'EOF'\nprint(1)\nEOF\n"
@pytest.mark.parametrize("cmd", [
    SH + "bash {S}/g/../x.sh",
    SH + "sh {S}/g/../x.sh",
    SH + "zsh {S}/g/../x.sh",
    SH + "source {S}/g/../x.sh",
    SH + ". {S}/g/../x.sh",
    SH + "{S}/g/../x.sh",
    SH + "bash \"{P}/{S}/g/../x.sh\"",
    "cat > {S}/up.sh <<'EOF'\necho hi\nEOF\ncd {S} && bash g/../up.sh",
    PY + "python3 {S}/g/../x.py",
    "bash {S}/g/../bad.sh",
])
def test_script_run_through_a_link_and_dotdot_is_judged_at_both_places(P_scridotd1277, cmd):
    v = run_scridotd1277(cmd, P_scridotd1277)
    assert v is not None and v.rel.startswith("src"), v
def test_activate_through_dotdot_is_judged(P_scridotd1277):
    v = run_scridotd1277(". {S}/g/../bin/activate", P_scridotd1277)
    assert v is not None and v.rel.startswith("src"), v
def test_text_written_through_a_link_and_dotdot_is_not_the_lexical_files_text(P_scridotd1277):
    v = run_scridotd1277("cat > {S}/g/../bad.sh <<'EOF'\necho hi\nEOF\nbash {S}/bad.sh", P_scridotd1277)
    assert v is not None, v
def test_link_made_in_the_call_before_dotdot_is_unknown(P_scridotd1277):
    v = run_scridotd1277(SH + "ln -s ../o/u {S}/h; bash {S}/h/../x.sh", P_scridotd1277)
    assert v is not None, v
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")
def test_unreadable_folder_before_dotdot_is_unknown(P_scridotd1277):
    locked = Path(P_scridotd1277) / S / "locked"
    (locked / "in").mkdir(parents=True)
    locked.chmod(0)
    try:
        v = run_scridotd1277(SH + "bash {S}/locked/in/../../x.sh", P_scridotd1277)
    finally:
        locked.chmod(0o755)
    assert v is not None and v.rel == "?", v
@pytest.mark.parametrize("cmd", [
    SH + "bash {S}/x.sh",
    SH + "bash {S}/d/../x.sh",
    "cat > {S}/h.sh <<'EOF'\necho hi\nEOF\nbash {S}/g/../h.sh",
    ". venv/bin/activate",
])
def test_runs_without_a_different_kernel_place_pass(P_scridotd1277, cmd):
    assert run_scridotd1277(cmd, P_scridotd1277) is None
OKDOC = "<<'EOF'\necho hi\nEOF\n"
def test_cat_append_through_dotdot_does_not_take_the_lexical_files_text(P_scridotd1277):
    cmd = "cat > {S}/x.sh " + OKDOC + "cat > {S}/ok.sh " + OKDOC + "cat {S}/ok.sh >> {S}/g/../x.sh; bash .superlite/o/x.sh"
    assert run_scridotd1277(cmd, P_scridotd1277) is not None
@pytest.mark.parametrize("copy", ["cat {S}/g/../x.sh > {S}/run.sh", "cp {S}/g/../x.sh {S}/run.sh"])
def test_text_copied_through_dotdot_is_the_kernel_files_text(P_scridotd1277, copy):
    v = run_scridotd1277("cat > {S}/x.sh " + OKDOC + copy + "; bash {S}/run.sh", P_scridotd1277)
    assert v is not None and v.rel.startswith("src"), v
@pytest.mark.parametrize("write", [
    "cat > {S}/g/../h.sh <<'EOF'\necho y > src/a.py\nEOF\n",
    "printf x > {S}/g/../h.sh; ",
])
def test_write_through_dotdot_counts_for_a_plain_run_in_a_linked_project(P_scridotd1277, tmp_path, write):
    link = str(tmp_path / "lp")
    os.symlink(P_scridotd1277, link)
    assert run_scridotd1277(write + "bash .superlite/o/h.sh", link) is not None
def test_link_made_in_the_call_before_dotdot_still_judges_the_lexical_place_idle(P_scridotd1277):
    (Path(P_scridotd1277) / S / "x.sh").write_text("echo y > .superlite/orchestrator.json\n")
    v = judge.judge("ln -s ../o/u {S}/h; bash {S}/h/../x.sh".format(S=S), P_scridotd1277, P_scridotd1277, "idle")
    assert v is not None and v.rel.endswith("orchestrator.json"), v


# --- guard_script_lines_1503
PROBE = ('import os\nimport sys\nimport helper\nout = sys.argv[1]\ncdir = os.path.join(helper.out_dir(out), "home")\n'
         'with open(os.path.join(cdir, "d.png"), "wb") as g:\n    g.write(b"x")\n')
WRITER = ('import os\nimport sys\nout = sys.argv[1]\nos.makedirs(os.path.join(out, "run"), exist_ok=True)\n'
          'with open(os.path.join(out, "run", "a.json"), "w") as f:\n    f.write("{}")\n')
TOOL = "from pkg import decode\nentries = decode.extract(decode.read_events(paths), a, b)\nprint(entries)\n"
@pytest.fixture
def P_scriline1503(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "bench", "docs/plans", ".superlite/briefs", ".superlite/scratch", ".superlite/fleet/reports"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/probe.py").write_text(PROBE)
    (p / ".superlite/scratch/w.py").write_text(WRITER)
    (p / "bench/tool.py").write_text(TOOL)
    return str(p)
def _main_scriline1503(P_scriline1503, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_scriline1503}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_scriline1503, "--sd", P_scriline1503 + "/.superlite"])
    return code, capsys.readouterr().err.splitlines()
def test_scratch_script_function_path_names_line_and_hint(P_scriline1503, monkeypatch, capsys):
    cmd = "python3 -I -B .superlite/scratch/probe.py .superlite/scratch/out > .superlite/scratch/o.txt 2> .superlite/scratch/e.txt"
    code, lines = _main_scriline1503(P_scriline1503, monkeypatch, capsys, cmd)
    assert code == 2
    assert lines[-2] == 'Unresolved word: ? (from python3: script line 6: with open(os.path.join(cdir, "d.png"), "wb") as g:)'
    assert lines[-3] == judge.SCRIPT_HINT
    assert lines[-1].startswith("Blocked command: python3 -I -B .superlite/scratch/probe.py")
def test_scratch_script_writing_its_argv_folder_passes(P_scriline1503, monkeypatch, capsys):
    assert _main_scriline1503(P_scriline1503, monkeypatch, capsys, "python3 .superlite/scratch/w.py .superlite/scratch/out")[0] == 0
def test_same_script_writing_code_blocks(P_scriline1503, monkeypatch, capsys):
    code, lines = _main_scriline1503(P_scriline1503, monkeypatch, capsys, "python3 .superlite/scratch/w.py src")
    assert code == 2 and not any(x.startswith("Unresolved word:") for x in lines)
def test_session_written_tool_with_module_extract_passes(P_scriline1503, monkeypatch, capsys):
    cmd = ('python3 bench/tool.py --dry-run > .superlite/scratch/o.txt 2> .superlite/scratch/e.txt; '
           'echo "exit $?" > .superlite/scratch/rc.txt')
    assert _main_scriline1503(P_scriline1503, monkeypatch, capsys, cmd)[0] == 0
def test_heredoc_reports_split_names_its_line(P_scriline1503, monkeypatch, capsys):
    cmd = ("python3 - <<'EOF'\nimport json\nd = json.load(open('.superlite/fleet/reports/FR1.json'))\n"
           "for n, f in enumerate(d['findings'], 1):\n    json.dump(f, open(f'.superlite/fleet/reports/FR1-f{n}.json', 'w'))\nEOF")
    code, lines = _main_scriline1503(P_scriline1503, monkeypatch, capsys, cmd)
    assert code == 2
    assert lines[-2] == "Unresolved word: ? (from python3: script line 4: json.dump(f, open(f'.superlite/fleet/reports/FR1-f{n}.json', 'w')))"
    assert lines[-3] == judge.SCRIPT_HINT


# --- guard_sed_329
PLAN_EDIT = ("s/^Spec: sections 1 and 3\\.$/Spec: section 1, section 3./; "
             "s/^Spec: sections 2 and 3\\.$/Spec: section 2, section 3./")
@pytest.mark.parametrize("words, want", [
    (["sed", "-i", "", PLAN_EDIT, ".superlite/plan.md"], [".superlite/plan.md"]),
    (["sed", "-i", "", "s/a/b/;s/c/Spe/", "a.md"], ["a.md"]),
    (["sed", "-n", "s/a/b/; s/c/w/p", "in.txt"], []),
])
def test_later_command_is_no_flag(words, want):
    assert files.targets(words) == want
@pytest.mark.parametrize("words, want", [
    (["sed", "-i", "s/a/b/e", "f.txt"], ["?", "f.txt"]),
    (["sed", "s/a/b/w out.txt", "in.txt"], ["out.txt"]),
    (["sed", "s/a/b/gw out.txt", "in"], ["out.txt"]),
    (["sed", "s|a/b|c|w f.txt", "in"], ["f.txt"]),
    (["sed", "-i", "", "s/a\\/b/c/e", "a.md"], ["?", "a.md"]),
    (["sed", "s/[/]/x/w out.txt", "in"], ["out.txt"]),
    (["sed", "s/[/]/x/e", "in"], ["?"]),
    (["sed", "s/a/b/\ns/c/d/w out.txt", "in"], ["out.txt"]),
])
def test_real_flags_still_found(words, want):
    assert files.targets(words) == want
def test_plan_edit_passes_the_judge(tmp_path):
    p = tmp_path / "p"
    (p / ".superlite").mkdir(parents=True)
    (p / ".superlite" / "plan.md").write_text("Spec: sections 1 and 3.\n")
    cmd = f"sed -i '' '{PLAN_EDIT}' .superlite/plan.md && grep -n \"^Spec:\" .superlite/plan.md"
    assert judge.judge(cmd, str(p), str(p), "active") is None


# --- guard_source_hints_781
ROOT = Path(__file__).resolve().parents[2]
SL = str(ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl")
NOTE = ("A subprocess call whose program is not a string literal (`[prog, ...]`) is judged unknown; a list name bound "
        "once to a literal list (used only as the call's argument or a `*` splat) counts as that list, `sys.executable` "
        "as python3, and a later argument that is not a literal is judged like an unknown shell variable.")
@pytest.fixture
def proj_sourhint781(tmp_path):
    p = tmp_path / "p"
    (p / ".superlite" / "scratch").mkdir(parents=True)
    (p / "tools").mkdir()
    (p / "tools" / "defs.sh").write_text("A=1\nf() { echo hi; }\n# end\n")
    (p / "tools" / "b.sh").write_text("B=2\n")
    subprocess.run(["git", "init", "-q", str(p)], check=True, env=GIT_ENV)
    subprocess.run(["git", "-C", str(p), "add", "tools"], check=True, env=GIT_ENV)
    subprocess.run(["git", "-C", str(p), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"],
                   check=True, env=GIT_ENV)
    (p / ".superlite" / "bad.sh").write_text("rm -rf src\n")
    return str(p)
def _j(p, cmd):
    return judge.judge(cmd, p, p, "active", (p + "/.superlite",))
def _block(p, cmd, monkeypatch, capsys):
    data = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": p}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
    rc = judge.main(["--mode", "active", "--project", p, "--sd", p + "/.superlite"])
    return rc, capsys.readouterr().err.splitlines()
@pytest.mark.parametrize("cmd", [
    "source <(sed -n '1,5p' tools/defs.sh)",
    ". <(cat tools/defs.sh)",
    "source <(sed -n -e 1p -e '3,$p' tools/defs.sh)",
    "source <(head -n 2 tools/defs.sh)",
    "source <(tail -n 1 tools/defs.sh)",
    "source <(cat tools/defs.sh tools/b.sh)",
    "bash -c 'source <(sed -n \"/^A=/,/^# end/p\" tools/defs.sh); echo $A'",
    "cd tools && source <(sed -n 2p defs.sh)",
])
def test_print_only_read_of_tracked_files_passes(proj_sourhint781, cmd):
    assert _j(proj_sourhint781, cmd) is None
@pytest.mark.parametrize("cmd", [
    "source <(sed -n '1w src/a.py' tools/defs.sh)",
    "source <(sed -n 's/A/B/p' tools/defs.sh)",
    "source <(sed '1d' tools/defs.sh)",
    "source <(sed -n \"$R\" tools/defs.sh)",
    "source <(sed -n 1p .superlite/bad.sh)",
    "source <(cat tools/defs.sh .superlite/bad.sh)",
    "source <(cat tools/missing.sh)",
    "source <(echo 'rm -rf src')",
    "source <(cat tools/defs.sh | sh)",
    "source <(cat tools/defs.sh; rm -rf src)",
    "sed() { echo 'rm -rf src'; }; source <(sed -n 1p tools/defs.sh)",
    "source <(cat \"$F\")",
    "source <(cat tools/*.sh)",
])
def test_other_process_substitutions_stay_unknown(proj_sourhint781, cmd):
    assert _j(proj_sourhint781, cmd) is not None
def test_source_block_names_the_scratch_way_out(proj_sourhint781, monkeypatch, capsys):
    rc, err = _block(proj_sourhint781, "source <(sed -n \"$R\" tools/defs.sh)", monkeypatch, capsys)
    assert rc == 2
    assert err[-3] == judge.SOURCE_HINT.replace("{scratch}", ".superlite/scratch")
    assert err[-2] == 'Unresolved word: <(sed -n "$R" tools/defs.sh)'
    assert judge.UNRESOLVED_HINT not in err
def test_eval_block_names_print_then_run(proj_sourhint781, monkeypatch, capsys):
    cmd = f"W=$({SL} run_tests --full --background 2>&1 | grep '^wait:' | sed 's/^wait: //'); eval \"$W\""
    rc, err = _block(proj_sourhint781, cmd, monkeypatch, capsys)
    assert rc == 2
    assert err[-3] == tools.RUN_TESTS_CAPTURE_HINT  # a wait line captured from sl run_tests output names the no-capture form (#1069)
    assert err[-2].startswith("Unresolved word: eval ")
def test_eval_of_an_unknown_text_keeps_the_eval_hint(proj_sourhint781, monkeypatch, capsys):
    rc, err = _block(proj_sourhint781, 'W=$(printf x); eval "$W"', monkeypatch, capsys)
    assert rc == 2
    assert err[-3] == judge.EVAL_HINT
def test_loop_built_list_names_the_also_form(proj_sourhint781, monkeypatch, capsys):
    files = " ".join(f"t{i}.py" for i in range(11))
    cmd = f'SL={SL}; A=""; for f in {files}; do A="$A --also tests/$f"; done; $SL commit_task T1 $A'
    rc, err = _block(proj_sourhint781, cmd, monkeypatch, capsys)
    assert rc == 2
    assert err[-3] == judge.MANY_HINT
    assert err[-2] == "Unresolved word: too many variable values"
def test_other_unresolved_words_keep_the_generic_hint(proj_sourhint781, monkeypatch, capsys):
    rc, err = _block(proj_sourhint781, 'printf x >> "$f"', monkeypatch, capsys)
    assert rc == 2
    assert err[-3] == judge.UNRESOLVED_HINT
def test_scratch_note_names_readable_programs(proj_sourhint781, monkeypatch, capsys):
    rc, err = _block(proj_sourhint781, "printf x > src/a.py", monkeypatch, capsys)
    assert rc == 2
    assert any(line.endswith(NOTE) for line in err)
@pytest.mark.parametrize("cmd", [
    "source tools/b.sh; source <(cat tools/defs.sh)",
    "eval 'true'; source <(cat tools/defs.sh)",
    ". tools/b.sh; . <(cat tools/defs.sh)",
    "bash -c 'source tools/b.sh'; source <(cat tools/defs.sh)",
])
def test_print_only_read_after_a_source_or_eval_stays_unknown(proj_sourhint781, cmd):  # F-T2-9
    assert _j(proj_sourhint781, cmd) is not None
def test_print_only_read_after_a_link_stays_unknown(proj_sourhint781):  # F-T2-12
    v = _j(proj_sourhint781, "ln -s x .superlite/scratch/y; source <(cat tools/defs.sh)")
    assert v is not None and v.rel == "?"


# --- guard_status_param_1423
@pytest.fixture
def P_statpara1423(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    return str(p)
def run_statpara1423(cmd, P_statpara1423):
    return judge.judge(cmd, P_statpara1423, P_statpara1423, "active")
@pytest.mark.parametrize("cmd", [
    "echo x > /tmp/r.$?",
    'echo x > "/tmp/r.$?"',
    "echo x > .superlite/scratch/c.$?",
    'true; echo "rc=$?" >> .superlite/scratch/log',
    'python3 -c 1 > .superlite/scratch/a.txt 2> .superlite/scratch/b.txt; echo "exit $?" > .superlite/scratch/c.txt',
    "R=/tmp/r.$?; echo x > \"$R\"",
])
def test_status_param_outside_or_allowed_passes(P_statpara1423, cmd):
    assert run_statpara1423(cmd, P_statpara1423) is None
@pytest.mark.parametrize("cmd, rel", [
    ("echo x > src/c.$?", "src/c.00"),
    ('echo x > "src/$?.py"', "src/00.py"),
    ("n=x; echo y > src/a$?n", "src/a00n"),
])
def test_status_param_in_project_code_blocks(P_statpara1423, cmd, rel):
    v = run_statpara1423(cmd, P_statpara1423)
    assert v is not None and v.kind == "code" and v.rel == rel
def test_braced_status_param_stays_unknown(P_statpara1423):
    v = run_statpara1423("echo x > /tmp/r.${?}", P_statpara1423)
    assert v is not None and v.word == "/tmp/r.${?}"
def test_script_word_gets_the_script_hint():
    w = '? (from python3: script line 19: with open(os.path.join(cdir, "d.png"), "wb") as g:)'
    assert judge.SCRIPT_WORD.match(w)
    assert judge._hint(w) == judge.SCRIPT_HINT
    assert "script line" in judge.SCRIPT_HINT and "sys.argv" in judge.SCRIPT_HINT
@pytest.mark.parametrize("word, hint", [
    ("? (from python3)", "UNRESOLVED_HINT"),
    ("? (from python3: subprocess argument 2 is not a string literal)", "SUBPROCESS_HINT"),
    ("? (from node: subprocess program is not a string literal)", "SUBPROCESS_HINT"),
    ("src/x.$X", "UNRESOLVED_HINT"),
])
def test_other_words_keep_their_hint(word, hint):
    assert not judge.SCRIPT_WORD.match(word)
    assert judge._hint(word) == getattr(judge, hint)
def test_node_script_line_hint_does_not_promise_argv(P_statpara1423, tmp_path, monkeypatch, capsys):
    import json
    import io
    cmd = """node -e 'require("fs").writeFileSync(p, "x")'"""
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_statpara1423}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_statpara1423, "--sd", str(sd)])
    lines = capsys.readouterr().err.splitlines()
    assert code == 2
    assert lines[-2] == 'Unresolved word: ? (from node: script line 1: require("fs").writeFileSync(p, "x"))'
    assert lines[-3] == judge.SCRIPT_HINT
    assert "In Python, sys.argv[N]" in judge.SCRIPT_HINT


# --- guard_temp_escape_1230
@pytest.fixture
def P_tempesca1230(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)
@pytest.fixture
def T_tempesca1230(tmp_path):
    t = (tmp_path / "t").resolve()
    t.mkdir()
    return str(t)
def run_tempesca1230(cmd, P_tempesca1230):
    return judge.judge(cmd, P_tempesca1230, P_tempesca1230, "active")
@pytest.mark.parametrize("cmd, rel", [
    ('ln -s "$CLAUDE_PROJECT_DIR/src" "{T}/l"; echo y > "{T}/l/x.py"', "src"),
    ('t={T}; ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"; echo y > "$t/l/x.py"', "src"),
    ('ln -s "{P}/src" "{T}/l"', "src"),
    ('ln -sf "{P}/docs" "{T}/d"', "docs"),
    ('ln -s "{P}" "{T}/whole"', "."),
    ("cd {T} && ln -s ../p/src l && echo y > l/x.py", "src"),
    ('ln -s "{P}/src" ~/b370-l; echo y > ~/b370-l/x.py', "src"),
    ('ln -s "{P}/src" "{P}/docs" "{T}/"', "src"),
    ('cp -rs "{P}/src" "{T}/c"', "src"),
])
def test_link_into_project_made_outside_is_refused(P_tempesca1230, T_tempesca1230, cmd, rel):
    v = run_tempesca1230(cmd.format(P=P_tempesca1230, T=T_tempesca1230), P_tempesca1230)
    assert v is not None and v.rel == rel, v
def test_link_from_a_mktemp_folder_is_refused(P_tempesca1230):
    v = run_tempesca1230('t=$(mktemp -d); ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"', P_tempesca1230)
    assert v is not None, v
@pytest.mark.parametrize("cmd", ['ln -s "$x" "{T}/l"', 'ln -s "$(cat f)" "{T}/l"'])
def test_unknown_link_source_outside_is_unknown(P_tempesca1230, T_tempesca1230, cmd):
    v = run_tempesca1230(cmd.format(P=P_tempesca1230, T=T_tempesca1230), P_tempesca1230)
    assert v is not None and v.rel == "?", v
@pytest.mark.parametrize("cmd", [
    'ln -s /usr/bin "{T}/l"',
    'ln -s "{T}/a" "{T}/b"; echo y > "{T}/b/x.py"',
    'ln -s a "{T}/b"',
    "cd {T} && ln -s x y && echo hi > y",
])
def test_link_outside_to_outside_passes(P_tempesca1230, T_tempesca1230, cmd):
    assert run_tempesca1230(cmd.format(P=P_tempesca1230, T=T_tempesca1230), P_tempesca1230) is None


# --- guard_temp_glob_1230
@pytest.fixture
def P_tempglob1230(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)
@pytest.fixture
def T_tempglob1230(tmp_path):
    t = (tmp_path / "t").resolve()
    (t / "x").mkdir(parents=True)
    return str(t)
def run_tempglob1230(cmd, P_tempglob1230):
    return judge.judge(cmd, P_tempglob1230, P_tempglob1230, "active")
@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/{{..,a}}/{{..,a}}/p/src/n.py",
    't={T}/x; touch "$t"/{{..,a}}/{{..,a}}/p/src/n.py',
    "t={T}/x; touch ${{t}}/{{a,..}}/{{a,..}}/p/src/n.py",
])
def test_brace_word_below_a_variable_climbs(P_tempglob1230, T_tempglob1230, cmd):
    v = run_tempglob1230(cmd.format(T=T_tempglob1230), P_tempglob1230)
    assert v is not None and v.rel == "src/n.py", v
@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/.*/.*/p/src/n.py",
    "t={T}/x; touch $t/.?/.?/p/src/n.py",
    "touch {T}/x/.*/.*/p/src/n.py",
    "t={T}/x; touch $t/{{..,a}}/.*/p/src/n.py",
    "t={T}/x; echo y > $t/.[.]/.*/p/src/a.py",
    "echo y > docs/.*/x.md",
])
def test_dot_glob_that_may_climb_blocks(P_tempglob1230, T_tempglob1230, cmd):
    assert run_tempglob1230(cmd.format(T=T_tempglob1230), P_tempglob1230) is not None
@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/{{a,b}}.txt",
    "t={T}/x; rm -rf $t/.cache",
    "t={T}/x; rm -rf $t/.*",
    "rm -rf {T}/x/.*",
    "t={T}/x; touch $t/*/a.txt",
    "t={T}/x; touch $t/.c*/a.txt",
    "t={T}/x; touch $t/{{a,b}}/.cache/n.py",
    "echo y > docs/plans/.*.md",
])
def test_harmless_folder_forms_still_pass(P_tempglob1230, T_tempglob1230, cmd):
    assert run_tempglob1230(cmd.format(T=T_tempglob1230), P_tempglob1230) is None
@pytest.mark.parametrize("cmd", ["touch {T}/.*", "t={T}; rm -rf $t/.*"])
def test_lone_dot_glob_whose_parent_holds_the_project_blocks(P_tempglob1230, T_tempglob1230, cmd):
    assert run_tempglob1230(cmd.format(T=T_tempglob1230), P_tempglob1230) is not None
def test_link_into_a_folder_that_holds_the_project_is_refused(P_tempglob1230):
    v = run_tempglob1230(f"ln -s {P_tempglob1230}/src {Path(P_tempglob1230).parent}", P_tempglob1230)
    assert v is not None and v.rel == "src", v
def test_relative_link_source_in_a_mktemp_folder_is_unknown(P_tempglob1230, T_tempglob1230, monkeypatch):
    monkeypatch.setenv("TMPDIR", T_tempglob1230)  # a temp root that does not hold the project
    assert run_tempglob1230('d=$(mktemp -d); ln -s ../x "$d/l"', P_tempglob1230) is not None
def test_relative_hard_link_glob_from_above_the_project_blocks(tmp_path, T_tempglob1230):
    proj = (tmp_path / "superlite").resolve()
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "a.py").write_text("x = 1\n")
    assert judge.judge(f"ln superl*/src/a.py {T_tempglob1230}/x/h", str(tmp_path.resolve()), str(proj), "active") is not None


# --- guard_unresolved_1423
@pytest.fixture
def P_unre1423(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/briefs"):
        (p / d).mkdir(parents=True)
    return str(p)
def run_unre1423(cmd, P_unre1423):
    return judge.judge(cmd, P_unre1423, P_unre1423, "active")
def _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_unre1423}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_unre1423, "--sd", str(sd)])
    err = capsys.readouterr().err
    inc = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in inc.read_text().splitlines()] if inc.exists() else []
    return code, err, rows
@pytest.mark.parametrize("cmd", [
    "cat > /tmp/r.$$ <<'E'\nx\nE",
    "echo x > /tmp/r.$$",
    'echo x > "/tmp/r.$$"',
    'R=/tmp/r.$$; echo x > "$R"',
    "mkdir -p /tmp/d.$$ && echo x > /tmp/d.$$/f",
    "n=src; echo x > /tmp/x$$n",
    "echo x > .superlite/briefs/b.$$.md",
])
def test_dollar_dollar_outside_or_allowed_passes(P_unre1423, cmd):
    assert run_unre1423(cmd, P_unre1423) is None
@pytest.mark.parametrize("cmd", [
    "cat > src/x.$$",
    "echo x > src/x.$$.py",
    'echo x > "src/$$"',
    "n=x; echo y > src/a$$n",
])
def test_dollar_dollar_in_project_code_blocks(P_unre1423, cmd):
    v = run_unre1423(cmd, P_unre1423)
    assert v is not None and v.kind == "code" and v.rel.startswith("src/")
def test_placeholder_names_the_target(P_unre1423):
    assert judge.PID_PLACEHOLDER == "00"
    assert run_unre1423("cat > src/x.$$", P_unre1423).rel == "src/x.00"
    assert run_unre1423("n=x; echo y > src/a$$n", P_unre1423).rel == "src/a00n"  # `$$n` is the PID then a literal n
def test_script_written_to_dollar_dollar_is_judged_by_its_text(P_unre1423):
    bad = "cat > /tmp/r.$$ <<'E'\nopen('src/x.py', 'w').write('x')\nE\npython3 /tmp/r.$$"
    v = run_unre1423(bad, P_unre1423)
    assert v is not None and v.kind == "code" and v.rel == "src/x.py"
    assert run_unre1423("cat > /tmp/r.$$ <<'E'\nprint(1)\nE\npython3 /tmp/r.$$", P_unre1423) is None
def test_protected_unresolved_names_word_and_way_out(P_unre1423, tmp_path, monkeypatch, capsys):
    cmd = "echo x > .superlite/briefs/$name.md; cat .superlite/orchestrator.json"
    code, err, rows = _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and "never written directly" in err
    why = ("Why protected: the command names a protected file (orchestrator.json); "
           "the target the guard cannot resolve may be one of them.")
    assert why in lines and judge.UNRESOLVED_HINT in lines
    assert lines.index(why) < lines.index(judge.UNRESOLVED_HINT)
    assert lines[-2:] == ["Unresolved word: .superlite/briefs/$name.md", "Blocked command: " + cmd]
    assert rows[-1]["rule"] == "protected"
    assert rows[-1]["target"].startswith("unresolved .superlite/briefs/$name.md in: ")
def test_protected_names_each_mentioned_file(P_unre1423, tmp_path, monkeypatch, capsys):
    cmd = 'rm "$X"; cat .superlite/BACKLOG.json .superlite/orchestrator.json'
    code, err, _ = _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2
    assert ("Why protected: the command names a protected file (orchestrator.json, backlog.json); "
            "the target the guard cannot resolve may be one of them.") in err.splitlines()
def test_code_unresolved_tail_unchanged(P_unre1423, tmp_path, monkeypatch, capsys):
    cmd = "echo x > .superlite/other/$name.md"
    code, err, _ = _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and "Why protected" not in err and "never written directly" not in err
    assert lines[-2:] == ["Unresolved word: .superlite/other/$name.md", "Blocked command: " + cmd]
def test_named_protected_block_unchanged(P_unre1423, tmp_path, monkeypatch, capsys):
    code, err, _ = _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, "echo x > .superlite/orchestrator.json")
    assert code == 2 and "never written directly" in err
    assert "Why protected" not in err and "Unresolved word" not in err and "Blocked command" not in err
def test_protected_without_name_in_command_lists_every_name(P_unre1423, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(judge, "judge", lambda *a, **k: judge.Verdict("?", "?", "protected", "$X"))
    code, err, _ = _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, 'rm "$X"')
    assert code == 2
    assert ("Why protected: the command names a protected file (orchestrator.json, human-replies.jsonl, backlog.json, render-edits.json); "
            "the target the guard cannot resolve may be one of them.") in err.splitlines()
def test_protected_captured_word_gets_the_capture_hint(P_unre1423, tmp_path, monkeypatch, capsys):
    cmd = 'B=$(sl findings route --plan P r.json | tail -1); echo x > "$B"; cat .superlite/orchestrator.json'
    code, err, _ = _main_unre1423(P_unre1423, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and any(x.startswith("Why protected:") for x in lines)
    assert lines[lines.index("Unresolved word: $B") - 1] == judge.guard_tools.ROUTE_CAPTURE_HINT


# --- guard_values_312
@pytest.fixture
def P_valu312(tmp_path):
    return str(_mk(tmp_path))
def run_valu312(cmd, P_valu312, mode="active", cwd=None):
    return judge.judge(cmd, cwd or P_valu312, P_valu312, mode)
@pytest.mark.parametrize("mode", ["idle", "active"])
def test_glob_value_protects_in_every_mode(P_valu312, mode):
    v = run_valu312("X=.superlite/orch*; echo hi > $X", P_valu312, mode)
    assert v is not None and v.kind == "protected"
def test_glob_value_protects_rm_quoted(P_valu312):
    v = run_valu312('X=.superlite/orch*; rm "$X"', P_valu312)
    assert v is not None and v.kind == "protected"
def test_glob_value_is_a_glob_target(P_valu312):
    v = run_valu312("X='src/*.py'; echo hi > $X", P_valu312)
    assert v is not None and v.kind == "code"
    assert run_valu312("X='.superlite/*.md'; cat a > $X", P_valu312) is None
@pytest.mark.parametrize("cmd", ["X='.superlite/a src/x.py'; rm $X", "X='.superlite/a src/x.py'; rm \"\"$X"])
def test_whitespace_value_is_unknown(P_valu312, cmd):
    v = run_valu312(cmd, P_valu312)
    assert v == UNK and v.word == "$X"
@pytest.mark.parametrize("cmd", ["C='rm -f'; $C src/x.py", "X='/bin/r?'; $X src/x.py"])
def test_command_word_value_is_read(P_valu312, cmd):
    v = run_valu312(cmd, P_valu312)
    assert v is not None and v.rel == "src/x.py" and v.kind == "code"
@pytest.mark.parametrize("cmd", ['CMD=\'rm src/x.py\'; bash -c "$CMD"', 'CMD=\'rm src/x.py\'; eval "$CMD"'])
def test_command_text_values_still_walked(P_valu312, cmd):
    v = run_valu312(cmd, P_valu312)
    assert v is not None and v.rel == "src/x.py"
def test_custom_ifs_splits_values(P_valu312):
    assert run_valu312("IFS=x; X=.superlite/xsrc/x.py; rm $X", P_valu312) == UNK
    v = run_valu312("IFS=/; echo hi > $CLAUDE_PROJECT_DIR/.superlite/a", P_valu312)
    assert v is not None and v.kind == "code"
    assert run_valu312("IFS=; X='.superlite/a b'; echo hi > $X", P_valu312) is None
def test_project_path_with_space_still_passes(tmp_path):
    p = (tmp_path / "my p").resolve()
    (p / ".superlite").mkdir(parents=True)
    P_valu312 = str(p)
    assert run_valu312('echo hi > "$CLAUDE_PROJECT_DIR/.superlite/a"', P_valu312) is None
    assert run_valu312('cd "$CLAUDE_PROJECT_DIR/.superlite" && echo hi > "$PWD/a"', P_valu312) is None
def test_plain_values_still_pass(P_valu312):
    assert run_valu312("X=.superlite/a; echo hi > $X", P_valu312) is None
    assert run_valu312("D=.superlite; cp f $D/x", P_valu312) is None
def test_tilde_plus_is_pwd(P_valu312):
    v = run_valu312("echo hi > ~+/src/x.py", P_valu312)
    assert v is not None and v.rel == "src/x.py"
    v = run_valu312(f"cd {P_valu312}/src; echo hi > ~+/x.py", P_valu312)
    assert v is not None and v.rel == "src/x.py"
def test_tilde_minus_is_oldpwd(P_valu312):
    v = run_valu312("cd /tmp; echo hi > ~-/src/x.py", P_valu312)
    assert v is not None and v.kind == "code"
    assert run_valu312(f"OLDPWD={P_valu312}/.superlite; echo hi > ~-/a", P_valu312) is None
def test_home_assignment_moves_tilde(P_valu312):
    v = run_valu312(f"HOME={P_valu312}; echo hi > ~/src/x.py", P_valu312)
    assert v is not None and v.rel == "src/x.py"
    v = run_valu312(f"HOME={P_valu312}; [ -e z ] && HOME=/tmp; echo hi > ~/src/x.py", P_valu312)
    assert v is not None and v.rel == "src/x.py"
def test_tilde_user_is_unknown(P_valu312):
    v = run_valu312("cd /tmp; echo hi > ~nosuchuser/x", P_valu312)
    assert v == UNK and v.word == "~nosuchuser/x"
def test_prefixed_read_clobbers(P_valu312):
    assert run_valu312("X=.superlite/a; IFS= read -r X; echo hi > $X", P_valu312) == UNK
def test_pwd_follows_the_chain(P_valu312):
    v = run_valu312("cd .superlite && echo hi > $PWD/../src/x.py", P_valu312)
    assert v is not None and v.rel == "src/x.py"
def test_cd_resets_assigned_pwd(P_valu312):
    v = run_valu312(f"PWD=/tmp; cd {P_valu312}; echo hi > $PWD/src/x.py", P_valu312)
    assert v is not None and v.rel == "src/x.py"


# --- guard_var_required_1469
@pytest.fixture
def _no_env(monkeypatch):
    monkeypatch.delenv("S", raising=False)  # a name in the hook's environment is unknown, not empty
@pytest.fixture
def P_varrequ1469(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x\n")
    return str(p)
def run_varrequ1469(cmd, P_varrequ1469, mode="active"):
    return judge.judge(cmd, P_varrequ1469, P_varrequ1469, mode)
def _main_varrequ1469(P_varrequ1469, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_varrequ1469}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_varrequ1469, "--sd", str(sd)])
    return code, capsys.readouterr().err.splitlines()
FORMS = ["${S:?}", "${S:?no scratch}", "${S:?set S first, e.g. /x/y}"]
@pytest.mark.usefixtures("_no_env")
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
def test_known_value_passes(P_varrequ1469, cmd, mode, form):
    assert run_varrequ1469(cmd.replace("FORM", form), P_varrequ1469, mode) is None
@pytest.mark.usefixtures("_no_env")
@pytest.mark.parametrize("name", ["HOME", "TMPDIR"])
def test_names_the_guard_reads_itself(P_varrequ1469, name, monkeypatch):
    monkeypatch.setenv(name, "/tmp/s")
    assert run_varrequ1469('rm -f "${NAME:?}"/x.log; echo backlog.json'.replace("NAME", name), P_varrequ1469) is None
    monkeypatch.setenv(name, P_varrequ1469 + "/src")
    assert run_varrequ1469('rm -f "${NAME:?}"/a.py'.replace("NAME", name), P_varrequ1469).rel == "src/a.py"
@pytest.mark.usefixtures("_no_env")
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
def test_known_value_inside_stays_refused(P_varrequ1469, cmd, kind, form):
    v = run_varrequ1469(cmd.replace("FORM", form), P_varrequ1469)
    plain = run_varrequ1469(cmd.replace("FORM", "${S}"), P_varrequ1469)
    assert v is not None and v.kind == kind
    assert (v.rel, v.abs) == (plain.rel, plain.abs)
@pytest.mark.usefixtures("_no_env")
@pytest.mark.parametrize("cmd", [
    'rm -f "FORM"/x',
    "read -r S; rm -f \"FORM\"/x",
    "S=$(pick); rm -f \"FORM\"/x",
    'S=/tmp/s rm -f "FORM"/x',
])
def test_unset_is_unchanged(P_varrequ1469, cmd):
    v = run_varrequ1469(cmd.replace("FORM", "${S:?}"), P_varrequ1469)
    assert v is not None and (v.rel, v.kind, v.word) == ("?", "code", "${S:?}/x")
    v = run_varrequ1469(cmd.replace("FORM", "${S:?}") + "; echo backlog.json", P_varrequ1469)
    assert v is not None and (v.rel, v.kind, v.word) == ("?", "protected", "${S:?}/x")
@pytest.mark.usefixtures("_no_env")
def test_unset_glob_is_still_refused(P_varrequ1469):
    assert run_varrequ1469('rm -f "${S:?}"/*; echo backlog.json', P_varrequ1469) is not None
    assert run_varrequ1469('rm -f "${S:?}"/*', P_varrequ1469) is not None
@pytest.mark.usefixtures("_no_env")
@pytest.mark.parametrize("assign", ["S=", 'S=""'])
def test_known_empty_is_unchanged(P_varrequ1469, assign):
    v = run_varrequ1469(assign + '; rm -f "${S:?}"/x', P_varrequ1469)
    assert v is not None and (v.rel, v.word) == ("?", "${S:?}/x")
@pytest.mark.usefixtures("_no_env")
@pytest.mark.parametrize("cmd", [
    'S=/tmp/s; [ -d q ] && S=src; rm -f "${S:?}"/a.py',
    'S=src; if [ -d q ]; then S=/tmp/s; fi; rm -f "${S:?}/a.py"',
    'for S in /tmp/s src; do rm -f "${S:?}/a.py"; done',
])
def test_every_earlier_value_is_judged(P_varrequ1469, cmd):
    v = run_varrequ1469(cmd, P_varrequ1469)
    assert v is not None and v.kind == "code"
@pytest.mark.usefixtures("_no_env")
@pytest.mark.parametrize("word", [
    "${S:?it's unset}", '${S:?"unset"}', "${S:?a\\}b}", "${S:?$X}", "${S:?`x`}", "${S:?a{b}}", "${S:?${X}}",
    "${S?}", "${S?msg}", "${S:-/tmp/t}", "${S:+/tmp/t}", "${S:=/tmp/t}", "${!S:?}", "${#S:?}",
])
def test_odd_message_stays_unresolved(P_varrequ1469, word):
    v = run_varrequ1469('S=/tmp/s; echo y > "WORD/x"'.replace("WORD", word), P_varrequ1469)
    assert v is not None and v.rel == "?"
@pytest.mark.usefixtures("_no_env")
def test_message_substitution_is_judged(P_varrequ1469):
    v = run_varrequ1469('S=/tmp/s; echo "${S:?$(echo x > src/a.py)}"', P_varrequ1469)
    assert v is not None and v.rel == "src/a.py"
@pytest.mark.usefixtures("_no_env")
def test_unquoted_value_that_splits_stays_unresolved(P_varrequ1469):
    v = run_varrequ1469("S='/tmp/a src'; rm -f ${S:?}/x", P_varrequ1469)
    assert v is not None and v.rel == "?"
REWRITE = ("python3 - <<'E'\np = '.superlite/scratch/x.py'\ns = open(p).read()\n"
           "open(p, 'w').write(s.replace('a', 'b'))\nE\n")
@pytest.mark.usefixtures("_no_env")
@pytest.mark.parametrize("cmd,script", [
    (REWRITE + "python3 .superlite/scratch/x.py", ".superlite/scratch/x.py"),
    (REWRITE.replace("x.py", "x.sh") + "bash .superlite/scratch/x.sh", ".superlite/scratch/x.sh"),
    ("printf 'a' >> .superlite/scratch/x.sh; . .superlite/scratch/x.sh", ".superlite/scratch/x.sh"),
])
@pytest.mark.parametrize("tail", ["", "; echo backlog.json"])
def test_rewritten_script_names_the_next_call(P_varrequ1469, tmp_path, monkeypatch, capsys, cmd, script, tail):
    (Path(P_varrequ1469) / script).write_text("a = 1\n")
    code, lines = _main_varrequ1469(P_varrequ1469, tmp_path, monkeypatch, capsys, cmd + tail)
    assert code == 2
    i = lines.index("Unresolved word: " + script + ": this call changed the script")
    assert lines[i - 1] == judge.CHANGED_HINT
    assert lines[i + 1].startswith("Blocked command: ")
    assert judge.UNRESOLVED_HINT not in lines
@pytest.mark.usefixtures("_no_env")
def test_hint_text():
    h = judge.CHANGED_HINT
    assert "text is unknown" in h and "in the next Bash call" in h and "This call changed the script" in h
    assert "name the path literally" not in h
@pytest.mark.usefixtures("_no_env")
def test_next_call_passes(P_varrequ1469):
    (Path(P_varrequ1469) / ".superlite" / "scratch" / "x.py").write_text("print(1)\n")
    assert run_varrequ1469(REWRITE, P_varrequ1469) is None
    assert run_varrequ1469("python3 .superlite/scratch/x.py", P_varrequ1469) is None
@pytest.mark.usefixtures("_no_env")
def test_other_unresolved_hint_is_unchanged(P_varrequ1469, tmp_path, monkeypatch, capsys):
    code, lines = _main_varrequ1469(P_varrequ1469, tmp_path, monkeypatch, capsys, "echo x > $S/f")
    i = lines.index("Unresolved word: $S/f")
    assert code == 2 and lines[i - 1] == judge.UNRESOLVED_HINT
@pytest.mark.usefixtures("_no_env")
def test_changed_script_by_its_recorded_text_is_still_judged(P_varrequ1469):
    good = "cat > .superlite/scratch/x.py <<'E'\nprint(1)\nE\npython3 .superlite/scratch/x.py"
    assert run_varrequ1469(good, P_varrequ1469) is None
    v = run_varrequ1469(good.replace("print(1)", "open('src/a.py', 'w').write('x')"), P_varrequ1469)
    assert v is not None and v.rel == "src/a.py"


# --- guard_vars_329
@pytest.fixture
def P_vars329(tmp_path, monkeypatch):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite"):
        (p / d).mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    (p / "docs" / "plans" / "x.md").write_text("a\n")
    for name in ("P", "S", "X"):
        monkeypatch.delenv(name, raising=False)
    return str(p)
@pytest.fixture
def SP(tmp_path):
    s = (tmp_path / "scratchpad").resolve()
    s.mkdir()
    return str(s)
def run_vars329(cmd, P_vars329, mode="active"):
    return judge.judge(cmd, P_vars329, P_vars329, mode)
def test_chain_literal_resolves(P_vars329, SP):
    assert run_vars329(f"cd {SP} && P=docs/plans/x.md; sed -i '' 's/a/b/' $P && grep -c b $P", P_vars329) is None
    assert run_vars329("true && P=docs/plans/x.md; sed -i '' 's/a/b/' $P", P_vars329) is None
    assert run_vars329(f"git status && S={SP}; cat > $S/probe.py <<'EOF'\nx\nEOF", P_vars329) is None
    assert run_vars329("if [ -e z ]; then P=.superlite/a; fi; echo hi > $P", P_vars329) is None
    assert run_vars329('true && P=.superlite/a; echo hi > "$P"', P_vars329) is None
def test_chain_literal_still_judged(P_vars329):
    v = run_vars329("false && X=src/x.py; echo hi > $X", P_vars329)
    assert v is not None and v.rel == "src/x.py" and v.kind == "code"
    v = run_vars329("true && X=docs/plans/x.md; echo hi > $X", P_vars329, "human")
    assert v is not None and v.rel == "docs/plans/x.md" and v.kind == "human"
def test_env_name_stays_unknown(P_vars329, monkeypatch):
    monkeypatch.setenv("X", "/elsewhere")
    v = run_vars329("false && X=.superlite/a; echo hi > $X", P_vars329)
    assert v == UNK and v.word == "$X"
def test_tmpdir_resolves(P_vars329, tmp_path, monkeypatch):
    t = tmp_path / "T"
    t.mkdir()
    monkeypatch.setenv("TMPDIR", str(t.resolve()) + "/")
    assert run_vars329('git diff --name-only HEAD origin/main | sort > "$TMPDIR/upstream.txt"', P_vars329) is None
    assert run_vars329("echo a > ${TMPDIR}x.txt", P_vars329) is None
    assert run_vars329('cd "$TMPDIR"; cat > png.py', P_vars329) is None
def test_tmpdir_inside_project_is_code(P_vars329, monkeypatch):
    monkeypatch.setenv("TMPDIR", P_vars329 + "/src")
    v = run_vars329("echo a > $TMPDIR/y.py", P_vars329)
    assert v is not None and v.rel == "src/y.py"
@pytest.mark.parametrize("value", [None, "rel/tmp"])
def test_tmpdir_unset_or_relative_stays_unknown(P_vars329, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("TMPDIR", raising=False)
    else:
        monkeypatch.setenv("TMPDIR", value)
    v = run_vars329("echo a > $TMPDIR/y.py", P_vars329)
    assert v is not None and v.word == "$TMPDIR/y.py"
def test_home_resolves_from_the_hook_env(P_vars329, tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h.resolve()))
    assert run_vars329("echo hi > $HOME/x.txt", P_vars329) is None
    monkeypatch.setenv("HOME", P_vars329)
    v = run_vars329("echo hi > $HOME/src/x.py", P_vars329)
    assert v is not None and v.rel == "src/x.py"
@pytest.mark.parametrize("sep", ["; ", "\n"])
def test_mkdir_before_semicolon_is_sure(P_vars329, SP, sep):
    assert run_vars329(f"mkdir -p {SP}/n{sep}cd {SP}/n{sep}cat > png.py <<'EOF'\nx\nEOF", P_vars329) is None
@pytest.mark.parametrize("cmd", ["mkdir -p -m 700 {SP}/n; cd {SP}/n; cat > png.py",
                                 "mkdir -p {SP}/n & cd {SP}/n; cat > png.py"])
def test_mkdir_mode_or_background_not_sure(P_vars329, SP, cmd):
    v = run_vars329(cmd.format(SP=SP), P_vars329)
    assert v is not None and v.rel == "png.py"
@pytest.mark.parametrize("mode", ["active", "human"])
def test_scratchpad_writes_pass(P_vars329, SP, mode):
    assert run_vars329(f"cd {SP}; cat > png.py <<'EOF'\nx\nEOF", P_vars329, mode) is None
    assert run_vars329(f"S={SP}; cat > $S/probe.py <<'EOF'\nx\nEOF", P_vars329, mode) is None
    assert run_vars329(f"cd {SP} && python3 - <<'PY'\nopen('png.py','w').write('x')\nPY", P_vars329, mode) is None
    v = run_vars329(f"cd {SP}/missing; cat > png.py", P_vars329, mode)
    assert v is not None and v.rel == "png.py"
# --- #352: an array assignment NAME=(words) assigns, it runs no command
@pytest.mark.parametrize("cmd", [
    "files=(tests/scripts/test_guard*.py tests/scripts/test_x.py)\nsl run_tests --fast $files",
    "SL=/x/sl; files=(tests/scripts/test_guard*.py tests/scripts/test_x.py); $SL run_tests --fast $files",
    "files=(rm src/x.py)",
    "a=1 files+=(rm src/x.py)",
    "local -a files=(src/*.py src/x.py)",
    "declare -a files=(tee src/x.py)",
    "export A=(rm src/x.py)",
    "files=(\n  rm src/x.py\n)",
    "if true; then files=(src/*.py src/x.py); fi",
    "for f in a b; do files=(src/*.py src/$f.py); done",
])
@pytest.mark.parametrize("mode", ["active", "human"])
def test_array_assignment_runs_no_command(P_vars329, cmd, mode):
    assert run_vars329(cmd, P_vars329, mode) is None
@pytest.mark.parametrize("cmd", ["x=(a $(rm src/x.py) b)", "x=(a `touch src/x.py`)", "x=(a)>src/x.py"])
def test_array_substitution_and_redirect_still_judged(P_vars329, cmd):
    v = run_vars329(cmd, P_vars329)
    assert v is not None and v.rel == "src/x.py" and v.kind == "code"
@pytest.mark.parametrize("cmd", [
    "x=; (rm src/x.py)",
    "x= ;(rm src/x.py)",
    "x=\n(rm src/x.py)",
    "x=(a); x=; (rm src/x.py)",
    "x=(a; rm src/x.py)",
])
def test_subshell_after_empty_assignment_still_judged(P_vars329, cmd):
    v = run_vars329(cmd, P_vars329)
    assert v is not None and v.rel == "src/x.py" and v.kind == "code"
@pytest.mark.parametrize("cmd", ["x=(src/x.py); rm $x", "x=(.superlite/a); x+=(b); echo hi > $x"])
def test_array_value_is_unknown(P_vars329, cmd):
    v = run_vars329(cmd, P_vars329)
    assert v == UNK and v.word == "$x"


# --- judge_housekeeping
# tests/scripts/test_judge_housekeeping.py
BLOCK_LINE = ("- New code belongs to an implementer task. You may write only docs/plans/**, docs/*/plans/**, SPEC*.md, "
              "docs/**/*.md, docs/** images (png, jpg, jpeg, gif, svg, webp), any docs.md and .superlite/**, rm a "
              "file or folder git does not track and no task Owns, and write or rm a git-ignored path no task Owns.")
def git_judghous(P_judghous, *a):
    subprocess.run(["git", "-C", str(P_judghous), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True,
                   capture_output=True)
@pytest.fixture
def P_judghous(tmp_path):
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / "docs" / "x").mkdir(parents=True)
    (p / ".superlite").mkdir()
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / "docs" / "plans").mkdir()
    plan = p / "docs" / "plans" / "plan.md"
    plan.write_text("# Plan\n\n### T1 a\n**Owns:** src/a.py, src/new.py\n\n### T2 b\n**Owns:** lib/b.py\n")
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / ".gitignore").write_text("build/\n")
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    git_judghous(p, "add", "-A")
    git_judghous(p, "commit", "-q", "-m", "init")
    (p / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan), "stable": []}))
    return p
def j_judghous(P_judghous, cmd, mode="active", cwd=None):
    return judge.judge(cmd, cwd=str(cwd or P_judghous), project=str(P_judghous), mode=mode, sds=(str(P_judghous / ".superlite"),))
def test_doc_images_pass(P_judghous):
    for cmd in ("cp /tmp/a.png docs/x/a.png", "rm docs/x/a.png", "mv docs/a.svg docs/b/a.webp", "cp a.jpg docs/"):
        assert j_judghous(P_judghous, cmd) is None, cmd
def test_images_outside_docs_and_human_mode_block(P_judghous):
    assert j_judghous(P_judghous, "cp /tmp/a.png src/a.png").kind == "code"
    assert j_judghous(P_judghous, "cp /tmp/a.png docs/x/a.png", mode="human").kind == "human"
    assert j_judghous(P_judghous, "cp /tmp/a.png docs/../src/a.png").kind == "code"
def test_rm_untracked_unowned_file_passes(P_judghous):
    (P_judghous / "src" / "a.py-E").write_text("x")
    assert j_judghous(P_judghous, "rm src/a.py-E") is None
    assert j_judghous(P_judghous, "rm -f src/a.py-E") is None
    assert j_judghous(P_judghous, "unlink src/a.py-E") is None
def test_rm_ignored_file_passes(P_judghous):
    (P_judghous / "build").mkdir()
    (P_judghous / "build" / "out.bin").write_text("x")
    assert j_judghous(P_judghous, "rm build/out.bin") is None
def test_rm_blocks_on_any_doubt(P_judghous):
    s = P_judghous / "src"
    (s / "a.py-E").write_text("x")
    (s / "new.py").write_text("x")
    (s / "tmpdir").mkdir()
    (s / "tmpdir" / "f").write_text("x")
    os.symlink(s / "a.py", s / "link-E")
    for cmd in ("rm src/a.py", "rm src/new.py", "rm src/a.py-E src/a.py", "rm src/*.py-E",
                "rm src/link-E"):
        assert j_judghous(P_judghous, cmd).kind == "code", cmd
    assert j_judghous(P_judghous, "rm -r src/tmpdir") is None  # #421: a folder of untracked, unowned files
    assert j_judghous(P_judghous, "rm src/a.py-E", mode="human").kind == "human"
    st = P_judghous / ".superlite" / "stable.json"
    st.write_text(json.dumps({"plan": "/nope.md"}))
    assert j_judghous(P_judghous, "rm src/a.py-E").kind == "code"
    st.unlink()
    assert j_judghous(P_judghous, "rm src/a.py-E").kind == "code"
def run_main_judghous(P_judghous, monkeypatch, capsys, command, cwd):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)})))
    rc = judge.main(["--mode", "active", "--project", str(P_judghous), "--sd", str(P_judghous / ".superlite")])
    rows = [json.loads(x) for x in (P_judghous / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    return rc, rows, capsys.readouterr().err
def test_block_row_has_rule_and_cwd(P_judghous, monkeypatch, capsys):
    rc, rows, err = run_main_judghous(P_judghous, monkeypatch, capsys, "rm a.py", P_judghous / "src")
    assert rc == 2
    assert rows[-1]["rule"] == "code" and rows[-1]["cwd"] == str(P_judghous / "src") and rows[-1]["target"] == "src/a.py"
    assert BLOCK_LINE in err.splitlines()
def test_command_target_keeps_400_chars(P_judghous, monkeypatch, capsys):
    rc, rows, _ = run_main_judghous(P_judghous, monkeypatch, capsys, "echo " + "a" * 450 + " && rm $(cat list)", P_judghous)
    assert rc == 2
    t = rows[-1]["target"]
    assert len(t) == 400 and t.startswith("unresolved ") and " in: echo aaa" in t
def test_guard_error_row_unchanged(P_judghous):
    judge._incident(str(P_judghous / ".superlite"), "guard-error", "Bash", "x" * 300)
    row = json.loads((P_judghous / ".superlite" / "incidents.jsonl").read_text().splitlines()[-1])
    assert "rule" not in row and "cwd" not in row and len(row["target"]) == 120
def test_rm_skip_needs_one_known_folder_and_literal_target(P_judghous):
    (P_judghous / "src" / "stray-E").write_text("x")
    (P_judghous / "stray-E").write_text("x")
    for cmd in ("cd $X && rm stray-E", "cd nope || true; rm stray-E", "cd src; cd $X; rm stray-E",
                "rm $X/stray-E", "rm src/$X", "rm src/`echo a.py`", "(cd src || cd ..) && rm a.py"):
        v = j_judghous(P_judghous, cmd)
        assert v is not None and v.kind == "code", cmd
    assert j_judghous(P_judghous, "cd src && rm stray-E") is None


# --- guard_incident_command_1378
# tests/scripts/test_guard_incident_command_1378.py
def test_named_target_row_holds_the_refused_command(P_judghous, monkeypatch, capsys):
    rc, rows, _ = run_main_judghous(P_judghous, monkeypatch, capsys, "echo hi && printf x > src/a.py", P_judghous)
    assert rc == 2
    assert rows[-1]["target"] == "src/a.py" and rows[-1]["rule"] == "code"
    assert rows[-1]["command"] == "printf x > src/a.py"
def test_command_is_one_line(P_judghous, monkeypatch, capsys):
    rc, rows, _ = run_main_judghous(P_judghous, monkeypatch, capsys, "rm 'src/a\tb.py'", P_judghous)
    assert rc == 2 and "\t" not in rows[-1]["command"] and rows[-1]["command"].startswith("rm ")
def test_long_command_is_cut_not_dropped(P_judghous, monkeypatch, capsys):
    rc, rows, _ = run_main_judghous(P_judghous, monkeypatch, capsys, "rm src/a.py " + "b" * 600, P_judghous)
    assert rc == 2
    assert rows[-1]["command"].startswith("rm src/a.py bbb") and len(rows[-1]["command"]) == 400
def test_protected_row_holds_the_command(P_judghous, monkeypatch, capsys):
    rc, rows, _ = run_main_judghous(P_judghous, monkeypatch, capsys, "rm .superlite/orchestrator.json", P_judghous)
    assert rc == 2 and rows[-1]["rule"] == "protected" and rows[-1]["command"] == "rm .superlite/orchestrator.json"
def test_other_rows_have_no_command_field(P_judghous, monkeypatch, capsys):
    rc, rows, _ = run_main_judghous(P_judghous, monkeypatch, capsys, 'rm "$X"', P_judghous)
    assert rc == 2 and rows[-1]["target"].startswith("unresolved $X in: ") and "command" not in rows[-1]
    judge._incident(str(P_judghous / ".superlite"), "guard-error", "Bash", "x")
    row = json.loads((P_judghous / ".superlite" / "incidents.jsonl").read_text().splitlines()[-1])
    assert "command" not in row


# --- judge_state_dirs
# tests/scripts/test_judge_state_dirs.py
@pytest.fixture
def d(tmp_path):
    proj, sd, parent = tmp_path / "proj", tmp_path / "home" / "sessions" / "s1", tmp_path / "main" / ".superlite"
    for p in (proj / ".superlite", sd, parent):
        p.mkdir(parents=True)
    return proj, sd, parent
@pytest.mark.parametrize("mode", ["idle", "active", "human"])
def test_state_folder_files_are_protected_by_absolute_path(d, mode):
    proj, sd, _ = d
    for name in ("orchestrator.json", "human-replies.jsonl", "backlog.json"):
        assert judge.judge(f"printf x > {sd / name}", str(proj), str(proj), mode, sds=(str(sd),)).kind == "protected", name
        assert judge.judge(f"printf x > {sd / name}", str(proj), str(proj), mode) is None, name
    assert judge.judge(f"printf x > {sd / 'progress.md'}", str(proj), str(proj), mode, sds=(str(sd),)) is None
def test_symlinked_folder_and_backlog_name(d, tmp_path):
    proj, sd, _ = d
    (tmp_path / "alias").symlink_to(sd)
    assert judge.judge(f"printf x > {tmp_path / 'alias' / 'orchestrator.json'}", str(proj), str(proj), "idle", sds=(str(sd),)).kind == "protected"
    assert judge.judge("printf x > .superlite/backlog.json", str(proj), str(proj), "idle").kind == "protected"
    assert judge.judge("printf x > .superlite/backlog/B1.md", str(proj), str(proj), "active") is None
def test_cli_takes_the_parent_folder_from_the_environment(d, monkeypatch, capsys):
    proj, sd, parent = d
    def run(target):
        cmd = {"tool_name": "Bash", "tool_input": {"command": f"printf x > {target}"}, "cwd": str(proj)}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(cmd)))
        return judge.main(["--mode", "idle", "--project", str(proj), "--sd", str(sd)]), capsys.readouterr().err
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    assert run(sd / "orchestrator.json")[0] == 2 and run(parent / "backlog.json")[0] == 0
    monkeypatch.setenv("SUPERLITE_FLEET_PARENT_DIR", str(parent))
    rc, err = run(parent / "backlog.json")
    assert rc == 2 and "sl backlog" in err and run(parent / "backlog" / "B1.md")[0] == 0


# --- the tables ---------------------------------------------------------------------------------------------------
def _id(row):
    return f"{row[0]}:{' '.join(str(row[-2] if len(row) == 5 else row[1]).split())[:60]}"


@pytest.mark.parametrize("world,sd,pre,cmd,want", CASES, ids=[_id(r) for r in CASES])
def test_judge(tmp_path, world, sd, pre, cmd, want):
    P = build(tmp_path, world)
    put(P, pre)
    for d in ("a/b", "x"):
        (tmp_path / "t" / d).mkdir(parents=True, exist_ok=True)
    opt = sd if isinstance(sd, dict) else {"sd": sd}
    if isinstance(want, dict):
        want = {k: fill(w, P) for k, w in want.items()}
    check(jd(P, cmd, T=str(tmp_path / "t"), **opt), want)


@pytest.mark.parametrize("world,cmd,rc,lines", MAIN, ids=[_id(r) for r in MAIN])
def test_main(tmp_path, monkeypatch, capsys, world, cmd, rc, lines):
    P = build(tmp_path, "p" if world == "out" else world)
    got, err = main(P, cmd, monkeypatch, capsys, **({"sd": str(tmp_path / "sd"), "budget": False} if world == "out" else {}))
    assert got == rc, err
    has(err, lines)


# --- from test_guard_while_cd_1776.py -------------------------------------------------------------------------
# #1776: a rolled loop after a `cd` is replayed from its own header, not the whole text from the project root. The helpers are those of the #1551 tests.
@pytest.fixture
def P_wcd1776(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/fleet", "docs"):
        (p / d).mkdir(parents=True)
    return str(p)


@pytest.fixture
def steps_wcd1776(monkeypatch):
    count = [0]
    orig = judge._tick

    def tick(ctx):
        count[0] += 1
        orig(ctx)

    monkeypatch.setattr(judge, "_tick", tick)
    return count


def _main_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_SECONDS", raising=False)
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_wcd1776}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_wcd1776, "--sd", str(sd)])
    return code, capsys.readouterr().err


def _no_guard_error_wcd1776(tmp_path):  # main exits 0 after an internal error too; a pass must not come from one
    log = tmp_path / "sd" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


def _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, cmd):
    code, err = _main_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, cmd)
    assert code == 0, err
    _no_guard_error_wcd1776(tmp_path)


def _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, cmd, target=None):
    code, err = _main_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2, err
    if target is not None:
        assert f"Blocked target: {target}" in err, err



def test_issue_while_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do printf x > a.md; break; done")


def test_until_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; until false; do printf x > a.md; break; done")


def test_and_chain_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite && while true; do printf x > a.md; break; done")


def test_newline_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite\nwhile true; do printf x > a.md; break; done")


def test_rolled_for_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; for f in $(cat list); do printf x > a.md; done")


def test_nested_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do for f in a b; do printf x > $f.md; done; break; done")


def test_body_cd_inside_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite/fleet; while true; do printf x > a.md; cd ../fleet; break; done")


def test_write_after_while_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do echo hi; break; done; printf x > c.md")


def test_while_read_passes(P_wcd1776, tmp_path, monkeypatch, capsys):
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while read l; do printf x > a.md; done < in.txt")


def test_no_cd_root_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "while true; do printf x > a.md; break; done", "a.md")


def test_src_while_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd src; while true; do printf x > a.py; break; done", "src/a.py")


def test_cd_up_after_loop_then_write_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do cd ..; break; done; printf x > a.md", "a.md")


def test_nested_inner_cd_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do while true; do cd ../src; break; done; printf x > a.py; break; done", "src/a.py")


def test_until_body_cd_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; until false; do printf x > a.py; cd ../src; done", "src/a.py")


def test_rolled_for_body_cd_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; for f in $(cat list); do printf x > a.py; cd ../src; done", "src/a.py")


def test_piped_loop_cd_up_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite/fleet; seq 2 | while read l; do printf x > a.md; cd ..; done")


def test_function_with_loop_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "f() { while true; do printf x > a.md; break; done; }; cd .superlite; f; cd ..; f", "a.md")


def test_no_fixed_point_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):
    Path(P_wcd1776, ".superlite", *["n"] * 14).mkdir(parents=True)
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do cd n; printf x > a.md; done")


def test_steps_drop(P_wcd1776, tmp_path, monkeypatch, capsys, steps_wcd1776):
    code, err = _main_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, 'cd .superlite; while true; do echo "$(grep x a.md)"; break; done')
    assert code == 0, err
    _no_guard_error_wcd1776(tmp_path)
    assert steps_wcd1776[0] < BEFORE_STEPS, steps_wcd1776[0]


BEFORE_STEPS = 78  # measured before #1776: the whole text was walked again from the folders the loop left


def test_nested_timed_loop_second_round_blocks(P_wcd1776, tmp_path, monkeypatch, capsys):  # F-T1-1: `time while` opens a block like `while`, so the outer loop keeps its own replay
    _blocks(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; while true; do time while false; do true; done; printf x > a.md; cd ..; done", "a.md")


def test_nested_rolled_loops_stay_in_budget(P_wcd1776, tmp_path, monkeypatch, capsys, steps_wcd1776):  # F-T1-2: a loop whose first pass leaves the folders and variables as they were is not walked again
    n = 12
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, "cd .superlite; " + "while false; do " * n + "true; " + "done; " * n)
    assert steps_wcd1776[0] < 200, steps_wcd1776[0]


def test_chain_skip_start_folder_is_not_replayed(P_wcd1776, tmp_path, monkeypatch, capsys):  # a chain that skips the loop leaves the shell in the project and runs nothing; the replay starts from the folders the body left
    _passes_wcd1776(P_wcd1776, tmp_path, monkeypatch, capsys, f"cd {P_wcd1776}/../o/p && git init -q && while true; do printf x > t1.py; break; done")


# --- from test_guard_module_resolve_1777.py -------------------------------------------------------------------
# #1777: node, bun, ruby and perl judge the module they load, resolved to a file as the interpreter resolves it.
S_modres1777 = ".superlite/scratch"
OK_modres1777 = S_modres1777 + "/ok.js"
JS = "require('fs').writeFileSync('src/a.py', 'y');\n"
RB = "File.write('src/a.py', 'y')\n"
PL = "open(my $f, '>', 'src/a.py'); print $f 'y'; 1;\n"


@pytest.fixture
def P_modres1777(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", S_modres1777, S_modres1777 + "/d", S_modres1777 + "/m", S_modres1777 + "/j", S_modres1777 + "/k", S_modres1777 + "/Foo"):
        (p / d).mkdir(parents=True, exist_ok=True)
    files = {
        "x.js": JS, "up.js": JS.replace("src/", "../../src/"), "k.js": JS, "d/index.js": JS, "m/w.js": JS,
        "j/index.js": JS, "x.rb": RB, "up.rb": RB.replace("src/", "../../src/"), "x.pm": PL,
        "up.pm": PL.replace("src/", "../../src/"), "Foo/Bar.pm": PL,
        "ok.js": "console.log(1);\n", "j.js": "console.log(1);\n", "m/index.js": "console.log(1);\n",
        "k/index.js": "console.log(1);\n", "ok.rb": "puts 1\n", "m/package.json": '{"main": "w"}', "cfg.json": "{}",
    }
    for name, text in files.items():
        (p / S_modres1777 / name).write_text(text)
    return str(p)


@pytest.fixture(autouse=True)
def _env_modres1777(request, monkeypatch):  # only this section's tests
    if "P_modres1777" not in request.fixturenames:
        return
    for name in ("SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_GUARD_NONCE", "SUPERLITE_GUARD_SECONDS", "NODE_OPTIONS"):
        monkeypatch.delenv(name, raising=False)


def _main_modres1777(P_modres1777, monkeypatch, capsys, cmd):
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_modres1777}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_modres1777, "--sd", P_modres1777 + "/.superlite"])
    return code, capsys.readouterr().err


def _no_guard_error_modres1777(P_modres1777):  # main exits 0 after an internal error too; a pass must not come from one
    log = Path(P_modres1777) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


def _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd):
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, cmd)
    assert code == 2, (cmd, err)
    assert "Blocked target: src/a.py" in err, (cmd, err)


def _passes_modres1777(P_modres1777, monkeypatch, capsys, cmd):
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, cmd)
    assert code == 0, (cmd, err)
    _no_guard_error_modres1777(P_modres1777)


def test_require_without_extension(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"node -r ./{S_modres1777}/x {OK_modres1777}")


def test_script_without_extension(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/x")


def test_folder_index(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/d")


def test_package_main(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"node -r ./{S_modres1777}/m {OK_modres1777}")


def test_file_before_folder(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/k")
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/j")


def test_cd_then_bare_script(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"cd {S_modres1777} && node up")


@pytest.mark.parametrize("cmd", [
    f"NODE_OPTIONS='--require ./{S_modres1777}/x.js' node {OK_modres1777}",
    f"NODE_OPTIONS='--import ./{S_modres1777}/x.js' node {OK_modres1777}",
    f"NODE_OPTIONS='-r ./{S_modres1777}/x' node {OK_modres1777}",
    f"export NODE_OPTIONS='-r ./{S_modres1777}/x.js'; node {OK_modres1777}",
    f"env NODE_OPTIONS='--require=./{S_modres1777}/x.js' node {OK_modres1777}",
    f'NODE_OPTIONS="$NODE_OPTIONS --require ./{S_modres1777}/x.js" node {OK_modres1777}',
    f"NODE_OPTIONS='-r ./{S_modres1777}/x.js' node -e 1",
    f'export NODE_OPTIONS="$NODE_OPTIONS --require ./{S_modres1777}/x.js"; node {OK_modres1777}',
])
def test_node_options_judged(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


def test_node_options_unknown_blocks(P_modres1777, monkeypatch, capsys):
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, f'NODE_OPTIONS="$X" node {OK_modres1777}')
    assert code == 2, err


@pytest.mark.parametrize("cmd", ['NODE_OPTIONS="$X" npm test', 'export NODE_OPTIONS="$X"; npx tsc'])
def test_node_options_unknown_blocks_through_npm(P_modres1777, monkeypatch, capsys, cmd):  # npm's child node reads the unreadable value
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, cmd)
    assert code == 2, (cmd, err)


def test_unset_node_options_passes(P_modres1777, monkeypatch, capsys):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"unset NODE_OPTIONS; node {OK_modres1777}")


def test_bun_attached_require(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"bun -r./{S_modres1777}/x.js {OK_modres1777}")


@pytest.mark.parametrize("cmd", [
    f"ruby -r ./{S_modres1777}/x {S_modres1777}/ok.rb",
    f"ruby -r./{S_modres1777}/x.rb -e 1",
    f"ruby -I {S_modres1777} -rx -e 1",
    f"ruby -I{S_modres1777} -r x -e 1",
])
def test_ruby_require_judged(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"perl -I{S_modres1777} -Mx -e 1",
    f"perl -I {S_modres1777} -MFoo::Bar -e 1",
    f"perl -I{S_modres1777} -mx -e 1",
    f"perl -I{S_modres1777} -M-x -e 1",
    f"perl -I{S_modres1777} -Mx=a,b -e 1",
    f"perl -I{S_modres1777} '-Mx qw(a)' -e 1",
    f"cd {S_modres1777} && perl -I. -Mup -e 1",
    f"perl -we 1 -I{S_modres1777} -Mx",
])
def test_perl_module_judged(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"node {S_modres1777}/ok",
    f"node {S_modres1777}/nothing",
    f"node -r ./{S_modres1777}/nothing {OK_modres1777}",
    f"node {S_modres1777}/cfg",
    "node --version",
    f"NODE_OPTIONS='-r ./{S_modres1777}/x.js' node --version",
    f"NODE_OPTIONS='--max-old-space-size=4096' node {OK_modres1777}",
    f"node {OK_modres1777} -r./{S_modres1777}/x.js",
    f"node -r./{S_modres1777}/x.js {OK_modres1777}",
    f"bun -r ts-node/register {OK_modres1777}",
    "ruby -r json -e 1",
    f"ruby {S_modres1777}/ok.rb -r ./{S_modres1777}/x",
    "perl -Mstrict -e 1",
])
def test_harmless_and_missing_pass(P_modres1777, monkeypatch, capsys, cmd):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, cmd)


def test_bare_ruby_name_not_in_shell_folder(P_modres1777, monkeypatch, capsys):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"cd {S_modres1777} && ruby -rup -e 1")


def test_bare_perl_name_not_in_shell_folder(P_modres1777, monkeypatch, capsys):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"cd {S_modres1777} && perl -Mup -e 1")


def test_written_module_resolved(P_modres1777, monkeypatch, capsys):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"cat > {S_modres1777}/n.js <<'EOF'\nrequire('fs').writeFileSync('src/a.py','y');\nEOF\nnode {S_modres1777}/n")


def test_bun_command_word_is_no_script(P_modres1777, monkeypatch, capsys):
    Path(P_modres1777, S_modres1777, "test.js").write_text(JS.replace("src/", "../../src/"))
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"cd {S_modres1777} && bun test")


@pytest.mark.parametrize("cmd", [f"bun run ./{S_modres1777}/x.js", f"bun run ./{S_modres1777}/x", f"bun run --silent {S_modres1777}/x.js"])
def test_bun_run_script_judged(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f'export NODE_OPTIONS="${{NODE_OPTIONS:-}} --max-old-space-size=4096"; node {OK_modres1777}',
    f'NODE_OPTIONS="${{NODE_OPTIONS-}} --max-old-space-size=4096" node {OK_modres1777}',
    f'NODE_OPTIONS="${{NODE_OPTIONS:+$NODE_OPTIONS }}--max-old-space-size=4096" node {OK_modres1777}',
    f'export NODE_OPTIONS=--no-warnings; NODE_OPTIONS="${{NODE_OPTIONS:-}}" node {OK_modres1777}',
])
def test_node_options_self_default_passes(P_modres1777, monkeypatch, capsys, cmd):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f'NODE_OPTIONS="${{NODE_OPTIONS:-}} --require ./{S_modres1777}/x.js" node {OK_modres1777}',
    f'export NODE_OPTIONS="${{NODE_OPTIONS:--r ./{S_modres1777}/x.js}}"; node {OK_modres1777}',
    f'NODE_OPTIONS="${{NODE_OPTIONS:+$NODE_OPTIONS }}-r ./{S_modres1777}/x.js" node {OK_modres1777}',
])
def test_node_options_self_default_judged(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("write", ["echo '{\"main\":\"../x\"}' >", "printf '{\"main\":\"%s\"}' ../x >"])
def test_unread_package_json_blocks(P_modres1777, monkeypatch, capsys, write):
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, f"mkdir -p {S_modres1777}/p && {write} {S_modres1777}/p/package.json && node {S_modres1777}/p")
    assert code == 2, err
    assert "Unresolved word:" in err, err


def test_oversized_package_json_is_unknown(P_modres1777, monkeypatch, capsys):  # a manifest past the read limit has a `main` the guard cannot read
    big = Path(P_modres1777, S_modres1777, "big")
    big.mkdir()
    (big / "index.js").write_text("console.log(1);\n")
    (big / "w.js").write_text(JS)
    (big / "package.json").write_text('{"pad": "' + "x" * (1 << 20) + '", "main": "w"}')
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/big")
    assert code == 2, err
    assert "Unresolved word:" in err, err


def test_small_package_json_without_main_uses_index(P_modres1777, monkeypatch, capsys):
    Path(P_modres1777, S_modres1777, "j", "package.json").write_text('{"name": "j"}')
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/j")


def test_main_operand_trailing_slash_tries_file(P_modres1777, monkeypatch, capsys):  # node resolves the main script path first: `pkg/` is `pkg`, so pkg.js runs
    Path(P_modres1777, S_modres1777, "pkg").mkdir()
    Path(P_modres1777, S_modres1777, "pkg", "index.js").write_text("console.log(1);\n")
    Path(P_modres1777, S_modres1777, "pkg.js").write_text(JS)
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"node {S_modres1777}/pkg/")
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"nodejs {S_modres1777}/pkg/.")
    _passes_modres1777(P_modres1777, monkeypatch, capsys, f"node -r ./{S_modres1777}/pkg/ {OK_modres1777}")  # a preload keeps the folder-only reading of a trailing slash


def test_node_options_multi_in_hook_env(P_modres1777, monkeypatch, capsys):
    monkeypatch.setenv("NODE_OPTIONS", "--no-warnings")
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, f"true && export NODE_OPTIONS='-r ./{S_modres1777}/x.js'; node {OK_modres1777}")


def test_node_options_conditional_unknown_export(P_modres1777, monkeypatch, capsys):
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, 'if true; then export NODE_OPTIONS="$OTHER"; fi; node -e 0')
    assert code == 2, err
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, 'true && NODE_OPTIONS="$OTHER"; node -e 0')
    assert code == 2, err


@pytest.mark.parametrize("cmd", [
    f"ruby -wr./{S_modres1777}/x -e 1",
    f"ruby -I{S_modres1777} -wrx -e 1",
    f"ruby -wI {S_modres1777} -rx -e 1",
    f"ruby -w -I{S_modres1777} -wrx.rb -e 1",
    f"perl -I{S_modres1777} -wMx -e 1",
    f"perl -wI{S_modres1777} -Mx -e 1",
    f"perl -I{S_modres1777} -wmx -e 1",
])
def test_clustered_switch_module_judged(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", ["ruby -wr json -e 1", "perl -wMstrict -e 1", f"ruby -we 'puts 1' -rx", f"perl -we 1 {S_modres1777}/ok.rb"])
def test_clustered_switch_harmless_passes(P_modres1777, monkeypatch, capsys, cmd):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"NODE_OPTIONS='-r ./{S_modres1777}/x.js' npm test",
    f"export NODE_OPTIONS='-r ./{S_modres1777}/x.js'; npx tsc",
    f"NODE_OPTIONS='-r ./{S_modres1777}/x.js' bash -c 'node {OK_modres1777}'",
    f"env NODE_OPTIONS='--require=./{S_modres1777}/x.js' make",
    f"NODE_OPTIONS='-r ./{S_modres1777}/x.js'; echo done",
    f"export NODE_OPTIONS='-r ./{S_modres1777}/x.js'; NODE_OPTIONS= node {OK_modres1777}",
])
def test_node_options_judged_where_set(P_modres1777, monkeypatch, capsys, cmd):
    _blocks_modres1777(P_modres1777, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    "NODE_OPTIONS=--max-old-space-size=4096 npm test",
    f"export NODE_OPTIONS='-r ./{S_modres1777}/nothing'; npx tsc",
    "export NODE_OPTIONS=--no-warnings; npx tsc",
])
def test_node_options_harmless_where_set_passes(P_modres1777, monkeypatch, capsys, cmd):
    _passes_modres1777(P_modres1777, monkeypatch, capsys, cmd)


def test_arith_group_assign_node_options(P_modres1777, monkeypatch, capsys):  # `(((NODE_OPTIONS=1)) )` reaches _clobber with no words: it must not index them
    code, err = _main_modres1777(P_modres1777, monkeypatch, capsys, f"(((NODE_OPTIONS=1)) ); node {OK_modres1777}")
    assert code == 2, err
    _no_guard_error_modres1777(P_modres1777)


# --- from test_guard_subprocess_line_1811.py ------------------------------------------------------------------
# #1811: a script's own `run`/`call` is no subprocess call, and a subprocess block names the script line of the call.
W = "Unresolved word: ? (from python3: subprocess program is not a string literal)"
RUN = "python3 .superlite/scratch/repro.py d > .superlite/scratch/out 2>&1"


@pytest.fixture
def P_subl1811(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/m.py").write_text("import subprocess\n\n\ndef run(c):\n    subprocess.run(c)\n")
    return str(p)


def _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, cmd):
    for v in ("SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_GUARD_NONCE", "SUPERLITE_GUARD_SECONDS", "NODE_OPTIONS"):
        monkeypatch.delenv(v, raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P_subl1811}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = judge.main(["--mode", "active", "--project", P_subl1811, "--sd", str(sd)])
    log = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows
    return code, capsys.readouterr().err


def _script(P_subl1811, tmp_path, monkeypatch, capsys, code):
    Path(P_subl1811, ".superlite/scratch/repro.py").write_text(code)
    return _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, RUN)


def _passes_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, code):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, code)
    assert rc == 0, err


def _call_lines(err):
    return [x for x in err.splitlines() if x.startswith("Subprocess call:")]


def _blocks_subl1811(err, call, word=W):
    lines = err.splitlines()
    i = lines.index(f"Subprocess call: {call}")
    assert lines[i + 1] == word, err


def test_def_run_passes(P_subl1811, tmp_path, monkeypatch, capsys):
    _passes_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, "import sys\n\n\ndef run(d):\n    print(d)\n\n\nrun(sys.argv[1])\n")


def test_def_call_passes(P_subl1811, tmp_path, monkeypatch, capsys):
    _passes_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, "def call(a):\n    return a\n\n\nprint(call(1))\n")


def test_method_and_async_def_pass(P_subl1811, tmp_path, monkeypatch, capsys):
    _passes_subl1811(P_subl1811, tmp_path, monkeypatch, capsys,
            "class R:\n    def run(self, d):\n        return d\n\n\nasync def call(x):\n    return x\n\n\nprint(R().run(input()))\n")


@pytest.mark.parametrize("head", ["from m import run\n", "from invoke import run\n", "import os\nfrom m import run\n"])
def test_imported_run_blocks(P_subl1811, tmp_path, monkeypatch, capsys, head):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, head + "run(input())\n")
    assert rc == 2, err
    _blocks_subl1811(err, f".superlite/scratch/repro.py:{head.count(chr(10)) + 1}: run(input())")


def test_method_run_does_not_exempt_bare_run(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys,
                      "class R:\n    def run(self, d):\n        return d\n\n\nrun(input())\n")
    assert rc == 2, err
    _blocks_subl1811(err, ".superlite/scratch/repro.py:6: run(input())")


def test_def_with_dynamic_rebind_blocks(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys,
                      "import subprocess\n\n\ndef run(d):\n    print(d)\n\n\nglobals()['run'] = subprocess.run\nrun(input())\n")
    assert rc == 2, err


def test_wide_def_spacing_names_actual_call(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys,
                      "from subprocess import run\n\n\ndef" + " " * 20 + "run(d):\n    print(d)\n\n\nrun(input())\n")
    assert rc == 2, err
    _blocks_subl1811(err, ".superlite/scratch/repro.py:8: run(input())")


def test_subprocess_import_still_blocks(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, "from subprocess import run\nrun(input())\n")
    assert rc == 2, err
    _blocks_subl1811(err, ".superlite/scratch/repro.py:2: run(input())")


def test_def_and_subprocess_import_blocks(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys,
                      "from subprocess import run\n\n\ndef run(d):\n    print(d)\n\n\nrun(input())\n")
    assert rc == 2, err
    assert W in err.splitlines(), err


@pytest.mark.parametrize("head", ["from subprocess import *\n\n\ndef run(d):\n    print(d)\n\n\n",
                                  "def run(d):\n    print(d)\n\n\nrun = subprocess.getoutput\n"])
def test_other_binding_still_blocks(P_subl1811, tmp_path, monkeypatch, capsys, head):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, head + "run(input())\n")
    assert rc == 2, err


def test_unbound_run_blocks(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, "run(input())\n")
    assert rc == 2, err
    _blocks_subl1811(err, ".superlite/scratch/repro.py:1: run(input())")


def test_direct_call_line_named(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, "import subprocess\ncmd = input().split()\nsubprocess.run(cmd)\n")
    assert rc == 2, err
    _blocks_subl1811(err, ".superlite/scratch/repro.py:3: subprocess.run(cmd)")


def test_wrapper_inner_call_named(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys,
                      "import subprocess\n\n\ndef run(c):\n    return subprocess.run(c)\n\n\nrun(input().split())\n")
    assert rc == 2, err
    _blocks_subl1811(err, ".superlite/scratch/repro.py:5: return subprocess.run(c)")


def test_argument_cause_line_named(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, 'import subprocess\nsubprocess.run(["cp", "a", input()])\n')
    assert rc == 2, err
    _blocks_subl1811(err, '.superlite/scratch/repro.py:2: subprocess.run(["cp", "a", input()])',
            "Unresolved word: ? (from python3: subprocess argument 3 is not a string literal)")


def test_inline_code_line_named(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, "python3 -c 'import subprocess; subprocess.run(input())'")
    assert rc == 2, err
    _blocks_subl1811(err, "line 1: import subprocess; subprocess.run(input())")


def test_long_line_cut(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, 'import subprocess\nsubprocess.run(input() + "' + "x" * 90 + '")\n')
    assert rc == 2, err
    [line] = _call_lines(err)
    assert len(line.split("repro.py:2: ", 1)[1]) <= 80, line


def test_write_block_has_no_call_line(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, "printf x > src/a.py")
    assert rc == 2, err
    assert not _call_lines(err), err


ARGV = "subprocess.run(input(), cwd=sys.argv[1])"


def test_inline_code_line_keeps_argv_text(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, f"python3 -c 'import subprocess,sys; {ARGV}' echo")
    assert rc == 2, err
    _blocks_subl1811(err, f"line 1: import subprocess,sys; {ARGV}")


def test_script_file_line_keeps_argv_text(P_subl1811, tmp_path, monkeypatch, capsys):
    Path(P_subl1811, ".superlite/scratch/repro.py").write_text(f"import subprocess, sys\n{ARGV}\n")
    rc, err = _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, "python3 .superlite/scratch/repro.py echo")
    assert rc == 2, err
    _blocks_subl1811(err, f".superlite/scratch/repro.py:2: {ARGV}")


def test_heredoc_line_keeps_argv_text(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _main_subl1811(P_subl1811, tmp_path, monkeypatch, capsys, f"python3 - echo <<'EOF'\nimport subprocess, sys\n{ARGV}\nEOF")
    assert rc == 2, err
    _blocks_subl1811(err, f"line 2: {ARGV}")


OWN = "import subprocess, sys\n\n\ndef run(d):\n    print(d)\n\n\n"


def test_decorated_def_blocks(P_subl1811, tmp_path, monkeypatch, capsys):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys,
                      "import subprocess\n\n\ndef sp(f):\n    return subprocess.run\n\n\n@sp\ndef run(d):\n    print(d)\n\n\nrun(input())\n")
    assert rc == 2, err


@pytest.mark.parametrize("rebind", ["sys.modules[__name__].run = subprocess.run\n",
                                    "import __main__\n__main__.run = subprocess.run\n",
                                    "run.__globals__['run'] = subprocess.run\n"])
def test_def_with_module_object_rebind_blocks(P_subl1811, tmp_path, monkeypatch, capsys, rebind):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, OWN + rebind + "run(input())\n")
    assert rc == 2, err


@pytest.mark.parametrize("code", ["import subprocess\n\n\nclass run(subprocess.Popen):\n pass\n\n\nrun(input())\n",
                                  "import subprocess\n\n\ndef run(c, f=subprocess.run):\n    return f(c)\n\n\nrun(input())\n",
                                  "import subprocess\n\n\ndef run(d):\n    print(d)\n\n\nrun(input())\n"])
def test_own_name_with_subprocess_in_code_blocks(P_subl1811, tmp_path, monkeypatch, capsys, code):
    rc, err = _script(P_subl1811, tmp_path, monkeypatch, capsys, code)
    assert rc == 2, err
    assert _call_lines(err), err
