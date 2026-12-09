# W3: process measurement, failure flags, instrumentation overhead

Docs pages carry no date; I fetched them 2026-12-09 ("current docs"). No repository code read (brief rule).

## Conclusions

- Exit accounting gives the cheapest tree CPU total. `RUSAGE_CHILDREN` and `wait4` cover terminated, waited-for descendants, and grandchildren only if each intermediate parent waited.
- Child `ru_maxrss` is the largest single child, not a tree peak. Do not sum it.
- `ru_maxrss` is KiB on Linux, bytes on macOS. On macOS it under-reports; `ri_lifetime_max_phys_footprint` is what `/usr/bin/time -l` prints as "peak memory footprint".
- A true tree peak needs sampling or Linux cgroup v2 `memory.peak`. Sampling misses short-lived children.
- macOS `proc_pid_rusage` CPU is in Mach ticks. Convert with `mach_timebase_info` (125/3 on M1).
- For a foreign pid, psutil reads current values, not a peak.
- Idle-output stall rules misfire in both directions. Use tool lifecycle events.
- Overhead: interleaved on/off runs plus an A/A run for the noise floor. I found no published default-on threshold.

## 1. Process tree totals

- **Linux exit accounting.** `RUSAGE_CHILDREN` covers children "that have terminated and been waited for", grandchildren only "if all of the intervening descendants waited". `ru_maxrss` is "the resident set size of the largest child" in KiB ([getrusage(2)](https://man7.org/linux/man-pages/man2/getrusage.2.html), current docs; [Python resource](https://docs.python.org/3/library/resource.html), current docs).
- **Misses:** detached (double-forked) children, children another process reaps, zombies, other machines. Launch the run as a child of the measurer.
- **cgroup v2.** `cpu.stat` (`usage_usec`, `user_usec`, `system_usec`) and `memory.peak` cover "the cgroup and its descendants", detached children included ([kernel docs](https://docs.kernel.org/admin-guide/cgroup-v2.html), current docs). Needs a writable cgroup; I did not check whether a user session has one.
- **`VmHWM`** is per process and marked "inaccurate" ([proc_pid_status(5)](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html), current docs).
- **macOS.** `proc_pid_rusage(pid, RUSAGE_INFO_V4)` gives `ri_lifetime_max_phys_footprint`. Jolt measured 6.90 GiB peak RSS against a 15.17 GiB footprint ([jolt PR 1963](https://github.com/a16z/jolt/pull/1963), 2026-09-29). Bun says an exited child's footprint is readable "before it is reaped", while `wait4` carries only RSS ([bun PR 42252](https://github.com/oven-sh/bun/pull/42252), 2026-09-11).
- **psutil.** `children_user` is "always 0 on Windows and macOS" ([psutil API](https://psutil.io/api/), current docs). `children(recursive=True)` loses descendants when an intermediate process vanishes (same page).
- **Max against sum.** Max over children is one process. A sum sampled at one instant is the concurrent footprint. The peak of that sum over time is a third number. Summed RSS double counts shared pages: 321 MiB summed RSS against 174 MiB PSS for headless Chromium ([async-concurrency.com](https://www.async-concurrency.com/network-io-protocol-handling/playwright-browser-automation/keeping-headless-browser-memory-bounded/), undated snippet). psutil PSS is Linux only. Hyperfine's `memory_peak_resident` is "the largest per-process peak rather than the combined total" ([hyperfine README](https://github.com/sharkdp/hyperfine), current).

## 2. Sampling against exit accounting

- **Exit:** no polling cost, exact CPU, per-process peak only.
- **Sampling:** the only tree peak without a cgroup. One test found the tree walk took "tens of milliseconds"; `memory_full_info` (USS/PSS) is slower than `memory_info` (snippet; [psutil API](https://psutil.io/api/)). Honeycomb sampled each second ([Honeycomb post](https://www.honeycomb.io/blog/optimizing-opentelemetry-python-sdk-llm-workloads), date not read). I found no standard interval.
- Catch `NoSuchProcess` and `AccessDenied` per child. Processes that start or exit between samples are missed.

## 3. Processes you did not start

`wait4` and `RUSAGE_CHILDREN` do not apply. psutil gives `cpu_times`, `memory_info` and `create_time` at read time. On macOS, `proc_pid_rusage` is reported to work for same-user pids ([gopsutil PR 2177](https://github.com/shirou/gopsutil/pull/2177), via search snippet only). CPU is cumulative since process start, so a late attach counts earlier work. A peak comes only from `ri_lifetime_max_phys_footprint` (macOS) or `VmHWM` (Linux). Key a process by pid plus `create_time`; psutil does the same against pid reuse.

## 4. Working time against waiting time

Claude Code OpenTelemetry has `active_time.total` (seconds, `type` `user` or `cli`, idle excluded), `api_request.duration_ms` and `tool_result.duration_ms`. No dedicated API/tool split exists. Sum both event types per session and cross-check against active time. Events carry `agent_id` and `parent_agent_id` ([monitoring docs](https://code.claude.com/docs/en/monitoring-usage), current docs). Parallel calls overlap, so summed durations can exceed wall time.

## 5. Crash and stall flags

- **Crash and limits:** non-zero exit or signal. mini-swe-agent exits `RepeatedFormatError` after 3 consecutive format errors and has a $3.0 cost limit ([docs snippet](https://mini-swe-agent.com/latest/usage/swebench/), date not read). SWE-agent separates cost-limit exits with and without a submission ([SWE-agent paper](https://proceedings.neurips.cc/paper_files/paper/2024/file/5a7c947568c1b1328ccc5230172e1e7c-Paper-Conference.pdf), 2024).
- **Stall:** no output for N seconds (Hermes 300 s, snippet). False positives: a 600 s watchdog killed healthy long silent tools ([RandomLabs #805](https://github.com/Userfrom1995/RandomLabs/issues/805)). The reverse: a 30 s harness heartbeat hid a hung tool ([warren #83](https://github.com/namphuongtran/warren/issues/83)). Fixes proposed: tool-start counts as liveness with a longer second threshold (propr #2735); lifecycle events as liveness (fullsend PR 6595). I did not read the issue dates.

## 6. Redundant tool calls

- **Fingerprint:** hash of tool plus normalised arguments. Investigate a repeat ratio above 0.3; near-certain loop above 0.5. The source calls these "starting points" and gives no false-positive rate ([optscale](https://optscale.ai/blog/runaway-agents-loops-drift-recursion), 2026-07-28).
- **Action plus observation:** OpenHands flags repeated identical action and observation pairs (ids ignored), repeated failing actions, monologue and A,B,A,B alternation, over the last 20 events since the latest user message ([stuck_detector.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/stuck_detector.py), current main). Threshold values were not on the page.
- **Legitimate repeats:** a repeat with a different output is not a loop. agent-loop-detector rates scattered exact repeats only as a warning (README, via snippet). Agentboxx #65 names rerun-after-edit as a false positive. Multica #10054 warns that empty outputs hash identically.

## 7. Overhead

- **Method seen:** same load with instrumentation on and off, warm-up discarded, medians, overhead as percent of baseline. An eBPF paper used 10 runs per condition ([arXiv 2505.13160](https://arxiv.org/pdf/2505.13160), 2025-05, snippet).
- **Noise floor:** A/A first. A 3-point eval rule fired on 10 of 45 identical-run comparisons ([Verne Systems](https://blog.vernesystems.com/llm-regression-noise-aa-test), date not read). One proposal requires a paired median within ±1% on five A/A jobs (rig-c/core #1636). A coding-agent paper advises at least 20 pilot runs ([arXiv 2608.13867](https://arxiv.org/pdf/2608.13867), 2026-08, snippet).
- **Magnitudes** range from 3.4% to 80% across studies with unlike setups (snippets), so none transfers. I found no accepted default-on threshold. Claude Code ships tracing and content logging off by default and states no overhead figure ([monitoring docs](https://code.claude.com/docs/en/monitoring-usage)).
- pytest-benchmark measures wall time only ([docs](https://pytest-benchmark.readthedocs.io/en/latest/usage.html)). Hyperfine reports user, system and peak resident.

## 8. Units and portability traps

- `ru_maxrss`: KiB Linux, bytes macOS (Python docs are silent).
- Mach ticks are not nanoseconds on Apple silicon: 41.7x CPU understatement if mixed up ([best.serp.co PR 364](https://github.com/serpcompany/best.serp.co/pull/364), snippet).
- `ctypes` V4 struct must be 296 bytes or the call overruns the buffer (same snippet).
- `/proc` times are clock ticks; I did not verify `SC_CLK_TCK` against a source.
- GNU time 1.7 read `ru_maxrss` as pages, 4x too high ([lkml snippet](https://lkml.iu.edu/hypermail/linux/kernel/1210.0/03883.html)).
- First `cpu_percent` call returns a meaningless 0.0 (psutil).

## Recommendations for CORE-9

1. AC3: take CPU from `wait4` or `RUSAGE_CHILDREN` for processes superlite launches; store float seconds.
2. AC3: record peak memory as per-process max (exit) and, separately, a sampled tree peak. Label which.
3. AC3: use `ri_lifetime_max_phys_footprint` on macOS; pin the ctypes struct size in a test.
4. AC3: normalise units at the reader: bytes and seconds.
5. AC3: key processes by pid plus create time so root totals do not double count.
6. AC3: define a stall as a tool lifecycle gap, not output silence.
7. AC3: define a redundant call as same tool, normalised input and same observation since the last edit.
8. AC3: report a turn-limit hit as its own status, not a crash.
9. AC7: interleaved on/off runs plus an A/A run; set the default-on bar from the A/A floor, at least 20 pilot runs.
10. AC7: keep sampling opt-in until its measured cost is under that floor.

## Mistakes others made

1. Idle watchdog reset only by stdout, killing long silent tools (RandomLabs #805).
2. Heartbeat reset the idle clock, so hung tools never tripped (warren #83).
3. Summed RSS over a tree, double counting shared pages (async-concurrency.com).
4. Used `ru_maxrss` as macOS peak, under-reporting by over 2x (jolt PR 1963).
5. Treated Mach ticks as nanoseconds (best.serp.co PR 364).
6. GNU time 1.7 treated `ru_maxrss` as pages (lkml).
7. Hashed empty tool outputs as identical, flagging loops (Multica #10054).
8. Fixed 3-point regression rule flagged 22% of A/A comparisons (Verne Systems).
