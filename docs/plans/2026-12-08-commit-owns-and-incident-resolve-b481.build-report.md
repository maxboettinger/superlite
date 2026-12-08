# superlite build report

projection: fixed forecast saved at lint 2026-12-08T17:38:14 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              17.0      72.0  +55.0 (+323%)
agent cost (USD, +rework)      1.01      2.79  +1.78 (+177%)
task-minutes                  25.4      15.6  -9.8 (-39%)
agents                           3        12  +9 (+300%)
cost split: agents $1.26, rework $1.53, coordinator n/a, total $2.79
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T2 > T3 (17.0 min)
model mix: sonnet 3 tasks $2.79
quality: tests 19328 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.4     4.2  -4.2 (-50%)     $1.635  first-time miss
T3    sonnet      7.9     3.8  -4.1 (-52%)     $0.191
T2    sonnet      9.1     7.6  -1.5 (-17%)     $0.965  first-time miss

takeaway: ran 323% slower than projected; cost 177% over; biggest miss T1; biggest cost miss T1 (+$1.23)
