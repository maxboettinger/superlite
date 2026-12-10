#!/usr/bin/env python3
"""Fleet roles: which agent, model and effort a worker of each superlite role starts with.

Library: launch(role, tier, cfg, agents_dir) -> the claude argv and flags for one worker; env(role) -> the env a
worker of that role gets; research_tail(output, web) builds a research worker's
permission flags; research_bash_refusal(command) and research_hook(payload) hold the in-process researcher's Bash to
the read-only allowlist and refuse it Edit, Write and NotebookEdit except its one Output file, and WebSearch and WebFetch pass in process (#1538) (CLI: `fleet_roles.py research-bash`, hook payload on stdin). Roles: implementer (the default), fixer, package-reviewer, final-reviewer, research, checker, writer.
Effort comes from the agent file's frontmatter, since frontmatter `effort` is ignored in a main-thread session
(`--effort` is passed instead). Stdlib only.
"""
from __future__ import annotations

import bisect
import fnmatch
import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routing  # noqa: E402
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

if TYPE_CHECKING:
    from guard_types import Redirect, Segment

AGENTS = Path(__file__).resolve().parents[3] / "agents"
SKILLS = Path(__file__).resolve().parents[2]  # the plugin's skills folder (scripts -> subagent-driven-development -> skills)
RESEARCH_TIERS = {"1": ("sonnet", None), "sonnet": ("sonnet", None), "2": ("sonnet", "high"), "sonnet-high": ("sonnet", "high"),  # research tiers of fixing.md: tier -> (model, effort or None for the agent file's) (#1072)
                  "3": ("opus", None), "opus": ("opus", None)}  # no haiku: research runs on sonnet or above
ROLES = ("implementer", "fixer", "package-reviewer", "final-reviewer", "research", "checker", "writer")
ROLE_ALIASES = {"researcher": "research"}  # the agent type is superlite:researcher; the role is research (#1574)


def canon_role(role: str) -> str:
    return ROLE_ALIASES.get(role, role)


def role_error(role: str) -> str | None:  # the line a spawn or brief check prints for an unknown role; lead is no launch role but a valid --role
    if role != "lead" and role not in ROLES:
        return "error: unknown role %s; use %s" % (role, ", ".join(ROLES))
    return None
FIXER_AGENTS = {"1": "superlite:fixer-sonnet", "sonnet": "superlite:fixer-sonnet",  # tiers of fixing.md
                "2": "superlite:fixer-sonnet-high", "sonnet-high": "superlite:fixer-sonnet-high",
                "3": "superlite:fixer-opus", "opus": "superlite:fixer-opus"}
REVIEWERS = {"package-reviewer": "superlite:package-reviewer", "final-reviewer": "superlite:final-reviewer"}
BRIEF_ONLY = ("No prime and no plan run: this brief is your whole task (no READY reply, no `sl task`, no `commit_task`). "
              "Commit only the files you changed and their tests with plain `git add <files>` and `git commit` in the brief's folder; "
              "for this task that replaces your agent file's prime, task-message and commit rules.")
NO_TIER = "%s takes no --tier (its agent file sets the model); --tier works for implementer, fixer, research and writer"
GIT_DENY = ("Bash(git checkout *)", "Bash(git restore *)", "Bash(git stash)", "Bash(git stash *)")  # a worker never rewrites the shared tree (#784)
TAIL = ["--disallowedTools", "AskUserQuestion", *GIT_DENY]  # a worker never asks the user
GIT_READS = ("log", "show", "diff", "status", "blame", "ls-files", "rev-parse", "merge-base", "cat-file", "worktree list")  # read-only git subcommands (#809)
GIT_OPTS = ("-C *", "-c core.quotepath=off", "--no-pager")  # the one global option a git read may follow (#1637): any other `-c` pair can run a program
RESEARCH_BASE = (*("Bash(git %s *)" % s for s in GIT_READS), "Bash(git apply --check *)", "Bash(ls *)", "Bash(xcrun simctl list *)",  # read-only commands the researcher may run (#809, #1638)
                 "Bash(gh issue view *)", "Bash(gh issue list *)", "Bash(gh pr view *)", "Bash(gh pr list *)", "Bash(gh pr diff *)",  # never --web (#1538)
                 "Bash(gh pr checks *)", "Bash(gh run view *)", "Bash(gh run list *)", "Bash(gh release view *)",
                 "Bash(gh release list *)", "Bash(gh repo view *)", "Bash(gh search *)", "Bash(cd *)")
RESEARCH_BASH = (*RESEARCH_BASE, *("Bash(git %s %s *)" % (o, s) for o in GIT_OPTS for s in GIT_READS),
                 *("Bash(git -C * %s)" % s for s in GIT_READS))  # a bare `-C` form: Claude Code's trailing ` *` needs a word when the rule has an inner `*`
RESEARCH_READ = ("Bash(gh api *)", "Bash(grep *)", "Bash(git grep *)", "Bash(find *)")  # judged by the hook only: no pattern holds their write options (#1538)
GREP_WRITE = ("--filter", "--save-config", "--pager", "--view", "--query")  # ugrep reads these as commands or files (#1538)
GIT_GREP_WRITE = ("--open-files-in-pager", "--textconv")
FIND_ACTIONS = frozenset(("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"))
GH_API_WRITE = ("--field", "--raw-field", "--input")
RESEARCH_DENY = ("Bash(git * --output*)", "Bash(git apply * --apply*)", "Bash(git apply * --build-fake-ancestor*)",
                 "Bash(git apply * --no-check*)",  # the allowlisted forms that write a file or apply a patch (#809)
                 *("Bash(git -C * * %s *)" % s for s in GIT_READS), *("Bash(git -C * * %s)" % s for s in GIT_READS))  # `-C` takes one word (#1637)
WEB_TOOLS = ("WebSearch", "WebFetch")  # allowed to a research worker only with --web (#1252)
RESEARCH_GATED = ("Edit", "Write", "NotebookEdit", *WEB_TOOLS)  # the fleet worker's tools its flags decide (#1252); in process, web passes and a write passes only to the Output file (#1538)


def research_tail(output: str | None = None, web: bool = False) -> list[str]:
    """The research worker's permission flags: `output` (an absolute path) is the one writable file, `web` allows WEB_TOOLS (#1252).
    dontAsk refuses every off-list command without a dialog (#809)."""
    allow = ["Edit(/" + Path(output).as_posix() + ")"] if output else []  # an Edit rule covers Write too
    allow += list(WEB_TOOLS) if web else []
    refuse = (["NotebookEdit"] if output else ["Edit", "Write", "NotebookEdit"]) + ([] if web else list(WEB_TOOLS))  # a denied bare name leaves the session
    return ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob", *RESEARCH_BASH, *allow,
            "--disallowedTools", "AskUserQuestion", *GIT_DENY, *RESEARCH_DENY, *refuse]


RESEARCH_TAIL = research_tail()
RESEARCH_AGENT = "superlite:researcher"  # the agent_type the Bash hook holds to the allowlist (#987)
RESEARCH_DENY_WHY = {"Bash(git * --output*)": "writes a file (--output)", "Bash(git apply * --apply*)": "applies a patch (--apply)",
                     "Bash(git apply * --build-fake-ancestor*)": "writes a file (--build-fake-ancestor)",
                     "Bash(git apply * --no-check*)": "applies a patch (--no-check)",
                     **{r: "-C takes one word, and no later word may name a git read subcommand" for r in RESEARCH_DENY if r.startswith("Bash(git -C ")}}
GIT_APPLY_READ_ONLY = frozenset(("--check", "--stat", "--numstat", "--summary", "-v", "--verbose", "-q", "--quiet", "-R", "--reverse", "-z", "-p", "-C",
                                 "--unidiff-zero", "--recount", "--allow-empty", "--ignore-space-change", "--ignore-whitespace", "--cached", "--index",
                                 "--binary", "--allow-binary-replacement", "--inaccurate-eof"))  # the git apply options a researcher may pass (#987)


def frontmatter(agent: str, agents_dir: Path) -> dict[str, str]:
    """The `key: value` lines between the first two `---` lines of the agent's file; a missing file is {}."""
    try:
        lines = (Path(agents_dir) / (agent.split(":", 1)[-1] + ".md")).read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and not line[:1].isspace():  # nested keys (experimental: cacheTtl) are skipped
            out[key.strip()] = value.strip()
    return out


def launch(role: str, tier: str | None, cfg: dict[str, Any], agents_dir: Path = AGENTS, output: str | None = None, brief: bool = False, web: bool = False) -> dict[str, Any]:
    """The agent, flags and argv of one worker; `output` (an absolute path) is read by the writer and research roles.
    `web` gives the research role WebSearch and WebFetch and is refused for every other role (#1252).
    `brief` makes an implementer a one-turn, pool-less worker with no prime; other roles ignore it."""
    if role not in ROLES:
        raise ValueError("unknown role %s; use %s" % (role, ", ".join(ROLES)))
    if web and role != "research":
        raise ValueError("--web works for the research role only")
    pin = over = None  # the model the flags pin (None leaves it to the agent file) and an effort that replaces the agent file's
    if role == "implementer":
        pin = tier or "sonnet"
        names = sorted(set(cfg.get("tiers", {})) | {"sonnet", "haiku", "opus"})
        if pin not in names:
            raise ValueError("implementer tier must be " + ", ".join(names[:-1]) + " or " + names[-1])
        agent = routing.tier_agent(cfg, pin)
    elif role == "fixer":
        if tier is not None and tier not in FIXER_AGENTS:
            raise ValueError("fixer tier must be 1, 2, 3, sonnet, sonnet-high or opus")
        agent = FIXER_AGENTS[tier or "sonnet"]
    elif role == "research":
        agent = "superlite:researcher"
        if tier and tier not in RESEARCH_TIERS:
            raise ValueError("research tier must be 1, 2, 3, sonnet, sonnet-high or opus")
        pin, over = RESEARCH_TIERS[tier or "sonnet"]  # researchers default to sonnet
    elif role == "writer":
        if not output:
            raise ValueError("writer needs an output file (the brief's Output: line)")
        if tier is not None and tier not in ("sonnet", "opus", "haiku"):
            raise ValueError("writer tier must be sonnet, opus or haiku")
        agent = "superlite:writer"
        pin = tier or "sonnet"
    elif role == "checker":
        if tier is not None:
            raise ValueError(NO_TIER % "checker")
        agent = "superlite:checker"
    else:
        if tier is not None:
            raise ValueError(NO_TIER % role)
        agent = REVIEWERS[role]
    fm = frontmatter(agent, agents_dir)
    effort = (over if role == "research" else None) or fm.get("effort") or None
    argv = ["--agent", agent] + (["--model", pin] if pin else []) + (["--effort", effort] if effort else []) + (research_tail(output, web) if role == "research" else TAIL)
    if role == "writer":  # only the one output file is writable; every other write is a dialog the fleet hook refuses
        assert output is not None  # the writer branch above refused a missing output
        argv = argv[:-len(TAIL)] + ["--permission-mode", "default", "--allowedTools", "Edit(/" + Path(output).as_posix() + ")",
                                    "--disallowedTools", "AskUserQuestion", "Bash", "NotebookEdit"]
    solo = brief and role == "implementer"
    one_turn = role != "implementer" or solo
    return {"role": role, "agent": agent, "model": pin or fm.get("model") or None, "effort": effort, "argv": argv,
            "prime": role == "implementer" and not solo, "pool": role == "implementer" and not solo, "one_turn": one_turn}


def skills_read(argv: list[str], skills: str | Path | None = None, project: str | Path | None = None) -> list[str]:  # a copy of argv with the read-only plugin skills rule in its one --allowedTools list (#905)
    folder = (SKILLS if skills is None else Path(skills) if not isinstance(skills, str) else skills)
    base = folder.as_posix() if isinstance(folder, Path) else folder
    rule = "Read(/" + base.rstrip("/") + "/**)"
    out = list(argv)
    if rule in out:
        return out
    if project is not None:  # the project is readable already
        try:
            Path(folder).resolve().relative_to(Path(project).resolve())
            return out
        except ValueError:
            pass
    if "--allowedTools" in out:  # the list ends at the next argument that starts with --
        i = out.index("--allowedTools") + 1
        while i < len(out) and not out[i].startswith("--"):
            i += 1
        out.insert(i, rule)
    elif "--disallowedTools" in out:
        i = out.index("--disallowedTools")
        out[i:i] = ["--allowedTools", rule]
    else:
        out += ["--allowedTools", rule]
    return out


def env(role: str) -> dict[str, str]:
    return {"SUPERLITE_FLEET_ROLE": role, "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION": "0"}


def _rule_words(rule: str) -> list[str]:
    """The words of a `Bash(<p>)` rule's pattern."""
    return rule[len("Bash("):-1].split()


def _matches(tokens: list[str], words: list[str]) -> bool:
    """Word-wise match: a last `*` takes zero or more words, an inner `*` one or more, any other token one word by fnmatch, a last token ending in `*` the rest."""
    n, m = len(tokens), len(words)
    memo: dict[tuple[int, int], bool] = {}
    rows: dict[int, list[bool]] = {}

    def match(t: int, w: int) -> bool:
        if t == n:
            return w == m
        if (t, w) in memo:
            return memo[t, w]
        tok = tokens[t]
        if tok == "*":
            if t == n - 1:
                res = True
            else:
                if t not in rows:  # one row per inner `*`: row[w] = a word at w or later is followed by a match of the rest
                    row = [False] * (m + 2)
                    for i in range(m - 1, -1, -1):
                        row[i] = match(t + 1, i + 1) or row[i + 1]
                    rows[t] = row
                res = rows[t][w]
        elif w >= m or not fnmatch.fnmatchcase(words[w], tok):
            res = False
        elif t == n - 1 and tok.endswith("*"):
            res = True
        else:
            res = match(t + 1, w + 1)
        memo[t, w] = res
        return res

    return match(0, 0)


def _seg_text(seg: Segment) -> str:
    """The refused segment as text: the subshell, the words, then each redirect as `<op> <target>`."""
    parts = (["(%s)" % seg.subshell] if seg.subshell is not None else []) + list(seg.words)
    return " ".join(parts + ["%s %s" % (r.op, r.target) for r in seg.redirects])


def _redirect_ok(r: Redirect) -> bool:
    """Whether a redirect only discards output, duplicates an fd or reads a file."""
    if r.op in (">", ">>", ">|", "&>", "&>>"):
        return r.target == "/dev/null"
    if r.op in (">&", "<&"):
        return r.target == "-" or r.target.isdigit()
    return r.op == "<" and "$" not in r.target and "`" not in r.target


def _spell_deny_flags(words: list[str]) -> list[str]:
    """The words with each abbreviated deny flag spelled out: git takes unambiguous long-option prefixes (`--ap` is `--apply`)."""
    flags = [t[:-1] for rule in RESEARCH_DENY for t in _rule_words(rule) if t.startswith("--") and t.endswith("*")]
    out = []
    for w in words:
        name, eq, rest = w.partition("=")
        full = next((f for f in flags if len(name) >= 4 and f.startswith(name)), None)
        out.append(full + eq + rest if full else w)
    return out


def _git_glob_before_dashdash(seg: Segment) -> bool:
    """Whether a git segment has an unquoted glob word before its first `--` word (a file named `--output=x` would join the
    arguments); in a gh, grep or find segment every unquoted glob word counts (#1538)."""
    if not seg.words or seg.words[0] not in ("git", "gh", "grep", "find"):
        return False
    for i, w in enumerate(seg.words):
        if w == "--" and seg.words[0] == "git" and seg.words[1:2] != ["grep"]:
            return False
        if i < len(seg.globs) and seg.globs[i] == "g":
            return True
    return False


def _git_apply_option_off_list(words: list[str]) -> bool:
    """Whether a `git apply` word before the first `--` is an option off GIT_APPLY_READ_ONLY (exact words, no abbreviations or clusters)."""
    for w in words[2:]:
        if w == "--":
            return False
        if not w.startswith("-"):
            continue
        if w in GIT_APPLY_READ_ONLY or (w[:2] in ("-p", "-C") and w[2:].isdigit() and w[2:].isascii()):
            continue
        name, eq, value = w.partition("=")
        if eq and value and name in ("--whitespace", "--include", "--exclude", "--directory"):
            continue
        return True
    return False


def _short_has(w: str, letters: str, takes: str = "") -> bool:
    """Whether a single-dash option word (a cluster such as `-nO`) holds one of `letters` before a letter of `takes`, whose attached value ends the scan."""
    if not w.startswith("-") or w.startswith("--"):
        return False
    for c in w[1:]:
        if c in letters:
            return True
        if c in takes:
            return False
    return False


def _long_is(w: str, names: tuple[str, ...]) -> bool:
    """Whether a `--name[=value]` word spells one of `names` or an abbreviation of it."""
    name = w.partition("=")[0]
    return w.startswith("--") and len(name) > 2 and any(n.startswith(name) for n in names)


def _gh_api_writes(words: list[str]) -> bool:
    """Whether a `gh api` call is anything but a GET: a method other than GET, or a field or input option in any spelling."""
    for i, w in enumerate(words[2:], 2):
        name, eq, value = w.partition("=")
        if name in GH_API_WRITE:
            return True
        if name == "--method":
            method = value if eq else (words[i + 1] if i + 1 < len(words) else "")
            if method != "GET":
                return True
        elif w.startswith("-") and not w.startswith("--"):  # a short cluster: -i is the one boolean, X takes the rest or the next word
            for j, c in enumerate(w[1:], 1):
                if c in "fF":
                    return True
                if c == "X":
                    rest = w[j + 1:].lstrip("=")
                    if (rest or (words[i + 1] if i + 1 < len(words) else "")) != "GET":
                        return True
                    break
                if c in "Hpqt":  # the rest of the word is the value
                    break
    return False


def _read_refusal(words: list[str]) -> str | None:
    """Why a gh, grep, git grep or find segment reaches past the read-only forms, else None."""
    head = words[:2]
    if words[0] == "gh" and any(w == "--web" or w.startswith("--web=") or _short_has(w, "w", "qtRLBHsSaAlmbX") for w in words):
        return "gh opens a browser"
    if head == ["gh", "api"]:
        return "gh api writes" if _gh_api_writes(words) else None
    if words[0] == "grep" or head == ["git", "grep"]:
        bad, letters, takes = (GREP_WRITE, "Q", "efmABCdD") if words[0] == "grep" else (GIT_GREP_WRITE, "O", "efmABC")
        for w in words[1:]:
            if w == "--":
                break
            if _long_is(w, bad) or _short_has(w, letters, takes):
                return "%s option off the read-only list" % " ".join(head if words[0] == "git" else head[:1])
        return None
    if words[0] == "find" and any(w in FIND_ACTIONS for w in words):
        return "find action off the read-only list"
    return None


def research_bash_refusal(command: str) -> str | None:
    """None when every simple command of `command` is on RESEARCH_BASH, else why the first refused one is not."""
    import guard_lex
    try:
        segs = guard_lex.split(command)
    except Exception as e:
        return "could not read the command (%s)" % type(e).__name__
    for seg in segs:
        why = None
        if seg.subshell is not None:
            why = "runs a subshell"
        elif seg.bodies:
            why = "runs a substitution"
        elif any(seg.dyn) or _git_glob_before_dashdash(seg):
            why = "expands a value"
        elif any(r.op in ("<<", "<<-", "<<<") for r in seg.redirects):
            why = "reads a heredoc or here-string"
        elif not all(_redirect_ok(r) for r in seg.redirects):
            why = "redirects into a file"
        elif not seg.words:
            continue
        else:
            deny_words = _spell_deny_flags(seg.words)
            for rule in RESEARCH_DENY:
                if _matches(_rule_words(rule), deny_words):
                    why = RESEARCH_DENY_WHY[rule]
                    break
            else:
                if seg.words[:2] == ["git", "apply"] and _git_apply_option_off_list(seg.words):
                    why = "git apply option off the read-only list"
                elif not any(_matches(_rule_words(rule), seg.words) for rule in RESEARCH_BASH + RESEARCH_READ):
                    why = "not on the allowlist"
                else:
                    why = _read_refusal(seg.words)
        if why:
            return "%s: %s" % (why, _seg_text(seg))
    return None


def _research_write(data: Mapping[str, object], tool: str) -> tuple[int, str]:
    """(0, "") when the in-process researcher's Write or Edit targets the Output file of its launch prompt, else (2, why) (#1538)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import research_inproc
    ti = data.get("tool_input")
    target = ti.get("file_path") if isinstance(ti, dict) else None
    out = research_inproc.inproc_output(data)
    tail = "A refused call is an answer: say what you could not do and never retry it another way."
    if out is None:
        why = "The researcher has no `Output:` line (`Output: <abs path>`) in its launch prompt, so it may write no file."
    else:
        why = "Its one writable file is the `Output:` file: %s." % out
        if isinstance(target, str) and os.path.isabs(target):
            real, real_out = os.path.realpath(target), os.path.realpath(out)
            if real == real_out and ".git" not in [x.casefold() for x in Path(real).parts]:
                return 0, ""
    return 2, "\n".join(["Blocked: the researcher writes only its brief's `Output:` file (hooks/researcher-bash, #1538): %s %s." % (tool, target), why, tail])


def research_hook(text: str, env: Mapping[str, str] | None = None) -> tuple[int, str]:
    """(2, message) when the payload is a refused call of the researcher, else (0, ""): a Bash command off the allowlist, a Write or Edit
    off the Output file, or NotebookEdit, when `env` (default os.environ) is not a fleet research worker's (#1252, #1538).
    Web tools pass."""
    import json
    env = os.environ if env is None else env
    try:
        data = json.loads(text)
    except ValueError:
        return 0, ""
    if not isinstance(data, dict) or data.get("agent_type") != RESEARCH_AGENT:
        return 0, ""
    tool: object = data.get("tool_name")
    fleet = env.get("SUPERLITE_FLEET_ROLE") == "research"
    if tool in ("Write", "Edit") and not fleet:
        return _research_write(data, str(tool))
    if tool in RESEARCH_GATED and tool not in WEB_TOOLS and not fleet:
        return 2, "\n".join([
            "Blocked: NotebookEdit is refused for the researcher outside a fleet research worker (hooks/researcher-bash, #1252): %s." % tool,
            "Only NotebookEdit is refused: the researcher may still write its brief's `Output:` file and use WebSearch and WebFetch.",
            "A refused call is an answer: say what you could not do and never retry it another way."])
    if tool != "Bash":
        return 0, ""
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return 0, ""
    why = research_bash_refusal(command)
    if why is None:
        return 0, ""
    names = ", ".join(r[len("Bash("):-len(" *)")] for r in RESEARCH_BASE + RESEARCH_READ)
    opts = ", ".join(o.replace("*", "<dir>") for o in GIT_OPTS[:-1]) + " or " + GIT_OPTS[-1].replace("*", "<dir>")
    return 2, "\n".join([
        "Blocked: the researcher runs only read-only commands (hooks/researcher-bash, #987): %s." % why,
        "Allowed, alone or joined by &&, ||, ;, & or |: %s; before a git subcommand other than apply --check and grep one of %s; never --output; git apply --check "
        "only with read-only options (no --apply, --no-check, --build-fake-ancestor, --3way or --reject); gh never with --web or -w; "
        "gh api only as a GET (no -X or --method other than GET, no -f, -F, --field, --raw-field or --input); grep without --filter, "
        "--save-config, --pager, --view, -Q or --query; git grep without -O; find without actions (-exec, -execdir, -ok, -okdir, -delete, "
        "-fprint, -fprint0, -fprintf, -fls); no $(...), backticks, <(...), variables, subshells, heredocs or redirects "
        "into a file (2>/dev/null, 2>&1 and < file are fine)." % (names, opts),
        "A refused command is an answer: say what you could not check and never retry it another way."])


def main(argv: list[str]) -> int:
    if argv != ["research-bash"]:
        print("usage: fleet_roles.py research-bash (hook payload on stdin)", file=sys.stderr)
        return 2
    code, msg = research_hook(sys.stdin.read())
    if msg:
        print(msg, file=sys.stderr)
    return code


OUTPUT_LABEL = re.compile(r"^\s*(?:(?:[-*+>]|\d+[.)])\s+)*(?:\*\*|__)?Output(?:\*\*|__)?:(?:\*\*|__)?(.*)$")  # one Output: label with list marker, bold, quote (#1363)
WEB_ASK = re.compile(r"WebSearch|WebFetch|web research|web search|official docs|official documentation", re.IGNORECASE)
REMOTE_ASK = re.compile(r"(?<![\w./~-])ssh(?![\w-])|\bremote host\b", re.IGNORECASE)  # a remote read: ssh, not .ssh, sshd or --ssh (#1385)
SHELL_FENCES = ("sh", "bash", "zsh", "shell")  # fence info strings whose lines are commands with a program-shaped first word (#1610); an empty one needs the word on PATH, console and shell-session take only `$ ` lines
CONSOLE_FENCES = ("console", "shell-session")
SCRIPT_EXT = (".sh", ".bash", ".zsh", ".py", ".rb", ".pl")
RUN_CUE = re.compile(r"\b(?:run|execute|invoke|time|benchmark|measure)\b:?(?:[\s,]*\b(?:it|them|this|that|the|a|with|via|using|through|command|script|and|or)\b){0,2}[\s,]*$", re.IGNORECASE)  # a lone word counts as a command only right after one of these, two filler words at most
WRITER_CUE = re.compile(RUN_CUE.pattern.replace("(?:run|execute|invoke|time|benchmark|measure)", "(?:run|execute|invoke|time|benchmark|measure|pass|passes|lint)"), re.IGNORECASE)  # RUN_CUE with pass and lint: a writer brief asks for a lint to pass (#1702)
LIST_GAP = re.compile(r"(?:[\s,]|\band\b|\bor\b)*", re.IGNORECASE)  # text between two spans of one list
NEGATION = re.compile(r"(?:\b(?:never|not|no)\b|n't)(?:\s+[^\s,]+){0,2}\s*$", re.IGNORECASE)  # a negation word, then two words at most and no comma, ends the clause before a candidate
_SCRIPT_WORD = r"[\w.~/-]*[\w]\.(?:sh|bash|zsh|py|rb|pl)\b"
RUN_STEP = re.compile(r"\b(?:run|execute|invoke)\s+(?:(?:the|a|each|all)\s+)?(?:(?:(?:test\s+)?script\s+)?(?P<script>" + _SCRIPT_WORD + r")"
                      r"|(?P<opt>[A-Za-z0-9][\w.+-]*\s+--?[A-Za-z][\w-]*)\b"
                      r"|(?:test suite|(?:test )?scripts?|tests?|suite|benchmarks?)(?![\w/-]|\.\w))", re.IGNORECASE)  # a prose run step: a script, a program with one option, or a test run named in words
_INTERP = r"python3\.\d+|python3|python|node|bun|deno|ruby|perl|bash|zsh|sh"
_TOOLS = r"pytest|make|npm|npx|pnpm|yarn|cargo|go|swift|xcodebuild|tox|uvx|uv|bunx"
_RUNNER = r"(?:" + _INTERP + r"|" + _TOOLS + r")"
TOOL_WORDS = frozenset(_TOOLS.split("|"))
SUBCOMMANDS = frozenset(("test", "build", "run", "check", "lint", "bench", "install"))
BARE_NOUNS = frozenset(("go", "make", "sh", "swift", "uv", "node", "perl", "zsh", "bun"))  # runner words that are also plain nouns: a bare one is no run step
RUN_RUNNER = re.compile(r"\b(?:run|execute|invoke)\s+(?:the\s+)?(?P<r>" + _RUNNER + r")(?![\w-]|\.\w)", re.IGNORECASE)  # a prose run step of an interpreter or build or test tool (#1677)
INTERP_SCRIPT = re.compile(r"(?<![\w./~-])(?P<js>(?=(?:node|bun|deno)\b))?(?P<r>" + _INTERP + r")(?:\s+-[\w-]+(?:=\S+)?){0,8}\s+(?!-)(?:" + _SCRIPT_WORD + r"|(?(js)[\w./~-]*\w\.\w+\b|(?!)))", re.IGNORECASE)  # an interpreter, up to 8 options and a script file (any extension after node, bun or deno), in prose with no cue
PATH_STEP = re.compile(r"\b(?:run|execute|invoke)\s+(?:(?:the|a)\s+)?(?P<p>(?![/~-])[\w.+-]*(?:/[\w.+-]+)+)(?![\w.+/~-])", re.IGNORECASE)  # a writer brief's prose run step of a relative path with a / (#1702)
BUT_WORD = re.compile(r"\bbut\b", re.IGNORECASE)
NOT_RUNNABLE_FILE = re.compile(r"\w\.(?!(?:sh|bash|zsh|py|rb|pl)$)[A-Za-z][A-Za-z0-9]*$", re.IGNORECASE)  # a file name ending in an extension that is no script's: tools/pool.md, x.json (#1702)
_NEXT_WORD = re.compile(r"\s+(\S+)")
_WS = re.compile(r"\s+")
_FILE_WORD = re.compile(r"[\w.~/-]*\w\.\w+")  # a file name with an extension
_OPTION = re.compile(r"--?[A-Za-z][\w-]*(?:=\S+)?")
_PATHISH = re.compile(r"(?=[^\s]*[/.])[\w.~/+-]+")  # a path or dotted name
PLACEHOLDER = re.compile(r"<[A-Za-z][\w.:/-]*(?: [\w.:/-]+)*>")  # <sha>, <abs file> and the like
CLAUSE_END = re.compile(r"[.;!?](?=\s|$)")
CMD_CAP = 5  # commands listed in one warning
_TICKS = re.compile(r"`+")
_SHAPE = re.compile(r"[A-Za-z0-9][\w.+-]*")  # the first word of a command
UDID_RE = re.compile(r"\b[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\b")  # a simulator UDID is upper case
BRIEF_RULES = (
    "brief rules (#1363): the brief file lies in the project, the run folder or the plugin skills folder; it names no existing path outside them, "
    "except in a fenced code block, on a line that starts with \"Do not touch:\" or \"Off-limits:\", in the copied standing note or as a shared "
    "machine-wide path the lead brief lists; it never names the worker's report file (<run folder>/fleet/reports/<label>.md or .json); a writer's "
    "or research worker's one writable file is the brief's Output: <file> line, inside the project or the run folder, fixed when the worker is "
    "spawned; a research worker has WebSearch and WebFetch only when spawned with --web.")


def output_line(text: str) -> tuple[str | None, str | None]:
    """The brief's first `Output:` line as (path, None), (None, the bad line) when it names no path, (None, None) without a label (#1363)."""
    for line in text.splitlines():
        m = OUTPUT_LABEL.match(line)
        if not m:
            continue
        rest: str = m.group(1).strip()
        if rest[:1] in ("`", '"', "'"):
            tok = rest[1:].split(rest[0], 1)[0].strip()
        else:
            tok = (rest.split() or [""])[0]
        tok = tok.rstrip(".,;:")
        if tok and (("/" in tok and not tok.endswith("/")) or re.search(r"\w\.\w", tok)):
            return tok, None
        return None, line.strip()
    return None, None


def argv_rules(argv: list[str]) -> tuple[str | None, bool]:
    """(the one Edit path, whether WebSearch is allowed) read from the tokens after each --allowedTools (#1363)."""
    path, web, on = None, False, False
    for tok in argv:
        if tok == "--allowedTools":
            on = True
        elif tok.startswith("--"):
            on = False
        elif on:
            if tok.startswith("Edit(/") and tok.endswith(")") and path is None:
                path = tok[6:-1]
            web = web or tok == "WebSearch"
    return path, web


def _udids(text: str) -> list[str]:
    return list(dict.fromkeys(UDID_RE.findall(text)))  # first-seen, deduplicated


def _is_script(word: str) -> bool:
    if word.lower().endswith(SCRIPT_EXT) and not word.startswith("-"):
        return True
    if word.startswith(("/", "~/")):
        p = os.path.expanduser(word)
        return os.path.isfile(p) and os.access(p, os.X_OK)
    return False


def _spans(line: str) -> list[tuple[int, int, int, int]]:
    """Code spans of LINE as (start, content start, content end, end): a backtick run pairs with the next run of the same width, an unpaired run is text."""
    runs = [(m.start(), m.end()) for m in _TICKS.finditer(line)]
    nxt: list[int] = [-1] * len(runs)
    last: dict[int, int] = {}
    for i in range(len(runs) - 1, -1, -1):
        w = runs[i][1] - runs[i][0]
        nxt[i] = last.get(w, -1)
        last[w] = i
    out: list[tuple[int, int, int, int]] = []
    i = 0
    while i < len(runs):
        j = nxt[i]
        if j < 0:
            i += 1
            continue
        out.append((runs[i][0], runs[i][1], runs[j][0], runs[j][1]))
        i = j + 1
    return out


def _runner_text(line: str, runner: str, end: int) -> str:
    """RUNNER and the words after it that belong to the command: options, paths, placeholders, a module after -m, one subcommand of a build or test tool (#1677)."""
    parts, pos, first, after_m = [runner], end, True, False
    for _ in range(40):
        nw = _NEXT_WORD.match(line, pos)
        if not nw:
            break
        ph = PLACEHOLDER.match(line, nw.start(1))
        if ph:
            parts.append(ph.group(0))
            pos, first, after_m = ph.end(), False, False
            continue
        w = nw.group(1)
        core = w.rstrip(".,;:")
        if not core:
            break
        if after_m and re.fullmatch(r"[\w.]+", core):
            pass
        elif _OPTION.fullmatch(core):
            pass
        elif _PATHISH.fullmatch(core) and not core.startswith("-"):  # a path or dotted name counts wherever it stands
            pass
        elif first and runner.lower() in TOOL_WORDS and core.lower() in SUBCOMMANDS:
            pass
        else:
            break
        parts.append(core)
        pos, first, after_m = nw.end(1) - (len(w) - len(core)), False, core == "-m"
        if core != w:
            break
    return " ".join(parts)


def _prose_runs(line: str, skip: frozenset[int] = frozenset(), interp: bool = True) -> list[tuple[int, str]]:
    """(position, command) of the prose run steps of LINE, a code-span-blanked line, leaving out runners at SKIP (#1677)."""
    out: list[tuple[int, str]] = []
    for m in RUN_RUNNER.finditer(line):
        if m.start() in skip:
            continue
        text = _runner_text(line, m.group("r"), m.end())
        if " " not in text and m.group("r").lower() in BARE_NOUNS:
            continue
        out.append((m.start(), text))
    for m in INTERP_SCRIPT.finditer(line) if interp else ():
        out.append((m.start(), _runner_text(line, m.group("r"), m.end("r"))))
    return out


def _scan(text: str, strict: bool, writer: bool = False) -> list[str]:
    """Commands named in TEXT, first-seen. STRICT applies the program, run-cue and negation filters; without it every span, fence line and run step counts.
    WRITER (with STRICT) keeps only the commands the text asks its worker to run: no fence lines, a span needs WRITER_CUE and no negation before the cue, no bare interpreter and script, no PATH lookup, and a relative path after a run verb counts (#1702)."""
    cue_re = WRITER_CUE if writer else RUN_CUE
    known: dict[str, bool] = {}

    def first_ok(word: str, need_path: bool) -> bool:
        if _is_script(word):
            return True
        if not _SHAPE.fullmatch(word):
            return False
        if not need_path:
            return True
        if word not in known:
            known[word] = shutil.which(word) is not None
        return known[word]

    found: list[str] = []
    fence: tuple[str, int, str | None] | None = None  # fence character, its length, how its lines count: path, shape, dollar or None
    for line in text.splitlines():
        st = line.strip()
        if fence is not None:
            if len(st) >= fence[1] and not st.strip(fence[0]):  # a closing fence is fence characters only, at least as many as the opening one
                fence = None
                continue
            if writer:
                continue
            mode = fence[2] if strict else "shape"
            if mode is None or not st or st.startswith("#"):
                continue
            dollar = st.startswith("$ ")
            if mode == "dollar" and not dollar:
                continue
            cmd = st[2:].strip() if dollar else st
            words = cmd.split(None, 1)
            if words and (not strict or first_ok(words[0], mode == "path")):
                found.append(cmd)
            continue
        if st.startswith(("```", "~~~")):
            n = len(st) - len(st.lstrip(st[0]))
            if st[0] == "~" or "`" not in st[n:]:  # a backtick fence's info string holds no backtick
                info = (st[n:].split() or [""])[0].lower()
                fence = (st[0], n, "path" if info == "" else "shape" if info in SHELL_FENCES else "dollar" if info in CONSOLE_FENCES else None)
                continue
        ends = [m.end() for m in CLAUSE_END.finditer(line)]

        def clause(pos: int, ends: list[int] = ends, line: str = line) -> str:  # the text before POS back to the last sentence end, 200 characters at most
            i = bisect.bisect_right(ends, pos)
            return line[max(ends[i - 1] if i else 0, pos - 200):pos]

        hits: list[tuple[int, str]] = []
        spans = _spans(line)
        prev_end, verdict = None, (False, False)
        for start, cs, ce, _end in spans:
            content = line[cs:ce].strip()
            words = content.split(None, 1)
            if not words:
                continue
            if strict:
                if prev_end is not None and LIST_GAP.fullmatch(line, prev_end, start):
                    cue, neg = verdict  # a span list shares one verdict
                else:
                    c = clause(start)
                    if writer:  # a `but` followed by a new cue starts a new run clause: a negation before it is not this clause's
                        buts = list(BUT_WORD.finditer(c))
                        if buts and cue_re.search(c[buts[-1].end():]):
                            c = c[buts[-1].end():]
                    bare = re.sub(r"`[^`]*`", "", c)  # earlier spans of a list drop out
                    found_cue = cue_re.search(c if writer else bare)  # a writer cue sits right before the span: an earlier span between cue and this one makes it an argument
                    cue_text = c  # the text found_cue's offsets index
                    if writer and found_cue is None:  # a cue before file-name spans only: `Lint `docs/a.md` with `scripts/x``
                        found_cue, cue_text = cue_re.search(bare), bare
                        if found_cue is not None:
                            removed = 0
                            for sm in re.finditer(r"`[^`]*`", c):
                                words_sm = sm.group()[1:-1].split(None, 1)
                                if sm.start() - removed >= found_cue.start() and not (words_sm and NOT_RUNNABLE_FILE.search(words_sm[0].rsplit("/", 1)[-1])):
                                    found_cue = None
                                    break
                                removed += sm.end() - sm.start()
                    cue = found_cue is not None
                    neg = NEGATION.search(re.sub(r"`[^`]*`(?:\s*(?:,|\band\b|\bor\b))*\s*", "", c)) is not None
                    if writer and found_cue:  # `Do not lint it with`
                        neg = neg or NEGATION.search(re.sub(r"`[^`]*`", "", cue_text[:found_cue.start()])) is not None
                verdict, prev_end = (cue, neg), _end
                if writer:
                    if cue and not neg and not words[0].startswith("-") and not NOT_RUNNABLE_FILE.search(words[0].rsplit("/", 1)[-1]):  # a file name with a non-script extension is an argument, no command
                        hits.append((start, content))
                    continue
                if not neg and INTERP_SCRIPT.match(content):  # an interpreter and a script file count with no cue and no PATH lookup
                    hits.append((start, content))
                    continue
                if words[0].lower() == "ssh" and len(words) > 1 and words[1].split(None, 1)[0].lower().rstrip(".,;:)") in SSH_NOUNS:  # `ssh output` names a category
                    continue
                if (len(words) == 1 and not cue) or neg or not first_ok(words[0], not cue):
                    continue
            hits.append((start, content))
        blank, prev = [], 0
        for start, _cs, _ce, end in spans:
            blank += [line[prev:start], " " * (end - start)]
            prev = end
        blank.append(line[prev:])
        prose = "".join(blank)
        taken = set()

        def negated(pos: int, clause: Callable[[int], str] = clause) -> bool:  # a negation before POS, or before the run cue within three words of it
            c = clause(pos)
            cue = RUN_CUE.search(c)
            return NEGATION.search(c) is not None or (cue is not None and NEGATION.search(c[:cue.start()]) is not None)

        by_start = {sp[0]: sp for sp in spans}
        paired: set[int] = set()
        blocked: set[int] = set()  # writer: run verbs whose prose runner is no command: a code span between verb and runner, or the runner is only a path's first directory
        for m in RUN_RUNNER.finditer(prose) if writer else ():
            end = m.end("r")
            if "`" in line[m.start():m.start("r")] or (end < len(prose) and not prose[end].isspace() and prose[end] not in ".,;:!?)"):
                blocked.add(m.start())
        for m in RUN_RUNNER.finditer(prose):
            if m.start() in blocked:
                continue
            if not re.fullmatch(_INTERP, m.group("r"), re.IGNORECASE):
                continue
            gap = _WS.match(line, m.end())
            sp = by_start.get(gap.end()) if gap else None
            file = line[sp[1]:sp[2]].strip().split(None, 1)[:1] if sp else []
            if not file or not _FILE_WORD.fullmatch(file[0]):
                continue
            assert sp is not None
            paired.add(sp[0])
            taken.add(m.start())
            if not strict or not negated(m.start()):
                hits.append((m.start(), m.group("r") + " " + line[sp[1]:sp[2]].strip()))
        if paired:
            hits = [h for h in hits if h[0] not in paired]
        for pos, cmd in _prose_runs(prose, frozenset(taken | blocked), not writer):
            taken.add(pos)
            if not strict or not negated(pos):
                hits.append((pos, cmd))
        for m in RUN_STEP.finditer(prose):
            if writer and (m.start() in blocked or "`" in line[m.start():m.end()]):  # a code span between the verb and its argument: the argument is not what runs
                continue
            if m.start() not in taken and (not strict or not negated(m.start())):
                hits.append((m.start(), m.group("script") or m.group("opt") or m.group(0)))
                taken.add(m.start())
        for m in PATH_STEP.finditer(prose) if writer else ():
            path = m.group("p").rstrip(".")
            name = path.rsplit("/", 1)[-1]
            if m.start() in taken or negated(m.start()) or ("." in name and not name.lower().endswith(SCRIPT_EXT)):
                continue
            if "`" in line[m.start():m.start("p")]:  # a code span between the verb and the path: the path is not what runs
                continue
            hits.append((m.start(), path if path != m.group("p") else _runner_text(line, path, m.end("p"))))  # a trailing period ends the command; LINE, not PROSE, so a code span ends the arguments
        found += [c for _, c in sorted(hits)]
    return list(dict.fromkeys(found))


def brief_commands(text: str) -> list[str]:
    """The commands a brief names: backticked spans, shell fence lines and prose run steps, first-seen, negated ones left out (#1610)."""
    return _scan(text, True)


def writer_commands(text: str) -> list[str]:
    """The commands a writer brief asks its worker to run, first-seen; a writer brief quotes commands as file content, so a span needs a run, pass or lint cue (#1702)."""
    return _scan(text, True, True)


def _note_commands(sd: Path, writer: bool = False) -> set[str]:
    """Every span, fence line and run step of the standing note and the worker-rule sentences, each note joined into one line (#1610); WRITER adds the path steps only a writer brief counts (#1702)."""
    from superlite.feedback import rules as feedback_rules
    notes = [" ".join(s.strip() for s in feedback_rules.standing_note(sd))] + feedback_rules.worker_rules(sd)
    return {c for n in notes for c in _scan(n, False) + (writer_commands(n) if writer else [])}


def fleet_research_refusal(command: str) -> str | None:
    """research_bash_refusal, and also a refusal for a command only the hook allows: a fleet worker's flags hold RESEARCH_BASH alone."""
    why = research_bash_refusal(command)
    if why:
        return why
    import guard_lex
    for seg in guard_lex.split(command):
        if seg.words and not any(_matches(_rule_words(rule), seg.words) for rule in RESEARCH_BASH):
            return "not on a fleet worker's allowlist: " + _seg_text(seg)
    return None


_ASK_BEFORE = frozenset(("run", "use", "using", "via", "over", "through", "with", "execute", "invoke", "then", "after", "please", "first"))  # words before ssh that make it an instruction
SSH_NOUNS = frozenset(("output outputs session sessions call calls command commands key keys config connection connections access traffic tunnel tunnels "
                       "server client agent port result results log logs read reads category categories usage error errors transcript transcripts "
                       "is was are were has had only as also").split())  # words after ssh that make it a noun
LIST_CONJ = frozenset(("and", "or", "nor", "plus"))  # a list word after ssh is no host
_HOSTISH = re.compile(r"[^\s]*[@\d.][^\s]*|<[A-Za-z][^>]*>|-\S*")
_LIST_START = re.compile(r"\s*(?:(?:[-*+>]|\d+[.)])\s+)*(?:\$\s+)?")


def _ssh_counts(line: str, m: re.Match[str], in_shell: bool) -> bool:
    s, e = m.start(), m.end()
    win = line[max(0, s - 200):s]
    ends = [x.end() for x in CLAUSE_END.finditer(win)]
    if NEGATION.search(win[ends[-1]:] if ends else win):
        return False
    if line.startswith("://", e):
        return True
    at_line = s <= 12 and _LIST_START.fullmatch(line, 0, s) is not None  # a list marker, `$ ` and spaces fit in 12 characters
    if in_shell and at_line:
        return True
    pre = line[max(0, s - 40):s].rstrip(" \t`")
    if re.split(r"[\s`(]+", pre)[-1].lower() in _ASK_BEFORE:
        return True
    nxt = _NEXT_WORD.match(line, e) if line[e:e + 1].isspace() else None
    w = nxt.group(1) if nxt else ""
    if w.lower() in ("into", "to", "onto"):
        return True
    if w.lower().rstrip(".,;:)`") in SSH_NOUNS:
        return False
    if s > 0 and line[s - 1] == "`":
        close = line.find("`", e, e + 400)
        if close > 0 and len(line[s:close].split()) >= 2:
            return True
    if not w:
        return False
    if _HOSTISH.fullmatch(w.rstrip(".,;:)")):
        return True
    sentence = at_line or re.search(r"[.;!?:]\s+$", line[max(0, s - 3):s]) is not None
    return sentence and not w.endswith(":") and w.lower().rstrip(".,;:)`") not in LIST_CONJ


def remote_ask(text: str) -> str | None:
    """The matched text of the first remote-read request: ssh used as an instruction, or `remote host`; ssh as a noun in a list or category does not count (#1677)."""
    fence: str | None = None
    for line in text.splitlines():
        st = line.strip()
        if st.startswith(("```", "~~~")):
            fence = None if fence is not None else (st.lstrip(st[0]).split() or [""])[0].lower()
            continue
        in_shell = fence is not None and (fence == "" or fence in SHELL_FENCES)
        for m in REMOTE_ASK.finditer(line):
            if m.group(0).lower() != "ssh" or _ssh_counts(line, m, in_shell):
                return m.group(0)
    return None


def brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str]:
    """Warnings and notes for a brief that asks for what its worker lacks (#1363)."""
    out = []
    m = WEB_ASK.search(text) if role == "research" and not web else None
    if m:
        out.append(f"warning: the brief asks for web access ('{m.group(0)}') but the research worker has no WebSearch or WebFetch; spawn it with --web (#1363)")
    ids = _udids(text) if role == "checker" else []
    if ids:
        out.append(f"note: the brief names simulator {', '.join(ids)}; informational only, no brief wording turns it off: a checker uses only its own "
                   "sl-check-<ROOT folder name> simulator, never one with another name (agents/checker.md, Simulators), so a brief can ask for "
                   "a device type, launch arguments or a URL, not that device or its state; the checker names the device it used on its "
                   "report's first line (#1363)")
    rm = remote_ask(text) if role in ("research", "checker") else None
    if rm:
        out.append(f"warning: the brief asks for a remote read ('{rm}') but a {role} worker cannot read a remote system (no ssh; a query to another "
                   "host or a remote data store is refused); fetch the data yourself and put it, or a local file holding it, into the brief (#1385)")
    if role == "research":
        from superlite.feedback import rules as feedback_rules
        skip = _note_commands(sd) if sd is not None else set()
        bad = []
        for cmd in brief_commands(feedback_rules.unquoted(text, sd)):
            if cmd in skip:
                continue
            why = fleet_research_refusal(PLACEHOLDER.sub("x", cmd))
            if why:
                bad.append("`%s` (%s)" % (cmd, why.split(": ", 1)[0]))
        if bad:
            more = ", and %d more" % (len(bad) - CMD_CAP) if len(bad) > CMD_CAP else ""
            out.append("warning: the brief asks for commands a research worker cannot run: " + ", ".join(bad[:CMD_CAP]) + more
                       + "; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
                       "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
                       "the output file), and put their output, or a file holding it, into the research brief (#1610)")
    if role == "writer":
        from superlite.feedback import rules as feedback_rules
        skip = _note_commands(sd, True) if sd is not None else set()
        asked = [c for c in writer_commands(feedback_rules.unquoted(text, sd)) if c not in skip]
        if asked:
            more = ", and %d more" % (len(asked) - CMD_CAP) if len(asked) > CMD_CAP else ""
            out.append("warning: the brief asks for commands a writer cannot run: " + ", ".join("`%s`" % c for c in asked[:CMD_CAP]) + more
                       + "; a writer has no shell, so write the limits any check among them enforces (such as a line length or a banned word) "
                       "into the brief, and run that check yourself on its Output file after it reports (#1702)")
    return out


def checker_preface(text: str) -> str:
    """The line prepended to a checker's brief when the brief names a simulator, else "" (#1363)."""
    ids = _udids(text)
    if not ids:
        return ""
    return (f"Your brief names simulator {', '.join(ids)}: say on your report's first line which device you checked on and, "
            "if it is not that one, why (#1363).")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
