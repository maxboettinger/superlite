# superlite build report

projection: fixed forecast saved at lint 2026-12-09T11:24:26 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      11.5  n/a
agent cost (USD, +rework)      1.60      1.44  -0.16 (-10%)
task-minutes                  35.0       5.7  -29.3 (-84%)
agents                         n/a         7  n/a
cost split: agents $1.90, rework $0.00, coordinator n/a, total $1.90
concurrency: peak 1 at once (projected 1); critical path actual T1 T1b T2; projected T1 > T2 (35.0 min)
model mix: opus 2 tasks $1.57, sonnet 1 tasks $0.33
quality: tests 19997 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     17.3     1.9  -15.4 (-89%)    $0.326  first-time miss
T1    opus       17.7     3.8  -13.9 (-78%)    $1.115  first-time miss
T1b   opus        n/a     1.2  n/a             $0.458

takeaway: partial forecast 2 of 3; cost 10% under; biggest miss T2; biggest cost miss T1 (-$0.14)
