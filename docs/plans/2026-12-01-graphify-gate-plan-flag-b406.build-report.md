# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:09:35

                         Projected    Actual  Delta
wall-clock (min)              13.2      16.0  +2.8 (+21%)
agent cost (USD, +rework)      0.11      0.31  +0.19 (+168%)
task-minutes                  13.2      16.0  +2.8 (+21%)
agents                           1         4  +3 (+300%)
cost split: agents $0.31, rework $0.00, coordinator n/a, total $0.31
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (13.2 min)
model mix: sonnet 1 tasks $0.31
quality: tests 16446 passed, 0 failed (last full run; newer fast run: 3 passed, 0 failed); first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     13.2    16.0  +2.8 (+21%)     $0.307

takeaway: ran 21% slower than projected; cost 168% over; biggest miss T1
