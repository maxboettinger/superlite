- start 72bbcb1f3c3bc92e61642228b508c1f8be3a986c
- unblocked: dispatched T1 at 02:26:36; waiting on fixes: T2 T3 T4 T5
Ruling: accept predicted 30.7 min - T2-T5 run T1's walk test as their verdict, so they wait for its commit - about 10 min wall time
- tests fast passed=36 failed=21 skipped=0 seconds=3.1
- tests fast passed=7 failed=0 skipped=0 seconds=1.1
- commit T1 0dc9453a05 two-pass walk test
- tests fast passed=0 failed=6 skipped=0 seconds=3.3
- tests fast passed=1 failed=7 skipped=0 seconds=3.0
- tests fast passed=7 failed=0 skipped=0 seconds=1.1
- tests fast passed=6 failed=0 skipped=0 seconds=3.2
- tests fast passed=10 failed=0 skipped=0 seconds=4.4
- tests fast passed=136 failed=0 skipped=0 seconds=6.3
- tests fast passed=312 failed=0 skipped=0 seconds=36.0
- tests fast passed=196 failed=0 skipped=0 seconds=34.7
- tests fast passed=639 failed=0 skipped=1 seconds=64.4
- commit T2 3b75990447 single-parser tools take --plan
- commit T4 14822c29d0 five subcommand tools take --plan
- commit T5 5a3a5ad73b seven subcommand tools take --plan
- tests fast passed=10 failed=0 skipped=0 seconds=6.9
- commit T3 3705bedafa backlog routing takes --plan
Ruling: T3's red run is T1's (tests (fast): 36 passed, 21 failed, test_tool_takes_plan[backlog], [backlog_run] and the notes test among them); the coordinator's run_tests --task T3 on its node ids gave 10 passed, 0 failed - T3's own verify ran 0 tests - none
- tests fast passed=64 failed=0 skipped=0 seconds=5.3
- tests full passed=16803 failed=1 skipped=12 seconds=343.2
- tests fast passed=8 failed=1 skipped=0 seconds=0.7
- tests fast passed=73 failed=0 skipped=0 seconds=4.5
- commit T3 8fb74a386b backlog routing takes --plan
- tests full passed=16804 failed=0 skipped=12 seconds=338.4
Ruling: run_tests --base-skips not run - the 12 skips are env-gated (E2E, macOS-only, Windows, real herdr), the same 12 B406 measured on its base - a new skip would hide one test
