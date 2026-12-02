# superlite build report

projection: fixed forecast saved at lint 2026-12-02T22:01:06

                         Projected    Actual  Delta
wall-clock (min)               6.1       0.5  -5.6 (-92%)
agent cost (USD, +rework)      0.00      0.09  +0.09 (+3138%)
task-minutes                   6.1       0.5  -5.6 (-92%)
agents                           1         3  +2 (+200%)
cost split: agents $0.09, rework $0.00, coordinator n/a, total $0.09
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.1 min)
model mix: sonnet 1 tasks $0.09
quality: tests 17949 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.1     0.5  -5.6 (-92%)     $0.092

takeaway: ran 92% faster than projected; cost 3138% over; biggest miss T1
