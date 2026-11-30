# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:15:22 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               9.3      53.7  +44.5 (+480%)
agent cost (USD, +rework)      0.29      3.12  +2.84 (+994%)
task-minutes                  31.6      11.5  -20.1 (-64%)
agents                           4        17  +13 (+325%)
cost split: agents $1.33, rework $1.79, coordinator n/a, total $3.12
concurrency: peak 4 at once (projected 4); critical path actual T1; projected T1 (9.3 min)
model mix: haiku 1 tasks $0.02, sonnet 3 tasks $3.11
quality: tests 14552 passed, 0 failed; first-time pass 1/4 (25%); rework dispatches 7; open incidents 1

task  model      pred  actual  delta             cost
T4    sonnet      7.4     0.8  -6.6 (-89%)     $0.427  first-time miss
T2    haiku       7.4     1.0  -6.4 (-86%)     $0.017
T1    sonnet      9.3     3.9  -5.4 (-58%)     $1.016  first-time miss
T3    sonnet      7.5     5.8  -1.7 (-23%)     $1.664  first-time miss

takeaway: ran 480% slower than projected; cost 994% over; biggest miss T4
