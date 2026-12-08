# superlite build report

projection: fixed forecast saved at lint 2026-12-08T17:41:06 (plan edited since); partial forecast: 4 of 6 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      52.3  n/a
agent cost (USD, +rework)      1.57      1.69  +0.12 (+7%)
task-minutes                  46.7       6.7  -40.0 (-86%)
agents                         n/a        11  n/a
cost split: agents $2.18, rework $0.30, coordinator n/a, total $2.48
concurrency: peak 2 at once (projected 3); critical path actual T3 T4 T5 T6; projected T1 > T4 (24.5 min)
model mix: sonnet 6 tasks $2.48
quality: tests 19380 passed, 2 failed (last full run; newer fast run: 12 passed, 0 failed); first-time pass 2/6 (33%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     11.2     1.0  -10.2 (-91%)    $0.173  first-time miss
T1    sonnet     12.2     2.0  -10.2 (-84%)    $0.460
T3    sonnet     11.1     1.0  -10.1 (-91%)    $0.319  first-time miss
T4    sonnet     12.3     2.8  -9.5 (-77%)     $0.736  first-time miss
T5    sonnet      n/a     1.6  n/a             $0.386
(+1 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 4 of 6; cost 7% over; biggest miss T2; biggest cost miss T3 (+$0.25)
