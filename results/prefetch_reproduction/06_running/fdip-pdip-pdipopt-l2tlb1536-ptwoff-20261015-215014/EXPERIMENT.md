# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014
- Status: planned; PTW-disabled smoke6/6 validated; formal not launched
- Purpose: Compare FDIP, event-trigger raw-VA PDIP and original buffered/encoded PDIP-OPT under the same optional L2 TLB; remove dedicated PTW caches and connect walkers directly to ordinary L2 cache buses.
- Hypothesis or question: Measure the bundled three-arm behavior with a shared L2 TLB. OPT and event-trigger are mutually exclusive training modes; this is not single-factor attribution.
- Start time (ISO 8601 with timezone): 2026-10-15T21:50:14+08:00 (preparation; formal actual launch recorded by wrapper)
- End time (ISO 8601 with timezone): not started
- Replacement experiment, if rejected: corrects prior PTW32KiB preparation per explicit user request; no prior measurement reused

## Source and binary

- Repository branch: pdip
- Source commit: 2a3f528faf9aa4d966a4e79a5b2a514e7421c7f8; preserved dirty sources; frozen runtime/config. Binary matches completed x86-l2-tlb-smoke-v3-20261015-2102; complete build source provenance remains with that smoke.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/binary/gem5.fast
- Binary SHA256: 5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/configuration/svr-simpoint-run-x86.py; all arms L2TLB1536/8cycle, L1I/D64, PTW Cache absent; walker->ordinary L2 bus, BTB8192; no SQL/FEC/victim/monitor. PDIP raw-VA event-trigger unified-trigger 512x8/tag10/train25%; OPT buffered6/margin10 + source-relative60/conf2 + feedback, event-trigger off.

## Scope and launch

- Workload/SimPoint list: inputs/quick-points.csv; verilator0,kafka2,tpcc2:2,tomcat1,ycsb3,twitter3,voter3,smallbank1,tatp0,sibench0,noop0; 11 x3=33
- Warmup instructions: 10000000 formal;100000 smoke-reset
- Measurement instructions: 100000000 formal;1000000 short smoke;100000 smoke-reset
- Per-workload timeout: 24000s formal;600s smoke;86400s wrapper
- Concurrency: 16 shared workers total across all arms;3 workers for correctness smoke
- Launch command: /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/formal --expected-runs 33 --jobs 16 --interval 30 --wall-timeout 86400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action formal --jobs 16 --disable-ptw-cache

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| IPC/numCycles | board.processor.cores1.core | final complete stats block | measured throughput | IPC=numInsts/numCycles;100M ROI |
| prefetchMetricsV2 and PDIP counters | actual L1I Multi and children | both complete blocks | request lifecycle/translation/buffer | V2 lifecycle/Multi/source/cohort closures |
| l2Lookups/l2Hits/l2Misses/l2Refills | all core ITLB/DTLB and shared l2 | both complete blocks | shared L2 lookups and refills | lookups=hits+misses;refills=hits;L2 mode totals match roots |
| MMUCache absence | all cores | actual config and both stats blocks | PTW Cache disabled | no MMUCache objects or counters |

### Smoke validation

- Smoke command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action smoke --jobs 3 --disable-ptw-cache; python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action smoke-reset --jobs 3 --disable-ptw-cache; python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action validate-smoke --jobs 3 --disable-ptw-cache
- Expected completion marker: end of SimPoint interval; short smoke uses end of short instruction test
- Expected values, bounds, or closure relations: actual configs + ROI; V2 candidate/translation/PFQ/accepted closures and Multi sums; PDIP buffer/cohort/source checks; L1 l2Lookups=l2Hits+l2Misses and l2Refills=l2Hits; L2 mode accesses/misses=sum root counts; MMUCache objects and counters absent; walkers peer ordinary L2 bus
- Smoke result and evidence: PASS6/6; smoke-validation/validation.json ready=true, ptw_cache_enabled=false; actual config, ROI, V2/Multi/PDIP/buffer/L2 closure passed. No dedicated MMUCache/MMU bus objects or counters. Frozen binary and raw evidence hashes enforced before formal launch.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval and one warmup marker;exit0;no fatal/panic/assert/timeout
- Required nonempty files: each config.json,stats.txt,gem5.log,command.json,exit-status.json;wrapper run-status.json,launcher.log,progress.log,launch-command.sh
- Required database integrity checks: SQLite disabled; reject unexpected SQLite files
- Required residual-process check: no wrapper/runner/time/gem5 belonging to this directory
- Required completed/total count: 33/33 formal and6/6 smoke

## Analysis and outputs

- Completion-check command: /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/formal --follow
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action analyze --disable-ptw-cache --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/analysis
- Figure command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action analyze --disable-ptw-cache --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/analysis (same invocation emits metrics.png/pdf)
- Expected per-workload tables/figures: analysis/per-workload.csv,ipc-ratios.csv,summary.json,validation.json,metrics.png/pdf
- Normalization and GeoMean rule: after33/33 all gates: equal-weight GeoMean of11 point IPC ratios PDIP/FDIP,OPT/FDIP,OPT/PDIP; sum raw event counters
- Known limitations and `unknown_or_overlap` cases: one fixed SimPoint per workload, not weighted full application; OPT bundled training/encoding/feedback effect; no demand/prefetch pollution attribution; PTW Cache disabled; ordinary L2/L3 may still cache page-table lines; shared L2 has no port contention

## Final result

- Final status: planned; formal not launched
- Completed/total: 0/33 formal;6/6 PTW-disabled smoke passed
- Failed or retried workloads: not started
- Evidence links: provenance.json,inputs/quick-points.csv,binary.sha256; forthcoming dry-run-commands.json and smoke-validation
- Interpretation: no performance results yet
- Causal/performance claims and limits: no pollution or performance conclusion before complete acceptance

## Validation record

- Validated at 2026-10-15T21:52:34+08:00. Same validated binary SHA; Python-only configuration/runner change, no C++ build or new statistics.
- Fresh PTW-disabled smoke6/6 exit0, config/markers/ROI/V2/Multi/PDIP/buffer/L2 closures passed; L2 lookups/hits/misses and walks all nonzero on measurement core.
- Every core: ITLB64/DTLB64 -> shared L2TLB1536/8cycles; both L1 walker ports peer ordinary L2 bus; no mmucaches/mmubuses objects or stats. Ordinary cache hierarchy remains available for page-table memory reads.
- Regression: default-enabled PTW configuration retained; new checks passed on six previously validated PTW-on fixtures (read-only, no new measurements).
- Python compile, config --help, preflight, shell syntax,33 argv and frozen artifact/input identity checks passed.
- Initial fixture fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-214856 rejected before instantiation: empty SimObject child-vector assignment. Corrected by omitting child attributes entirely when disabled; failed directory removed and replacement rerun from scratch. No results reused.
- No formal run-status exists and no test processes remain. User executes launch.sh for33 formal tasks. Binary contains preserved unrelated dirty sources documented with original L2 smoke; only task-specific config/runner changes are committed.
