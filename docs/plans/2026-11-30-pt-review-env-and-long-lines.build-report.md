# superlite build report

projection: fixed forecast saved at lint 2026-11-30T22:15:26

                         Projected    Actual  Delta
wall-clock (min)              13.4      15.9  +2.5 (+18%)
agent cost (USD, +rework)      0.21      0.58  +0.37 (+179%)
task-minutes                  13.4       3.5  -10.0 (-74%)
agents                           2         4  +2 (+100%)
cost split: agents $0.39, rework $0.19, coordinator n/a, total $0.58
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (13.4 min)
model mix: sonnet 2 tasks $0.58
quality: tests 15463 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      7.2     1.9  -5.3 (-74%)     $0.439  first-time miss
T2    sonnet      6.3     1.6  -4.7 (-75%)     $0.140

takeaway: ran 18% slower than projected; cost 179% over; biggest miss T1
