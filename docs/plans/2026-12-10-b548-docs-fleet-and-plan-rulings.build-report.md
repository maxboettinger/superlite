# superlite build report

projection: fixed forecast saved at lint 2026-12-10T09:49:04 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      29.8  n/a
agent cost (USD, +rework)      0.07      0.27  +0.20 (+288%)
task-minutes                  12.8       2.2  -10.6 (-83%)
agents                         n/a         8  n/a
cost split: agents $0.29, rework $0.11, coordinator n/a, total $0.40
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T1 (6.4 min)
model mix: haiku 2 tasks $0.14, sonnet 2 tasks $0.26
quality: tests 22930 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.4     0.6  -5.8 (-91%)     $0.136
T2    haiku       6.4     1.6  -4.8 (-75%)     $0.130  first-time miss
T3    sonnet      n/a     0.7  n/a             $0.126
T4    haiku       n/a     0.5  n/a             $0.008

takeaway: partial forecast 2 of 4; cost 288% over; biggest miss T1; biggest cost miss T1 (+$0.10)
