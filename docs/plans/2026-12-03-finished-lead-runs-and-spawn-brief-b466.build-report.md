# superlite build report

projection: fixed forecast saved at lint 2026-12-03T04:57:38

                         Projected    Actual  Delta
wall-clock (min)              38.6      26.9  -11.7 (-30%)
agent cost (USD, +rework)      1.72      1.42  -0.30 (-17%)
task-minutes                  76.1       4.4  -71.6 (-94%)
agents                           6        10  +4 (+67%)
cost split: agents $1.12, rework $0.31, coordinator n/a, total $1.42
concurrency: peak 3 at once (projected 3); critical path actual T3 T5 T6; projected T3 > T5 > T6 (38.6 min)
model mix: sonnet 6 tasks $1.42
quality: tests 18272 passed, 0 failed; first-time pass 4/6 (66%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T5    sonnet     13.3     1.0  -12.4 (-93%)    $0.257
T3    sonnet     13.3     0.9  -12.3 (-93%)    $0.351  first-time miss
T2    sonnet     12.4     0.6  -11.8 (-95%)    $0.137
T1    sonnet     12.6     0.8  -11.7 (-93%)    $0.199
T6    sonnet     12.0     0.3  -11.7 (-98%)    $0.281  first-time miss
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 30% faster than projected; cost 17% under; biggest miss T5; biggest cost miss T6 (+$0.25)
