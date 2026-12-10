# superlite build report

projection: fixed forecast saved at lint 2026-12-10T09:53:44 (plan edited since); partial forecast: 4 of 5 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      73.5  n/a
agent cost (USD, +rework)      2.58      4.16  +1.58 (+61%)
task-minutes                  40.3      12.6  -27.7 (-69%)
agents                         n/a        18  n/a
cost split: agents $3.03, rework $1.47, coordinator n/a, total $4.49
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T2 > T4 (31.0 min)
model mix: haiku 1 tasks $0.01, opus 1 tasks $2.15, sonnet 3 tasks $2.33
quality: tests 22968 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 5; open incidents 1

task  model      pred  actual  delta             cost
T3    haiku       9.3     1.3  -8.0 (-86%)     $0.014
T4    sonnet      9.3     1.5  -7.8 (-83%)     $0.146
T1    sonnet     10.6     3.1  -7.5 (-70%)     $1.841
T2    opus       11.1     6.6  -4.4 (-40%)     $2.155
T5    sonnet      n/a     1.2  n/a             $0.339

takeaway: partial forecast 4 of 5; cost 61% over; biggest miss T3; biggest cost miss T1 (+$1.40)
