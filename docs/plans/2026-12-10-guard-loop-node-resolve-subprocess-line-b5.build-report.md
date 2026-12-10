# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:33:23 (plan edited since); partial forecast: 1 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a     135.7  n/a
agent cost (USD, +rework)      0.10      1.64  +1.54 (+1478%)
task-minutes                   2.2       3.0  +0.8 (+37%)
agents                         n/a        17  n/a
cost split: agents $2.83, rework $3.38, coordinator n/a, total $6.21
concurrency: peak 3 at once (projected 1); critical path actual T3; projected T3 (2.2 min)
model mix: opus 1 tasks $2.25, sonnet 2 tasks $3.96
quality: tests 3409 passed, 0 failed (fast run; no full run); first-time pass 0/3 (0%); rework dispatches 7; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet      2.2     3.0  +0.8 (+37%)     $1.643  first-time miss
T1    opus        n/a     6.1  n/a             $2.254  first-time miss
T2    sonnet      n/a     4.9  n/a             $2.314  first-time miss

takeaway: partial forecast 1 of 3; cost 1478% over; biggest miss T3; biggest cost miss T3 (+$1.54)
