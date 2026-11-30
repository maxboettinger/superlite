# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:42:48 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              16.6      30.9  +14.3 (+86%)
agent cost (USD, +rework)      0.31      1.26  +0.95 (+303%)
task-minutes                  16.6       9.4  -7.2 (-44%)
agents                           2         7  +5 (+250%)
cost split: agents $0.97, rework $0.29, coordinator n/a, total $1.26
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (16.6 min)
model mix: sonnet 2 tasks $1.26
quality: tests 14599 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      8.5     3.0  -5.5 (-65%)     $0.472
T1    sonnet      8.2     6.4  -1.7 (-21%)     $0.789  first-time miss

takeaway: ran 86% slower than projected; cost 303% over; biggest miss T2
