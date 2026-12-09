#!/usr/bin/env python3
"""Fleet roles: which agent, model and effort a worker of each superlite role starts with.

Library: launch(role, tier, cfg, agents_dir) -> the claude argv and flags for one worker; env(role) -> the env a
worker of that role gets; research_tail(output, web) builds a research worker's
permission flags; research_bash_refusal(command) and research_hook(payload) hold the in-process researcher's Bash to
the read-only allowlist and refuse it Edit, Write and NotebookEdit except its one Output file, and WebSearch and WebFetch pass in process (#1538) (CLI: `fleet_roles.py research-bash`, hook payload on stdin). Roles: implementer (the default), fixer, package-reviewer, final-reviewer, research, checker, writer.
Effort comes from the agent file's frontmatter, since frontmatter `effort` is ignored in a main-thread session
(`--effort` is passed instead). Stdlib only.
"""
# Complexity notation:
# f = lines of an agent file's frontmatter
from __future__ import annotations  # O(1)

import bisect  # O(1)
import fnmatch  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import sys  # O(1)
from collections.abc import Callable, Mapping  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)

import routing  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from guard_types import Redirect, Segment  # O(1)

AGENTS = Path(__file__).resolve().parents[3] / "agents"  # O(1)
SKILLS = Path(__file__).resolve().parents[2]  # O(1) the plugin's skills folder (scripts -> subagent-driven-development -> skills)
RESEARCH_TIERS = {"1": ("sonnet", None), "sonnet": ("sonnet", None), "2": ("sonnet", "high"), "sonnet-high": ("sonnet", "high"),  # O(1) research tiers of fixing.md: tier -> (model, effort or None for the agent file's) (#1072)
                  "3": ("opus", None), "opus": ("opus", None)}  # O(1) no haiku: research runs on sonnet or above
ROLES = ("implementer", "fixer", "package-reviewer", "final-reviewer", "research", "checker", "writer")  # O(1)
ROLE_ALIASES = {"researcher": "research"}  # O(1) the agent type is superlite:researcher; the role is research (#1574)


def canon_role(role: str) -> str:  # O(1)
    return ROLE_ALIASES.get(role, role)  # O(1)


def role_error(role: str) -> str | None:  # O(1) the line a spawn or brief check prints for an unknown role; lead is no launch role but a valid --role
    if role != "lead" and role not in ROLES:  # O(1)
        return "error: unknown role %s; use %s" % (role, ", ".join(ROLES))  # O(1)
    return None  # O(1)
FIXER_AGENTS = {"1": "superlite:fixer-sonnet", "sonnet": "superlite:fixer-sonnet",  # O(1) tiers of fixing.md
                "2": "superlite:fixer-sonnet-high", "sonnet-high": "superlite:fixer-sonnet-high",
                "3": "superlite:fixer-opus", "opus": "superlite:fixer-opus"}
REVIEWERS = {"package-reviewer": "superlite:package-reviewer", "final-reviewer": "superlite:final-reviewer"}  # O(1)
BRIEF_ONLY = ("No prime and no plan run: this brief is your whole task (no READY reply, no `sl task`, no `commit_task`). "  # O(1)
              "Commit only the files you changed and their tests with plain `git add <files>` and `git commit` in the brief's folder; "
              "for this task that replaces your agent file's prime, task-message and commit rules.")
NO_TIER = "%s takes no --tier (its agent file sets the model); --tier works for implementer, fixer, research and writer"  # O(1)
GIT_DENY = ("Bash(git checkout *)", "Bash(git restore *)", "Bash(git stash)", "Bash(git stash *)")  # O(1) a worker never rewrites the shared tree (#784)
TAIL = ["--disallowedTools", "AskUserQuestion", *GIT_DENY]  # O(1) a worker never asks the user
GIT_READS = ("log", "show", "diff", "status", "blame", "ls-files", "rev-parse", "merge-base", "cat-file", "worktree list")  # O(1) read-only git subcommands (#809)
GIT_OPTS = ("-C *", "-c core.quotepath=off", "--no-pager")  # O(1) the one global option a git read may follow (#1637): any other `-c` pair can run a program
RESEARCH_BASE = (*("Bash(git %s *)" % s for s in GIT_READS), "Bash(git apply --check *)", "Bash(ls *)", "Bash(xcrun simctl list *)",  # O(1) read-only commands the researcher may run (#809, #1638)
                 "Bash(gh issue view *)", "Bash(gh issue list *)", "Bash(gh pr view *)", "Bash(gh pr list *)", "Bash(gh pr diff *)",  # O(1) never --web (#1538)
                 "Bash(gh pr checks *)", "Bash(gh run view *)", "Bash(gh run list *)", "Bash(gh release view *)",  # O(1)
                 "Bash(gh release list *)", "Bash(gh repo view *)", "Bash(gh search *)", "Bash(cd *)")  # O(1)
RESEARCH_BASH = (*RESEARCH_BASE, *("Bash(git %s %s *)" % (o, s) for o in GIT_OPTS for s in GIT_READS),  # O(1)
                 *("Bash(git -C * %s)" % s for s in GIT_READS))  # O(1) a bare `-C` form: Claude Code's trailing ` *` needs a word when the rule has an inner `*`
RESEARCH_READ = ("Bash(gh api *)", "Bash(grep *)", "Bash(git grep *)", "Bash(find *)")  # O(1) judged by the hook only: no pattern holds their write options (#1538)
GREP_WRITE = ("--filter", "--save-config", "--pager", "--view", "--query")  # O(1) ugrep reads these as commands or files (#1538)
GIT_GREP_WRITE = ("--open-files-in-pager", "--textconv")  # O(1)
FIND_ACTIONS = frozenset(("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"))  # O(1)
GH_API_WRITE = ("--field", "--raw-field", "--input")  # O(1)
RESEARCH_DENY = ("Bash(git * --output*)", "Bash(git apply * --apply*)", "Bash(git apply * --build-fake-ancestor*)",
                 "Bash(git apply * --no-check*)",  # O(1) the allowlisted forms that write a file or apply a patch (#809)
                 *("Bash(git -C * * %s *)" % s for s in GIT_READS), *("Bash(git -C * * %s)" % s for s in GIT_READS))  # O(1) `-C` takes one word (#1637)
WEB_TOOLS = ("WebSearch", "WebFetch")  # O(1) allowed to a research worker only with --web (#1252)
RESEARCH_GATED = ("Edit", "Write", "NotebookEdit", *WEB_TOOLS)  # O(1) the fleet worker's tools its flags decide (#1252); in process, web passes and a write passes only to the Output file (#1538)


def research_tail(output: str | None = None, web: bool = False) -> list[str]:  # O(rules)
    """The research worker's permission flags: `output` (an absolute path) is the one writable file, `web` allows WEB_TOOLS (#1252).
    dontAsk refuses every off-list command without a dialog (#809)."""
    allow = ["Edit(/" + Path(output).as_posix() + ")"] if output else []  # O(1) an Edit rule covers Write too
    allow += list(WEB_TOOLS) if web else []  # O(1)
    refuse = (["NotebookEdit"] if output else ["Edit", "Write", "NotebookEdit"]) + ([] if web else list(WEB_TOOLS))  # O(1) a denied bare name leaves the session
    return ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob", *RESEARCH_BASH, *allow,  # O(rules)
            "--disallowedTools", "AskUserQuestion", *GIT_DENY, *RESEARCH_DENY, *refuse]


RESEARCH_TAIL = research_tail()  # O(rules)
RESEARCH_AGENT = "superlite:researcher"  # the agent_type the Bash hook holds to the allowlist (#987) | O(1)
RESEARCH_DENY_WHY = {"Bash(git * --output*)": "writes a file (--output)", "Bash(git apply * --apply*)": "applies a patch (--apply)",
                     "Bash(git apply * --build-fake-ancestor*)": "writes a file (--build-fake-ancestor)",
                     "Bash(git apply * --no-check*)": "applies a patch (--no-check)",
                     **{r: "-C takes one word, and no later word may name a git read subcommand" for r in RESEARCH_DENY if r.startswith("Bash(git -C ")}}  # O(rules)
GIT_APPLY_READ_ONLY = frozenset(("--check", "--stat", "--numstat", "--summary", "-v", "--verbose", "-q", "--quiet", "-R", "--reverse", "-z", "-p", "-C",  # O(1)
                                 "--unidiff-zero", "--recount", "--allow-empty", "--ignore-space-change", "--ignore-whitespace", "--cached", "--index",  # O(1)
                                 "--binary", "--allow-binary-replacement", "--inaccurate-eof"))  # O(1) the git apply options a researcher may pass (#987)


def frontmatter(agent: str, agents_dir: Path) -> dict[str, str]:  # O(f)
    """The `key: value` lines between the first two `---` lines of the agent's file; a missing file is {}."""
    try:  # O(1)
        lines = (Path(agents_dir) / (agent.split(":", 1)[-1] + ".md")).read_text(encoding="utf-8").splitlines()  # O(file)
    except OSError:  # O(1)
        return {}  # O(1)
    if not lines or lines[0].strip() != "---":  # O(1)
        return {}  # O(1)
    out: dict[str, str] = {}  # O(1)
    for line in lines[1:]:  # O(f)
        if line.strip() == "---":  # O(1)
            break  # O(1)
        key, sep, value = line.partition(":")  # O(1)
        if sep and not line[:1].isspace():  # nested keys (experimental: cacheTtl) are skipped | O(1)
            out[key.strip()] = value.strip()  # O(1)
    return out  # O(f)


def launch(role: str, tier: str | None, cfg: dict[str, Any], agents_dir: Path = AGENTS, output: str | None = None, brief: bool = False, web: bool = False) -> dict[str, Any]:  # O(f)
    """The agent, flags and argv of one worker; `output` (an absolute path) is read by the writer and research roles.
    `web` gives the research role WebSearch and WebFetch and is refused for every other role (#1252).
    `brief` makes an implementer a one-turn, pool-less worker with no prime; other roles ignore it."""
    if role not in ROLES:  # O(1)
        raise ValueError("unknown role %s; use %s" % (role, ", ".join(ROLES)))  # O(1)
    if web and role != "research":  # O(1)
        raise ValueError("--web works for the research role only")  # O(1)
    pin = over = None  # the model the flags pin (None leaves it to the agent file) and an effort that replaces the agent file's | O(1)
    if role == "implementer":  # O(1)
        pin = tier or "sonnet"  # O(1)
        names = sorted(set(cfg.get("tiers", {})) | {"sonnet", "haiku", "opus"})  # O(t log t)
        if pin not in names:  # O(t)
            raise ValueError("implementer tier must be " + ", ".join(names[:-1]) + " or " + names[-1])  # O(t)
        agent = routing.tier_agent(cfg, pin)  # O(1)
    elif role == "fixer":  # O(1)
        if tier is not None and tier not in FIXER_AGENTS:  # O(1)
            raise ValueError("fixer tier must be 1, 2, 3, sonnet, sonnet-high or opus")  # O(1)
        agent = FIXER_AGENTS[tier or "sonnet"]  # O(1)
    elif role == "research":  # O(1)
        agent = "superlite:researcher"  # O(1)
        if tier and tier not in RESEARCH_TIERS:  # O(1)
            raise ValueError("research tier must be 1, 2, 3, sonnet, sonnet-high or opus")  # O(1)
        pin, over = RESEARCH_TIERS[tier or "sonnet"]  # researchers default to sonnet | O(1)
    elif role == "writer":  # O(1)
        if not output:  # O(1)
            raise ValueError("writer needs an output file (the brief's Output: line)")  # O(1)
        if tier is not None and tier not in ("sonnet", "opus", "haiku"):  # O(1)
            raise ValueError("writer tier must be sonnet, opus or haiku")  # O(1)
        agent = "superlite:writer"  # O(1)
        pin = tier or "sonnet"  # O(1)
    elif role == "checker":  # O(1)
        if tier is not None:  # O(1)
            raise ValueError(NO_TIER % "checker")  # O(1)
        agent = "superlite:checker"  # O(1)
    else:  # O(1)
        if tier is not None:  # O(1)
            raise ValueError(NO_TIER % role)  # O(1)
        agent = REVIEWERS[role]  # O(1)
    fm = frontmatter(agent, agents_dir)  # O(f)
    effort = (over if role == "research" else None) or fm.get("effort") or None  # O(1)
    argv = ["--agent", agent] + (["--model", pin] if pin else []) + (["--effort", effort] if effort else []) + (research_tail(output, web) if role == "research" else TAIL)  # O(1)
    if role == "writer":  # only the one output file is writable; every other write is a dialog the fleet hook refuses | O(1)
        assert output is not None  # the writer branch above refused a missing output | O(1)
        argv = argv[:-len(TAIL)] + ["--permission-mode", "default", "--allowedTools", "Edit(/" + Path(output).as_posix() + ")",  # O(1)
                                    "--disallowedTools", "AskUserQuestion", "Bash", "NotebookEdit"]
    solo = brief and role == "implementer"  # O(1)
    one_turn = role != "implementer" or solo  # O(1)
    return {"role": role, "agent": agent, "model": pin or fm.get("model") or None, "effort": effort, "argv": argv,  # O(1)
            "prime": role == "implementer" and not solo, "pool": role == "implementer" and not solo, "one_turn": one_turn}


def skills_read(argv: list[str], skills: str | Path | None = None, project: str | Path | None = None) -> list[str]:  # O(n) a copy of argv with the read-only plugin skills rule in its one --allowedTools list (#905)
    folder = (SKILLS if skills is None else Path(skills) if not isinstance(skills, str) else skills)  # O(1)
    base = folder.as_posix() if isinstance(folder, Path) else folder  # O(1)
    rule = "Read(/" + base.rstrip("/") + "/**)"  # O(1)
    out = list(argv)  # O(n)
    if rule in out:  # O(n)
        return out  # O(1)
    if project is not None:  # the project is readable already  # O(len)
        try:  # O(1)
            Path(folder).resolve().relative_to(Path(project).resolve())  # O(len)
            return out  # O(1)
        except ValueError:  # O(1)
            pass  # O(1)
    if "--allowedTools" in out:  # the list ends at the next argument that starts with -- | O(n)
        i = out.index("--allowedTools") + 1  # O(n)
        while i < len(out) and not out[i].startswith("--"):  # O(n)
            i += 1  # O(1)
        out.insert(i, rule)  # O(n)
    elif "--disallowedTools" in out:  # O(n)
        i = out.index("--disallowedTools")  # O(n)
        out[i:i] = ["--allowedTools", rule]  # O(n)
    else:  # O(1)
        out += ["--allowedTools", rule]  # O(1)
    return out  # O(1)


def env(role: str) -> dict[str, str]:  # O(1)
    return {"SUPERLITE_FLEET_ROLE": role, "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION": "0"}  # O(1)


def _rule_words(rule: str) -> list[str]:  # O(r)
    """The words of a `Bash(<p>)` rule's pattern."""
    return rule[len("Bash("):-1].split()  # O(r)


def _matches(tokens: list[str], words: list[str]) -> bool:  # O(t * w)
    """Word-wise match: a last `*` takes zero or more words, an inner `*` one or more, any other token one word by fnmatch, a last token ending in `*` the rest."""
    n, m = len(tokens), len(words)  # O(1)
    memo: dict[tuple[int, int], bool] = {}  # O(1)
    rows: dict[int, list[bool]] = {}  # O(1)

    def match(t: int, w: int) -> bool:  # O(w)
        if t == n:  # O(1)
            return w == m  # O(1)
        if (t, w) in memo:  # O(1)
            return memo[t, w]  # O(1)
        tok = tokens[t]  # O(1)
        if tok == "*":  # O(w)
            if t == n - 1:  # O(1)
                res = True  # O(1)
            else:  # O(w)
                if t not in rows:  # O(w) one row per inner `*`: row[w] = a word at w or later is followed by a match of the rest
                    row = [False] * (m + 2)  # O(w)
                    for i in range(m - 1, -1, -1):  # O(w)
                        row[i] = match(t + 1, i + 1) or row[i + 1]  # O(1)
                    rows[t] = row  # O(1)
                res = rows[t][w]  # O(1)
        elif w >= m or not fnmatch.fnmatchcase(words[w], tok):  # O(1)
            res = False  # O(1)
        elif t == n - 1 and tok.endswith("*"):  # O(1)
            res = True  # O(1)
        else:  # O(1)
            res = match(t + 1, w + 1)  # O(1)
        memo[t, w] = res  # O(1)
        return res  # O(1)

    return match(0, 0)  # O(t * w)


def _seg_text(seg: Segment) -> str:  # O(w)
    """The refused segment as text: the subshell, the words, then each redirect as `<op> <target>`."""
    parts = (["(%s)" % seg.subshell] if seg.subshell is not None else []) + list(seg.words)  # O(w)
    return " ".join(parts + ["%s %s" % (r.op, r.target) for r in seg.redirects])  # O(w)


def _redirect_ok(r: Redirect) -> bool:  # O(1)
    """Whether a redirect only discards output, duplicates an fd or reads a file."""
    if r.op in (">", ">>", ">|", "&>", "&>>"):  # O(1)
        return r.target == "/dev/null"  # O(1)
    if r.op in (">&", "<&"):  # O(1)
        return r.target == "-" or r.target.isdigit()  # O(1)
    return r.op == "<" and "$" not in r.target and "`" not in r.target  # O(1)


def _spell_deny_flags(words: list[str]) -> list[str]:  # O(w * rules)
    """The words with each abbreviated deny flag spelled out: git takes unambiguous long-option prefixes (`--ap` is `--apply`)."""
    flags = [t[:-1] for rule in RESEARCH_DENY for t in _rule_words(rule) if t.startswith("--") and t.endswith("*")]  # O(rules)
    out = []  # O(1)
    for w in words:  # O(w)
        name, eq, rest = w.partition("=")  # O(1)
        full = next((f for f in flags if len(name) >= 4 and f.startswith(name)), None)  # O(rules)
        out.append(full + eq + rest if full else w)  # O(1)
    return out  # O(1)


def _git_glob_before_dashdash(seg: Segment) -> bool:  # O(w)
    """Whether a git segment has an unquoted glob word before its first `--` word (a file named `--output=x` would join the
    arguments); in a gh, grep or find segment every unquoted glob word counts (#1538)."""
    if not seg.words or seg.words[0] not in ("git", "gh", "grep", "find"):  # O(1)
        return False  # O(1)
    for i, w in enumerate(seg.words):  # O(w)
        if w == "--" and seg.words[0] == "git" and seg.words[1:2] != ["grep"]:  # O(1)
            return False  # O(1)
        if i < len(seg.globs) and seg.globs[i] == "g":  # O(1)
            return True  # O(1)
    return False  # O(1)


def _git_apply_option_off_list(words: list[str]) -> bool:  # O(w)
    """Whether a `git apply` word before the first `--` is an option off GIT_APPLY_READ_ONLY (exact words, no abbreviations or clusters)."""
    for w in words[2:]:  # O(w)
        if w == "--":  # O(1)
            return False  # O(1)
        if not w.startswith("-"):  # O(1)
            continue  # O(1)
        if w in GIT_APPLY_READ_ONLY or (w[:2] in ("-p", "-C") and w[2:].isdigit() and w[2:].isascii()):  # O(1)
            continue  # O(1)
        name, eq, value = w.partition("=")  # O(1)
        if eq and value and name in ("--whitespace", "--include", "--exclude", "--directory"):  # O(1)
            continue  # O(1)
        return True  # O(1)
    return False  # O(1)


def _short_has(w: str, letters: str, takes: str = "") -> bool:  # O(len)
    """Whether a single-dash option word (a cluster such as `-nO`) holds one of `letters` before a letter of `takes`, whose attached value ends the scan."""
    if not w.startswith("-") or w.startswith("--"):  # O(1)
        return False  # O(1)
    for c in w[1:]:  # O(len)
        if c in letters:  # O(1)
            return True  # O(1)
        if c in takes:  # O(1)
            return False  # O(1)
    return False  # O(1)


def _long_is(w: str, names: tuple[str, ...]) -> bool:  # O(names)
    """Whether a `--name[=value]` word spells one of `names` or an abbreviation of it."""
    name = w.partition("=")[0]  # O(len)
    return w.startswith("--") and len(name) > 2 and any(n.startswith(name) for n in names)  # O(names)


def _gh_api_writes(words: list[str]) -> bool:  # O(w)
    """Whether a `gh api` call is anything but a GET: a method other than GET, or a field or input option in any spelling."""
    for i, w in enumerate(words[2:], 2):  # O(w)
        name, eq, value = w.partition("=")  # O(1)
        if name in GH_API_WRITE:  # O(1)
            return True  # O(1)
        if name == "--method":  # O(1)
            method = value if eq else (words[i + 1] if i + 1 < len(words) else "")  # O(1)
            if method != "GET":  # O(1)
                return True  # O(1)
        elif w.startswith("-") and not w.startswith("--"):  # a short cluster: -i is the one boolean, X takes the rest or the next word | O(len)
            for j, c in enumerate(w[1:], 1):  # O(len)
                if c in "fF":  # O(1)
                    return True  # O(1)
                if c == "X":  # O(1)
                    rest = w[j + 1:].lstrip("=")  # O(len)
                    if (rest or (words[i + 1] if i + 1 < len(words) else "")) != "GET":  # O(1)
                        return True  # O(1)
                    break  # O(1)
                if c in "Hpqt":  # the rest of the word is the value | O(1)
                    break  # O(1)
    return False  # O(1)


def _read_refusal(words: list[str]) -> str | None:  # O(w)
    """Why a gh, grep, git grep or find segment reaches past the read-only forms, else None."""
    head = words[:2]  # O(1)
    if words[0] == "gh" and any(w == "--web" or w.startswith("--web=") or _short_has(w, "w", "qtRLBHsSaAlmbX") for w in words):  # O(w)
        return "gh opens a browser"  # O(1)
    if head == ["gh", "api"]:  # O(1)
        return "gh api writes" if _gh_api_writes(words) else None  # O(w)
    if words[0] == "grep" or head == ["git", "grep"]:  # O(1)
        bad, letters, takes = (GREP_WRITE, "Q", "efmABCdD") if words[0] == "grep" else (GIT_GREP_WRITE, "O", "efmABC")  # O(1)
        for w in words[1:]:  # O(w)
            if w == "--":  # O(1)
                break  # O(1)
            if _long_is(w, bad) or _short_has(w, letters, takes):  # O(1)
                return "%s option off the read-only list" % " ".join(head if words[0] == "git" else head[:1])  # O(1)
        return None  # O(1)
    if words[0] == "find" and any(w in FIND_ACTIONS for w in words):  # O(w)
        return "find action off the read-only list"  # O(1)
    return None  # O(1)


def research_bash_refusal(command: str) -> str | None:  # O(n * rules)
    """None when every simple command of `command` is on RESEARCH_BASH, else why the first refused one is not."""
    import guard_lex  # O(1)
    try:  # O(1)
        segs = guard_lex.split(command)  # O(n)
    except Exception as e:  # O(1)
        return "could not read the command (%s)" % type(e).__name__  # O(1)
    for seg in segs:  # O(n)
        why = None  # O(1)
        if seg.subshell is not None:  # O(1)
            why = "runs a subshell"  # O(1)
        elif seg.bodies:  # O(1)
            why = "runs a substitution"  # O(1)
        elif any(seg.dyn) or _git_glob_before_dashdash(seg):  # O(w)
            why = "expands a value"  # O(w)
        elif any(r.op in ("<<", "<<-", "<<<") for r in seg.redirects):  # O(1)
            why = "reads a heredoc or here-string"  # O(1)
        elif not all(_redirect_ok(r) for r in seg.redirects):  # O(1)
            why = "redirects into a file"  # O(1)
        elif not seg.words:  # O(1)
            continue  # O(1)
        else:  # O(rules * w)
            deny_words = _spell_deny_flags(seg.words)  # O(w * rules)
            for rule in RESEARCH_DENY:  # O(rules)
                if _matches(_rule_words(rule), deny_words):  # O(w)
                    why = RESEARCH_DENY_WHY[rule]  # O(1)
                    break  # O(1)
            else:  # O(rules * w)
                if seg.words[:2] == ["git", "apply"] and _git_apply_option_off_list(seg.words):  # O(w)
                    why = "git apply option off the read-only list"  # O(1)
                elif not any(_matches(_rule_words(rule), seg.words) for rule in RESEARCH_BASH + RESEARCH_READ):  # O(rules * w)
                    why = "not on the allowlist"  # O(1)
                else:  # O(w)
                    why = _read_refusal(seg.words)  # O(w)
        if why:  # O(1)
            return "%s: %s" % (why, _seg_text(seg))  # O(w)
    return None  # O(1)


def _research_write(data: Mapping[str, object], tool: str) -> tuple[int, str]:  # O(n)
    """(0, "") when the in-process researcher's Write or Edit targets the Output file of its launch prompt, else (2, why) (#1538)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import research_inproc  # O(1)
    ti = data.get("tool_input")  # O(1)
    target = ti.get("file_path") if isinstance(ti, dict) else None  # O(1)
    out = research_inproc.inproc_output(data)  # O(transcript)
    tail = "A refused call is an answer: say what you could not do and never retry it another way."  # O(1)
    if out is None:  # O(1)
        why = "The researcher has no `Output:` line (`Output: <abs path>`) in its launch prompt, so it may write no file."  # O(1)
    else:  # O(1)
        why = "Its one writable file is the `Output:` file: %s." % out  # O(1)
        if isinstance(target, str) and os.path.isabs(target):  # O(1)
            real, real_out = os.path.realpath(target), os.path.realpath(out)  # O(depth)
            if real == real_out and ".git" not in [x.casefold() for x in Path(real).parts]:  # O(depth)
                return 0, ""  # O(1)
    return 2, "\n".join(["Blocked: the researcher writes only its brief's `Output:` file (hooks/researcher-bash, #1538): %s %s." % (tool, target), why, tail])  # O(1)


def research_hook(text: str, env: Mapping[str, str] | None = None) -> tuple[int, str]:  # O(n)
    """(2, message) when the payload is a refused call of the researcher, else (0, ""): a Bash command off the allowlist, a Write or Edit
    off the Output file, or NotebookEdit, when `env` (default os.environ) is not a fleet research worker's (#1252, #1538).
    Web tools pass."""
    import json  # O(1)
    env = os.environ if env is None else env  # O(1)
    try:  # O(1)
        data = json.loads(text)  # O(n)
    except ValueError:  # O(1)
        return 0, ""  # O(1)
    if not isinstance(data, dict) or data.get("agent_type") != RESEARCH_AGENT:  # O(1)
        return 0, ""  # O(1)
    tool: object = data.get("tool_name")  # O(1)
    fleet = env.get("SUPERLITE_FLEET_ROLE") == "research"  # O(1)
    if tool in ("Write", "Edit") and not fleet:  # O(n)
        return _research_write(data, str(tool))  # O(n)
    if tool in RESEARCH_GATED and tool not in WEB_TOOLS and not fleet:  # O(1)
        return 2, "\n".join([  # O(1)
            "Blocked: NotebookEdit is refused for the researcher outside a fleet research worker (hooks/researcher-bash, #1252): %s." % tool,
            "Only NotebookEdit is refused: the researcher may still write its brief's `Output:` file and use WebSearch and WebFetch.",
            "A refused call is an answer: say what you could not do and never retry it another way."])
    if tool != "Bash":  # O(1)
        return 0, ""  # O(1)
    tool_input = data.get("tool_input")  # O(1)
    command = tool_input.get("command") if isinstance(tool_input, dict) else None  # O(1)
    if not isinstance(command, str):  # O(1)
        return 0, ""  # O(1)
    why = research_bash_refusal(command)  # O(n)
    if why is None:  # O(1)
        return 0, ""  # O(1)
    names = ", ".join(r[len("Bash("):-len(" *)")] for r in RESEARCH_BASE + RESEARCH_READ)  # O(rules)
    opts = ", ".join(o.replace("*", "<dir>") for o in GIT_OPTS[:-1]) + " or " + GIT_OPTS[-1].replace("*", "<dir>")  # O(1)
    return 2, "\n".join([  # O(1)
        "Blocked: the researcher runs only read-only commands (hooks/researcher-bash, #987): %s." % why,
        "Allowed, alone or joined by &&, ||, ;, & or |: %s; before a git subcommand other than apply --check and grep one of %s; never --output; git apply --check "
        "only with read-only options (no --apply, --no-check, --build-fake-ancestor, --3way or --reject); gh never with --web or -w; "
        "gh api only as a GET (no -X or --method other than GET, no -f, -F, --field, --raw-field or --input); grep without --filter, "
        "--save-config, --pager, --view, -Q or --query; git grep without -O; find without actions (-exec, -execdir, -ok, -okdir, -delete, "
        "-fprint, -fprint0, -fprintf, -fls); no $(...), backticks, <(...), variables, subshells, heredocs or redirects "
        "into a file (2>/dev/null, 2>&1 and < file are fine)." % (names, opts),
        "A refused command is an answer: say what you could not check and never retry it another way."])


def main(argv: list[str]) -> int:  # O(n)
    if argv != ["research-bash"]:  # O(1)
        print("usage: fleet_roles.py research-bash (hook payload on stdin)", file=sys.stderr)  # O(1)
        return 2  # O(1)
    code, msg = research_hook(sys.stdin.read())  # O(n)
    if msg:  # O(1)
        print(msg, file=sys.stderr)  # O(1)
    return code  # O(1)


OUTPUT_LABEL = re.compile(r"^\s*(?:(?:[-*+>]|\d+[.)])\s+)*(?:\*\*|__)?Output(?:\*\*|__)?:(?:\*\*|__)?(.*)$")  # O(1) one Output: label with list marker, bold, quote (#1363)
WEB_ASK = re.compile(r"WebSearch|WebFetch|web research|web search|official docs|official documentation", re.IGNORECASE)  # O(1)
REMOTE_ASK = re.compile(r"(?<![\w./~-])ssh(?![\w-])|\bremote host\b", re.IGNORECASE)  # O(1) a remote read: ssh, not .ssh, sshd or --ssh (#1385)
SHELL_FENCES = ("sh", "bash", "zsh", "shell")  # O(1) fence info strings whose lines are commands with a program-shaped first word (#1610); an empty one needs the word on PATH, console and shell-session take only `$ ` lines
CONSOLE_FENCES = ("console", "shell-session")  # O(1)
SCRIPT_EXT = (".sh", ".bash", ".zsh", ".py", ".rb", ".pl")  # O(1)
RUN_CUE = re.compile(r"\b(?:run|execute|invoke|time|benchmark|measure)\b:?(?:[\s,]*\b(?:it|them|this|that|the|a|with|via|using|through|command|script|and|or)\b){0,2}[\s,]*$", re.IGNORECASE)  # O(1) a lone word counts as a command only right after one of these, two filler words at most
WRITER_CUE = re.compile(RUN_CUE.pattern.replace("(?:run|execute|invoke|time|benchmark|measure)", "(?:run|execute|invoke|time|benchmark|measure|pass|passes|lint)"), re.IGNORECASE)  # O(1) RUN_CUE with pass and lint: a writer brief asks for a lint to pass (#1702)
LIST_GAP = re.compile(r"(?:[\s,]|\band\b|\bor\b)*", re.IGNORECASE)  # O(1) text between two spans of one list
NEGATION = re.compile(r"(?:\b(?:never|not|no)\b|n't)(?:\s+[^\s,]+){0,2}\s*$", re.IGNORECASE)  # O(1) a negation word, then two words at most and no comma, ends the clause before a candidate
_SCRIPT_WORD = r"[\w.~/-]*[\w]\.(?:sh|bash|zsh|py|rb|pl)\b"  # O(1)
RUN_STEP = re.compile(r"\b(?:run|execute|invoke)\s+(?:(?:the|a|each|all)\s+)?(?:(?:(?:test\s+)?script\s+)?(?P<script>" + _SCRIPT_WORD + r")"
                      r"|(?P<opt>[A-Za-z0-9][\w.+-]*\s+--?[A-Za-z][\w-]*)\b"
                      r"|(?:test suite|(?:test )?scripts?|tests?|suite|benchmarks?)(?![\w/-]|\.\w))", re.IGNORECASE)  # O(1) a prose run step: a script, a program with one option, or a test run named in words
_INTERP = r"python3\.\d+|python3|python|node|bun|deno|ruby|perl|bash|zsh|sh"  # O(1)
_TOOLS = r"pytest|make|npm|npx|pnpm|yarn|cargo|go|swift|xcodebuild|tox|uvx|uv|bunx"  # O(1)
_RUNNER = r"(?:" + _INTERP + r"|" + _TOOLS + r")"  # O(1)
TOOL_WORDS = frozenset(_TOOLS.split("|"))  # O(1)
SUBCOMMANDS = frozenset(("test", "build", "run", "check", "lint", "bench", "install"))  # O(1)
BARE_NOUNS = frozenset(("go", "make", "sh", "swift", "uv", "node", "perl", "zsh", "bun"))  # O(1) runner words that are also plain nouns: a bare one is no run step
RUN_RUNNER = re.compile(r"\b(?:run|execute|invoke)\s+(?:the\s+)?(?P<r>" + _RUNNER + r")(?![\w-]|\.\w)", re.IGNORECASE)  # O(1) a prose run step of an interpreter or build or test tool (#1677)
INTERP_SCRIPT = re.compile(r"(?<![\w./~-])(?P<js>(?=(?:node|bun|deno)\b))?(?P<r>" + _INTERP + r")(?:\s+-[\w-]+(?:=\S+)?){0,8}\s+(?!-)(?:" + _SCRIPT_WORD + r"|(?(js)[\w./~-]*\w\.\w+\b|(?!)))", re.IGNORECASE)  # O(1) an interpreter, up to 8 options and a script file (any extension after node, bun or deno), in prose with no cue
PATH_STEP = re.compile(r"\b(?:run|execute|invoke)\s+(?:(?:the|a)\s+)?(?P<p>(?![/~-])[\w.+-]*(?:/[\w.+-]+)+)(?![\w.+/~-])", re.IGNORECASE)  # O(1) a writer brief's prose run step of a relative path with a / (#1702)
BUT_WORD = re.compile(r"\bbut\b", re.IGNORECASE)  # O(1)
NOT_RUNNABLE_FILE = re.compile(r"\w\.(?!(?:sh|bash|zsh|py|rb|pl)$)[A-Za-z][A-Za-z0-9]*$", re.IGNORECASE)  # O(1) a file name ending in an extension that is no script's: tools/pool.md, x.json (#1702)
_NEXT_WORD = re.compile(r"\s+(\S+)")  # O(1)
_WS = re.compile(r"\s+")  # O(1)
_FILE_WORD = re.compile(r"[\w.~/-]*\w\.\w+")  # O(1) a file name with an extension
_OPTION = re.compile(r"--?[A-Za-z][\w-]*(?:=\S+)?")  # O(1)
_PATHISH = re.compile(r"(?=[^\s]*[/.])[\w.~/+-]+")  # O(1) a path or dotted name
PLACEHOLDER = re.compile(r"<[A-Za-z][\w.:/-]*(?: [\w.:/-]+)*>")  # O(1) <sha>, <abs file> and the like
CLAUSE_END = re.compile(r"[.;!?](?=\s|$)")  # O(1)
CMD_CAP = 5  # O(1) commands listed in one warning
_TICKS = re.compile(r"`+")  # O(1)
_SHAPE = re.compile(r"[A-Za-z0-9][\w.+-]*")  # O(1) the first word of a command
UDID_RE = re.compile(r"\b[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\b")  # O(1) a simulator UDID is upper case
BRIEF_RULES = (
    "brief rules (#1363): the brief file lies in the project, the run folder or the plugin skills folder; it names no existing path outside them, "
    "except in a fenced code block, on a line that starts with \"Do not touch:\" or \"Off-limits:\", in the copied standing note or as a shared "
    "machine-wide path the lead brief lists; it never names the worker's report file (<run folder>/fleet/reports/<label>.md or .json); a writer's "
    "or research worker's one writable file is the brief's Output: <file> line, inside the project or the run folder, fixed when the worker is "
    "spawned; a research worker has WebSearch and WebFetch only when spawned with --web.")  # O(1)


def output_line(text: str) -> tuple[str | None, str | None]:  # O(n)
    """The brief's first `Output:` line as (path, None), (None, the bad line) when it names no path, (None, None) without a label (#1363)."""
    for line in text.splitlines():  # O(n)
        m = OUTPUT_LABEL.match(line)  # O(line)
        if not m:  # O(1)
            continue  # O(1)
        rest: str = m.group(1).strip()  # O(1)
        if rest[:1] in ("`", '"', "'"):  # O(1)
            tok = rest[1:].split(rest[0], 1)[0].strip()  # O(1)
        else:  # O(1)
            tok = (rest.split() or [""])[0]  # O(1)
        tok = tok.rstrip(".,;:")  # O(1)
        if tok and (("/" in tok and not tok.endswith("/")) or re.search(r"\w\.\w", tok)):  # O(1)
            return tok, None  # O(1)
        return None, line.strip()  # O(1)
    return None, None  # O(1)


def argv_rules(argv: list[str]) -> tuple[str | None, bool]:  # O(argv)
    """(the one Edit path, whether WebSearch is allowed) read from the tokens after each --allowedTools (#1363)."""
    path, web, on = None, False, False  # O(1)
    for tok in argv:  # O(argv)
        if tok == "--allowedTools":  # O(1)
            on = True  # O(1)
        elif tok.startswith("--"):  # O(1)
            on = False  # O(1)
        elif on:  # O(1)
            if tok.startswith("Edit(/") and tok.endswith(")") and path is None:  # O(1)
                path = tok[6:-1]  # O(1)
            web = web or tok == "WebSearch"  # O(1)
    return path, web  # O(1)


def _udids(text: str) -> list[str]:  # O(n)
    return list(dict.fromkeys(UDID_RE.findall(text)))  # O(n) first-seen, deduplicated


def _is_script(word: str) -> bool:  # O(1)
    if word.lower().endswith(SCRIPT_EXT) and not word.startswith("-"):  # O(1)
        return True  # O(1)
    if word.startswith(("/", "~/")):  # O(1)
        p = os.path.expanduser(word)  # O(1)
        return os.path.isfile(p) and os.access(p, os.X_OK)  # O(1)
    return False  # O(1)


def _spans(line: str) -> list[tuple[int, int, int, int]]:  # O(n)
    """Code spans of LINE as (start, content start, content end, end): a backtick run pairs with the next run of the same width, an unpaired run is text."""
    runs = [(m.start(), m.end()) for m in _TICKS.finditer(line)]  # O(n)
    nxt: list[int] = [-1] * len(runs)  # O(runs)
    last: dict[int, int] = {}  # O(1)
    for i in range(len(runs) - 1, -1, -1):  # O(runs)
        w = runs[i][1] - runs[i][0]  # O(1)
        nxt[i] = last.get(w, -1)  # O(1)
        last[w] = i  # O(1)
    out: list[tuple[int, int, int, int]] = []  # O(1)
    i = 0  # O(1)
    while i < len(runs):  # O(runs)
        j = nxt[i]  # O(1)
        if j < 0:  # O(1)
            i += 1  # O(1)
            continue  # O(1)
        out.append((runs[i][0], runs[i][1], runs[j][0], runs[j][1]))  # O(1)
        i = j + 1  # O(1)
    return out  # O(runs)


def _runner_text(line: str, runner: str, end: int) -> str:  # O(1)
    """RUNNER and the words after it that belong to the command: options, paths, placeholders, a module after -m, one subcommand of a build or test tool (#1677)."""
    parts, pos, first, after_m = [runner], end, True, False  # O(1)
    for _ in range(40):  # O(1)
        nw = _NEXT_WORD.match(line, pos)  # O(1)
        if not nw:  # O(1)
            break  # O(1)
        ph = PLACEHOLDER.match(line, nw.start(1))  # O(1)
        if ph:  # O(1)
            parts.append(ph.group(0))  # O(1)
            pos, first, after_m = ph.end(), False, False  # O(1)
            continue  # O(1)
        w = nw.group(1)  # O(1)
        core = w.rstrip(".,;:")  # O(1)
        if not core:  # O(1)
            break  # O(1)
        if after_m and re.fullmatch(r"[\w.]+", core):  # O(1)
            pass  # O(1)
        elif _OPTION.fullmatch(core):  # O(1)
            pass  # O(1)
        elif _PATHISH.fullmatch(core) and not core.startswith("-"):  # O(1) a path or dotted name counts wherever it stands
            pass  # O(1)
        elif first and runner.lower() in TOOL_WORDS and core.lower() in SUBCOMMANDS:  # O(1)
            pass  # O(1)
        else:  # O(1)
            break  # O(1)
        parts.append(core)  # O(1)
        pos, first, after_m = nw.end(1) - (len(w) - len(core)), False, core == "-m"  # O(1)
        if core != w:  # O(1)
            break  # O(1)
    return " ".join(parts)  # O(1)


def _prose_runs(line: str, skip: frozenset[int] = frozenset(), interp: bool = True) -> list[tuple[int, str]]:  # O(line)
    """(position, command) of the prose run steps of LINE, a code-span-blanked line, leaving out runners at SKIP (#1677)."""
    out: list[tuple[int, str]] = []  # O(1)
    for m in RUN_RUNNER.finditer(line):  # O(line)
        if m.start() in skip:  # O(1)
            continue  # O(1)
        text = _runner_text(line, m.group("r"), m.end())  # O(1)
        if " " not in text and m.group("r").lower() in BARE_NOUNS:  # O(1)
            continue  # O(1)
        out.append((m.start(), text))  # O(1)
    for m in INTERP_SCRIPT.finditer(line) if interp else ():  # O(line)
        out.append((m.start(), _runner_text(line, m.group("r"), m.end("r"))))  # O(1)
    return out  # O(line)


def _scan(text: str, strict: bool, writer: bool = False) -> list[str]:  # O(n)
    """Commands named in TEXT, first-seen. STRICT applies the program, run-cue and negation filters; without it every span, fence line and run step counts.
    WRITER (with STRICT) keeps only the commands the text asks its worker to run: no fence lines, a span needs WRITER_CUE and no negation before the cue, no bare interpreter and script, no PATH lookup, and a relative path after a run verb counts (#1702)."""
    cue_re = WRITER_CUE if writer else RUN_CUE  # O(1)
    known: dict[str, bool] = {}  # O(1)

    def first_ok(word: str, need_path: bool) -> bool:  # O(1)
        if _is_script(word):  # O(1)
            return True  # O(1)
        if not _SHAPE.fullmatch(word):  # O(1)
            return False  # O(1)
        if not need_path:  # O(1)
            return True  # O(1)
        if word not in known:  # O(1)
            known[word] = shutil.which(word) is not None  # O(path)
        return known[word]  # O(1)

    found: list[str] = []  # O(1)
    fence: tuple[str, int, str | None] | None = None  # O(1) fence character, its length, how its lines count: path, shape, dollar or None
    for line in text.splitlines():  # O(n)
        st = line.strip()  # O(1)
        if fence is not None:  # O(1)
            if len(st) >= fence[1] and not st.strip(fence[0]):  # O(line) a closing fence is fence characters only, at least as many as the opening one
                fence = None  # O(1)
                continue  # O(1)
            if writer:  # O(1)
                continue  # O(1)
            mode = fence[2] if strict else "shape"  # O(1)
            if mode is None or not st or st.startswith("#"):  # O(1)
                continue  # O(1)
            dollar = st.startswith("$ ")  # O(1)
            if mode == "dollar" and not dollar:  # O(1)
                continue  # O(1)
            cmd = st[2:].strip() if dollar else st  # O(1)
            words = cmd.split(None, 1)  # O(line)
            if words and (not strict or first_ok(words[0], mode == "path")):  # O(1)
                found.append(cmd)  # O(1)
            continue  # O(1)
        if st.startswith(("```", "~~~")):  # O(1)
            n = len(st) - len(st.lstrip(st[0]))  # O(1)
            if st[0] == "~" or "`" not in st[n:]:  # O(1) a backtick fence's info string holds no backtick
                info = (st[n:].split() or [""])[0].lower()  # O(1)
                fence = (st[0], n, "path" if info == "" else "shape" if info in SHELL_FENCES else "dollar" if info in CONSOLE_FENCES else None)  # O(1)
                continue  # O(1)
        ends = [m.end() for m in CLAUSE_END.finditer(line)]  # O(line)

        def clause(pos: int, ends: list[int] = ends, line: str = line) -> str:  # O(1) the text before POS back to the last sentence end, 200 characters at most
            i = bisect.bisect_right(ends, pos)  # O(log line)
            return line[max(ends[i - 1] if i else 0, pos - 200):pos]  # O(1)

        hits: list[tuple[int, str]] = []  # O(1)
        spans = _spans(line)  # O(line)
        prev_end, verdict = None, (False, False)  # O(1)
        for start, cs, ce, _end in spans:  # O(spans)
            content = line[cs:ce].strip()  # O(span)
            words = content.split(None, 1)  # O(span)
            if not words:  # O(1)
                continue  # O(1)
            if strict:  # O(1)
                if prev_end is not None and LIST_GAP.fullmatch(line, prev_end, start):  # O(gap)
                    cue, neg = verdict  # O(1) a span list shares one verdict
                else:  # O(1)
                    c = clause(start)  # O(1)
                    if writer:  # O(1) a `but` followed by a new cue starts a new run clause: a negation before it is not this clause's
                        buts = list(BUT_WORD.finditer(c))  # O(1)
                        if buts and cue_re.search(c[buts[-1].end():]):  # O(1)
                            c = c[buts[-1].end():]  # O(1)
                    bare = re.sub(r"`[^`]*`", "", c)  # O(1) earlier spans of a list drop out
                    found_cue = cue_re.search(c if writer else bare)  # O(1) a writer cue sits right before the span: an earlier span between cue and this one makes it an argument
                    cue_text = c  # O(1) the text found_cue's offsets index
                    if writer and found_cue is None:  # O(1) a cue before file-name spans only: `Lint `docs/a.md` with `scripts/x``
                        found_cue, cue_text = cue_re.search(bare), bare  # O(1)
                        if found_cue is not None:  # O(1)
                            removed = 0  # O(1)
                            for sm in re.finditer(r"`[^`]*`", c):  # O(1)
                                words_sm = sm.group()[1:-1].split(None, 1)  # O(1)
                                if sm.start() - removed >= found_cue.start() and not (words_sm and NOT_RUNNABLE_FILE.search(words_sm[0].rsplit("/", 1)[-1])):  # O(1)
                                    found_cue = None  # O(1)
                                    break  # O(1)
                                removed += sm.end() - sm.start()  # O(1)
                    cue = found_cue is not None  # O(1)
                    neg = NEGATION.search(re.sub(r"`[^`]*`(?:\s*(?:,|\band\b|\bor\b))*\s*", "", c)) is not None  # O(1)
                    if writer and found_cue:  # O(1) `Do not lint it with`
                        neg = neg or NEGATION.search(re.sub(r"`[^`]*`", "", cue_text[:found_cue.start()])) is not None  # O(1)
                verdict, prev_end = (cue, neg), _end  # O(1)
                if writer:  # O(1)
                    if cue and not neg and not words[0].startswith("-") and not NOT_RUNNABLE_FILE.search(words[0].rsplit("/", 1)[-1]):  # O(1) a file name with a non-script extension is an argument, no command
                        hits.append((start, content))  # O(1)
                    continue  # O(1)
                if not neg and INTERP_SCRIPT.match(content):  # O(1) an interpreter and a script file count with no cue and no PATH lookup
                    hits.append((start, content))  # O(1)
                    continue  # O(1)
                if words[0].lower() == "ssh" and len(words) > 1 and words[1].split(None, 1)[0].lower().rstrip(".,;:)") in SSH_NOUNS:  # O(1) `ssh output` names a category
                    continue  # O(1)
                if (len(words) == 1 and not cue) or neg or not first_ok(words[0], not cue):  # O(1)
                    continue  # O(1)
            hits.append((start, content))  # O(1)
        blank, prev = [], 0  # O(1)
        for start, _cs, _ce, end in spans:  # O(spans)
            blank += [line[prev:start], " " * (end - start)]  # O(span)
            prev = end  # O(1)
        blank.append(line[prev:])  # O(1)
        prose = "".join(blank)  # O(line)
        taken = set()  # O(1)

        def negated(pos: int, clause: Callable[[int], str] = clause) -> bool:  # O(1) a negation before POS, or before the run cue within three words of it
            c = clause(pos)  # O(1)
            cue = RUN_CUE.search(c)  # O(1)
            return NEGATION.search(c) is not None or (cue is not None and NEGATION.search(c[:cue.start()]) is not None)  # O(1)

        by_start = {sp[0]: sp for sp in spans}  # O(spans)
        paired: set[int] = set()  # O(1)
        blocked: set[int] = set()  # O(1) writer: run verbs whose prose runner is no command: a code span between verb and runner, or the runner is only a path's first directory
        for m in RUN_RUNNER.finditer(prose) if writer else ():  # O(line)
            end = m.end("r")  # O(1)
            if "`" in line[m.start():m.start("r")] or (end < len(prose) and not prose[end].isspace() and prose[end] not in ".,;:!?)"):  # O(1)
                blocked.add(m.start())  # O(1)
        for m in RUN_RUNNER.finditer(prose):  # O(line)
            if m.start() in blocked:  # O(1)
                continue  # O(1)
            if not re.fullmatch(_INTERP, m.group("r"), re.IGNORECASE):  # O(1)
                continue  # O(1)
            gap = _WS.match(line, m.end())  # O(1)
            sp = by_start.get(gap.end()) if gap else None  # O(1)
            file = line[sp[1]:sp[2]].strip().split(None, 1)[:1] if sp else []  # O(span)
            if not file or not _FILE_WORD.fullmatch(file[0]):  # O(1)
                continue  # O(1)
            assert sp is not None  # O(1)
            paired.add(sp[0])  # O(1)
            taken.add(m.start())  # O(1)
            if not strict or not negated(m.start()):  # O(1)
                hits.append((m.start(), m.group("r") + " " + line[sp[1]:sp[2]].strip()))  # O(span)
        if paired:  # O(1)
            hits = [h for h in hits if h[0] not in paired]  # O(h)
        for pos, cmd in _prose_runs(prose, frozenset(taken | blocked), not writer):  # O(line)
            taken.add(pos)  # O(1)
            if not strict or not negated(pos):  # O(1)
                hits.append((pos, cmd))  # O(1)
        for m in RUN_STEP.finditer(prose):  # O(line)
            if writer and (m.start() in blocked or "`" in line[m.start():m.end()]):  # O(1) a code span between the verb and its argument: the argument is not what runs
                continue  # O(1)
            if m.start() not in taken and (not strict or not negated(m.start())):  # O(1)
                hits.append((m.start(), m.group("script") or m.group("opt") or m.group(0)))  # O(1)
                taken.add(m.start())  # O(1)
        for m in PATH_STEP.finditer(prose) if writer else ():  # O(line)
            path = m.group("p").rstrip(".")  # O(1)
            name = path.rsplit("/", 1)[-1]  # O(1)
            if m.start() in taken or negated(m.start()) or ("." in name and not name.lower().endswith(SCRIPT_EXT)):  # O(1)
                continue  # O(1)
            if "`" in line[m.start():m.start("p")]:  # O(gap) a code span between the verb and the path: the path is not what runs
                continue  # O(1)
            hits.append((m.start(), path if path != m.group("p") else _runner_text(line, path, m.end("p"))))  # O(1) a trailing period ends the command; LINE, not PROSE, so a code span ends the arguments
        found += [c for _, c in sorted(hits)]  # O(h log h)
    return list(dict.fromkeys(found))  # O(n)


def brief_commands(text: str) -> list[str]:  # O(n)
    """The commands a brief names: backticked spans, shell fence lines and prose run steps, first-seen, negated ones left out (#1610)."""
    return _scan(text, True)  # O(n)


def writer_commands(text: str) -> list[str]:  # O(n)
    """The commands a writer brief asks its worker to run, first-seen; a writer brief quotes commands as file content, so a span needs a run, pass or lint cue (#1702)."""
    return _scan(text, True, True)  # O(n)


def _note_commands(sd: Path, writer: bool = False) -> set[str]:  # O(file)
    """Every span, fence line and run step of the standing note and the worker-rule sentences, each note joined into one line (#1610); WRITER adds the path steps only a writer brief counts (#1702)."""
    import findings  # O(1)
    notes = [" ".join(s.strip() for s in findings.standing_note(sd))] + findings.worker_rules(sd)  # O(file)
    return {c for n in notes for c in _scan(n, False) + (writer_commands(n) if writer else [])}  # O(file)


def fleet_research_refusal(command: str) -> str | None:  # O(n * rules)
    """research_bash_refusal, and also a refusal for a command only the hook allows: a fleet worker's flags hold RESEARCH_BASH alone."""
    why = research_bash_refusal(command)  # O(n * rules)
    if why:  # O(1)
        return why  # O(1)
    import guard_lex  # O(1)
    for seg in guard_lex.split(command):  # O(n)
        if seg.words and not any(_matches(_rule_words(rule), seg.words) for rule in RESEARCH_BASH):  # O(rules * w)
            return "not on a fleet worker's allowlist: " + _seg_text(seg)  # O(w)
    return None  # O(1)


_ASK_BEFORE = frozenset(("run", "use", "using", "via", "over", "through", "with", "execute", "invoke", "then", "after", "please", "first"))  # O(1) words before ssh that make it an instruction
SSH_NOUNS = frozenset(("output outputs session sessions call calls command commands key keys config connection connections access traffic tunnel tunnels "
                       "server client agent port result results log logs read reads category categories usage error errors transcript transcripts "
                       "is was are were has had only as also").split())  # O(1) words after ssh that make it a noun
LIST_CONJ = frozenset(("and", "or", "nor", "plus"))  # O(1) a list word after ssh is no host
_HOSTISH = re.compile(r"[^\s]*[@\d.][^\s]*|<[A-Za-z][^>]*>|-\S*")  # O(1)
_LIST_START = re.compile(r"\s*(?:(?:[-*+>]|\d+[.)])\s+)*(?:\$\s+)?")  # O(1)


def _ssh_counts(line: str, m: re.Match[str], in_shell: bool) -> bool:  # O(1)
    s, e = m.start(), m.end()  # O(1)
    win = line[max(0, s - 200):s]  # O(1)
    ends = [x.end() for x in CLAUSE_END.finditer(win)]  # O(1)
    if NEGATION.search(win[ends[-1]:] if ends else win):  # O(1)
        return False  # O(1)
    if line.startswith("://", e):  # O(1)
        return True  # O(1)
    at_line = s <= 12 and _LIST_START.fullmatch(line, 0, s) is not None  # O(1) a list marker, `$ ` and spaces fit in 12 characters
    if in_shell and at_line:  # O(1)
        return True  # O(1)
    pre = line[max(0, s - 40):s].rstrip(" \t`")  # O(1)
    if re.split(r"[\s`(]+", pre)[-1].lower() in _ASK_BEFORE:  # O(1)
        return True  # O(1)
    nxt = _NEXT_WORD.match(line, e) if line[e:e + 1].isspace() else None  # O(1)
    w = nxt.group(1) if nxt else ""  # O(1)
    if w.lower() in ("into", "to", "onto"):  # O(1)
        return True  # O(1)
    if w.lower().rstrip(".,;:)`") in SSH_NOUNS:  # O(1)
        return False  # O(1)
    if s > 0 and line[s - 1] == "`":  # O(1)
        close = line.find("`", e, e + 400)  # O(1)
        if close > 0 and len(line[s:close].split()) >= 2:  # O(1)
            return True  # O(1)
    if not w:  # O(1)
        return False  # O(1)
    if _HOSTISH.fullmatch(w.rstrip(".,;:)")):  # O(1)
        return True  # O(1)
    sentence = at_line or re.search(r"[.;!?:]\s+$", line[max(0, s - 3):s]) is not None  # O(1)
    return sentence and not w.endswith(":") and w.lower().rstrip(".,;:)`") not in LIST_CONJ  # O(1)


def remote_ask(text: str) -> str | None:  # O(n)
    """The matched text of the first remote-read request: ssh used as an instruction, or `remote host`; ssh as a noun in a list or category does not count (#1677)."""
    fence: str | None = None  # O(1)
    for line in text.splitlines():  # O(n)
        st = line.strip()  # O(1)
        if st.startswith(("```", "~~~")):  # O(1)
            fence = None if fence is not None else (st.lstrip(st[0]).split() or [""])[0].lower()  # O(1)
            continue  # O(1)
        in_shell = fence is not None and (fence == "" or fence in SHELL_FENCES)  # O(1)
        for m in REMOTE_ASK.finditer(line):  # O(line)
            if m.group(0).lower() != "ssh" or _ssh_counts(line, m, in_shell):  # O(1)
                return m.group(0)  # O(1)
    return None  # O(n)


def brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str]:  # O(n)
    """Warnings and notes for a brief that asks for what its worker lacks (#1363)."""
    out = []  # O(1)
    m = WEB_ASK.search(text) if role == "research" and not web else None  # O(n)
    if m:  # O(1)
        out.append(f"warning: the brief asks for web access ('{m.group(0)}') but the research worker has no WebSearch or WebFetch; spawn it with --web (#1363)")  # O(1)
    ids = _udids(text) if role == "checker" else []  # O(n)
    if ids:  # O(1)
        out.append(f"note: the brief names simulator {', '.join(ids)}; informational only, no brief wording turns it off: a checker uses only its own "
                   "sl-check-<ROOT folder name> simulator, never one with another name (agents/checker.md, Simulators), so a brief can ask for "
                   "a device type, launch arguments or a URL, not that device or its state; the checker names the device it used on its "
                   "report's first line (#1363)")  # O(1)
    rm = remote_ask(text) if role in ("research", "checker") else None  # O(n)
    if rm:  # O(1)
        out.append(f"warning: the brief asks for a remote read ('{rm}') but a {role} worker cannot read a remote system (no ssh; a query to another "
                   "host or a remote data store is refused); fetch the data yourself and put it, or a local file holding it, into the brief (#1385)")  # O(1)
    if role == "research":  # O(n)
        import findings  # O(1)
        skip = _note_commands(sd) if sd is not None else set()  # O(file)
        bad = []  # O(1)
        for cmd in brief_commands(findings.unquoted(text, sd)):  # O(n * rules)
            if cmd in skip:  # O(1)
                continue  # O(1)
            why = fleet_research_refusal(PLACEHOLDER.sub("x", cmd))  # O(rules)
            if why:  # O(1)
                bad.append("`%s` (%s)" % (cmd, why.split(": ", 1)[0]))  # O(1)
        if bad:  # O(1)
            more = ", and %d more" % (len(bad) - CMD_CAP) if len(bad) > CMD_CAP else ""  # O(1)
            out.append("warning: the brief asks for commands a research worker cannot run: " + ", ".join(bad[:CMD_CAP]) + more
                       + "; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
                       "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
                       "the output file), and put their output, or a file holding it, into the research brief (#1610)")  # O(1)
    if role == "writer":  # O(n)
        import findings  # O(1)
        skip = _note_commands(sd, True) if sd is not None else set()  # O(file)
        asked = [c for c in writer_commands(findings.unquoted(text, sd)) if c not in skip]  # O(n)
        if asked:  # O(1)
            more = ", and %d more" % (len(asked) - CMD_CAP) if len(asked) > CMD_CAP else ""  # O(1)
            out.append("warning: the brief asks for commands a writer cannot run: " + ", ".join("`%s`" % c for c in asked[:CMD_CAP]) + more
                       + "; a writer has no shell, so write the limits any check among them enforces (such as a line length or a banned word) "
                       "into the brief, and run that check yourself on its Output file after it reports (#1702)")  # O(1)
    return out  # O(1)


def checker_preface(text: str) -> str:  # O(n)
    """The line prepended to a checker's brief when the brief names a simulator, else "" (#1363)."""
    ids = _udids(text)  # O(n)
    if not ids:  # O(1)
        return ""  # O(1)
    return (f"Your brief names simulator {', '.join(ids)}: say on your report's first line which device you checked on and, "
            "if it is not that one, why (#1363).")  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main(sys.argv[1:]))  # O(1)
