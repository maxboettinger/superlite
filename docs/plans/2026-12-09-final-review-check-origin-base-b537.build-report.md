# superlite build report

projection: fixed forecast saved at lint 2026-12-09T23:35:15 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      21.4  n/a
agent cost (USD, +rework)      0.48      0.44  -0.04 (-8%)
task-minutes                  13.0       0.7  -12.3 (-94%)
agents                         n/a         8  n/a
cost split: agents $0.33, rework $0.29, coordinator n/a, total $0.62
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 (13.0 min)
model mix: sonnet 2 tasks $0.62
quality: tests 22098 passed, 1 failed; first-time pass 1/2 (50%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet     13.0     0.7  -12.3 (-94%)    $0.440  first-time miss
T2    sonnet      n/a     1.0  n/a             $0.180

takeaway: partial forecast 1 of 2; cost 8% under; biggest miss T1; biggest cost miss T1 (-$0.04)
