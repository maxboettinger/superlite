# superlite build report

projection: fixed forecast saved at lint 2026-11-30T13:04:12

                         Projected    Actual  Delta
wall-clock (min)              10.8      14.6  +3.8 (+35%)
agent cost (USD, +rework)      0.35      0.94  +0.58 (+165%)
task-minutes                  15.7       3.2  -12.5 (-79%)
agents                           3         8  +5 (+167%)
cost split: agents $0.80, rework $0.14, coordinator n/a, total $0.94
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T2 (10.8 min)
model mix: sonnet 3 tasks $0.94
quality: tests 14876 passed, 0 failed (last full run; newer fast run: 57 passed, 0 failed); first-time pass 2/3 (66%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.9     0.9  -5.0 (-85%)     $0.399  first-time miss
T2    sonnet      4.9     0.7  -4.2 (-86%)     $0.143
T3    sonnet      4.9     1.7  -3.2 (-66%)     $0.395

takeaway: ran 35% slower than projected; cost 165% over; biggest miss T1
