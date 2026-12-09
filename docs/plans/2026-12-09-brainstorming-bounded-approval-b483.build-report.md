# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:19:25 (plan edited since); partial forecast: 1 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      31.0  n/a
agent cost (USD, +rework)      0.03      0.39  +0.36 (+1187%)
task-minutes                   5.6       2.3  -3.2 (-58%)
agents                         n/a         7  n/a
cost split: agents $0.55, rework $0.16, coordinator n/a, total $0.70
concurrency: peak 3 at once (projected 1); critical path actual T1; projected T1 (5.6 min)
model mix: sonnet 3 tasks $0.70
quality: tests 19957 passed, 0 failed (last full run; newer fast run: 143 passed, 0 failed); first-time pass 2/3 (66%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.6     2.3  -3.2 (-58%)     $0.390  first-time miss
T2    sonnet      n/a     0.5  n/a             $0.078
T3    sonnet      n/a     1.3  n/a             $0.236

takeaway: partial forecast 1 of 3; cost 1187% over; biggest miss T1; biggest cost miss T1 (+$0.36)
