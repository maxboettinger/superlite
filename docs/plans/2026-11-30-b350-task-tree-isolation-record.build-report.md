# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:17:33 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              24.4      50.0  +25.6 (+105%)
agent cost (USD, +rework)      0.53      2.89  +2.35 (+442%)
task-minutes                  36.4       4.7  -31.7 (-87%)
agents                           3        12  +9 (+300%)
cost split: agents $1.18, rework $1.70, coordinator n/a, total $2.89
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T1 > T3 (24.4 min)
model mix: sonnet 3 tasks $2.89
quality: tests 14567 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     12.1     1.0  -11.2 (-92%)    $0.466  first-time miss
T2    sonnet     12.0     1.0  -11.0 (-92%)    $1.516  first-time miss
T3    sonnet     12.3     2.8  -9.5 (-77%)     $0.904  first-time miss

takeaway: ran 105% slower than projected; cost 442% over; biggest miss T1
