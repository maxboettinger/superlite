# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:35:36

                         Projected    Actual  Delta
wall-clock (min)               6.9      22.1  +15.2 (+220%)
agent cost (USD, +rework)      0.16      0.34  +0.19 (+121%)
task-minutes                   6.9       1.2  -5.7 (-83%)
agents                           1         4  +3 (+300%)
cost split: agents $0.29, rework $0.05, coordinator n/a, total $0.34
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.9 min)
model mix: sonnet 1 tasks $0.34
quality: tests 17698 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.9     1.2  -5.7 (-83%)     $0.344  first-time miss

takeaway: ran 220% slower than projected; cost 121% over; biggest miss T1
