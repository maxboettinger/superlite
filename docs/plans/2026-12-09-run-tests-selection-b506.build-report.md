# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:28:41 (plan edited since); partial forecast: 2 of 8 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      87.9  n/a
agent cost (USD, +rework)      0.70      2.84  +2.14 (+306%)
task-minutes                  31.6       3.6  -28.0 (-89%)
agents                         n/a        20  n/a
cost split: agents $2.51, rework $2.35, coordinator $13.85 (183 turns, context median 225.1k, peak 363.9k, 1 compaction, largest 367.8k tokens; session $14.70), coordinator per task $1.73 (target $1.00), total $18.70
concurrency: peak 4 at once (projected 2); critical path actual T1; projected T1 (16.0 min)
model mix: sonnet 8 tasks $4.85, coordinator opus $13.85
quality: tests 20528 passed, 0 failed (last full run; newer fast run: 3 passed, 0 failed); first-time pass 3/8 (37%); rework dispatches 6; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     16.0     1.2  -14.7 (-92%)    $1.405  first-time miss
T3    sonnet     15.6     2.3  -13.3 (-85%)    $1.433  first-time miss
T2    sonnet      n/a     0.8  n/a             $0.133
T4    sonnet      n/a     5.1  n/a             $0.333  first-time miss
T5    sonnet      n/a     2.3  n/a             $0.575
(+3 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 2 of 8; cost 306% over; biggest miss T1; biggest cost miss T3 (+$1.17)
