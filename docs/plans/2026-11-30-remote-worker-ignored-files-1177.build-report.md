# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:56:11

                         Projected    Actual  Delta
wall-clock (min)               8.1       1.2  -6.9 (-85%)
agent cost (USD, +rework)      0.24      0.52  +0.28 (+119%)
task-minutes                  23.4       2.1  -21.3 (-91%)
agents                           3         5  +2 (+67%)
cost split: agents $0.52, rework $0.00, coordinator n/a, total $0.52
concurrency: peak 3 at once (projected 3); critical path actual T2; projected T2 (8.1 min)
model mix: haiku 1 tasks $0.01, sonnet 2 tasks $0.51
quality: tests 14581 passed, 0 failed; first-time pass 3/3 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.0     0.7  -7.4 (-92%)     $0.196
T3    haiku       7.3     0.3  -7.0 (-96%)     $0.008
T2    sonnet      8.1     1.2  -6.9 (-85%)     $0.315

takeaway: ran 85% faster than projected; cost 119% over; biggest miss T1
