# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:11:43

                         Projected    Actual  Delta
wall-clock (min)               6.1       1.1  -5.0 (-82%)
agent cost (USD, +rework)      0.16      0.31  +0.14 (+88%)
task-minutes                  10.8       1.7  -9.1 (-85%)
agents                           2         3  +1 (+50%)
cost split: agents $0.31, rework $0.00, coordinator n/a, total $0.31
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 (6.1 min)
model mix: haiku 1 tasks $0.01, sonnet 1 tasks $0.30
quality: tests 16852 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      6.1     1.1  -5.0 (-82%)     $0.301
T1    haiku       4.7     0.5  -4.1 (-89%)     $0.008

takeaway: ran 82% faster than projected; cost 88% over; biggest miss T2
