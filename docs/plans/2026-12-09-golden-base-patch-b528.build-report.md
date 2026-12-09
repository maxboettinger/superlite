# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:49:25 (plan edited since); partial forecast: 3 of 6 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a       7.8  n/a
agent cost (USD, +rework)      1.06      0.57  -0.49 (-46%)
task-minutes                  29.2       2.3  -26.9 (-92%)
agents                         n/a        10  n/a
cost split: agents $0.91, rework $0.00, coordinator n/a, total $0.91
concurrency: peak 2 at once (projected 3); critical path actual T1 T4 T6; projected T2 (9.8 min)
model mix: sonnet 6 tasks $0.91
quality: tests 21397 passed, 0 failed (last full run; newer fast run: 32 passed, 0 failed); first-time pass 6/6 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet      9.7     0.6  -9.0 (-94%)     $0.189
T2    sonnet      9.8     0.9  -8.9 (-91%)     $0.188
T1    sonnet      9.8     0.8  -8.9 (-92%)     $0.189
T4    sonnet      n/a     0.6  n/a             $0.092
T5    sonnet      n/a     0.9  n/a             $0.134
(+1 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 3 of 6; cost 46% under; biggest miss T3; biggest cost miss T2 (-$0.18)
