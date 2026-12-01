# superlite build report

projection: fixed forecast saved at lint 2026-12-01T22:00:29 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              16.8      12.2  -4.6 (-27%)
agent cost (USD, +rework)      0.22      0.76  +0.54 (+240%)
task-minutes                  24.3       3.0  -21.3 (-88%)
agents                           3         7  +4 (+133%)
cost split: agents $0.50, rework $0.26, coordinator n/a, total $0.76
concurrency: peak 3 at once (projected 2); critical path actual T3; projected T1 > T2 (16.8 min)
model mix: haiku 1 tasks $0.14, sonnet 2 tasks $0.62
quality: tests 16737 passed, 2 failed (last full run; newer fast run: 18 passed, 0 failed); first-time pass 1/3 (33%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet      8.9     1.4  -7.5 (-84%)     $0.410  first-time miss
T3    haiku       7.5     0.3  -7.2 (-95%)     $0.140  first-time miss
T2    sonnet      7.9     1.3  -6.6 (-84%)     $0.210

takeaway: ran 27% faster than projected; cost 240% over; biggest miss T1
