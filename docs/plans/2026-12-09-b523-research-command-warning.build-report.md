# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:47:26 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      78.1  n/a
agent cost (USD, +rework)      0.50      1.16  +0.66 (+130%)
task-minutes                  10.7       3.4  -7.2 (-68%)
agents                         n/a        11  n/a
cost split: agents $0.96, rework $0.75, coordinator n/a, total $1.71
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 (10.7 min)
model mix: sonnet 2 tasks $1.71
quality: tests 21570 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     10.7     3.4  -7.2 (-68%)     $1.159  first-time miss
T2    sonnet      n/a     3.3  n/a             $0.547

takeaway: partial forecast 1 of 2; cost 130% over; biggest miss T1; biggest cost miss T1 (+$0.66)
