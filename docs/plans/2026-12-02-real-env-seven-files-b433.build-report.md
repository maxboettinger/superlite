# superlite build report

projection: fixed forecast saved at lint 2026-12-02T16:45:47 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               7.6      13.6  +6.0 (+79%)
agent cost (USD, +rework)      0.00      0.13  +0.13 (+3833%)
task-minutes                   7.6       1.4  -6.2 (-81%)
agents                           1         4  +3 (+300%)
cost split: agents $0.13, rework $0.00, coordinator n/a, total $0.13
concurrency: peak 1 at once (projected 1); critical path actual T3; projected T1 (7.6 min)
model mix: haiku 2 tasks $0.01, sonnet 1 tasks $0.12
quality: tests 16883 passed, 0 failed; first-time pass 3/3 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      7.6     0.6  -7.0 (-92%)     $0.118
T2    haiku       n/a     0.4  n/a             $0.008
T3    haiku       n/a     0.4  n/a             $0.005

takeaway: ran 79% slower than projected; cost 3833% over; biggest miss T1
