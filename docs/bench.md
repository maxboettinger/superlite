# Optimisation sessions with `sl bench score`

`sl bench score --task T [--reps N]` runs one capability task N times on the current checkout. It scores only the trials of that run id. It prints exactly one flat JSON object on stdout: metric name to number.

max-core's `hillclimb eval` reads that object through the `.maxapp` key `hillclimb_eval`. A metric without a value is left out of the object and named on stderr, because `hillclimb eval` refuses an object that holds a non-number. The `hillclimb_eval=` line for `.maxapp` goes to stderr, as in [experiments](experiments.md).

## Session rules

- One eval is active per session.
- The session uses the performance mode of `hillclimb eval`. Three baseline runs give the noise band. A change is kept only when the primary metric moves past its noise band and no guardrail moves against it.
- `success_rate` and `score` are always guardrails.

## Guard

The score command applies the guard of the benchmark against the stored baseline. A candidate that fails the guard is `rejected`. The command prints `saving rejected: quality lower` and the flipped tasks on stderr, prints no metric, and exits 1. The eval command of max-core treats a non-zero exit as a failed eval, so hillclimb never keeps that change.

With no comparable stored baseline the command prints the metrics and `no baseline` on stderr. The guardrails of `hillclimb eval` still apply.

## Protected files

The eval globs protect `bench/capabilities/**`, so a session cannot edit the tasks or the baseline it is scored against. The benchmark adds no optimisation loop of its own.
