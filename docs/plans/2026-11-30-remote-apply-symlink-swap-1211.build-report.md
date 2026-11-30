# superlite build report

projection: fixed forecast saved at lint 2026-11-30T14:51:39

                         Projected    Actual  Delta
wall-clock (min)               3.3      36.4  +33.2 (+1010%)
agent cost (USD, +rework)      0.09      0.64  +0.55 (+599%)
task-minutes                   3.3       0.5  -2.7 (-83%)
agents                           1         9  +8 (+800%)
cost split: agents $0.15, rework $0.49, coordinator n/a, total $0.64
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.3 min)
model mix: sonnet 1 tasks $0.64
quality: tests 14993 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 3; open incidents 2

task  model      pred  actual  delta             cost
T1    sonnet      3.3     0.5  -2.7 (-83%)     $0.639  first-time miss

takeaway: ran 1010% slower than projected; cost 599% over; biggest miss T1
