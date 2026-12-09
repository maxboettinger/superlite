# superlite build report

projection: fixed forecast saved at lint 2026-12-09T12:28:42 (plan edited since); partial forecast: 5 of 9 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      31.4  n/a
agent cost (USD, +rework)      1.56      1.27  -0.29 (-19%)
task-minutes                  94.2       6.6  -87.6 (-93%)
agents                         n/a        10  n/a
cost split: agents $1.58, rework $0.16, coordinator n/a, total $1.74
concurrency: peak 3 at once (projected 1); critical path actual T1; projected T1 > T2 > T3 > T4 > T5 (94.2 min)
model mix: haiku 1 tasks $0.01, sonnet 8 tasks $1.72
quality: tests 20189 passed, 0 failed; first-time pass 8/9 (88%); rework dispatches 1; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet     19.5     1.3  -18.1 (-93%)    $0.201
T3    sonnet     18.7     0.8  -17.8 (-96%)    $0.184
T5    sonnet     18.6     0.9  -17.7 (-95%)    $0.226
T4    sonnet     18.7     1.1  -17.6 (-94%)    $0.197
T1    sonnet     18.8     2.4  -16.3 (-87%)    $0.462  first-time miss
(+4 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 5 of 9; cost 19% under; biggest miss T2; biggest cost miss T2 (-$0.17)
