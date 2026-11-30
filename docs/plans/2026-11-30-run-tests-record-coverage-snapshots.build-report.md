# superlite build report

projection: fixed forecast saved at lint 2026-11-30T13:03:08 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               9.8      30.5  +20.7 (+211%)
agent cost (USD, +rework)      0.33      2.79  +2.46 (+750%)
task-minutes                  13.1       6.7  -6.4 (-49%)
agents                           4        12  +8 (+200%)
cost split: agents $1.62, rework $1.17, coordinator n/a, total $2.79
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T3 > T4 (9.8 min)
model mix: sonnet 4 tasks $2.79
quality: tests 14901 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      3.3     1.1  -2.2 (-66%)     $0.460  first-time miss
T1    sonnet      3.4     1.2  -2.1 (-64%)     $1.399  first-time miss
T3    sonnet      3.5     1.4  -2.1 (-59%)     $0.335
T4    sonnet      2.9     3.0  +0.0 (+1%)      $0.596

takeaway: ran 211% slower than projected; cost 750% over; biggest miss T2
