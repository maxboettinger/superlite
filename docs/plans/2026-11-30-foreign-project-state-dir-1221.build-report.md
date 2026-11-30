# superlite build report

projection: fixed forecast saved at lint 2026-11-30T14:55:25 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               8.5      12.2  +3.8 (+44%)
agent cost (USD, +rework)      0.19      0.51  +0.32 (+172%)
task-minutes                   8.5       1.7  -6.8 (-80%)
agents                           1         7  +6 (+600%)
cost split: agents $0.36, rework $0.14, coordinator n/a, total $0.51
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (8.5 min)
model mix: sonnet 1 tasks $0.51
quality: tests 14999 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.5     1.7  -6.8 (-80%)     $0.505  first-time miss

takeaway: ran 44% slower than projected; cost 172% over; biggest miss T1
