- start 8af4655dd211f3f09a6c4e57de5ab4eae3f6f561
- unblocked: dispatched T1 at 00:09:01; waiting on fixes: none
- commit T1 5352e6fd4f command needs record
- tests fast passed=9 failed=1 skipped=0 seconds=1.5
- tests fast passed=57 failed=0 skipped=0 seconds=9.9
Ruling: the refusal and the docs sentence name test-cmd.json's "test" (full runs) and "test_file" (--fast runs) as the wrapper's place, not "test" alone, since a --fast run runs test_file when set (package reviewer's fix, lead's ruling) - cost if wrong: one wording change
Ruling: probe_run not run for T1 (no probe adapter; the probe entry's cases are named tests in test_run_tests_command_1266.py) (lead's ruling)
- commit T1 563c2a7b35 command needs record
- tests full passed=15783 failed=0 skipped=12 seconds=373.6
