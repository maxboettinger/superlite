- start 4ca43744e7e212099c65a299837f3c0fee30e9a5
- unblocked: dispatched T1 T2 at 16:05:14; waiting on fixes: none
- tests fast passed=4 failed=6 skipped=0 seconds=0.8
- tests fast passed=251 failed=0 skipped=0 seconds=5.5
- tests fast passed=2 failed=6 skipped=0 seconds=1.0
- tests fast passed=7 failed=1 skipped=0 seconds=0.5
- tests fast passed=8 failed=0 skipped=0 seconds=0.5
- tests fast passed=2 failed=6 skipped=0 seconds=0.4
- tests fast passed=4 failed=4 skipped=0 seconds=0.5
- tests fast passed=8 failed=0 skipped=0 seconds=0.4
- tests fast passed=49 failed=0 skipped=0 seconds=1.5
- tests fast passed=8 failed=0 skipped=0 seconds=0.9
- commit T1 d2e9bd0906 session-start deleted launch folder
- tests fast passed=1366 failed=0 skipped=0 seconds=4.8
- tests fast passed=11 failed=2 skipped=0 seconds=0.8
- tests fast passed=254 failed=0 skipped=0 seconds=8.7
- commit T2 06aecc1fb6 rewrite-test-runs wrapper runners
- tests fast passed=1 failed=0 skipped=0 seconds=0.0
- tests fast passed=254 failed=0 skipped=0 seconds=7.2
- tests fast passed=1 failed=0 skipped=0 seconds=0.0
- commit T3 5f32a7faad docs lines for the hook fixes
Ruling: T2's wrapper rule (prefix's last word remote, exec or run; inner = known runner or first plain word) replaces the plan's config-walk rule - simpler, any other wrapper keeps today's deny - cost if wrong: an unlisted wrapper keeps the false deny.
Ruling: T2's hidden_rest rejoins quote-cut segments into one command (lead's rework of its quote blanking) - blanking denied `echo 'x && pytest' >/dev/null` - cost if wrong: none known.
Ruling: no package review for T3 (two doc lines) - the lead checked both lines against the T1 and T2 diffs and the final review reads them - cost if wrong: a doc wording fix.
Ruling: bash 3.2 for T1 is covered by its tests run with /bin first on PATH (the reviewer's hand run was denied) - cost if wrong: none, the same hook code ran under 3.2.
- tests fast passed=4 failed=0 skipped=0 seconds=20.1
- tests fast passed=3 failed=0 skipped=0 seconds=160.9
- tests full passed=16465 failed=0 skipped=12 seconds=575.6
- tests fast passed=13 failed=2 skipped=0 seconds=0.6
- tests fast passed=15 failed=0 skipped=0 seconds=0.5
- tests fast passed=1573 failed=0 skipped=0 seconds=7.5
- commit T2 8a90a3b8cf rewrite-test-runs wrapper runners
- Ruling: finding 829be9f4c9 hooks/rewrite-test-runs:368 dismissed - hooks/rewrite-test-runs never sets set -u; an empty words array expands to nothing on bash 3.2 and 5 (fixer measured both)
- tests full passed=16467 failed=0 skipped=12 seconds=360.2
