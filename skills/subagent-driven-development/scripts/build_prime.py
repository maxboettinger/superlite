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
# Complexity notation:
#   B = bytes of plan + spec read, L = lines in the spec, H = headings in the spec, w = width of one line,
#   n = length of the text being processed, S = sections requested (--sections), K = sections chosen,
#   out = bytes of the prime written
from __future__ import annotations  # O(1)
import argparse  # O(1)
import hashlib  # O(1)
import os  # O(1)
import re  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, NoReturn  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Iterable, Sequence  # O(1)

    from plan_tools import Plan  # O(1)

DEFAULT_OUT = ".superlite/prime.md"  # O(1)
MINI_OUT = ".superlite/prime-haiku.md"  # O(1)
DEFAULT_MAX_BYTES = 120_000  # O(1)
FG = "- Run the verify command your task message names; start it with --background, then run its printed `wait:` line in the foreground (never as a background command) and end your turn only after that line reports."  # O(1)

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
- Reply READY after reading this prime, then wait for your task.
- Finish with DONE, DONE_WITH_CONCERNS, BLOCKED or NEEDS_CONTEXT, in at most
  200 words, with no file contents or logs.
"""

PREAMBLE_SLIM = """\
# superlite prime (slim)

You are an implementer subagent in a superlite run. This prime is identical for every agent in the run.
It holds only the rules and what does not change; your task arrives by message after you reply READY.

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
- Reply READY after reading this prime, then wait for your task.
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
- Reply READY after reading this prime, then wait for your task. Finish with DONE, DONE_WITH_CONCERNS,
  BLOCKED or NEEDS_CONTEXT in at most 200 words.
"""

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")  # O(1)


def die(msg: object, code: int = 2) -> NoReturn:  # O(1)
    print(f"error: {msg}", file=sys.stderr)  # O(1)
    sys.exit(code)  # O(1)


def normalize(text: str) -> str:  # O(n)
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")  # O(n)
    return "\n".join(ln.rstrip(" \t") for ln in text.split("\n")).strip("\n")  # O(n)


def read(path: str | Path) -> str:  # O(bytes read)
    p = Path(path)  # O(1)
    if not p.is_file():  # O(1) stat
        die(f"file not found: {path}")  # O(1)
    return normalize(p.read_text(encoding="utf-8"))  # O(bytes read)


def _heading_key(text: str) -> str | None:  # O(w)
    """Leading section number of a heading (`5.`, `4.1`, `§10`), else None."""  # O(1)
    m = re.match(r"^(?:§\s*)?(\d+(?:\.\d+)*)(?=[.\s:)]|$)", text)  # O(w)
    key: str | None = m.group(1) if m else None  # O(1)
    return key  # O(1)


def split_sections(spec: str) -> tuple[list[str], list[tuple[int, str, int, int]]]:  # O(L + H^2): the inner scan is quadratic for nested headings
    """[(level, heading text, start, end)] over lines; end is exclusive."""  # O(1)
    lines = spec.split("\n")  # O(B)
    heads: list[tuple[int, str, int]] = []  # O(1)
    fence = False  # O(1)
    for i, ln in enumerate(lines):  # O(L) iterations
        if ln.lstrip().startswith(("```", "~~~")):  # O(w)
            fence = not fence  # O(1)
        m = None if fence else _HEADING.match(ln)  # O(w)
        if m:  # O(1)
            heads.append((len(m.group(1)), m.group(2), i))  # O(1)
    out: list[tuple[int, str, int, int]] = []  # O(1)
    for n, (lvl, text, start) in enumerate(heads):  # O(H) iterations
        end = len(lines)  # O(1)
        for lvl2, _, s2 in heads[n + 1:]:  # O(H) iterations worst case (scan to next same-or-higher heading)
            if lvl2 <= lvl:  # O(1)
                end = s2  # O(1)
                break  # O(1)
        out.append((lvl, text, start, end))  # O(1)
    return lines, out  # O(1)


def top_sections(secs: Sequence[tuple[int, str, int, int]]) -> list[int]:  # O(H)
    """Indexes of the top section level, below a lone title heading: the sections a number counts when none is numbered."""
    levels = sorted({lvl for lvl, _, _, _ in secs})  # O(H)
    if not levels:  # O(1)
        return []  # O(1)
    top = levels[0]  # O(1)
    if len(levels) > 1 and sum(lvl == top for lvl, _, _, _ in secs) == 1:  # a single `# Title` | O(H)
        top = levels[1]  # O(1)
    return [i for i, (lvl, _, _, _) in enumerate(secs) if lvl == top]  # O(H)


def select_sections(spec: str, wanted: Iterable[str]) -> list[str]:  # O(L + H^2 + S*H*w + K^2 + out)
    lines, secs = split_sections(spec)  # O(L + H^2)
    chosen = {}  # O(1)
    numbered = any(_heading_key(text) for _, text, _, _ in secs)  # O(H*w)
    ordinal = top_sections(secs)  # O(H)
    for token in wanted:  # O(S) iterations
        want = token.lstrip("§").lower()  # O(w)
        hit = None  # O(1)
        if not numbered and want.isdigit():  # an unnumbered spec (a review plan): N is the N-th top section | O(w)
            n = int(want)  # O(1)
            hit = ordinal[n - 1] if 1 <= n <= len(ordinal) else None  # O(1)
            if hit is None:  # O(1)
                die(f"spec section not found: {token}; sections: " + "; ".join(f"{k}. {secs[i][1]}" for k, i in enumerate(ordinal[:20], 1)))  # O(w)
            chosen[hit] = True  # O(1)
            continue  # O(1)
        for idx, (lvl, text, _, _) in enumerate(secs):  # O(H) iterations per token
            if _heading_key(text) == want or (  # O(w) regex
                    not re.fullmatch(r"\d+(?:\.\d+)*", want)  # O(w) regex
                    and text.lower().startswith(want)):  # O(w)
                hit = idx  # O(1)
                break  # O(1)
        if hit is None:  # O(1)
            die(f"spec section not found: {token}; sections: " + "; ".join(text for _, text, _, _ in secs[:20]))  # O(w)
        chosen[hit] = True  # O(1)
    picked = sorted(chosen)  # O(K log K)
    # drop sections nested inside another chosen one (already included)
    keep = [i for i in picked  # O(K) iterations
            if not any(j != i and secs[j][2] <= secs[i][2] < secs[j][3]  # O(K) per iteration (any over picked)
                       for j in picked)]  # O(K) per iteration
    return ["\n".join(lines[secs[i][2]:secs[i][3]]).strip("\n") for i in keep]  # O(out)


LAUNCH_NOTE = 'test-cmd.json "launch" must map each platform to {"worker": true|false, "data": "...", "why": "..."}; ignored'  # O(1)
LAUNCH_HEAD = ("## Running the app\n\nHow a worker reaches the app's states, per platform, as /superlite:setup recorded them in "  # O(1)
               "`.superlite/test-cmd.json` (`launch`). Reach a UI state only this way or the way your task names; "
               "never launch the app on a platform marked no.")


def _flat(s: str) -> str:  # O(n)
    return " ".join(s.split())  # O(n)


def launch_section(root: str | Path) -> str:  # O(file + p*n)
    """`## Running the app` from the run root's test-cmd.json `launch` map (the main checkout's from a linked worktree); "" when none."""
    import testcmd  # O(1)
    cfg, source, _ = testcmd.config_source(Path(root))  # O(file)
    launch = cfg.get("launch") if source == "test-cmd.json" and isinstance(cfg, dict) else None  # O(1)
    if launch is None:  # O(1)
        return ""  # O(1)
    bad = not isinstance(launch, dict)  # O(1)
    items = []  # O(1)
    for name, val in ({} if bad else launch).items():  # O(p) iterations
        if isinstance(val, str) and _flat(val):  # O(n)
            items.append(f"- {_flat(str(name))}: {_flat(val)}")  # O(n)
        elif isinstance(val, dict):  # O(1)
            w, why, data = val.get("worker"), val.get("why"), val.get("data")  # O(1)
            if w is True:  # O(1)
                txt = "a worker may launch it"  # O(1)
            elif w is False:  # O(1)
                txt = "no worker launch" + (f" ({_flat(why)})" if isinstance(why, str) and _flat(why) else "")  # O(n)
            else:  # O(1)
                txt = "worker launch not recorded"  # O(1)
            if isinstance(data, str) and _flat(data):  # O(n)
                txt += f"; data: {_flat(data)}"  # O(n)
            items.append(f"- {_flat(str(name))}: {txt}")  # O(n)
        else:  # O(1)
            bad = True  # O(1)
    if bad:  # O(1)
        print(LAUNCH_NOTE, file=sys.stderr)  # O(1)
    return LAUNCH_HEAD + "\n\n" + "\n".join(items) if items else ""  # O(p*n)


READ_FIRST_HEAD = ("## Read first\n\nRead each of these files in full before your first task; they are not in this prime.")  # O(1)
READ_FIRST_NOTE = 'test-cmd.json "read_first" must be a list of paths; ignored'  # O(1)


def read_first_entries(text: str) -> list[str]:  # O(w)
    """The entries of a Read first line: split at commas outside parentheses, stripped, empty ones dropped."""
    out, depth, start = [], 0, 0  # O(1)
    for i, ch in enumerate(text):  # O(w) iterations
        if ch == "(":  # O(1)
            depth += 1  # O(1)
        elif ch == ")":  # O(1)
            depth = max(depth - 1, 0)  # O(1)
        elif ch == "," and not depth:  # O(1)
            out.append(text[start:i])  # O(w) over all iterations
            start = i + 1  # O(1)
    out.append(text[start:])  # O(w)
    return [x.strip() for x in out if x.strip()]  # O(w)


def split_note(entry: str, root: str | Path) -> tuple[str, str]:  # O(w)
    """(path, note) of one Read first entry; note "" when it has none or the whole entry names an existing file."""
    whole = entry.strip().strip("`").strip()  # O(w)
    if not whole.endswith(")") or os.path.exists(Path(root) / Path(os.path.expanduser(whole))):  # O(w) + stat
        return whole, ""  # O(1)
    depth = 0  # O(1)
    for i in range(len(whole) - 1, 0, -1):  # O(w) iterations
        depth += {")": 1, "(": -1}.get(whole[i], 0)  # O(1)
        if not depth:  # O(1): whole[i] opens the final parenthesis
            path = whole[:i].strip().strip("`").strip()  # O(w)
            if path and whole[i - 1] in " \t`":  # O(1)
                return path, whole[i + 1:-1].strip()  # O(w)
            break  # O(1)
    return whole, ""  # O(1)


def read_first_section(plan: str, root: str | Path) -> str:  # O(L + file + r*w)
    """`## Read first` from the plan header's `**Read first:**` line (before the first `## ` heading) and test-cmd.json `read_first`; "" when none."""
    import testcmd  # O(1)
    raw = []  # O(1)
    for ln in plan.replace("\r\n", "\n").split("\n"):  # O(L) iterations
        if ln.startswith("## "):  # O(1)
            break  # O(1)
        m = re.match(r"^\*\*Read first:\*\*(.*)$", ln)  # O(w)
        if m:  # O(1)
            raw += read_first_entries(m.group(1))  # O(w)
    cfg, source, _ = testcmd.config_source(Path(root))  # O(file)
    extra = cfg.get("read_first") if source == "test-cmd.json" and isinstance(cfg, dict) else None  # O(1)
    if extra is not None:  # O(1)
        if isinstance(extra, list) and all(isinstance(x, str) for x in extra):  # O(r)
            raw += [x.strip() for x in extra]  # O(r)
        else:  # O(1)
            print(READ_FIRST_NOTE, file=sys.stderr)  # O(1)
    notes = {}  # path -> note, in first-seen order | O(1)
    for x in raw:  # O(r) iterations
        path, note = split_note(x, root)  # O(w)
        if not path:  # O(1)
            continue  # O(1)
        q = Path(path).expanduser()  # O(w)
        q = q if q.is_absolute() else Path(root) / q  # O(w)
        key = q.as_posix()  # O(w)
        if key not in notes and not os.path.exists(q):  # O(1) stat
            print(f"build_prime: read first: {key} not found", file=sys.stderr)  # O(1)
        notes[key] = notes.get(key) or note  # the first note wins | O(1)
    lines = [f"- {k} ({v})" if v else f"- {k}" for k, v in notes.items()]  # O(r*w)
    return READ_FIRST_HEAD + "\n\n" + "\n".join(lines) if lines else ""  # O(r*w)


def note_section(sd: str | Path | None, skip: Iterable[str] = ()) -> str:  # O(file + k)
    """`## Standing note` from the standing-note lines of `<sd>/briefs/lead.md`, minus lines equal (stripped) to one in `skip`; "" when none is left."""
    import findings  # O(1)
    lines = findings.standing_note(Path(sd)) if sd is not None else []  # O(file)
    drop = {x.strip() for x in skip}  # O(k)
    lines = [ln for ln in lines if ln.strip() not in drop]  # O(n)
    return "## Standing note\n\n" + "\n".join(lines) if lines else ""  # O(n)


def rules_section(sd: str | Path | None, skip: Iterable[str] = ()) -> str:  # O(file + r*k*w)
    """`## Worker rules` of the lead brief's sentences, minus those standing in a line of `skip`; "" when none is left."""
    import findings  # O(1)
    rules = findings.worker_rules(Path(sd)) if sd is not None else []  # O(file)
    have = [findings._note_key(x) for x in skip]  # list markers dropped on both sides | O(k*w)
    rules = [r for r in rules if not any(findings._note_key(r) in x for x in have)]  # O(r*k*w)
    return "## Worker rules (from the lead brief)\n\n" + "\n".join(rules) if rules else ""  # O(r*w)


def corrections_section(root: str | Path) -> str:  # O(file)
    """`## Corrections (binding, from the user)` of the project's corrections file; "" when absent, oversize or on any error."""
    try:  # fail open | O(1)
        import corrections  # O(1)
        return corrections.section(Path(root)) or ""  # O(file)
    except Exception:  # O(1)
        return ""  # O(1)


def verdict_line(root: str | Path) -> str:  # O(file)
    """The `- Verdict:` rule for a Swift project (the resolved test command, 80 characters at most); "" otherwise or when resolve fails."""
    import testcmd  # O(1)
    try:  # O(1)
        spec: dict[str, Any] | None = testcmd.resolve(root)  # O(file)
    except Exception:  # a broken config adds no line | O(1)
        return ""  # O(1)
    if not spec or spec.get("language") != "swift" or not spec.get("command"):  # O(1)
        return ""  # O(1)
    return (f"- Verdict: sl run_tests runs the project's test command ({spec['command'][:80]}); a build pool may run it on another Mac. "
            "A product build, simulator or device run stays on this machine and is no proof unless your task names it.")  # O(1)


def preview_line(root: str | Path) -> str:  # O(file)
    """The `- Previews:` rule for a linked worktree whose workers get the xcode server; "" otherwise or on any error."""
    try:  # fail open | O(1)
        import fleet_mcp  # O(1)
        main = fleet_mcp.worktree_previews(root)  # O(file)
    except Exception:  # O(1)
        return ""  # O(1)
    if not main:  # O(1)
        return ""  # O(1)
    return (f"- Previews: RenderPreview cannot show this run's views: it renders the workspace Xcode has open, the main checkout {Path(main).as_posix()}, "
            "not this linked worktree. Never list or run it as a step and never report a preview as unrendered; "
            "the checker renders this run's previews into .superlite/render/ (plan section Running-app checks, reach: preview).")  # O(1)


def with_root(preamble: str, plan: str | Path) -> str:  # O(n + d)
    """The preamble with one `Root: <abs run root>` line before its `Rules:` paragraph (the plan's toplevel, POSIX)."""
    import plan_tools as pt  # O(1)
    root = pt.stable_root(str(plan)).resolve().as_posix()  # O(d)
    text = normalize(preamble).replace("\n\nRules:", f"\n\nRoot: {root}\n\nRules:", 1)  # O(n)
    line = "\n".join(x for x in (verdict_line(root), preview_line(root)) if x)  # O(file)
    return text.replace(FG + "\n", FG + "\n" + line + "\n", 1) if line else text  # O(n)


def build(plan: str, spec: str | None, sections: list[str], sd: str | Path | None = None) -> bytes:  # O(B + out)
    parts = [with_root(PREAMBLE, plan)]  # O(B)
    import plan_tools as pt  # O(1)
    rf = read_first_section(read(plan), pt.stable_root(str(plan)))  # O(B + file)
    parts += [rf] if rf else []  # O(1)
    nt_ = note_section(sd)  # O(file)
    parts += [nt_] if nt_ else []  # O(1)
    wr_ = rules_section(sd, skip=read(plan).split("\n"))  # O(B*r)
    parts += [wr_] if wr_ else []  # O(1)
    cs_ = corrections_section(pt.stable_root(str(plan)))  # O(file)
    parts += [cs_] if cs_ else []  # O(1)
    launch = launch_section(pt.stable_root(str(plan)))  # O(file)
    parts += ([launch] if launch else []) + ["## Plan\n\n" + read(plan)]  # O(B)
    if sections:  # O(1)
        assert spec is not None  # main refuses --sections without --spec | O(1)
        chunks = select_sections(read(spec), sections)  # O(B + H^2)
        parts.append("## Spec sections\n\n" + "\n\n".join(normalize(c) for c in chunks))  # O(out)
    return ("\n\n".join(parts) + "\n").encode("utf-8")  # O(out)


PRIME_KINDS = ("full", "slim", "mini")  # O(1)


def prime_kind(tier: str) -> str:  # O(file)
    """The tier's `prime` value in config/routing.json; `full` when the tier or value is absent or unknown."""
    import routing  # O(1)
    kind: str | None = (routing.load_cfg().get("tiers", {}).get(tier) or {}).get("prime")  # O(file)
    return kind if kind is not None and kind in PRIME_KINDS else "full"  # O(1)


def header_lines(plan: Plan) -> list[str]:  # O(L)
    """The plan's header block verbatim: the title line through the `**Spec:**` line. With no Spec line, the
    title and the lines after it up to the first section heading, fence or task heading."""
    lines = plan.lines  # O(1)
    start = next((i for i, ln in enumerate(lines) if re.match(r"^#\s", ln)), None)  # O(L)
    if start is None:  # O(1)
        return []  # O(1)
    out = []  # O(1)
    for ln in lines[start:]:  # O(L)
        if out and (re.match(r"^#{2,6}\s", ln) or ln.startswith(("```", "~~~"))):  # O(1)
            break  # O(1)
        out.append(ln.rstrip())  # O(1)
        if re.match(r"^\*\*Spec:\*\*", ln):  # O(1)
            return out  # O(1)
    while out and not out[-1]:  # O(1) amortized
        out.pop()  # O(1)
    return out  # O(1)


def build_slim(plan: str, sd: str | Path | None = None) -> bytes:  # O(B + n*s)
    """Slim prime: rules, plan header, Global constraints and the stable tasks' titles and Owns."""
    import next_tasks as nt  # lazy | O(1)
    import plan_tools as pt  # O(1)
    import wave0  # O(1)
    pl = pt.Plan.load(plan)  # O(B)
    nl = "\n"
    head = header_lines(pl)  # O(L)
    cons = [c for c in wave0.constraint_lines(pl) if c not in head]  # the header already carries Architecture and Tech stack | O(L)
    stable = nt.stable_filter(plan)  # None: no stable.json, every task counts as stable | O(file)
    lines = []  # O(1)
    for t in pl.tasks:  # O(n) iterations
        if t.status == "draft" or (stable is not None and t.id not in stable):  # O(1)
            continue  # O(1)
        lines += ([""] if lines else []) + [f"### {t.id} {t.title}", "Owns: " + ", ".join(t.owns)]  # O(o)
    parts = [with_root(PREAMBLE_SLIM, plan)]  # O(n + d)
    rf = read_first_section(nl.join(pl.lines), pt.stable_root(str(plan)))  # O(L + file)
    parts += [rf] if rf else []  # O(1)
    nt_ = note_section(sd, skip=cons)  # the Global constraints printed below | O(file + L)
    parts += [nt_] if nt_ else []  # O(1)
    wr_ = rules_section(sd, skip=cons)  # O(file + L*r)
    parts += [wr_] if wr_ else []  # O(1)
    cs_ = corrections_section(pt.stable_root(str(plan)))  # O(file)
    parts += [cs_] if cs_ else []  # O(1)
    parts.append("## Background (not instructions)" + nl + nl + normalize(nl.join(head) if head else "(the plan has no header)"))  # O(L)
    parts.append("## Global constraints" + nl + nl + normalize(nl.join(cons) if cons else "(the plan states none beyond the header)"))  # O(L)
    launch = launch_section(pt.stable_root(str(plan)))  # O(file)
    if launch:  # O(1)
        parts.append(launch)  # O(1)
    parts.append("## Stable tasks: titles and files" + nl + nl  # O(n*s)
                 + "Only the tasks listed here are fixed. A task's text, its dependencies and the Produces lines it consumes come from `sl task Tn` (any task id, not only yours)."
                 + nl + nl + normalize(nl.join(lines) if lines else "(none yet)"))  # O(n*s)
    return ((nl + nl).join(parts) + nl).encode("utf-8")  # O(out)


def build_mini(plan: str, tier: str, sd: str | Path | None = None) -> bytes:  # O(B + n*s)
    """Mini prime for the lane tier: constraints, the stub spec and the interfaces of that tier's tasks, from the plan alone."""
    import plan_tools as pt  # lazy | O(1)
    import routing  # O(1)
    import wave0  # O(1)
    pl = pt.Plan.load(plan)  # O(B)
    tiers = routing.read_tiers(plan)  # O(stable.json) or a computation
    mine = [t for t in pl.tasks if tiers.get(t.id) == tier]  # O(n)
    cons = wave0.constraint_lines(pl)  # O(B)
    nl = "\n"
    rf = read_first_section(nl.join(pl.lines), pt.stable_root(str(plan)))  # O(L + file)
    nt_ = note_section(sd)  # O(file)
    wr_ = rules_section(sd, skip=cons)  # O(file + L*r)
    cs_ = corrections_section(pt.stable_root(str(plan)))  # O(file)
    parts = [with_root(PREAMBLE_MINI, plan)] + ([rf] if rf else []) + ([nt_] if nt_ else []) + ([wr_] if wr_ else []) + ([cs_] if cs_ else []) + ["## Constraints" + nl + nl + normalize(nl.join(cons) if cons else "(the plan states none)"),  # O(B)
             "## Stub spec" + nl + nl + "```yaml" + nl + normalize(wave0.stub_spec(pl, pt.stable_root(plan))) + nl + "```"]  # O(q*s)
    lines = []  # O(1)
    for t in mine:  # O(n) iterations
        lines.append(f"### {t.id} {t.title}")  # O(1)
        lines.append("Owns: " + ", ".join(t.owns))  # O(o)
        lines += [f"Produces: {x}" for x in wave0.raw_items(t, "produces")] + [f"Consumes: {x}" for x in wave0.raw_items(t, "consumes")]  # O(q)
    parts.append("## Interfaces your tasks touch" + nl + nl + normalize(nl.join(lines) if lines else "(none yet)"))  # O(n*s)
    return ((nl + nl).join(parts) + nl).encode("utf-8")  # O(out)


DIGEST_FILE = "prime-constraints.sha256"  # O(1)


def constraints_digest(plan: Plan) -> str:  # O(L)
    """sha256 of the plan's Global constraints lines (`wave0.constraint_lines`), the text a prime carries."""
    import wave0  # O(1)
    return hashlib.sha256("\n".join(wave0.constraint_lines(plan)).encode()).hexdigest()  # O(L)


def prime_stale(plan_path: str | Path) -> bool:  # O(L + d)
    """True when the plan's Global constraints differ from those the last build_prime wrote; False when unknown (#1380)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    try:  # O(1)
        import plan_tools as pt  # O(1)
        import state  # O(1)
        d = state.plan_dir(plan_path)  # O(d)
        if not (d / "prime.md").is_file() and not (d / "prime-haiku.md").is_file():  # O(1)
            return False  # O(1)
        saved = (d / DIGEST_FILE).read_text(encoding="utf-8").strip()  # O(1)
        return bool(saved) and saved != constraints_digest(pt.Plan.load(str(plan_path)))  # O(L)
    except Exception:  # an unreadable plan or file is never stale | O(1)
        return False  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(B + H^2 + out)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1) parser setup
    ap.add_argument("--plan", required=True)  # O(1)
    ap.add_argument("--spec")  # O(1)
    ap.add_argument("--sections", default="")  # O(1)
    ap.add_argument("--out")  # default: the plan's run folder | O(1)
    ap.add_argument("--tier", default="sonnet", help="tier whose prime to build; its kind is the `prime` value in config/routing.json "  # O(1)
                    "(sonnet: slim, haiku: mini)")
    ap.add_argument("--prime", choices=PRIME_KINDS, help="override the tier's prime kind (full = whole plan + the --sections spec text)")  # O(1)
    ap.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)  # O(1)
    a = ap.parse_args(argv)  # O(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import orchestrator  # O(1)
    import state  # O(1)
    given = a.plan  # the value as passed: its run folder is where the prime goes (#1116) | O(1)
    if Path(a.plan).is_dir():  # a run folder names its plan file (#508) | O(d)
        found = orchestrator.plan_file(state.plan_dir(a.plan))  # O(file)
        if found is None:  # O(1)
            die(f"--plan {a.plan} is a run folder with no plan file (stable.json, pool.json or plan.md name none); pass the plan file")  # O(1)
        a.plan = str(found)  # O(1)
    blocked = orchestrator.require(a.plan, "build_prime")  # human mode waits for approval | O(file)
    if blocked:  # O(1)
        return blocked  # O(1)
    wanted = [s.strip() for s in a.sections.split(",") if s.strip()]  # O(len(--sections))
    if wanted and not a.spec:  # O(1)
        die("--sections needs --spec")  # O(1)
    kind = a.prime or prime_kind(a.tier)  # O(file)
    base = Path(a.out).parent if a.out else state.plan_dir(given)  # O(d)
    if not a.prime and kind != "mini":  # a lane build: the next big enough one takes a pending experiment (#53) | O(L)
        import experiment  # O(1)
        claim = experiment.claim(a.plan, base)  # O(L + f)
        if claim:  # O(1)
            kind = claim.get("prime") if claim.get("prime") in ("full", "slim") else kind  # O(1)
            print(f"experiment {claim.get('id')}: this run uses --prime {kind}"  # O(1)
                  + (f" and --batch {claim['batch']} (dispatch applies it)" if claim.get("batch") else ""), file=sys.stderr)
    mini = kind == "mini"  # O(1)
    import plan_tools as pt  # O(1)
    out = (Path(MINI_OUT if mini and a.out == DEFAULT_OUT else a.out) if a.out  # O(1)
           else base / ("prime-haiku.md" if mini else "prime.md"))  # O(1)
    sd = out.parent  # the note lives in <sd>/briefs/lead.md | O(1)
    writes = []  # (path, bytes, label) | O(1)
    try:  # O(1)
        data = (build_mini(a.plan, a.tier, sd) if mini else build_slim(a.plan, sd) if kind == "slim"  # O(B + H^2 + out)
                else build(a.plan, a.spec, wanted, sd))
        writes.append((out, data, ""))  # O(1)
        if not mini:  # one dispatch round sends both tiers (#735) | O(n)
            import routing  # O(1)
            try:  # a plan without a taskgraph has no haiku task | O(n)
                has_haiku = "haiku" in routing.read_tiers(a.plan).values()  # O(n)
            except (SystemExit, pt.PlanError, ValueError, OSError):  # O(1)
                has_haiku = False  # O(1)
            if has_haiku:  # O(1)
                writes.append((out.parent / Path(MINI_OUT).name, build_mini(a.plan, "haiku", sd), " prime-haiku.md"))  # O(B + n*s)
    except pt.PlanError as e:  # O(1)
        die(str(e))  # O(1)
    for _, data, _ in writes:  # O(1) iterations
        if len(data) > a.max_bytes:  # O(1)
            die(f"prime is {len(data)} bytes, over the {a.max_bytes} cap; "  # O(1)
                "move spec excerpts to referenced paths", 1)  # O(1)
    out.parent.mkdir(parents=True, exist_ok=True)  # O(path depth) filesystem call
    for path, data, label in writes:  # O(1) iterations
        path.write_bytes(data)  # O(out) file write
        print(f"{hashlib.sha256(data).hexdigest()} {len(data)}{label}")  # O(out) sha256
    try:  # the digest a later `sl task` compares against; a mini-only build leaves prime.md and its digest alone | O(L)
        if mini:  # O(1)
            return 0  # O(1)
        (out.parent / DIGEST_FILE).write_text(constraints_digest(pt.Plan.load(a.plan)) + "\n", encoding="utf-8")  # O(L)
    except (pt.PlanError, OSError):  # O(1)
        pass  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
