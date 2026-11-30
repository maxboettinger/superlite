# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:25:54

                         Projected    Actual  Delta
wall-clock (min)              11.3      18.9  +7.6 (+68%)
agent cost (USD, +rework)      0.15      0.93  +0.78 (+504%)
task-minutes                  11.3       1.8  -9.5 (-84%)
agents                           1         5  +4 (+400%)
cost split: agents $0.51, rework $0.43, coordinator n/a, total $0.93
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (11.3 min)
model mix: sonnet 1 tasks $0.93
quality: tests 14578 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     11.3     1.8  -9.5 (-84%)     $0.935  first-time miss

takeaway: ran 68% slower than projected; cost 504% over; biggest miss T1
