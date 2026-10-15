# Experiment record

## Identity and timing

- Experiment ID: pdip-event-trigger-fixed-smoke-20261015-175628
- Status: PASS: build, six unit checks, and both bounded smoke runs accepted; no formal experiment.
- Purpose: 验证 PDIP v3 event-trigger training，FTQ lookup 保持原地址选择。
- Hypothesis or question: 训练 row 绑定 applied redirect / 插入时最近已提交 taken branch，而不是下游 FEC FTQ；后续源 line lookup 可读到该 row。
- Start time (ISO 8601 with timezone): 2026-10-15T17:56:28.089461+08:00
- End time: 2026-10-15T18:04:49.231604+08:00
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip
- Source commit: fb46cb49dfe8bf8c5c829dba5ff79f81916462a7 plus existing dirty source and task-only patch (to be retained).
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/binary/gem5.fast (isolated build; shared build binary unchanged).
- Binary SHA256: 136b3260a02ac5aeb6a9e6142bc021ca551f79188da1bb1c3e15914abc03eca3
- Configuration: gem5-configs/svr-simpoint-run-x86.py; event_trigger_training=true; unified-trigger; rawVA; 512x8/tag10/train25%; primary BTB8192; physical page-table MMUCache32KiB; buffered/timely/position/encoding/feedback/FEC-BTB/ideal/victim disabled. TLB and walker unchanged.
- Semantic version: fdip-pdip-event-trigger-raw-va-ptw32-v3. Historical raw-va-ftq-v2 profile retained.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter / SimPoint3; bounded smoke only.
- Warmup instructions: 0 explicit ROI warmup; restored checkpoint and immediate short instruction test.
- Measurement instructions: --test-insts 1000000; validation only, no performance comparison.
- Per-workload timeout: 600 seconds.
- Concurrency: 1 (on/off sequential for deterministic observation check).
- Launch command (smoke is exempt from formal wrapper):
```sh
timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-on /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/configuration/gem5-configs/svr-simpoint-run-x86.py --workload benchbase-twitter --sid 3 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-virtual-targets --no-pdip-target-encoding-usefulness-feedback --ptw-cache-size 32KiB --pdip-key-mode unified-trigger --btb-entries 8192 --l2-rp lru --pdip --test-insts 1000000 --mshr-trace-db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-on/mshr --pdip-event-trigger-training --pdip-debug-db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-on/pdip.sqlite > /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-on.log 2>&1
timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-off /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/configuration/gem5-configs/svr-simpoint-run-x86.py --workload benchbase-twitter --sid 3 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-virtual-targets --no-pdip-target-encoding-usefulness-feedback --ptw-cache-size 32KiB --pdip-key-mode unified-trigger --btb-entries 8192 --l2-rp lru --pdip --test-insts 1000000 --pdip-event-trigger-training > /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-off.log 2>&1
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| lookup key, FTQ addresses | per-core PDIP; measurement board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | pdip.sqlite key_semantics_events | actual issueTargets argument and dynamic FTQ | one lookup per FTQ; aligns to FTQ start/end; count equals tableLookups |
| event_trigger_pc/line, cause/valid, source branch/FTQ/key/tick | same | key_semantics_events | immutable chosen source snapshot with squash validity | line=PC aligned64; source query verified by explicit FTQ id; valid event_tick<=insertion lookup tick; no tick-nearest joins |
| training_key/target,eligible,sampled,trained | same | key_semantics_events action=fec | actual train arguments and return; target FEC request VA line | eligible key=event line; key may differ from downstream FTQ key; trained<=sampled<=eligible; FEC count equals finalizedFECs; eligible count equals criticalBlocks; trained count equals trainingEvents |
| MSHR trigger and separate issue event fields | per-core L1I MSHR DB | requests,pdip_key_context | trigger retains lookup key; event is issuing FTQ context, not historical creator of row | request FK; context lookup key=PDIP request trigger; compare exact core/tid/FTQ to lookup events |
| PDIP lifecycle/closure | measurement core final stats block | prefetchMetricsV2 | admission/usefulness accounting | existing validate_mshr_trace and metrics V2 validators |
| observation on/off | all simulation counters | stats.txt | debug DB must not alter simulated behavior | all numeric counters equal excluding host cost/rate/time |

### Smoke validation

- Smoke command: exact commands above; immutable argv in smoke-commands.json.
- Expected completion marker: end of short instruction test exactly once; exit0; no panic/fatal.
- Expected values: nonzero valid sources, eligible/sample/trained, trained row later queried and issues requests, source mismatches remain explicit. No guarantee every source was queried under its event key.
- Helper tests: python3 util/prefetch_reproduction/plots/03_diagnostics/test_pdip_key_modes.py; production C++ keys compiled and tested, historical mode + event snapshot/squash/invalid/future cases.
- Smoke result and evidence: PASS; analysis/validation.json, per-core.csv, per-workload.csv, status.png/pdf. All 8957 non-host numeric simulated counters match DB off.

## Formal acceptance gate

- Formal experiment: not launched; no formal matrix is part of this source-fix request. User-executed wrapper required for any later formal run.
- Required smoke files: config.json,arm.log,stats.txt,pdip.sqlite.coreN,MSHR core SQLite,validation.json,CSV/plot.
- Required SQLite checks: integrity_check=ok,foreign_key_check empty,exit boundary,stage/lifetime/stats closure.
- Required residual-process check: no gem5 process using this output root after completion.
- Required completed/total: 2/2 bounded on/off smoke runs; unit+build separately recorded.

## Analysis and outputs

- Completion-check command: inspect twitter-on.log/twitter-off.log for unique short-test marker and recorded exit code in each arm/exit-status.json.
- Analysis/CSV command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_event_trigger.py --job /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-on --control /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-off --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-fixed-smoke-20261015-175628/analysis
- Figure command: same analyzer produces per-workload validation CSV and completion/status PNG/PDF.
- Normalization and GeoMean rule: not applicable to semantic smoke; no performance or causal claim.
- Known limits: last-taken is last committed at FTQ insertion; applied redirects use retained 24-FTQ window; source key mismatch does not suppress learning and does not imply queryability; finite10-bit tags permit aliases. Issue event context is distinct from historic training source. No claim of source event being immediate dynamic predecessor.

## Final result

- Final status: PASS (semantic smoke only).
- Completed/total: 2/2.
- Failures/retries/residuals: 0 failures, 0 retries in this replacement; no residual gem5 processes (process-check.json). Initial rejected run is separate and excluded.

### Accepted evidence

Measurement instance `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`: 1,079,666 lookup rows = tableLookups = hits+misses; 6,389 FEC rows = finalizedFECs; 1,619 eligible = criticalBlocks; 408 sampled, 408 trained = trainingEvents. 1,542 eligible events used a different key from the downstream FTQ lookup key. 951 valid FEC source queries used another key; source identity/tick joins have zero mismatches or missing source records. 353 training events had a later same-key query. 141,554 PDIP request contexts match their exact dynamic lookup snapshot and have an earlier same-key/base-target training observation; this is address/time evidence, not causal table-row provenance.

All three PDIP and all three MSHR DBs passed integrity and FK checks. Core1 MSHR lifetime/owner/slot and six DB/stat comparisons passed, with 83,828 allocations = 83,828 retired and no pending allocations. No performance, speedup, or causality claim is made.

Build: isolated SCons `-j16`, exit0; build.log. Key/history C++ regression suite: 5 PASS, request lifecycle: 1 PASS; staged task-only production keys also passed. Python compile and task diff checks passed. Full build/smoke used the recorded dirty worktree; task-only patch excludes unrelated changes, which remain in the worktree.

The initial rejected smoke was caused by an existing debug-only request-owned FEC path. In v3 event mode, canonical miss lifetime and correct-path request confirmation now run with or without the observer; historical event=false behavior remains selectable. `key_semantics_events` clears on statistics reset; functional event snapshots remain.

- Final artifact location: /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628; original 06_running path is retained as a symlink so frozen config DB paths and exact launch commands remain valid. No output was moved while a runner or gem5 used it.
