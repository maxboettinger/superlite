- start ac5d8597c5059b8f352e4317e3c0a169f9625dbb
- unblocked: dispatched T1 at 19:36:58; waiting on fixes: none
- commit T1 b8d3d3acdd owner session in feedback entries
- tests fast passed=23 failed=0 skipped=0 seconds=1.6
- tests full passed=17687 failed=1 skipped=12 seconds=555.0
- tests fast passed=20 failed=0 skipped=0 seconds=37.7
Ruling: test_probe_run.py::test_shared_server_restarts_only_on_crash failed once in the full run (17687 passed, 1 failed) and passed alone (20 passed, 0 failed); ruled load-flaky, not this batch's code (B443 holds probe_run and its tests) - cost if wrong: a real probe_run regression ships, but no batch file touches probe_run
Ruling: FR1's only finding (tier 3) is the full run's one red test (test_probe_run.py::test_shared_server_restarts_only_on_crash), no code defect; no fixer: the stamped full run after finish is the rerun it asks for, and the ship sync reruns on main - cost if wrong: a second red stamped run, then a follow-up for B443
