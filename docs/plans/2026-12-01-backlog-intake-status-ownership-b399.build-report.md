# superlite build report

projection: fixed forecast saved at lint 2026-12-01T15:33:15 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              29.4      19.9  -9.5 (-32%)
agent cost (USD, +rework)      0.40      3.28  +2.88 (+718%)
task-minutes                  48.7       7.7  -41.0 (-84%)
agents                           5        10  +5 (+100%)
cost split: agents $1.43, rework $1.85, coordinator n/a, total $3.28
concurrency: peak 4 at once (projected 3); critical path actual T3; projected T3 > T4 > T5 (29.4 min)
model mix: sonnet 6 tasks $3.28
quality: tests 16491 passed, 0 failed; first-time pass 3/6 (50%); rework dispatches 3; open incidents 3

task  model      pred  actual  delta             cost
T1    sonnet     10.0     1.0  -9.1 (-90%)     $0.159
T5    sonnet     10.0     1.0  -9.0 (-90%)     $0.159
T4    sonnet      9.3     1.4  -8.0 (-85%)     $1.235  first-time miss
T3    sonnet     10.1     2.2  -8.0 (-78%)     $0.521  first-time miss
T2    sonnet      9.2     1.4  -7.9 (-85%)     $0.321
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 32% faster than projected; cost 718% over; biggest miss T1
