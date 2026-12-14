"""The fleet rules a batch lead's brief carries: hosts, gates, conflicts, code questions, waits, build, checkpoints, fix rounds (W2.0, from backlog_brief).

Pure text; `{sl}` is filled by the brief writer; `research_reads(sd)` parses the REF_READ line back (W3.9). backlog_brief re-exports every name.
"""
from __future__ import annotations

import os
from pathlib import Path

from superlite.core import ship_tool


TOOL = ship_tool.name() or "the ship tool"  # the ship tool's command name, read once at import


CHECKER_RUNTIME = (
    "in each watchOS or visionOS checker brief, give a `Runtime:` line with an installed simulator runtime ID or name "
    "from `xcrun simctl list -j runtimes` on the Mac where the checker will run"
)


HOST_RULE = ("Host bans: a machine your standing note or an issue bans is kept out only by placement config, never by brief text: "
             "before your first spawn run `{sl} fleet placement exclude <label> --plan .superlite` (`{sl} fleet placement --plan "
             ".superlite` lists the labels); spawn then never places a worker there and `--machine <label>` exits 2; "
             "`{sl} fleet placement local --plan .superlite` keeps every worker on this machine.")


GATE_RULE = ("Gates: a gate that refuses (the disk floor, the machine gate, a lint or test gate) is passed only by fixing its cause or "
             "by asking main, never by lowering its threshold yourself (SUPERLITE_DISK_FLOOR_GB, SUPERLITE_DISK_WARN_GB, "
             "SUPERLITE_MACHINE_FLOOR); a disk refusal: run `{sl} trees clean --plan .superlite` and remove your own build output, "
             "then rerun; still refused: ask main in .superlite/question.json.")


CONFLICT_RULE = ("Merge conflicts: before you report a conflict risk with the default branch (a concern, a note, a question), run "
                 "`git fetch origin` and `git merge-tree --write-tree origin/<default branch> HEAD` and report its result: exit 0 is a "
                 "clean merge, so there is no risk to report; exit 1 lists the conflicting files: name them.")


CODE_RULE = ("Broad code sweeps (many files, a search across a tree, a multi-pass search, Grep included) and noisy reads go to a researcher worker, one pointed brief per question (the question, the files or symbols to start "
             "from, the answer you need): `{sl} fleet spawn --role research --brief <abs file> --label R<n> --wait --timeout 540000 "
             "--plan .superlite` (several at once: spawn each with --brief, then one wave wait); a research brief's one writable file is its "
             "`Output: <abs file>` line (the path as the first word after the label), and `--web` gives the worker WebSearch and "
             "WebFetch; read a few known files yourself.")


WAVE_WAIT = ("Never end your turn while your workers run: wait once per wave with `{sl} fleet wait --wave --timeout 540000 --plan "
             ".superlite` in the foreground (it returns when every busy worker reported, or at the first failure; add `--tests "
             "<summary path>` for a `run_tests --background` run, so one wait covers both; on TIMEOUT run it again), never as a "
             "background command: under memory pressure Claude Code stops an idle session's background commands, and a restarted "
             "wait still reports every worker that finished meanwhile. A shell loop that polls (`sleep`, `until grep`) is a defect: "
             "wait with `fleet wait` or `run_tests --wait`. An ad-hoc check (a repetition loop under load, a one-off "
             + (f"`{TOOL} remote '<command>'` run" if ship_tool.name() else "remote run")
             + ") that fits one Bash call runs in the foreground, with a timeout of at most 600000 ms; a longer one runs as "
             "`{sl} run_tests --run '<command>' --background` (`--limit S` past an hour), and you wait on it with `{sl} fleet wait "
             "--wave --tests <summary path> --timeout 540000 --plan .superlite`, never with a background command or a polling loop.")


BUILD_TAIL = ("superlite:subagent-driven-development with fleet on, the final review (UI screenshots go in .superlite/render/, its packet lists them), the test layers. "
              "Builds: the verdict is `sl run_tests` (the project's test command"
              + (f"; a project with `.{TOOL}` runs `{TOOL} test`, which a build pool may place on another Mac, and a full run whose "
                 f"tree a green {TOOL} test stamp covers" if ship_tool.name() else "; a full run whose tree a green test stamp covers")
              + " returns that "
              "result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the "
              "worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes "
              "scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs "
              "only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.")


CHECKPOINT_RULE = ("with autocommit off, commit_task's SHA is a checkpoint, not on the branch: `{sl} autocommit apply --plan .superlite` "
                   "puts every task on the branch before `{sl} finish`; a run with no plan task ids (a debug run with scope from "
                   "main) commits with plain `git commit` instead of commit_task, with autocommit on or off")


FIX_ROUND = ("Fix round (#1383): after a fix round that follows a final review (findings main sends after your DONE too), append "
             "`- final review round <n>: <verdict>` to .superlite/progress.md, add ` (superseded)` to each `Ruling:` line the round replaced, "
             "rerun `{sl} run_tests --full --plan .superlite`, then `{sl} finish --plan .superlite` again (it regenerates the build report "
             "and recommits it with the ledger copy) before you report; run no `{sl} orchestrator end` before that.")


REF_READ = "Standing note: a research worker may read these outside paths read-only; name them in its brief; fleet spawn keeps a research worker whose brief names one on this machine, since a remote machine lacks them: {items} (#1089, #1132)."
REF_READ_1089 = "Standing note: a research worker may read these outside paths read-only; name them in its brief and spawn it with --machine local, since a remote machine lacks them: {items} (#1089)."  # parsing only: the line a lead brief written before #1132 holds


def research_reads(sd: str | Path) -> list[str]:  # the outside paths the lead brief's REF_READ or REF_READ_1089 line lists for research (#1089, #1132)
    try:
        rows = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    splits = [fmt.split("{items}") for fmt in (REF_READ, REF_READ_1089)]
    for ln in rows:
        for head, tail in splits:
            if ln.startswith(head) and ln.endswith(tail) and len(ln) >= len(head) + len(tail):
                mid = ln[len(head):len(ln) - len(tail)]
                return [os.path.normpath(os.path.expanduser(t)) for t in mid.split("; ") if t]
    return []
