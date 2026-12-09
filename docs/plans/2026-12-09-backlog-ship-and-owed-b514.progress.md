- start b7693a74422745a2a00a5479654b27e1fd7abe6c
- unblocked: dispatched T1 T2 at 14:14:23; waiting on fixes: none
- tests fast passed=29 failed=9 skipped=0 seconds=0.9
- tests fast passed=52 failed=3 skipped=0 seconds=1.2
- tests fast passed=65 failed=1 skipped=0 seconds=1.6
- tests fast passed=38 failed=0 skipped=0 seconds=0.6
- tests fast passed=2 failed=4 skipped=0 seconds=0.4
- Ruling: T1 also commits tests/scripts/test_backlog_ship_conflict_retry_1074_1075.py - T1's exit change flips the rc expectation in this test's timeout case (line 113)
- tests fast passed=66 failed=0 skipped=0 seconds=1.7
- commit T1 a5debc9e73 Ship waits exit 0
- commit T2 f8cf29eaa1 owed --done takes unverified ids
- tests fast passed=93 failed=0 skipped=0 seconds=1.1
- tests fast passed=11 failed=5 skipped=0 seconds=0.5
- tests fast passed=23 failed=1 skipped=0 seconds=0.9
- tests fast passed=24 failed=0 skipped=0 seconds=0.6
- commit T3 291871e1c0 Docs for ship waits and owed unverified
- tests fast passed=24 failed=0 skipped=0 seconds=0.7
- tests fast passed=26 failed=1 skipped=0 seconds=0.7
- tests fast passed=24 failed=0 skipped=0 seconds=0.8
- tests fast passed=20 failed=4 skipped=0 seconds=0.8
- tests fast passed=24 failed=0 skipped=0 seconds=0.8
- tests fast passed=22 failed=4 skipped=0 seconds=1.1
- Ruling: T2 also commits tests/scripts/test_backlog_undo_586.py - final-review fix outside every Owns
- commit T2 cf89e662fa owed --done takes unverified ids
- tests fast passed=26 failed=0 skipped=0 seconds=0.8
- Ruling: T3 also commits tests/scripts/test_docs_b26.py - final-review fix outside every Owns
- commit T3 342b508b5f Docs for ship waits and owed unverified
- tests fast passed=5 failed=0 skipped=0 seconds=39.6
- tests full passed=20536 failed=0 skipped=13 seconds=543.5
Ruling: [scope] #1597 adds no new blocking flag; lock already waits up to --wait 500 s in one call and keeps its queue place - spec 2.3 - a lead still reruns lock after 500 s
Ruling: exit 4 retired for WAIT/RERUN, now exit 0 - no code reads it (R1) - a caller outside the repo reading 4 would see 0
Ruling: --done takes unverified ids keyed by text in unverified_done - mirrors undone_done - identical unverified texts get marked together
Ruling: adjacent fix: unverified=K skips done, filed and dropped items - mirrors undone=N - none
Ruling: plan pass: 6 findings accepted and fixed, 10 rejected with evidence - see opinions/plan-1.json - none
- final review round 1: APPROVED
