# superlite build report

projection: fixed forecast saved at lint 2026-12-03T05:40:25 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               9.7      21.0  +11.2 (+115%)
agent cost (USD, +rework)      1.15      0.92  -0.23 (-20%)
task-minutes                  29.1       3.2  -25.9 (-89%)
agents                           3         7  +4 (+133%)
cost split: agents $0.64, rework $0.27, coordinator n/a, total $0.92
concurrency: peak 3 at once (projected 3); critical path actual T3; projected T3 (9.7 min)
model mix: sonnet 3 tasks $0.92
quality: tests 18289 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.7     0.9  -8.8 (-91%)     $0.183
T2    sonnet      9.6     0.9  -8.7 (-90%)     $0.230
T3    sonnet      9.7     1.4  -8.3 (-85%)     $0.505  first-time miss

takeaway: ran 115% slower than projected; cost 20% under; biggest miss T1; biggest cost miss T1 (-$0.20)
