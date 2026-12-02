# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:16:38

                         Projected    Actual  Delta
wall-clock (min)              36.2      47.7  +11.5 (+32%)
agent cost (USD, +rework)      0.69      1.25  +0.56 (+82%)
task-minutes                  70.2       7.2  -63.0 (-90%)
agents                           6        14  +8 (+133%)
cost split: agents $1.15, rework $0.10, coordinator n/a, total $1.25
concurrency: peak 3 at once (projected 4); critical path actual T3; projected T4 > T5 > T6 (36.2 min)
model mix: sonnet 6 tasks $1.25
quality: tests 16895 passed, 0 failed; first-time pass 5/6 (83%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet     11.8     0.7  -11.1 (-94%)    $0.274  first-time miss
T5    sonnet     11.8     1.3  -10.6 (-89%)    $0.246
T4    sonnet     11.9     1.3  -10.6 (-89%)    $0.267
T6    sonnet     12.5     2.0  -10.5 (-84%)    $0.168
T1    sonnet     11.1     0.9  -10.2 (-92%)    $0.147
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 32% slower than projected; cost 82% over; biggest miss T3
