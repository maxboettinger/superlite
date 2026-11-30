- start 067c66d8d10946644ed96c264d98459002f14f01
Ruling: fleet placement local for this run's build, as B348 and B325, since remote write workers' work can still be lost (#1177 itself) - cost if wrong: the build uses only local room
- unblocked: dispatched T1 T2 T3 at 10:56:21; waiting on fixes: none
- tests fast passed=1 failed=0 skipped=0 seconds=0.0
- tests fast passed=2 failed=11 skipped=0 seconds=1.6
- tests fast passed=1 failed=8 skipped=0 seconds=3.3
- tests fast passed=50 failed=0 skipped=0 seconds=2.6
- tests fast passed=67 failed=0 skipped=0 seconds=17.7
- commit T1 123b753eab a brief naming git-ignored files keeps its worker local
- commit T2 f5feeb5cab remote sends re-sync test-cmd.json and stable.json
- commit T3 3ed6bcb1fd fleet docs name the #1177 rules
- tests fast passed=9 failed=1 skipped=0 seconds=3.5
- tests fast passed=249 failed=0 skipped=0 seconds=48.9
- commit T2 2cb2a658b4 remote sends re-sync test-cmd.json and stable.json
Ruling: package review's not-run live remote spawn/send is ruled out - it starts a real worker and pushes to another host while this run keeps placement local; the fake remote_tree tests and the reviewer's live staged() check cover the path - cost if wrong: a host-side difference shows only in a later remote run
- tests full passed=14581 failed=0 skipped=12 seconds=440.6
