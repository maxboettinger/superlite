# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:30:37

                         Projected    Actual  Delta
wall-clock (min)               1.6     115.9  +114.3 (+7066%)
agent cost (USD, +rework)      0.07      0.55  +0.48 (+715%)
task-minutes                   1.6      12.5  +10.9 (+672%)
agents                           1         5  +4 (+400%)
cost split: agents $0.39, rework $0.16, coordinator n/a, total $0.55
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (1.6 min)
model mix: sonnet 1 tasks $0.55
quality: tests 23036 passed, 2 failed (last full run; newer fast run: 126 passed, 0 failed); first-time pass 0/1 (0%); rework dispatches 1; open incidents 7

task  model      pred  actual  delta             cost
T1    sonnet      1.6    12.5  +10.9 (+672%)   $0.553  first-time miss

takeaway: ran 7066% slower than projected; cost 715% over; biggest miss T1; biggest cost miss T1 (+$0.48)
