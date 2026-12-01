# superlite build report

projection: fixed forecast saved at lint 2026-12-01T14:50:43 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              12.9      21.6  +8.7 (+67%)
agent cost (USD, +rework)      0.51      2.52  +2.01 (+396%)
task-minutes                  20.6      11.8  -8.8 (-43%)
agents                           5        15  +10 (+200%)
cost split: agents $1.82, rework $0.70, coordinator n/a, total $2.52
concurrency: peak 3 at once (projected 3); critical path actual T1; projected T1 > T4 > T5 (12.9 min)
model mix: haiku 1 tasks $0.02, sonnet 4 tasks $2.50
quality: tests 16409 passed, 0 failed (last full run; newer fast run: 32 passed, 0 failed); first-time pass 3/5 (60%); rework dispatches 4; open incidents 4

task  model      pred  actual  delta             cost
T4    sonnet      5.1     1.6  -3.5 (-69%)     $0.313
T5    sonnet      3.0     0.2  -2.8 (-93%)     $0.058
T2    haiku       3.1     0.9  -2.2 (-72%)     $0.016
T3    sonnet      4.6     3.6  -1.0 (-21%)     $0.623  first-time miss
T1    sonnet      4.9     5.5  +0.7 (+14%)     $1.511  first-time miss

takeaway: ran 67% slower than projected; cost 396% over; biggest miss T4
