# Experiment record

## Identity and timing

- Experiment ID: prefetch-metrics-v2-final-smoke-20261009-2227
- Status: complete (bounded validation only)
- Purpose: validate per-child FDIP/PDIP/CRFT metrics and migrated data2 inputs.
- Hypothesis or question: actual extracted MSHR targets, cache admission and ready ticks provide independent, mutually exclusive request outcomes and shared demand coverage.
- Start time (ISO 8601 with timezone): 2026-10-09T22:27:00+08:00
- End time (ISO 8601 with timezone): 2026-10-09T22:32:17+08:00
- Replacement experiment, if rejected: supersedes the 2105/2201 preliminary metric validations after attribution-boundary revision; input-path validation remains valid.

## Source and binary

- Repository branch: pdip
- Source commit: 0b5551881e plus dirty source; source-built.patch, source-status.txt and source-untracked.tar preserve the actual build inputs.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-final-smoke-20261009-2227/binary/gem5.fast
- Binary SHA256: 58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py; core1 O3 2GHz, width12, ROB512, FTQ24, BTB8192, 64B lines; PDIP unified-trigger/512x8/tag10/train25%, physical targets; CRFT512x8/PFQ40/TQ40/budget4. SQL/source-relative/timely-trigger/FEC-BTB/ideal/victim disabled. SE uses frozen runtime/prefetch_metrics_v2_smoke.py with 1KiB L1I and nested-calls.

## Scope and launch

- Workload/SimPoint list: SE fdip/pdip/crft/crft-reset/pdip-nosnoop/crft-standalone; FS Verilator SID0 and TPCC2 SID2, each fdip/pdip/crft.
- Warmup instructions: no formal warmup; SE explicit stats reset exercises carry-in.
- Measurement instructions: no performance measurement; FS --test-insts 1000000, SE bounded program exit.
- Per-workload timeout: SE120s; FS600s.
- Concurrency: FS --jobs16, at most three children; SE sequential.
- Launch command: `bash results/prefetch_reproduction/05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/launch-smoke.sh` (tests only; completed output refuses reuse; prepare a new ID to rerun).
- Inputs: /data2/cpu_workload/gem5/server_workload/{kernel,disk,checkpoints,simpoints}; both amd64 and amd64-java final kernel/disk files exist. Historical result roots are unchanged.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| dequeued/accepted/duplicateDropped/reasons | actual L1I child and Multi paths from config.json | cache admission | Q/A/D, real owner RequestPtr | Q=A+D; accepted=HardPFReq requestor MSHR allocations; wrapper=sum(children) |
| timelyUseful/lateUseful/unused/otherClosed/unknown/pending | each child prefetchMetricsV2 | request identity, extracted service targets, ready tick, removal | accepted ROI cohort T/L/N/O/X/P | A=T+L+N+O+X+P; L=lateMshr+lateReady; O=Invalidated+NoFill+Error; smoke unknown0 |
| carryInTimely/Late/Closed | each child | tracker epoch reset | pre-reset accepted requests excluded from ROI outcomes | reset case nonzero carry-in, no ROI closure leakage |
| timelyEpisodes/demandEpisodes/demandMissEpisodes/demandUnknownEpisodes | child contribution and shared denominator | first demand per supply/residency generation | speculative instruction demand supply | E=sum(child H)+M+Xd; coalesced/repeated demands once |
| candidate bins | each child | enqueue/FTQ line candidates | upstream cohort | candidates=merged+filtered+translationStarted+physicalCandidates |
| translation bins/ticks | each child | request creation and translation callback | upstream translation cohort | started=success+failed+pending; PDIP T0 started/ticks0 |
| PFQ bins/ticks/preQueueDropped | each child | queue lifetime | upstream PFQ cohort | enqueued=dequeued+canceled+pending; physical+translationSuccess+translationFailed=enqueued+preQueueDropped |
| timing samples/ticks/formulas | each child | first demand, actual whenReady and fill | accuracy=(T+L)/A; timelyRate=T/(T+L); timelyCoverage=H/E | samples=T+L; formulas match raw counters; denominator0 emits NaN |

### Smoke validation

- Smoke command: launch-smoke.sh above; `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/metrics_v2.test.opt -j32`; `build/X86/mem/cache/prefetch/metrics_v2.test.opt`; `python3 util/prefetch_reproduction/plots/05_smoke_setup/test_workload_paths.py`.
- Expected completion marker: SE last active thread context exit0; FS exactly one end of short instruction test, core1 instructions [1000000,1000012].
- Expected values, bounds, or closure relations: all table invariants for every complete stats block, emitted configured instance; reset carry-in/non-snoop duplicates nonzero; standalone attribution; lateReady separate from lateMshr.
- Smoke result and evidence: build exit0, 18/18 lifecycle unit tests, 6/6 path regression tests, 6/6 SE and 6/6 FS passed. Validator checks all stats blocks and 20 child rows; requestor admission, child sums, outcomes, coverage, upstream cohorts and formulas close. Reset carry-in, all three duplicate reasons, lateReady and standalone CRFT are exercised; unknown accepted closures are zero. No task-owned runner/gem5 remains, SQL produced no database.

## Formal acceptance gate

- Required completion marker for every workload: smoke markers above; formal matrix not launched.
- Required nonempty files: stats.txt/config.json, FS gem5.log/command.json/exit-status.json/time.txt, SE adjacent log.
- Required database integrity checks: SQL disabled; any SQLite must pass integrity_check.
- Required residual-process check: no runner/gem5 using this directory after tests.
- Required completed/total count: 6/6 SE, 6/6 FS, 18/18 C++, 6/6 path tests.

## Analysis and outputs

- Completion-check command: `bash results/prefetch_reproduction/05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/check-smoke.sh`.
- Analysis/CSV command: same check-smoke.sh, repeated explicit --run-dir selects actual config paths and validates every complete stats block.
- Figure command: same command writes analysis/metrics-v2.png and metrics-v2.pdf.
- Expected per-workload tables/figures: analysis/metrics-v2.csv, validation.json, metrics-v2.png/pdf; unit-tests.log, path-tests.log.
- Normalization and GeoMean rule: no normalized performance metric or GeoMean for bounded smoke.
- Known limitations and unknown_or_overlap cases: demand includes speculative fetch; checkpoint residents without timing provenance count as demandUnknownEpisodes. Pending censors accuracy; carry-in may contribute demand coverage. Incremental coverage/performance require same-binary formal controls.

## Final result

- Final status: complete (instrumentation/input validation, no formal matrix).
- Final category: 05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227. Recorded command.json/config paths retain the original 06_running launch path; the archived check script resolves its own directory. No process was using the output when moved.
- Completed/total: 18/18 C++, 6/6 path tests, 6/6 SE, 6/6 FS; failures0, retries0, task-owned residual processes0.
- Failed or retried workloads: none in this directory.
- Evidence links: binary/SHA256SUMS, runtime/, configuration/, source-built.patch, source-untracked.tar, unit-tests.log, path-tests.log, analysis/metrics-v2.csv, analysis/validation.json, analysis/metrics-v2.png/pdf. Figure labels include workload/arm/child and were visually checked.
- Per-case child evidence (bounded FS counts, not performance): Verilator PDIP A259=T141+L34+N84; CRFT A135=T92+L4+N39. TPCC2 PDIP A2421=T1195+L407+N813+P6; CRFT A4609=T3880+L108+N618+P3. FDIP rows for every arm and all SE cases are retained in the CSV.
- Build provenance limitation: validation uses the actual dirty worktree, with frozen patch and untracked sources. The instrumentation commit excludes existing SQL, CPU and CRFT index changes; a pristine-checkout build is not asserted.
- Runner/static verification: Python compile and bash syntax checks passed; mocked process validation confirms frozen TPCC runner uses manifest.repo as cwd without spawning gem5.
- Interpretation: instrumentation and input compatibility only.
- Causal/performance claims and limits: no formal performance or causal result from this test.
