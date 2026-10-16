# Experiment record

## Identity and timing

- Experiment ID: pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920
- Status: cancelled by user correction; excluded from comparison
- Purpose: Correct the three-arm normalization to PDIP base and analyze all eleven workload/SimPoints.
- Hypothesis or question: How do filtered buf, event+encode, and buf+encode compare with unmodified PDIP event-trigger policy ignoring Return?
- Start time (ISO 8601 with timezone): 2026-10-16T21:49:20.547701+08:00
- End time (ISO 8601 with timezone): 2026-10-16T13:56:21.590676+00:00
- Replacement experiment, if rejected: none; supplements the accepted 33-run study

## Source and binary

- Repository branch: pdip
- Source commit: HEAD ef1bf00313309823826ac4120eb5ace6c1c7855f; frozen binary built from candidate/source snapshots, feature commit c3d3757200. No C++ or statistics changes.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/binary/gem5.fast
- Binary SHA256: a0d2402e5a6f02550652d56f3f77d22b13430459c4ed4263916f5874f4711c7f
- Configuration file and relevant parameters: frozen runtime-snapshot; FDIP+PDIP512x8/tag10/train25%, BTB8192, raw VA/event-trigger, ignore_returns=true, buffer=false, encoding=false, PDIP/FDIP repeat_trigger_filter=false, L1TLB64/L2TLB1536/8, PTWcache off; SQL/FEC/ideal/victim BTB off. Candidates unchanged and include Return. This is the matched diagnostic PDIP reference, not PTW32 registry baseline.

## Scope and launch

- Workload/SimPoint list: exactly the eleven points in quick-points.csv, one fresh pdip-base each; reused33 candidate jobs pinned to hashes from /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914
- Warmup instructions: 1000000 formal; no separate warmup in smoke
- Measurement instructions: 10000000 formal; 1000000 Twitter/SP3 short smoke
- Per-workload timeout: 3600 seconds formal, 600 smoke; wall timeout7200 seconds
- Concurrency: 11 formal (only eleven jobs), 1 smoke
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/formal --expected-runs 11 --jobs 11 --marker 'end of SimPoint interval' --interval 15 --wall-timeout 7200 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/code/run_repeat_trigger_pdip_base.py run --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920 --jobs 11 --timeout 3600`
- Authorization: user previously explicitly allowed agent direct execution; current request corrects reference to PDIP. Run only necessary baseline, retain all33 accepted candidates with identical binary/runtime/input fingerprints.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| None added/changed; existing repeatTriggerChecks/Suppressed/Passed/Updates/StaleIssues/Flushes | core1 L1I prefetchers0 FDIP / prefetchers1 PDIP | stats.txt both complete blocks | filters disabled on baseline | all six zero on both owners; existing candidate on behavior verified33/33 |
| prefetchMetricsV2 lifecycle | same owners and MultiPrefetcher wrapper | both blocks; final reset ROI reported | accepted/timely/late/unused/pending/translation/PFQ; shared demand episodes | check_counts, owner sums, shared denominators; timely FDIP+PDIP+miss+unknown=demand episodes |
| ftqInsertions/tableLookups/hits/misses; FEC | core1 PDIP | same | normal lookup and retired classification | lookups=FTQ=hits+misses; retired=finalized+filteredNoDecodeStall; accepted=refills+outstanding |
| bufferedTriggerSelected/TimelySelected/Fallback | core1 PDIP | same | no buffer training in baseline | all zero; ignore_returns=true verified config |
| commitStats0.numInsts/numCycles | board.processor.cores1.core | two blocks formal, one smoke | ROI IPC | warmup1M/ROI10M within +100; IPC=inst/cycles |
| targetTranslationRequests/droppedCacheSnoop/MSHR/Queue, fetch waits/decode idle/branch mispredicts | core1 PDIP and CPU | final ROI | context for per-workload diagnosis | raw counts per point; no additive causal decomposition |

### Smoke validation

- Smoke command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/code/run_repeat_trigger_pdip_base.py smoke --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920 --jobs 1 --timeout 600`; then `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/code/run_repeat_trigger_pdip_base.py validate-smoke --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920`
- Expected completion marker: end of short instruction test exactly once
- Expected values, bounds, or closure relations: exit0, correct raw/event/ignoreReturn/filters-off actual config; all filter counters zero, buffer training zero, metricsV2/FTQ/FEC/accepted closures pass; prior same-binary4/4 smoke validated enabled counter semantics
- Smoke result and evidence: Twitter/SP3 baseline1M short test passed exit0, correct actual config/ROI, both owners all filter counters zero, buffer selected/timely/fallback zero, full metricsV2/FTQ/FEC/accepted closures passed (smoke-validation.json).

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval exactly once; warmup completed exactly once; no fatal/panic/assert/traceback; exit0 without timeout/cancel
- Required nonempty files: stats.txt/config.json/gem5.log/command.json/exit-status.json/process.json/time.txt; exactly2 stats blocks and final10M ROI
- Required database integrity checks: no SQL enabled; reject unexpected .db/.sqlite/.sqlite3
- Required residual-process check: no root-related wrapper/runner/gem5 processes after completion; ignore unrelated experiments
- Required completed/total count: fresh11/11 plus revalidated33/33 reused candidates, all44 before aggregate

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/formal`; after exit run analyzer below
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/code/run_repeat_trigger_pdip_base.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920`
- Figure command: same analyzer generates comparison-pdip.png/.pdf
- Expected per-workload tables/figures: analysis/per-arm.csv(44), per-point.csv(11), validation.json with base/reused evidence hashes; PNG/PDF all11 plus GeoMean
- Normalization and GeoMean rule: all three candidate IPC / same-point PDIP base IPC; geometric mean of eleven ratios; raw counters sum, accuracy/coverage retain raw denominators
- Known limitations and unknown_or_overlap cases: base ignores Return, all candidates include Return and filters; do not isolate filter/Return/encoding effects. Single sample per point; no significance/full-suite weighted claim. Wait counters overlap.

## Final result

- Final status: cancelled; use existing PDIP base per user. Do not aggregate these supplemental results.
- Completed/total: 7/11 fresh finished,4/11 cancelled; ALL supplemental measurements excluded; use original11 base plus33 candidates instead
- Failed or retried workloads: 4 user-cancelled jobs,0 retries; zero residual processes confirmed in cancellation-validation.json
- Evidence links: candidate frozen provenance and new manifest; validation pending
- Interpretation: pending complete acceptance
- Causal/performance claims and limits: historical different-SHA base excluded; all normalized results require44/44 acceptance

## Additional per-workload context analysis

- Existing CPU/context statistics only, no instrumentation changes: decode.status::Blocked, rename.status::Blocked/SerializeStall, rename.ROBFullEvents/SQFullEvents, MemDepUnit__0.conflictingLoads/conflictingStores, lsq0.memOrderViolation, commit.branchMispredicts on board.processor.cores1.core; L1D demandMisses::total on board.cache_hierarchy.l1dcaches1. Final ROI only; schema validated on33 candidate runs plus baseline smoke. These counters overlap and cannot be summed into lost cycles.
- Command after all44 acceptance: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/analysis-code/analyze_repeat_trigger_workloads.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920`. Produces workload-diagnostics.csv, workload-diagnostics-validation.json, pooled-pdip.json and tables-pdip.md. Source hashes pinned in analysis-code/SHA256.json.
