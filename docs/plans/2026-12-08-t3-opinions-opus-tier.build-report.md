# superlite build report

projection: fixed forecast saved at lint 2026-12-08T11:13:19 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               8.8      76.3  +67.5 (+767%)
agent cost (USD, +rework)      0.57      9.89  +9.33 (+1646%)
task-minutes                   4.2      49.8  +45.6 (+1078%)
agents                           8        34  +26 (+325%)
cost split: agents $5.21, rework $4.68, coordinator $11.96 (183 turns, context median 184.6k, peak 366.1k, 1 compaction, largest 367.8k tokens; session $17.69), coordinator per task $11.96 (target $1.00), total $21.86
concurrency: peak 1 at once (projected 7); critical path actual T3; projected T1 > T4 (8.8 min)
model mix: sonnet 1 tasks $9.89, coordinator opus $11.96
quality: tests 19233 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 13; open incidents 7

task  model      pred  actual  delta             cost
T3    sonnet      4.2    49.8  +45.6 (+1078%)  $9.895  first-time miss

takeaway: ran 767% slower than projected; cost 1646% over; biggest miss T3; biggest cost miss T3 (+$9.33)
