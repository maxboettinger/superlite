# superlite build report

projection: fixed forecast saved at lint 2026-12-09T17:40:48

                         Projected    Actual  Delta
wall-clock (min)              14.6      27.3  +12.7 (+87%)
agent cost (USD, +rework)      1.09      1.94  +0.84 (+77%)
task-minutes                  42.8       4.7  -38.1 (-89%)
agents                           3        18  +15 (+500%)
cost split: agents $0.68, rework $1.26, coordinator n/a, total $1.94
concurrency: peak 3 at once (projected 3); critical path actual T2; projected T3 (14.6 min)
model mix: sonnet 3 tasks $1.94
quality: tests 21547 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 8; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     14.0     0.5  -13.5 (-97%)    $0.377  first-time miss
T2    sonnet     14.2     1.1  -13.1 (-92%)    $0.715  first-time miss
T3    sonnet     14.6     3.2  -11.5 (-78%)    $0.845  first-time miss

takeaway: ran 87% slower than projected; cost 77% over; biggest miss T1; biggest cost miss T2 (+$0.41)
