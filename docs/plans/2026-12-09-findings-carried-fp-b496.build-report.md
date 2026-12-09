# superlite build report

projection: fixed forecast saved at lint 2026-12-09T10:31:22 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      20.0  n/a
agent cost (USD, +rework)      0.36      0.50  +0.15 (+41%)
task-minutes                  17.9       2.1  -15.8 (-88%)
agents                         n/a         5  n/a
cost split: agents $0.40, rework $0.21, coordinator n/a, total $0.61
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 (17.9 min)
model mix: sonnet 2 tasks $0.61
quality: tests 19973 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     17.9     2.1  -15.8 (-88%)    $0.502  first-time miss
T2    sonnet      n/a     0.5  n/a             $0.104  first-time miss

takeaway: partial forecast 1 of 2; cost 41% over; biggest miss T1; biggest cost miss T1 (+$0.15)
