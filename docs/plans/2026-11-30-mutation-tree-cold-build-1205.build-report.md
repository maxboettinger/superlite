# superlite build report

projection: fixed forecast saved at lint 2026-11-30T13:59:50

                         Projected    Actual  Delta
wall-clock (min)               5.8       0.9  -4.9 (-84%)
agent cost (USD, +rework)      0.15      0.23  +0.08 (+53%)
task-minutes                  10.9       1.7  -9.3 (-85%)
agents                           2         4  +2 (+100%)
cost split: agents $0.23, rework $0.00, coordinator n/a, total $0.23
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (5.8 min)
model mix: haiku 1 tasks $0.01, sonnet 1 tasks $0.22
quality: tests 14952 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.8     0.9  -4.9 (-84%)     $0.217
T2    haiku       5.1     0.7  -4.4 (-85%)     $0.013

takeaway: ran 84% faster than projected; cost 53% over; biggest miss T1
