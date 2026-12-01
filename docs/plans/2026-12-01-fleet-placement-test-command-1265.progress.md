- start 82f17892b671588f98416bf0e6b8ae52b8634964
Ruling: fleet placement local for this run's build - this project's test-cmd.json is the #1265 case (lock false, maxapp wrapper), which a remote write worker may not start - cost if wrong: one worker uses only local room
- unblocked: dispatched T1 at 00:51:23; waiting on fixes: none
- tests fast passed=4 failed=28 skipped=0 seconds=2.0
- tests fast passed=32 failed=0 skipped=0 seconds=1.3
- tests fast passed=28 failed=4 skipped=0 seconds=1.0
- tests fast passed=124 failed=0 skipped=0 seconds=7.0
- commit T1 d5b4b99d08 test command placement
- tests fast passed=442 failed=0 skipped=0 seconds=59.4
- tests full passed=15825 failed=0 skipped=12 seconds=342.2
