# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:05:10 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              21.5      23.6  +2.1 (+10%)
agent cost (USD, +rework)      0.18      1.59  +1.41 (+776%)
task-minutes                  32.3      11.6  -20.8 (-64%)
agents                           3         7  +4 (+133%)
cost split: agents $1.26, rework $0.33, coordinator n/a, total $1.59
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 > T3 (21.5 min)
model mix: sonnet 3 tasks $1.59
quality: tests 16467 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 1; open incidents 1

task  model      pred  actual  delta             cost
T3    sonnet     10.5     1.7  -8.8 (-84%)     $0.087
T1    sonnet     10.8     3.5  -7.3 (-68%)     $0.686
T2    sonnet     11.1     6.4  -4.7 (-43%)     $0.817  first-time miss

takeaway: ran 10% slower than projected; cost 776% over; biggest miss T3
