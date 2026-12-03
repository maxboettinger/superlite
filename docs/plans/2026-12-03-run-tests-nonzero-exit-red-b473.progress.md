- start 42677b7c26ab05151ab30f5c7f5e0a91540e84ed
- unblocked: dispatched T1 at 08:08:50; waiting on fixes: none
- Ruling: T1 also commits tests/scripts/test_run_tests_collection.py - T1 updates test_plain_interrupt_stays_no_result: a built-in exit 2 or 3 whose JUnit counted tests is red with its cause (#1491)
Ruling: [scope] a built-in pytest exit 2 or 3 whose JUnit report counted a test is red (exit 1) with its cause, not the no-result stop: reverses the pinned plain-interrupt no-result case (pytest.exit after a passed test) in tests/scripts/test_run_tests_collection.py, which T1 updates - the issue asks RED in fast and full mode for both runners - cost if wrong: a real Ctrl-C after passed tests reads as red tests, not a stop (lead's ruling)
- commit T1 45c0f60be1 nonzero exit is red
- tests fast passed=841 failed=0 skipped=0 seconds=201.1
- tests fast passed=842 failed=0 skipped=0 seconds=206.3
- commit T1 afa62070d8 nonzero exit is red
Ruling: an interrupted or internal-error run (EXIT_CAUSE set) closes no failure and verifies nothing, also after a counted failure; supersedes the plan's ruling that its counted passes still feed resolve_passed - a cut-off run never reached the rest of the suite - cost if wrong: a stale failure stays open one more run (package reviewer's fix, lead's ruling)
Ruling: adjacent fix: Gate.run creates the summary's folder before an admitted full run writes its .lockwait note, so a project with no .superlite/ no longer crashes there (package reviewer, lead's ruling)
- tests full passed=18640 failed=0 skipped=12 seconds=386.7
- final review round 1: CHANGES_REQUESTED (F-T1-1, F-T1-2 fixed; F-T1-3 parser-made failure counts mark EXIT_CAUSE)
Ruling: a red exit whose one failure a parser made up (parse_output, _parse_xcode, xcsift: no failed test read) marks EXIT_CAUSE like the JUnit branch, so it verifies and closes nothing in every branch - parity across runners - cost if wrong: a non-pytest red run without a failed test leaves stale failures open one more run (lead's ruling, F-T1-3)
- tests full passed=18642 failed=0 skipped=12 seconds=392.0
- final review round 2: CHANGES_REQUESTED (F-T1-4 parse_output made-up count test added)
- tests full passed=18643 failed=0 skipped=12 seconds=387.8
- commit T1 b3b8f08da6 nonzero exit is red
- commit T1 b85e0ffc05 nonzero exit is red
- Ruling: T1 also commits skills/subagent-driven-development/scripts/testcmd.py - F-T1-3 flags parse_output's made-up failure count in testcmd.py (in the batch's file list)
- final review round 3: APPROVED
