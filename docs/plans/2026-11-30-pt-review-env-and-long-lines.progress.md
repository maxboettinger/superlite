- start 0b115de6bdd9bdc959a28a182929dcd642b0dbce
- unblocked: dispatched T1 at 22:15:35; waiting on fixes: none
Ruling: docs/tools.md stays in T2 although B380's run also owns it: T2 changes only the two pt_review packet rows (lines 44, 46), so a ship-rebase conflict is unlikely and is resolved at bump (lead's ruling).
- tests fast passed=2 failed=8 skipped=0 seconds=2.2
- tests fast passed=84 failed=0 skipped=0 seconds=10.1
- tests fast passed=221 failed=0 skipped=0 seconds=53.1
- commit T1 2568bafc5c part 3 env and setup
- tests fast passed=1 failed=7 skipped=0 seconds=0.3
- tests fast passed=916 failed=0 skipped=0 seconds=65.6
- commit T2 de0e5cb97b packet keeps long added lines
- tests fast passed=1938 failed=0 skipped=0 seconds=228.3
- commit T1 87a6db56c6 part 3 env and setup
- commit T1 6c5ccc57bc part 3 env and setup
- commit T2 37f75b8e9c packet keeps long added lines
- tests full passed=15463 failed=0 skipped=12 seconds=416.9
Ruling: [scope] part 3 applies test-cmd.json env and setup only to a consumer's cmd=; the bare-pytest fallback stays as today, since run_tests' built-in pytest runner gets neither - #1231 pinned the fallback - cost if wrong: a pytest-only consumer needing config env still fails part 3.
Ruling: adjacent fix: part 3's cmd= run and setup capture to files (run_tests.run_captured), so a child process they leave running is no hang - parity with run_tests --task - cost if wrong: none known.
Ruling: adjacent fix: a -/+ pair line shown whole no longer ends 'read the file for the rest' (only a cut side does) - the #1248 symptom on whole pairs - cost if wrong: a reviewer reads one note fewer.
