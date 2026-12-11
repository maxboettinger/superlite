"""The coordinator guard (PreToolUse: Edit, Write, NotebookEdit, Bash, PowerShell, Monitor, Agent and T3's thread tools).

Rules, in order: the T3 identity cache is never written with a file tool; rule 0, research agents never run on haiku
(every session and caller); a fleet session never runs `sl backlog decide|answer|start|plan`; then, for the main
session only (no agent_id, no fleet worker, no T3 child): 1 protected files (orchestrator.json, human-replies.jsonl,
backlog.json, render-edits.json) in every state; 2 an unapproved human orchestrator builds nothing; 3 an active run's
coordinator writes no project code; 4 with fleet on a superlite role is a fleet worker, never an Agent call. A Bash or
PowerShell command is judged by superlite.guard.judge in this process; an idle command that names no protected file is
never judged. Exit 2 blocks with the message on stderr; any internal failure passes after a guard-error incident.
"""
from __future__ import annotations

import fnmatch
import os
import random
import re
import stat
import warnings

from superlite.hooks import blscan, state
from superlite.hooks.base import CNTRL, S, Ctx, append, call, env, first_line, lower, read

PROT = (".superlite/human-replies.jsonl", ".superlite/orchestrator.json", ".superlite/backlog.json", ".superlite/render-edits.json")
PROT_NAMES = ("orchestrator.json", "human-replies.jsonl", "backlog.json", "render-edits.json")
HARNESS_MSG = "Blocked: superlite's T3 thread identity cache (SUPERLITE_HOME/harness) is written only by its hooks."
HUMAN_MSG = ("Human orchestrator: no build starts until the human approves the plan. Write the review plan "
             "docs/plans/<date>-<topic>.review.md (see skills/writing-plans/review-plan.md), show its path with a five-line summary, "
             "ask the human to reply approve, end your turn, then run sl orchestrator approve --review <path>. Until the approval, "
             "read with Agent Explore (model: sonnet).")
PROT_MSG = ("Blocked: .superlite/orchestrator.json and .superlite/human-replies.jsonl are never written directly. Change the orchestrator "
            "state only with `sl orchestrator ...` (for example `sl orchestrator approve --review <path>`); human-replies.jsonl is "
            "written only by the hook that records the human's replies. .superlite/backlog.json is changed only by `sl backlog ...`.")
CODE_MSG = (
    "Blocked: the superlite coordinator must not write project code. Dispatch it instead:",
    "- Fix: give a fixer a finding id F-<Tn>-<n>, tiered per skills/subagent-driven-development/fixing.md: known cause, one module -> "
    "fixer-sonnet; cross-module -> fixer-sonnet-high; unknown cause -> fixer-opus. A brief you write by hand goes to "
    ".superlite/briefs/fix-<id>.md (`sl findings route` writes them for you); .superlite/fixes/<id>.md holds only the note the fixer "
    "writes itself.",
    "- Wave 0 skeleton/stub/config files belong to an implementer-haiku task.",
    "- New code belongs to an implementer task. You may write only docs/plans/**, docs/*/plans/**, SPEC*.md, docs/**/*.md, docs/** "
    "images (png, jpg, jpeg, gif, svg, webp), any docs.md and .superlite/**, rm a file or folder git does not track and no task Owns, "
    "and write or rm a git-ignored path no task Owns.",
    "- An inline build (the run's plan holds exactly one task): you may write that task's Owns yourself.",
    "- A throwaway edit to check a render: `sl render_edit start <file>` records it and allows the edit; `sl render_edit restore` "
    "undoes it.",
    "- A project check that writes files (a reproduction or verification command such as `make record-fixtures`): give it to a "
    "checker as a `C<n>: run <command>; see: <what must hold>` line (fleet on: `sl fleet spawn --role checker --brief <file>`; "
    "fleet off: Agent `superlite:checker`); it runs the command in the run root, reports, and puts back what it wrote "
    "(agents/checker.md, Command checks).",
)
CODE_END = "- After the run, `sl orchestrator end` archives the run markers and the guard stops; never delete .superlite by hand."
FLEET_ROLES = {"implementer": "implementer", "implementer-haiku": "implementer --tier haiku", "implementer-opus": "implementer --tier opus",
               "fixer-sonnet": "fixer --tier sonnet", "fixer-sonnet-high": "fixer --tier sonnet-high", "fixer-opus": "fixer --tier opus",
               "package-reviewer": "package-reviewer", "final-reviewer": "final-reviewer", "researcher": "research", "checker": "checker",
               "writer": "writer"}
TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit", "Bash", "PowerShell", "Monitor", "Agent", "Task", "mcp__t3-code__delegate_task",
         "mcp__t3-code__t3_thread_launch", "mcp__t3-code__create_threads")
SCRIPT_EXT = (".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".pl", ".rb", ".php")


def _k(key: str) -> str:
    return '"' + key + '"' + S + "*:" + S + "*"


def norm(p: str) -> str:
    p = p.replace("\\", "/")
    while "//" in p:
        p = p.replace("//", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p, re.S)
    if m:
        p = f"/{lower(m.group(1))}/{m.group(2)}"
    while p.endswith("/") and p != "/":
        p = p[:-1]
    return p


def dotres(p: str) -> str:
    st: list[str] = []
    for s in p.split("/"):
        if s in ("", "."):
            continue
        if s == "..":
            if st:
                st.pop()
        else:
            st.append(s)
    return "/" + "/".join(st)


def _dotted(p: str) -> bool:
    return "/../" in p + "/" or "/./" in p + "/"


def _phys(d: str) -> str:
    """`cd -P d && pwd -P`, "" when d is no folder."""
    return os.path.realpath(d) if d and os.path.isdir(d) else ""


def _readlink_f(p: str) -> str:
    """`readlink -f`: every component but the last must exist."""
    r = os.path.realpath(p)
    return r if os.path.isdir(os.path.dirname(r) or "/") else ""


def harness_hit(p: str) -> bool:
    if p.startswith("~/"):
        p = env("HOME") + "/" + p[2:]
    if not p.startswith("/"):
        return False
    if _dotted(p):
        p = dotres(p)
    h = state.home() + "/harness"
    lp = lower(norm(p))
    h = norm(h)
    lh = lower(h)
    if lp == lh or lp.startswith(lh + "/"):
        return True
    if not os.path.isdir(h):
        return False
    rh = lower(_phys(h))
    if not rh:
        return False
    if lp == rh or lp.startswith(rh + "/"):
        return True
    np = norm(p)
    d, rest = np.rsplit("/", 1)[0], np.rsplit("/", 1)[-1]
    while d and not os.path.isdir(d):
        rest = d.rsplit("/", 1)[-1] + "/" + rest
        d = d.rsplit("/", 1)[0]
    rp = _phys(d or "/")
    if not rp:
        return False
    rp = lower(rp + "/" + rest)
    return rp == rh or rp.startswith(rh + "/")


class Guard:
    def __init__(self, ctx: Ctx) -> None:
        self.ctx, self.raw = ctx, ctx.raw
        self.prot = 0
        self.tgt = ""
        self.sd = self.proj = self.projn = self.projl = self.tool = self.tool_name = self.cwdv = self.cmd = ""
        self.active = self.human = self.enforce = False
        self.wrel = ""

    # --- path rules
    def cache_hit(self, p: str) -> bool:
        if p.startswith("~/"):
            p = env("HOME") + "/" + p[2:]
        if not p.startswith("/"):
            return False
        if _dotted(p):
            p = dotres(p)
        lc = lower(p)
        cache = env("SUPERLITE_CACHE_DIR") or (env("XDG_CACHE_HOME") or env("HOME") + "/.cache") + "/superlite"
        for c in (cache, env("HOME") + "/.cache/superlite"):
            lcd = lower(norm(c))
            if lc == lcd or lc.startswith(lcd + "/"):
                return True
        return False

    def allowed_rel(self, rel: str) -> bool:
        if self.human:
            pats = ("docs/plans/*.review.md", "docs/*/plans/*.review.md", ".superlite/*", ".git/info/exclude")
        else:
            pats = ("docs/plans/*", "docs/*/plans/*", "docs/*.md", "docs/*.png", "docs/*.jpg", "docs/*.jpeg", "docs/*.gif", "docs/*.svg",
                    "docs/*.webp", "SPEC*.md", "*/SPEC*.md", "docs.md", "*/docs.md", ".superlite/*", ".git/info/exclude")
        return any(fnmatch.fnmatchcase(rel, p) for p in pats)

    def wt_rel(self, rel: str) -> bool:
        r, pre, ok = rel, "", False
        self.wrel = ""
        while "/" in r:
            seg, r = r.split("/", 1)
            pre = f"{pre}/{seg}" if pre else seg
            gf = f"{self.projn}/{pre}/.git"
            if not os.path.isfile(gf):
                continue
            line = first_line(gf).replace("\\", "/")
            line = line[:-1] if line.endswith("/") else line
            if fnmatch.fnmatchcase(line, "gitdir:*/worktrees/*/*"):
                continue
            if fnmatch.fnmatchcase(line, "gitdir:*/worktrees/*"):
                self.wrel, ok = r, True
        return ok

    def rel_ok(self, rel: str) -> bool:
        if lower(rel) in PROT:
            self.prot = 1
            return False
        if self.allowed_rel(rel):
            return True
        if self.wt_rel(rel):
            if lower(self.wrel) in PROT:
                self.prot = 1
                return False
            if self.allowed_rel(self.wrel):
                return True
        return False

    def _link_in(self, rel: str) -> bool:
        r, pre = rel, ""
        while True:
            seg = r.split("/", 1)[0]
            pre = f"{pre}/{seg}" if pre else seg
            if os.path.islink(f"{self.projn}/{pre}"):
                return True
            if "/" not in r:
                return False
            r = r.split("/", 1)[1]

    def link_deny(self, rel: str) -> bool:
        target = f"{self.projn}/{rel}"
        if self._link_in(rel):
            real, rp = _readlink_f(target), _phys(self.projn)
            if not real or not rp:
                return True
            real = real.replace("\\", "/")
            if not lower(real).startswith(lower(rp) + "/"):
                return True
            real = real[len(rp) + 1:]
            if not self.rel_ok(real):
                return True
            target = f"{rp}/{real}"
        if os.path.isfile(target):
            try:
                if os.stat(target).st_nlink > 1:
                    return True
            except OSError:
                pass
        return False

    def prot_abs(self, p: str) -> bool:
        if not p.startswith("/"):
            return False
        if _dotted(p):
            p = dotres(p)
        b, d = p.rsplit("/", 1)[-1], p.rsplit("/", 1)[0]
        if lower(b) not in PROT_NAMES:
            return False
        dl = lower(norm(d))
        targets = [t for t in (self.sd, env("SUPERLITE_FLEET_PARENT_DIR")) if t]
        if any(lower(norm(t)) == dl for t in targets):
            return True
        rd = lower(_phys(d))
        if not rd:
            return False
        return any((rt := _phys(t)) and lower(rt) == rd for t in targets)

    def link_prot(self, rel: str) -> bool:
        if not self._link_in(rel):
            return False
        real = _readlink_f(f"{self.projn}/{rel}")
        if not real:
            return False
        real = real.replace("\\", "/")
        if self.prot_abs(real):
            return True
        rp = _phys(self.projn)
        if not rp or not lower(real).startswith(lower(rp) + "/"):
            return False
        rel2 = real[len(rp) + 1:]
        if lower(rel2) in PROT:
            return True
        return self.wt_rel(rel2) and lower(self.wrel) in PROT

    def render_listed(self, rel: str) -> bool:
        if not (self.active and not self.human and os.path.isfile(f"{self.sd}/render-edits.json")):
            return False
        return f'"{rel}": {{' in read(f"{self.sd}/render-edits.json")

    def project_code(self, path: str) -> bool:  # noqa: C901, PLR0911, PLR0912
        """True when writing PATH is denied; sets prot (1 protected, 2 the Python cache, 3 the T3 identity cache)."""
        p = norm(path)
        p = p[:-1] if p.endswith('"') else p
        p = p[1:] if p.startswith('"') else p
        p = p[:-1] if p.endswith("'") else p
        p = p[1:] if p.startswith("'") else p
        p = p.replace("${CLAUDE_PROJECT_DIR}", self.projn).replace("$CLAUDE_PROJECT_DIR", self.projn)
        if self.cache_hit(p):
            self.prot = 2
            return True
        if harness_hit(p):
            self.prot = 3
            return True
        if self.prot_abs(p):
            self.prot = 1
            return True
        if p.startswith("/") and os.path.islink(p):
            rl = _readlink_f(p)
            if rl and self.prot_abs(rl.replace("\\", "/")):
                self.prot = 1
                return True
        if not p or "$" in p or p.startswith(("~", "/dev/", "-")):
            return False
        if not (p.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", p)) and _dotted("/" + p):
            p = f"{self.projn}/{p.removeprefix('./')}"
        if p.startswith("/") and _dotted(p):
            p = dotres(p)
        if self.prot_abs(p):
            self.prot = 1
            return True
        if p.startswith("/"):
            if not lower(p).startswith(self.projl + "/"):
                return False
            rel = p[len(self.projn) + 1:]
        else:
            rel = p.removeprefix("./")
        if rel in ("", ".", "..") or rel.startswith("../"):
            return False
        if lower(rel) in PROT:
            self.prot = 1
            return True
        if not self.human and not self.active:
            if self.wt_rel(rel) and lower(self.wrel) in PROT:
                self.prot = 1
                return True
            if self.link_prot(rel):
                self.prot = 1
                return True
            return False
        if _dotted("/" + rel):
            return True
        if self.render_listed(rel) and not self.link_deny(rel):
            return False
        if self.allowed_rel(rel):
            return self.link_deny(rel)
        if self.wt_rel(rel):
            if lower(self.wrel) in PROT:
                self.prot = 1
                return True
            if self.allowed_rel(self.wrel):
                return self.link_deny(rel)
        return True

    # --- the judge
    def guard_error(self, what: str) -> None:
        w = re.sub(r'["\\]', "", CNTRL.sub(" ", what[:160]))
        append(f"{self.sd}/incidents.jsonl", '{"kind":"guard-error","agent":"coordinator","tool":"%s","target":"%s"}\n' % (self.tool_name, w))

    def scratch_hint(self) -> str:
        s = f"{self.sd}/scratch"
        if self.sd.startswith(self.proj + "/"):
            s = self.sd[len(self.proj) + 1:] + "/scratch"
        return (f"- A throwaway script (count lines, compare outputs, time a command): write it under {s}/ and run it from there. The "
                "folder is git-ignored and `sl orchestrator end` removes it; a run of a script there is judged like a heredoc script, so "
                "it may read the project but not write project code. A subprocess call whose program is not a string literal "
                "(`[prog, ...]`) is judged unknown; a list name bound once to a literal list (used only as the call's argument or a "
                "`*` splat) counts as that list, `sys.executable` as python3, and a later argument that is not a literal is judged "
                "like an unknown shell variable.")

    def scratch_inline(self) -> str:
        """The hook JSON the judge reads: a script in <sd>/scratch the command names goes in front of it as a heredoc (#690)."""
        if self.tool != "Bash" or not self.enforce:
            return self.raw
        pre, n, seen = "", 0, 0
        base = f"{self.sd}/scratch"
        names = []
        if os.path.isdir(base):
            top = sorted(x for x in os.listdir(base) if not x.startswith("."))
            names = [f"{base}/{x}" for x in top]
            names += [f"{base}/{x}/{y}" for x in top if os.path.isdir(f"{base}/{x}")
                      for y in sorted(z for z in os.listdir(f"{base}/{x}") if not z.startswith("."))]
        for f in names:
            seen += 1
            if seen > 64:
                break
            if not os.path.isfile(f) or os.path.islink(f):
                continue
            b = f.rsplit("/", 1)[-1]
            if b not in self.cmd or not (b.endswith(SCRIPT_EXT) or os.access(f, os.X_OK)):
                continue
            try:
                with open(f, encoding="utf-8", errors="surrogateescape", newline="") as h:
                    body = h.read(65537)
            except OSError:
                continue
            if "\0" in body or len(body) > 65536:
                continue
            d = f"SL_SCRATCH_{n + 1}"
            while f"\n{d}\n" in f"\n{body}\n":
                d = f"SL_SCRATCH_{n + 1}_{random.randrange(32768)}"
            parts = [f"cat > '{f.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}' <<'{d}'"]
            lines = body.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            parts += lines
            parts.append(d)
            escd = [_scratch_esc(x) for x in parts]
            if any(x is None for x in escd):
                continue
            pre += "".join(f"{x}\\n" for x in escd)
            n += 1
        m = re.search(_k("command") + '"', self.raw)
        if pre and m:
            return self.raw[:m.end()] + pre + self.raw[m.end():]
        return self.raw

    def run_judge(self, mode: str) -> None:
        jin = self.scratch_inline()
        from superlite.guard import judge
        nonce = f"{random.randrange(10**9)}{os.getpid()}{random.randrange(10**5)}"
        saved = os.environ.get("SUPERLITE_GUARD_NONCE")
        os.environ["SUPERLITE_GUARD_NONCE"] = nonce
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                rc, out, _ = call(judge.main, ["--mode", mode, "--project", self.proj, "--sd", self.sd], jin, merge=True)
        finally:
            if saved is None:
                os.environ.pop("SUPERLITE_GUARD_NONCE", None)
            else:
                os.environ["SUPERLITE_GUARD_NONCE"] = saved
        out = out.rstrip("\n")
        if rc == 2:
            self.ctx.gate("block-coordinator-edits", "block", "guard-judge", self.tool_name, self.cmd[:200])
            key = "\nBlocked command: "
            if jin != self.raw and key in out:
                fc = re.sub(r"[\r\n\t]", " ", self.cmd[:4096])
                fc = CNTRL.sub("", fc)[:120].strip(" ")
                head, bc = out.rsplit(key, 1)
                tail = "\n" + bc.split("\n", 1)[1] if "\n" in bc else ""
                out = f"{head}{key}{fc}{tail}"
            self.ctx.warn(out)
            self.ctx.exit(2)
        if rc == 0:
            if f"guard: ok {nonce}" in out:
                self.ctx.exit(0)
            self.guard_error("guard_judge.py exited 0 without its ok line")
            self.ctx.exit(0)
        self.guard_error(f"guard_judge.py exited {rc}: {out.rsplit(chr(10), 1)[-1]}")
        self.ctx.exit(0)

    def owns_ok(self) -> bool:
        from superlite.guard import judge
        nonce = f"{random.randrange(10**9)}{os.getpid()}{random.randrange(10**5)}"
        saved = os.environ.get("SUPERLITE_GUARD_NONCE")
        os.environ["SUPERLITE_GUARD_NONCE"] = nonce
        try:
            rc, out, _ = call(judge.main, ["--mode", "active", "--project", self.proj, "--sd", self.sd, "--owns", self.tgt])
        finally:
            if saved is None:
                os.environ.pop("SUPERLITE_GUARD_NONCE", None)
            else:
                os.environ["SUPERLITE_GUARD_NONCE"] = saved
        return rc == 0 and f"guard: ok {nonce}" in out


def _scratch_esc(s: str) -> str | None:
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t").replace("\r", "\\r")
    return None if CNTRL.search(s) else s


def _fleet_backlog(ctx: Ctx) -> None:
    """A fleet session never runs `sl backlog decide|answer|start|plan` (#276)."""
    t = ctx.search(_k("tool_name") + '"(Bash|PowerShell|Monitor)"')
    if not t:
        return
    bl_tool = t.group(1)
    bl = ctx.raw.replace("\\\\", "\x01").replace("\\t", " ").replace("\\n", " ").replace("\x01", "").replace("\\", "")
    bl = bl.replace('"', "").replace("'", "")
    m = re.search(r"backlog(\.py)?" + S + r"+(decide|answer|start|plan)([^\w-]|$)", bl, re.I)
    if not m:
        return
    hit, why, block = m.group(2), "", True
    c = ctx.search(_k("command") + r'"((?:[^"\\]|\\.)*)"')
    if bl_tool != "PowerShell" and c:
        blc = c.group(1).replace("\\\\", "\x01").replace('\\"', '"').replace("\\t", "\t").replace("\\r", "").replace("\\n", "\n")
        runs, sub, why = blscan.judge(blc.replace("\x01", "\\"))
        hit = sub or hit
        block = runs
    if block:
        ctx.gate("block-coordinator-edits", "block", "backlog-main-only", bl_tool, f"sl backlog {hit}")
        ctx.warn(f"Blocked: sl backlog {hit} runs only in the main session (Max's session), never in a fleet worker or lead. Use sl "
                 f"backlog status or wait, and report NEEDS_DECISION instead.{why}")
        ctx.exit(2)


def _rule0(ctx: Ctx) -> None:
    """Research agents run on sonnet or above; Explore defaults to haiku."""
    if not ctx.search(_k("tool_name") + '"(Agent|Task)"'):
        return
    rname = lower(ctx.raw_str("subagent_type")).removeprefix("superlite:")
    if rname not in ("explore", "researcher"):
        return
    rmodel = ""
    ti = re.search(_k("tool_input") + r"[{](.*)$", ctx.raw, re.S)
    if ti:
        obj = re.match(r'^((?:[^"{}]|"(?:[^"\\]|\\.)*")*)[}]', ti.group(1), re.S)
        if obj:
            km = re.search(_k("model") + r'"((?:[^"\\]|\\.)*)"', obj.group(1), re.S)
            rmodel = km.group(1) if km else ""
    model = lower(rmodel)
    if rname == "explore" and (not model or "haiku" in model):
        ctx.warn('Blocked: Explore runs on haiku unless the call sets a model: add model: "sonnet" (or opus) and call again. Research '
                 "agents never run on haiku.")
        ctx.exit(2)
    if rname == "researcher" and "haiku" in model:
        ctx.warn('Blocked: superlite:researcher runs on sonnet or above: drop model or set model: "sonnet" (or opus) and call again. '
                 "Research agents never run on haiku.")
        ctx.exit(2)


def _fsd(g: Guard, env_sd: str) -> str:
    """The folder whose fleet.json rule 4 reads: a linked worktree's own .superlite wins over a binding elsewhere."""
    fsd = g.sd
    if env_sd:
        return fsd
    fd, fw = norm(g.ctx.raw_str("cwd").replace("\\\\", "/")), ""
    if fd.startswith("/"):
        while True:
            if os.path.exists(fd + "/.git"):
                fw = fd if os.path.isfile(fd + "/.git") else ""
                break
            if not fd or fd == "/" or "/" not in fd:
                break
            fd = fd.rsplit("/", 1)[0]
    if fw:
        m = re.match(r"^gitdir:" + S + r"*(.*)$", first_line(fw + "/.git"), re.S)
        if m and norm(m.group(1)).rsplit("/", 1)[0].endswith("/worktrees"):
            fsn, fss = norm(g.sd), norm(state.home() + "/sessions")
            if not (fsn == fw + "/.superlite" or fsn.startswith(fw + "/") or fsn.startswith(fss + "/")):
                fsd = fw + "/.superlite"
    return fsd


def _fleet_agent(g: Guard, env_sd: str, agent: str) -> None:
    """Rule 4: with fleet on, a superlite role runs as a fleet worker."""
    ctx = g.ctx
    fsd0 = fsd = _fsd(g, env_sd)
    on = re.compile(_k("on") + "true")
    for _ in range(5):
        if not os.path.isfile(fsd + "/fleet.json"):
            break
        fj = read(fsd + "/fleet.json")
        if on.search(fj):
            break
        mv = re.search(_k("moved_to") + r'"([^"]*)"', fj)
        if not mv:
            break
        t = mv.group(1).replace("\\\\", "/")
        if not (t.startswith("/") or re.match(r"^[A-Za-z]:/", t)):
            break
        fsd = t[:-1] if t.endswith("/") else t
    if not os.path.isfile(fsd + "/fleet.json"):
        return
    fj = read(fsd + "/fleet.json")
    if not on.search(fj):
        return
    os_m = re.search(_k("owner_session") + '"([A-Za-z0-9_-]{1,128})"', fj)
    if not env_sd and os_m:
        fo = os_m.group(1)
        fp_m = re.search(_k("owner_pid") + "([0-9]+)", fj)
        fp = fp_m.group(1) if fp_m else ""
        if fo != ctx.sid() and (not fp or fp != env("CLAUDE_PID")):
            line = first_line(f"{state.home()}/sessions/{fo}")
            if (norm(line) if line else "") != norm(fsd):
                return
    frole = FLEET_ROLES.get(lower(agent).removeprefix("superlite:"), "")
    if not frole:
        return
    append(f"{fsd}/incidents.jsonl", '{"kind":"rule-block","agent":"coordinator","tool":"%s","target":"%s (fleet on)","rule":"fleet","cwd":"%s"}\n'
           % (g.tool_name, agent, g.cwdv))
    again = "It is blocked on every call while fleet is on: do not retry it."
    fread = f" Fleet state read: {fsd0}/fleet.json." if fsd == fsd0 else f" Fleet state read: {fsd0}/fleet.json, moved to {fsd}/fleet.json."
    head = f"Blocked: fleet is on, so {agent} runs as a fleet worker, not an in-process Agent call. {again}"
    plan_w = f"PLAN is the plan file, or {fsd} for a build without a plan."
    if frole == "research":
        ctx.warn(f"{head} Research path (fleet.md), one worker per prompt: write the prompt to {fsd}/briefs/<name>.md; sl fleet spawn --role "
                 f"research --plan PLAN prints Wn; sl fleet send Wn --brief {fsd}/briefs/<name>.md --plan PLAN; sl fleet wait Wn --plan PLAN "
                 f"(up to 9 min: Bash timeout 600000); the answer is in {fsd}/fleet/reports/<name>.md. PLAN is the plan file, or {fsd} "
                 f"before a plan exists. sl fleet off goes back to in-process agents.{fread}")
    elif frole == "writer":
        ctx.warn(f"{head} Use: sl fleet spawn --role writer --brief <abs brief file> --plan PLAN (fleet.md); the brief's Output: line names "
                 f"the one file the writer may write. {plan_w} sl fleet off goes back to in-process agents.{fread}")
    else:
        ctx.warn(f"{head} Use: sl fleet spawn --role {frole} --plan PLAN, then sl fleet send Wn --brief <abs brief> --plan PLAN (fleet.md). "
                 f"{plan_w} sl fleet off goes back to in-process agents.{fread}")
    ctx.gate("block-coordinator-edits", "block", "fleet", g.tool_name, agent)
    ctx.exit(2)


def _mentions(g: Guard, cmd: str) -> bool:
    """Whether an idle command may name a protected file (also through quotes, $'...', or a glob or brace near .superlite)."""
    bare = lower(cmd).replace("'", "").replace('"', "").replace("\\", "")
    hit = any(x in bare for x in ("human-replies.jsonl", "orchestrator.json", "backlog.json", "render-edits.json", ".superlite"))
    hit = hit or ("superlite" in bare and "python" in bare)
    if "harness" in bare:
        hit = hit or "superlite" in bare or bool(env("SUPERLITE_HOME") and lower(env("SUPERLITE_HOME")) in bare)
        hit = hit or env("CLAUDE_CODE_ENTRYPOINT") == "t3-code" or bool(env("SUPERLITE_HARNESS"))
    if not g.enforce and not hit:
        g_cls, w_cls = r"[\]\[*?{]", r"[^ \t\n\r\f\v;&|<>()]*"
        near = "(superl|\\.s)" + w_cls + g_cls + "|" + g_cls + w_cls + "(superl|\\.s)|(^|[ \\t\\n\\r\\f\\v/=,{])\\." + g_cls
        nob = bare.replace("${", "")
        if "$'" in cmd:
            hit = True
        elif re.search(g_cls, nob):
            hit = bool(re.search(near, nob)) or ".superlite" in g.ctx.raw_str("cwd")
    return hit


def coordinator_edits(ctx: Ctx) -> None:  # noqa: C901, PLR0912, PLR0915
    """block-coordinator-edits."""
    raw = ctx.raw
    if env("SUPERLITE_FLEET_WORKER"):
        _fleet_backlog(ctx)
    is_agent = ctx.has(_k("agent_id") + '"')
    if ctx.has(_k("tool_name") + '"(Edit|Write|NotebookEdit|MultiEdit)"') and (
            is_agent or env("SUPERLITE_FLEET_WORKER") or env("CLAUDE_CODE_ENTRYPOINT") == "t3-code" or env("SUPERLITE_HARNESS")):
        hf = ctx.raw_str("file_path") or ctx.raw_str("notebook_path")
        if hf and harness_hit(hf.replace("\\\\", "/")):
            ctx.warn(HARNESS_MSG)
            ctx.exit(2)
    _rule0(ctx)
    if is_agent or (env("SUPERLITE_FLEET_WORKER") and env("SUPERLITE_FLEET_ROLE") != "lead"):
        ctx.exit(0)
    if (env("CLAUDE_CODE_ENTRYPOINT") == "t3-code" or env("SUPERLITE_HARNESS")) and state.harness() == "t3-child":
        ctx.exit(0)
    t = ctx.search(_k("tool_name") + '"([A-Za-z0-9_-]+)"')
    if not t or t.group(1) not in TOOLS:
        ctx.exit(0)
    g = Guard(ctx)
    g.tool_name = t.group(1)
    g.tool = "Bash" if g.tool_name == "Monitor" else g.tool_name
    g.cwdv = re.sub(r'["\\]', "", CNTRL.sub("", ctx.raw_str("cwd")))[:300]
    st = state.resolve(raw)
    if st is None or not os.path.isdir(st.sd):
        ctx.exit(0)
    g.sd, g.proj = st.sd, st.proj
    ctx.sd = st.sd
    g.active = state.active(g.sd)
    oj = read(g.sd + "/orchestrator.json") if os.path.isfile(g.sd + "/orchestrator.json") else ""
    g.human = bool(re.search(_k("mode") + '"human"', oj) and re.search(_k("approved") + "false", oj))
    g.enforce = g.active or g.human
    hit = ""
    if g.tool in ("Agent", "Task"):
        agent = ctx.raw_str("subagent_type")
        _fleet_agent(g, st.env, agent)
        if not g.human or agent in ("Explore", "Plan", "claude-code-guide"):
            ctx.exit(0)
        hit = "Agent " + (agent or "general-purpose")
    if g.tool.startswith("mcp__t3-code__"):
        if not g.human:
            ctx.exit(0)
        hit = g.tool
    g.projn = norm(g.proj)
    g.projl = lower(g.projn)
    if not hit and g.tool not in ("Bash", "PowerShell"):
        f = ctx.raw_str("file_path") or ctx.raw_str("notebook_path")
        if not f:
            ctx.exit(0)
        if g.project_code(f):
            hit = g.tgt = f
    elif not hit:
        cmd = ctx.raw_str("command")
        if not cmd:
            ctx.exit(0)
        cmd = cmd.replace("\\\\", "\x01").replace('\\"', '"').replace("\\t", " ").replace("\\r", "").replace("\\n", "\n")
        g.cmd = cmd = cmd.replace("\x01", "\\")
        m = re.search(r'(sl|\$SL|\$\{SL\}|scripts/sl)"?' + S + "+(dispatch|assign|wave0|commit_task|finish|build_prime|run_tests)(" + S + "|$)", cmd)
        if g.human and m:
            hit = "sl " + m.group(2)
        elif g.enforce or _mentions(g, cmd):
            g.run_judge("human" if g.human else "active" if g.active else "idle")
    if not hit:
        ctx.exit(0)
    if g.active and not g.human and g.prot == 0 and g.tgt and g.tool in ("Edit", "Write") and g.owns_ok():
        ctx.exit(0)
    hit = re.sub(r'["\\\n\r\t]', "", hit[:120])
    rule = {1: "protected", 2: "cache", 3: "harness"}.get(g.prot, "human" if g.human else "code")
    append(f"{g.sd}/incidents.jsonl", '{"kind":"rule-block","agent":"coordinator","tool":"%s","target":"%s","rule":"%s","cwd":"%s"}\n'
           % (g.tool_name, hit, rule, g.cwdv))
    if g.prot == 3:
        ctx.warn(HARNESS_MSG)
    elif g.prot == 2:
        ctx.warn("Blocked: the Python interpreter cache of superlite (~/.cache/superlite) is never written by the coordinator.")
    elif g.prot == 1:
        ctx.warn(PROT_MSG)
    elif g.human:
        ctx.warn(HUMAN_MSG)
    else:
        for line in CODE_MSG:
            ctx.warn(line)
        ctx.warn(g.scratch_hint())
        ctx.warn(CODE_END)
    tgt = g.tgt
    if g.prot != 1:
        tgt = CNTRL.sub("", tgt)
        tgt = tgt[:-1] if tgt.endswith('"') else tgt
        tgt = tgt[1:] if tgt.startswith('"') else tgt
        tgt = tgt[:-1] if tgt.endswith("'") else tgt
        tgt = tgt[1:] if tgt.startswith("'") else tgt
        if lower(tgt).startswith(g.projl + "/"):
            tgt = tgt[len(g.projn) + 1:]
        tgt = tgt.removeprefix("./")
        hit = CNTRL.sub("", hit)
        ctx.warn(f"Blocked target: {tgt}" if tgt else f"Blocked command: {hit}")
    ctx.gate("block-coordinator-edits", "block", rule, g.tool_name, tgt or hit)
    ctx.exit(2)


_ = stat  # stat kept for st_nlink readers on older Pythons
