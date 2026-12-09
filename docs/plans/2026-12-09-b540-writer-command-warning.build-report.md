# superlite build report

projection: fixed forecast saved at lint 2026-12-09T22:49:18 (plan edited since); partial forecast: 1 of 2 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      57.2  n/a
agent cost (USD, +rework)      0.40      0.29  -0.11 (-27%)
task-minutes                  12.0       1.4  -10.6 (-88%)
agents                         n/a        11  n/a
cost split: agents $0.65, rework $0.84, coordinator n/a, total $1.49
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 (12.0 min)
model mix: sonnet 2 tasks $1.49
quality: tests 22052 passed, 1 failed; first-time pass 1/2 (50%); rework dispatches 4; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet     12.0     1.4  -10.6 (-88%)    $0.292
T2    sonnet      n/a     1.5  n/a             $1.197  first-time miss

takeaway: partial forecast 1 of 2; cost 27% under; biggest miss T1; biggest cost miss T1 (-$0.11)
