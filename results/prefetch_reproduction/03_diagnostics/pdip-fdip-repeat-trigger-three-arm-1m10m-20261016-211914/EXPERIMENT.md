# Experiment record

## Identity and timing

- Experiment ID: pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914
- Status: complete (33/33 accepted; smoke4/4)
- Purpose: 实现并验证可配置的PDIP/FDIP最近发出trigger-line重复过滤；完成buf、encode、buf+encode三组固定11点。
- Hypothesis or question: 短循环重复FTQ line可能产生冗余候选及翻译。按真正getPacket发出记录最近line，后续相同line停止生成候选，FetchSquash清空；收益及代价待测。
- Start time (ISO 8601 with timezone): 2026-10-16T21:18:25.963299+08:00
- End time (ISO 8601 with timezone): 2026-10-16T21:35:28+08:00 (wrapper completion)
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: 964255f40b plus captured source/source.patch and source snapshots; unrelated worktree changes preserved
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/binary/gem5.fast
- Binary SHA256: a0d2402e5a6f02550652d56f3f77d22b13430459c4ed4263916f5874f4711c7f
- Configuration file and relevant parameters: runtime-snapshot/gem5-configs/svr-simpoint-run-x86.py; FDIP+PDIP; both repeat_trigger_filter=true in formal; 512x8/tag10/train25%; BTB8192; L1TLB64/L2TLB1536/8; PTW cache off; no SQL/FEC/ideal/victim BTB. buf=raw VA+committed buffer6/margin10; encode=event-trigger+source-relative payload60/conf2/issue-all; buf-encode combines both. ALL include Return by explicit user reply; encoding usefulness feedback off. No historical baseline reuse across rebuilt SHA.
- Build command: `/usr/bin/scons build/X86/gem5.fast -j32 PYTHON_CONFIG=/home/gb515897968/miniforge3/bin/python3.10-config`; build.log reports success.
- Implementation: independent per-prefetcher/per-thread last-issued virtual line. PDIP compares FTQ branch-exit/end line or NIP/start line, regardless of training trigger. FDIP compares each candidate VA line; spanning FTQs remain per-line. getPacket updates only current squash epoch. Filtering never cancels other targets from the same PDIP lookup. Cache rejection after emission does not roll back the record. No extra hardware latency modeled.

## Scope and launch

- Workload/SimPoint list: exactly 11 fixed points in quick-points.csv, repeated in all three arms; 33 fresh runs. Smoke=Twitter/SP3 only, four 1M short tests including buf-off.
- Warmup instructions: 1000000 per formal run, explicit reset before measurement; smoke has no separate warmup
- Measurement instructions: 10000000 per formal run; smoke 1000000 short-test instructions
- Per-workload timeout: formal3600 seconds; smoke600 seconds; outer wall timeout7200 seconds
- Concurrency: formal33, smoke4. Explicit user authorization overrides skill cap16. Outer launcher maximum raised from32 to33, preserving its existing monitoring and cleanup.
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/formal --expected-runs 33 --jobs 33 --marker 'end of SimPoint interval' --interval 15 --wall-timeout 7200 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py run --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914 --jobs 33 --timeout 3600`
- Launch ownership: user explicitly says agent may run directly; this session instruction overrides repository user-executed-only rule for this scope. Mandatory outer wrapper retained. Wrapper out=formal so smoke logs do not contaminate 33-run completion counts.

| Workload | SimPoint |
| --- | ---: |
| verilator | 0 |
| kafka.final | 2 |
| benchbase-tpcc2.no_security_features | 2 |
| tomcat.dacapo-new | 1 |
| benchbase-ycsb | 3 |
| benchbase-twitter | 3 |
| benchbase-voter | 3 |
| benchbase-smallbank | 1 |
| benchbase-tatp | 0 |
| benchbase-sibench | 0 |
| benchbase-noop | 0 |

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| repeatTriggerChecks, Passed, Suppressed | core1 L1I prefetchers0=FDIP; prefetchers1=PDIP | stats.txt, validate both blocks; report final ROI | Enabled FDIP candidate-line / PDIP FTQ lookup-line checks | checks=passed+suppressed; off all zero; enabled checks/suppressed nonzero in smoke |
| repeatTriggerUpdates, StaleIssues | same FDIP and PDIP | same | getPacket updates current epoch or rejects obsolete epoch; packet still emits | updates+staleIssues=pfIssued when enabled; zero when off |
| repeatTriggerFlushes | same FDIP and PDIP | same | FetchSquash notifications clear record unconditionally per thread | enabled nonzero; off zero; unit proves old epoch cannot restore |
| ftqInsertions, tableLookups, predictorHits, predictorMisses | core1 PDIP | same | FTQ notifications versus admitted predictor lookup | lookups=hits+misses; lookups+suppressed=FTQ insertions; enabled passed=lookups |
| prefetchMetricsV2 lifecycle and shared demand episodes | core1 FDIP, PDIP, MultiPrefetcher | same | accepted, timely, late, unused, pending, unknown, translation/PFQ stages | existing check_counts; wrapper sums nonshared child counters; denominator shared; timely FDIP+PDIP+miss+unknown=demand episodes |
| numCycles, commitStats0.numInsts, ipc | board.processor.cores1.core | final reset-based block | formal10M ROI or smoke1M short-test | exactly2 blocks formal/1 smoke; instructions within interval+100; IPC=inst/cycles |
| bufferedTriggerSelected/TimelySelected/Fallback; FEC counters | core1 PDIP | same | buffer selection and retired FEC classification | selected=timely+fallback; retired=finalized+filteredNoDecodeStall; ignoredReturns=0 |
| targetTranslationRequests, targetAddressOverflows, targetEncodingVictimEvictions; I-cache and ITLB waits | core1 PDIP / core1 L1I / CPU | final ROI | raw events and cycle context | per-point counters; no additive stall-cause attribution; range reject is pre-sampling |

### Smoke validation

- Smoke command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py smoke --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914 --jobs 4 --timeout 600`; validate `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py validate-smoke --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`
- Expected completion marker: end of short instruction test, exactly once per smoke job
- Expected values, bounds, or closure relations: 4/4 exit0, correct knobs in config.json; off counters allzero; on checks/suppressed/updates/flushes nonzero in both owners; all filter, emission epoch, lookup, FEC and metricsV2 closures pass in intended object; no SQL. Unit tests3/3 pass for no-record-on-check, per-thread flush/old-epoch rejection and all targets from one group.
- Smoke result and evidence: 4/4 fresh runs accepted, all filter/epoch/FTQ/FEC/metricsV2 closures passed; smoke-validation.json pins all raw evidence. Disabled buf-off all six counters zero on both owners; enabled suppress/update/flush nonzero. Unit passed3/3.

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval exactly once plus warmup completion/reset marker; no fatal/panic/assert/traceback; exit0 without timeout/cancellation
- Required nonempty files: stats.txt, config.json, command.json, gem5.log, exit-status.json, process.json, time.txt; exactly two complete stats blocks; correct actual configurations and emitted counters
- Required database integrity checks: no SQL enabled; reject unexpected database rather than silently treating missing DB as success
- Required residual-process check: no runner/wrapper/gem5 command referencing this root after completion; external unrelated simulations excluded
- Required completed/total count: all33/33 and smoke4/4; no aggregate before full acceptance

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/formal --follow`; then `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`
- Figure command: same analysis command generates PNG and PDF
- Expected per-workload tables/figures: analysis/per-arm.csv(33), per-point.csv(11), validation.json with source hashes; comparison.png/.pdf (all workloads, IPC GeoMean). Smoke outputs smoke-analysis/per-arm.csv and smoke-validation.json.
- Normalization and GeoMean rule: fresh same-binary filtered buf reference for three-arm comparison only; equal-weight geometric mean of per-point IPC ratios; accuracy and coverage use their own raw denominators; do not average per-workload percentages into pooled rates. NO old-SHA speedup and NO isolated 11-point filter-on/off claim because only the requested three filtered arms are measured.
- Known limitations and unknown_or_overlap cases: single run perpoint, 1M+10M diagnostic scope; no registered PTW32 baseline or weighted full-suite claim. All three include Return; encode-only uses event trigger. Prefetch ownership/lateness and wait counters are context, not causal proof. getPacket means emission into cache prefetch path, not necessarily acceptance. Filter records persist across idle cycles and stats reset, clear only on FetchSquash or new-line emission; stale old requests do not rearm. Hardware state epoch is simulator callback protection, not added predictive history.

## Final result

- Final status: complete; formal started 2026-10-16T21:20:41+08:00 and ended 2026-10-16T21:35:28+08:00; acceptance checked after exit
- Completed/total: 33/33 formal; 4/4 smoke; unit tests3/3
- Failed or retried workloads: 0 failures, 0 timeouts, 0 retries; residual runner/wrapper/gem5 processes0 (completion-process-validation.json)
- Evidence links: build.log, manifest.json, provenance.json, source/source.patch, smoke-validation.json, unit-validation.json, analysis/validation.json, completion-process-validation.json, formal/run-status.json
- Interpretation: IPC GeoMean relative to current filtered buf: encode -2.174299%, buf-encode +0.086308%. PDIP pooled accuracy buf/encode/combined=68.165945/74.681325/67.580690%; combined timely coverage=75.888243/73.767971/76.095170%. All per-point metrics in analysis/per-arm.csv and per-point.csv; plots comparison.png/.pdf.
- Causal/performance claims and limits: Three filtered strategies compared with identical binary and frozen inputs. No full-matrix filter-off control; do not infer isolated filter speedup or compare against historical different-SHA baseline. Single diagnostic sample per point; no significance claim.

## Rejected predecessor

pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-210917: four config startup failures, CLI registered after parse_args; no measurements. All processes exited; replacement uses corrected runtime, same C++ binary. Old rejected artifacts deleted after replacement record.

- Verified implementation commit: `c3d3757200d2ec6fdba7135e5804fb365a26c227`; intended feature delta only, unrelated staged entries preserved (index-preservation-validation.json).

## Archive and offline reproduction

- Final category/path: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`. Archived after all33 acceptance and zero residual processes. Original absolute paths in manifest/command/log/provenance remain unchanged execution evidence.
- Current frozen binary path: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/binary/gem5.fast` (same SHA256).
- The launch command above and formal/launch-command.sh record the exact original launch; existing outputs must never be overwritten. A fresh measurement requires a new timestamped directory and regenerated manifest.
- Current completion check: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`. Wrapper status is limited to active06_running paths; the offline validator checks all archived logs, configs, exits and stats.
- Current full offline acceptance, CSV and PNG/PDF reproduction: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`.
- Current pooled counter/rate and per-point table reproduction: `python3 util/prefetch_reproduction/plots/03_diagnostics/summarize_repeat_trigger_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`.

## User-requested existing PDIP normalization

The user explicitly requests direct comparison with the existing PDIP base, overriding the same-binary reuse condition for this descriptive comparison. Base: pdip-buffered-return-11point-1m10m-20261016-164642, event-trigger/raw VA/ignore Return, buffer and encoding off; binary SHA256 01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574. Candidate binary SHA unchanged a0d2402e5a6f02550652d56f3f77d22b13430459c4ed4263916f5874f4711c7f. Eleven baseline and33 candidate raw runs revalidated, all44 accepted; frozen workload inputs and1M+10M intervals match. Different binaries and Return policies prevent isolated filter causality. No new measurements used. The unnecessary supplemental11-point baseline was stopped at7 complete/4 cancelled and excluded, with zero residual processes.
IPC GeoMean vs existing PDIP: buf+1.444421%, encode-0.761284%, buf-encode+1.531976%. Each point and all raw context counters are in analysis/pdip-reference/workload-diagnostics.csv; plots comparison-pdip.png/.pdf; raw evidence and binary hashes in workload-diagnostics-validation.json.
Copyable offline completion/analysis/figure command: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference/code/analyze_repeat_trigger_workloads.py --candidate-root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914 --baseline-root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642 --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference`. No launch stage: this step only analyzes already-complete runs.
