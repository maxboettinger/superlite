# superlite build report

projection: fixed forecast saved at lint 2026-12-03T03:47:57 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               9.1       0.9  -8.1 (-90%)
agent cost (USD, +rework)      0.50      0.28  -0.22 (-44%)
task-minutes                   9.1       0.9  -8.1 (-90%)
agents                           1         4  +3 (+300%)
cost split: agents $0.28, rework $0.00, coordinator $0.28 (10 turns, context median 38.3k, peak 47.8k; session $0.28), coordinator per task $0.28 (target $1.00), total $0.56
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (9.1 min)
model mix: sonnet 1 tasks $0.28, coordinator sonnet $0.28
quality: tests 18184 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.1     0.9  -8.1 (-90%)     $0.281

takeaway: ran 90% faster than projected; cost 44% under; biggest miss T1; biggest cost miss T1 (-$0.22)
