# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:02:50

                         Projected    Actual  Delta
wall-clock (min)               9.2       5.7  -3.5 (-38%)
agent cost (USD, +rework)      0.06      0.37  +0.30 (+482%)
task-minutes                   9.2       0.8  -8.4 (-91%)
agents                           1         4  +3 (+300%)
cost split: agents $0.11, rework $0.25, coordinator n/a, total $0.37
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (9.2 min)
model mix: sonnet 1 tasks $0.37
quality: tests 16495 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.2     0.8  -8.4 (-91%)     $0.365  first-time miss

takeaway: ran 38% faster than projected; cost 482% over; biggest miss T1
