# superlite build report

projection: fixed forecast saved at lint 2026-12-03T07:21:48

                         Projected    Actual  Delta
wall-clock (min)              10.3      21.6  +11.3 (+109%)
agent cost (USD, +rework)      1.12      1.19  +0.07 (+6%)
task-minutes                  15.1       7.7  -7.4 (-49%)
agents                           3         7  +4 (+133%)
cost split: agents $0.90, rework $0.29, coordinator n/a, total $1.19
concurrency: peak 2 at once (projected 2); critical path actual T1 T2; projected T1 > T2 (10.3 min)
model mix: sonnet 3 tasks $1.19
quality: tests 18618 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.1     2.0  -3.2 (-62%)     $0.322
T3    sonnet      4.8     2.4  -2.4 (-50%)     $0.210
T2    sonnet      5.2     3.4  -1.8 (-34%)     $0.659  first-time miss

takeaway: ran 109% slower than projected; cost 6% over; biggest miss T1; biggest cost miss T2 (+$0.17)
