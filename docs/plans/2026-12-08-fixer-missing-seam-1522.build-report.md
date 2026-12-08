# superlite build report

projection: fixed forecast saved at lint 2026-12-08T17:36:06 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      66.3  n/a
agent cost (USD, +rework)      0.08      0.39  +0.31 (+386%)
task-minutes                   7.5       1.6  -5.8 (-78%)
agents                         n/a         8  n/a
cost split: agents $0.94, rework $0.12, coordinator n/a, total $1.06
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 (4.1 min)
model mix: haiku 1 tasks $0.02, sonnet 2 tasks $1.05
quality: tests 19328 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      4.1     1.0  -3.1 (-76%)     $0.371  first-time miss
T1    haiku       3.4     0.6  -2.8 (-81%)     $0.015
T3    sonnet      n/a     2.7  n/a             $0.676  first-time miss

takeaway: partial forecast 2 of 3; cost 386% over; biggest miss T2; biggest cost miss T2 (+$0.33)
