# superlite build report

projection: fixed forecast saved at lint 2026-12-09T11:54:21 (plan edited since); partial forecast: 3 of 6 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      51.1  n/a
agent cost (USD, +rework)      0.82      0.85  +0.03 (+4%)
task-minutes                  47.7       2.2  -45.5 (-95%)
agents                         n/a        11  n/a
cost split: agents $1.02, rework $0.35, coordinator n/a, total $1.37
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T3 (31.9 min)
model mix: sonnet 6 tasks $1.37
quality: tests 20233 passed, 0 failed; first-time pass 5/6 (83%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     16.6     1.0  -15.6 (-94%)    $0.561  first-time miss
T3    sonnet     15.3     0.2  -15.1 (-99%)    $0.062
T2    sonnet     15.9     1.0  -14.9 (-94%)    $0.230
T4    sonnet      n/a     2.2  n/a             $0.239
T5    sonnet      n/a     2.2  n/a             $0.239
(+1 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 3 of 6; cost 4% over; biggest miss T1; biggest cost miss T2 (-$0.16)
