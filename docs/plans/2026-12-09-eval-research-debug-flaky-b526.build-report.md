# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:51:20 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      14.9  n/a
agent cost (USD, +rework)      0.07      0.15  +0.08 (+104%)
task-minutes                  22.0       1.0  -21.0 (-96%)
agents                         n/a         8  n/a
cost split: agents $0.26, rework $0.00, coordinator n/a, total $0.26
concurrency: peak 2 at once (projected 2); critical path actual T2 T4; projected T1 (11.0 min)
model mix: haiku 2 tasks $0.02, sonnet 2 tasks $0.24
quality: tests 21372 passed, 0 failed; first-time pass 4/4 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     11.0     0.4  -10.6 (-96%)    $0.139
T2    haiku      10.9     0.6  -10.3 (-95%)    $0.010
T3    sonnet      n/a     0.4  n/a             $0.106
T4    haiku       n/a     0.6  n/a             $0.007

takeaway: partial forecast 2 of 4; cost 104% over; biggest miss T1; biggest cost miss T1 (+$0.10)
