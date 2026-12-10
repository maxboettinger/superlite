# superlite build report

projection: fixed forecast saved at lint 2026-12-09T22:03:25 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      30.2  n/a
agent cost (USD, +rework)      1.01      1.18  +0.17 (+17%)
task-minutes                  14.0       2.9  -11.1 (-79%)
agents                         n/a         9  n/a
cost split: agents $0.83, rework $0.66, coordinator n/a, total $1.49
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (14.0 min)
model mix: sonnet 3 tasks $1.49
quality: tests 22020 passed, 2 failed (last full run; newer fast run: 5 passed, 0 failed); first-time pass 1/3 (33%); rework dispatches 2; open incidents 2

task  model      pred  actual  delta             cost
T2    sonnet      6.8     0.7  -6.0 (-89%)     $0.300  first-time miss
T1    sonnet      7.2     2.2  -5.0 (-70%)     $0.880  first-time miss
T3    sonnet      n/a     3.1  n/a             $0.306

takeaway: partial forecast 2 of 3; cost 17% over; biggest miss T2; biggest cost miss T1 (+$0.28)
