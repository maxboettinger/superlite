# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:21:29 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a       8.7  n/a
agent cost (USD, +rework)      0.49      0.19  -0.30 (-61%)
task-minutes                   7.7       1.0  -6.7 (-87%)
agents                         n/a         8  n/a
cost split: agents $0.25, rework $0.00, coordinator $0.25 (13 turns, context median 29.2k, peak 36.7k; session $0.25), coordinator per task $0.13 (target $1.00), total $0.50
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 (7.7 min)
model mix: sonnet 2 tasks $0.25, coordinator sonnet $0.25
quality: tests 21090 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      7.7     1.0  -6.7 (-87%)     $0.193
T2    sonnet      n/a     0.5  n/a             $0.058

takeaway: partial forecast 1 of 2; cost 61% under; biggest miss T1; biggest cost miss T1 (-$0.30)
