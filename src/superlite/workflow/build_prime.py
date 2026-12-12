#!/usr/bin/env python3
"""Build the shared agent prime: byte-identical for the same inputs.

    build_prime.py --plan P [--spec S --sections "1,3,5"] [--out <plan's .superlite>/prime.md] [--tier haiku] [--prime full|slim|mini]

The prime kind is the tier's `prime` value in config/routing.json (sonnet: `slim`), or `--prime`:
  slim  rules, the plan header (title through **Spec:**), Global constraints, and per stable task its title, Owns,
        dependencies and Produces/Consumes lines. No plan body, diagrams or spec sections: nothing that goes stale.
        Agents get their own task text in the task message and read neighbours with `sl task Tn`. --spec is ignored.
  full  rules + the whole plan + the spec sections named by --sections (needs --spec for them).
  mini  (haiku) into .superlite/prime-haiku.md: constraints, stub spec and the interfaces of that tier's tasks.

`--plan` may be the run folder: stable.json, pool.json or plan.md names the plan file, else exit 2 (#508).
Without --out the prime goes to the plan's run folder (`state.plan_dir` of --plan, the folder `fleet spawn --plan` reads),
never to the cwd (#1116).
A plan header line `**Read first:** a, b` and the test-cmd.json list `read_first` put a `## Read first`
section into every prime kind: files each agent reads in full before its first task. An entry may end in a `(note)` after
its path (commas inside it do not split the line); the note is listed with the path as a hint (#1300).
Every prime kind carries the lead brief's "copy this sentence into every worker brief." sentences (`findings.worker_rules`)
as `## Worker rules (from the lead brief)` right after the standing note, minus those the prime's plan text (full) or
Global constraints (slim, mini) already hold; none left means no section (#1310).
Prints `sha256 size`. No timestamps; CRLF becomes LF, trailing spaces are
stripped, and spec sections go in document order whatever order they are
listed in. Stdlib only.
"""
from __future__ import annotations
import argparse
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from superlite.core.plan import Plan

DEFAULT_OUT = ".superlite/prime.md"
MINI_OUT = ".superlite/prime-haiku.md"
DEFAULT_MAX_BYTES = 120_000
FG = "- Run the verify command your task message names; start it with --background, then run its printed `wait:` line in the foreground (never as a background command) and end your turn only after that line reports."

PREAMBLE = """\
# superlite prime

You are an implementer subagent in a superlite run. This prime is identical
for every agent in the run; the task you are given follows it.

Rules:
- Build only what your task owns (its `Owns` files). Never edit other files.
- Edit only files under Root (above), by absolute paths that start with Root. A copy of the same file elsewhere (the main checkout, the folder that holds sl) is not yours, even when your shell's cwd is there.
- `git status` showing files changed against HEAD is the run's normal state (other tasks' and the coordinator's uncommitted work), never stale files: never revert, restore or stash a file you did not change. `git checkout`, `git restore` and `git stash` are denied to workers; undo your own edit by editing it back.
- Test first: write the failing test, run it, implement, run it again.
- Red run first: run your new tests through the verify command before you write the code they test, and see them fail for the right reason. A test written together with its code, or one that passes at once, has no red run yet: break the code on purpose, run it red, then restore the code. Your report's `Red run:` line copies that run's summary line (for example `tests (fast): 0 passed, 1 failed`), or says `none - no test`.
- Run only fast, focused tests. Slow suites run later through run_tests.py.
- Run the verify command your task message names; start it with --background, then run its printed `wait:` line in the foreground (never as a background command) and end your turn only after that line reports.
- Code to the interface stubs and the plan's Consumes and Produces lines.
  Never change a signature without a coordinator ruling.
- Log every unexpected failure, workaround or guess with `sl incident add`.
- Do not commit. The coordinator records a checkpoint with `sl commit_task`.
- Kill processes by PID only. Never use taskkill /IM, pkill or killall.
- Do the task that follows this prime in your first message. A message that asks only for READY: reply READY, then wait for your task.
- Finish with DONE, DONE_WITH_CONCERNS, BLOCKED or NEEDS_CONTEXT, in at most
  200 words, with no file contents or logs.
"""

PREAMBLE_SLIM = """\
# superlite prime (slim)

You are an implementer subagent in a superlite run. This prime is identical for every agent in the run.
It holds only the rules and what does not change; your task comes in the message that names this prime, or after a READY handshake.

Rules:
- Build only what your task owns (its `Owns` files). Never edit other files.
- Edit only files under Root (above), by absolute paths that start with Root. A copy of the same file elsewhere (the main checkout, the folder that holds sl) is not yours, even when your shell's cwd is there.
- `git status` showing files changed against HEAD is the run's normal state (other tasks' and the coordinator's uncommitted work), never stale files: never revert, restore or stash a file you did not change. `git checkout`, `git restore` and `git stash` are denied to workers; undo your own edit by editing it back.
- Test first: write the failing test, run it, implement, run it again.
- Red run first: run your new tests through the verify command before you write the code they test, and see them fail for the right reason. A test written together with its code, or one that passes at once, has no red run yet: break the code on purpose, run it red, then restore the code. Your report's `Red run:` line copies that run's summary line (for example `tests (fast): 0 passed, 1 failed`), or says `none - no test`.
- Run only fast, focused tests. Slow suites run later through run_tests.py.
- Run the verify command your task message names; start it with --background, then run its printed `wait:` line in the foreground (never as a background command) and end your turn only after that line reports.
- Code to the Consumes and Produces lines of your task (`sl task Tn` prints them).
  Never change a signature without a coordinator ruling.
- Your task text is in your task message, generated from the current plan. To read a neighbour, run
  `$SUPERLITE/skills/subagent-driven-development/scripts/sl task Tn --plan PLAN` (SUPERLITE and PLAN
  are in your task message): it prints Tn's block and the Produces lines of every task Tn consumes. Reply
  NEEDS_CONTEXT to the coordinator only when that does not answer it.
- Log every unexpected failure, workaround or guess with `sl incident add`.
- Do not commit. The coordinator records a checkpoint with `sl commit_task`.
- Kill processes by PID only. Never use image-name or pattern kills.
- Do the task that follows this prime in your first message. A message that asks only for READY: reply READY, then wait for your task.
- Finish with DONE, DONE_WITH_CONCERNS, BLOCKED or NEEDS_CONTEXT, in at most
  200 words, with no file contents or logs.
"""

PREAMBLE_MINI = """# superlite prime (mini)

You are a lane implementer in a superlite run: you take small, fully specified tasks. This prime is
identical for every lane agent in the run; the task you are given follows it. The full plan and spec
are not in your context: your task message and this prime state everything you need.

Rules:
- Build only what your task owns (its `Owns` files). Never edit other files.
- Edit only files under Root, by absolute paths. A dirty `git status` is the run's normal state: never revert, restore or stash a file you did not change (`git checkout`, `git restore` and `git stash` are denied).
- Test first, run only the fast focused tests, code to the interfaces below. Never change a signature.
- Red run first: run your new tests through the verify command before you write the code they test, and see them fail for the right reason. A test written together with its code, or one that passes at once, has no red run yet: break the code on purpose, run it red, then restore the code. Your report's `Red run:` line copies that run's summary line (for example `tests (fast): 0 passed, 1 failed`), or says `none - no test`.
- Run the verify command your task message names; start it with --background, then run its printed `wait:` line in the foreground (never as a background command) and end your turn only after that line reports.
- Do not commit. Kill processes by PID only.
- Do the task that follows this prime in your first message. A message that asks only for READY: reply READY, then wait for your task.
- Finish with DONE, DONE_WITH_CONCERNS, BLOCKED or NEEDS_CONTEXT in at most 200 words.
"""

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def die(msg: object, code: int = 2) -> NoReturn:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def normalize(text: str) -> str:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(ln.rstrip(" \t") for ln in text.split("\n")).strip("\n")


def read(path: str | Path) -> str:
    p = Path(path)
    if not p.is_file():
        die(f"file not found: {path}")
    return normalize(p.read_text(encoding="utf-8"))


def _heading_key(text: str) -> str | None:
    """Leading section number of a heading (`5.`, `4.1`, `§10`), else None."""
    m = re.match(r"^(?:§\s*)?(\d+(?:\.\d+)*)(?=[.\s:)]|$)", text)
    key: str | None = m.group(1) if m else None
    return key


def split_sections(spec: str) -> tuple[list[str], list[tuple[int, str, int, int]]]:  # the inner scan is quadratic for nested headings
    """[(level, heading text, start, end)] over lines; end is exclusive."""
    lines = spec.split("\n")
    heads: list[tuple[int, str, int]] = []
    fence = False
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else _HEADING.match(ln)
        if m:
            heads.append((len(m.group(1)), m.group(2), i))
    out: list[tuple[int, str, int, int]] = []
    for n, (lvl, text, start) in enumerate(heads):
        end = len(lines)
        for lvl2, _, s2 in heads[n + 1:]:
            if lvl2 <= lvl:
                end = s2
                break
        out.append((lvl, text, start, end))
    return lines, out


def top_sections(secs: Sequence[tuple[int, str, int, int]]) -> list[int]:
    """Indexes of the top section level, below a lone title heading: the sections a number counts when none is numbered."""
    levels = sorted({lvl for lvl, _, _, _ in secs})
    if not levels:
        return []
    top = levels[0]
    if len(levels) > 1 and sum(lvl == top for lvl, _, _, _ in secs) == 1:  # a single `# Title`
        top = levels[1]
    return [i for i, (lvl, _, _, _) in enumerate(secs) if lvl == top]


def select_sections(spec: str, wanted: Iterable[str]) -> list[str]:
    lines, secs = split_sections(spec)
    chosen = {}
    numbered = any(_heading_key(text) for _, text, _, _ in secs)
    ordinal = top_sections(secs)
    for token in wanted:
        want = token.lstrip("§").lower()
        hit = None
        if not numbered and want.isdigit():  # an unnumbered spec (a review plan): N is the N-th top section
            n = int(want)
            hit = ordinal[n - 1] if 1 <= n <= len(ordinal) else None
            if hit is None:
                die(f"spec section not found: {token}; sections: " + "; ".join(f"{k}. {secs[i][1]}" for k, i in enumerate(ordinal[:20], 1)))
            chosen[hit] = True
            continue
        for idx, (lvl, text, _, _) in enumerate(secs):
            if _heading_key(text) == want or (
                    not re.fullmatch(r"\d+(?:\.\d+)*", want)
                    and text.lower().startswith(want)):
                hit = idx
                break
        if hit is None:
            die(f"spec section not found: {token}; sections: " + "; ".join(text for _, text, _, _ in secs[:20]))
        chosen[hit] = True
    picked = sorted(chosen)
    # drop sections nested inside another chosen one (already included)
    keep = [i for i in picked
            if not any(j != i and secs[j][2] <= secs[i][2] < secs[j][3]
                       for j in picked)]
    return ["\n".join(lines[secs[i][2]:secs[i][3]]).strip("\n") for i in keep]


LAUNCH_NOTE = 'test-cmd.json "launch" must map each platform to {"worker": true|false, "data": "...", "why": "..."}; ignored'
LAUNCH_HEAD = ("## Running the app\n\nHow a worker reaches the app's states, per platform, as /superlite:setup recorded them in "
               "`.superlite/test-cmd.json` (`launch`). Reach a UI state only this way or the way your task names; "
               "never launch the app on a platform marked no.")


def _flat(s: str) -> str:
    return " ".join(s.split())


def launch_section(root: str | Path) -> str:
    """`## Running the app` from the run root's test-cmd.json `launch` map (the main checkout's from a linked worktree); "" when none."""
    from superlite.testing import testcmd
    cfg, source, _ = testcmd.config_source(Path(root))
    launch = cfg.get("launch") if source == "test-cmd.json" and isinstance(cfg, dict) else None
    if launch is None:
        return ""
    bad = not isinstance(launch, dict)
    items = []
    for name, val in ({} if bad else launch).items():
        if isinstance(val, str) and _flat(val):
            items.append(f"- {_flat(str(name))}: {_flat(val)}")
        elif isinstance(val, dict):
            w, why, data = val.get("worker"), val.get("why"), val.get("data")
            if w is True:
                txt = "a worker may launch it"
            elif w is False:
                txt = "no worker launch" + (f" ({_flat(why)})" if isinstance(why, str) and _flat(why) else "")
            else:
                txt = "worker launch not recorded"
            if isinstance(data, str) and _flat(data):
                txt += f"; data: {_flat(data)}"
            items.append(f"- {_flat(str(name))}: {txt}")
        else:
            bad = True
    if bad:
        print(LAUNCH_NOTE, file=sys.stderr)
    return LAUNCH_HEAD + "\n\n" + "\n".join(items) if items else ""


READ_FIRST_HEAD = ("## Read first\n\nRead each of these files in full before your first task; they are not in this prime.")
READ_FIRST_NOTE = 'test-cmd.json "read_first" must be a list of paths; ignored'


def read_first_entries(text: str) -> list[str]:
    """The entries of a Read first line: split at commas outside parentheses, stripped, empty ones dropped."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(depth - 1, 0)
        elif ch == "," and not depth:
            out.append(text[start:i])  # over all iterations
            start = i + 1
    out.append(text[start:])
    return [x.strip() for x in out if x.strip()]


def split_note(entry: str, root: str | Path) -> tuple[str, str]:
    """(path, note) of one Read first entry; note "" when it has none or the whole entry names an existing file."""
    whole = entry.strip().strip("`").strip()
    if not whole.endswith(")") or os.path.exists(Path(root) / Path(os.path.expanduser(whole))):
        return whole, ""
    depth = 0
    for i in range(len(whole) - 1, 0, -1):
        depth += {")": 1, "(": -1}.get(whole[i], 0)
        if not depth:  # whole[i] opens the final parenthesis
            path = whole[:i].strip().strip("`").strip()
            if path and whole[i - 1] in " \t`":
                return path, whole[i + 1:-1].strip()
            break
    return whole, ""


def read_first_section(plan: str, root: str | Path) -> str:
    """`## Read first` from the plan header's `**Read first:**` line (before the first `## ` heading) and test-cmd.json `read_first`; "" when none."""
    from superlite.testing import testcmd
    raw = []
    for ln in plan.replace("\r\n", "\n").split("\n"):
        if ln.startswith("## "):
            break
        m = re.match(r"^\*\*Read first:\*\*(.*)$", ln)
        if m:
            raw += read_first_entries(m.group(1))
    cfg, source, _ = testcmd.config_source(Path(root))
    extra = cfg.get("read_first") if source == "test-cmd.json" and isinstance(cfg, dict) else None
    if extra is not None:
        if isinstance(extra, list) and all(isinstance(x, str) for x in extra):
            raw += [x.strip() for x in extra]
        else:
            print(READ_FIRST_NOTE, file=sys.stderr)
    notes = {}  # path -> note, in first-seen order
    for x in raw:
        path, note = split_note(x, root)
        if not path:
            continue
        q = Path(path).expanduser()
        q = q if q.is_absolute() else Path(root) / q
        key = q.as_posix()
        if key not in notes and not os.path.exists(q):
            print(f"build_prime: read first: {key} not found", file=sys.stderr)
        notes[key] = notes.get(key) or note  # the first note wins
    lines = [f"- {k} ({v})" if v else f"- {k}" for k, v in notes.items()]
    return READ_FIRST_HEAD + "\n\n" + "\n".join(lines) if lines else ""


def note_section(sd: str | Path | None, skip: Iterable[str] = ()) -> str:
    """`## Standing note` from the standing-note lines of `<sd>/briefs/lead.md`, minus lines equal (stripped) to one in `skip`; "" when none is left."""
    from superlite.feedback import rules as feedback_rules
    lines = feedback_rules.standing_note(Path(sd)) if sd is not None else []
    drop = {x.strip() for x in skip}
    lines = [ln for ln in lines if ln.strip() not in drop]
    return "## Standing note\n\n" + "\n".join(lines) if lines else ""


def rules_section(sd: str | Path | None, skip: Iterable[str] = ()) -> str:
    """`## Worker rules` of the lead brief's sentences, minus those standing in a line of `skip`; "" when none is left."""
    from superlite.feedback import rules as feedback_rules
    rules = feedback_rules.worker_rules(Path(sd)) if sd is not None else []
    have = [feedback_rules._note_key(x) for x in skip]  # list markers dropped on both sides
    rules = [r for r in rules if not any(feedback_rules._note_key(r) in x for x in have)]
    return "## Worker rules (from the lead brief)\n\n" + "\n".join(rules) if rules else ""


def corrections_section(root: str | Path) -> str:
    """`## Corrections (binding, from the user)` of the project's corrections file; "" when absent, oversize or on any error."""
    try:  # fail open
        from superlite.orchestrator import corrections
        return corrections.section(Path(root)) or ""
    except Exception:
        return ""


def verdict_line(root: str | Path) -> str:
    """The `- Verdict:` rule for a Swift project (the resolved test command, 80 characters at most); "" otherwise or when resolve fails."""
    from superlite.testing import testcmd
    try:
        spec: dict[str, Any] | None = testcmd.resolve(root)
    except Exception:  # a broken config adds no line
        return ""
    if not spec or spec.get("language") != "swift" or not spec.get("command"):
        return ""
    return (f"- Verdict: sl run_tests runs the project's test command ({spec['command'][:80]}); a build pool may run it on another Mac. "
            "A product build, simulator or device run stays on this machine and is no proof unless your task names it.")


def preview_line(root: str | Path) -> str:
    """The `- Previews:` rule for a linked worktree whose workers get the xcode server; "" otherwise or on any error."""
    try:  # fail open
        from superlite.workflow import previews as workflow_previews
        main = workflow_previews.worktree_previews(root)
    except Exception:
        return ""
    if not main:
        return ""
    return (f"- Previews: RenderPreview cannot show this run's views: it renders the workspace Xcode has open, the main checkout {Path(main).as_posix()}, "
            "not this linked worktree. Never list or run it as a step and never report a preview as unrendered; "
            "the checker renders this run's previews into .superlite/render/ (plan section Running-app checks, reach: preview).")


def with_root(preamble: str, plan: str | Path) -> str:
    """The preamble with one `Root: <abs run root>` line before its `Rules:` paragraph (the plan's toplevel, POSIX)."""
    from superlite.core import plan as core_plan
    root = core_plan.stable_root(str(plan)).resolve().as_posix()
    text = normalize(preamble).replace("\n\nRules:", f"\n\nRoot: {root}\n\nRules:", 1)
    line = "\n".join(x for x in (verdict_line(root), preview_line(root)) if x)
    return text.replace(FG + "\n", FG + "\n" + line + "\n", 1) if line else text


def build(plan: str, spec: str | None, sections: list[str], sd: str | Path | None = None) -> bytes:
    parts = [with_root(PREAMBLE, plan)]
    from superlite.core import plan as core_plan
    rf = read_first_section(read(plan), core_plan.stable_root(str(plan)))
    parts += [rf] if rf else []
    nt_ = note_section(sd)
    parts += [nt_] if nt_ else []
    wr_ = rules_section(sd, skip=read(plan).split("\n"))
    parts += [wr_] if wr_ else []
    cs_ = corrections_section(core_plan.stable_root(str(plan)))
    parts += [cs_] if cs_ else []
    launch = launch_section(core_plan.stable_root(str(plan)))
    parts += ([launch] if launch else []) + ["## Plan\n\n" + read(plan)]
    if sections:
        assert spec is not None  # main refuses --sections without --spec
        chunks = select_sections(read(spec), sections)
        parts.append("## Spec sections\n\n" + "\n\n".join(normalize(c) for c in chunks))
    return ("\n\n".join(parts) + "\n").encode("utf-8")


PRIME_KINDS = ("full", "slim", "mini")


def prime_kind(tier: str) -> str:
    """The tier's `prime` value in config/routing.json; `full` when the tier or value is absent or unknown."""
    from superlite.orchestrator import routing
    kind: str | None = (routing.load_cfg().get("tiers", {}).get(tier) or {}).get("prime")
    return kind if kind is not None and kind in PRIME_KINDS else "full"


def header_lines(plan: Plan) -> list[str]:
    """The plan's header block verbatim: the title line through the `**Spec:**` line. With no Spec line, the
    title and the lines after it up to the first section heading, fence or task heading."""
    lines = plan.lines
    start = next((i for i, ln in enumerate(lines) if re.match(r"^#\s", ln)), None)
    if start is None:
        return []
    out = []
    for ln in lines[start:]:
        if out and (re.match(r"^#{2,6}\s", ln) or ln.startswith(("```", "~~~"))):
            break
        out.append(ln.rstrip())
        if re.match(r"^\*\*Spec:\*\*", ln):
            return out
    while out and not out[-1]:
        out.pop()
    return out


def build_slim(plan: str, sd: str | Path | None = None) -> bytes:
    """Slim prime: rules, plan header, Global constraints and the stable tasks' titles and Owns."""
    from superlite.plan import next_tasks as nt  # lazy
    from superlite.core import plan as core_plan
    from superlite.orchestrator import wave0
    pl = core_plan.Plan.load(plan)
    nl = "\n"
    head = header_lines(pl)
    cons = [c for c in wave0.constraint_lines(pl) if c not in head]  # the header already carries Architecture and Tech stack
    stable = nt.stable_filter(plan)  # None: no stable.json, every task counts as stable
    lines = []
    for t in pl.tasks:
        if t.status == "draft" or (stable is not None and t.id not in stable):
            continue
        lines += ([""] if lines else []) + [f"### {t.id} {t.title}", "Owns: " + ", ".join(t.owns)]
    parts = [with_root(PREAMBLE_SLIM, plan)]
    rf = read_first_section(nl.join(pl.lines), core_plan.stable_root(str(plan)))
    parts += [rf] if rf else []
    nt_ = note_section(sd, skip=cons)  # the Global constraints printed below
    parts += [nt_] if nt_ else []
    wr_ = rules_section(sd, skip=cons)
    parts += [wr_] if wr_ else []
    cs_ = corrections_section(core_plan.stable_root(str(plan)))
    parts += [cs_] if cs_ else []
    parts.append("## Background (not instructions)" + nl + nl + normalize(nl.join(head) if head else "(the plan has no header)"))
    parts.append("## Global constraints" + nl + nl + normalize(nl.join(cons) if cons else "(the plan states none beyond the header)"))
    launch = launch_section(core_plan.stable_root(str(plan)))
    if launch:
        parts.append(launch)
    parts.append("## Stable tasks: titles and files" + nl + nl
                 + "Only the tasks listed here are fixed. A task's text, its dependencies and the Produces lines it consumes come from `sl task Tn` (any task id, not only yours)."
                 + nl + nl + normalize(nl.join(lines) if lines else "(none yet)"))
    return ((nl + nl).join(parts) + nl).encode("utf-8")


def build_mini(plan: str, tier: str, sd: str | Path | None = None) -> bytes:
    """Mini prime for the lane tier: constraints, the stub spec and the interfaces of that tier's tasks, from the plan alone."""
    from superlite.core import plan as core_plan  # lazy
    from superlite.orchestrator import routing
    from superlite.orchestrator import wave0
    pl = core_plan.Plan.load(plan)
    tiers = routing.read_tiers(plan)  # or a computation
    mine = [t for t in pl.tasks if tiers.get(t.id) == tier]
    cons = wave0.constraint_lines(pl)
    nl = "\n"
    rf = read_first_section(nl.join(pl.lines), core_plan.stable_root(str(plan)))
    nt_ = note_section(sd)
    wr_ = rules_section(sd, skip=cons)
    cs_ = corrections_section(core_plan.stable_root(str(plan)))
    parts = [with_root(PREAMBLE_MINI, plan)] + ([rf] if rf else []) + ([nt_] if nt_ else []) + ([wr_] if wr_ else []) + ([cs_] if cs_ else []) + ["## Constraints" + nl + nl + normalize(nl.join(cons) if cons else "(the plan states none)"),
             "## Stub spec" + nl + nl + "```yaml" + nl + normalize(wave0.stub_spec(pl, core_plan.stable_root(plan))) + nl + "```"]
    lines = []
    for t in mine:
        lines.append(f"### {t.id} {t.title}")
        lines.append("Owns: " + ", ".join(t.owns))
        lines += [f"Produces: {x}" for x in wave0.raw_items(t, "produces")] + [f"Consumes: {x}" for x in wave0.raw_items(t, "consumes")]
    parts.append("## Interfaces your tasks touch" + nl + nl + normalize(nl.join(lines) if lines else "(none yet)"))
    return ((nl + nl).join(parts) + nl).encode("utf-8")


DIGEST_FILE = "prime-constraints.sha256"


def constraints_digest(plan: Plan) -> str:
    """sha256 of the plan's Global constraints lines (`wave0.constraint_lines`), the text a prime carries."""
    from superlite.orchestrator import wave0
    return hashlib.sha256("\n".join(wave0.constraint_lines(plan)).encode()).hexdigest()


def prime_stale(plan_path: str | Path) -> bool:
    """True when the plan's Global constraints differ from those the last build_prime wrote; False when unknown (#1380)."""
    try:
        from superlite.core import plan as core_plan
        from superlite.core import state
        d = state.plan_dir(plan_path)
        if not (d / "prime.md").is_file() and not (d / "prime-haiku.md").is_file():
            return False
        saved = (d / DIGEST_FILE).read_text(encoding="utf-8").strip()
        return bool(saved) and saved != constraints_digest(core_plan.Plan.load(str(plan_path)))
    except Exception:  # an unreadable plan or file is never stale
        return False


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # parser setup
    ap.add_argument("--plan", required=True)
    ap.add_argument("--spec")
    ap.add_argument("--sections", default="")
    ap.add_argument("--out")  # default: the plan's run folder
    ap.add_argument("--tier", default="sonnet", help="tier whose prime to build; its kind is the `prime` value in config/routing.json "
                    "(sonnet: slim, haiku: mini)")
    ap.add_argument("--prime", choices=PRIME_KINDS, help="override the tier's prime kind (full = whole plan + the --sections spec text)")
    ap.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    a = ap.parse_args(argv)
    from superlite.orchestrator import orchestrator
    from superlite.core import state
    given = a.plan  # the value as passed: its run folder is where the prime goes (#1116)
    if Path(a.plan).is_dir():  # a run folder names its plan file (#508)
        found = orchestrator.plan_file(state.plan_dir(a.plan))
        if found is None:
            die(f"--plan {a.plan} is a run folder with no plan file (stable.json, pool.json or plan.md name none); pass the plan file")
        a.plan = str(found)
    blocked = orchestrator.require(a.plan, "build_prime")  # human mode waits for approval
    if blocked:
        return blocked
    wanted = [s.strip() for s in a.sections.split(",") if s.strip()]
    if wanted and not a.spec:
        die("--sections needs --spec")
    kind = a.prime or prime_kind(a.tier)
    base = Path(a.out).parent if a.out else state.plan_dir(given)
    if not a.prime and kind != "mini":  # a lane build: the next big enough one takes a pending experiment (#53)
        from superlite.metrics import experiment
        claim = experiment.claim(a.plan, base)
        if claim:
            kind = claim.get("prime") if claim.get("prime") in ("full", "slim") else kind
            print(f"experiment {claim.get('id')}: this run uses --prime {kind}"
                  + (f" and --batch {claim['batch']} (dispatch applies it)" if claim.get("batch") else ""), file=sys.stderr)
    mini = kind == "mini"
    from superlite.core import plan as core_plan
    out = (Path(MINI_OUT if mini and a.out == DEFAULT_OUT else a.out) if a.out
           else base / ("prime-haiku.md" if mini else "prime.md"))
    sd = out.parent  # the note lives in <sd>/briefs/lead.md
    writes = []  # (path, bytes, label)
    try:
        data = (build_mini(a.plan, a.tier, sd) if mini else build_slim(a.plan, sd) if kind == "slim"
                else build(a.plan, a.spec, wanted, sd))
        writes.append((out, data, ""))
        if not mini:  # one dispatch round sends both tiers (#735)
            from superlite.orchestrator import routing
            try:  # a plan without a taskgraph has no haiku task
                has_haiku = "haiku" in routing.read_tiers(a.plan).values()
            except (SystemExit, core_plan.PlanError, ValueError, OSError):
                has_haiku = False
            if has_haiku:
                writes.append((out.parent / Path(MINI_OUT).name, build_mini(a.plan, "haiku", sd), " prime-haiku.md"))
    except core_plan.PlanError as e:
        die(str(e))
    for _, data, _ in writes:
        if len(data) > a.max_bytes:
            die(f"prime is {len(data)} bytes, over the {a.max_bytes} cap; "
                "move spec excerpts to referenced paths", 1)
    out.parent.mkdir(parents=True, exist_ok=True)  # filesystem call
    for path, data, label in writes:
        path.write_bytes(data)
        print(f"{hashlib.sha256(data).hexdigest()} {len(data)}{label}")  # sha256
    try:  # the digest a later `sl task` compares against; a mini-only build leaves prime.md and its digest alone
        if mini:
            return 0
        (out.parent / DIGEST_FILE).write_text(constraints_digest(core_plan.Plan.load(a.plan)) + "\n", encoding="utf-8")
    except (core_plan.PlanError, OSError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
