# superlite build report

projection: fixed forecast saved at lint 2026-12-03T03:47:24 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               6.3       0.4  -5.9 (-93%)
agent cost (USD, +rework)      0.23      0.17  -0.06 (-25%)
task-minutes                   6.3       0.4  -5.9 (-93%)
agents                           1         5  +4 (+400%)
cost split: agents $0.17, rework $0.00, coordinator $0.17 (9 turns, context median 33.5k, peak 36.8k; session $0.17), coordinator per task $0.17 (target $1.00), total $0.34
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.3 min)
model mix: sonnet 1 tasks $0.17, coordinator sonnet $0.17
quality: tests 18169 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.3     0.4  -5.9 (-93%)     $0.170

takeaway: ran 93% faster than projected; cost 25% under; biggest miss T1; biggest cost miss T1 (-$0.06)
