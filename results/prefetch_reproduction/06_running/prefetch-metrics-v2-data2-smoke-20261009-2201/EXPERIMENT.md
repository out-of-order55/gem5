# Experiment record

> Metrics validation superseded on 2026-10-09T22:32:17+08:00 by
> `05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227` after demand-episode and exact
> service-target attribution revisions. Preliminary metric artifacts are
> rejected, removed, and excluded from final validation and reports; 11 input sets, 33 dry-run
> commands, path tests and kernel/disk migration evidence remain valid.

## Identity and timing

- Experiment ID: prefetch-metrics-v2-data2-smoke-20261009-2201
- Status: rejected (preliminary metric validation); independent input-path checks passed.
- Purpose: validate migrated data2 inputs and actual per-child metrics V2 FS statistics.
- Hypothesis or question: FDIP, FDIP+PDIP T0 and FDIP+CRFT share cache admission/outcome definitions and preserve independent child attribution.
- Start time (ISO 8601 with timezone): 2026-10-09T22:01:00+08:00
- End time (ISO 8601 with timezone): 2026-10-09T22:08:00+08:00
- Replacement experiment, if rejected: replaces old-root FS attempt in prefetch-metrics-v2-smoke-20261009-2105 (no gem5 spawned); existing SE tests remain valid.

## Source and binary

- Repository branch: pdip
- Source commit: a27650e3f9 plus preexisting dirty source and verified metrics V2 patch; exact source evidence saved in this directory.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/binary/gem5.fast
- Binary SHA256: aafcc515cb618972eea93dc2cd4d400be2a2d8374597a4f78fc39fda6c08e57a
- Configuration file and relevant parameters: configuration/svr-simpoint-run-x86.py and util frozen from validated CRFT-history setup; runtime runner/common use migrated paths. Core1 O3 2GHz/width12/ROB512/FTQ24, 64B cache lines, BTB8192; PDIP unified-trigger/512x8/tag10/25% training/source-relative off/timely-trigger off; CRFT512x8, PFQ40/TQ40, budget4. SQL/FEC-BTB/ideal/victim off.

## Scope and launch

- Workload/SimPoint list: Verilator SID0 and TPCC2 SID2, each fdip/pdip/crft; validation only.
- Warmup instructions: no formal warmup, --test-insts mode.
- Measurement instructions: no performance measurement; 1000000 committed core1 instructions per smoke case.
- Per-workload timeout: 600s.
- Concurrency: --jobs 16, at most three gem5 children at a time.
- Launch command: bounded agent-authorized tests below. TPCC2 starts only after migrated Java disk.img exists; never use the temporary rsync file.

```sh
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/runtime/run_prefetchers.py --config fdip --config pdip --config crft --workload verilator --quick-points results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/quick-points.csv --jobs 16 --timeout 600 --test-insts 1000000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-verilator
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/runtime/run_prefetchers.py --config fdip --config pdip --config crft --workload benchbase-tpcc2.no_security_features --quick-points results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/quick-points.csv --jobs 16 --timeout 600 --test-insts 1000000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-tpcc2
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| dequeued/accepted/duplicateDropped/reason bins | actual core1 L1I MultiPrefetcher and child paths from config.json | explicit common cache admission | Q/A/D, duplicate cache/MSHR/WB rejection | Q=A+D; wrapper=sum(children); accepted=cache HardPFReq requestor MSHR allocation |
| timelyUseful/lateUseful/unused/otherClosed/unknown/pending | each child's prefetchMetricsV2 | retained RequestPtr and secure physical supply generation | ROI accepted cohort T/L/N/O/X/P | A=T+L+N+O+X+P; late=Mshr+Ready; other=Invalidated+NoFill+Error; unknown=0 in smoke |
| carryInTimely/carryInLate/carryInClosed | each child | tracker epoch reset with live identities | pre-ROI requests excluded from accepted cohort | independent SE reset already exercises carry-in |
| timelyEpisodes/demandEpisodes/demandMissEpisodes/demandUnknownEpisodes | child contribution and shared cache denominator | first actual instruction demand per supply generation | observed timely contribution, speculative fetch included | E=sum(child H)+M+Xd; repeated/coalesced demands not duplicate episodes |
| candidates/candidateMerged/candidateFiltered/translationStarted/physicalCandidates | each child | enqueue/FTQ target candidates | upstream cohort independent of accepted cohort | C=merged+filtered+translation+physical |
| translationSuccess/translationFailed/translationPending/translationTicks | each child | start/callback and retained cohort epoch | translation outcomes/latency | started=success+failed+pending; PDIP T0 started/ticks=0 |
| pfqEnqueued/pfqDequeued/pfqCanceled/pfqPending/preQueueDropped/pfqWaitTicks | each child | PFQ lifetime | candidate ROI cohort | enqueued=dequeued+canceled+pending; physical+success+failed=enqueued+preQueueDropped |
| timing samples/ticks and formulas | each child | actual ready tick and first demand arrival | accuracy=(T+L)/A; timelyRate=T/(T+L); timelyCoverage=H/E | formula agrees with raw counters; zero denominators NaN/N/A; firstDemandSamples=T+L |

### Smoke validation

- Smoke command: above two commands plus `python3 util/prefetch_reproduction/plots/05_smoke_setup/test_workload_paths.py`; metrics V2 unit/SE evidence in preceding directory.
- Expected completion marker: exactly one end of short instruction test per FS case; core1 instructions in [1000000,1000012].
- Expected values, bounds, or closure relations: table above, actual config instance and final complete stats block required.
- Smoke result and evidence: 6/6 FS exit0 and unique short-test marker; actual core1 config paths, cache requestor accepted counts and every formula/counter closure passed in analysis/validation.json. Same-binary 17/17 C++ and 6/6 SE cases passed; 6/6 migrated/legacy/direct-bundle path tests passed. 11/11 quick-point input file sets exist; 33/33 three-arm dry-run commands use data2 kernel/disk/checkpoint/SimPoint paths. Source/bin preserved with no unrelated worktree cleanup.

## Formal acceptance gate

- Required completion marker for every workload: FS smoke marker above; formal scope not launched.
- Required nonempty files: stats.txt/config.json/gem5.log/command.json/exit-status.json/time.txt.
- Required database integrity checks: SQL disabled; any SQLite must pass integrity_check.
- Required residual-process check: no runner/gem5 child referencing this directory when complete.
- Required completed/total count: 6/6 FS cases; 17/17 C++ + 6/6 SE + 6/6 input-path tests referenced.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-verilator/verilator/fdip/simpoint-0 --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-verilator/verilator/pdip/simpoint-0 --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-verilator/verilator/crft/simpoint-0 --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-tpcc2/benchbase-tpcc2.no_security_features/fdip/simpoint-2 --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-tpcc2/benchbase-tpcc2.no_security_features/pdip/simpoint-2 --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/fs-tpcc2/benchbase-tpcc2.no_security_features/crft/simpoint-2 --out results/prefetch_reproduction/06_running/prefetch-metrics-v2-data2-smoke-20261009-2201/analysis`
- Analysis/CSV command: same validator, selects config paths and last complete block; checks all complete blocks.
- Figure command: same validator writes metrics-v2.png/pdf.
- Expected per-workload tables/figures: analysis/metrics-v2.csv, validation.json, metrics-v2.png/pdf.
- Normalization and GeoMean rule: none for smoke; no speedup or causal claim.
- Known limitations and unknown_or_overlap cases: initial checkpoint residents without timing provenance are demandUnknownEpisodes; contribution includes unconsumed carry-in; incremental coverage requires same-binary formal controls.

## Final result

- Final status: rejected for preliminary metric validation; final 2227 smoke replaces it. Valid input-path evidence retained, rejected metric raw outputs and binary removed.
- Completed/total: 6/6 FS, 17/17 C++, 6/6 SE, 6/6 path tests. No residual task-owned runner/gem5 process; no SQLite produced.
- Failed or retried workloads: original FS attempt skipped all workloads because old paths no longer existed; no gem5 process or stats produced.
- Evidence links: runtime/, configuration/, binary/SHA256SUMS, path-tests.log, dry-run-33-commands.log, source-built.patch, source-untracked.tar, analysis/metrics-v2.csv, validation.json, metrics-v2.png/pdf.
- Interpretation: Verilator PDIP accepted259=timely141+late34+unused84; CRFT135=92+4+39. TPCC2 PDIP2421=1195+407+813+pending6; CRFT4609=3880+108+618+pending3. These are bounded smoke event counts, not workload performance or formal coverage estimates. Child and wrapper attribution closures pass; lateReady is exercised separately from MSHR wait. Timeliness of these short request cohorts cannot explain old 100M speedup results.
- Causal/performance claims and limits: bounded instrumentation/input-path validation only.
