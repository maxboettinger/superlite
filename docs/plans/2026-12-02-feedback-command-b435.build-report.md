# superlite build report

projection: fixed forecast saved at lint 2026-12-02T17:43:46

                         Projected    Actual  Delta
wall-clock (min)              10.3       2.6  -7.8 (-75%)
agent cost (USD, +rework)      0.12      0.26  +0.14 (+119%)
task-minutes                  10.3       2.6  -7.8 (-75%)
agents                           1         3  +2 (+200%)
cost split: agents $0.26, rework $0.00, coordinator n/a, total $0.26
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (10.3 min)
model mix: sonnet 1 tasks $0.26
quality: tests 17377 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     10.3     2.6  -7.8 (-75%)     $0.265

takeaway: ran 75% faster than projected; cost 119% over; biggest miss T1
