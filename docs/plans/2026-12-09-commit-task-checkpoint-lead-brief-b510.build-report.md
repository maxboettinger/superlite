# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:08:09 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      36.4  n/a
agent cost (USD, +rework)      0.47      0.64  +0.18 (+37%)
task-minutes                  31.9       4.4  -27.5 (-86%)
agents                         n/a        10  n/a
cost split: agents $0.80, rework $0.48, coordinator n/a, total $1.28
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (16.5 min)
model mix: haiku 2 tasks $0.02, sonnet 2 tasks $1.26
quality: tests 20222 passed, 0 failed (last full run; newer fast run: 8 passed, 0 failed); first-time pass 2/4 (50%); rework dispatches 2; open incidents 4

task  model      pred  actual  delta             cost
T2    haiku      15.4     0.7  -14.7 (-95%)    $0.014
T1    sonnet     16.5     3.7  -12.8 (-78%)    $0.630  first-time miss
T3    sonnet      n/a     5.0  n/a             $0.631  first-time miss
T4    haiku       n/a     0.3  n/a             $0.006

takeaway: partial forecast 2 of 4; cost 37% over; biggest miss T2; biggest cost miss T1 (+$0.19)
