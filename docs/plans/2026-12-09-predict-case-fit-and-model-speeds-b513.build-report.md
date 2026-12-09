# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:13:29 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              14.3       1.1  -13.2 (-92%)
agent cost (USD, +rework)      0.39      0.21  -0.17 (-45%)
task-minutes                  28.2       1.9  -26.3 (-93%)
agents                           2         9  +7 (+350%)
cost split: agents $0.21, rework $0.00, coordinator n/a, total $0.21
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T1 (14.3 min)
model mix: haiku 1 tasks $0.01, sonnet 1 tasks $0.20
quality: tests 20534 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     14.3     0.9  -13.3 (-93%)    $0.202
T2    haiku      13.9     0.9  -13.0 (-93%)    $0.013

takeaway: ran 92% faster than projected; cost 45% under; biggest miss T1; biggest cost miss T1 (-$0.15)
