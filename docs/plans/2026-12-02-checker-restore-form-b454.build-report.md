# superlite build report

projection: fixed forecast saved at lint 2026-12-02T23:31:38

                         Projected    Actual  Delta
wall-clock (min)               3.2       8.8  +5.6 (+177%)
agent cost (USD, +rework)      0.05      0.28  +0.23 (+485%)
task-minutes                   3.2       0.5  -2.7 (-84%)
agents                           1         4  +3 (+300%)
cost split: agents $0.14, rework $0.13, coordinator n/a, total $0.28
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.2 min)
model mix: sonnet 1 tasks $0.28
quality: tests 18065 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.2     0.5  -2.7 (-84%)     $0.276  first-time miss

takeaway: ran 177% slower than projected; cost 485% over; biggest miss T1; biggest cost miss T1 (+$0.23)
