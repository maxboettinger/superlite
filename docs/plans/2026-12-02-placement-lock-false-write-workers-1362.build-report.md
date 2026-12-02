# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:02:05

                         Projected    Actual  Delta
wall-clock (min)               5.7       0.9  -4.8 (-84%)
agent cost (USD, +rework)      0.21      0.41  +0.20 (+94%)
task-minutes                  10.7       1.6  -9.2 (-85%)
agents                           2         6  +4 (+200%)
cost split: agents $0.41, rework $0.00, coordinator n/a, total $0.41
concurrency: peak 2 at once (projected 2); critical path actual T1 T2; projected T1 (5.7 min)
model mix: sonnet 2 tasks $0.41
quality: tests 16847 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.7     0.9  -4.8 (-84%)     $0.197
T2    sonnet      5.0     0.7  -4.4 (-87%)     $0.212

takeaway: ran 84% faster than projected; cost 94% over; biggest miss T1
