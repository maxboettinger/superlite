- start ac5d8597c5059b8f352e4317e3c0a169f9625dbb
- unblocked: dispatched T1 T2 at 19:40:04; waiting on fixes: none
Ruling: T2's change of the verbatim test to `src/a00n` stands - bash reads `$$n` as the PID then a literal n; the plan's `src/a00x` was a plan defect - cost if wrong: none, the test pins bash's reading.
Ruling: T1's table-pair rule counts a `("word", "text")` pair only when the text holds a space - fleet.py's state tuple `("stopped", "blocked")` otherwise suggested `sl fleet stopped` - cost if wrong: a routed word with one-word help is not suggested (falls back to the name guess).
- commit T1 c3bfd75b52 sl subcommand guess
- commit T2 a7292be350 guard dollar-dollar and protected hint
- tests fast passed=122 failed=0 skipped=0 seconds=1.3
- tests fast passed=7 failed=0 skipped=0 seconds=1.3
- tests full passed=17694 failed=0 skipped=12 seconds=556.7
- tests fast passed=17 failed=2 skipped=0 seconds=0.5
- tests fast passed=19 failed=0 skipped=0 seconds=0.4
- commit T2 c4eb5d7c7a guard dollar-dollar and protected hint
