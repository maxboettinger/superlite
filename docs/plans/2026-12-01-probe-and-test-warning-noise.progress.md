- start c808ba607af2716f56f921b01aebb00885baab71
- unblocked: dispatched T1 T2 at 02:16:31; waiting on fixes: none
Ruling: .superlite/test-cmd.json gains "pythonpath": [scripts, probes] so commit_task import-checks probe_run.py (lint PYTHONPATH warning) - config wins over Produces derivation, so both dirs are listed - cost if wrong: one FAILED commit_task
- tests fast passed=1 failed=6 skipped=0 seconds=1.0
- tests fast passed=8 failed=4 skipped=0 seconds=5.4
- tests fast passed=7 failed=0 skipped=0 seconds=0.6
- tests fast passed=19 failed=0 skipped=0 seconds=1.9
- tests fast passed=2745 failed=1 skipped=4 seconds=313.8
- tests fast passed=2740 failed=1 skipped=5 seconds=368.8
Ruling: T1 docs/tools.md #1281 note moves out of the sentence test_docs_614_tools.py pins verbatim into its own sentence after "(#614)." - the plan placed it inside a pinned sentence (plan defect) - cost if wrong: one doc sentence placement
- commit T2 ba417dad16 no warning for maxapp test
- tests fast passed=14 failed=0 skipped=0 seconds=4.8
- commit T1 4c66098906 probe_run no adapter exit 0
- tests fast passed=1646 failed=0 skipped=4 seconds=183.5
- commit T1 5ad594d43a probe_run no adapter exit 0
- tests fast passed=4 failed=0 skipped=0 seconds=23.9
- tests full passed=15978 failed=0 skipped=12 seconds=339.2
