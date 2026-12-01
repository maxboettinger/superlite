# superlite build report

projection: fixed forecast saved at lint 2026-12-01T18:16:26 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              20.6      16.1  -4.5 (-22%)
agent cost (USD, +rework)      0.42      1.79  +1.37 (+330%)
task-minutes                  34.7       5.0  -29.7 (-86%)
agents                           5        13  +8 (+160%)
cost split: agents $1.24, rework $0.55, coordinator n/a, total $1.79
concurrency: peak 3 at once (projected 3); critical path actual T2b T4; projected T1 > T2a > T4 (20.6 min)
model mix: sonnet 5 tasks $1.79
quality: tests 16722 passed, 0 failed; first-time pass 1/5 (20%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T2b   sonnet      7.8     1.3  -6.5 (-84%)     $0.500  first-time miss
T2a   sonnet      7.3     1.0  -6.3 (-86%)     $0.246
T1    sonnet      7.3     1.2  -6.1 (-84%)     $0.314  first-time miss
T4    sonnet      6.0     0.4  -5.6 (-93%)     $0.344  first-time miss
T3    sonnet      6.3     1.1  -5.2 (-82%)     $0.386  first-time miss

takeaway: ran 22% faster than projected; cost 330% over; biggest miss T2b
