# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:12:09

                         Projected    Actual  Delta
wall-clock (min)               8.7       1.4  -7.3 (-84%)
agent cost (USD, +rework)      0.11      0.19  +0.07 (+61%)
task-minutes                   8.7       1.4  -7.3 (-84%)
agents                           1         3  +2 (+200%)
cost split: agents $0.19, rework $0.00, coordinator n/a, total $0.19
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (8.7 min)
model mix: sonnet 1 tasks $0.19
quality: tests 16840 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.7     1.4  -7.3 (-84%)     $0.185

takeaway: ran 84% faster than projected; cost 61% over; biggest miss T1
