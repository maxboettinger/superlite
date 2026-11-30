# superlite build report

projection: fixed forecast saved at lint 2026-11-30T15:23:26

                         Projected    Actual  Delta
wall-clock (min)              20.9      27.7  +6.7 (+32%)
agent cost (USD, +rework)      0.33      2.00  +1.67 (+503%)
task-minutes                  20.9       7.3  -13.7 (-65%)
agents                           3        10  +7 (+233%)
cost split: agents $1.44, rework $0.56, coordinator n/a, total $2.00
concurrency: peak 3 at once (projected 1); critical path actual T1; projected T1 > T2 > T3 (20.9 min)
model mix: sonnet 3 tasks $2.00
quality: tests 15076 passed, 0 failed (last full run; newer fast run: 20 passed, 0 failed); first-time pass 0/3 (0%); rework dispatches 3; open incidents 3

task  model      pred  actual  delta             cost
T1    sonnet      7.5     2.5  -4.9 (-66%)     $0.541  first-time miss
T3    sonnet      6.0     1.4  -4.5 (-76%)     $0.479  first-time miss
T2    sonnet      7.5     3.3  -4.2 (-56%)     $0.983  first-time miss

takeaway: ran 32% slower than projected; cost 503% over; biggest miss T1
