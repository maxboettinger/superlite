# superlite build report

projection: fixed forecast saved at lint 2026-11-30T11:26:56 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               4.9      13.1  +8.2 (+169%)
agent cost (USD, +rework)      0.11      0.66  +0.55 (+494%)
task-minutes                   4.9      13.1  +8.2 (+169%)
agents                           1         3  +2 (+200%)
cost split: agents $0.66, rework $0.00, coordinator n/a, total $0.66
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.9 min)
model mix: sonnet 1 tasks $0.66
quality: tests 14692 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.9    13.1  +8.2 (+169%)    $0.658

takeaway: ran 169% slower than projected; cost 494% over; biggest miss T1
