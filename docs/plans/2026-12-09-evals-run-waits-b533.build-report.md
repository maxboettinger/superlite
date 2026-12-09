# superlite build report

projection: fixed forecast saved at lint 2026-12-09T19:04:52

                         Projected    Actual  Delta
wall-clock (min)              11.4      89.7  +78.3 (+685%)
agent cost (USD, +rework)      0.44      1.12  +0.69 (+156%)
task-minutes                  11.4       1.1  -10.3 (-90%)
agents                           1         8  +7 (+700%)
cost split: agents $0.20, rework $0.92, coordinator n/a, total $1.12
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (11.4 min)
model mix: sonnet 1 tasks $1.12
quality: tests 21516 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     11.4     1.1  -10.3 (-90%)    $1.124  first-time miss

takeaway: ran 685% slower than projected; cost 156% over; biggest miss T1; biggest cost miss T1 (+$0.69)
