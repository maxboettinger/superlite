# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:38:18

                         Projected    Actual  Delta
wall-clock (min)               9.7       1.2  -8.5 (-88%)
agent cost (USD, +rework)      0.13      0.25  +0.12 (+92%)
task-minutes                   9.7       1.2  -8.5 (-88%)
agents                           1         5  +4 (+400%)
cost split: agents $0.25, rework $0.00, coordinator n/a, total $0.25
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (9.7 min)
model mix: sonnet 1 tasks $0.25
quality: tests 17694 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.7     1.2  -8.5 (-88%)     $0.247

takeaway: ran 88% faster than projected; cost 92% over; biggest miss T1
