# superlite build report

projection: fixed forecast saved at lint 2026-12-01T00:51:12

                         Projected    Actual  Delta
wall-clock (min)               4.6       1.8  -2.8 (-61%)
agent cost (USD, +rework)      0.19      0.46  +0.27 (+139%)
task-minutes                   4.6       1.8  -2.8 (-61%)
agents                           1         6  +5 (+500%)
cost split: agents $0.46, rework $0.00, coordinator n/a, total $0.46
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.6 min)
model mix: sonnet 1 tasks $0.46
quality: tests 15825 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.6     1.8  -2.8 (-61%)     $0.462

takeaway: ran 61% faster than projected; cost 139% over; biggest miss T1
