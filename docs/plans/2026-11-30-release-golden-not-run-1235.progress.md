- start cec9c6a1d8d0fca971e74a83b7b4b0f91bc9b812
- unblocked: dispatched T1 at 16:58:04; waiting on fixes: none
- commit T1 69d87ef16a release golden not-run exit 2
- tests fast passed=30 failed=0 skipped=0 seconds=10.7
- tests full passed=15228 failed=0 skipped=12 seconds=686.4
Ruling: a not-started golden case with no red and no missing case exits 2 with `machine busy: retry sl release when a slot is free`, no wait for a slot - main's ruling "Exit 2, retry later" - cost if wrong: the user reruns sl release by hand
Ruling: a red golden case wins over a not-started one (exit 1, no busy line); a missing case stays exit 1 - a regression or lost row is the stronger signal - cost if wrong: a busy machine plus a red case reads as red only
Ruling: --dry-run exits 2 on a not-started case - it runs the same golden batches - cost if wrong: a dry run reports busy instead of fine
