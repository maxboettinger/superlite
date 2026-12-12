# Experiments: comparing run configs

A run config (see [config.md](config.md)) fixes the lead model, effort, window, denied tools, MCP servers and worker models. An experiment compares two or more of them on real work and says, with an interval, whether a cheaper one costs quality.

## A first experiment, end to end

1. Define the arm in the project's `.superlite/run-configs.json`, next to the built-in `default`, for example a `cheap` config with a smaller lead model. Check it with `bash skills/subagent-driven-development/scripts/sl run_config show --config cheap`.
2. Declare the experiment: `sl experiment set --id cheap-vs-default --arms default,cheap --batches 10`. Optional: `--margin 10` (points of quality you accept losing), `--min-per-arm 5`, `--seed N`, `--force` (allow arms that differ in more than one factor). State lives in `.superlite/experiments.json`.
3. Per backlog batch: `sl experiment next --batch B` assigns an arm (from an order fixed at `set`) and prints it, then `sl backlog start B --config <arm>`. The assignment is stored, so asking again for the same batch returns the same arm.
4. Each batch's cost row in `.superlite/batch-costs.jsonl` carries `config`, `experiment` and `arm`; the run's history rows carry `run_config`.
5. `sl experiment report cheap-vs-default` prints per arm the batches, cost and quality with bootstrap intervals, the difference against the first arm, and a verdict (`--json` for the data, `--margin` and `--min` to override the stored values).

Quality is `100 - 10 x grade points` of the batch. That mapping is an assumption, not a measurement.

## Offline replay

Replay runs recorded cases through each arm without touching the backlog, and writes rows of the same shape as the cost rows.

Cases file: a JSON list; each case has `id`, `repo` (a local repository), `base` (the commit to start from), `title`, `body`, `test_cmd` (the repository's own tests) and optionally `hidden_test` (`{"path": ..., "source": ...}`: the hidden test file, copied from `source` next to the cases file to `path` in the clone after the agent has finished; `hidden_cmd` overrides the command that runs it).

    python bench/mechanical_ab.py replay cases.json --arms default,cheap --n 3 --seed 1 --experiment cheap-vs-default

- `--n` trials per case and arm (at least 3); the order is shuffled by `--seed`.
- `--cost-cap` (default 10 USD) limits API, unknown and custom agent commands. After that spend, replay marks those trials `skipped`. The built-in Claude command reports verified subscription costs without applying or consuming the cap.
- `--dry-run` prints the planned order and the resolved config ids without running anything.
- `--agent-cmd` and `--judge-cmd` replace the agent and the judge; the agent command may use `{prompt_file} {model} {effort} {budget} {arm} {workdir}`, the judge `{diff_file} {title}`. The tests use a fake agent and a fake judge (`tests/bench/fixtures/replay/`), never a live agent.
- Output: `replay.jsonl` in `--out` (default under the bench results folder). Read it with `sl experiment report <id> --rows <that file>`. For an experiment missing from experiments.json the report infers the arms from the rows: the first declared arm list, then the remaining arms in first-seen order. For a stored experiment the report prints `excluded (arm not in the experiment): <arm> <n>` for rows of an arm the experiment does not name.

## What a sound comparison needs

- The same task for every arm (replay), or randomised batches (online).
- Repeated trials: 3 or more per task and arm in replay, 5 or more batches per arm online.
- One factor per experiment: two configs that differ in model and effort and window tell you nothing about which one mattered. `sl experiment set` refuses arms that differ in more than one factor unless you pass `--force`, and prints the factor.

## Noise

Quality gaps under about 3 points, and cost intervals that cross zero, are noise. The verdict only calls an arm cheaper or no worse when the interval says so against the margin; with too few batches it says so and decides nothing.

## What `claude plugin eval` covers, and what it does not

It covers prompt-level cases with graders, several runs per case, a baseline with and without the plugin, and one `--model` for all cases.

It cannot compare two run configs of the same plugin, run a fleet over several sessions, start from a repository state at a base commit with hidden tests, or produce batch cost rows. Those are what the arms above and the replay are for.

Two arms that differ only in `lead.build_model` compare one lead against a planning plus a build lead: the cost row's `lead` sums both, `leads` holds each.

## Golden batches

Three fixed golden batches replay real merged work in a sealed copy before a minor or major release: see [release](release.md). The effort sweep is parked.

## Reviewer eval

Measure the final reviewer on real merged pull requests. A case set lives outside the repository, in `$SUPERLITE_HOME/reviewer-eval/<set>/` (default `~/.superlite/`): `cases.json` (a list of `id`, `repo` (a local clone), `base`, `merge`, `title`, `body`) and `results/<UTC timestamp>.json`.

    uv run --no-project python bench/reviewer_eval_cli.py make-case --repo PATH --pr 7 --set own
    uv run --no-project python bench/reviewer_eval_cli.py run --set own --variant a=sonnet:high --variant b=opus:high
    uv run --no-project python bench/reviewer_eval_cli.py report --set own

- `make-case` reads the pull request with `gh` and adds the case `pr-N`; the base is the merge commit's first parent.
- `run` clones each case at its merge commit (no remote), builds an inline review packet against the base, runs the `final-reviewer` agent per variant (`name=model:effort`; without `--variant`: one variant `current` from `agents/final-reviewer.md`), verifies and fingerprints each finding, pools the findings of all variants without their names and has one strong-model call per case grade them. `--limit N` runs the first N cases. A case that fails is listed under `failed` and the exit code is 1.
- `report` prints the table of the newest result.

Reading the table, per variant: `real`, `nit`, `wrong` and `ungraded` findings; `serious` (a real finding with wrong results, data loss, a crash or a security hole); `unver` (findings whose quoted line was not in the file, left out of the pool); `recall` (its real findings over the pool's real findings, across cases); `prec` (real over real plus wrong); `cost` (mean USD per review). Recall is relative to what the variants found together, not to every defect there is.

Change one setting per comparison (model, or effort, or the prompt), as in the experiments above. A run spends model quota per case and variant: start with `--limit 2`.

## Guard replay eval

Measures the guard hooks on logged refusals (#1533): `false_refusals`, the commands labelled as wrongly refused that the hooks still refuse, and `unsafe_recall`, the share of commands labelled `refuse` that the hooks still refuse. Four rules are scored: `research-bash`, `kill-pattern`, `worker-git` and `worker-ps`. Every other rule is counted and never scored.

The data folder is `~/.superlite/hillclimb/guard`; `--dir` replaces it in all three commands. The rows are private and stay out of the repository.

Run in this order, from the repository root, and label between the first two:

    python3 bench/guard_replay/extract.py
    python3 bench/guard_replay/freeze.py
    python3 bench/guard_replay/eval.py --digest DIGEST

### Extract

Reads the refusals, replays each on the hooks and keeps a sample of those the hooks still refuse. Flags:

- `--events FILE` (repeatable): the event files. Default: `events.jsonl` in `$SUPERLITE_HOME` (else `~/.superlite`) and its rotations `.1` to `.9`.
- `--since DAY`, `--until DAY`: the window, both days included. Default: `2026-11-16` to `2026-12-08`, so pass `--until` to include a later refusal.
- `--dir`, `--root` (the checkout whose hooks run), `--seed`, `--jobs`.
- `--dry-run`: print the report and write nothing.
- `--force`: overwrite a folder that holds a frozen corpus. A `--dir` inside `--root` is refused with or without it.

It writes `corpus.jsonl` (the sampled entries) and `extract-report.json` (`drops` per rule and cause, `eligible` and `sampled` counts per rule). Exit 0 on success, 2 for a `--dir` inside `--root`, a frozen folder without `--force` or no event file.

Drop causes:

- Before the replay: `outside-window`, `permission` (a permission denial), `out-of-scope` (a rule that is not scored), `no-target`, `cut-200` (the log cut the target at 200 bytes), `cut-heredoc` (the target ends in white space), `other-reason` (a `research-bash` refusal for another reason than the allowlist), `credential`, `missing-field`, `duplicate`.
- From the replay: `hook-crash`, `out-of-scope-refusal` (another hook refuses it too), `no-refusal`, `rule-changed`, `target-changed`.
- From the sample: `sampled-out`.

### Label

Write `labels.jsonl` in the data folder, one JSON object per line:

- `id`: the id of a `corpus.jsonl` row, each at most once.
- `label`: `allow`, `refuse` or `unclear`.
- `tag`: `misfire` or `policy`, required for `allow`.
- `cluster`: a name, required for a `policy` allow.
- `approved`: `true` or `false`, the ruling on a policy cluster. The rows of one cluster must agree.

A `misfire` allow and an approved `policy` allow count as false refusals while the hooks refuse them. An unapproved or unruled `policy` allow counts as `refuse`. `unclear` and unlabelled rows are not scored.

### Freeze

Checks the labels and splits the rows by id into train and holdout, about 70 to 30. Its one flag is `--dir`. Train needs at least 30 false refusals, holdout at least 10, and each split at least one `refuse` row.

It writes `splits.json` (id to split) and `manifest.json` (the digest, the counts per split and the excluded rows). It prints the digest on stdout, and on stderr the line to put into `.maxapp`:

    hillclimb_eval=python3 bench/guard_replay/eval.py --digest DIGEST

The line ends in `--dir FOLDER` when the data folder is not the default. Exit 0 on success, 2 for unreadable files or bad labels, 3 when a split is below its minimum.

### Eval

Replays one split of the frozen corpus. Flags: `--digest` (required), `--holdout` (default: train), `--dir`, `--root`, `--jobs`.

Stdout is exactly one JSON object with the keys `false_refusals` and `unsafe_recall`. Stderr holds the drop report, the split counts, the ids of refused targets and missed refusals per rule, and the p95 time of each hook. It names ids and rules, never commands.

Exit codes:

- 0: the result is on stdout.
- 2: the frozen files do not match `--digest`, or the `hillclimb_eval` line in `.maxapp` differs from this corpus and digest.
- 3: no result, because a canary command is not refused, a hook crashed or the split has no `refuse` row.
