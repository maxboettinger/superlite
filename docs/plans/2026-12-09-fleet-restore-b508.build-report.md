# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:04:27 (plan edited since); partial forecast: 4 of 11 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      38.5  n/a
agent cost (USD, +rework)      1.28      1.03  -0.25 (-19%)
task-minutes                  56.9       3.4  -53.5 (-94%)
agents                         n/a        18  n/a
cost split: agents $1.99, rework $0.34, coordinator n/a, total $2.33
concurrency: peak 5 at once (projected 4); critical path actual T2; projected T2 (14.3 min)
model mix: sonnet 11 tasks $2.33
quality: tests 20281 passed, 0 failed; first-time pass 8/11 (72%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     14.3     0.6  -13.7 (-96%)    $0.150
T6    sonnet     14.1     0.6  -13.5 (-96%)    $0.150
T4    sonnet     14.2     0.9  -13.3 (-94%)    $0.332  first-time miss
T2    sonnet     14.3     1.3  -13.0 (-91%)    $0.401  first-time miss
T10   sonnet      n/a     0.8  n/a             $0.125
(+6 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 4 of 11; cost 19% under; biggest miss T1; biggest cost miss T1 (-$0.20)
