# superlite build report

projection: fixed forecast saved at lint 2026-12-02T21:29:36

                         Projected    Actual  Delta
wall-clock (min)               8.1       0.6  -7.5 (-93%)
agent cost (USD, +rework)      0.11      0.13  +0.02 (+17%)
task-minutes                   8.1       0.6  -7.5 (-93%)
agents                           1         3  +2 (+200%)
cost split: agents $0.13, rework $0.00, coordinator n/a, total $0.13
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (8.1 min)
model mix: sonnet 1 tasks $0.13
quality: tests 17898 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.1     0.6  -7.5 (-93%)     $0.125

takeaway: ran 93% faster than projected; cost 17% over; biggest miss T1
