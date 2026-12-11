"""Backlog command and docs texts that match the code."""
import pytest
import re
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import ROOT, SCRIPTS

from superlite.backlog import cli as backlog, brief as backlog_brief


# --- backlog_command_590 --------------------------------------------------------------------------------------------
# #590: commands/backlog.md names the plan sync, run end, handover and main's catch-up list.

TEXT = (Path(__file__).resolve().parents[2] / "commands/backlog.md").read_text()


def test_names_plan_sync_and_run_end():
    for s in ("sync:", "run end:", "sl fleet off"):
        assert s in TEXT


def test_hand_over_and_closing_report():
    for s in ("Hand over while a lead runs", "WAITING", "other repository"):
        assert s in TEXT


def test_catch_up_items():
    for s in ("fast path", "already shipped:", "check:", "not found:", "unskip", "reset B",
              "--discard", "--help", "offer:", '"by"', "no-change", "Unverified:",
              "Kind: design", "Refs #N", "ship B notes", "ship B done"):
        assert s in TEXT, s


# --- backlog_docs ---------------------------------------------------------------------------------------------------

CMD = (ROOT / "commands" / "backlog.md").read_text(encoding="utf-8")
REF = ((ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8") + "\n" + (ROOT / "skills" / "subagent-driven-development" / "backlog.md").read_text(encoding="utf-8"))


def test_command_is_the_main_loop():
    assert CMD.startswith("---\ndescription: ")
    for s in ("after any compaction", "background command",
              "AskUserQuestion", "at most 4", "needs_decision", "parked", "shipped", "Never read issue bodies", "backlog-main.md", "BLOCKED"):
        assert s in CMD, s
    assert CMD.index("backlog status") < CMD.index("backlog plan") < CMD.index("backlog start")


def test_reference_holds_the_main_and_lead_rules():
    for s in ("## Main", "## Lead", "--plan", "Never end your turn while your workers run", ".superlite/question.json", "Status: NEEDS_DECISION",
              "answer-<n>.json", "LAYERS:", "fleet run --layer", "exit 0", "exit 5", "exit 6", "bump", "merge",
              "600000", "release --park", ".superlite/notes.md", ".superlite/pr-body.md", "--permission-mode auto", "Bash(<ship_tool> ship *)",
              "PermissionRequest", "fast-forwards the main checkout"):
        assert s in REF, s
    fleet = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    assert "`backlog.md`" in fleet and "/superlite:backlog" in fleet


def test_reference_spells_skip_park_closing_and_bare_ship_steps():
    for s in ("only `start B` starts it", "umbrella and tracking issues",
              "one `Closes #N` line per issue", "`OPEN #N`", "B OPEN #N", "self-contained line", "one bare command", "no `cd`", "no pipe",
              "no `&&` chain", "`--plan .superlite` is accepted"):
        assert s in REF, s


# --- backlog_docs_1152 ----------------------------------------------------------------------------------------------
# #1152: main's two backlog files name plan's listing lines (#1148) and its two empty-plan lines, as plan prints them.

ROOT_DOCS = Path(__file__).resolve().parents[2]
SCRIPTS_DOCS = ROOT_DOCS / "skills" / "subagent-driven-development" / "scripts"
DOCS = (ROOT_DOCS / "commands" / "backlog.md", ROOT_DOCS / "skills" / "subagent-driven-development" / "backlog-main.md")
LAG = "listing lag: #N read by number (not in the open-issue list yet)"
TAIL = "an issue filed in the last minutes may be missing: sl backlog plan --issues <n> --add plans it"
EMPTY = "nothing to plan: no open issue to triage"
NO_BATCH = "nothing to plan: the proposal holds no batch; sl backlog skip <issue> keeps an issue out of every later plan"
TRIAGE = "triage worker DONE: <summary>"


def _step2(path: Path) -> str:
    return next(ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("2. "))


def test_code_prints_the_documented_lines():
    src = (SCRIPTS_DOCS / "../../../src/superlite/backlog/cli.py").read_text(encoding="utf-8")
    assert 'f"listing lag: #{n} read by number (not in the open-issue list yet)"' in src
    assert f'LAG_TAIL = "{TAIL}"' in src
    assert 'f"listing: stopped reading by number at #{n} ({why}); {LAG_TAIL}"' in src
    assert 'by number and stopped at the {limit}-read cap; {LAG_TAIL}"' in src
    for line in (EMPTY, NO_BATCH):
        assert f'"{line}"' in src, line


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_step2_names_listing_lines(doc):
    s = _step2(doc)
    assert f"`{LAG}`" in s
    assert "`listing:`" in s
    assert TAIL in s


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_step2_names_empty_plan_lines(doc):
    s = _step2(doc)
    assert f"`{EMPTY}`" in s
    assert f"`{NO_BATCH}`" in s
    assert f"`{TRIAGE}` (a triage worker's proposal only, never `--proposal`)" in s
    assert "`BLOCKED: proposal rejected`" in s


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_step2_tells_empty_backlog_from_listing_lag(doc):
    """Main reads only these files: the step says which line means an empty backlog and which a lagging listing."""
    s = _step2(doc)
    i = s.index(f"`{EMPTY}`")
    tail = s[i:i + 400]
    assert "the backlog is empty" in tail
    assert "unless a `listing:` line" in tail


# --- backlog_docs_1369_1389 -----------------------------------------------------------------------------------------
# Docs name the ship-record lines, backlog add and backlog owed (#1369, #1389).

SKILL = ROOT_DOCS / "skills" / "subagent-driven-development"


def test_main_doc_names_new_lines():
    text = (SKILL / "backlog-main.md").read_text()
    for needle in (
        "B jira KEY: <step> failed: <error>",
        "jira KEY: no step failed, but it is not Done",
        "B follow-up routed: B2 (planned) holds <file>; its lead brief carries it",
        "B follow-up routable: B2 (running) holds <file>; sl backlog tell B2 --text T gives it to its lead",
        '"$SL" backlog add B <issues>',
        '"$SL" backlog owed',
        "--filed B1.f1=#N",
    ):
        assert needle in text, needle


def test_lead_doc_names_not_done_line():
    text = (SKILL / "backlog.md").read_text()
    assert "jira KEY: no step failed, but it is not Done" in text
    assert "Follow-up:" in text


def test_tools_doc_names_add_and_owed():
    text = (ROOT_DOCS / "docs" / "tools.md").read_text()
    assert "backlog add" in text
    assert "backlog owed" in text
    for needle in ("owed --done ID", "undone:", "re-check failed: ", "wrote question.json, still running", "= R running + K"):
        assert needle in text, needle


# --- backlog_docs_369_370 -------------------------------------------------------------------------------------------

CMD_DOCS = (ROOT_DOCS / "commands" / "backlog.md").read_text()
SKILL_DOCS = ((ROOT_DOCS / "skills" / "subagent-driven-development" / "backlog-main.md").read_text() + "\n" + (ROOT_DOCS / "skills" / "subagent-driven-development" / "backlog.md").read_text())
TOOLS = (ROOT_DOCS / "docs" / "tools.md").read_text()
ROW = next(ln for ln in TOOLS.splitlines() if ln.startswith("| `backlog` |"))


def test_command_names_next_reset_and_word_cut():
    for s in ("its last line is `next: sl backlog plan`.",
              '`"$SL" backlog plan --reset` drops the planned and parked batches and plans every open issue again; shipped batches stay',
              "a plain `plan` names `--reset` in its `BLOCKED:` line",
              "A label the plan cut ends at a whole word; its full text leads the option's description."):
        assert s in CMD_DOCS, s


def test_skill_main_section_names_next_reset_and_word_cut():
    main = SKILL_DOCS[SKILL_DOCS.index("## Main"):SKILL_DOCS.index("## Lead")]
    for s in ("With no batch open its last line is `next: sl backlog plan`.",
              "An option label is cut at its last whole word, its full text moved to the front of its description.",
              "`--reset` drops the planned and parked batches and plans every open issue again (shipped batches stay)"):
        assert s in main, s


def test_tools_row_names_reset_word_cut_and_next():
    for s in ("`--reset` drops the planned and parked batches and plans every open issue again; shipped batches stay; refused while a batch is running or needs_decision",
              "a label cut at its last whole word with its full text moved to the front of its description,",
              "and `next: sl backlog plan` when no batch is open"):
        assert s in ROW, s
    assert ROW.endswith(" |")


# --- backlog_docs_469_488 -------------------------------------------------------------------------------------------

def norm(rel):
    return " ".join((ROOT_DOCS / rel).read_text().split())


SDD = [
    "For a Jira key the ship step itself comments the PR link on the issue and moves it to Done, so `B OPEN KEY` means that failed; `status` re-reads every OPEN marker from GitHub or Jira and drops the closed ones.",
    "`--reset` also removes each dropped batch's worktree: it stops its lead, runs the project cleanup command, then `git worktree remove` (a worktree with uncommitted changes stays) and `git branch -d` (a branch with unmerged commits stays); each prints one line.",
    "For a Jira key `merge` adds no `Closes` line; after the merge it comments `Shipped in <PR URL> (superlite batch B, version V).` on the issue and moves it to Done through `acli`, and prints `OPEN KEY` and a `jira KEY: <step> failed: <error>` line only when that failed.",
    "Resources named after a worktree (simulators, build folders): the main checkout's `.superlite/cleanup-cmd.json`, `{\"cleanup\": \"<shell command>\"}`, runs in the worktree right before `maxapp ship` removes it (`merge`, `ship B done`, `plan --reset`); `{worktree}` and `{branch}` expand shell-quoted, and `SUPERLITE_WORKTREE`, `SUPERLITE_BRANCH` and `SUPERLITE_BATCH` are set; a failure prints one `B project cleanup: ...` line and never stops the ship.",
]
CMD_DOCS_469 = [
    "`--reset` also removes each dropped batch's worktree (its lead stopped and the project cleanup command run first); a worktree with uncommitted changes and a branch with unmerged commits stay, each named in one line.",
    "A `B OPEN #N` (Jira: `B OPEN KEY`) line names an issue the merge could not close: for Jira the ship step already commented the PR link and moved the issue to Done, so OPEN means that failed; `status` re-reads every OPEN marker and drops it once the issue is closed.",
    "Simulators, build folders and other resources named after a lead's worktree: put a cleanup command into `.superlite/cleanup-cmd.json` as `{\"cleanup\": \"<shell command>\"}` (`{worktree}` and `{branch}` expand shell-quoted); it runs before each worktree goes.",
]


def test_sdd_backlog_doc_names_jira_close_status_reread_and_cleanup():
    t = norm("skills/subagent-driven-development/backlog-main.md") + " " + norm("skills/subagent-driven-development/backlog.md")
    for x in SDD:
        assert x in t
    assert "A `B OPEN #N` line names an issue the merge left open" in t and "its worktree kept" in t


def test_backlog_command_names_reset_removal_open_reread_and_cleanup():
    t = norm("commands/backlog.md")
    for x in CMD_DOCS_469:
        assert x in t
    assert "B OPEN #N" in t and "its worktree kept" in t


# --- backlog_docs_581 -----------------------------------------------------------------------------------------------

DOC = ((Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "backlog-main.md").read_text() + "\n" + (Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "backlog.md").read_text())


def test_lead_end_states_and_acceptance_are_documented():
    for s in ("Status: DONE no-change: <reason>", "Ship without <step>?", "`Refs #N`", "`Unverified: <step> (#N)`", "`Kind: design`",
              "design: awaits plan approval", "UNVERIFIED", "backlog ship B notes", "evidence", "an evals layer red on a case your batch's files do not touch"):
        assert s in DOC, s
    assert "full text in B.notes.md" not in DOC


def test_summary_lines_and_ship_changes_are_documented():
    for s in ("`Decisions:`", "`Attribution:`", "queue place", "first come first served", "`origin/<branch>`", "healthy wait", "cleanup owed", "never runs maxapp ship"):
        assert s in DOC, s


# --- backlog_docs_590 -----------------------------------------------------------------------------------------------
# #590: backlog.md and tools.md name the plan sync, the run end, the handover.

BACKLOG = ((ROOT_DOCS / "skills/subagent-driven-development/backlog-main.md").read_text() + "\n" + (ROOT_DOCS / "skills/subagent-driven-development/backlog.md").read_text())
TOOLS_DOCS = (ROOT_DOCS / "docs/tools.md").read_text()


def section_docs(name):
    return BACKLOG.split("## " + name, 1)[1].split("\n## ", 1)[0]


def step(n):
    return section_docs("Main").split(f"\n{n}. ", 1)[1].split("\n", 1)[0]


def test_main_names_plan_sync():
    s = step(2)
    assert "sync: main checkout fast-forwarded" in s
    assert "not fast-forwarded" in s


def test_main_names_run_end():
    m = section_docs("Main")
    assert "run end: every batch shipped or parked; fleet off (stopped workers cleared: <n>)" in m
    assert "sl fleet off stops and clears them" in m


def test_main_hand_over_rule():
    m = section_docs("Main")
    assert "Hand over while a lead runs" in m
    assert "WAITING" in m


def test_closing_report_other_repository():
    assert "Follow-up: other repository <name>: <text>" in section_docs("Lead")
    assert "other repository" in section_docs("Main")


def test_tools_rows():
    rows = {l.split("|")[1].strip(" `"): l for l in TOOLS_DOCS.splitlines() if l.startswith("| `")}
    assert "sync:" in rows["backlog"]
    assert "run end:" in rows["backlog_run"]


# --- backlog_docs_602 -----------------------------------------------------------------------------------------------
# #602: backlog.md names append-only files, adjacent fixes and the notes route.

S1 = ("A batch's `append_only` (in the triage proposal) lists the files of its `files` it only adds lines to, such as a strings catalog, "
      "a changelog or a module doc; a file two batches both list there does not serialise them: the proposal needs no `depends` for it, "
      "`start` holds neither batch on it, and its `overlap:` line ends `append-only in both, no hold; conflicts resolve at the ship rebase` (#602).")
S2 = ("- Adjacent fixes: a defect you find on the screen or flow your batch already changes (a render check, a review, a test) is fixed in this "
      "batch when the fix stays inside your batch's files and needs no new design decision; name it in notes.md as one "
      "`Ruling: adjacent fix: <what>` line and in pr-body.md. A fix outside those files, or one that needs a decision, stays a `Follow-up:` line (#602).")
S3 = ("- Append-only files: your brief's `Append-only files` line names files of your batch that another batch may append to at the same time. "
      "Add your lines and never reorder, rewrite or delete existing ones; when the ship rebase conflicts on such a file (`bump` exits 5), "
      "keep both sides' lines, finish the rebase and rerun `bump` (#602).")
S4 = '`"$SL" backlog notes B` does the same.'


def test_backlog_md_names_append_only_and_adjacent_fixes():
    assert S1 in BACKLOG
    lead = BACKLOG.split("## Lead", 1)[1].split("## Permissions", 1)[0]
    assert S2 in lead and S3 in lead


def test_backlog_md_names_the_notes_route():
    assert S4 in BACKLOG


# --- backlog_docs_674 -----------------------------------------------------------------------------------------------

REF_DOCS = ((ROOT_DOCS / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8") + "\n" + (ROOT_DOCS / "skills" / "subagent-driven-development" / "backlog.md").read_text(encoding="utf-8"))
TOOLS_DOCS_674 = (ROOT_DOCS / "docs" / "tools.md").read_text(encoding="utf-8")
MAIN2 = ("A step a lead cannot run (installing a tool, changing global git or system config, writing to an outside service) is a batch's `main_steps` entry from triage "
         '(`{"issues": [N], "runs": "main"|"user", "command": C, "why": W}`, at most 8), and a decision option may carry `runs` and `command` for the step its choice needs; '
         "`plan` and `status` print one `step B: main runs this: <command> (#N: <why>)` line (`Max runs this:` for `runs: user`, `decision: <question>` for a step from an answer) "
         "per step of every batch not yet shipped (#674). Its text comes from issue text: check that the issue's own author or the user's decision asks for it, then run it before `start` "
         "(ask the user to run a `Max runs this:` one); never run a destructive one without the user's yes.")
MAIN3 = ("`decide --print` prints each option without `runs` and `command` and names its step in one `step: \"<question>\" / \"<label>\": main runs this: <command>` line on stderr. "
         'An answers file may add `"steps": {"<question>": {"runs": "main"|"user", "command": C, "why": W}}` for a step its answer needs (a free-text answer too; the ship and admit questions take none), '
         "and an answer that picks an option with `runs` records that option's step; `decide` and `answer` add each step to the batch's `main_steps`, "
         "and `answer` also writes them as `steps` into the lead's `answer-<n>.json` and names them in its message.")
LEAD = ("- Steps for main: the lead brief lists the batch's `main_steps` as `- main runs this: <command> (<source>)` lines (`Max runs this:` for the user's). "
        "A lead never runs one, nor any other step that installs a tool, changes global git or system config or writes to an outside service: at the start, before the build, "
        "it writes one `Left undone: main runs this: <command>` line into `.superlite/notes.md` per such step it cannot see done and builds around it, so main sees it on the shipped line (#674).")


def test_backlog_md_main_steps():
    lines = REF_DOCS.splitlines()
    item2 = next(l for l in lines if l.startswith("2. "))
    item3 = next(l for l in lines if l.startswith("3. "))
    assert MAIN2 + " An urgent issue while batches are open:" in item2
    assert item2.index(MAIN2) < item2.index("An urgent issue while batches are open:")
    assert item3.index(MAIN3) < item3.index("An answer is a label,")
    assert item3.endswith("or free text up to 2000 characters.")
    assert item2.endswith("names `--add`.")
    i = next(n for n, l in enumerate(lines) if l.startswith("- Adjacent fixes:"))
    assert lines[i + 1].startswith("- Simulators:")
    assert lines[i + 2] == LEAD


def test_tools_md_main_steps():
    last = next(l for l in TOOLS_DOCS_674.splitlines() if l.startswith("Main steps (#674):"))
    assert last.startswith("Main steps (#674):")
    for s in ("main_steps", "`runs` and `command`", "`steps` map", "decide --print", "Left undone: main runs this: <command>"):
        assert s in last, s


# --- backlog_docs_716 -----------------------------------------------------------------------------------------------
# commands/backlog.md and backlog-main.md name the `B building lead=Wn model=M plan=P` wait line (#716).

CMD_DOCS_716 = (ROOT_DOCS / "commands" / "backlog.md").read_text(encoding="utf-8")
MAIN = (ROOT_DOCS / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8")
RUN = (ROOT_DOCS / "skills" / "subagent-driven-development" / "scripts" / "../../../src/superlite/backlog/run.py").read_text(encoding="utf-8")
CMD_TEXT = ("`building` (`B building lead=Wn model=M plan=P`): a planning lead (run config `lead.build_model`) ended "
            "`Status: DONE planned: <plan>`, its plan linted and a build lead on model M took the batch over with plan P; "
            "nothing to do, run `wait` again (`run` goes on by itself);")
MAIN_TEXT = ("A planning lead (run config `lead.build_model`) that ends `Status: DONE planned: <plan>` with a plan that lints gives "
             "`B building lead=Wn model=M plan=P`: a build lead on model M took the batch over with plan P; nothing to do: "
             "`run` goes on, and a single `wait` returns on the line and is run again.")


def test_command_names_the_building_line():
    assert CMD_TEXT in CMD_DOCS_716
    assert CMD_DOCS_716.index("`shipped`: nothing to do") < CMD_DOCS_716.index(CMD_TEXT) < CMD_DOCS_716.index("`parked`: note the reason")


def test_main_rules_name_the_building_line():
    assert MAIN_TEXT in MAIN
    assert MAIN.index("one per lead that ends (shipped, parked, needs_decision, BLOCKED).") < MAIN.index(MAIN_TEXT)


def test_docs_match_the_printed_line():
    assert "out.append(f\"{bid} building lead={rec['id']} model={model} plan={plan}\")" in RUN


# --- backlog_docs_773_777 -------------------------------------------------------------------------------------------

NOTE = "run end: standing note from <file> (<time>, <n> lines) still goes into every later lead brief; sl backlog note /dev/null clears it"


def step_docs(n):
    for line in (ROOT_DOCS / "commands/backlog.md").read_text().splitlines():
        if line.startswith(f"{n}. "):
            return " ".join(line.split())
    raise AssertionError(f"no step {n}")


def test_command_step2_names_depends_lines():
    s = step_docs(2)
    assert "depends: B no longer waits for D: no shared file and no reason" in s
    assert "depends: B waits for D: <reason> (the order the dropped dependencies held)" in s
    assert "B waits for D: <reason>" in s


def test_command_step5_names_note_line():
    assert NOTE in step_docs(5)


def test_command_step8_clears_or_keeps_note():
    s = step_docs(8)
    assert '"$SL" backlog note /dev/null' in s
    assert "standing note" in s
    assert "closing report" in s


def test_main_rules_name_note_line():
    t = " ".join((ROOT_DOCS / "skills/subagent-driven-development/backlog-main.md").read_text().split())
    assert NOTE in t
    assert "backlog note /dev/null" in t


def test_tools_row_names_note_line():
    row = next(l for l in (ROOT_DOCS / "docs/tools.md").read_text().splitlines() if l.startswith("| `backlog_run` |"))
    assert "run end: standing note" in row
    assert "sl backlog note /dev/null" in row


# --- backlog_docs_812_813 -------------------------------------------------------------------------------------------
# backlog-main.md names main's release check (#812) and plan's in progress lines (#813).

DOC_DOCS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "backlog-main.md"
S812 = FIXTURES.joinpath("docs_812_813", "s812.txt").read_text(encoding="utf-8").strip()
S813 = FIXTURES.joinpath("docs_812_813", "s813.txt").read_text(encoding="utf-8").strip()
ANCHOR = "a plan with nothing left says `nothing to plan: every issue is already shipped`."


def _step(n):
    return next(ln for ln in DOC_DOCS.read_text(encoding="utf-8").splitlines() if ln.startswith(f"{n}. "))


def test_main_step8_has_release_check():
    assert _step(8).endswith(" " + S812)
    assert S812 not in _step(1)


def test_main_step2_names_in_progress_lines():
    assert ANCHOR + " " + S813 + " " in _step(2)


# --- backlog_docs_b86 -----------------------------------------------------------------------------------------------

SDD_DOCS = ((ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8") + "\n" + (ROOT / "skills" / "subagent-driven-development" / "backlog.md").read_text(encoding="utf-8"))


def step2(text):
    return next(x for x in text.splitlines() if x.startswith("2. "))


def test_sdd_backlog_names_source_and_reasons():
    s = step2(SDD_DOCS)
    for t in ("--github", "a plain `plan` reuses them", "not planned (triage: <why>)",
              "--max-batches N", "over 40 characters"):
        assert t in s, t


def test_command_names_source():
    s = step2(CMD)
    assert "--max-batches N" in s


# --- backlog_docs_b89 -----------------------------------------------------------------------------------------------

BACKLOG_DOCS = ((ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8") + "\n" + (ROOT / "skills" / "subagent-driven-development" / "backlog.md").read_text(encoding="utf-8"))
MAIN_DOCS = {
    "2. ": "An urgent issue while batches are open: `plan --issues N --add` plans it as more batches next to them (running ones too), keeping every batch, the round's ship approval, the source and the cap; the triage brief lists the open batches' files, plan prints one `overlap: <new> shares <files> with <B> (<state>)` line per shared batch, and `start` holds a batch that shares a file with a running one until that one ships; with no batch open `--add` plans like `--issues` alone, and a pinned plan refused by open batches names `--add`.",
    "4. ": "`start --note FILE` stores FILE's text (at most 2000 characters; an empty file clears it) as a standing note: every lead brief written from then on carries it and its lead copies it into its workers' briefs; `status` shows it in a `note:` line, and start names each running lead that started before it.",
    "7. ": "Skip takes an issue out of a planned or parked batch (a running or needs_decision one refuses); a parked batch left empty is dropped, its lead stopped and its worktree kept on disk.",
}
CMDS = {
    "2. ": "An urgent issue while batches run: `\"$SL\" backlog plan --issues N --add` plans it next to them and keeps every batch and the ship approval; an `overlap:` line names a file it shares with an open batch (a batch sharing one with a running batch starts after that one ships).",
    "4. ": "A rule for every lead: `\"$SL\" backlog start --note FILE` puts FILE's text into every lead brief from then on (an empty file clears it); start names the leads already running, which you tell yourself.",
    "7. ": "Skip also takes an issue out of a parked batch (an emptied one is dropped, its lead stopped, its worktree kept).",
}
BULLET = "- Your brief lists the files your batch may touch, the files other started batches (running, needs_decision, parked) hold (`Files other started batches hold`) and the files later, unstarted (planned) batches list (`Files later, unstarted batches list`). A file your issues need that no other started batch holds (a shared root doc such as CLAUDE.md, AGENTS.md or README.md too, and a file only later, unstarted batches list) is yours: edit it and name it in notes.md, and the later batch picks the change up from main (#1294); one another started batch holds goes into notes.md as a follow-up, never dropped. A standing note from main in your brief binds you and goes into every brief and task message you give a worker."


def section(text, a, b):
    return text.split(a, 1)[1].split(b, 1)[0]


def line(text, prefix):
    return next(x for x in text.splitlines() if x.startswith(prefix))


def test_main_steps_name_add_note_skip():
    main = section(BACKLOG_DOCS, "## Main", "## Lead")
    for p, s in MAIN_DOCS.items():
        assert line(main, p).endswith(" " + s), p
    assert BULLET in section(BACKLOG_DOCS, "## Lead", "## Permissions")


def test_command_steps_name_add_note_skip():
    for p, s in CMDS.items():
        assert line(CMD, p).endswith(" " + s), p


# --- backlog_docs_b90 -----------------------------------------------------------------------------------------------

NEW3 = "One ship approval covers every batch of one plan round: each `plan` (also `--reset`) asks it again and `plan --add` keeps it; `decide --print` lists it last, `Approve shipping (Recommended)` first. An approval the user's own prompt gave is recorded with `\"$SL\" backlog decide --approve-ship --source prompt`. An answers file needs `\"by\"`: `\"user\"` for AskUserQuestion answers, `\"main\"` for answers main ruled as AI orchestrator, or a `{question: \"user\"|\"main\"}` map; `decide` and `answer` record it, lead briefs list those under main's rulings, never as Max's, and the ship approval refuses `main`."
S5 = "A shipped line ends with ` followups=N` and ` undone=M` when the lead's notes hold `Follow-up:` or `Left undone:` lines; one `B follow-up: <text>` or `B left undone: <text>` line per item follows it, and `status` keeps both counts in the shipped row. `\"$SL\" backlog tell B --text T` (main only) messages a running batch's lead; a needs_decision batch takes `answer`. A plain `sl fleet status` in main lists main's own fleet and names the running leads in one `backlog:` line."
LEAD_DOCS = "Note lines are `Ruling: ...`, `Follow-up: ...` (a follow-up issue; main files it from the full text `sl backlog ship B notes` prints, also in a project with an issue tracker; a lead never files one itself) and `Left undone: ...` (a decided step you could not run, such as a denied remote or production command), `Unverified: <step> (#N)` and `Kind: design`; main's wait line carries follow-ups and left-undone items. The summary `.superlite/backlog/B.md` keeps each note line up to 400 characters, cuts a longer one at its last sentence end or whole word with the marker ` [cut: sl backlog ship <B> notes prints the full text]`, and `B.notes.md` beside it holds the full notes. The summary paragraph runs: head `B shipped: #N` or `B no-change: #N`, `PR:`, `Version:`, the generated `Decisions:` line (`(Max)` or `(main's ruling)`), `No change:` or `Kind: design, awaits plan approval`, then the note lines, `Unverified:` written `UNVERIFIED:`."
C3 = "The last question is the ship approval, `Approve shipping (Recommended)` first; it covers every batch of this plan round (each new `plan` asks again, `plan --add` keeps it). When the user's prompt already approved shipping, record that with `\"$SL\" backlog decide --approve-ship --source prompt` instead of asking. An answer you ruled yourself as AI orchestrator goes into the answers file with `\"by\": {\"<question>\": \"main\"}`, so leads record it as your ruling, not the user's; the ship approval is never yours to rule."
C5 = "A `shipped` line may end with ` followups=N undone=M`: the `B follow-up:` and `B left undone:` lines after it go into your closing report; file a follow-up issue or run an undone step only after the user approves it. To message a running lead, run `\"$SL\" backlog tell B --text \"...\"`; `sl fleet status` in main lists only main's own workers and names the leads in a `backlog:` line."


def test_main_doc_b90():
    main = section(BACKLOG_DOCS, "## Main", "## Lead")
    l3 = line(main, "3. ")
    assert NEW3 in l3
    assert "One ship approval covers all batches." not in l3
    assert S5 in line(main, "5. ")
    assert line(section(BACKLOG_DOCS, "## Lead", "## Permissions"), "- Keep your notes in").endswith(" " + LEAD_DOCS)


def test_command_doc_b90():
    l3 = line(CMD, "3. ")
    assert C3 in l3
    assert "The last question is the one ship approval." not in l3
    assert line(CMD, "5. ").endswith(" " + C5)


# --- backlog_main_docs ----------------------------------------------------------------------------------------------

TOOLS_MAIN_DOCS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")


def row(name):
    return next(x for x in TOOLS_MAIN_DOCS.splitlines() if x.startswith(f"| `{name}` |"))


def test_docs_name_the_main_side_merge():
    ref = ((ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8") + "\n" + (ROOT / "skills" / "subagent-driven-development" / "backlog.md").read_text(encoding="utf-8"))
    assert "merge denied: main runs sl backlog ship B merge --from-main" in ref
    assert "`merge --from-main`" in row("backlog_ship") and "rebase aborted" in row("backlog_ship")
    assert CMD.index("merge --from-main") < CMD.index("backlog ship B done")


def test_command_names_skip_and_park_with_their_reasons():
    for s in ("waits on outside work, such as another open PR", "needs a human design decision"):
        assert s in CMD, s


def test_command_names_several_ids_done_and_the_reprompt():
    for s in ('"$SL" backlog start B7 B10', "the others still start",
              "<tool> ship -C <worktree>", "no status in stop text"):
        assert s in CMD, s
    assert CMD.index("backlog start B7 B10") < CMD.index("backlog ship B done") < CMD.index("Repeat 4 and 5")


def test_tools_rows_name_the_new_forms():
    assert all(s in row("backlog") for s in ("`skip <issue>`", "`park B --reason R`", "another open PR", "human design decision"))
    assert all(s in row("backlog_run") for s in ("`backlog start [B ...]", "`start B7 B10`", "the others still start", "no status in stop text"))
    assert all(s in row("backlog_ship") for s in ("`done --pr N [--version X]`", "(main only)", "shipped by hand", "releases the ship lock"))


# --- backlog_rules_split_684 ----------------------------------------------------------------------------------------
# Backlog rules split by reader (#684): no rule sentence lost, each reader its file.

SDD_RULES_SPLIT = ROOT_DOCS / "skills" / "subagent-driven-development"
FIXTURE = FIXTURES / "rules_684" / "backlog.txt"
_MARKER = re.compile(r"^\s*(?:#+\s+|[-*]\s+|\d+[a-z]?\.\s+)")
_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"(*\[])")


def rule_sentences(text: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        line = _MARKER.sub("", line)
        if not line.strip() or line.strip() == "---":
            continue
        for part in _SPLIT.split(line):
            part = " ".join(part.split())
            if len(part) >= 12:
                out.add(part)
    return out


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_no_backlog_rule_lost():
    have = rule_sentences(_read(SDD_RULES_SPLIT / "backlog.md") + "\n" + _read(SDD_RULES_SPLIT / "backlog-main.md"))
    want = [s for s in _read(FIXTURE).splitlines() if s.strip()]
    lost = [s for s in want if s not in have]
    assert not lost, (
        f"{len(lost)} rule sentence(s) lost from backlog.md + backlog-main.md; "
        "edit the fixture line when a rewrite is on purpose:\n"
        + "\n".join(f"- {s[:200]}" for s in lost[:5])
    )


def test_each_reader_has_its_section():
    lead = _read(SDD_RULES_SPLIT / "backlog.md")
    main = _read(SDD_RULES_SPLIT / "backlog-main.md")
    assert "## Lead" in lead and "## Permissions" in lead
    assert "## Main" not in lead
    assert "## Main" in main and "## Limits" in main
    assert "## Lead" not in main


def test_simulators_pointer_names_lead_file():
    """The fixture line was rewritten on purpose: '(Lead: Simulators)' became '(`backlog.md`, Lead: Simulators)'."""
    main = _read(SDD_RULES_SPLIT / "backlog-main.md")
    assert "(Lead: Simulators)" not in main
    assert "(`backlog.md`, Lead: Simulators)" in main


def test_command_names_only_main_file():
    cmd = _read(ROOT_DOCS / "commands" / "backlog.md")
    assert "backlog-main.md" in cmd
    assert "subagent-driven-development/backlog.md" not in cmd


def test_command_steps_and_experiment():
    cmd = _read(ROOT_DOCS / "commands" / "backlog.md")
    for needle in ("step B:", '"steps"', "experiment set", "experiment next", "experiment report"):
        assert needle in cmd, needle
    assert "experiment report" in _read(SDD_RULES_SPLIT / "backlog-main.md")


# --- backlog_seed_doc_797 -------------------------------------------------------------------------------------------
# seed_test_cmd's docstring names the seed record backlog_run writes after it (#797).

def test_seed_docstring_names_the_record():
    doc = backlog.seed_test_cmd.__doc__
    for s in (".superlite/test-cmd.seeded", "testcmd.record_seed", "backlog_run.cmd_start", "#638"):
        assert s in doc, s


# --- backlog_texts_1386 ---------------------------------------------------------------------------------------------

OWN = ("a measurement or verification command that belongs to a batch's own build goal (a perf gate, a baseline record, "
       "a benchmark or test run) is the lead's work: it stays in the issue for the lead brief, never in main_steps; main_steps "
       "hold only steps a lead cannot run or that must happen before the lead starts; ")


def test_triage_run_own_measurement():
    assert OWN in backlog_brief.TRIAGE_RUN
    assert backlog_brief.TRIAGE_RUN.endswith(OWN)


def test_wait_line_names_bare_wait():
    import inspect
    from superlite.backlog import ship as bsh
    src = inspect.getsource(bsh._acquire)
    assert 'again, or add --wait to queue until free")' in src


# --- backlog_user_docs ----------------------------------------------------------------------------------------------

def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_docs_fleet_md_covers_leads():
    t = read("docs/fleet.md")
    for s in ("## Batch leads", "/superlite:backlog", "SUPERLITE_FLEET_ROLE=lead", "SUPERLITE_FLEET_PARENT_DIR", "--permission-mode auto",
              "Bash(maxapp ship *)", "ship lock", "~/.superlite/locks/", "backlog.json", "NEEDS_DECISION", "question.json",
              "Lead ships a batch", "Escalation", "Two leads ship in turn", "fast-forwards the main checkout"):
        assert s in t, s


def test_hooks_md_names_the_lead_rules():
    t = read("docs/hooks.md")
    line = next(x for x in t.splitlines() if x.startswith("- `block-coordinator-edits`"))
    assert all(s in line for s in ("SUPERLITE_FLEET_ROLE=lead", "backlog.json", "absolute path", "turns the outside base off"))
    assert "- `capture-worker-stop`" in t and "SUPERLITE_FLEET_PARENT_DIR" in t and "- `deny-worker-permission`" in t


def test_tools_md_lists_the_backlog_tools():
    t = read("docs/tools.md")
    for s in ("backlog", "backlog_run", "backlog_ship", "backlog_state", "backlog_checks", "backlog_brief", "ship_lock", "fleet_lead"):
        assert f"| `{s}` |" in t, s
