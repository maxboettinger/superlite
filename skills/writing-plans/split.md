# Write for the split

Read this before you order the tasks.

## Write for the split

1. **Root tasks first, then the rest.** Write the plan in two Writes, so the first tasks build while you write the rest. The first Write holds the header, Global constraints, the main diagram, a `%% taskgraph` that declares only the tasks this Write adds, optionally a Wave 0 skeleton task (`Kind: mechanical`, `Model: haiku`; if you omit it, `sl wave0` builds the skeleton brief from your Produces lines and Global constraints, so state the language and test command there), and the root tasks (no incoming edges), each with exact `Produces` lines, the correct `Kind` and a size inside the band. Run `prune` and `lint --stable` on it and dispatch its `DISPATCH NOW:` line. Then append the other tasks, each after its producers, add their nodes and edges to the taskgraph, run `prune` and `lint --stable` again and dispatch the newly stable ones. Declare a task in the taskgraph only in the Write that adds its block: a node without a block stops `prune` and `schedule --insert`. Wave 0 stubs only what the first lint sees consumed, so a later consumer of a root task keeps its edge and waits for that task's commit. Every block is complete, with no placeholders, so lint can mark it stable.
2. **Producers first, with exact `Produces` lines.** Lint resolves each `Consumes` against some task's `Produces` line, so write producers before their consumers: exact name, parameter types and return type. An exception class item lists its bases (`Name(Exception)`), and a name default stays a name in the code (a default written as a name is not turned into a literal). A consumer is then stable the moment it's written, even while its producer is still building or being fixed.
3. **Finish each task block before starting the next.** No placeholders, and every field filled. A half-written task is a fix task, and so is everything with an edge to it.
4. **Size each task for the band as you write it.** Fill Components, LOC owned and Tests honestly, and aim for 2-5 min predicted. Something that looks over 6 min is two blocks from the start (server / UI, engine / CLI), not one block that lint sends back.
5. **Fewest edges.** Draw an edge only when a task's tests run another task's code, never for an interface that has examples (rule 7). Order tasks so that those with no edges come first and each later task adds only what the earlier ones unblock.
6. **Mark the easy ones.** A task that meets the `Kind: mechanical` rules gets `Kind: mechanical` and `Model: haiku` when you write it.
7. **Contract examples.** Under every `Produces` another task consumes that returns structured data, add 2-3 `e.g.` lines: a call and its result with concrete values, in the plan's own language, for example `e.g. parse("1+2") -> Binary("+", Num(1), Num(2))`. One source, two uses: the consumer's fake returns exactly these examples, and the producer's tests assert them. Lint reports `EXAMPLE:` for a consumer whose producer has none (a fix task until it does), and `EDGE:` for an edge that exists only for interfaces with examples: drop it, or run `plan_tools prune` before the first dispatch. Prune keeps an edge whose producer gets no Wave 0 stub (`**Wave0:** none`, or no new file to stub). Never say stubs cannot compute values: examples are the values.

## AI plan pass

In T3, skip this pass unless the user explicitly requests the opinion workflow.

AI orchestrator with a plan only: a human orchestrator gets no superlite pass, and a build without a taskgraph plan gets only the review pass (`../subagent-driven-development/fixing.md`).

After the plan's last Write, its `lint --stable` and the dispatch of its `DISPATCH NOW:` line, start `sl opinion run --stage plan --plan $PLAN --input <abs plan> --member astra,sol` as a Bash call with `run_in_background: true` and `timeout: 1800000`. Under T3, call `t3_background_wait` with its id before you end any turn while it runs. Dispatch never waits for it, and a skipped member never blocks the run.

Collect the result before the final review starts; wait for it then if it still runs. Check each finding against the code and the current plan (research rule: `../subagent-driven-development/SKILL.md` `## Coordinator batching`):
- real, on a task not dispatched yet: patch it like a FIX task;
- real, on a dispatched task: a follow-up fix task (dispatched blocks stay frozen);
- false: `sl opinion reject --plan $PLAN --id ID --why TEXT`.

A `t3-stop:` line is handled as in `fixing.md`, `## Opinion pass`.

## Split by interface

1. **Interface stubs in Wave 0.** Wave 0 holds the skeleton (manifest, package inits, test config, shared error types) and interface stubs for every `Produces` another task consumes. `plan_tools.py stubs` generates them from your `Produces` lines, so write those lines exactly as `module.function(args) -> ret` or `Class.method(args) -> ret`, with a one-line contract in the task. The stub is the contract: implementers may not change a signature without a coordinator ruling.
2. **A task waits only when its tests execute another task's code.** Consumers test against stubs with small fakes, never against the real producer. Integration tests that run both sides go in one small integration task per package at the end, so the consumers themselves don't wait. On pytest projects the consumers' own tests still run against the real producer later, through the seam check (`SUPERLITE_REAL=1` swaps each fake for the real code). Other stacks have no such rerun: the fake stays in a test-support file, and the package's integration task runs the real seam. A chain like parser → evaluator → workbook → CLI becomes one wave of four tasks against stubs, plus the integration task.
2a. **Keep the chain short.** Lint fails with `CHAIN [chain-<id>]:` when the predicted critical path is over 2.5 times the larger of the longest task and the total work divided by the peak width (with 3 or more tasks on it). Stub more interfaces, or add `Ruling: sequential [chain-<id>] - <why>` when the order really is forced, such as a migration before its users. Copy the id from the lint line, since lint ignores a ruling without it. Lint reads this ruling and the `MISSED TARGET` one, `Ruling: accept predicted N min - <why>`, each on its own line, from the plan outside a code fence and from `.superlite/progress.md`; a line marked `(superseded)` does not count.
3. **Keep every task inside the size band.** The only measure is predicted time, held in `config/predictor.json` as `size_band` (low_min 1.5, high_min 6.0). Over high_min lint fails `SIZE:`: split along components, for example a server+UI task becomes server (against the workbook stub) and UI (against the spec's JSON contract). Under low_min it prints `NOTE:` (consider merging with a related task in the same package) and never fails. `predict --refit` moves the band from measured task times. The 80k context ceiling stays.
4. **Slow tests stay out of the inner loop.** Mark them `Tests: slow`. Implementers run only fast tests during TDD, and slow suites run once in the background after commit.
5. **Diagrams show the run.** The graph and schedule show the width and length of the run before anything runs, when a bad split is cheapest to fix.
