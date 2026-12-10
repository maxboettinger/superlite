# superlite build report

projection: fixed forecast saved at lint 2026-12-10T09:47:05 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      24.0  n/a
agent cost (USD, +rework)      0.02      0.26  +0.24 (+994%)
task-minutes                   4.8       1.3  -3.5 (-73%)
agents                         n/a         7  n/a
cost split: agents $0.36, rework $0.12, coordinator n/a, total $0.47
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 (4.8 min)
model mix: sonnet 2 tasks $0.47
quality: tests 22919 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.8     1.3  -3.5 (-73%)     $0.263
T2    sonnet      n/a     2.6  n/a             $0.209

takeaway: partial forecast 1 of 2; cost 994% over; biggest miss T1; biggest cost miss T1 (+$0.24)
