# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:29:52 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      28.9  n/a
agent cost (USD, +rework)      0.84      0.99  +0.16 (+19%)
task-minutes                  35.5       2.9  -32.5 (-92%)
agents                         n/a         9  n/a
cost split: agents $0.92, rework $0.55, coordinator n/a, total $1.47
concurrency: peak 4 at once (projected 2); critical path actual T1 T3; projected T1 (18.2 min)
model mix: sonnet 4 tasks $1.47
quality: tests 20482 passed, 0 failed (last full run; newer fast run: 41 passed, 0 failed); first-time pass 1/4 (25%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     17.3     0.9  -16.4 (-95%)    $0.317  first-time miss
T1    sonnet     18.2     2.0  -16.1 (-89%)    $0.676  first-time miss
T3    sonnet      n/a     1.7  n/a             $0.359  first-time miss
T4    sonnet      n/a     0.8  n/a             $0.115

takeaway: partial forecast 2 of 4; cost 19% over; biggest miss T2; biggest cost miss T1 (+$0.19)
