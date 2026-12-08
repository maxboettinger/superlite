- start 5974dc7a3c05e88e143a1fedb15475e9dcc1a18c
- unblocked: dispatched T1 T2 at 17:38:20; waiting on fixes: none
- tests fast passed=2 failed=4 skipped=0 seconds=3.5
- tests fast passed=0 failed=5 skipped=0 seconds=0.7
- tests fast passed=61 failed=19 skipped=0 seconds=27.0
- tests fast passed=23 failed=1 skipped=0 seconds=4.5
- tests fast passed=24 failed=0 skipped=0 seconds=4.0
- tests fast passed=0 failed=1 skipped=0 seconds=0.7
- tests fast passed=0 failed=1 skipped=0 seconds=2.1
- tests fast passed=67 failed=1 skipped=0 seconds=49.8
- tests fast passed=68 failed=0 skipped=0 seconds=25.2
- tests fast passed=1669 failed=0 skipped=0 seconds=324.1
- commit T1 329dd12642 commit_task keeps to Owns
- commit T2 4279c4f892 incident resolve agrees with the packet
Ruling: incident resolve counts an entry open as the packet does (resolution not in RESOLVED, so `partial` stays open), not as finish.open_incidents does - the issue asks the packet and incident resolve to agree - cost if wrong: finish still counts `partial` as closed, as before.
Ruling: adjacent fix: commit_task with autocommit on commits only the task's paths, so a file staged before the call stays out of Tn's commit (plan-pass finding astra-1, sol-1) - same defect class as #1505 in the batch's file - cost if wrong: a pathspec commit refuses an edge path git cannot match.
Ruling: plan-pass findings on dispatched T1 and T2 go to their package reviewers as coordinator notes; T3 gained tests/scripts/test_docs_b161_tools.py (astra-4, sol-7) - T3 was not dispatched yet.
- tests fast passed=6 failed=4 skipped=0 seconds=4.0
- tests fast passed=24 failed=8 skipped=0 seconds=4.3
- tests fast passed=32 failed=0 skipped=0 seconds=4.8
- tests fast passed=237 failed=0 skipped=0 seconds=96.2
- commit T1 4523ad5d4d commit_task keeps to Owns
- commit T2 6198b8dc62 incident resolve agrees with the packet
- tests fast passed=11 failed=2 skipped=0 seconds=0.5
- tests fast passed=13 failed=0 skipped=0 seconds=0.3
- tests fast passed=2426 failed=0 skipped=4 seconds=190.5
- commit T3 9143cf9b97 docs rows
Ruling: T3 (docs rows only) gets no package review; the final reviewer reads its rows against T1's and T2's code - cost if wrong: a doc mismatch surfaces one round later.
- tests full passed=19321 failed=0 skipped=12 seconds=1211.2
- tests fast passed=10 failed=1 skipped=0 seconds=10.6
- tests fast passed=11 failed=0 skipped=0 seconds=10.5
- commit T1 d8f9d52068 commit_task keeps to Owns
- tests fast passed=11 failed=2 skipped=0 seconds=9.0
- tests fast passed=13 failed=2 skipped=0 seconds=3.4
- tests fast passed=11 failed=3 skipped=0 seconds=10.4
- tests fast passed=50 failed=0 skipped=0 seconds=8.7
- tests fast passed=64 failed=0 skipped=0 seconds=5.2
- commit T2 b2661874bc incident resolve agrees with the packet
- tests fast passed=1219 failed=1 skipped=0 seconds=323.1
- tests fast passed=12 failed=3 skipped=0 seconds=15.4
- tests fast passed=84 failed=1 skipped=0 seconds=67.4
- commit T1 6da5237460 commit_task keeps to Owns
Ruling: a tests/ docs.md in the folder of an owned path joins its task (docs_joins wins over the unowned-test rule, FR1); test_commit_scope_batch.py:173 expects the join - cost if wrong: a docs.md under tests/ commits with its folder's owner, as before the batch.
- tests fast passed=24 failed=1 skipped=0 seconds=14.5
- tests fast passed=25 failed=0 skipped=0 seconds=16.0
- commit T1 fb25f907fd commit_task keeps to Owns
- final review round 1: CHANGES_REQUESTED (FR1 1 finding fixed by F1; sol 3 of 8 fixed by F2, F3; F4 aligned the docs.md pin; 5 sol findings rejected)
- final review round 2: APPROVED
- tests full passed=19328 failed=0 skipped=12 seconds=1991.5
