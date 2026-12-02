# superlite build report

projection: fixed forecast saved at lint 2026-12-02T22:03:22

                         Projected    Actual  Delta
wall-clock (min)               8.0      10.7  +2.7 (+33%)
agent cost (USD, +rework)      0.18      0.49  +0.31 (+175%)
task-minutes                  15.9       1.5  -14.5 (-91%)
agents                           2         5  +3 (+150%)
cost split: agents $0.36, rework $0.12, coordinator n/a, total $0.49
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (8.0 min)
model mix: sonnet 2 tasks $0.49
quality: tests 17960 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      7.9     0.6  -7.3 (-92%)     $0.175
T1    sonnet      8.0     0.9  -7.2 (-89%)     $0.311  first-time miss

takeaway: ran 33% slower than projected; cost 175% over; biggest miss T2; biggest cost miss T1 (+$0.21)
