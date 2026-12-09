# superlite build report

projection: fixed forecast saved at lint 2026-12-09T18:26:08 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      32.3  n/a
agent cost (USD, +rework)      0.57      0.96  +0.39 (+68%)
task-minutes                  29.0       3.1  -25.9 (-89%)
agents                         n/a        11  n/a
cost split: agents $0.74, rework $0.43, coordinator n/a, total $1.17
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (29.0 min)
model mix: sonnet 3 tasks $1.17
quality: tests 21682 passed, 5 failed; first-time pass 2/3 (66%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     13.8     0.5  -13.3 (-97%)    $0.101
T1    sonnet     15.2     2.7  -12.6 (-83%)    $0.854  first-time miss
T3    sonnet      n/a     1.0  n/a             $0.214

takeaway: partial forecast 2 of 3; cost 68% over; biggest miss T2; biggest cost miss T1 (+$0.30)
