# superlite build report

projection: fixed forecast saved at lint 2026-12-09T21:17:29 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      40.4  n/a
agent cost (USD, +rework)      0.02      0.14  +0.11 (+475%)
task-minutes                   3.4       0.6  -2.8 (-84%)
agents                         n/a         8  n/a
cost split: agents $0.38, rework $0.17, coordinator n/a, total $0.56
concurrency: peak 1 at once (projected 1); critical path actual T2; projected T1 (3.4 min)
model mix: sonnet 2 tasks $0.56
quality: tests 21988 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.4     0.6  -2.8 (-84%)     $0.138  first-time miss
T2    sonnet      n/a     1.2  n/a             $0.420  first-time miss

takeaway: partial forecast 1 of 2; cost 475% over; biggest miss T1; biggest cost miss T1 (+$0.11)
