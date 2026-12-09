# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:20:05 (plan edited since); partial forecast: 3 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      31.0  n/a
agent cost (USD, +rework)      1.48      1.72  +0.25 (+17%)
task-minutes                  41.4      11.1  -30.3 (-73%)
agents                         n/a        11  n/a
cost split: agents $1.83, rework $0.25, coordinator n/a, total $2.08
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T2 > T3 (27.8 min)
model mix: sonnet 4 tasks $2.08
quality: tests 20255 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     14.3     3.4  -10.9 (-76%)    $0.703  first-time miss
T3    sonnet     13.5     2.7  -10.9 (-80%)    $0.474
T1    sonnet     13.6     5.0  -8.6 (-63%)     $0.548  first-time miss
T4    sonnet      n/a     2.1  n/a             $0.355

takeaway: partial forecast 3 of 4; cost 17% over; biggest miss T2; biggest cost miss T2 (+$0.22)
