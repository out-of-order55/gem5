# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: See filled preflight record below.
- Status: `smoke`
- Purpose: See filled preflight record below.
- Hypothesis or question: See filled preflight record below.
- Start time (ISO 8601 with timezone): See filled preflight record below.
- End time (ISO 8601 with timezone): See filled preflight record below.
- Replacement experiment, if rejected: See filled preflight record below.
## Source and binary

- Repository branch: See filled preflight record below.
- Source commit: See filled preflight record below.
- Binary path: See filled preflight record below.
- Binary SHA256: See filled preflight record below.
- Configuration file and relevant parameters: See filled preflight record below.
## Scope and launch

- Workload/SimPoint list: See filled preflight record below.
- Warmup instructions: See filled preflight record below.
- Measurement instructions: See filled preflight record below.
- Per-workload timeout: See filled preflight record below.
- Concurrency: See filled preflight record below.
- Launch command: See filled preflight record below.
## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| See filled statistics table below | See below | See below | See below | See below |

### Smoke validation

- Smoke command: See filled preflight record below.
- Expected completion marker: See filled preflight record below.
- Expected values, bounds, or closure relations: See filled preflight record below.
- Smoke result and evidence: See filled preflight record below.
## Formal acceptance gate

- Required completion marker for every workload: See filled preflight record below.
- Required nonempty files: See filled preflight record below.
- Required database integrity checks: See filled preflight record below.
- Required residual-process check: See filled preflight record below.
- Required completed/total count: See filled preflight record below.
## Analysis and outputs

- Completion-check command: See filled preflight record below.
- Analysis/CSV command: See filled preflight record below.
- Figure command: See filled preflight record below.
- Expected per-workload tables/figures: See filled preflight record below.
- Normalization and GeoMean rule: See filled preflight record below.
- Known limitations and `unknown_or_overlap` cases: See filled preflight record below.
## Final result

- Final status: See filled preflight record below.
- Completed/total: See filled preflight record below.
- Failed or retried workloads: See filled preflight record below.
- Evidence links: See filled preflight record below.
- Interpretation: See filled preflight record below.
- Causal/performance claims and limits: See filled preflight record below.
## Filled preflight record

- Experiment ID: `smoke`
- Status: `smoke`
- Purpose: 在线 FEC-selected direct metadata 的真实性能上界。
- Hypothesis: 主 BTB/victim 缺失 metadata 限制前端，恢复 metadata 后由原方向预测器决定方向。
- Start time: 2026-10-05T21:31:47+08:00
- End time: pending
- Branch: pdip
- Source commit: 55ba6e8f9d06afd6006e8b44a2ae16eb42ccd660
- Binary: `/data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/binary/gem5.fast`
- SHA256: `7585a60cf1049f6b57aa2fcd50ff882c9e3b727141d1f746cbc0db49f8322bb3`
- Frozen config: `/data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/configuration/svr-simpoint-run-x86.py`
- Scope: `(('benchbase-noop', 0),)`
- Warmup: 100000
- Measurement: 500000
- Timeout: 3600 seconds
- Concurrency: 1; admission scope `global`; /proc 全局最多 11 个 gem5，资源不足时排队。
- Parameters: main BTB 8192; baseline PDIP 512x8, 25% training, 2 bases, 4 mask bits; finite FEC-BTB disabled.

```bash
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py analyze --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke
```

### Required statistics and source instance

Generated config must identify exactly one decoupled core and one active PDIP. Expected core `board.processor.cores1.core`, PDIP `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`. Measurement uses the final complete stats block.

| Statistic | Configured instance/source | Meaning and checks |
| --- | --- | --- |
| selections | target `branchPred.idealFecBtb.selections`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| selectionUnmapped | target `branchPred.idealFecBtb.selectionUnmapped`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| boundaryUnknown | target `branchPred.idealFecBtb.boundaryUnknown`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| readFailures | target `branchPred.idealFecBtb.readFailures`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| codeVersions | target `branchPred.idealFecBtb.codeVersions`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| decodedBranches | target `branchPred.idealFecBtb.decodedBranches`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| fecVisits | target `branchPred.idealFecBtb.fecVisits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| branchVisits | target `branchPred.idealFecBtb.branchVisits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| btbMissVisits | target `branchPred.idealFecBtb.btbMissVisits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| btbMissEvents | target `branchPred.idealFecBtb.btbMissEvents`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| conditionalMissVisits | target `branchPred.idealFecBtb.conditionalMissVisits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| coldCond | target `branchPred.idealFecBtb.coldCond`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| historyTaken | target `branchPred.idealFecBtb.historyTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| historyNotTaken | target `branchPred.idealFecBtb.historyNotTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| baseOnly | target `branchPred.idealFecBtb.baseOnly`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| maskOnly | target `branchPred.idealFecBtb.maskOnly`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| baseAndMask | target `branchPred.idealFecBtb.baseAndMask`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| unknownSource | target `branchPred.idealFecBtb.unknownSource`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| metadataHits | target `branchPred.idealFecBtb.metadataHits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| predictedTaken | target `branchPred.idealFecBtb.predictedTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| predictedNotTaken | target `branchPred.idealFecBtb.predictedNotTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| takenRecovered | target `branchPred.idealFecBtb.takenRecovered`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| counterfactualMetadataTaken | target `branchPred.idealFecBtb.counterfactualMetadataTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| uncoveredIndirect | target `branchPred.idealFecBtb.uncoveredIndirect`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| uncoveredReturn | target `branchPred.idealFecBtb.uncoveredReturn`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| uncoveredUnknown | target `branchPred.idealFecBtb.uncoveredUnknown`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| demandVisits | target `branchPred.idealFecBtb.demandVisits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| demandEvents | target `branchPred.idealFecBtb.demandEvents`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| demandUnmatched | target `branchPred.idealFecBtb.demandUnmatched`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| metadataMismatch | target `branchPred.idealFecBtb.metadataMismatch`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| predTakenActualTaken | target `branchPred.idealFecBtb.predTakenActualTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| predTakenActualNotTaken | target `branchPred.idealFecBtb.predTakenActualNotTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| predNotTakenActualTaken | target `branchPred.idealFecBtb.predNotTakenActualTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| predNotTakenActualNotTaken | target `branchPred.idealFecBtb.predNotTakenActualNotTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| squashedMetadataHits | target `branchPred.idealFecBtb.squashedMetadataHits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| unresolvedMetadataHits | target `branchPred.idealFecBtb.unresolvedMetadataHits`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| coalescedNotTaken | target `branchPred.idealFecBtb.coalescedNotTaken`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |
| mainBtbPromotions | target `branchPred.idealFecBtb.mainBtbPromotions`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |

- Closures: miss_visits <= branch_visits <= fec_visits; taken_recovered <= metadata_hits; cold+history_taken+history_not_taken = conditional_miss_visits; base+mask+both+unknown = miss_visits; pred_taken+pred_NT = metadata_hits. SQLite rows must match counters; ready <= query <= decode <= commit where present.
- Smoke: benchbase-noop SID0, 100K warmup + 500K measurement, one job; use separately prepared smoke directory. Expected completion marker, nonzero selection/visit/metadata/demand counts, zero metadataMismatch, all closures and DB integrity. Directed SE fixture covers cold/history/straddling/mask/repeats/ROI/code version. Formal run requires same-binary smoke validation certificate.
- Smoke command: `IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke`; the archived smoke command.sh retains its original launch argv.
- Completion: every requested log contains `end of SimPoint interval`; nonempty final stats, generated config match baseline, SQLite integrity and closures, zero processes owned by this runner. Timeout terminates all of the workload process group; failures stop further launches.
- Outputs: command.sh, gem5.log, config.ini/json, stats.txt, ideal-fec-btb.sqlite; validation.json; per-workload.csv and performance.png/pdf after all 11 complete.
- Analysis: cycles and raw event counts are summed, speedup=baseline_cycles/ideal_cycles; GeoMean only after all 11 finish. Counterfactual metadata+actual_taken is descriptive and does not control execution.
- Unknowns: no trustworthy x86 instruction seed, failed functional read, instructions outside the scanned FTQ range, unmatched demand requests, indirect/return dynamic targets. Visits include speculative BAC queries; source bits union prior selections of the current byte version. Unknown boundaries reduce oracle coverage and must be reported alongside performance.
- Reproducibility: baseline commands supply only workload/config inputs; no baseline dynamic trace or direction sequence is read. manifest.json preserves the exact argv, baseline stats/config SHA256 and source state.

- C implementation: ideal not-taken direct conditionals share one FT; predictor histories consumed by branch PC, squash reverses prediction order. Metadata hit lifecycle = four committed direction quadrants + squashed + unresolved-at-dump gauge. Schema2 actual_taken: -1 pending, -2 squashed, 0/1 committed.
- Common baseline key: `unified-trigger`; registry: `/data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/pdip-trigger-online-two-rounds-v2-20261005-154535.json`; baseline role: configuration reference only; different binary. Only C launches; historical binary cannot normalize this arm. Analysis rejects speedup unless binary SHA256 matches the registered measurement.
- FEC stall metric: target PDIP `fecDecodeStallCycles` (cycles), never `decodeStallEvents`.

- Actual runner start: 2026-10-05T21:34:30+08:00; admission scope `global`; jobs 1.

## Acceptance evidence

- End: 2026-10-05T21:35:28+08:00
- Completed/total: 1/1
- Marker, config, stats and SQLite gates: passed
- Failures/retries: 0
- Residual workload/runner processes: none (excluding current validator)

## Acceptance evidence

- End: 2026-10-05T21:38:15+08:00
- Completed/total: 1/1
- Marker, config, stats and SQLite gates: passed
- Failures/retries: 0
- Residual workload/runner processes: none (excluding current validator)

## Acceptance evidence

- End: 2026-10-05T21:41:33+08:00
- Completed/total: 1/1
- Marker, config, stats and SQLite gates: passed
- Failures/retries: 0
- Residual workload/runner processes: none (excluding current validator)

## Acceptance evidence

- End: 2026-10-05T21:44:04+08:00
- Completed/total: 1/1
- Marker, config, stats and SQLite gates: passed
- Failures/retries: 0
- Residual workload/runner processes: none (excluding current validator)
