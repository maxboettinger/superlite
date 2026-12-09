# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:02:09 (plan edited since); partial forecast: 5 of 6 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      52.3  n/a
agent cost (USD, +rework)      2.18      2.71  +0.53 (+24%)
task-minutes                  80.5      15.4  -65.1 (-81%)
agents                         n/a        13  n/a
cost split: agents $1.89, rework $1.02, coordinator n/a, total $2.91
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T2 > T4 > T5 (48.4 min)
model mix: sonnet 6 tasks $2.91
quality: tests 20509 passed, 0 failed; first-time pass 2/6 (33%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T5    sonnet     15.4     0.7  -14.7 (-96%)    $0.245  first-time miss
T4    sonnet     16.0     2.3  -13.7 (-85%)    $0.341  first-time miss
T3    sonnet     16.0     2.5  -13.4 (-84%)    $0.622  first-time miss
T2    sonnet     16.9     3.7  -13.2 (-78%)    $1.134  first-time miss
T1    sonnet     16.1     6.1  -10.0 (-62%)    $0.364
(+1 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 5 of 6; cost 24% over; biggest miss T5; biggest cost miss T2 (+$0.54)
