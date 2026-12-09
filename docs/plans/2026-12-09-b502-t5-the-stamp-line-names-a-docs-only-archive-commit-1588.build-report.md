# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:12:01 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a       5.9  n/a
agent cost (USD, +rework)      0.25      0.18  -0.07 (-26%)
task-minutes                   5.0       1.2  -3.8 (-76%)
agents                         n/a         5  n/a
cost split: agents $0.41, rework $0.00, coordinator n/a, total $0.41
concurrency: peak 1 at once (projected 1); critical path actual T5 T6; projected T5 (5.0 min)
model mix: sonnet 2 tasks $0.41
quality: tests 21437 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T5    sonnet      5.0     1.2  -3.8 (-76%)     $0.185
T6    sonnet      n/a     1.5  n/a             $0.220

takeaway: partial forecast 1 of 2; cost 26% under; biggest miss T5; biggest cost miss T5 (-$0.07)
