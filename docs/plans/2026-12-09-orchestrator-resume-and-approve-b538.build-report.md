# superlite build report

projection: fixed forecast saved at lint 2026-12-09T22:03:08 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      59.8  n/a
agent cost (USD, +rework)      1.00      3.53  +2.52 (+251%)
task-minutes                  12.5       7.7  -4.8 (-39%)
agents                         n/a        18  n/a
cost split: agents $1.36, rework $2.78, coordinator n/a, total $4.14
concurrency: peak 4 at once (projected 2); critical path actual T1; projected T1 (6.3 min)
model mix: sonnet 4 tasks $4.14
quality: tests 22045 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 6; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.3     2.4  -3.9 (-62%)     $1.180  first-time miss
T2    sonnet      6.2     5.2  -1.0 (-16%)     $2.345  first-time miss
T3    sonnet      n/a     1.6  n/a             $0.290
T4    sonnet      n/a     7.4  n/a             $0.329

takeaway: partial forecast 2 of 4; cost 251% over; biggest miss T1; biggest cost miss T2 (+$1.86)
