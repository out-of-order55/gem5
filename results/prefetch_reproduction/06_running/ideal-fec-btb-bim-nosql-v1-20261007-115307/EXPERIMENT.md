# Experiment record

## Identity and timing

- Experiment ID: ideal-fec-btb-bim-nosql-v1-20261007-115307
- Status: `build-validation`
- Purpose: rerun the fixed online ideal FEC-BTB+BIM arm without SQLite event persistence.
- Hypothesis or question: disabling diagnostic SQL changes host runtime/output only; simulated cycles, instructions, predictor results and counters match the SQL-enabled arm.
- Start time (ISO 8601 with timezone): 2026-10-07T11:53:07+08:00
- End time (ISO 8601 with timezone): pending
- Replacement for: ideal-fec-btb-bim-fix-v2-formal-20261007-1055, stopped by user before any completion.

## Source and binary

- Repository branch: pdip
- Source commit: 1802fc13ec06e893acf7533c2c541cf744d53271 plus the isolated no-SQL patch; verified commit will be recorded after smoke.
- Build source: /tmp/gem5-ideal-fec-btb-bim-nosql-20261007-115307; git HEAD sources over accepted dependency/build cache; unrelated current dirty source is excluded.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/binary/gem5.fast (copied from isolated build after success).
- Binary SHA256: pending build; binary-sha256.txt will freeze it before any run.
- Config: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/configuration/gem5-configs/svr-simpoint-run-x86.py, copied from the previous accepted configuration; only the SQL disabling option is added.

## Scope and launch

- Directed scope: TAGE, TAGE_SC_L_64KB, normal BTB hit protection, unsupported predictor rejection, SQL-on/off counter equivalence.
- FS smoke scope: benchbase-noop SID0; 100K warmup + 500K measurement; SQL-enabled and disabled, identical binary.
- Formal scope: verilator/0, kafka.final/2, benchbase-tpcc2.no_security_features/2, tomcat.dacapo-new/1, benchbase-ycsb/3, benchbase-twitter/3, benchbase-voter/3, benchbase-smallbank/1, benchbase-tatp/0, benchbase-sibench/0, benchbase-noop/0.
- Formal intervals: 10M warmup + 100M measurement; timeout 86400 seconds/workload; jobs=11, admission_scope=experiment.
- CPU/cache/checkpoint/SimPoint settings retain the previous frozen configuration; PDIP unified-trigger 512x8, 10-bit tag, training25%, 2 bases/4 mask bits; main BTB8192; finite FEC-BTB/victim disabled.
- SQL off: runner prepare --bim --no-sql; generated gem5 --ideal-fec-btb --ideal-fec-bim --ideal-fec-btb-no-sql; target idealFecBtbSql=false in both config.ini and config.json.

## Statistics to validate

| Statistic | Configured instance | Source block/table | Expected meaning | Validation |
| --- | --- | --- | --- | --- |
| selections | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / selections | Online selected virtual FEC lines | Counter closures below |
| selectionUnmapped | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / selectionUnmapped | Selected lines without a virtual identity | Counter closures below |
| boundaryUnknown | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / boundaryUnknown | Selected lines without a trusted instruction boundary | Counter closures below |
| readFailures | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / readFailures | Functional code reads that failed | Counter closures below |
| codeVersions | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / codeVersions | New byte-verified code versions | Counter closures below |
| decodedBranches | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / decodedBranches | Direct branch metadata decoded online | Counter closures below |
| fecVisits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / fecVisits | Dynamic selected source-line visits: thread/FTQ/VA/visit | Counter closures below |
| branchVisits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / branchVisits | FEC visits with at least one branch | Counter closures below |
| btbMissVisits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / btbMissVisits | FEC visits with at least one main-and-victim BTB miss | Counter closures below |
| btbMissEvents | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / btbMissEvents | Branch BTB miss events within FEC visits | Counter closures below |
| conditionalMissVisits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / conditionalMissVisits | FEC visits with a conditional BTB miss | Counter closures below |
| coldCond | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / coldCond | First conditional miss in visit has no committed direction | Counter closures below |
| historyTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / historyTaken | First conditional miss in visit last committed taken | Counter closures below |
| historyNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / historyNotTaken | First conditional miss in visit last committed not taken | Counter closures below |
| baseOnly | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / baseOnly | Miss visits selected only as base | Counter closures below |
| maskOnly | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / maskOnly | Miss visits selected only as mask | Counter closures below |
| baseAndMask | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / baseAndMask | Miss visits selected as both base and mask | Counter closures below |
| unknownSource | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / unknownSource | Miss visits with unknown selection source | Counter closures below |
| metadataHits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / metadataHits | Actual predictor fallback metadata hits | Counter closures below |
| predictedTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / predictedTaken | Fallback metadata hits predicted taken by normal direction predictor | Counter closures below |
| predictedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / predictedNotTaken | Fallback metadata hits predicted not taken | Counter closures below |
| takenRecovered | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / takenRecovered | Early fallback hits committed taken with predicted direct target | Counter closures below |
| counterfactualMetadataTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / counterfactualMetadataTaken | Fallback metadata hits committed taken irrespective of direction prediction | Counter closures below |
| uncoveredIndirect | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / uncoveredIndirect | Indirect miss events without an ideal dynamic target | Counter closures below |
| uncoveredReturn | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / uncoveredReturn | Return miss events without an ideal dynamic target | Counter closures below |
| uncoveredUnknown | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / uncoveredUnknown | Other branch miss events without ideal metadata | Counter closures below |
| demandVisits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / demandVisits | FEC visits associated with real L1-I demand access | Counter closures below |
| demandEvents | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / demandEvents | Real L1-I demand access events associated with FEC visits | Counter closures below |
| demandUnmatched | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / demandUnmatched | Demand accesses lacking a matching FEC visit | Counter closures below |
| metadataMismatch | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / metadataMismatch | Metadata disagreement with live instruction predecode | Counter closures below |
| predTakenActualTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / predTakenActualTaken | Metadata hits predicted taken and committed taken | Counter closures below |
| predTakenActualNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / predTakenActualNotTaken | Metadata hits predicted taken and committed not taken | Counter closures below |
| predNotTakenActualTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / predNotTakenActualTaken | Metadata hits predicted not-taken and committed taken | Counter closures below |
| predNotTakenActualNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / predNotTakenActualNotTaken | Metadata hits predicted not-taken and committed not taken | Counter closures below |
| squashedMetadataHits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / squashedMetadataHits | Metadata hits removed by a squash before commit | Counter closures below |
| unresolvedMetadataHits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / unresolvedMetadataHits | Metadata hits still awaiting commit or squash at this dump | Counter closures below |
| coalescedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / coalescedNotTaken | Ideal not-taken conditional predictions merged into an FT | Counter closures below |
| mainBtbPromotions | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / mainBtbPromotions | Ideal taken direct branches promoted into the main BTB | Counter closures below |
| bimSnapshots | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimSnapshots | FEC conditional branches with a captured BIM state | Counter closures below |
| bimUnsupported | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimUnsupported | FEC conditional branches without a BIM interface | Counter closures below |
| bimWarmupHits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimWarmupHits | FEC metadata hits using a side BIM state | Counter closures below |
| bimPredictedTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimPredictedTaken | Consumed side BIM input has a taken prediction bit | Counter closures below |
| bimPredictedNotTaken | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimPredictedNotTaken | Consumed side BIM input has a not-taken prediction bit | Counter closures below |
| bimTrainingUpdates | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimTrainingUpdates | Committed conditional outcomes trained in online BIM history | Counter closures below |
| bimColdHits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimColdHits | Consumed BIM states have no committed per-branch training | Counter closures below |
| bimTrainedHits | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimTrainedHits | Consumed BIM states have committed per-branch training | Counter closures below |
| bimFinalDisagreements | board.processor.cores1.core.branchPred.idealFecBtb | final stats.txt / bimFinalDisagreements | Final direction differs from consumed BIM input | Counter closures below |

- miss_visits <= branch_visits <= fec_visits; miss_events >= miss_visits.
- coldCond+historyTaken+historyNotTaken=conditionalMissVisits; baseOnly+maskOnly+baseAndMask+unknownSource=btbMissVisits.
- predictedTaken+predictedNotTaken=metadataHits; four committed outcome quadrants+squashedMetadataHits+unresolvedMetadataHits=metadataHits.
- takenRecovered=predTakenActualTaken <= metadataHits; counterfactualMetadataTaken=predTakenActualTaken+predNotTakenActualTaken; coalescedNotTaken=predictedNotTaken.
- metadataHits+uncoveredIndirect+uncoveredReturn+uncoveredUnknown=btbMissEvents; metadataMismatch=0.
- bimPredictedTaken+bimPredictedNotTaken=bimWarmupHits; bimColdHits+bimTrainedHits=bimWarmupHits; bimWarmupHits<=metadataHits; bimFinalDisagreements<=bimWarmupHits; bimUnsupported=0.
- SQL disabled mode requires no ideal-fec-btb.sqlite, WAL or SHM file. Missing fields/config mistakes/closure failures invalidate the arm.
- No event rows/timestamps in the formal no-SQL arm: SQLite integrity/DB-counter joins and event timestamp relations are not applicable. Same-binary SQL-on directed and smoke retain those semantic checks.

## Smoke validation and copyable commands

```bash
scons -C /tmp/gem5-ideal-fec-btb-bim-nosql-20261007-115307 build/X86/gem5.fast -j32 PYTHON_CONFIG=python3.12-config
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py prepare --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/smoke-nosql --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/binary/gem5.fast --config /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/configuration/gem5-configs/svr-simpoint-run-x86.py --smoke --bim --no-sql --jobs 1 --admission-scope experiment
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/smoke-nosql
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/smoke-nosql
```

- Same SQL-on smoke: prepare a separate smoke-sql directory with the same command but omit --no-sql; require identical ROI cycles/IPC/FEC-stall/L1-I misses and metadata/BIM counters.
- Expected: end of SimPoint interval; correct core/PDIP instances; zero metadataMismatch/readFailures/bimUnsupported, nonzero metadata and BIM activity, all counter closures, no SQLite artifacts for SQL-off.
- Result: pending build/directed/FS acceptance.

## Formal acceptance and commands

```bash
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py prepare --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/binary/gem5.fast --config /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/configuration/gem5-configs/svr-simpoint-run-x86.py --bim --no-sql --jobs 11 --admission-scope experiment --smoke-certificate /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/smoke-nosql/validation.json
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal
```

- Every one of 11 logs must have end of SimPoint interval; final stats block and instructions=100M +/-12; correct generated config; all applicable counter closures; SQL output absent; zero owned residual runner/gem5 processes.
- Timeout or failure stops all owned process groups; no result directory reuse and no partial normalized/aggregate claims.
- Output: validation.json, per-workload-raw.csv, cycles-fec-stall.png/pdf, hit-lifecycle.png/pdf. Raw command generates both CSV and figures after full acceptance.
- Baseline role: historical unified-trigger T0 supplies frozen configuration/workload inputs only; binary differs. No baseline rerun, speedup, IPC-growth or GeoMean in this arm.

## Final result

- Completed/total: pending.
- Failures/retries: none in this new experiment.
- Residual processes: pending formal completion; prior 1055 processes stopped.
- Interpretation: pending validation and formal completion; no performance conclusion.

- Build correction: the first clean-HEAD source overlay failed because the accepted snapshot call-region prefetcher depends on retained MSHR/cache-access probe fields. No simulation was launched from that attempt. Rebuild uses the entire accepted source snapshot, updated ideal_fec_btb.cc from 1802fc13ec and only the SQL parameter/wiring; built-source-vs-1802fc13ec.patch records all inherited dependency differences.

- Build accepted: isolated build.log ends with scons: done building targets.
- Frozen binary SHA256: 0c9fd59ce08bd4dbeb6dbd123377c8bd35e2586abb3425b956119122aeb1aeca
- Counter acceptance tests: 15/15 passed; see acceptance-tests.log.

- Directed accepted: TAGE/SCL SQL-on/off all 47 ideal counters match; SQL-on schema3 BIM/index/transition closures pass; SQL-off has no DB files; normal main BTB hit is protected; unsupported BIM raises the expected fatal.

- Short FS acceptance: SQL-on and SQL-off benchbase-noop/0 each complete 1/1. All 52 numeric metric/counter fields match exactly, including cycles/IPC/FEC stall/L1-I misses and all ideal/BIM counters; metadataMismatch/readFailures/bimUnsupported=0; no SQLite files in SQL-off. See smoke-equivalence.json and both validation.json certificates.
- One Python path-type acceptance error was fixed and revalidated on the completed no-SQL smoke without a simulator retry; acceptance tests now 16/16.
