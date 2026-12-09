# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:45:57 (plan edited since); partial forecast: 4 of 5 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      13.1  n/a
agent cost (USD, +rework)      0.77      0.77  -0.00 (-1%)
task-minutes                  69.7       7.4  -62.2 (-89%)
agents                         n/a        11  n/a
cost split: agents $1.08, rework $0.00, coordinator n/a, total $1.08
concurrency: peak 1 at once (projected 1); critical path actual T1 T2 T3 T4 T5; projected T1 > T2 > T3 > T4 (69.7 min)
model mix: sonnet 5 tasks $1.08
quality: tests 19979 passed, 0 failed; first-time pass 5/5 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     17.8     0.8  -17.0 (-95%)    $0.178
T4    sonnet     16.8     0.2  -16.6 (-98%)    $0.086
T1    sonnet     16.9     0.7  -16.2 (-96%)    $0.156
T3    sonnet     18.1     5.7  -12.4 (-69%)    $0.346
T5    sonnet      n/a     2.5  n/a             $0.314

takeaway: partial forecast 4 of 5; cost 1% under; biggest miss T2; biggest cost miss T2 (-$0.13)
