# superlite build report

projection: fixed forecast saved at lint 2026-12-08T20:21:55 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              22.0      89.6  +67.5 (+306%)
agent cost (USD, +rework)      2.55      3.29  +0.74 (+29%)
task-minutes                  52.4      12.7  -39.7 (-76%)
agents                           5        19  +14 (+280%)
cost split: agents $1.87, rework $1.42, coordinator $9.71 (130 turns, context median 204.3k, peak 366.9k, 1 compaction, largest 370.8k tokens; session $27.33), coordinator per task $1.94 (target $1.00), total $13.00
concurrency: peak 3 at once (projected 4); critical path actual T2; projected T2 > T4 (22.0 min)
model mix: sonnet 5 tasks $3.29, coordinator opus $9.71
quality: tests 19813 passed, 0 failed; first-time pass 3/5 (60%); rework dispatches 6; open incidents 0

task  model      pred  actual  delta             cost
T4    sonnet     10.3     1.5  -8.8 (-85%)     $0.240
T3    sonnet     11.1     2.3  -8.8 (-79%)     $0.526  first-time miss
T2    sonnet     11.7     4.2  -7.5 (-64%)     $1.954  first-time miss
T1    sonnet      9.7     2.3  -7.4 (-76%)     $0.285
T5    sonnet      9.5     2.3  -7.2 (-76%)     $0.285

takeaway: ran 306% slower than projected; cost 29% over; biggest miss T4; biggest cost miss T2 (+$0.97)
