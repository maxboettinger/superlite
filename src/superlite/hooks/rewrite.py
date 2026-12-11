"""rewrite-test-runs (PreToolUse: Bash, Monitor): during an active run the coordinator's raw test runs become a background
`sl run_tests --full` (or `--fast <files>`); a subagent's or fleet worker's bare full suite, a hidden test wait, a raw Monitor
test run and a raw run of an isolate stack's test command are denied (exit 2).

Subagents and fleet workers: a run of exactly their plan task's `**Tests:** cmd=` (rule own-tests-cmd), or for a plan task
without cmd= one run of the "test" command with plain arguments (rule task-test-run), is rewritten to
`sl -C <root> run_tests --task Tn --background`. Commands holding run_tests, a heredoc or a \\u escape, and sessions without a
run marker pass unchanged. A test run outside the plan root, in a folder the hook cannot read, or naming a path outside it, is
left as written. Every rewrite and denial writes one incidents.jsonl row and one gate line.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Any

from superlite.hooks import state
from superlite.hooks.base import CNTRL, S, Ctx, append, env, first_line, hook_root, read

PH1, PH2 = "\x02", "\x03"
SP = S
_WS = re.compile(r"[ \t\n]+")
RE_TEST = re.compile(
    r"^" + SP + r"*([A-Za-z_][A-Za-z_0-9]*=[^ \t\n\r\f\v]*" + SP + r"+)*((uv|poetry|pipenv|pdm|hatch)" + SP + r"+run" + SP + r"+)?"
    r"(((python[0-9.]*|py)(" + SP + r"+-[0-9]+)?" + SP + r"+-m" + SP + r"+)?(pytest|py\.test|unittest)|((npm|pnpm|yarn|bun)" + SP
    + r"+(run" + SP + r"+)?test)|((npx|pnpm" + SP + r"+(exec|dlx)|bunx|yarn)" + SP + r"+(--no-install" + SP + r"+)?(vitest|jest))"
    r"|(vitest|jest)|(go|cargo|dotnet)" + SP + r"+test)(" + SP + r"|\Z)", re.S)
RE_SEG = re.compile(r"^([^&|;\n]*)(&&|\|\||;|\||\n|&)(.*)\Z", re.S)
RE_CO = re.compile(r"(^|" + SP + r")--(collect-only|co)(" + SP + r"|\Z)")
RE_REDIR_OP = re.compile(r"^[0-9]*(>>?|>\||<>?|<<<|" + PH1 + "|" + PH2 + r">?)\Z")
RE_REDIR_GLUED = re.compile(r"^[0-9]*(>|<|" + PH1 + "|" + PH2 + ")")
RE_FDDUP = re.compile(r"^[0-9]*" + PH1 + r"([0-9]+|-)\Z")
RE_VAL = re.compile(
    r"^(-[kpcoWnrm]|--(maxfail|deselect|ignore|ignore-glob|rootdir|confcutdir|basetemp|override-ini|config-file|import-mode|cov|"
    r"cov-report|cov-fail-under|cov-config|cov-context|junitxml|junit-xml|tb|capture|color|code-highlight|durations|durations-min|"
    r"log-level|log-cli-level|log-file|timeout|dist|numprocesses|maxprocesses|verbosity|lfnf|last-failed-no-failures|keyword|"
    r"pythonwarnings|junit-prefix|doctest-glob|doctest-report|pdbcls|log-format|log-date-format|log-cli-format|log-cli-date-format|"
    r"log-file-level|log-file-format|log-file-date-format|log-file-mode|html|alluredir|json-report-file|report-log))\Z")
OWN_LONG = {
    "--quiet", "--verbose", "--verbosity", "--no-header", "--no-summary", "--showlocals", "--full-trace", "--disable-warnings",
    "--disable-pytest-warnings", "--no-fold-skipped", "--fold-skipped", "--tb", "--capture", "--color", "--code-highlight",
    "--durations", "--durations-min", "--junitxml", "--junit-xml", "--junit-prefix", "--html", "--alluredir", "--json-report-file",
    "--report-log", "--lf", "--last-failed", "--ff", "--failed-first", "--nf", "--new-first", "--sw", "--stepwise", "--sw-skip",
    "--stepwise-skip", "--cache-clear", "--lfnf", "--last-failed-no-failures", "--numprocesses", "--maxprocesses", "--dist"}
PATH_EXT = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".rb", ".cs")
RE_MARKER = re.compile(r"(^|" + SP + r""")-m(""" + SP + r"""+("[^"]*"|'[^']*'|[^ \t\n\r\f\v"']+)|([^ \t\n\r\f\v"'-][^ \t\n\r\f\v"']*))""")
RE_ENV = "([A-Za-z_][A-Za-z_0-9]*=[^ \t\n\r\f\v]*" + SP + "+)*"
RE_UV = "((uv|poetry|pipenv|pdm|hatch)" + SP + "+run" + SP + "+)?"
RE_CORE = (r"(((python[0-9.]*|py)(" + SP + r"+-[0-9]+)?" + SP + r"+-m" + SP + r"+)?(pytest|py\.test|unittest)|((npx|pnpx|bunx|yarn|pnpm("
           + SP + r"+(exec|dlx))?|npm" + SP + r"+exec|bun" + SP + r"+x)" + SP + r"+(-[-A-Za-z]+" + SP + r"+)*)?(vitest|jest|mocha)|(npm|pnpm|yarn|bun)"
           + SP + r"+(run" + SP + r"+)?test|(go|cargo|dotnet)" + SP + r"+test|(bundle" + SP + r"+exec" + SP + r"+)?rspec|(mvn|mvnw|\./mvnw|gradle|"
           r"gradlew|\./gradlew)" + SP + r"+(-[^ \t\n\r\f\v]+" + SP + r"+)*(clean" + SP + r"+)?test)")
RE_KNOWN = re.compile("^" + SP + "*(!" + SP + "*)?" + RE_ENV + RE_UV + RE_CORE + "(" + SP + r"|\Z|[;&|)])")
RE_LOOP = re.compile(r"(^|[^A-Za-z0-9_.-])(until|while)" + SP)
RE_IN_LOOP = re.compile(r"(^|[;&|({]|(^|" + SP + ")(until|while|do|then|elif|if))" + SP + "*(!" + SP + "*)?" + RE_ENV + RE_UV + RE_CORE
                        + "(" + SP + r"|\Z|[;&|)])")
RE_NULL = re.compile(r"(^|[^0-9])(>>?|" + PH2 + ">?)" + SP + r"*(/dev/null|[Nn][Uu][Ll])([^A-Za-z0-9_./]|\Z)|(^|" + SP + ")1>>?" + SP
                     + r"*(/dev/null|[Nn][Uu][Ll])([^A-Za-z0-9_./]|\Z)")
RE_INNER = re.compile("(^|[ \t\n\r\f\v;&|(\"'])" + RE_ENV + RE_UV + RE_CORE + "(" + SP + r"|\Z|[;&|)'\"])")
RE_QUOTED = re.compile(r"""^([^"']*)("[^"]*"|'[^']*')(.*)\Z""", re.S)
RE_SQ = re.compile(r"^'([^']*)'(" + SP + r"|\Z)")
RE_DQ = re.compile(r'^"([^"$`\\]*)"(' + SP + r"|\Z)")
SPACE = " \t\n\r\f\v"
BAD_TC = re.compile(r"""[{}"'$`\\|;&<>]""")
HIDDEN_MSG = ("Blocked: never wait on tests through a loop, and never hide a test run's output (an until/while around a test runner, or "
              "a test run sent to /dev/null): a hung run then looks like a slow one, and the loop bypasses the test wrapper.\n"
              "Start the run with `sl run_tests --full --background` (focused: `sl run_tests --fast <file>`), then wait with "
              "`sl run_tests --wait`.\n")


def words(s: str) -> list[str]:
    """Bash word splitting on the default IFS."""
    return [w for w in _WS.split(s) if w]


def line_words(s: str) -> list[str]:
    """`read -r -a` on a here-string: the first line's words."""
    return words(s.split("\n", 1)[0])


def norm_path(p: str) -> str:
    p = p.replace("\\", "/")
    pre = ""
    if re.match(r"^[A-Za-z]:", p):
        pre, p = p[:2], p[2:]
    out: list[str] = []
    for x in p.split("\n", 1)[0].split("/"):
        if x in ("", "."):
            continue
        if x == "..":
            if out:
                out.pop()
        else:
            out.append(x)
    return pre + ("/" + "/".join(out) if out else "/")


def real_of(p: str) -> str | None:
    d, rest = p, ""
    while d and d != "/" and not os.path.isdir(d):
        if "/" not in d:
            return None
        rest = "/" + d.rsplit("/", 1)[1] + rest
        d = d.rsplit("/", 1)[0]
    d = d or "/"
    if not os.access(d, os.X_OK):
        return None
    return os.path.realpath(d).rstrip("/") + rest


def own_opt(w: str, v: str) -> bool:
    if re.match(r"^-[qvsl]+\Z", w):
        return True
    if w.startswith(("-r", "-n")) or w == "-pno:cacheprovider" or w.startswith("-ojunit_family="):
        return True
    if w == "-p":
        return v == "no:cacheprovider"
    if w == "-o":
        return v.startswith("junit_family=")
    return w.split("=", 1)[0] in OWN_LONG


def _pathlike(w: str) -> bool:
    return "/" in w or "\\" in w or w.endswith(PATH_EXT)


def _null(w: str) -> bool:
    return w == "/dev/null" or w.lower() == "nul" or w.endswith("/null")


def tidy(s: str) -> str:
    return CNTRL.sub(" ", s.replace(PH1, ">&").replace(PH2, "&>")).strip(SPACE)


def unph(s: str) -> str:
    return s.replace(PH1, ">&").replace(PH2, "&>")


def _odd(s: str) -> bool:
    return s.count('"') % 2 == 1 or s.count("'") % 2 == 1


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "").replace("\t", "\\t")


def noexec_check(seg: str) -> bool:
    """A shell's no-execute syntax check (`bash -n F`, `zsh -o noexec F`): runs as written (#1699)."""
    w = line_words(seg)
    if not w or w[0].rsplit("/", 1)[-1] not in ("sh", "bash", "zsh", "dash", "ksh"):
        return False
    f, i = False, 1
    while i < len(w):
        x = w[i]
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if x == "--":
            break
        if x.startswith("--"):
            pass
        elif x == "-o":
            f = True if nxt == "noexec" else f
            i += 1
        elif x == "+o":
            f = False if nxt == "noexec" else f
            i += 1
        elif x.startswith("-") and "c" in x:
            f = True if "n" in x else f
            break
        elif x.startswith("-") and "n" in x:
            f = True
        elif x.startswith("+") and "n" in x:
            f = False
        elif x.startswith(("-", "+")):
            pass
        else:
            break
        i += 1
    return f


def tok_words(t: str) -> str:
    """The words that name the configured test inside a wrapper's rest (see load_project_runner)."""
    if "'" in t or '"' in t:
        pre = re.split("['\"]", t, maxsplit=1)[0]
        pre = pre[:-1] if pre.endswith("\\") else pre
        kept, started = True, False
        for w in line_words(pre):
            if w.startswith("-"):
                started = True
            elif started:
                started = False
            else:
                kept = False
                break
        if kept:
            t = t[len(pre):]
    t = t.replace('\\"', "").replace('"', "").replace("'", "").replace("&&", ";")
    piece = ""
    for pc in t.split("\n", 1)[0].split(";"):
        if pc.strip(" \t\n"):
            piece = pc
    kept_s, started = "", False
    for w in line_words(piece):
        if not started:
            if w.startswith("-") or re.match(r"^[0-9]+\Z", w) or re.match(r"^[A-Za-z_][A-Za-z_0-9]*=", w) or w in ("bash", "sh", "zsh"):
                continue
            started, kept_s = True, w
            if "/" in w:
                break
            continue
        if w.startswith(("-", "|")) or any(c in w for c in "><{$*?[\\"):
            break
        kept_s += " " + w
    return kept_s


class Rewrite:
    def __init__(self, ctx: Ctx, tool: str, has_agent: bool, sd: str, proj: str) -> None:
        self.ctx, self.tool, self.has_agent, self.sd, self.proj = ctx, tool, has_agent, sd, proj
        self.root_n = norm_path(proj)
        self._root_real: str | None = None
        self._root_real_set = False
        self.here, self.here_in = "", False
        self.rawcwd = ctx.jstr("cwd", nl="\n", tab="\t")
        cv = CNTRL.sub("", self.rawcwd)
        self.cwdv = re.sub(r'["\\]', "", cv)[:300]
        self.pp: list[str] = []
        self.pw: list[bool] = []
        self.pk: list[bool] = []
        self.pi: list[str] = []
        self.tcj = ""
        self.cmd = ""

    def gate(self, decision: str, rule: str, tool: str, target: str) -> None:
        self.ctx.gate("rewrite-test-runs", decision, rule, tool, target)

    def incident(self, line: str) -> None:
        append(f"{self.sd}/incidents.jsonl", line + "\n")

    # --- the directory walk
    def root_real(self) -> str:
        if not self._root_real_set:
            self._root_real_set = True
            self._root_real = real_of(self.root_n) or ""
        return self._root_real or ""

    def under_root(self, p: str) -> bool:
        rn = self.root_n
        if rn == "/" or p == rn or p.startswith(rn + "/"):
            return True
        rr = self.root_real()
        if not rr:
            return False
        pr = real_of(p)
        return pr is not None and (pr == rr or pr.startswith(rr + "/"))

    def dir_start(self) -> None:
        c = self.rawcwd.replace("\\", "/")
        self.here, self.here_in = "", False
        if not c:
            self.here, self.here_in = self.root_n, True
            return
        if not (c.startswith("/") or re.match(r"^.:/", c)):
            c = f"{self.root_n}/{c}"
        self.here = norm_path(c)
        h = self.here
        if h == "/" or self.root_n.startswith(h + "/") or self.under_root(h):
            self.here_in = True
            return
        rr = self.root_real()
        rh = real_of(h) if rr else None
        if rr and rh is not None and (rh == "/" or rr.startswith(rh + "/")):
            self.here_in = True

    def dir_step(self, s: str) -> None:  # noqa: C901, PLR0911, PLR0912
        s = s.lstrip(SPACE + "(){!").rstrip(SPACE + ")}")
        w = re.split("[" + SPACE + "]", s, maxsplit=1)[0]
        if w == "popd":
            self.here, self.here_in = "", False
            return
        if w not in ("cd", "pushd"):
            return
        rest = s[len(w):]
        while True:
            rest = rest.lstrip(SPACE)
            w = re.split("[" + SPACE + "]", rest, maxsplit=1)[0]
            if w in ("-L", "-P", "-e", "-@", "--"):
                rest = rest[len(w):]
                continue
            break
        home = env("HOME").replace("\\", "/")
        m = RE_SQ.match(rest) or RE_DQ.match(rest)
        if m:
            op = m.group(1)
        else:
            op = re.split("[" + SPACE + "]", rest, maxsplit=1)[0]
            if any(c in op for c in "$`\\*?[{\"'") or op == "-" or (op.startswith("~") and len(op) > 1 and op[1] != "/"):
                self.here, self.here_in = "", False
                return
            if op in ("", "~"):
                if not home:
                    self.here, self.here_in = "", False
                    return
                op = home
            elif op.startswith("~/"):
                if not env("HOME"):
                    self.here, self.here_in = "", False
                    return
                op = f"{home}/{op[2:]}"
        op = op.replace("\\", "/")
        if op.startswith("/") or re.match(r"^.:/", op):
            self.here = norm_path(op)
        elif self.here:
            self.here = norm_path(f"{self.here}/{op}")
        else:
            self.here_in = False
            return
        self.here_in = self.under_root(self.here)

    def seg_out(self, seg: str) -> bool:
        if not self.here_in:
            return True
        if not RE_TEST.search(seg):
            return False
        for w in words(files_from_seg(seg)):
            w = w.replace("\\", "/")
            if w.startswith("~/"):
                if not env("HOME"):
                    continue
                w = env("HOME").replace("\\", "/") + "/" + w[2:]
            elif not (w.startswith("/") or re.match(r"^.:/", w) or w == ".." or w.startswith("../") or "/../" in w or w.endswith("/..")):
                continue
            if not (w.startswith("/") or re.match(r"^.:/", w)):
                w = f"{self.here}/{w}"
            if not self.under_root(norm_path(w)):
                return True
        return False

    # --- the project's own test command
    def test_cmd_file(self) -> str:
        f = f"{self.sd}/test-cmd.json"
        if os.path.isfile(f):
            return f
        if not self.proj:
            return ""
        g = first_line(f"{self.proj}/.git").removeprefix("gitdir: ")
        if "/.git/worktrees/" not in g:
            return ""
        g = g.replace("\\", "/")
        if not (g.startswith("/") or re.match(r"^.:/", g)):
            g = f"{self.proj}/{g}"
        main = g.rsplit("/.git/worktrees/", 1)[0]
        return f"{main}/.superlite/test-cmd.json" if os.path.isfile(f"{main}/.superlite/test-cmd.json") else ""

    def load_project_runner(self) -> None:
        f = self.test_cmd_file()
        if not f:
            return
        self.tcj = read(f)
        for key in ("test", "test_file"):
            m = re.search('"' + key + '"' + SP + "*:" + SP + r'*"((?:[^"\\]|\\.)*)"', self.tcj, re.S)
            if not m:
                continue
            p_words: list[str] = []
            for w in line_words(m.group(1)):
                if w.startswith("-") or any(c in w for c in "{=\"'$\\*?["):
                    break
                p_words.append(w)
            p, n = " ".join(p_words), len(p_words)
            if n >= 2 or (n == 1 and "/" in p):
                raw = m.group(1)
                rest = raw[len(p):] if raw.startswith(p) else raw
                wrap = p.rsplit(" ", 1)[-1] in ("remote", "exec", "run")
                known, tok = False, ""
                if wrap:
                    if RE_INNER.search(f" {rest} "):
                        known = True
                    else:
                        tok = tok_words(rest)
                        wrap = bool(tok)
                self.pp.append(p)
                self.pw.append(wrap)
                self.pk.append(known)
                self.pi.append(tok)

    def isolate_stack(self) -> bool:
        m = re.search('"isolate"' + SP + "*:" + SP + "*(true|false)", self.tcj)
        if m:
            return bool(m.group(1) == "true")
        return bool(re.search('"language"' + SP + "*:" + SP + '*"(swift|go|rust|csharp)"', self.tcj))

    def _hit(self, p: str, text: str, mode: str) -> bool:
        if mode == "seg":
            return (text.lstrip(SPACE) + " ").startswith(p + " ")
        return re.search(r"[ \t\n\r\f\v;&|(!]" + re.escape(p) + r"[ \t\n\r\f\v;&|)]", f" {text} ") is not None

    def project_hit(self, text: str, mode: str) -> bool:
        return any(self._hit(p, text, mode) for p in self.pp)

    def proj_hit(self, text: str, mode: str, full: str) -> bool:
        for i, p in enumerate(self.pp):
            if not self._hit(p, text, mode):
                continue
            if not self.pw[i]:
                return True
            rem = full.split(p, 1)[1] if p in full else full
            if self.pk[i]:
                if RE_INNER.search(f" {rem} "):
                    return True
                continue
            rem = " " + rem.replace('\\"', "").replace('"', "").replace("'", "") + " "
            tok = self.pi[i]
            while tok in rem:
                rem = rem.split(tok, 1)[1]
                if rem and (rem[0] in SPACE or CNTRL.match(rem[0]) or rem[0] in "'\";&|)><"):
                    return True
        return False

    def hidden_hit(self, seg: str) -> bool:
        rest, bare = seg, ""
        qs: list[str] = []
        while True:
            m = re.match(r"""^([^"']*)(["'])(.*)\Z""", rest, re.S)
            if not m:
                break
            bare += m.group(1) + " "
            q, rest = m.group(2), m.group(3)
            if q in rest:
                qt, rest = rest.split(q, 1)
            else:
                qt, rest = rest, ""
            qs.append(qt)
        bare += rest
        if RE_NULL.search(bare) and (RE_KNOWN.search(seg) or self.proj_hit(seg, "seg", seg)):
            return True
        for qt in qs:
            pc = qt.replace(";", "\n").replace("&&", "\n").replace("||", "\n").replace("|", "\n")
            if any(RE_NULL.search(m) and RE_KNOWN.search(m) for m in pc.split("\n")):
                return True
        return False

    def hidden_rest(self, rest: str, acc: str) -> None:
        while True:
            m = RE_SEG.match(rest)
            last = m is None
            if m:
                seg, sep, rest = m.group(1), m.group(2), m.group(3)
            else:
                seg, sep = rest, ""
            self.dir_step(seg)
            if acc:
                acc += seg
                if not last and _odd(acc):
                    acc += sep
                    continue
                seg, acc = acc, ""
            elif not last and _odd(seg):
                acc = seg + sep
                continue
            if not self.seg_out(seg) and RE_NULL.search(seg) and self.hidden_hit(seg):
                self.deny()
            if last:
                break

    # --- denials
    def deny(self) -> None:
        t = unph(re.sub(r'["\\\n\r\t]', " ", self.cmd[:400]))
        self.gate("deny", "hidden-test-wait", self.tool, t)
        self.incident('{"kind":"rule-block","agent":"coordinator","tool":"%s","target":"hidden test wait: %s","rule":"hidden-test-wait","cwd":"%s"}'
                      % (self.tool, t, self.cwdv))
        self.ctx.warn(HIDDEN_MSG, end="")
        self.ctx.exit(2)


def files_from_seg(seg: str) -> str:
    """Path-like words after the runner (empty: a bare run, the full suite); a redirect and its target are no test paths."""
    m = RE_TEST.search(seg)
    if not m:
        return ""
    out: list[str] = []
    skip = False
    for w in words(seg[m.end():] if seg.startswith(m.group(0)) else seg):
        if skip:
            skip = False
            continue
        if RE_REDIR_OP.match(w):
            skip = True
            continue
        if RE_REDIR_GLUED.match(w) or w.startswith("-") or _null(w):
            continue
        if _pathlike(w):
            out.append(w)
    return " ".join(out)


class Classified:
    def __init__(self) -> None:
        self.pass_all: list[str] = []
        self.drop_all: list[str] = []

    def seg(self, seg: str, is_py: bool) -> tuple[str, str]:  # noqa: C901, PLR0912
        """(test paths, pytest verdict options) of one segment; pass_all and drop_all collect every segment's words."""
        paths: list[str] = []
        spass: list[str] = []
        m = RE_TEST.search(seg)
        if not m:
            return "", ""
        ws = line_words(seg[m.end():])
        n, i = len(ws), 0
        cls = "<>" + PH1 + PH2
        while i < n:
            w = ws[i]
            if RE_REDIR_OP.match(w):
                if i + 1 < n:
                    i += 1
                    w = f"{w} {ws[i]}"
                self.drop_all.append(w)
                i += 1
                continue
            if RE_REDIR_GLUED.match(w):
                if not RE_FDDUP.match(w):
                    self.drop_all.append(w)
                i += 1
                continue
            if is_py and w.startswith("-") and w != "--":
                glue = ""
                if any(c in w for c in cls):
                    cut = min(w.index(c) for c in cls if c in w)
                    w, glue = w[:cut], w[cut:]
                item, v = w, ""
                if not glue and RE_VAL.match(w) and i + 1 < n:
                    v = ws[i + 1]
                    if v.startswith("-") or RE_REDIR_OP.match(v) or RE_REDIR_GLUED.match(v):
                        v = ""
                    else:
                        i += 1
                        item = f"{w} {v}"
                elif not glue and w.startswith("--") and len(w) > 2 and w[2] != "=" and "=" not in w and i + 1 < n and not own_opt(w, ""):
                    nx = ws[i + 1]
                    if not (nx.startswith("-") or any(c in nx for c in cls) or _pathlike(nx)):
                        i += 1
                        item = f"{w} {nx}"
                if own_opt(w, v):
                    self.drop_all.append(item)
                else:
                    spass.append(item)
                    self.pass_all.append(item)
                if glue and not RE_FDDUP.match(glue):
                    self.drop_all.append(glue)
                i += 1
                continue
            if w.startswith("-"):
                self.drop_all.append(w)
            elif _null(w):
                pass
            elif _pathlike(w):
                paths.append(w)
            else:
                self.drop_all.append(w)
            i += 1
        return " ".join(paths), " ".join(spass)


def current_task(sd: str, wid: str) -> str:
    if not re.match(r"^[A-Za-z0-9_.-]+\Z", wid) or not os.path.isfile(f"{sd}/pool.json"):
        return ""
    pool = read(f"{sd}/pool.json")
    m = re.search('"id"' + SP + "*:" + SP + '*"' + re.escape(wid) + '"', pool)
    if not m:
        return ""
    rest = pool[m.end():].split("}", 1)[0]
    c = re.search('"current"' + SP + "*:" + SP + r'*\[?' + SP + '*"([^",]*)', rest)
    if not c:
        return ""
    return str(c.group(1)) if re.match(r"^[A-Za-z0-9_.-]+\Z", c.group(1)) else ""


def task_tests_cmd(sd: str, proj: str, tid: str) -> tuple[str, str]:
    """(the `cmd=` of task TID's **Tests:** line, task_in_plan: "" no readable plan, "0" not in it, "1" found)."""
    if not re.match(r"^[A-Za-z0-9_.-]+\Z", tid):
        return "", ""
    pf = f"{sd}/plan.md"
    if os.path.isfile(f"{sd}/stable.json"):
        m = re.search('"plan"' + SP + "*:" + SP + r'*"([^"\\]+)"', read(f"{sd}/stable.json"))
        if m:
            pf = m.group(1).replace("\\", "/")
            if not (pf.startswith("/") or re.match(r"^.:/", pf)):
                pf = f"{proj}/{pf}"
    if not (os.path.isfile(pf) and os.access(pf, os.R_OK)):
        return "", ""
    re_h = re.compile("^###" + SP + "+" + re.escape(tid) + "([ \t\n\r\f\v:.]|\\Z)")
    re_t = re.compile(r"^\*\*Tests:\*\*.*" + SP + r"cmd=(.*)\Z", re.S)
    inside = False
    found = "0"
    for line in read(pf).split("\n"):
        line = line.replace("\r", "")
        if line.startswith("### "):
            if inside:
                return "", found
            if re_h.match(line):
                inside, found = True, "1"
            continue
        if inside:
            m = re_t.match(line)
            if m:
                c = str(m.group(1)).strip(SPACE)
                if c.startswith("`") and c.endswith("`") and len(c) >= 2:
                    c = c[1:-1]
                return c, found
    return "", found


def rewrite_test_runs(ctx: Ctx) -> None:  # noqa: C901, PLR0912, PLR0915
    fleet_worker = "" if env("SUPERLITE_FLEET_ROLE") == "lead" else env("SUPERLITE_FLEET_WORKER")
    has_agent = ctx.has('"agent_id"' + SP + "*:" + SP + '*"')
    t = ctx.search('"tool_name"' + SP + "*:" + SP + '*"(Bash|Monitor)"')
    if not t:
        ctx.exit(0)
    tool = t.group(1)
    st = state.resolve(ctx.raw)
    if st is None:
        ctx.exit(0)
    sd = st.sd
    ctx.sd = sd
    if not state.active(sd):
        ctx.exit(0)
    t3_wait = False
    if env("CLAUDE_CODE_ENTRYPOINT") == "t3-code" or env("SUPERLITE_HARNESS"):
        h = state.harness()
        if h == "t3-child":
            fleet_worker = state.harness_file().rsplit("/", 1)[-1] or "t3-child"
        elif h in ("t3", "t3-unknown"):
            t3_wait = True
    rw = Rewrite(ctx, tool, has_agent, sd, st.proj)
    cmd = ctx.jstr("command", nl="\n", tab="\t")
    if not cmd or "run_tests" in cmd or "<<" in cmd or "\\u" in cmd:
        ctx.exit(0)
    root = (env("CLAUDE_PLUGIN_ROOT") or hook_root()).replace("\\", "/")
    sl_q = f'bash "{root}/skills/subagent-driven-development/scripts/sl"'
    sl_base = f"{sl_q} run_tests"
    sl_full = f"{sl_base} --full"
    sl_run = sl_base if re.search(r'["$`\\]', rw.root_n) else f'{sl_q} -C "{rw.root_n}" run_tests'
    cmd = cmd.replace(">&", PH1).replace("&>", PH2)
    rw.cmd = cmd

    def short_of(s: str) -> str:
        return CNTRL.sub(" ", s.replace(sl_q, "sl")).strip(SPACE)

    if has_agent or fleet_worker:
        _worker(ctx, rw, cmd, tool, fleet_worker, sl_base, sl_run, sl_q, short_of)
        return

    hid = "until" in cmd or "while" in cmd or "nul" in cmd.lower()
    if hid:
        rw.load_project_runner()
        scan, unq = cmd, ""
        while (m := RE_QUOTED.match(scan)):
            unq += m.group(1) + "Q"
            scan = m.group(3)
        unq += scan
        if RE_LOOP.search(unq):
            any_out = False
            rw.dir_start()
            rest = cmd
            while True:
                m = RE_SEG.match(rest)
                seg = m.group(1) if m else rest
                rw.dir_step(seg)
                any_out = rw.seg_out(seg) or any_out
                if not m:
                    break
                rest = m.group(3)
            if not any_out and (RE_IN_LOOP.search(unq) or rw.proj_hit(unq, "loop", cmd)):
                rw.deny()

    out, rest, changed, used_fast = "", cmd, False, False
    tgts: list[str] = []
    cl = Classified()
    rw.dir_start()
    while True:
        m = RE_SEG.match(rest)
        last = m is None
        if m:
            seg, sep, rest = m.group(1), m.group(2), m.group(3)
        else:
            seg, sep = rest, ""
        rw.dir_step(seg)
        if rw.seg_out(seg):
            if _odd(seg):
                ctx.exit(0)
            out += seg
        else:
            if hid and RE_NULL.search(seg) and rw.hidden_hit(seg):
                rw.deny()
            if _odd(seg):
                if hid:
                    rw.hidden_rest(rest, seg + sep)
                ctx.exit(0)
            tm = RE_TEST.search(seg)
            if tm and not RE_CO.search(seg):
                mk, work, is_py = "", seg, False
                pre = tm.group(0)
                if re.search(r"(pytest|py\.test)" + SP + r"*\Z", pre):
                    is_py = True
                    post = seg[len(pre):]
                    mm = RE_MARKER.search(post)
                    if mm:
                        mfull = mm.group(0)
                        mk = mm.group(3) or mm.group(4) or ""
                        a, b = post.split(mfull, 1)
                        work = f"{pre}{a} {b}"
                if '"' in work or "'" in work:
                    ctx.exit(0)
                paths, spass = cl.seg(work, is_py)
                if paths:
                    new = f"{sl_base} --fast {paths}"
                    used_fast = True
                else:
                    new = sl_full
                new += (f" -m {mk}" if mk else "") + (f" -- {spass}" if spass else "")
                out += f" {new} "
                tgts.append(f"{tidy(seg)[:200]} -> {tidy(new.replace(sl_q, 'sl'))[:200]}")
                changed = True
            else:
                out += seg
        out += sep
        if last:
            break
    if not changed:
        ctx.exit(0)
    out = unph(out)
    orig = CNTRL.sub(" ", unph(cmd))[:200]
    shortfull = short_of(out)
    short = shortfull[:200]
    tgt = "; ".join(tgts)
    if tool == "Monitor":
        t2 = re.sub(r'["\\]', " ", f"{orig} -> {short}")
        rw.gate("deny", "monitor-test-run", "Monitor", t2)
        rw.incident('{"kind":"rule-block","agent":"coordinator","tool":"Monitor","target":"monitor test run: %s","rule":"monitor-test-run","cwd":"%s"}'
                    % (t2, rw.cwdv))
        ctx.warn("Blocked: a raw test run inside Monitor skips sl run_tests and its machine-wide full-suite lock, and this hook cannot "
                 "rewrite it there: a background sl run_tests breaks how Monitor streams its output.\n"
                 "Start the run with `sl run_tests --full --background` (focused: `sl run_tests --fast <file>`), then wait with "
                 f"`sl run_tests --wait`.\nRun it as a Bash call instead: `{shortfull}`")
        ctx.exit(2)
    rw.gate("rewrite", "raw-test-run", tool, tgt)
    rw.incident('{"kind":"rule-rewrite","agent":"coordinator","tool":"%s","target":"%s","rule":"raw-test-run","cwd":"%s","command":"%s","rewritten":"%s"}'
                % (tool, esc(tgt), rw.cwdv, esc(orig), esc(short)))
    mode = "fast" if used_fast else "full"
    c = (f"raw test run rewritten to a background sl run_tests --{mode}; its result arrives as a notification and in "
         ".superlite/test-summary.json; use `sl run_tests --wait` only at the final gate")
    if cl.pass_all:
        c += f"; passed to pytest after --: {tidy(' '.join(cl.pass_all))} (run_tests counts a run with pass-through args as a fast run)"
    if cl.drop_all:
        c += f"; dropped: {tidy(' '.join(cl.drop_all))} (not passed on; to pass one, run `sl run_tests --full -- <args>`)"
    if t3_wait:
        c += "; under T3 call t3_background_wait with this command's background task id before you end the turn"
    ctx.say('{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"allow","updatedInput":{"command":"' + esc(out)
            + '","run_in_background":true,"description":"sl run_tests --' + mode + ' (rewritten from a raw test run)"},"additionalContext":"'
            + esc(c) + '"}}')
    ctx.exit(0)


def _worker(ctx: Ctx, rw: Rewrite, cmd: str, tool: str, fleet_worker: str, sl_base: str, sl_run: str, sl_q: str,  # noqa: C901, PLR0912, PLR0913, PLR0915
            short_of: Callable[[str], str]) -> None:
    """Subagents and fleet workers: deny a bare full suite and, on an isolate stack, a raw run of the project's test command."""
    sd = rw.sd
    iso, iso_task, wid, tc, tc_ok, task_in_plan = False, "", "", "", False, ""
    rw.load_project_runner()
    if rw.pp and rw.isolate_stack():
        iso = True
        wid = ctx.jstr("agent_id", nl="\n", tab="\t") if rw.has_agent else fleet_worker
        iso_task = current_task(sd, wid)
        m = re.search('"test"' + SP + "*:" + SP + r'*"((?:[^"\\]|\\.)*)"', rw.tcj, re.S)
        if m:
            tc = m.group(1).strip(SPACE)
            tc_ok = bool(tc) and not BAD_TC.search(tc)
    own_cmd, wrote, wout = "", False, ""
    if iso_task:
        own_cmd, task_in_plan = task_tests_cmd(sd, rw.proj, iso_task)
    kind = "task" if iso_task and task_in_plan != "0" else "none"
    if kind != "task":
        own_cmd = ""
    st: dict[str, Any] = {"quote_cut": False, "runs": 0, "first_state": ""}
    pend, cand, cand_pre, cand_sep, cand_args, wpost, rule, segnew = False, False, "", "", "", "", "own-tests-cmd", ""

    def deny_isolate() -> None:
        t = unph(re.sub(r'["\\\n\r\t]', " ", cmd[:400]))
        tcs = tc[:80]
        reason = ""
        if kind == "task" and not own_cmd:
            if tool != "Bash":
                reason = "a Monitor call is never rewritten; make it a Bash call"
            elif not task_in_plan:
                reason = f"no readable plan names {iso_task}"
            elif st["quote_cut"]:
                reason = "a quote spans a separator"
            elif st["runs"] > 1:
                reason = "more than one test run in one command"
            else:
                reason = {"nottc": f'not the test-cmd.json "test" command ({tcs}) with plain arguments',
                          "unsafe": "an argument holds a quoted space, $(, <(, >( or a backtick",
                          "noargs": "no runner arguments (a bare run is the whole suite)"}.get(st["first_state"], "")
        rw.gate("deny", "isolated-test-run", tool, t)
        rw.incident('{"kind":"rule-block","agent":"subagent","tool":"%s","target":"isolated test run: %s","rule":"isolated-test-run","cwd":"%s"}'
                    % (tool, t, rw.cwdv))
        ctx.warn("Blocked: this project's tests build one shared tree, where another agent's half-edit breaks the run, so a raw run of "
                 "its test command is not allowed here.")
        if kind == "task" and not own_cmd:
            ctx.warn(f"Run it in your task's tree: {sl_base} --task {iso_task} --background -- <args> (runner arguments after `--`), then "
                     f"`sl run_tests --wait`; named test files or Suite names: {sl_base} --fast <test files> --task {iso_task} --background.")
            if reason:
                ctx.warn(f"Not rewritten: {reason}.")
        elif kind == "task" and noexec_check(own_cmd):
            ctx.warn(f"Run your task's own **Tests:** cmd= as written (exactly: {own_cmd}): it is a syntax check, so it runs as written "
                     "with no rewrite and nothing to wait for.")
            if tool != "Bash":
                ctx.warn("A Monitor call is never rewritten; make it a Bash call.")
        elif kind == "task":
            ctx.warn(f"Run your task's own **Tests:** cmd= as written (exactly: {own_cmd}): it is rewritten to {sl_base} --task {iso_task} "
                     "--background; with --task, run_tests runs only that command. Then `sl run_tests --wait`.")
            if tool != "Bash":
                ctx.warn("A Monitor call is never rewritten; make it a Bash call.")
        else:
            wk = ""
            if rw.has_agent:
                wk = f" --worker {wid}" if re.match(r"^[A-Za-z0-9_-]{1,64}\Z", wid) else " --worker <name>"
            ctx.warn(f"You have no plan task (a reviewer or fixer): run {sl_base} --fast <test files or Suite names>{wk} --background in "
                     "your own worker tree (runner arguments after `--`: `-- <args>`), then `sl run_tests --wait`.")
        ctx.exit(2)

    def deny_full() -> None:
        t = re.sub(r'["\\\n\r\t]', " ", cmd[:400])
        rw.gate("deny", "subagent-full-suite", tool, t)
        rw.incident('{"kind":"rule-block","agent":"subagent","tool":"%s","target":"full suite: %s","rule":"subagent-full-suite","cwd":"%s"}'
                    % (tool, t, rw.cwdv))
        ctx.warn("Blocked: subagents must not run the full test suite during a superlite run.\n"
                 "Use `sl run_tests --fast <files>` for focused tests; the whole suite runs only as `sl run_tests --full`.")
        ctx.exit(2)

    rest = cmd
    rw.dir_start()
    while True:
        m = RE_SEG.match(rest)
        last = m is None
        if m:
            seg, sep, rest = m.group(1), m.group(2), m.group(3)
        else:
            seg, sep = rest, ""
        if _odd(seg):
            if not pend:
                ctx.exit(0)
            st["quote_cut"] = True
            deny_isolate()
        rw.dir_step(seg)
        own = False
        if own_cmd and tool == "Bash" and not rw.seg_out(seg):
            t = seg.strip(SPACE)
            t = t.removesuffix("2" + PH1 + "1").rstrip(SPACE)
            own = t == own_cmd and not noexec_check(t)
        if own:
            wout += f" {sl_run} --task {iso_task} --background {sep}"
            wrote = True
            if last:
                break
            continue
        cand_now = False
        if not rw.seg_out(seg):
            if iso and " --help " not in re.sub("[" + SPACE + "]", " ", f" {seg} "):
                if rw.project_hit(seg, "loop"):
                    st["runs"] += 1
                if rw.project_hit(seg, "seg"):
                    pend = True
                    if not st["first_state"]:
                        t = seg.lstrip(SPACE)
                        st["first_state"] = "nottc"
                        if tc_ok and (t == tc or (t.startswith(tc) and t[len(tc):len(tc) + 1] in (" ", "\t") and len(t) > len(tc))):
                            st["first_state"] = "ok"
                            ws = line_words(t[len(tc):])
                            for w in ws:
                                if _odd(w) or "`" in w or "$(" in w or "<(" in w or ">(" in w:
                                    st["first_state"] = "unsafe"
                                    break
                            if st["first_state"] == "ok":
                                kept, skip = [], False
                                for w in ws:
                                    if skip:
                                        skip = False
                                        continue
                                    if RE_REDIR_OP.match(w):
                                        skip = True
                                        continue
                                    if RE_REDIR_GLUED.match(w):
                                        continue
                                    kept.append(w)
                                if not kept:
                                    st["first_state"] = "noargs"
                                elif tool == "Bash" and kind == "task" and task_in_plan == "1" and not own_cmd:
                                    cand_args = " ".join(kept)
                                    cand, cand_pre, cand_sep, cand_now = True, wout, sep, True
            if RE_TEST.search(seg):
                f = files_from_seg(seg) or files_from_seg(seg.replace('"', "").replace("'", ""))
                if not f and not RE_CO.search(seg):
                    deny_full()
        wout += seg + sep
        if cand and not cand_now:
            wpost += seg + sep
        if last:
            break
    if pend:
        if cand and st["runs"] == 1:
            segnew = f" {sl_run} --task {iso_task} --background -- {cand_args} "
            wout = cand_pre + segnew + cand_sep + wpost
            wrote, rule = True, "task-test-run"
        else:
            deny_isolate()
    if not wrote:
        ctx.exit(0)
    wout = unph(wout)
    orig = CNTRL.sub(" ", unph(cmd))[:200]
    short = short_of(wout)[:200]
    tgt = short
    if rule == "task-test-run":
        tgt = CNTRL.sub(" ", unph(segnew.replace(sl_q, "sl"))).strip(SPACE)[:200]
        c = (f"your raw test run rewritten to a background sl run_tests --task {iso_task} -- <args> in your task's tree; wait for it "
             "with `sl run_tests --wait`")
    else:
        c = f"your task's own Tests cmd= rewritten to a background sl run_tests --task {iso_task}; wait for it with `sl run_tests --wait`"
    rw.gate("rewrite", rule, tool, f"{orig} -> {tgt}")
    rw.incident('{"kind":"rule-rewrite","agent":"subagent","tool":"%s","target":"%s -> %s","rule":"%s","cwd":"%s","command":"%s","rewritten":"%s"}'
                % (tool, esc(orig), esc(tgt), rule, rw.cwdv, esc(orig), esc(short)))
    ctx.say('{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"allow","updatedInput":{"command":"' + esc(wout)
            + '"},"additionalContext":"' + c + '"}}')
    ctx.exit(0)
