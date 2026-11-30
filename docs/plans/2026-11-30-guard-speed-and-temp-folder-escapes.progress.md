- start cec9c6a1d8d0fca971e74a83b7b4b0f91bc9b812
Ruling: accept predicted 77.1 min - all three tasks edit guard_judge.py, so they run in sequence - cost: a longer build
Ruling: [scope] the link refusal covers every destination outside the project, not only temp folders - the guard has no temp notion for a literal path and ~/l passes the same way - cost: a coordinator linking project folders outward is blocked
Ruling: [scope] a dot glob that may be .. is unknown inside the project too (docs/.*/x.md reaches the root) - same hole class - cost: a false block on a dot glob with more path below it
- unblocked: dispatched T1 at 17:10:21; waiting on fixes: none
- tests fast passed=27 failed=3 skipped=0 seconds=86.3
- tests fast passed=0 failed=30 skipped=0 seconds=11.9
- tests fast passed=27 failed=3 skipped=0 seconds=39.2
- tests fast passed=28 failed=2 skipped=0 seconds=33.6
- tests fast passed=1105 failed=0 skipped=0 seconds=153.7
- commit T1 94f704c8ef linear block feed for long loop scripts
- tests fast passed=5 failed=11 skipped=0 seconds=0.7
- tests fast passed=16 failed=0 skipped=0 seconds=4.2
- tests fast passed=1121 failed=0 skipped=0 seconds=91.2
- commit T2 5ac76f82b6 refuse a link into the project made outside it
- tests fast passed=8 failed=9 skipped=0 seconds=5.0
- tests fast passed=15 failed=2 skipped=0 seconds=1.9
- tests fast passed=1138 failed=0 skipped=0 seconds=112.8
- commit T3 55cc1314a5 braces and dot globs below a folder cannot climb into the project
- tests fast passed=107 failed=0 skipped=0 seconds=15.7
- tests full passed=15268 failed=1 skipped=12 seconds=457.6
- commit T3 248c58890e braces and dot globs below a folder cannot climb into the project
- tests full passed=15269 failed=0 skipped=12 seconds=611.1
- commit T3 dcc6dcebb2 braces and dot globs below a folder cannot climb into the project
- tests full passed=15274 failed=0 skipped=12 seconds=462.0
