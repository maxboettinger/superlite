- start c1a46e9e570b68cf8d6e8855e586270d8f5a57c0
- unblocked: dispatched T1 at 16:47:34; waiting on fixes: none
- commit T1 59f9ae48f3 research command warning
- unblocked: dispatched T2 at 16:55:09; waiting on fixes: none
Ruling: plan pass findings astra-1..5,7 and sol-1..7 are real and became follow-up task T2 (T1 was dispatched and frozen); astra-6 and sol-8 rejected - lead's ruling - cost if wrong: one more fix round
Ruling: W3 (T2) runs on this Mac: fleet spawn fell back to local after maxtower-wsl stalled, despite placement exclude local (feedback filed); its test runs cover only the touched files, which the standing note allows locally - lead's ruling
- tests fast passed=144 failed=20 skipped=0 seconds=1.5
- tests fast passed=272 failed=0 skipped=0 seconds=3.0
- tests fast passed=168 failed=0 skipped=0 seconds=1.1
- commit T2 8c0e4aeba9 plan-pass fixes
- tests fast passed=272 failed=0 skipped=0 seconds=1.8
- tests full passed=21418 failed=3 skipped=13 seconds=460.3
- tests fast passed=317 failed=0 skipped=0 seconds=4.2
- commit T1 0efc130d53 research command warning
- tests full passed=21420 failed=1 skipped=13 seconds=401.0
Ruling: FR1 finding 2 (tests/scripts/test_run_tests_close_incidents.py:71 red) is deferred as a flaky test outside this batch's code: green in this batch's first full run, 5 of 5 green alone on the same runner, run_tests.py untouched; Follow-up line in notes.md; the stamp run on the finished tree decides - lead's ruling - cost if wrong: a red stamp run sends it to a fixer then
- commit T1 7b661f0a18 research command warning
- final review round 1: CHANGES_REQUESTED (run cue reach fixed by F2; flaky run_tests test deferred)
- tests full passed=21427 failed=0 skipped=13 seconds=469.7
Ruling: a backticked span list shares one verdict: a span joined to the previous one only by whitespace, commas, and/or takes that span's cue and negation result (FR2 findings) - lead's ruling - cost if wrong: a missed or extra warning on a list
- commit T1 12cb265137 research command warning
- final review round 2: CHANGES_REQUESTED (span lists share one cue and negation verdict, F3)
- tests full passed=21428 failed=3 skipped=13 seconds=392.1
Ruling: round 3 full run red on 3 timing tests outside this batch's code (test_full_gate_655, test_packet_run_start, test_test_layers); 3 of 3 green rerun alone on the same runner (load 4-5); deferred as flakes with a Follow-up; the stamp run decides - lead's ruling
- final review round 3: CHANGES_REQUESTED (code approved; only 3 timing flakes outside the batch, deferred by ruling)
- tests full passed=21431 failed=0 skipped=13 seconds=239.4
- tests full passed=21569 failed=1 skipped=17 seconds=826.6
- tests fast passed=0 failed=1 skipped=0 seconds=0.3
- tests fast passed=1 failed=0 skipped=0 seconds=3.0
- tests fast passed=1 failed=0 skipped=0 seconds=0.3
- tests fast passed=1 failed=0 skipped=0 seconds=0.4
- tests fast passed=1 failed=0 skipped=0 seconds=0.7
- tests fast passed=1 failed=0 skipped=0 seconds=0.6
- tests fast passed=0 failed=1 skipped=0 seconds=1.6
- tests fast passed=174 failed=0 skipped=0 seconds=1.2
- tests fast passed=174 failed=0 skipped=0 seconds=1.3
- tests fast passed=174 failed=0 skipped=0 seconds=1.2
- commit T1 eeea3e53b0 research command warning
- tests full passed=21570 failed=0 skipped=17 seconds=237.7
- after the ship sync: test_backtick_runs_stay_linear over its 1 s budget under load; F4 made both linearity tests compare t(2N) with t(N); full suite green 21570 passed
