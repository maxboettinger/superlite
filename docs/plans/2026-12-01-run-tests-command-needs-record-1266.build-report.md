# superlite build report

projection: fixed forecast saved at lint 2026-12-01T00:08:52

                         Projected    Actual  Delta
wall-clock (min)               8.4       0.8  -7.6 (-90%)
agent cost (USD, +rework)      0.10      0.19  +0.09 (+93%)
task-minutes                   8.4       0.8  -7.6 (-90%)
agents                           1         3  +2 (+200%)
cost split: agents $0.19, rework $0.00, coordinator n/a, total $0.19
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (8.4 min)
model mix: sonnet 1 tasks $0.19
quality: tests 15783 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.4     0.8  -7.6 (-90%)     $0.186

takeaway: ran 90% faster than projected; cost 93% over; biggest miss T1
