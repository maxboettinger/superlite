# Who orchestrates: human orchestrator or AI orchestrator

A reference for maintainers and the docs: no brief, command or worker loads this file.

When someone asks superlite to create something, it first settles who orchestrates (D40).

- **Human orchestrator:** the human validates the plan before it is linted and sent off, in two phases. Phase 1: the review plan
  (`<plans>/<date>-<topic>.review.md`, `docs/superpowers/plans/` when it exists, else `docs/plans/`; plain words with diagrams; template in `../writing-plans/review-plan.md`) is shown with its
  path and a five-line summary. Phase 2, after the yes: `sl orchestrator approve --review <path>`, then the coordinator writes the
  machine plan from it (header `**Review plan:** <path>`), `schedule --insert`, `lint --stable`, dispatch.
- **AI orchestrator:** does everything itself (plan, lint, dispatch, rulings). While planning it asks one batch of major or
  uncertain decisions (brainstorming step 2; minor and medium ones are rulings; none when unattended). After the first
  dispatch it stops only for the destructive, outward-facing or security-sensitive actions and the major or
  uncertain decisions in the SDD "Stop conditions".

## The question (brainstorming, once)
One single-choice question, in the same `AskUserQuestion` call as brainstorming's other open questions (up to 4 per call):

- `Human orchestrator: I approve the plan before it runs`
- `AI orchestrator: asks only major questions while planning, then hands off`

Do NOT ask when the request already settles it: "decide yourself", "I am away", pre-approved design and plan, or any other
unattended signal (all mean AI). When no human can answer (a headless `claude -p` run), default to AI and record it:
`sl orchestrator set ai --by coordinator --ruling "orchestrator defaulted to AI - headless run, no human can answer - cost if wrong: none"`.

## The tool (`sl orchestrator`)
- `set human|ai [--by NAME] [--ruling TEXT]` writes `.superlite/orchestrator.json` `{mode, approved, by, time}`
  (`approved` is true for AI, false for human until `approve`).
- `approve --review PATH [--by NAME]` records the approval. Human mode only (exit 2 otherwise); `--review` is required (exit 2: write the
  review plan first; a missing file also exit 2); and a real human reply is required: `.superlite/human-replies.jsonl` (written only by the
  record-human-reply hook: UserPromptSubmit prompts and PostToolUse `AskUserQuestion` answers, `{t, approves, text}` each, while unapproved) must hold an `approves: true` line later than the review
  file's modification time, else exit 3 `BLOCKED: no human approval reply since the review plan was written; show the plan, ask the human to
  reply approve, end your turn`. The path and sha256 go to `orchestrator.json` (`review_path`, `review_sha256`). AI mode never needs `approve`.
  `status [--review PATH]` and `finish` print the review plan path and whether an approving reply exists.
- `bind [--plan P] [--force]` binds this session (`SUPERLITE_SESSION_ID`, written by the SessionStart hook, else
  `CLAUDE_CODE_SESSION_ID`) to the plan's `.superlite`; `set`, `approve` and `lint --stable` bind too, and a gate still pending in the
  session's previous folder moves along. The hooks then use that folder whatever directory the session was launched from. A folder
  another live session owns is refused (exit 2) unless `--force`, except that a session launched in the folder's own project (its launch
  directory, recorded as line 3 of the binding, is the `.superlite`'s parent) takes it over when the owner was launched elsewhere; an owner
  launched in the same directory still wins. `bind` without `--plan` targets the launch directory's `.superlite`, never the private folder; `set` without `--plan` then uses the session's private folder
  `~/.superlite/sessions/<id>.d/.superlite` until a plan binds (see `docs/hooks.md`).
- `end [--plan P]` closes the run: moves the run markers, `orchestrator.json`, `human-replies.jsonl`, `progress.md` and the run's logs
  into the main checkout's `.superlite/runs/<time>-<label>/` (with a `run.json` manifest and copies of the plan and its build report)
  and releases the binding, so the coordinator guard stops; the run outlives its worktree, and runs past the newest 30 are trimmed
  to their ledgers. `sl report --list` and `--show` read the archive. It refuses another session's folder and a `--plan` that no
  longer exists.
- `status` prints one line: `orchestrator: human, awaiting approval` / `human, approved <time> by <name>` / `AI` / `not set (ungated)`.
- Gate: in human mode without an approval `plan_tools lint --stable`, `dispatch`, `wave0` and `build_prime` exit 4 with
  `BLOCKED: human orchestrator selected, show the plan, ask for approval, then run sl orchestrator approve`.
  `schedule --insert`, `prune` and plain `lint` are never gated. With no `orchestrator.json` nothing is gated, so existing
  runs behave as before. `finish` prints the mode line (with the approval time in human mode).
- The gate stops the tools, not the model: the coordinator could still call `approve` itself. Only a human answer to the
  approval question may precede `approve`.

## The hard rule (human mode)
No build starts until the human approves the first plan, small requests included. Nothing is built, dispatched or written (except the
review plan) before the human's approving reply. The approval is asked in PLAIN TEXT; an AskUserQuestion answer counts only when its question or picked option names approval (such as `Approve`; an unrelated `Yes` does not) and no answer holds a veto word, and it counts as the reply too (#1700): show the review plan path, a five-line summary and "Reply approve to start, or tell me what to change", then end
the turn. Only after the reply run `approve --review`. `set human` writes `approved: false`. The hooks (coord-guard) deny code writes and
superlite agent dispatch while the mode is human and unapproved, and deny the model writing `orchestrator.json` or `human-replies.jsonl`.

## Scope rulings

Once the plan is approved (human mode) or its first task dispatched (AI mode), a ruling that adds, drops or changes a deliverable the approved plan, its spec or its issue asked for is written `Ruling: [scope] <decision> - <why> - <cost if wrong>`. `sl finish` lists those under `scope rulings:` (the `rulings:` list keeps them too); a batch lead also writes each into notes.md, so the ship summary and main's wait line show it.

## Benchmarks
Every prompt file under `bench/` (`prompt*.md`, `tasks/*/prompt*.md`) ends with `Orchestrator: AI, do not ask me to choose or to approve.`
(a test checks this), so the decider is never asked. To test the human gate, run the session in human mode:
`sl orchestrator set human` before the run (or ask for it in the prompt), expect `BLOCKED` from `lint --stable` until
`sl orchestrator approve`, and expect a headless run to end on the approval question.

## Proposed, not built: a hook (owned by the hooks session)
A PreToolUse hook on `AskUserQuestion` that, when `.superlite/orchestrator.json` says `ai`, denies the call with
`AI orchestrator: decide yourself, record a Ruling` unless the question's text names a destructive, outward-facing
(push, merge, publish) or security-sensitive action, or a major or uncertain decision. It should allow the call when the file is absent or says `human`,
log each denial as an incident `kind: rule-block`, and also deny a Bash call of `sl orchestrator approve` unless an
`AskUserQuestion` answer was received earlier in the session.
