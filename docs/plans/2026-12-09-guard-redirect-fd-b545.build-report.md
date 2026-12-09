# superlite build report

projection: fixed forecast saved at lint 2026-12-09T23:40:37

                         Projected    Actual  Delta
wall-clock (min)              11.2       4.7  -6.4 (-58%)
agent cost (USD, +rework)      0.30      0.35  +0.05 (+16%)
task-minutes                  11.2       0.8  -10.3 (-93%)
agents                           1         4  +3 (+300%)
cost split: agents $0.20, rework $0.15, coordinator n/a, total $0.35
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (11.2 min)
model mix: sonnet 1 tasks $0.35
quality: tests 22013 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     11.2     0.8  -10.3 (-93%)    $0.352  first-time miss

takeaway: ran 58% faster than projected; cost 16% over; biggest miss T1; biggest cost miss T1 (+$0.05)
