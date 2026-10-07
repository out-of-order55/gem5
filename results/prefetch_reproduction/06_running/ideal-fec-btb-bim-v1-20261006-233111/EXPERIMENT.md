# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: ideal-fec-btb-bim-v1-20261006-233111
- Status: `running`
- Purpose: 在线实际 BTB+BIM 性能测量；11个固定workload，非baseline方向replay
- Hypothesis or question: FEC直接分支metadata和BIM预热能否减少cycles/FEC-stall；不假定必然正收益
- Start time (ISO 8601 with timezone): 2026-10-06T23:31:26+08:00
- End time (ISO 8601 with timezone): pending11/11 acceptance
- Replacement experiment, if rejected: none
## Source and binary

- Repository branch: pdip
- Source commit: 638d9a2a710d3b572e4cf94a50ec3a26b1b4b9b8 verified instrumentation; embedded build base c2ee5503a24e8c7c8a62c118b5d58c46dd38ffdc + source-provenance/source-built.patch + frozen dirty source tree
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast
- Binary SHA256: 05593d3e681fa7b0560ac85998c212254e989ce900e70a77503969caebc753a9
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/configuration/gem5-configs/svr-simpoint-run-x86.py; both ideal flags; unified-trigger512x8/tag10/train25%, BTB8192, bases2/mask4, TAGE_SC_L_64KB
## Scope and launch

- Workload/SimPoint list: [('verilator', 0), ('kafka.final', 2), ('benchbase-tpcc2.no_security_features', 2), ('tomcat.dacapo-new', 1), ('benchbase-ycsb', 3), ('benchbase-twitter', 3), ('benchbase-voter', 3), ('benchbase-smallbank', 1), ('benchbase-tatp', 0), ('benchbase-sibench', 0), ('benchbase-noop', 0)]
- Warmup instructions: 10000000
- Measurement instructions: 100000000
- Per-workload timeout: 86400 seconds
- Concurrency: 11; admission_scope=experiment; do not wait on unrelated experiments
- Launch command: bash /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/launch.sh
## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| Required actual-instance statistics listed below | See detailed field table | See detailed field table | See detailed field table | See detailed field table |

### Smoke validation

- Smoke command: IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke
- Expected completion marker: end of SimPoint interval
- Expected values, bounds, or closure relations: nonzero metadata/BIM/demand/promotion activity in smoke; all metadata/BIM closures below
- Smoke result and evidence: PASS1/1 benchbase-noop100K/500K, same binary SHA and BIM mode; /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/validation.json; directed6/6 and acceptance19/19
## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval
- Required nonempty files: command.sh, gem5.log, config.ini/json, stats.txt, ideal-fec-btb.sqlite; final validation.json
- Required database integrity checks: integrity_check=ok; schema3; correct stats epoch/instance; row/index/training/lifecycle/time closures
- Required residual-process check: no owned runner/gem5 after all tasks; /proc argv identity
- Required completed/total count: 11/11 accepted workloads
## Analysis and outputs

- Completion-check command: IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
- Analysis/CSV command: IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
- Figure command: IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111 (raw performance/lifecycle PNG+PDF)
- Expected per-workload tables/figures: per-workload-raw.csv, raw-sums.json, cycles-fec-stall.png/pdf, hit-lifecycle.png/pdf; all BIM metrics in validation.json
- Normalization and GeoMean rule: baseline binary differs; no normalized performance or GeoMean. Sum raw counters after11/11 only; no baseline rerun
- Known limitations and `unknown_or_overlap` cases: Unknown boundaries/indirect-return/demand-overlap are explicit; ideal side BIM removes per-branch aliasing; final TAGE/SC/loop stays active.
## Final result

- Final status: rejected before formal acceptance
- Completed/total: 0/11 accepted
- Failed or retried workloads: benchbase-voter exited 1; all remaining process groups stopped; no same-directory retry
- Evidence links: manifest.json, storage.json, runtime/, source-provenance/, same-binary smoke certificate
- Interpretation: invalid run; no performance data may be analyzed
- Causal/performance claims and limits: none; partial stats and different binary baseline are excluded
## Filled preflight record

- Experiment ID: `ideal-fec-btb-bim-v1-20261006-233111`
- Status: `running`
- Purpose: 在线测量 FEC 行 BTB metadata + cond BIM 预热后的实际 cycles、IPC、FEC stall、L1-I demand misses；本组仅启动11个 workload。
- Hypothesis: FEC fallback 提供直接分支 metadata 和提交训练的无别名 BIM/base/alternate 输入，完整 TAGE/SC/loop 决定最终方向。
- Start time: 2026-10-06T23:31:26+08:00
- End time: pending
- Branch: pdip
- Source commit: 638d9a2a710d3b572e4cf94a50ec3a26b1b4b9b8
- Binary: `/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast`
- SHA256: `05593d3e681fa7b0560ac85998c212254e989ce900e70a77503969caebc753a9`
- Frozen config: `/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/configuration/gem5-configs/svr-simpoint-run-x86.py`
- Scope: `(('verilator', 0), ('kafka.final', 2), ('benchbase-tpcc2.no_security_features', 2), ('tomcat.dacapo-new', 1), ('benchbase-ycsb', 3), ('benchbase-twitter', 3), ('benchbase-voter', 3), ('benchbase-smallbank', 1), ('benchbase-tatp', 0), ('benchbase-sibench', 0), ('benchbase-noop', 0))`
- Warmup: 10000000
- Measurement: 100000000
- Timeout: 86400 seconds
- Concurrency: 11; admission scope `experiment`; 本实验最多 11 个 gem5，不等待其他实验。
- Parameters: main BTB 8192; baseline PDIP 512x8, 25% training, 2 bases, 4 mask bits; finite FEC-BTB disabled.

```bash
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
```

### Required statistics and source instance

Generated config must identify exactly one decoupled core and one active PDIP. Expected core `board.processor.cores1.core`, PDIP `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`. Measurement uses the final complete stats block.

| Statistic | Configured instance/source | Meaning and checks |
| --- | --- | --- |
| selections | board.processor.cores1.core.branchPred.idealFecBtb.selections; selections and functional byte/decoder diagnostics | Online selected virtual FEC lines; required finite nonnegative integer; SQL/invariants below |
| selectionUnmapped | board.processor.cores1.core.branchPred.idealFecBtb.selectionUnmapped; selections and functional byte/decoder diagnostics | Selected lines without a virtual identity; required finite nonnegative integer; SQL/invariants below |
| boundaryUnknown | board.processor.cores1.core.branchPred.idealFecBtb.boundaryUnknown; selections and functional byte/decoder diagnostics | Selected lines without a trusted instruction boundary; required finite nonnegative integer; SQL/invariants below |
| readFailures | board.processor.cores1.core.branchPred.idealFecBtb.readFailures; selections and functional byte/decoder diagnostics | Functional code reads that failed; required finite nonnegative integer; SQL/invariants below |
| codeVersions | board.processor.cores1.core.branchPred.idealFecBtb.codeVersions; selections and functional byte/decoder diagnostics | New byte-verified code versions; required finite nonnegative integer; SQL/invariants below |
| decodedBranches | board.processor.cores1.core.branchPred.idealFecBtb.decodedBranches; selections and functional byte/decoder diagnostics | Direct branch metadata decoded online; required finite nonnegative integer; SQL/invariants below |
| fecVisits | board.processor.cores1.core.branchPred.idealFecBtb.fecVisits; visits/branches: branch/miss/conditional/history/sources/epoch | Dynamic selected source-line visits: thread/FTQ/VA/visit; required finite nonnegative integer; SQL/invariants below |
| branchVisits | board.processor.cores1.core.branchPred.idealFecBtb.branchVisits; visits/branches: branch/miss/conditional/history/sources/epoch | FEC visits with at least one branch; required finite nonnegative integer; SQL/invariants below |
| btbMissVisits | board.processor.cores1.core.branchPred.idealFecBtb.btbMissVisits; visits/branches: branch/miss/conditional/history/sources/epoch | FEC visits with at least one main-and-victim BTB miss; required finite nonnegative integer; SQL/invariants below |
| btbMissEvents | board.processor.cores1.core.branchPred.idealFecBtb.btbMissEvents; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Branch BTB miss events within FEC visits; required finite nonnegative integer; SQL/invariants below |
| conditionalMissVisits | board.processor.cores1.core.branchPred.idealFecBtb.conditionalMissVisits; visits/branches: branch/miss/conditional/history/sources/epoch | FEC visits with a conditional BTB miss; required finite nonnegative integer; SQL/invariants below |
| coldCond | board.processor.cores1.core.branchPred.idealFecBtb.coldCond; visits/branches: branch/miss/conditional/history/sources/epoch | First conditional miss in visit has no committed direction; required finite nonnegative integer; SQL/invariants below |
| historyTaken | board.processor.cores1.core.branchPred.idealFecBtb.historyTaken; visits/branches: branch/miss/conditional/history/sources/epoch | First conditional miss in visit last committed taken; required finite nonnegative integer; SQL/invariants below |
| historyNotTaken | board.processor.cores1.core.branchPred.idealFecBtb.historyNotTaken; visits/branches: branch/miss/conditional/history/sources/epoch | First conditional miss in visit last committed not taken; required finite nonnegative integer; SQL/invariants below |
| baseOnly | board.processor.cores1.core.branchPred.idealFecBtb.baseOnly; visits/branches: branch/miss/conditional/history/sources/epoch | Miss visits selected only as base; required finite nonnegative integer; SQL/invariants below |
| maskOnly | board.processor.cores1.core.branchPred.idealFecBtb.maskOnly; visits/branches: branch/miss/conditional/history/sources/epoch | Miss visits selected only as mask; required finite nonnegative integer; SQL/invariants below |
| baseAndMask | board.processor.cores1.core.branchPred.idealFecBtb.baseAndMask; visits/branches: branch/miss/conditional/history/sources/epoch | Miss visits selected as both base and mask; required finite nonnegative integer; SQL/invariants below |
| unknownSource | board.processor.cores1.core.branchPred.idealFecBtb.unknownSource; visits/branches: branch/miss/conditional/history/sources/epoch | Miss visits with unknown selection source; required finite nonnegative integer; SQL/invariants below |
| metadataHits | board.processor.cores1.core.branchPred.idealFecBtb.metadataHits; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Actual predictor fallback metadata hits; required finite nonnegative integer; SQL/invariants below |
| predictedTaken | board.processor.cores1.core.branchPred.idealFecBtb.predictedTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Fallback metadata hits predicted taken by normal direction predictor; required finite nonnegative integer; SQL/invariants below |
| predictedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb.predictedNotTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Fallback metadata hits predicted not taken; required finite nonnegative integer; SQL/invariants below |
| takenRecovered | board.processor.cores1.core.branchPred.idealFecBtb.takenRecovered; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Early fallback hits committed taken with predicted direct target; required finite nonnegative integer; SQL/invariants below |
| counterfactualMetadataTaken | board.processor.cores1.core.branchPred.idealFecBtb.counterfactualMetadataTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Fallback metadata hits committed taken irrespective of direction prediction; required finite nonnegative integer; SQL/invariants below |
| uncoveredIndirect | board.processor.cores1.core.branchPred.idealFecBtb.uncoveredIndirect; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Indirect miss events without an ideal dynamic target; required finite nonnegative integer; SQL/invariants below |
| uncoveredReturn | board.processor.cores1.core.branchPred.idealFecBtb.uncoveredReturn; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Return miss events without an ideal dynamic target; required finite nonnegative integer; SQL/invariants below |
| uncoveredUnknown | board.processor.cores1.core.branchPred.idealFecBtb.uncoveredUnknown; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Other branch miss events without ideal metadata; required finite nonnegative integer; SQL/invariants below |
| demandVisits | board.processor.cores1.core.branchPred.idealFecBtb.demandVisits; demands JOIN visits: visit/vline/pline/miss/tick/epoch | FEC visits associated with real L1-I demand access; required finite nonnegative integer; SQL/invariants below |
| demandEvents | board.processor.cores1.core.branchPred.idealFecBtb.demandEvents; demands JOIN visits: visit/vline/pline/miss/tick/epoch | Real L1-I demand access events associated with FEC visits; required finite nonnegative integer; SQL/invariants below |
| demandUnmatched | board.processor.cores1.core.branchPred.idealFecBtb.demandUnmatched; demands JOIN visits: visit/vline/pline/miss/tick/epoch | Demand accesses lacking a matching FEC visit; required finite nonnegative integer; SQL/invariants below |
| metadataMismatch | board.processor.cores1.core.branchPred.idealFecBtb.metadataMismatch; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata disagreement with live instruction predecode; required finite nonnegative integer; SQL/invariants below |
| predTakenActualTaken | board.processor.cores1.core.branchPred.idealFecBtb.predTakenActualTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata hits predicted taken and committed taken; required finite nonnegative integer; SQL/invariants below |
| predTakenActualNotTaken | board.processor.cores1.core.branchPred.idealFecBtb.predTakenActualNotTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata hits predicted taken and committed not taken; required finite nonnegative integer; SQL/invariants below |
| predNotTakenActualTaken | board.processor.cores1.core.branchPred.idealFecBtb.predNotTakenActualTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata hits predicted not-taken and committed taken; required finite nonnegative integer; SQL/invariants below |
| predNotTakenActualNotTaken | board.processor.cores1.core.branchPred.idealFecBtb.predNotTakenActualNotTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata hits predicted not-taken and committed not taken; required finite nonnegative integer; SQL/invariants below |
| squashedMetadataHits | board.processor.cores1.core.branchPred.idealFecBtb.squashedMetadataHits; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata hits removed by a squash before commit; required finite nonnegative integer; SQL/invariants below |
| unresolvedMetadataHits | board.processor.cores1.core.branchPred.idealFecBtb.unresolvedMetadataHits; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Metadata hits still awaiting commit or squash at this dump; required finite nonnegative integer; SQL/invariants below |
| coalescedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb.coalescedNotTaken; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Ideal not-taken conditional predictions merged into an FT; required finite nonnegative integer; SQL/invariants below |
| mainBtbPromotions | board.processor.cores1.core.branchPred.idealFecBtb.mainBtbPromotions; branches JOIN visits: miss/metadata/pred_taken/actual_taken/timestamps/epoch | Ideal taken direct branches promoted into the main BTB; required finite nonnegative integer; SQL/invariants below |
| bimSnapshots | board.processor.cores1.core.branchPred.idealFecBtb.bimSnapshots; warmup_branches JOIN selections: type/bim_valid/epoch | FEC conditional branches with a captured BIM state; required finite nonnegative integer; SQL/invariants below |
| bimUnsupported | board.processor.cores1.core.branchPred.idealFecBtb.bimUnsupported; warmup_branches JOIN selections: type/bim_valid/epoch | FEC conditional branches without a BIM interface; required finite nonnegative integer; SQL/invariants below |
| bimWarmupHits | board.processor.cores1.core.branchPred.idealFecBtb.bimWarmupHits; branches JOIN visits: bim_used/bim_prediction/bim_trained/pred_taken/epoch | FEC metadata hits using a side BIM state; required finite nonnegative integer; SQL/invariants below |
| bimPredictedTaken | board.processor.cores1.core.branchPred.idealFecBtb.bimPredictedTaken; branches JOIN visits: bim_used/bim_prediction/bim_trained/pred_taken/epoch | Consumed side BIM input has a taken prediction bit; required finite nonnegative integer; SQL/invariants below |
| bimPredictedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb.bimPredictedNotTaken; branches JOIN visits: bim_used/bim_prediction/bim_trained/pred_taken/epoch | Consumed side BIM input has a not-taken prediction bit; required finite nonnegative integer; SQL/invariants below |
| bimTrainingUpdates | board.processor.cores1.core.branchPred.idealFecBtb.bimTrainingUpdates; bim_training: actual_taken/before_counter/after_counter/epoch | Committed conditional outcomes trained in online BIM history; required finite nonnegative integer; SQL/invariants below |
| bimColdHits | board.processor.cores1.core.branchPred.idealFecBtb.bimColdHits; branches JOIN visits: bim_used/bim_prediction/bim_trained/pred_taken/epoch | Consumed BIM states have no committed per-branch training; required finite nonnegative integer; SQL/invariants below |
| bimTrainedHits | board.processor.cores1.core.branchPred.idealFecBtb.bimTrainedHits; branches JOIN visits: bim_used/bim_prediction/bim_trained/pred_taken/epoch | Consumed BIM states have committed per-branch training; required finite nonnegative integer; SQL/invariants below |
| bimFinalDisagreements | board.processor.cores1.core.branchPred.idealFecBtb.bimFinalDisagreements; branches JOIN visits: bim_used/bim_prediction/bim_trained/pred_taken/epoch | Final direction differs from consumed BIM input; required finite nonnegative integer; SQL/invariants below |

- Closures: miss_visits <= branch_visits <= fec_visits; taken_recovered <= metadata_hits; cold+history_taken+history_not_taken = conditional_miss_visits; base+mask+both+unknown = miss_visits; pred_taken+pred_NT = metadata_hits. SQLite rows must match counters; ready <= query <= decode <= commit where present.
- BIM mode: online per-branch 2-bit state supplies only the TAGE BIM/alternate input; final TAGE/SC/loop selection stays active. schema3 warmup_branches and bim_training required. BIM taken+NT = warmup hits; cold+trained = warmup hits; consumption/snapshot/training DB counts equal counters; exported hardware index and all saturating training transitions validated.
- Smoke: benchbase-noop SID0, 100K warmup + 500K measurement, one job; use separately prepared smoke directory. Expected completion marker, nonzero selection/visit/metadata/demand counts, zero metadataMismatch, all closures and DB integrity. Directed SE fixture covers cold/history/straddling/mask/repeats/ROI/code version. Formal run requires same-binary smoke validation certificate.
- Smoke command: `IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke`; the archived smoke command.sh retains its original launch argv.
- Completion: every requested log contains `end of SimPoint interval`; nonempty final stats, generated config match baseline, SQLite integrity and closures, zero processes owned by this runner. Timeout terminates all of the workload process group; failures stop further launches.
- Outputs: command.sh, gem5.log, config.ini/json, stats.txt, ideal-fec-btb.sqlite; validation.json; analysis/per-workload-raw.csv, raw-sums.json, cycles-fec-stall.png/pdf and hit-lifecycle.png/pdf after all11 pass; all9 BIM counters retained per-workload in validation.json.
- Analysis: report actual ideal cycles, IPC, FEC-stall cycles and I-cache misses; sum raw counters only after11/11 acceptance. Baseline SHA differs: no speedup, IPC-growth or GeoMean against that baseline. No baseline rerun or dynamic-order replay.
- Unknowns: no trustworthy x86 instruction seed, failed functional read, instructions outside the scanned FTQ range, unmatched demand requests, indirect/return dynamic targets. Visits include speculative BAC queries; source bits union prior selections of the current byte version. Unknown boundaries reduce oracle coverage and must be reported alongside performance.
- Reproducibility: baseline commands supply only workload/config inputs; no baseline dynamic trace or direction sequence is read. manifest.json preserves the exact argv, baseline stats/config SHA256 and source state.

- C implementation: ideal not-taken direct conditionals share one FT; predictor histories consumed by branch PC, squash reverses prediction order. Metadata hit lifecycle = four committed direction quadrants + squashed + unresolved-at-dump gauge. Schema3 actual_taken: -1 pending, -2 squashed, 0/1 committed.
- Common baseline key: `unified-trigger`; registry: `/data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/pdip-trigger-online-two-rounds-v2-20261005-154535.json`; baseline role: configuration reference only; different binary. Only C launches; historical binary cannot normalize this arm. Analysis rejects speedup unless binary SHA256 matches the registered measurement.
- FEC stall metric: target PDIP `fecDecodeStallCycles` (cycles), never `decodeStallEvents`.

## Fixed workload/SimPoint scope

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

## Source, storage, and additional acceptance detail

- Verified implementation commit: 638d9a2a710d3b572e4cf94a50ec3a26b1b4b9b8. Binary was built from setup/source, with embedded base c2ee5503a24e8c7c8a62c118b5d58c46dd38ffdc, full source-built.patch and untracked dirty source snapshot preserved there. The shared build/X86 binary is not used.
- Smoke certificate: /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/validation.json; actual stat object board.processor.cores1.core.branchPred.idealFecBtb; schema3/current-epoch SQL checks passed. All9 added BIM statistics are listed above with meaning and source.
- Logical output root: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111. Raw workload subtrees: /home/gb515897968/gem5-experiment-artifacts/ideal-fec-btb-bim-v1-20261006-233111; workload parent directories are symlinks, commands retain original logical output paths. Metadata/status remain under06_running. No unrelated data deleted.
- Matrix parameters: FDIP+PDIP unified-trigger512x8/tag10/train25%, 2base targets/4mask bits, BTB8192, TAGE_SC_L_64KB; ideal BTB+BIM enabled, finite FEC-BTB/victim/source-relative/timely disabled. Verify actual generated JSON/INI for every task.
- Measured numCycles/ipc: board.processor.cores1.core; FEC stall: board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.fecDecodeStallCycles; L1-I miss: board.cache_hierarchy.l1icaches1.demandMisses::total. Use final complete stats block, not warmup or core0. commitStats0.numInsts must be100000000..100000012.
- Online identity: thread/CR3-PCID/mode/CS-base/branch-VA/exact code version. Unseen BIM seeded from the running normal BIM; committed actual cond outcomes train saturating2-bit per-branch state. Selected line metadata remains current at commit; warm state survives stats reset.
- Main BTB -> victim -> ideal FEC fallback; only fallback consumes side BIM. Normal BIM storage is not overwritten. TAGE tagged provider/alternate/SC/loop and ordinary speculative history/table updates remain active.
- BIM closure: bimPredictedTaken+bimPredictedNotTaken=bimWarmupHits; bimColdHits+bimTrainedHits=bimWarmupHits; bimWarmupHits<=metadataHits; bimFinalDisagreements<=bimWarmupHits; bimUnsupported=0.
- Snapshot, consumed BIM and training SQL row counts must equal current-epoch counters. Indices must match actual configured hash/shared-hysteresis ratio. All counters in[0,3] and actual outcomes must follow saturating +/-1; conditional-only main/victim-miss consumption.
- Old lifecycle closure: four committed direction quadrants+squashedMetadataHits+unresolvedMetadataHits=metadataHits; takenRecovered=predTakenActualTaken; counterfactualMetadataTaken=predTakenActualTaken+predNotTakenActualTaken; coalescedNotTaken=predictedNotTaken; metadataHits+uncoveredIndirect+uncoveredReturn+uncoveredUnknown=btbMissEvents; metadataMismatch=0.
- Selection/query/ready/decode/commit/squash/demand timestamps and retained visit identities must pass SQL closure. Unresolved gauge at ROI end is reported as such, not equated to committed work. Missing stats/config fields or lifecycle failure are invalid, not zero.
- Completion:11/11 markers, actual configs, complete final stats,100M ROI, SQLite integrity/schema/closures, then no owned processes. Timeout/failure terminates own child process groups and stops launches; occupied outputs are never reused, fixes require fresh binary/smoke/new experiment ID.
- Baseline role is frozen config/input reference only. Old baseline SHA differs, so no valid speedup, IPC-growth or GeoMean; no baseline rerun. All11 complete before raw sums/figures. Counterfactual does not alter execution.

```sh
cd /data1/GB/gem5
nohup bash /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/launch.sh > /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/runner.log 2>&1 &
cat /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/run-status.json
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/validate_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/benchbase-noop/pdip/simpoint-0 --output /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/benchbase-noop/pdip/simpoint-0/bim-validation.json
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/export_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/benchbase-noop/pdip/simpoint-0 --csv /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/analysis/noop-btb-bim-bundles.csv --latest
```

- All11 exact simulator argv arrays, checkpoint/kernel/disk/SimPoint inputs and hashes are frozen in manifest.json; each task receives command.sh. Replace workload/SID using the fixed table for per-task BIM/export commands.
- Commands above are original launch provenance; do not launch again into this occupied ID. Figure/CSV commands use frozen raw analyzer, which emits all11 per-workload results and PNG/PDF; all9 BIM counters are retained per workload in validation.json. mkdir analysis after acceptance before bundle export.

- Background supervisor launched: 2026-10-06T23:39:57+08:00; runner PID 1080508; setsid process with all task subprocess groups owned by this runner.

- Actual runner start: 2026-10-06T23:39:57+08:00; admission scope `experiment`; jobs 11.

## Verified launch

- At 2026-10-06T23:41:20+08:00:11/11 task configs passed actual INI+JSON gates; BTB+BIM both enabled at target core, unified-trigger PDIP512x8/train25%, BTB8192, TAGE_SC_L_64KB. All11 owned gem5 processes alive, queued0, completed0/11. No startup fatal/Traceback. See launch-validation.json. This is launch evidence, not completion acceptance.

## Rejection evidence

- Rejected at 2026-10-07T08:28:32+08:00; accepted workloads: 0/11. benchbase-voter failed during ROI with src/cpu/pred/ideal_fec_btb.cc:526: fatal: Ideal metadata disagrees with live predecode at 0x7f491ce1817d.
- This is an instrumentation/code-version lifecycle failure. The runner stopped all owned process groups; /proc check found no owned runner or gem5 process. failure.json, stopped run-status.json, and the voter log are preserved under rejection-evidence/.
- All partial stats.txt and SQLite files are diagnostic only. They must not be passed to validate, raw, speedup, IPC, GeoMean, or any aggregate. No workload reached the formal completion marker and no performance claim is valid.
- The exact failure matches the earlier C-only metadata-mismatch class seen in prior rejected runs. A replacement requires a source fix that handles stale/live code-version transitions, independent rebuild, new smoke/directed validation, and a new timestamped formal output.
