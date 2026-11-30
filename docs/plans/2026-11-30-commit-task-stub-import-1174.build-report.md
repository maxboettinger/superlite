# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:08:40

                         Projected    Actual  Delta
wall-clock (min)               4.9       1.6  -3.3 (-67%)
agent cost (USD, +rework)      0.10      0.28  +0.18 (+170%)
task-minutes                   4.9       1.6  -3.3 (-67%)
agents                           1         3  +2 (+200%)
cost split: agents $0.28, rework $0.00, coordinator n/a, total $0.28
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.9 min)
model mix: sonnet 1 tasks $0.28
quality: tests 14535 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.9     1.6  -3.3 (-67%)     $0.279

takeaway: ran 67% faster than projected; cost 170% over; biggest miss T1
