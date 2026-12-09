# superlite build report

projection: fixed forecast saved at lint 2026-12-09T23:33:47

                         Projected    Actual  Delta
wall-clock (min)              11.8      42.5  +30.7 (+259%)
agent cost (USD, +rework)      0.80      1.42  +0.61 (+76%)
task-minutes                  45.7       9.0  -36.8 (-80%)
agents                           4        16  +12 (+300%)
cost split: agents $0.72, rework $0.70, coordinator n/a, total $1.42
concurrency: peak 4 at once (projected 4); critical path actual T2; projected T4 (11.8 min)
model mix: sonnet 4 tasks $1.42
quality: tests 22003 passed, 0 failed; first-time pass 1/4 (25%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet     11.7     1.3  -10.4 (-89%)    $0.344  first-time miss
T2    sonnet     11.2     1.9  -9.2 (-83%)     $0.607  first-time miss
T1    sonnet     11.0     1.9  -9.0 (-82%)     $0.183
T4    sonnet     11.8     3.8  -8.1 (-68%)     $0.283  first-time miss

takeaway: ran 259% slower than projected; cost 76% over; biggest miss T3; biggest cost miss T2 (+$0.30)
