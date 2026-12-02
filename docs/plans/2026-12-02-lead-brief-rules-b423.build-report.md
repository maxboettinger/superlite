# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:34:57 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               7.5      31.1  +23.7 (+318%)
agent cost (USD, +rework)      0.47      1.19  +0.71 (+150%)
task-minutes                  18.2       4.6  -13.7 (-75%)
agents                           5        12  +7 (+140%)
cost split: agents $1.03, rework $0.16, coordinator n/a, total $1.19
concurrency: peak 3 at once (projected 3); critical path actual T3; projected T2 > T5 (7.5 min)
model mix: sonnet 5 tasks $1.19
quality: tests 17696 passed, 0 failed (last full run; newer fast run: 37 passed, 0 failed); first-time pass 4/5 (80%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      4.4     0.9  -3.6 (-81%)     $0.227
T1    sonnet      3.7     0.9  -2.9 (-77%)     $0.268
T5    sonnet      3.0     0.4  -2.6 (-87%)     $0.086
T4    sonnet      3.3     0.7  -2.6 (-79%)     $0.163
T3    sonnet      3.7     1.8  -2.0 (-53%)     $0.443  first-time miss

takeaway: ran 318% slower than projected; cost 150% over; biggest miss T2
