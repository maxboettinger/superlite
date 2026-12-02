# superlite build report

projection: fixed forecast saved at lint 2026-12-02T22:38:07 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               6.3       1.4  -4.8 (-77%)
agent cost (USD, +rework)      0.57      0.45  -0.12 (-21%)
task-minutes                   6.3       1.4  -4.8 (-77%)
agents                           1         4  +3 (+300%)
cost split: agents $0.45, rework $0.00, coordinator n/a, total $0.45
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.3 min)
model mix: sonnet 1 tasks $0.45
quality: tests 17994 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.3     1.4  -4.8 (-77%)     $0.450

takeaway: ran 77% faster than projected; cost 21% under; biggest miss T1; biggest cost miss T1 (-$0.12)
