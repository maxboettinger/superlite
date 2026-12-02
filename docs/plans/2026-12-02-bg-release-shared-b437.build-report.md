# superlite build report

projection: fixed forecast saved at lint 2026-12-02T18:36:16

                         Projected    Actual  Delta
wall-clock (min)               5.6       0.6  -5.0 (-90%)
agent cost (USD, +rework)      0.09      0.18  +0.09 (+97%)
task-minutes                   5.6       0.6  -5.0 (-90%)
agents                           1         3  +2 (+200%)
cost split: agents $0.18, rework $0.00, coordinator n/a, total $0.18
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (5.6 min)
model mix: sonnet 1 tasks $0.18
quality: tests 17538 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.6     0.6  -5.0 (-90%)     $0.179

takeaway: ran 90% faster than projected; cost 97% over; biggest miss T1
