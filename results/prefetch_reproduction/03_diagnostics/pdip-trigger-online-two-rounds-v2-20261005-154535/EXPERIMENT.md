# Experiment record

## Identity and timing

- Experiment ID: pdip-trigger-online-two-rounds-v2-20261005-154535
- Status: `complete`
- Purpose: 统一 FDIP+PDIP baseline；两批在线比较六种 trigger 扩展 key。
- Hypothesis or question: FTQ 插入时可用上下文字段是否提高性能、预取窗口内准确率或改变 table pressure；观测标签不等于因果解释。
- Start time (ISO 8601 with timezone): 2026-10-05T15:48:22.913419+08:00
- End time (ISO 8601 with timezone): 2026-10-05T20:33:20.414080+08:00
- Replacement experiment, if rejected: none; historical baseline data excluded.

## Source and binary

- Repository branch: pdip
- Source commit: 837ae469e1e51270a66b52c4c42767c1b407068b; coordinator working changes are captured by scheduler-validation.log and frozen runtime/. Simulator source was built and verified at 3beeeb18b1; source-built.patch base is recorded in provenance.json.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/binary/gem5.fast
- Binary SHA256: b83c1b8612a987f77c9156bb98f6799fa4e4c1bb19d4a6cb24d90b6114841ac4
- Original launch root: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-rounds-v2-20261005-154535`; the executed command provenance remains in `provenance.json.launch_root`. Archived root: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535`.
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/configuration/svr-simpoint-run-x86.py and frozen configuration/util/*.py.
- Unified baseline definition: `fdip-pdip-unified-trigger-v1`; FDIP+PDIP, `unified-trigger` (T0), same FTQ insertion snapshot for lookup/training; 512x8, tag10, training25%, BTB8192/8; source-relative, timely-trigger, FEC-BTB/ideal-FEC-BTB/victim-BTB disabled. runner/analyzer import pdip_baseline.py and validate actual config.json.
- Six extensions: T0C=trigger+cause; T1a=trigger+CFI type; T1b=trigger+predicted successor; T1=T1a+predicted successor; T2=T1+previous CFI1; T3=T2+previous CFI2.
- CFI type: FTQ insertion `bpuHistory->type` (BranchType enum); successor: FTQ predicted PC, including predicted fallthrough. Never use resolved targets or retirement path fields as key. Previous CFI history survives measurement reset.
- Measurement baseline version: this experiment ID, registrable only after complete formal acceptance. New source/binary/input/interval requires a new baseline run. Reuse requires identical binary SHA256, input checksums, config and interval; extra controls never replace baseline.
- Frozen provenance: provenance.json includes 70 deduplicated kernel/disk/checkpoint/SimPoint files, input SHA256/size/mtime and immutable binary/config/runner/analyzer hashes. Source patch checksum: 7d8b8715d2a5628f672eb7fe7331ddf627c0327c194dc8bba5b2b2b7456a00aa.

## Scope and launch

- Workload/SimPoint list: frozen quick-points.csv: verilator/0; kafka.final/2; benchbase-tpcc2.no_security_features/2; tomcat.dacapo-new/1; benchbase-ycsb/3; benchbase-twitter/3; benchbase-voter/3; benchbase-smallbank/1; benchbase-tatp/0; benchbase-sibench/0; benchbase-noop/0. The historical performance columns are input-list provenance only and are not baseline data.
- Warmup instructions: 10,000,000 formal; short smoke has no warmup.
- Measurement instructions: 100,000,000 formal; 500,000 smoke.
- Per-workload timeout: 24000 seconds.
- Concurrency: --jobs 16 per config (11 workloads each); EXACTLY TWO ROUNDS: first 4 configs concurrently = 44 gem5 jobs, then 3 configs concurrently = 33 gem5 jobs. This supersedes the prior two-config cap by explicit user instruction and resume authorization. Smoke uses the same two-round scheduler (5 then 3 short jobs).
- Launch command: `env PDIP_REPO_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/runtime/util/prefetch_reproduction/run_active_seven_key.py --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535 --binary /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/binary/gem5.fast --jobs 16 --timeout 24000 --phase formal`. This is the archived replay form; the original executed launch root is preserved in `provenance.json`. Launch in background via launch-formal.sh; separate root/arm launch log, command.sh, runner.pid, status.json.
- Execution order: round1 baseline+T0C+T1a+T1b simultaneously (44 runs); only after every run passes, round2 T1+T2+T3 simultaneously (33 runs). No subdivision into pairs. A failed config stops the subsequent round; per-arm status.json records reasons. No per-event SQLite in smoke or formal.

## Statistics to validate

All PDIP fields are emitted/read from `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*` (configured CPU `board.processor.cores1.core`). Generic auxiliary counters are in the same object. Production stats fields are defined in src/mem/cache/prefetch/pdip.cc; request state machine is pdip_request_lifecycle.hh.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pdipQueueIssued / issued | measurement-core PDIP | final stats block | Packet dequeued for cache arbitration | queue-issued=accepted+dropped; issued=queue-issued |
| pdipAccepted | measurement-core PDIP | final stats block | L1I accepted this exact PDIP Request identity | accepted=timely+late+unused+inflight+resident+other-closed |
| pdipDropped | measurement-core PDIP | final stats block | L1I rejected own dequeued identity; foreign requestors ignored | same-address foreign drop cannot remove PDIP state |
| pdipAcceptedRefills | measurement-core PDIP | final stats block | Exact accepted identity found in response/MSHR serviceable targets | accepted=refills+outstanding-inflight |
| admissionTimelyUsefulPrefetches | measurement-core PDIP | final stats block | First demand hits a resident accepted refill | mutually exclusive with late/unused |
| admissionLatePrefetches | measurement-core PDIP | final stats block | Accepted refill serves first merged demand use | mark used at refill; later eviction is not unused |
| admissionUnusedPrefetches | measurement-core PDIP | final stats block | Unconsumed accepted residency explicitly evicted | warmup identities excluded |
| pdipOutstandingInflight | measurement-core PDIP | final stats block | Accepted measured identities awaiting refill at dump | lifecycle closure |
| pdipResidentUnconsumed | measurement-core PDIP | final stats block | Accepted measured resident identities awaiting first use | lifecycle closure |
| pdipOtherClosedInvalidated | measurement-core PDIP | final stats block | Unconsumed residency removed by invalidation | explicit cause only |
| pdipOtherClosedNoAllocation | measurement-core PDIP | final stats block | Refilled without cache allocation and no demand use | explicit cause only; no unexplained closure bucket |
| tableLookups / predictorHits / predictorMisses | measurement-core PDIP | final stats block | Predictor accesses/outcomes | hits+misses=lookups |
| pdipWindowHits / pdipWindowsClosed / pdipWindowsUnclosed | measurement-core PDIP | final stats block | Shared tracker hit windows | windowHits=hits; closed+unclosed=windowHits |
| trainingEvents / tableInsertions / tableReplacements / candidates | measurement-core PDIP | final stats block | Accepted table updates and pressure | replacements<=insertions<=training; issued<=candidates |
| admissionUniqueLiveTargets / admissionLiveTargetsWithMultipleTriggers / admissionLiveDuplicateTargetReferences / admissionMaxTriggersPerLiveTarget | measurement-core PDIP | final stats block | End-of-window actual live target sharing | multi-trigger live targets<=unique live targets |
| pfUseful / pfIssued | measurement-core PDIP | final stats block | Generic prefetcher useful/issued auxiliary metric | do not substitute for accepted lifecycle accuracy |
| ipc / numCycles / commitStats0.numInsts | board.processor.cores1.core | final stats block | IPC is computed from unrounded instruction/cycle counts | measurement .. measurement+64 instructions |
| fecDecodeStallCycles / finalizedFECs / criticalBlocks | measurement-core PDIP | final stats block | FEC decode stall and training population context | raw cycles/events only summed |

### Smoke validation

- Smoke command: `env PDIP_REPO_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/runtime/util/prefetch_reproduction/run_active_seven_key.py --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535 --binary /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/binary/gem5.fast --jobs 16 --timeout 24000 --phase smoke`.
- Expected completion marker: `end of short instruction test` for seven noop500K plus baseline Sibench500K, 8/8.
- Expected values, bounds, or closure relations: each run exact key, actual FDIP+PDIP/BTB8192 config, nonempty complete measurement block and all equations above; baseline across its two smoke workloads must cover nonzero accepted/refill/timely/late/unused. No formal launch before this gate.
- Smoke result and evidence: fresh 8/8 smoke passed under the new two-round coordinator; smoke/smoke-validation.csv and smoke-complete.json confirm configured instances, fields, completion markers and all closures. Baseline accepted/refill/timely/late/unused paths are nonzero. No old formal measurement reused.
- Regression command: `python3 -m unittest discover -s util/prefetch_reproduction/plots/03_diagnostics -p test_pdip_request_lifecycle.py -v`; covers same-address foreign drop, duplicate request, late+eviction, timely reuse, unused, explicit invalidation/no-allocation, reset retaining state/excluding pre-reset identities. `test_pdip_key_modes.py` compiles production key methods and checks field perturbations plus lookup/training identity. `test_active_seven_key.py` checks seven arms, config/block/closure gates, N/A and full matrix rejection.
- Build command: original verified `scons build/X86/gem5.fast -j32`; retained build-accepted.log ends `scons: done building targets.`. Simulator source and binary SHA256 match the verified build exactly; only Python scheduling changes, so no simulator rebuild is needed. New smoke/formal use the identical copied binary.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval`.
- Required nonempty files: command.sh, gem5.log, config.json, stats.txt; exactly 2 complete stats blocks (warmup and measurement), read only last block, correct CPU/PDIP instances.
- Required database integrity checks: per-event SQLite disabled; any unexpected produced SQLite must pass PRAGMA integrity_check. No per-event trace required for formal light runs.
- Required residual-process check: /proc cmdline scan identifies only runners/gem5 associated with this unique root; after completion/finalizer no runner or gem5 child remains. Other experiments are preserved.
- Required completed/total count: 77/77 formal, 8/8 smoke. Config, provenance and all request/window closures must pass for all runs.

## Analysis and outputs

- Completion-check command: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/formal --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis --quick-points /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/quick-points.csv` validates all 77 before writing metrics; inspect formal-complete.json / per-arm status.json and finalization.log. For first-batch progress use batch-one-complete.json and batch-one-raw.csv only; no partial normalized result.
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/formal --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis --quick-points /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/quick-points.csv`.
- Figure command: same analyzer command above generates PNG/PDF only after full acceptance.
- Expected per-workload tables/figures: analysis/active-seven-key-per-workload.csv; comparison.csv; outcomes.csv including accuracy/timely/pending/auxiliary ratio; table-pressure.csv; increments.csv; counter-totals.csv. PNG/PDF stems speedup, accuracy-timeliness, fec-stall, table-pressure.
- Normalization and GeoMean rule: speedup=(IPCconfig/IPCbaseline-1)*100%; baseline is unified-trigger, not old baseline. IPC=numInsts/numCycles; GeoMean of unrounded 11 workload ratios, then convert to percent. Raw events/cycles summed; no GeoMean of accuracy/counts/cycles. Speedup bars show only six extended keys, start at 0%, annotate values and short Tx definitions.
- Known limitations and `unknown_or_overlap` cases: accuracy=(timely+late)/accepted is window observation and must be read with pending/accepted; timely rate=timely/(timely+late). Zero denominator is N/A. Warmup accepted requests retain functional state but never enter measured lifecycle totals. Context labels and live sharing do not prove causal attribution. Formal event SQLite omitted.

## Final result

- Final status: complete; formal **77/77** and smoke **8/8** passed all gates.
- Completed/total: formal 77/77, smoke 8/8; failed workloads 0; retries 0; residual runner/gem5 processes 0.
- Evidence links: `final-validation.json`, `formal-complete.json`, `smoke-complete.json`, `build-accepted.log`, `binary-sha256.txt`, `provenance.json`, `frozen-inputs.json`, `source-built.patch`, `source-files-sha256.json`, `runtime/` and `configuration/`.
- Interpretation: the six extended keys have GeoMean speedups T0C −0.332%, T1a +0.002%, T1b −0.366%, T1 +0.050%, T2 −0.738%, and T3 −0.238% relative to the unified-trigger baseline. Per-workload values and all event counters remain in `analysis/`.
- Causal/performance claims and limits: speedups are measured normalized IPC results; context labels, live sharing, and counter changes do not independently establish causality. Accuracy is a window observation and must be read with pending requests.

## Two-round restart provenance

- The prior experiment remains paused with its 16/77 completion markers and partial output preserved. No runner or gem5 from it remains.
- Current user instruction: total two rounds, with first four and then three configurations concurrent; user explicitly resumed this schedule. All 77 formal runs restart in this unique new directory.
- Python scheduler/analyzer validation: 8 tests passed, including simultaneous four/three configuration launch and failure preventing round2; py_compile and git diff --check passed. Evidence: scheduler-validation.log.
- Binary remains b83c1b8612a987f77c9156bb98f6799fa4e4c1bb19d4a6cb24d90b6114841ac4. Simulator source-file hashes all match the previous verified build.
- All 70 frozen inputs are checked against prior SHA256s before launch; new frozen-inputs.json retains the verified list. Measurement baseline will be newly measured, not copied from the paused matrix.

## Acceptance before formal launch

- Python scheduling/analyzer: 8 tests passed (scheduler-validation.log), including first-round four concurrent arms, second-round three concurrent arms and failure pausing round2.
- Fresh smoke: 8/8 passed, no residual smoke processes; smoke-complete.json and smoke/smoke-validation.csv retain evidence.
- Simulator: unchanged verified binary and source hashes; 70 input SHA256s reverified. Prior 16 completed runs pass actual warmup/reset counter closure checks (prior-reset-validation.json), solely as semantic validation; no old measurements enter this matrix.

## Formal launch

- Coordinator commit: 837ae469e1e51270a66b52c4c42767c1b407068b.
- Formal start (ISO 8601 with timezone): 2026-10-05T15:52:19.539409+08:00.
- Round1: baseline/T0C/T1a/T1b concurrently, 44 runs; round2: T1/T2/T3 concurrently, 33 runs. Exactly two rounds.
- 8/8 fresh smoke passed; binary/input/config/measurement scope pinned; no prior partial result reused.

## Verified completion

- End: 2026-10-05T20:33:20.414080+08:00; formal 77/77, smoke 8/8; failures 0, retries 0.
- All completion markers, actual configs, instruction ranges and request/window closures passed.
- Residual runner/gem5: none. Per-event SQLite disabled.
- Baseline registered with binary/input/config/scope provenance.
