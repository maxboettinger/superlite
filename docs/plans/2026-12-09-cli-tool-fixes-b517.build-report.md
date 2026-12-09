# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:54:38 (plan edited since); partial forecast: 4 of 8 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      27.2  n/a
agent cost (USD, +rework)      1.08      0.98  -0.10 (-10%)
task-minutes                  50.6       4.1  -46.5 (-92%)
agents                         n/a        15  n/a
cost split: agents $0.99, rework $0.33, coordinator n/a, total $1.32
concurrency: peak 5 at once (projected 3); critical path actual T3; projected T2 > T4 (25.1 min)
model mix: sonnet 8 tasks $1.32
quality: tests 20560 passed, 0 failed; first-time pass 5/8 (62%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet     12.8     0.8  -11.9 (-94%)    $0.287  first-time miss
T4    sonnet     12.3     0.4  -11.9 (-97%)    $0.074
T2    sonnet     12.8     0.9  -11.9 (-93%)    $0.287  first-time miss
T1    sonnet     12.8     1.9  -10.8 (-85%)    $0.333  first-time miss
T5    sonnet      n/a     0.6  n/a             $0.073
(+3 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 4 of 8; cost 10% under; biggest miss T3; biggest cost miss T2 (-$0.08)
