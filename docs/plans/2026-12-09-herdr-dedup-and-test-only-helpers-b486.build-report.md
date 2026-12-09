# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:16:23

                         Projected    Actual  Delta
wall-clock (min)               4.0       1.1  -2.9 (-72%)
agent cost (USD, +rework)      0.05      0.14  +0.09 (+193%)
task-minutes                   8.0       1.4  -6.6 (-82%)
agents                           2         3  +1 (+50%)
cost split: agents $0.14, rework $0.00, coordinator n/a, total $0.14
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T1 (4.0 min)
model mix: haiku 1 tasks $0.02, sonnet 1 tasks $0.12
quality: tests 19952 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.0     0.5  -3.6 (-88%)     $0.120
T2    haiku       4.0     0.9  -3.1 (-76%)     $0.021

takeaway: ran 72% faster than projected; cost 193% over; biggest miss T1; biggest cost miss T1 (+$0.09)
