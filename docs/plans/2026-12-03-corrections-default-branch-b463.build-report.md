# superlite build report

projection: fixed forecast saved at lint 2026-12-03T04:49:46

                         Projected    Actual  Delta
wall-clock (min)               6.7       1.0  -5.8 (-86%)
agent cost (USD, +rework)      0.41      0.19  -0.23 (-54%)
task-minutes                   6.7       1.0  -5.8 (-86%)
agents                           1         3  +2 (+200%)
cost split: agents $0.19, rework $0.00, coordinator n/a, total $0.19
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.7 min)
model mix: sonnet 1 tasks $0.19
quality: tests 18242 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.7     1.0  -5.8 (-86%)     $0.189

takeaway: ran 86% faster than projected; cost 54% under; biggest miss T1; biggest cost miss T1 (-$0.23)
