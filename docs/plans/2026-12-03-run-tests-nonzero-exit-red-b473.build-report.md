# superlite build report

projection: fixed forecast saved at lint 2026-12-03T08:08:46 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               6.3      65.0  +58.7 (+933%)
agent cost (USD, +rework)      0.56      2.07  +1.51 (+270%)
task-minutes                   6.3      11.2  +5.0 (+79%)
agents                           1         8  +7 (+700%)
cost split: agents $0.65, rework $1.41, coordinator n/a, total $2.07
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.3 min)
model mix: sonnet 1 tasks $2.07
quality: tests 18643 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.3    11.2  +5.0 (+79%)     $2.066  first-time miss

takeaway: ran 933% slower than projected; cost 270% over; biggest miss T1; biggest cost miss T1 (+$1.51)
