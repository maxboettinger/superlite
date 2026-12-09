# superlite build report

projection: fixed forecast saved at lint 2026-12-09T19:29:39 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              79.6     118.1  +38.5 (+48%)
agent cost (USD, +rework)      4.37     23.23  +18.86 (+432%)
task-minutes                  51.1     103.7  +52.6 (+103%)
agents                          32        62  +30 (+94%)
cost split: agents $18.76, rework $4.47, coordinator $31.42 (205 turns, context median 235.0k, peak 366.4k, 2 compactions, largest 368.9k tokens; session $36.65), coordinator per task $5.24 (target $1.00), total $54.65
concurrency: peak 3 at once (projected 10); critical path actual T3; projected T1 > T2 > T33 > T5 > T32 > T12 > T11 > T13 > T14 (79.6 min)
model mix: sonnet 6 tasks $23.23, coordinator fable $31.42
quality: tests 21145 passed, 0 failed; first-time pass 2/6 (33%); rework dispatches 17; open incidents 20

task  model      pred  actual  delta             cost
T3    sonnet      9.1    96.6  +87.5 (+964%)  $21.845  first-time miss
T8    sonnet      8.2     0.5  -7.6 (-94%)     $0.121
T7    sonnet      8.4     0.8  -7.6 (-91%)     $0.190
T29   sonnet      8.4     1.3  -7.1 (-85%)     $0.485  first-time miss
T18   sonnet      8.2     1.8  -6.3 (-78%)     $0.351  first-time miss
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 48% slower than projected; cost 432% over; biggest miss T3; biggest cost miss T3 (+$19.51)
