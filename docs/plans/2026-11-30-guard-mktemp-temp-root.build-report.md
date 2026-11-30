# superlite build report

projection: fixed forecast saved at lint 2026-11-30T14:58:14 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              10.6      37.4  +26.8 (+253%)
agent cost (USD, +rework)      0.17      0.79  +0.62 (+358%)
task-minutes                  10.6       1.8  -8.8 (-83%)
agents                           1         6  +5 (+500%)
cost split: agents $0.42, rework $0.38, coordinator n/a, total $0.79
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (10.6 min)
model mix: sonnet 1 tasks $0.79
quality: tests 15072 passed, 1 failed (last full run; newer fast run: 100 passed, 0 failed); first-time pass 0/1 (0%); rework dispatches 1; open incidents 2

task  model      pred  actual  delta             cost
T1    sonnet     10.6     1.8  -8.8 (-83%)     $0.794  first-time miss

takeaway: ran 253% slower than projected; cost 358% over; biggest miss T1
