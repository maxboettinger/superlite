# superlite build report

projection: fixed forecast saved at lint 2026-12-09T12:05:14 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              36.7      33.3  -3.4 (-9%)
agent cost (USD, +rework)      1.85      1.85  -0.00 (-0%)
task-minutes                  36.7       8.0  -28.7 (-78%)
agents                           2         5  +3 (+150%)
cost split: agents $1.76, rework $0.09, coordinator n/a, total $1.85
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (36.7 min)
model mix: opus 1 tasks $1.47, sonnet 1 tasks $0.38
quality: tests 20193 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     18.7     2.1  -16.6 (-89%)    $0.376  first-time miss
T1    opus       18.0     5.8  -12.1 (-68%)    $1.475  first-time miss

takeaway: ran 9% faster than projected; cost on projection; biggest miss T2; biggest cost miss T2 (-$0.04)
