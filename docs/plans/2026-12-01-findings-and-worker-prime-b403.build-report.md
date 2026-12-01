# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:58:11 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              20.5      13.2  -7.3 (-36%)
agent cost (USD, +rework)      0.46      1.86  +1.40 (+308%)
task-minutes                  34.4       6.1  -28.3 (-82%)
agents                           5        10  +5 (+100%)
cost split: agents $1.59, rework $0.26, coordinator n/a, total $1.86
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T2 > T4 > T5 (20.5 min)
model mix: sonnet 5 tasks $1.86
quality: tests 16645 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 3/5 (60%); rework dispatches 2; open incidents 4

task  model      pred  actual  delta             cost
T2    sonnet      7.4     0.9  -6.5 (-88%)     $0.449  first-time miss
T1    sonnet      7.2     1.6  -5.6 (-78%)     $0.356
T3    sonnet      6.6     1.0  -5.6 (-84%)     $0.232
T4    sonnet      7.1     1.8  -5.4 (-75%)     $0.595  first-time miss
T5    sonnet      6.0     0.8  -5.3 (-88%)     $0.225

takeaway: ran 36% faster than projected; cost 308% over; biggest miss T2
