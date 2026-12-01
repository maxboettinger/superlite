# superlite build report

projection: fixed forecast saved at lint 2026-12-01T02:24:05 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              11.2      66.4  +55.3 (+496%)
agent cost (USD, +rework)      0.49      3.65  +3.16 (+642%)
task-minutes                  14.7      35.3  +20.6 (+141%)
agents                           4        11  +7 (+175%)
cost split: agents $3.22, rework $0.43, coordinator n/a, total $3.65
concurrency: peak 2 at once (projected 2); critical path actual T1 T2 T4; projected T1 > T2 > T4 (11.2 min)
model mix: sonnet 4 tasks $3.65
quality: tests 16076 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 2; open incidents 2

task  model      pred  actual  delta             cost
T4    sonnet      4.2    15.6  +11.4 (+270%)   $1.805  first-time miss
T1    sonnet      3.6     8.0  +4.4 (+124%)    $1.009
T3    sonnet      3.5     7.8  +4.3 (+123%)    $0.379
T2    sonnet      3.4     3.9  +0.5 (+14%)     $0.454  first-time miss

takeaway: ran 496% slower than projected; cost 642% over; biggest miss T4
