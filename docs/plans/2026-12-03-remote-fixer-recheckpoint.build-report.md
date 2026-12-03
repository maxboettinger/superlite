# superlite build report

projection: fixed forecast saved at lint 2026-12-03T09:38:04

                         Projected    Actual  Delta
wall-clock (min)               8.4      15.2  +6.7 (+80%)
agent cost (USD, +rework)      0.50      0.35  -0.15 (-30%)
task-minutes                   8.4       1.5  -6.9 (-82%)
agents                           1         5  +4 (+400%)
cost split: agents $0.25, rework $0.10, coordinator n/a, total $0.35
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (8.4 min)
model mix: sonnet 1 tasks $0.35
quality: tests 18653 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.4     1.5  -6.9 (-82%)     $0.352  first-time miss

takeaway: ran 80% slower than projected; cost 30% under; biggest miss T1; biggest cost miss T1 (-$0.15)
