# superlite build report

projection: fixed forecast saved at lint 2026-12-02T22:39:13

                         Projected    Actual  Delta
wall-clock (min)              13.2       1.6  -11.6 (-88%)
agent cost (USD, +rework)      0.68      0.36  -0.32 (-47%)
task-minutes                  31.8       2.9  -28.9 (-91%)
agents                           5        13  +8 (+160%)
cost split: agents $0.36, rework $0.00, coordinator n/a, total $0.36
concurrency: peak 4 at once (projected 4); critical path actual T3 T5; projected T3 > T5 (13.2 min)
model mix: haiku 2 tasks $0.02, sonnet 3 tasks $0.34
quality: tests 18000 passed, 0 failed; first-time pass 5/5 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet      7.2     1.2  -6.0 (-84%)     $0.186
T5    sonnet      6.0     0.2  -5.8 (-96%)     $0.034
T1    haiku       6.1     0.4  -5.7 (-94%)     $0.008
T2    haiku       6.1     0.4  -5.7 (-94%)     $0.008
T4    sonnet      6.3     0.7  -5.6 (-89%)     $0.123

takeaway: ran 88% faster than projected; cost 47% under; biggest miss T3; biggest cost miss T3 (-$0.15)
