# superlite build report

projection: fixed forecast saved at lint 2026-12-09T17:30:35 (plan edited since); partial forecast: 3 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      32.8  n/a
agent cost (USD, +rework)      1.01      2.20  +1.19 (+118%)
task-minutes                  42.6      11.4  -31.2 (-73%)
agents                         n/a        19  n/a
cost split: agents $0.76, rework $1.53, coordinator n/a, total $2.29
concurrency: peak 4 at once (projected 3); critical path actual T4; projected T2 (14.4 min)
model mix: sonnet 4 tasks $2.29
quality: tests 21439 passed, 0 failed; first-time pass 1/4 (25%); rework dispatches 6; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     14.2     3.2  -10.9 (-77%)    $0.262  first-time miss
T4    sonnet     14.0     3.2  -10.8 (-77%)    $0.506  first-time miss
T2    sonnet     14.4     4.9  -9.5 (-66%)     $1.427  first-time miss
T3    sonnet      n/a     0.5  n/a             $0.090

takeaway: partial forecast 3 of 4; cost 118% over; biggest miss T1; biggest cost miss T2 (+$0.98)
