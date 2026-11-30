- start 247e9d030cbb0ca0badb9a5f61281ee023709680
- unblocked: dispatched T1 at 17:40:25; waiting on fixes: none
- tests fast passed=64 failed=7 skipped=0 seconds=8.4
- tests fast passed=377 failed=0 skipped=0 seconds=15.5
- tests fast passed=70 failed=1 skipped=0 seconds=10.5
- tests fast passed=377 failed=0 skipped=0 seconds=14.8
- commit T1 ee8e2def6c part 3 runs the consumer's cmd=
- tests fast passed=71 failed=3 skipped=0 seconds=7.3
- tests fast passed=380 failed=0 skipped=0 seconds=11.5
- tests fast passed=1061 failed=0 skipped=0 seconds=261.4
Ruling: package review of T1 fixed three defects with red-first tests ({junit} in cmd= now a temp path as in run_tests; an exact owned path beats another owned file's suffix; a ../ location never leaves the root); accepted - each stays inside pt_review.py and part 3 - cost if wrong: one more cmd= form to revisit.
Ruling: review-T1 `Not run: probe_run` ruled out: the plan's Probe entry is none (library function covered by named tests) - cost if wrong: none, the named tests run the real subprocess path.
Ruling: test_part3_cmd_failure_names_owned_test_file passed on the old code (bare pytest from root named the same owned line); its red was shown by breaking _part3_location (70 passed, 1 failed); the cmd=-only tests ran red first (64 passed, 7 failed) - cost if wrong: none.
- commit T1 ebdc8f2886 part 3 runs the consumer's cmd=
- tests full passed=15250 failed=0 skipped=12 seconds=537.0
Ruling: [scope] part 3 stays Python-only (B13): a consumer with cmd= but no owned Python test file is still skipped - SUPERLITE_REAL swaps exist only for pytest consumers - cost if wrong: a non-Python consumer's cmd= gets no seam rerun, as before.
