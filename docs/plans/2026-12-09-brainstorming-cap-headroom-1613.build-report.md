# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:45:20 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      12.2  n/a
agent cost (USD, +rework)      0.04      0.17  +0.14 (+379%)
task-minutes                   9.4       0.7  -8.8 (-93%)
agents                         n/a         4  n/a
cost split: agents $0.25, rework $0.00, coordinator n/a, total $0.25
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 (9.4 min)
model mix: sonnet 2 tasks $0.25
quality: tests 21366 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.4     0.7  -8.8 (-93%)     $0.174
T2    sonnet      n/a     0.5  n/a             $0.073

takeaway: partial forecast 1 of 2; cost 379% over; biggest miss T1; biggest cost miss T1 (+$0.14)
