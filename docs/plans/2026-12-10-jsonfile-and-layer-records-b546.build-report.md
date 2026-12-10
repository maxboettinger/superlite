# superlite build report

projection: fixed forecast saved at lint 2026-12-10T00:05:28 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              31.5     590.9  +559.4 (+1775%)
agent cost (USD, +rework)      1.67      2.13  +0.45 (+27%)
task-minutes                  55.9       7.1  -48.9 (-87%)
agents                           5        13  +8 (+160%)
cost split: agents $1.35, rework $0.77, coordinator n/a, total $2.13
concurrency: peak 4 at once (projected 3); critical path actual T1 T2 T3; projected T1 > T2 > T3 (31.5 min)
model mix: sonnet 5 tasks $2.13
quality: tests 22024 passed, 0 failed; first-time pass 1/5 (20%); rework dispatches 5; open incidents 1

task  model      pred  actual  delta             cost
T5    sonnet     12.7     1.4  -11.3 (-89%)    $0.289
T4    sonnet     11.7     0.7  -11.0 (-94%)    $0.276  first-time miss
T1    sonnet     11.9     1.1  -10.8 (-91%)    $0.388  first-time miss
T2    sonnet     12.1     1.9  -10.2 (-84%)    $0.518  first-time miss
T3    sonnet      7.5     2.1  -5.5 (-73%)     $0.654  first-time miss

takeaway: ran 1775% slower than projected; cost 27% over; biggest miss T5; biggest cost miss T4 (+$0.24)
