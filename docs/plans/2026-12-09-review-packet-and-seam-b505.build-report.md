# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:22:44 (plan edited since); partial forecast: 1 of 7 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      67.7  n/a
agent cost (USD, +rework)      0.44      0.95  +0.51 (+117%)
task-minutes                  16.6       2.2  -14.3 (-86%)
agents                         n/a        15  n/a
cost split: agents $3.32, rework $1.45, coordinator n/a, total $4.77
concurrency: peak 3 at once (projected 1); critical path actual T1; projected T1 (16.6 min)
model mix: opus 1 tasks $1.14, sonnet 6 tasks $3.63
quality: tests 20592 passed, 0 failed (last full run; newer fast run: 25 passed, 0 failed); first-time pass 4/7 (57%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     16.6     2.2  -14.3 (-86%)    $0.945  first-time miss
T2    sonnet      n/a     2.8  n/a             $0.394
T3    opus        n/a     6.1  n/a             $1.144  first-time miss
T4    sonnet      n/a     2.2  n/a             $0.434
T5    sonnet      n/a     0.9  n/a             $0.168
(+2 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 1 of 7; cost 117% over; biggest miss T1; biggest cost miss T1 (+$0.51)
