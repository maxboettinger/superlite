# superlite build report

projection: fixed forecast saved at lint 2026-12-09T10:14:18 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      31.8  n/a
agent cost (USD, +rework)      0.71      0.68  -0.04 (-5%)
task-minutes                  26.2       3.1  -23.2 (-88%)
agents                         n/a        11  n/a
cost split: agents $0.43, rework $0.38, coordinator n/a, total $0.81
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 (13.6 min)
model mix: sonnet 3 tasks $0.81
quality: tests 19981 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     12.6     0.4  -12.3 (-97%)    $0.117
T2    sonnet     13.6     2.7  -10.9 (-80%)    $0.560  first-time miss
T3    sonnet      n/a     2.8  n/a             $0.134

takeaway: partial forecast 2 of 3; cost 5% under; biggest miss T1; biggest cost miss T1 (-$0.15)
