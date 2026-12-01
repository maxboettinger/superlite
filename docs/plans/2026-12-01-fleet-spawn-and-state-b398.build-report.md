# superlite build report

projection: fixed forecast saved at lint 2026-12-01T15:32:59 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              18.2       2.1  -16.1 (-88%)
agent cost (USD, +rework)      0.27      0.34  +0.08 (+30%)
task-minutes                  18.2       1.9  -16.3 (-89%)
agents                           2         6  +4 (+200%)
cost split: agents $0.34, rework $0.00, coordinator n/a, total $0.34
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (18.2 min)
model mix: sonnet 2 tasks $0.34
quality: tests 16434 passed, 0 failed (last full run; newer fast run: 5 passed, 0 failed); first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      9.4     1.1  -8.3 (-88%)     $0.183
T1    sonnet      8.8     0.8  -8.0 (-91%)     $0.162

takeaway: ran 88% faster than projected; cost 30% over; biggest miss T2
