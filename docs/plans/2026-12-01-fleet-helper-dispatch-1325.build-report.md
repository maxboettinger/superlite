# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:38:21

                         Projected    Actual  Delta
wall-clock (min)               3.1       0.6  -2.5 (-80%)
agent cost (USD, +rework)      0.00      0.18  +0.18 (+3641%)
task-minutes                   3.1       0.6  -2.5 (-80%)
agents                           1         4  +3 (+300%)
cost split: agents $0.18, rework $0.00, coordinator n/a, total $0.18
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.1 min)
model mix: sonnet 1 tasks $0.18
quality: tests 16539 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.1     0.6  -2.5 (-80%)     $0.180

takeaway: ran 80% faster than projected; cost 3641% over; biggest miss T1
