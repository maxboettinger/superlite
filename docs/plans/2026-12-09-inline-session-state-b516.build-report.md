# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:56:37 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      25.5  n/a
agent cost (USD, +rework)      0.94      1.03  +0.09 (+10%)
task-minutes                  29.6       2.5  -27.0 (-91%)
agents                         n/a        11  n/a
cost split: agents $0.98, rework $0.52, coordinator n/a, total $1.50
concurrency: peak 4 at once (projected 2); critical path actual T2; projected T2 (15.4 min)
model mix: sonnet 4 tasks $1.50
quality: tests 20576 passed, 0 failed (last full run; newer fast run: 3 passed, 0 failed); first-time pass 1/4 (25%); rework dispatches 3; open incidents 2

task  model      pred  actual  delta             cost
T2    sonnet     15.4     1.7  -13.7 (-89%)    $0.684  first-time miss
T1    sonnet     14.2     0.9  -13.3 (-94%)    $0.344  first-time miss
T3    sonnet      n/a     0.8  n/a             $0.146
T4    sonnet      n/a     1.9  n/a             $0.328  first-time miss

takeaway: partial forecast 2 of 4; cost 10% over; biggest miss T2; biggest cost miss T2 (+$0.06)
