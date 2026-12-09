- start 5d1c6b6727b9c98cb4822253c1db7b713deedb3e
Ruling: accounting_gap tolerance stays 0.02 - spike S5 measured a gap of 0.0 in five buckets with transcripts as the usage source - valid trials lose token metrics, visible as unknown_nodes
Ruling: session totals read modelUsage of the last result event per session id - result.usage leaves out in-process subagents (1,244 against 1,601 output tokens) - every trial with a subagent fails the accounting check
Ruling: [scope] T33 session transcripts added (bench_session.py), with TrialMeta.config_dir in T1, node ids and null stream output in T4, the unknown-bucket rule in T3, collect_nodes(session=) in T32 and T13, config_dir in T12 - a stream's output counts are placeholders (45 against 1,244) and no stop record names a headless root's transcript - token metrics of every headless trial stay null until the lookup is fixed
Ruling: the coordinator ran the spike counts with its own scripts - the researcher role refuses python3 (superlite issue 1756) and both research workers ended BLOCKED - none, the numbers are in docs/research/core-9/s3-s5-spike-results.md
Ruling: spike S5 used one headless run plus one resumed turn on the lead model - the resume answers S4's second question in a controlled case - about 1,800 output tokens of quota
Ruling: plan Max chars raised from 67000 to 73000 - the spike patch adds about 6,500 characters - none, the cap is advice
Ruling: sequential [chain-b52b] - T5 reads sessions through T33's collect_session, so one reader serves headless roots and fleet nodes - the chain T1, T2, T33, T5, T32, T12, T11, T13, T14 is about 80 minutes
Ruling: the spike patch got one independent check (CHK1: 1 blocker, 7 should, 5 nit) and every finding is fixed in the plan and the design - dispatched tasks freeze, so contract gaps are closed first - none
Ruling: the spike patch got a second check (CHK2 by W4: 1 blocker, 5 should, 2 nit) and every finding but one nit is fixed - tasks freeze at dispatch - cost if wrong: a contract gap reaches an implementer and costs one fixer round.
Ruling: a fleet node's in-process child has depth = the fleet node's depth plus T33's depth (CHK2 blocker) - T33 counts depth from the session root, so a worker's child would read 1 instead of 3 - cost if wrong: `Totals.depth` is off by the fleet node's depth in fleet trials.
Ruling: a bucket of `Totals.usage` is the sum of known values (lower bound, G2); the accounting gap leaves out a bucket in which an in-process node holds None - keeps `>= N (unknown_nodes K)` and `test_gap_skips_unknown_bucket` in one reading - cost if wrong: a trial with a missing root transcript nulls all token metrics instead of one bucket.
Ruling: the T32 join by shared message id applies only to a node whose id no stream node has and only to a stream node below the root - else a child's transcript that shares an id with the root's stream would be renamed to the root - cost if wrong: one subagent appears as two nodes.
Ruling: no third check pass on the plan patch - the eight CHK2 fixes are single sentences; T5 and T32 get a package reviewer at commit - cost if wrong: one fixer round on T5, T32 or T33.
Ruling: Max chars raised to 78000 (advice-only cap) - the session collector and its rules added about 9,000 chars - cost if wrong: larger briefs for the tasks that read the shared header.
- unblocked: dispatched T1 T6 T8 T10 at 19:29:49; waiting on fixes: none
Ruling: the plan's Read first line names the design file instead of the words 'the spec sections your task covers' - build_prime turned the words into a path that does not exist - cost if wrong: each fresh worker reads the design once (about 16k tokens)
- Hold T31: docs/tools.md is owned by open runs B532 and B534; T31 stays draft
- tests fast passed=0 failed=1 skipped=0 seconds=0.5
- tests fast passed=6 failed=0 skipped=0 seconds=0.2
- tests fast passed=0 failed=1 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=6 failed=0 skipped=0 seconds=1.0
- tests fast passed=11 failed=1 skipped=0 seconds=0.2
- tests fast passed=6 failed=0 skipped=0 seconds=0.9
- tests fast passed=11 failed=1 skipped=0 seconds=0.1
- tests fast passed=12 failed=0 skipped=0 seconds=0.2
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- commit T1 b78fa74bdf records and scoring
- commit T6 fa5219685f process collector
- commit T8 a386762b45 static context sizes
- commit T10 86439dd272 event view and task loader
- tests fast passed=3 failed=3 skipped=0 seconds=0.2
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=0 failed=1 skipped=0 seconds=0.1
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- tests fast passed=3 failed=3 skipped=0 seconds=0.5
- tests fast passed=15 failed=1 skipped=0 seconds=2.2
- tests fast passed=6 failed=0 skipped=0 seconds=0.8
- tests fast passed=8 failed=0 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=6 failed=0 skipped=0 seconds=0.8
- tests fast passed=6 failed=0 skipped=0 seconds=0.6
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=15 failed=1 skipped=0 seconds=2.3
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=15 failed=1 skipped=0 seconds=2.7
- tests fast passed=8 failed=0 skipped=0 seconds=0.1
- tests fast passed=9 failed=0 skipped=0 seconds=1.2
- tests fast passed=12 failed=0 skipped=0 seconds=0.2
- tests fast passed=16 failed=0 skipped=0 seconds=3.2
- tests fast passed=18 failed=0 skipped=0 seconds=1.0
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=1 failed=13 skipped=0 seconds=0.1
- tests fast passed=6 failed=0 skipped=0 seconds=0.1
- tests fast passed=6 failed=0 skipped=0 seconds=0.2
- tests fast passed=47 failed=0 skipped=0 seconds=0.2
- tests fast passed=47 failed=0 skipped=0 seconds=0.2
- commit T2 a50048fd9c usage parser
- commit T3 de7f649676 roll-up
- commit T7 a71c27e24f metric register and weights
- commit T9 00f9b54279 offline capabilities 4, 8, 12
- commit T15 57f86fea80 route-build
- commit T16 a99ffc0ad0 route-trivial
- commit T17 7e080e6af6 brainstorm-batch
- commit T18 86616c5a63 plan-lint
- commit T19 6bc0fd5131 debug-root
- commit T20 6987e789f7 delegate-research
- commit T21 d3b4a6504c tdd
- commit T22 ccd11f64bb review-fix
- commit T23 3714d3852f fleet-exec
- commit T24 5f1a51d78c nested-delegation
- commit T8 0d063c858e static context sizes
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=10 failed=0 skipped=0 seconds=0.2
- tests fast passed=0 failed=1 skipped=0 seconds=0.1
- tests fast passed=10 failed=0 skipped=0 seconds=0.2
- tests fast passed=10 failed=0 skipped=0 seconds=0.2
- tests fast passed=7 failed=0 skipped=0 seconds=0.1
- tests fast passed=10 failed=2 skipped=0 seconds=0.1
- tests fast passed=11 failed=1 skipped=0 seconds=0.2
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=12 failed=0 skipped=0 seconds=0.1
- tests fast passed=12 failed=0 skipped=0 seconds=0.1
- tests fast passed=13 failed=0 skipped=0 seconds=0.2
- tests fast passed=13 failed=0 skipped=0 seconds=0.2
- tests fast passed=13 failed=0 skipped=0 seconds=0.2
- tests fast passed=25 failed=0 skipped=0 seconds=0.3
- tests fast passed=11 failed=0 skipped=0 seconds=0.8
- tests fast passed=48 failed=0 skipped=0 seconds=0.2
Ruling: a task's check may take a fifth parameter transcripts (node id to transcript text); T5 gains transcript_paths and T32 passes it - design section 4 reads the lead's and the worker's transcripts for C1, C2, C5 and C6, and the planned four-parameter check gave no way to them - cost if wrong: one unused parameter.
Ruling: one task.json shape for the ten task folders (id, version, capability, tier, checkpoints, required, decision_keys, allowed_tools as a list, max_turns, time_limit_s, fleet), tiers as design section 6 - the plan fixed only four fields and the implementers chose three shapes; tdd and review-fix sat in the light tier - cost if wrong: one reviewer round on ten small files.
Ruling: handoffs counts the non-root nodes that received a handoff (T3) - the node record has handoff_in_chars and no count field, and T1 is committed - cost if wrong: a lead that sends a worker three messages counts as one handoff.
Ruling: plan-lint's fixture cannot ship a file under start/.superlite (git ignores the folder); its reviewer moves the test command to a setup.py or to project files, and T12 keeps what setup.py wrote there - cost if wrong: P3 of capability 3 fails on every plan.
- tests fast passed=7 failed=1 skipped=0 seconds=0.7
- tests fast passed=22 failed=0 skipped=0 seconds=3.6
- tests fast passed=38 failed=0 skipped=0 seconds=1.2
- tests fast passed=36 failed=0 skipped=0 seconds=2.4
- tests fast passed=22 failed=0 skipped=0 seconds=3.8
- tests fast passed=22 failed=0 skipped=0 seconds=4.0
- tests fast passed=22 failed=0 skipped=0 seconds=3.6
- tests fast passed=22 failed=0 skipped=0 seconds=3.6
- tests fast passed=22 failed=0 skipped=0 seconds=3.6
- tests fast passed=22 failed=0 skipped=0 seconds=3.7
- commit T4 c63cbb2d2b stream collector and flags
- commit T33 c23f69f6ed session transcripts
- commit T25 3b55ad1591 report
- commit T27 99d70a7924 baseline record and comparison
- commit T2 1a27a8a56a usage parser
- commit T15 e59d467a32 route-build
- commit T16 ff8629b567 route-trivial
- commit T17 8442a7f07c brainstorm-batch
- commit T18 3ab92a244a plan-lint
- commit T19 c66669f34a debug-root
- commit T20 0721de4c65 delegate-research
- commit T21 8a3849baad tdd
- commit T22 94123dede2 review-fix
- commit T23 5843704297 fleet-exec
- commit T24 4172480eb0 nested-delegation
- tests fast passed=20 failed=0 skipped=0 seconds=0.2
- tests fast passed=26 failed=0 skipped=0 seconds=0.6
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
Ruling: weights.json holds the ratios of config/models.json with Sonnet fresh input as 1.0, under each model's id and its alias, written by a fixer (F-T7-1) because the coordinator may not write a task's file - the repo's own table is the one price source in the checkout; transcripts name full ids and fleet records may name aliases - cost if wrong: weighted_tokens shifts by a constant factor per model; baseline and candidate read the same file, so alarm A2 compares like with like.
- tests fast passed=5 failed=2 skipped=0 seconds=0.2
- tests fast passed=12 failed=0 skipped=0 seconds=0.2
- tests fast passed=32 failed=0 skipped=0 seconds=0.1
- commit T7 415ed4711b metric register and weights
- tests fast passed=0 failed=30 skipped=0 seconds=0.4
- tests fast passed=12 failed=0 skipped=0 seconds=0.2
- tests fast passed=28 failed=2 skipped=0 seconds=0.2
- tests fast passed=30 failed=0 skipped=0 seconds=0.3
Ruling: fleet node ids from a lead's folder are qualified as <lead id>/<worker id> (T5 review note), T12 passes only the root's run folder and T32 sets the stream root as parent of top-level fleet nodes - every state folder counts its worker ids from W1, so the lead and its first worker collided - cost if wrong: one reviewer round on T5.
Ruling: unknown_nodes above 0 makes only the token metrics unusable for A2; work time is still compared (T26) - design section 7 says "for the metric compared" - cost if wrong: an A2 alarm on work time for a trial whose token usage is unknown.
- commit T5 fefe07c214 transcript and ledger collector
- commit T26 f23d3d3c7b gate verdicts
- commit T4 7c4ec2430c stream collector and flags
- commit T33 e528fe1fa8 session transcripts
- tests fast passed=31 failed=0 skipped=0 seconds=0.8
- tests fast passed=13 failed=0 skipped=0 seconds=0.3
- tests fast passed=0 failed=29 skipped=0 seconds=0.7
- tests fast passed=29 failed=0 skipped=0 seconds=2.9
- commit T32 612c574b45 trial assembly
- commit T5 f30016d9f1 transcript and ledger collector
- commit T26 54f24432e1 gate verdicts
- tests fast passed=29 failed=0 skipped=0 seconds=3.5
- tests fast passed=16 failed=1 skipped=0 seconds=4.1
- tests fast passed=17 failed=0 skipped=0 seconds=3.7
- tests fast passed=15 failed=2 skipped=0 seconds=3.7
- tests fast passed=16 failed=1 skipped=0 seconds=3.8
- tests fast passed=17 failed=0 skipped=0 seconds=3.8
- commit T12 1361bd41e6 trial launch in a sealed copy
- tests fast passed=17 failed=0 skipped=0 seconds=3.8
- tests fast passed=17 failed=1 skipped=0 seconds=5.0
- tests fast passed=18 failed=0 skipped=0 seconds=5.2
- tests fast passed=0 failed=1 skipped=0 seconds=0.2
- tests fast passed=15 failed=5 skipped=0 seconds=0.6
- tests fast passed=15 failed=5 skipped=0 seconds=0.6
- tests fast passed=20 failed=0 skipped=0 seconds=0.8
- commit T11 dba3e55d51 run loop, lock and resume
- commit T12 706482f4aa trial launch in a sealed copy
- tests fast passed=12 failed=1 skipped=0 seconds=1.1
- tests fast passed=13 failed=0 skipped=0 seconds=2.4
- tests fast passed=20 failed=0 skipped=0 seconds=2.9
- tests fast passed=13 failed=0 skipped=0 seconds=1.0
- tests fast passed=13 failed=0 skipped=0 seconds=1.2
- tests fast passed=13 failed=0 skipped=0 seconds=0.6
- commit T13 f271942121 sl bench command
- commit T29 a771093856 score for optimisation sessions
- tests fast passed=1 failed=0 skipped=0 seconds=0.0
- tests fast passed=21 failed=0 skipped=0 seconds=0.9
- tests fast passed=14 failed=0 skipped=0 seconds=0.3
- tests fast passed=66 failed=2 skipped=0 seconds=19.2
- tests fast passed=68 failed=0 skipped=0 seconds=22.2
- tests fast passed=8 failed=0 skipped=0 seconds=3.3
- commit T14 d07434f92a bench test layer
- commit T28 e564060212 release step
- commit T30 b433cc3dec optimisation session page
- commit T13 b3dbd848a4 sl bench command
- tests fast passed=78 failed=0 skipped=0 seconds=39.5
- tests fast passed=76 failed=0 skipped=0 seconds=16.8
- Ruling: finding ec74d08b66 skills/subagent-driven-development/scripts/fleet.py:13 dismissed - deferred: fleet.py is fleet spawning code the plan forbids to edit, and open run B534 edits it; the usage line gets bench in a follow-up
Ruling: the stale layer list in the fleet skill text (fleet.md:34) is fixed under T14; the same list in fleet.py's usage docstring is deferred - the plan forbids edits to fleet spawning code and open run B534 edits that file - cost if wrong: fleet.py's usage text omits the bench layer until a follow-up.
- tests fast passed=8 failed=1 skipped=0 seconds=0.7
- tests fast passed=9 failed=0 skipped=0 seconds=0.5
- Ruling: T14 also commits skills/subagent-driven-development/fleet.md - final-review fix outside every Owns
- commit T14 94b67b9d22 bench test layer
- commit T27 fca5a7ba11 baseline record and comparison
- Ruling: T27 also commits bench/capabilities/baseline.json - static baseline recorded by the coordinator step sl bench baseline record --static; no task owns the file
- tests full passed=21100 failed=5 skipped=13 seconds=364.2
Ruling: four probe failure groups dismissed as no defect - probe_run called the plan's probe entries at the first commit, before T2 existed, and each crash is that ImportError; the latest probe run has 0 failures - cost if wrong: none, the probes run again at every commit. The fifth group (RecursionError in bench_usage.py on a deeply nested line) was a real defect that the T2 reviewer fixed with a test; its dismissal is withdrawn so a later probe run reports it again.
- tests fast passed=14 failed=1 skipped=0 seconds=0.5
- tests fast passed=14 failed=1 skipped=0 seconds=0.4
- tests fast passed=19 failed=0 skipped=0 seconds=6.6
- tests fast passed=15 failed=0 skipped=0 seconds=0.4
- commit T12 cda951f7ed trial launch in a sealed copy
- commit T13 03bc3d79bb sl bench command
- tests fast passed=14 failed=3 skipped=0 seconds=0.6
- tests fast passed=14 failed=0 skipped=0 seconds=0.6
- tests fast passed=71 failed=0 skipped=0 seconds=4.0
- commit T4 b9ffcbc237 stream collector and flags
Ruling: the three failed checkpoints of the first light run (B3, R2, R3) are check defects, not model behaviour (research LR1, .superlite/briefs/light-run-1-verdicts-result.md), and one fixer repairs the class - checks classified absolute paths, and every trial workspace lies under a folder named .superlite; R2 penalised TDD after brainstorming; B3 matched a literal key - cost if wrong: a check that is too lenient; each fix carries a failing case that must still fail.
Ruling: node times are epoch ms in every collector (F-T4-1, F-T5-1) and the stream root's launch is headless (F-T4-2) - the live run showed work_s 0.04 for a 37 s trial - cost if wrong: none, design section 2 names the unit.
- tests fast passed=111 failed=12 skipped=0 seconds=7.8
- tests fast passed=680 failed=1 skipped=0 seconds=47.5
- tests fast passed=12 failed=0 skipped=0 seconds=0.1
- commit T10 e7f5e8fe77 event view and task loader
- commit T15 7ae7bc717b route-build
- commit T16 8855cd8d38 route-trivial
- commit T17 87bdfc33db brainstorm-batch
- commit T18 551df6d998 plan-lint
- commit T19 d2e502dbfe debug-root
- commit T20 4facb5876e delegate-research
- commit T22 19958fe127 review-fix
- commit T23 dff18ef49f fleet-exec
- commit T24 b4cf240c7e nested-delegation
- commit T21 20d3fc35b5 tdd
Ruling: this run's test-cmd.json names bench as an import root - scripts/bench.py now shadows the bench folder in commit_task's import check, which failed T21 (tdd/checks.py) - cost if wrong: none for the product; later runs in this repository that touch an identifier-named file under bench/ need the same root.
- tests full passed=21121 failed=0 skipped=13 seconds=206.6
- tests fast passed=10 failed=1 skipped=0 seconds=0.2
- tests fast passed=8 failed=1 skipped=0 seconds=0.2
- tests fast passed=10 failed=1 skipped=0 seconds=0.1
- tests fast passed=11 failed=0 skipped=0 seconds=0.1
- tests fast passed=9 failed=0 skipped=0 seconds=0.2
- commit T15 f3e6bece44 route-build
- commit T29 f809e0cd44 score for optimisation sessions
Ruling: an annotation dict[str, Any] meets a planned dict in a Produces line (8 contract mismatches on seams T10-T15, T10-T18, T3-T25, T27-T26, T32-T12, T11-T13) - same type at run time, and ty needs the parameterised form - cost if wrong: none at run time; the contract check keeps listing 8 mismatches for this plan.
Ruling: FR1 findings on plan-lint seams and probe crashes are stale, no fix - seam T1-T18 and T1-T9 pass on a re-run, T10-T18 fails only on the accepted annotation, and a probe rerun gives 66 probes with 0 failure groups (#1766) - cost if wrong: none, the full suite is green with these tests in it.
- Ruling: finding 4145e66774 tests/bench/test_cap_plan_lint.py:42 dismissed - stale: seam T1-T18 passes on a re-run, T10-T18 fails only on the accepted dict annotation; the fixture goes through git plus setup.py since the T18 review
- Ruling: finding c043e06065 .superlite/probes/adapter.py:21 dismissed - stale: probe rerun gives 66 probes, 0 failure groups; the ImportError came from a probe run before the module existed (#1766)
- Ruling: finding daa740d7e7 skills/subagent-driven-development/scripts/bench_baseline.py:168 dismissed - accepted by ruling: an annotation dict[str, Any] meets a planned dict in a Produces line
Ruling: correction of the ruling above on stale seams - seam T1-T9 does not pass: 1 of 6 T9 tests fails under SUPERLITE_REAL=1 on a re-run, so it goes to fixer F-T9-1 - I wrote the earlier line before I read the re-run - cost if wrong: none.
- tests fast passed=6 failed=0 skipped=0 seconds=0.6
- tests fast passed=6 failed=1 skipped=0 seconds=0.8
- tests fast passed=37 failed=1 skipped=0 seconds=0.9
- tests fast passed=38 failed=0 skipped=0 seconds=0.8
- commit T9 2513b8f0a8 offline capabilities 4, 8, 12
Ruling: gate and baseline record refuse (exit 3) a run stamped dirty and a picked trial whose stamp is dirty or names another plugin revision than its manifest - design section 7 asks for a clean tree at the release HEAD, and the SHA alone stays equal after edits are reverted (second opinion sol-2, confirmed by research) - cost if wrong: a release run started on a dirty tree has to run again; score and baseline record --static are unchanged.
Ruling: the bench step of release runs the launcher of --root - bench.py takes its checkout from its own folder, so the launcher of another checkout would gate that one (sol-3) - cost if wrong: release --root on a checkout without sl bench fails at the bench step.
Ruling: a trial folder that exists when a trial starts is cleared, and fleet cleanup runs before the folder of a successful trial is deleted (sol-4, sol-5) - a folder without a ledger row belongs to an interrupted attempt - cost if wrong: the stream of an interrupted attempt is gone after a resume.
Ruling: bench_ledger also reads the archived stop records of a lead run, tdd counts a result only from a run_tests call in both output forms, fleet-exec F3 ignores untracked run files and needs both product files in HEAD (sol-6, sol-7, sol-8) - confirmed from code only, the three heavy tasks have not run live - cost if wrong: the first heavy run shows it.
Ruling: brainstorm-batch counts a numbered line with a question mark anywhere and a bulleted Ruling line - research on light run 2 found B1 to B3 false although the model asked one batch of 3 questions - cost if wrong: a numbered list of statements that quotes a question counts as a batch.
- tests fast passed=13 failed=3 skipped=0 seconds=0.2
- tests fast passed=12 failed=3 skipped=0 seconds=0.2
- tests fast passed=12 failed=3 skipped=0 seconds=1.7
- tests fast passed=11 failed=9 skipped=0 seconds=4.3
- tests fast passed=44 failed=6 skipped=0 seconds=0.5
- tests fast passed=15 failed=2 skipped=0 seconds=0.4
- tests fast passed=13 failed=3 skipped=0 seconds=0.2
- tests fast passed=19 failed=2 skipped=0 seconds=7.9
- tests fast passed=16 failed=0 skipped=0 seconds=0.3
- tests fast passed=15 failed=0 skipped=0 seconds=0.1
- commit T17 6c316664a2 brainstorm-batch
- tests fast passed=68 failed=0 skipped=0 seconds=12.6
- tests fast passed=21 failed=0 skipped=0 seconds=8.2
- tests fast passed=15 failed=0 skipped=0 seconds=1.9
- tests fast passed=17 failed=0 skipped=0 seconds=0.3
- commit T28 57592553de release step
- tests fast passed=50 failed=0 skipped=0 seconds=0.5
- commit T12 173af8fb8c trial launch in a sealed copy
- commit T23 4ad8e0b74b fleet-exec
- commit T21 505a3a274d tdd
- commit T27 90df146112 baseline record and comparison
- commit T26 83278a7cd0 gate verdicts
- tests fast passed=17 failed=0 skipped=0 seconds=0.7
- commit T5 5f3d1d1be8 transcript and ledger collector
- commit T23 e96b71d50f fleet-exec
- tests full passed=21145 failed=0 skipped=13 seconds=205.0
