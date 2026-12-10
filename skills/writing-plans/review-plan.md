# The review plan (human orchestrator, phase 1)

## Human orchestrator: the two phases

1. Write the review plan, small requests too (one-page form): `<plans>/<date>-<topic>.review.md`, plain words with diagrams, no taskgraph and no code outside its `## Key code changes` snippets (`review-plan.md`). Before you show it, run `sl plan_tools lint --plan <path>`: a `.review.md` path gets only the review-plan checks (the snippet caps and, when the section exists, the Coverage table), and it writes nothing. Nothing is built, dispatched or written except this file before the human's approving reply.
2. The hook records a typed reply only after `sl orchestrator set human` (brainstorming step 2 runs it in the launch checkout, before `worktree ensure`). Show it in plain text, not AskUserQuestion (the hook checks your typed reply; an AskUserQuestion answer counts only when its question or picked option names approval): the path, a five-line summary and "Reply approve to start, or tell me what to change". END THE TURN and do nothing else until the human replies; changes mean revise and ask again.
3. Only after an approving reply: `sl orchestrator approve --review <path>` (refused without a fresh human reply; `lint --stable`, `dispatch`, `wave0` and `build_prime` refuse until then).
4. Write the machine plan `<plans>/<date>-<topic>.md` from the approved review plan, in the order of `SKILL.md` Plan shape (same tasks and scope, header `**Review plan:** <path>`, and the review plan's `## Coverage` table copied unchanged), then `schedule --insert`, `lint --stable`, and dispatch the stable set in the same turn.
5. It patches the FIX tasks, re-lints and dispatches the newly stable ones without asking again, as long as each fix stays inside what was approved (sizes, splits, stubs, field corrections). A fix that changes scope, an interface the human saw, or the spec coverage goes back to the human as one question. AI orchestrator: no review plan, straight to the machine plan.

With a human orchestrator the plan the human reviews is written for a human: plain words, diagrams, about two pages. It is
NOT the agent plan. After the yes the coordinator writes the machine plan (taskgraph, Produces/Consumes, `e.g.` examples,
sizes) from it, with the header line `**Review plan:** <path>`. With an AI orchestrator there is no review plan.

File: `<plans>/<date>-<topic>.review.md` (`docs/superpowers/plans/` when it exists, else `docs/plans/`). Nothing is built, dispatched or written (except this file) before the human's approving
reply. Show the human, in plain text and not with AskUserQuestion, the path, a five-line summary and "Reply approve to start, or tell me
what to change", then END THE TURN. Only after the human's reply run `sl orchestrator approve --review <path>` (needs a fresh approving
reply recorded by the hook; records the path and its sha256 in `.superlite/orchestrator.json`).

## Required sections, in this order

1. `## Summary`: one paragraph: what is being built and why, in plain words.
2. `## What you will get`: bullets of what exists when it is done, as the human would see it.
3. `## What will be built`: a table `| Part | What it does (one sentence) | Size (S/M/L) | Built by |`. "Built by" in plain words
   (a fast helper for routine parts, a careful helper for logic-heavy parts), never agent type names.
4. `## How it fits together`: a mermaid diagram of the parts and how they connect (architecture or context), at most 12 nodes.
5. `## Key code changes` (optional): 1 to 4 fenced snippets of at most 15 lines each, in the target language, showing the signatures or the core logic the plan adds or changes (a before/after, a new signature, a data shape, the key branch). One plain sentence above each says why it matters. Illustrative only: the machine plan's stubs and tests stay the contract. Leave the section out when no snippet helps; plan lint rejects a fifth snippet, a longer one, and code anywhere else.
6. `## How it gets built`: a mermaid diagram of the build flow: what runs in parallel and what must wait (waves or lanes),
   at most 12 nodes. Optionally a mermaid `gantt` of the rough schedule.
7. `## Decisions you can change`: each open choice with its default, for example `Storage: files on disk (default) | a database`.
8. `## Coverage`: the coverage table `| Category | State | Basis |`, one row per category (`sl coverage` prints them all): settled with where, ruled with the default, n/a with why, spike with its task, or open with the question, the basis in plain words. No row is open when you ask for approval. Plan lint checks the table on the review plan, so the machine plan copies it unchanged.
9. `## Risks`: what could go wrong and what we do about it.
10. `## Out of scope`: what this will not do.
11. `## How we will know it works`: acceptance checks a human can verify.
12. `## Rough time and cost`: a range from the sizes, labelled rough until the machine plan is linted.

## One-page form (small requests)

A small request also gets a review plan before any code: one page with `## Summary`, `## What will be built` (parts table), `## How it
fits together` (one mermaid diagram of at most 12 nodes), optionally `## Key code changes` (same caps), `## Decisions you can change` (with defaults), `## How we will know it works`
(acceptance checks) and `## Rough time and cost` (a rough estimate). Everything else in the required list may be left out when it has
nothing to say.

## Example (shortened)

````markdown
# Word counter: review plan

## Summary
A small command-line tool that reads a text file and prints how many lines, words and characters it has.

## What you will get
- A `wordcount` command that takes a file path.
- Clear errors for a missing or unreadable file.
- Tests that cover empty files, accents and Windows line endings.

## What will be built
| Part | What it does | Size | Built by |
|---|---|---|---|
| Counting | Counts lines, words and characters of a text | S | a fast helper |
| Command line | Reads the file, prints the three numbers, handles errors | S | a fast helper |
| Tests | Checks the edge cases above | S | a careful helper |

## How it fits together
```mermaid
flowchart LR
  U[You] --> C[Command line]
  C --> F[File reader]
  C --> N[Counting]
  N --> P[Printed result]
```

## Key code changes
The counting rule is one small function: it returns lines, words and characters of the text.

```python
def count(text: str) -> tuple[int, int, int]:
    return (
        text.count("\n"),
        len(text.split()),
        len(text),
    )
```

## How it gets built
```mermaid
flowchart TB
  subgraph W1["Wave 1, in parallel"]
    A[Counting]
    B[Command line]
  end
  A --> T[Tests: wait for both]
  B --> T
```

## Decisions you can change
- Characters counted as: Unicode characters (default) | bytes
- Output: three labelled lines (default) | one line like `wc`
- Commits: leave my work uncommitted, superlite takes hidden checkpoints (default) | commit each task on my branch

## Risks
- Very large files: read in chunks (default) so memory stays small.

## Out of scope
- Several files at once, other output formats.

## How we will know it works
- `wordcount sample.txt` prints the expected three numbers for the sample files.
- A missing file prints a clear message and a non-zero exit code.

## Rough time and cost
About 3 to 6 minutes and $1 to $2 (rough, until linted).
````

## Do
- Plain words a non-programmer can follow; short sentences; every table row one sentence.
- Name parts by what they do for the human, not by file or function.
- Keep each diagram at 12 nodes or fewer, with labels in plain words.
- Quote every `subgraph` title and any label with spaces or punctuation (`subgraph W1["Wave 1, in parallel"]`), so the diagram renders.
- Say what you assumed; keep decisions as `default | alternative`. Always list the Commits decision; if the human picks per-task commits, run `sl autocommit on` after approval.
- Keep scope and parts exactly what the machine plan will contain: any change to scope or to an interface the human saw goes
  back to the human as one question.

## Do not
- No code outside `## Key code changes` (at most 4 snippets of at most 15 lines), no `%% taskgraph`, no `Produces`/`Consumes` lines, no `e.g.` examples, no file paths, no agent or model names.
- No more than two pages; no placeholders ("TBD").
- Do not dispatch, build or run `lint --stable` before the yes (`lint --stable`, `dispatch`, `wave0` and `build_prime` refuse); plain `lint` of the review plan is fine.
