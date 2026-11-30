# superlite build report

projection: fixed forecast saved at lint 2026-11-30T22:35:45

                         Projected    Actual  Delta
wall-clock (min)               6.4       1.1  -5.3 (-83%)
agent cost (USD, +rework)      0.12      0.27  +0.16 (+139%)
task-minutes                  12.3       1.5  -10.8 (-88%)
agents                           2         4  +2 (+100%)
cost split: agents $0.27, rework $0.00, coordinator n/a, total $0.27
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 (6.4 min)
model mix: haiku 1 tasks $0.01, sonnet 1 tasks $0.27
quality: tests 15704 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    haiku       5.9     0.4  -5.5 (-93%)     $0.007
T2    sonnet      6.4     1.1  -5.3 (-83%)     $0.268

takeaway: ran 83% faster than projected; cost 139% over; biggest miss T1
