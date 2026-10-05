# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: ideal-fec-btb-c-v4-20261005-213020
- Status: `running`
- Purpose: 仅实现并运行 C：在线 ideal FEC-BTB，not-taken conditional 保持在同一 FT；修复多 history 回滚、hit 生命周期、VA 身份和 main-BTB promotion。
- Hypothesis or question: 恢复 direct metadata 并避免额外 FT 切分能否改善真实前端 cycles/FEC stall；收益正负由实际运行决定。
- Start time (ISO 8601 with timezone): 2026-10-05T21:31:09.885252+08:00
- End time (ISO 8601 with timezone): pending
- Replacement experiment, if rejected: none; supersedes C diagnostic attempts with broken hit lifecycle counters

## Source and binary

- Repository branch: pdip
- Source commit: 55ba6e8f9d06afd6006e8b44a2ae16eb42ccd660 + source-built.patch; source-tree.tar.gz freezes all built source including unrelated dirty changes
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/binary/gem5.fast
- Binary SHA256: 7585a60cf1049f6b57aa2fcd50ff882c9e3b727141d1f746cbc0db49f8322bb3
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/configuration/svr-simpoint-run-x86.py; frozen configuration/util. FDIP+PDIP unified-trigger, 512 sets x 8 ways, tag10, training25%, BTB8192/8, two targets, mask4. source-relative/timely/finite-FEC/victim disabled. ideal enabled only on cores1.

## Scope and launch

- Workload/SimPoint list: verilator/0; kafka.final/2; benchbase-tpcc2.no_security_features/2; tomcat.dacapo-new/1; benchbase-ycsb/3; benchbase-twitter/3; benchbase-voter/3; benchbase-smallbank/1; benchbase-tatp/0; benchbase-sibench/0; benchbase-noop/0
- Warmup instructions: 10M formal; 100K smoke
- Measurement instructions: 100M formal; 500K smoke
- Per-workload timeout: 86400 seconds formal; 3600 smoke; timeout kills all own workload process groups
- Concurrency: global at most 11 gem5 tasks; this C arm jobs=11, smoke jobs=1; unrelated jobs count towards global cap
- Launch command: python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| selections | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Online selected virtual FEC lines | finite nonnegative integer; applicable closures below |
| selectionUnmapped | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Selected lines without a virtual identity | finite nonnegative integer; applicable closures below |
| boundaryUnknown | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Selected lines without a trusted instruction boundary | finite nonnegative integer; applicable closures below |
| readFailures | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Functional code reads that failed | finite nonnegative integer; applicable closures below |
| codeVersions | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | New byte-verified code versions | finite nonnegative integer; applicable closures below |
| decodedBranches | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Direct branch metadata decoded online | finite nonnegative integer; applicable closures below |
| fecVisits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Dynamic selected source-line visits: thread/FTQ/VA/visit | finite nonnegative integer; applicable closures below |
| branchVisits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | FEC visits with at least one branch | finite nonnegative integer; applicable closures below |
| btbMissVisits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | FEC visits with at least one main-and-victim BTB miss | finite nonnegative integer; applicable closures below |
| btbMissEvents | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Branch BTB miss events within FEC visits | finite nonnegative integer; applicable closures below |
| conditionalMissVisits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | FEC visits with a conditional BTB miss | finite nonnegative integer; applicable closures below |
| coldCond | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | First conditional miss in visit has no committed direction | finite nonnegative integer; applicable closures below |
| historyTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | First conditional miss in visit last committed taken | finite nonnegative integer; applicable closures below |
| historyNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | First conditional miss in visit last committed not taken | finite nonnegative integer; applicable closures below |
| baseOnly | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Miss visits selected only as base | finite nonnegative integer; applicable closures below |
| maskOnly | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Miss visits selected only as mask | finite nonnegative integer; applicable closures below |
| baseAndMask | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Miss visits selected as both base and mask | finite nonnegative integer; applicable closures below |
| unknownSource | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Miss visits with unknown selection source | finite nonnegative integer; applicable closures below |
| metadataHits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Actual predictor fallback metadata hits | finite nonnegative integer; applicable closures below |
| predictedTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Fallback metadata hits predicted taken by normal direction predictor | finite nonnegative integer; applicable closures below |
| predictedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Fallback metadata hits predicted not taken | finite nonnegative integer; applicable closures below |
| takenRecovered | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Early fallback hits committed taken with predicted direct target | finite nonnegative integer; applicable closures below |
| counterfactualMetadataTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Fallback metadata hits committed taken irrespective of direction prediction | finite nonnegative integer; applicable closures below |
| uncoveredIndirect | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Indirect miss events without an ideal dynamic target | finite nonnegative integer; applicable closures below |
| uncoveredReturn | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Return miss events without an ideal dynamic target | finite nonnegative integer; applicable closures below |
| uncoveredUnknown | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Other branch miss events without ideal metadata | finite nonnegative integer; applicable closures below |
| demandVisits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | FEC visits associated with real L1-I demand access | finite nonnegative integer; applicable closures below |
| demandEvents | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Real L1-I demand access events associated with FEC visits | finite nonnegative integer; applicable closures below |
| demandUnmatched | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Demand accesses lacking a matching FEC visit | finite nonnegative integer; applicable closures below |
| metadataMismatch | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Metadata disagreement with live instruction predecode | finite nonnegative integer; applicable closures below |
| predTakenActualTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Metadata hits predicted taken and committed taken | finite nonnegative integer; applicable closures below |
| predTakenActualNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Metadata hits predicted taken and committed not taken | finite nonnegative integer; applicable closures below |
| predNotTakenActualTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Metadata hits predicted not-taken and committed taken | finite nonnegative integer; applicable closures below |
| predNotTakenActualNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Metadata hits predicted not-taken and committed not taken | finite nonnegative integer; applicable closures below |
| squashedMetadataHits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Metadata hits removed by a squash before commit | finite nonnegative integer; applicable closures below |
| unresolvedMetadataHits | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 branches | Metadata hits still awaiting commit or squash at this dump | finite nonnegative integer; applicable closures below |
| coalescedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Ideal not-taken conditional predictions merged into an FT | finite nonnegative integer; applicable closures below |
| mainBtbPromotions | board.processor.cores1.core.branchPred.idealFecBtb | final ROI stats; schema2 visits/selections/demands | Ideal taken direct branches promoted into the main BTB | finite nonnegative integer; applicable closures below |
| numCycles / ipc / commitStats0.numInsts | board.processor.cores1.core | final ROI stats | real committed workload cycles / IPC / instructions | instruction scope and positive cycles |
| fecDecodeStallCycles | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | final ROI stats | FEC decode stall cycles | emitted field required; do not substitute event count |
| demandMisses::total | board.cache_hierarchy.l1icaches1 | final ROI stats | demand I-cache misses | emitted field required |

### Smoke validation

- Smoke command: python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke
- Expected completion marker: FS: end of SimPoint interval; directed: Ideal FEC-BTB directed tests passed, exit=0
- Expected values, bounds, or closure relations: nonzero selections/fecVisits/metadataHits/demandVisits/coalescedNotTaken/mainBtbPromotions; readFailures=metadataMismatch=0; all visit/history/source/direction/lifecycle/SQLite relations below
- Smoke result and evidence: pending fresh smoke and directed; build.log passed; 10 acceptance tests passed

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval
- Required nonempty files: command.sh, gem5.log, config.ini, config.json, stats.txt; final complete ROI stats block with 100M .. 100M+12 instructions
- Required database integrity checks: ideal-fec-btb.sqlite PRAGMA integrity_check=ok; schema2; rows of final epoch match emitted counters
- Required residual-process check: /proc scan for this output directory finds no runner/gem5 after all requested jobs finish; preserve unrelated processes
- Required completed/total count: 11/11 formal; 1/1 FS smoke and directed assertions

## Analysis and outputs

- Completion-check command: python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal
- Analysis/CSV command: python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal (raw C-only metrics after 11/11 gates); analyze requires a same-binary validated T0 baseline
- Figure command: same raw command writes PNG/PDF per-workload cycles/FEC stall and hit lifecycle after 11/11; normalized figures withheld until same-binary baseline exists
- Expected per-workload tables/figures: analysis/per-workload-raw.csv, cycles-fec-stall.png/pdf, hit-lifecycle.png/pdf; full C-only raw sums; no normalized speedup from historical binary
- Normalization and GeoMean rule: baseline cycles / ideal cycles only with identical registered binary/input/config/ROI; GeoMean only for all 11 valid normalized ratios; raw events/cycles sum
- Known limitations and `unknown_or_overlap` cases: no dynamic replay/future direction; indirect/return targets uncovered. x86 boundaries require online fetch seeds. Physical T0 selections lacking an observed VA are deferred and reported as selectionUnmapped; the observed-VA subset is not a complete oracle upper bound. sources union prior base/mask selections for current code version; source PC line counts are speculative. demandUnmatched includes nonselected L1I demands.

## Final result

- Final status: pending build/smoke/formal acceptance
- Completed/total: 0/11 formal before launch
- Failed or retried workloads: none in this new directory; prior C diagnostic data excluded
- Evidence links: provenance.json; source-built.patch; source-files-sha256.json; source-tree.tar.gz; build.log; smoke/validation.json; formal/validation.json
- Interpretation: withheld until all 11 pass
- Causal/performance claims and limits: metadata hit frequency alone does not establish critical-path stalls or positive performance; counterfactualMetadataTaken is descriptive only

## Closure definitions and baseline scope

- btbMissVisits <= branchVisits <= fecVisits; btbMissEvents >= btbMissVisits.
- coldCond + historyTaken + historyNotTaken = conditionalMissVisits.
- baseOnly + maskOnly + baseAndMask + unknownSource = btbMissVisits.
- metadataHits + uncoveredIndirect + uncoveredReturn + uncoveredUnknown = btbMissEvents.
- predictedTaken + predictedNotTaken = metadataHits; coalescedNotTaken = predictedNotTaken.
- metadataHits = predTakenActualTaken + predTakenActualNotTaken + predNotTakenActualTaken + predNotTakenActualNotTaken + squashedMetadataHits + unresolvedMetadataHits.
- unresolvedMetadataHits is an in-flight gauge at dump, not a terminal error count. schema2 actual_taken=-1 pending/-2 squash/0-1 committed; DB and emitted lifecycle counts must agree. FTQ removal never counts as squash; seq namespaces stay separate.
- takenRecovered = predTakenActualTaken <= metadataHits; counterfactualMetadataTaken = predTakenActualTaken + predNotTakenActualTaken.
- All final-epoch visits/branches/demand event rows must match counters. selection/ready <= query <= decode <= commit where present; squash after query, no commit after squash.
- Ideal correctly predicted taken direct branches promote into main BTB at commit when baseline updateBTBAtSquash would have lost allocation due to ideal recovery; mispredicted taken branches retain normal squash allocation. Normal-hit and ideal-disabled update paths use normal settings.
- Current reference T0 baseline has 11/11 completion markers and a validated registry, binary b83c1b8612a987f77c9156bb98f6799fa4e4c1bb19d4a6cb24d90b6114841ac4. It supplies frozen workload/SimPoint/CPU/cache arguments only. SHA differs: it cannot normalize this C arm. User authorized only C, so no baseline is launched.
- Formal failures stop queued tasks and terminate all own active gem5 groups. Stat/config defects invalidate this entire experiment and require a new ID plus build/smoke before a new formal run.

## Copyable directed and preparation commands

```bash
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/directed /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/test_ideal_fec_btb.py /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/fixture.elf
python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py prepare --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/binary/gem5.fast --config /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/configuration/svr-simpoint-run-x86.py --smoke --jobs 1
python3 /data1/GB/gem5/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py prepare --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/binary/gem5.fast --config /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/configuration/svr-simpoint-run-x86.py --smoke-certificate /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke/validation.json --jobs 11 --admission-scope global
```

## Verified smoke evidence

- Verified at 2026-10-05T21:44:03.494360+08:00; build.log ends success; directed.log contains directed-tests-passed, exit0, SQLite integrity=ok.
- Fresh FS: 1/1 end of SimPoint interval; 100K warmup + 500004 committed measurement instructions; cores1 and active PDIP JSON validated using shared pdip_baseline.py.
- Metadata lifecycle: 15877 = committed quadrants 2640 + squashed 13237 + unresolved 0; coalescedNotTaken=12469; mainBtbPromotions=470; readFailures=metadataMismatch=0.
- 3085 visits have multiple metadata-hit branches, including 457 visits with multiple committed hit branches. Source/history/coverage/direction/demand/time/epoch SQLite closures pass. No smoke runner/gem5 remains.
- Acceptance unit tests: 10/10 pass. Raw writer CSV/PNG/PDF and incompatible-binary normalization rejection checked using temporary fixtures; C supervisor archive/path rewrite checked using a temporary fixture. No synthetic data enters real result output.
- Instrumentation can be committed; formal result remains pending.

## Frozen runtime and formal launch

- Runtime runner/analyzer and shared baseline definition are frozen under runtime/.
- Formal supports observed zero metadata counts when all required fields and closures are valid; smoke requires exercised hit/coalesce/promotion paths.

```bash
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py prepare --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/binary/gem5.fast --config /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/configuration/svr-simpoint-run-x86.py --smoke-certificate /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/smoke/validation.json --jobs 11 --admission-scope global
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/finish_ideal_fec_btb.py --c-only --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020 --runner /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-c-v4-20261005-213020/formal
```

- Supervisor generates C-only raw tables/figures after 11/11 acceptance, then archives this root to 04_btb_fec_btb/ideal-fec-btb-c-v4-20261005-213020; ledger/current pointer and manifest paths are updated. No incompatible baseline normalization.

- Instrumentation verified commit: 24b12aecdae760c087b059a4c126e0f1456ccf53; build/smoke/negative acceptance checks passed before commit. Built source file hashes still match frozen source-tree.tar.gz exactly after commit; no rebuild needed for commit-only change.
- Formal preflight hashes every frozen workload input against the validated registry; actual runtime checks input size/mtime and all frozen configuration-file SHA256s.

## Formal launch evidence

- Formal start: 2026-10-05T21:50:47+08:00; 11 tasks planned, 10M/100M, timeout86400, global cap11; all frozen-input SHA256s and baseline config-reference gates passed.
- Source instrumentation 24b12aecda; workflow commit 342828f2b8667ccd9bd37f1e9957487164faa744. Native binary unchanged from passed smoke. Only C tasks launch.
- Exact argv/environment: launch-command.json and launch.sh; supervisor.pid and formal/run-status.json retain process/completion state.

- Launch confirmation 2026-10-05T21:53:41+08:00: supervisor and C runner alive; 9 active, 2 queued, 0/11 completed; global gem5=11; first 9 generated config.json instances checked and pass T0+ideal parameters; no failure.json/pipeline-failure.json.
