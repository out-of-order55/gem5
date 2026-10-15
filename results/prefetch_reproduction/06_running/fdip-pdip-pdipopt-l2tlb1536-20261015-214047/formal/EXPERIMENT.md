# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: fdip-pdip-pdipopt-l2tlb1536-20261015-214047
- Status: planned; smoke6/6 validated; formal not launched
- Purpose: Compare FDIP, event-trigger raw-VA PDIP and original buffered/encoded PDIP-OPT under the same optional L2 TLB; retain existing PTW32KiB without tuning.
- Hypothesis or question: Measure the bundled three-arm behavior with a shared L2 TLB. OPT and event-trigger are mutually exclusive training modes; this is not single-factor attribution.
- Start time (ISO 8601 with timezone): 2026-10-15T21:40:47+08:00 (preparation; formal actual launch recorded by wrapper)
- End time (ISO 8601 with timezone): not started
- Replacement experiment, if rejected: new 3-arm L2 comparison; previous single-arm preparation remains unlaunched and is not used

## Source and binary

- Repository branch: pdip
- Source commit: e236a8b3034fa40ed4f2815af0b45ff932213403; preserved dirty sources; frozen runtime/config. Binary matches completed x86-l2-tlb-smoke-v3-20261015-2102; complete build source provenance remains with that smoke.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/binary/gem5.fast
- Binary SHA256: 5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/configuration/svr-simpoint-run-x86.py; all arms L2TLB1536/8cycle, L1I/D64, PTW32KiB inherited, BTB8192; no SQL/FEC/victim/monitor. PDIP raw-VA event-trigger unified-trigger 512x8/tag10/train25%; OPT buffered6/margin10 + source-relative60/conf2 + feedback, event-trigger off.

## Scope and launch

- Workload/SimPoint list: inputs/quick-points.csv; verilator0,kafka2,tpcc2:2,tomcat1,ycsb3,twitter3,voter3,smallbank1,tatp0,sibench0,noop0; 11 x3=33
- Warmup instructions: 10000000 formal;100000 smoke-reset
- Measurement instructions: 100000000 formal;1000000 short smoke;100000 smoke-reset
- Per-workload timeout: 24000s formal;600s smoke;86400s wrapper
- Concurrency: 16 shared workers total across all arms;3 workers for correctness smoke
- Launch command: /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/formal --expected-runs 33 --jobs 16 --interval 30 --wall-timeout 86400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047 --action formal --jobs 16

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| IPC/numCycles | board.processor.cores1.core | final complete stats block | measured throughput | IPC=numInsts/numCycles;100M ROI |
| prefetchMetricsV2 and PDIP counters | actual L1I Multi and children | both complete blocks | request lifecycle/translation/buffer | V2 lifecycle/Multi/source/cohort closures |
| l2Lookups/l2Hits/l2Misses/l2Refills | all core ITLB/DTLB and shared l2 | both complete blocks | shared L2 lookups and refills | lookups=hits+misses;refills=hits;L2 mode totals match roots |
| MMUCache overallAccesses/Hits/Misses | all mmucaches | both blocks | existing physical page-table data cache | accesses=hits+misses;capacity32768 |

### Smoke validation

- Smoke command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047 --action smoke --jobs 3; python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047 --action smoke-reset --jobs 3; python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047 --action validate-smoke --jobs 3
- Expected completion marker: end of SimPoint interval; short smoke uses end of short instruction test
- Expected values, bounds, or closure relations: actual configs + ROI; V2 candidate/translation/PFQ/accepted closures and Multi sums; PDIP buffer/cohort/source checks; L1 l2Lookups=l2Hits+l2Misses and l2Refills=l2Hits; L2 mode accesses/misses=sum root counts; MMU accesses=hits+misses
- Smoke result and evidence: PASS6/6; smoke-validation/validation.json ready=true; actual configs/ROI/V2/Multi/PDIP/buffer/MMU/L2 closure passed. Frozen binary and all raw smoke hashes checked before formal launch.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval and one warmup marker;exit0;no fatal/panic/assert/timeout
- Required nonempty files: each config.json,stats.txt,gem5.log,command.json,exit-status.json;wrapper run-status.json,launcher.log,progress.log,launch-command.sh
- Required database integrity checks: SQLite disabled; reject unexpected SQLite files
- Required residual-process check: no wrapper/runner/time/gem5 belonging to this directory
- Required completed/total count: 33/33 formal and6/6 smoke

## Analysis and outputs

- Completion-check command: /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/formal --follow
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047 --action analyze --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/analysis
- Figure command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047 --action analyze --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-20261015-214047/analysis (same invocation emits metrics.png/pdf)
- Expected per-workload tables/figures: analysis/per-workload.csv,ipc-ratios.csv,summary.json,validation.json,metrics.png/pdf
- Normalization and GeoMean rule: after33/33 all gates: equal-weight GeoMean of11 point IPC ratios PDIP/FDIP,OPT/FDIP,OPT/PDIP; sum raw event counters
- Known limitations and `unknown_or_overlap` cases: one fixed SimPoint per workload, not weighted full application; OPT bundled training/encoding/feedback effect; no demand/prefetch pollution attribution; unchanged PTW32KiB retained, not disabled; shared L2 has no port contention

## Final result

- Final status: planned; formal not launched
- Completed/total: 0/33 formal;6/6 smoke passed
- Failed or retried workloads: not started
- Evidence links: provenance.json,inputs/quick-points.csv,binary.sha256; forthcoming dry-run-commands.json and smoke-validation
- Interpretation: no performance results yet
- Causal/performance claims and limits: no pollution or performance conclusion before complete acceptance

## Preparation validation

- Validation time: 2026-10-15T21:43:08+08:00
- Identical validated binary, 33 unique dry-run argv, checkpoint/input identities, preflight and shell/Python syntax passed.
- Bounded tests: three arms each with 1M short test and100k warmup/100k ROI. All6 exit0; actual three-arm config and all counter closure checks passed.
- Frozen runtime matches util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py. No new C++ statistics or binary rebuild.
- No formal wrapper/run-status exists and no owned test process remains. User must execute launch.sh for formal measurement.
- PTW interpretation: retain preceding baseline32KiB; no capacity experiment or PTW disable performed.

## Superseded preparation

User clarified PTW Cache must be disabled while L1/L2 TLB remain enabled. Use /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/launch.sh instead. Earlier smoke evidence is retained; no measurement data reused.
