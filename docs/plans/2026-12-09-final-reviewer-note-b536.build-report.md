# superlite build report

projection: fixed forecast saved at lint 2026-12-09T22:47:31 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      23.5  n/a
agent cost (USD, +rework)      0.35      0.43  +0.07 (+20%)
task-minutes                   9.7       1.5  -8.3 (-85%)
agents                         n/a         8  n/a
cost split: agents $0.64, rework $0.30, coordinator n/a, total $0.94
concurrency: peak 2 at once (projected 1); critical path actual T1 T2; projected T1 (9.7 min)
model mix: sonnet 2 tasks $0.94
quality: tests 22008 passed, 2 failed; first-time pass 0/2 (0%); rework dispatches 3; open incidents 3

task  model      pred  actual  delta             cost
T1    sonnet      9.7     1.5  -8.3 (-85%)     $0.426  first-time miss
T2    sonnet      n/a     1.4  n/a             $0.514  first-time miss

takeaway: partial forecast 1 of 2; cost 20% over; biggest miss T1; biggest cost miss T1 (+$0.07)
