# superlite build report

projection: fixed forecast saved at lint 2026-12-02T22:08:34 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              10.0      35.0  +25.0 (+250%)
agent cost (USD, +rework)      0.32      1.83  +1.51 (+472%)
task-minutes                  68.2      34.0  -34.2 (-50%)
agents                           7        18  +11 (+157%)
cost split: agents $1.59, rework $0.24, coordinator n/a, total $1.83
concurrency: peak 6 at once (projected 7); critical path actual T2; projected T6 (10.0 min)
model mix: haiku 2 tasks $0.02, sonnet 5 tasks $1.81
quality: tests 17976 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 2/7 (28%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T7    haiku       9.7     1.0  -8.8 (-90%)     $0.010  first-time miss
T1    sonnet      9.9    18.7  +8.8 (+88%)     $0.699  first-time miss
T2    sonnet      9.9     1.4  -8.5 (-86%)     $0.307  first-time miss
T5    haiku       9.1     1.0  -8.1 (-90%)     $0.010  first-time miss
T3    sonnet      9.8     1.8  -8.0 (-82%)     $0.156  first-time miss
(+2 smaller misses; `sl report --json` lists all)

takeaway: ran 250% slower than projected; cost 472% over; biggest miss T7; biggest cost miss T1 (+$0.63)
