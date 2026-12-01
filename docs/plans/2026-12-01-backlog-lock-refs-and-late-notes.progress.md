- start 76ae6303b471587f87dea64bb1a8e673e94ca48a
- unblocked: dispatched T1 T2 at 02:53:29; waiting on fixes: none
- tests fast passed=0 failed=11 skipped=0 seconds=0.9
- tests fast passed=0 failed=10 skipped=0 seconds=0.6
- tests fast passed=28 failed=0 skipped=0 seconds=0.9
- tests fast passed=10 failed=0 skipped=0 seconds=0.4
- tests fast passed=690 failed=0 skipped=0 seconds=23.0
- tests fast passed=4800 failed=10 skipped=1 seconds=203.2
- tests fast passed=36 failed=0 skipped=0 seconds=5.0
- commit T1 ef1ff0954b lock paths stay shared
- Ruling: T1 also commits tests/scripts/test_backlog_brief_jira_208.py - test_github_lead_brief_unchanged pins the whole approved lead brief; it gains the LATE_NOTES line (#1282), as T1's Notes allow
- commit T2 38ce63c714 notes add after merge
- tests fast passed=57 failed=0 skipped=0 seconds=1.8
- tests fast passed=37 failed=0 skipped=0 seconds=1.3
- tests fast passed=4810 failed=1 skipped=1 seconds=240.6
- tests full passed=16000 failed=1 skipped=12 seconds=339.2
- commit T1 63582c463f lock paths stay shared
- tests fast passed=1 failed=1 skipped=0 seconds=0.3
- tests fast passed=21 failed=1 skipped=0 seconds=5.0
- tests fast passed=22 failed=0 skipped=0 seconds=0.5
- tests fast passed=121 failed=0 skipped=0 seconds=1.8
- commit T2 0a3da89532 notes add after merge
- tests full passed=16002 failed=0 skipped=12 seconds=341.7
Ruling: [scope] #1279: shared paths get their own `Standing note: shared machine-wide paths` line, not REF_READ as the issue suggested; the type test follows links - REF_READ grants research reads and keeps research workers local - cost if wrong: a research brief naming a lock in its own words is refused until it copies the note's line
Ruling: adjacent fix: backlog_ship._root falls back to SUPERLITE_FLEET_PARENT_DIR's parent when the cwd is gone or outside git - maxapp ship may remove the lead's worktree before notes --add - cost if wrong: a stale env var points at another checkout's backlog.json
Ruling: test_backlog_brief_jira_208.py gains the LATE_NOTES line (it pins the whole approved lead brief) - cost if wrong: none, text-only expectation
