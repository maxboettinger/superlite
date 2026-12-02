- unblocked: T1 inline (lead) at 02:18:05; waiting on fixes: none
- tests fast passed=2 failed=1 skipped=0 seconds=3.2
- tests fast passed=112 failed=0 skipped=0 seconds=12.3
- commit T1 2b96ac360c Fleet clause and pin
- tests fast passed=4 failed=0 skipped=0 seconds=26.5
- tests full passed=16749 failed=1 skipped=12 seconds=335.2
- tests fast passed=11 failed=0 skipped=0 seconds=1.3
- commit T1 f3eebd447a Fleet clause and pin
- tests full passed=16750 failed=0 skipped=12 seconds=349.4
Ruling: [scope] #1347's clause reads "every role is a fleet worker; inline starts no implementer" instead of the issue's "every superlite role runs as a fleet worker": the longer form needs 15 more characters of trims in pinned or eval-measured lines; "inline starts no worker" also changed, since an inline build's final reviewer is a fleet worker (lead's ruling).
