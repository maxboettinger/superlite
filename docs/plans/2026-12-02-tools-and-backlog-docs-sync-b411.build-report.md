# superlite build report

projection: fixed forecast saved at lint 2026-12-02T00:54:53

                         Projected    Actual  Delta
wall-clock (min)               6.2       5.3  -0.9 (-14%)
agent cost (USD, +rework)      0.01      0.21  +0.20 (+2108%)
task-minutes                  12.3       9.3  -3.0 (-24%)
agents                           2         5  +3 (+150%)
cost split: agents $0.21, rework $0.00, coordinator n/a, total $0.21
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T1 (6.2 min)
model mix: haiku 1 tasks $0.03, sonnet 1 tasks $0.17
quality: tests 16748 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.2     4.1  -2.0 (-33%)     $0.174
T2    haiku       6.1     5.1  -1.0 (-16%)     $0.035

takeaway: ran 14% faster than projected; cost 2108% over; biggest miss T1
