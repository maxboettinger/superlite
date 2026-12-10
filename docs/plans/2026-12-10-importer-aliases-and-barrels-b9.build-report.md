# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:32:25

                         Projected    Actual  Delta
wall-clock (min)               3.9      80.7  +76.8 (+1963%)
agent cost (USD, +rework)      0.34      0.85  +0.52 (+152%)
task-minutes                   3.9       3.2  -0.7 (-18%)
agents                           2         5  +3 (+150%)
cost split: agents $0.58, rework $0.28, coordinator n/a, total $0.85
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (3.9 min)
model mix: sonnet 2 tasks $0.85
quality: tests 23040 passed, 2 failed (last full run; newer fast run: 65 passed, 0 failed); first-time pass 1/2 (50%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      1.9     1.1  -0.7 (-39%)     $0.195
T1    sonnet      2.1     2.1  +0.0 (+0%)      $0.659  first-time miss

takeaway: ran 1963% slower than projected; cost 152% over; biggest miss T2; biggest cost miss T1 (+$0.47)
