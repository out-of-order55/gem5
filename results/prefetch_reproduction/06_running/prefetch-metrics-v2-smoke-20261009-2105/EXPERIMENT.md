# Experiment record

> Metrics validation superseded on 2026-10-09T22:32:17+08:00 by
> `05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227`: demand episodes must survive
> later admission, and response attribution must use extracted service targets.
> Preliminary metric artifacts are rejected, removed, and excluded from final validation and reports.
> The pre-edit snapshots document the unrelated dirty worktree; path migration
> checks remain valid. No formal result was produced here.

## Identity and timing

- Experiment ID: prefetch-metrics-v2-smoke-20261009-2105
- Status: rejected (preliminary metric validation); replaced by final 2227 smoke.
- Purpose: validate shared cache-side per-child instruction-prefetch metrics.
- Hypothesis or question: actual supplying requests can be attributed to FDIP, PDIP and CRFT without duplicate credit, warmup mixing or squash-dependent loss.
- Start time (ISO 8601 with timezone): 2026-10-09T21:05:44+08:00
- End time (ISO 8601 with timezone): 2026-10-09T22:08:00+08:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: a27650e3f9 plus preserved preexisting dirty source and task patch.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/binary/gem5.fast
- Binary SHA256: recorded in binary/SHA256SUMS before launch.
- Configuration file and relevant parameters: bounded SE multi-child smoke and frozen existing FS setup; PDIP unified-trigger, source-relative disabled, BTB8192; CRFT FEC-BTB disabled.

## Scope and launch

- Workload/SimPoint list: 17 synthetic lifecycle unit tests; six nested-calls SE cases fdip/pdip/crft/crft-reset/pdip-nosnoop/crft-standalone. Old-root TPCC2 FS attempt spawned no gem5 because inputs migrated; new data2 FS validation lives in prefetch-metrics-v2-data2-smoke-20261009-2201.
- Warmup instructions: no formal ROI; SE explicit stats reset tests carry-in; FS --test-insts validation only.
- Measurement instructions: no performance measurement; bounded FS 1000000 instructions, SE complete bounded test binary.
- Per-workload timeout: SE 120s; FS 600s.
- Concurrency: FS --jobs 16, at most three actual jobs; sequential SE.
- Launch command: exact smoke commands recorded before launching; formal launch is outside scope and must be user-executed through run_experiment.sh.

```sh
timeout --foreground 120s results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/binary/gem5.fast --outdir=results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-fdip util/prefetch_reproduction/plots/05_smoke_setup/prefetch_metrics_v2_smoke.py --binary results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/binary/nested-calls --arm fdip
# Repeat using new --outdir=se-pdip / se-crft and --arm pdip / crft.
# Reset case: --outdir=se-crft-reset --arm crft --reset-tick 100000000.
# Duplicate case: --outdir=se-pdip-nosnoop --arm pdip --no-snoop.
# Standalone case: --outdir=se-crft-standalone --arm crft --standalone.
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/runtime/run_prefetchers.py --config fdip --config pdip --config crft --workload benchbase-tpcc2.no_security_features --quick-points results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/quick-points.csv --jobs 16 --timeout 600 --test-insts 1000000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/fs-1m
```

## Statistics to validate

All V2 counts are emitted under the named `prefetchMetricsV2` group of the actual cache prefetcher and each child in config.json. Only timing instruction-read requests are demand episodes; speculative fetches are included. Source: MetricsV2 tracker and explicit cache admission/demand/response/removal calls. Final complete stats block is selected, never concatenated.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| dequeued/accepted/duplicateDropped | L1I wrapper and each child | common admission calls | Q/A/D; cache, MSHR, WB rejection bins | Q=A+D; wrapper=sum(children) |
| timelyUseful/lateUseful/unused/otherClosed/unknown/pending | each child | actual request identity and supply generation | T/L/N/O/X/P for ROI acceptance cohort | A=T+L+N+O+X+P |
| lateMshr/lateReady | each child | MSHR serviced demand / resident whenReady | exclusive late reason | L=lateMshr+lateReady |
| otherInvalidated/otherNoFill/otherError | each child | removal/response | exclusive non-use closures | O=sum(reason bins) |
| carryInTimely/carryInLate/carryInClosed | each child | live pre-reset request | excluded from ROI accepted outcomes | reset preserves live identity |
| timelyEpisodes/demandEpisodes/demandMissEpisodes/demandUnknownEpisodes | each child and shared cache domain | first demand of supply generation | coverage uses ROI episodes, including carry-in | E=sum(child H)+M+Xd |
| acceptToFillTicks/fillSamples/acceptToDemandTicks/firstDemandSamples/readyLeadTicks/lateWaitTicks | each child | accepted tick, demand arrival, fill and whenReady | latency diagnostics; ticks, not CPU cycles | nonnegative; firstDemandSamples=T+L |
| candidates/candidateMerged/candidateFiltered/translationStarted/physicalCandidates | each child | enqueue entry and FTQ candidate enumeration | upstream candidate cohort | C=merged+filtered+translationStarted+physicalCandidates |
| translationSuccess/translationFailed/translationPending/translationTicks | each child | start/callback, retaining epoch | started-inside-ROI cohort and latency | started=success+failed+pending; PDIP T0 zero |
| pfqEnqueued/pfqDequeued/pfqCanceled/pfqPending/preQueueDropped/pfqWaitTicks | each child | translation/physical enqueue, dequeue/cancel | candidate-inside-ROI cohort, distinct from acceptance cohort | enqueued=dequeued+canceled+pending; physical+success+failed=enqueued+preQueueDropped |

### Smoke validation

- Smoke command: `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/metrics_v2.test.opt -j32`; run GTest; bounded SE/FS commands to be recorded before launch.
- Expected completion marker: SE exiting with last active thread context code0; FS end of short instruction test; all unit tests pass.
- Expected values, bounds, or closure relations: table above; tests exercise future whenReady, MSHR merges, duplicate children, secure lines, repeat use/refetch, errors/no allocation, invalidation, reset carry-in and accepted lifetime independent of squashed owners.
- Smoke result and evidence: build.log passed; unit-tests.log 17/17; 6/6 SE exit0. analysis-se/validation.json validates every complete block, actual configured instance, formulas, requestor allocation and all lifecycle/candidate/translation/PFQ closures. CRFT standalone accepted308=timely4+late298+unused4+pending2; reset emits carryInLate1 separately from ROI outcomes; nosnoop has duplicate drops; PDIP T0 translationStarted/translationTicks0. All accepted unknown0.

## Formal acceptance gate

- Required completion marker for every workload: above smoke markers; no formal matrix launched.
- Required nonempty files: gem5.log, stats.txt, config.json, validation JSON/CSV.
- Required database integrity checks: any SQLite must pass integrity_check; SQL disabled in these tests.
- Required residual-process check: no task-owned build/runner/gem5 process after completion.
- Required completed/total count: 17/17 unit tests, 6/6 SE. FS replaced by new data2 directory, excluded from this SE acceptance scope.

## Analysis and outputs

- Completion-check command: validator below.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-fdip --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-pdip --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-crft --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-crft-reset --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-pdip-nosnoop --run-dir results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/se-crft-standalone --out results/prefetch_reproduction/06_running/prefetch-metrics-v2-smoke-20261009-2105/analysis-se`
- Figure command: same validator generates per-case PNG/PDF.
- Expected per-workload tables/figures: metrics-v2.csv, validation.json, metrics-v2.png/pdf.
- Normalization and GeoMean rule: no performance normalization or speedup from bounded smoke.
- Known limitations and unknown_or_overlap cases: initial residents without timing provenance are unknown demand episodes; coverage contribution is observational, incremental coverage requires same-binary control runs.

## Final result

- Final status: rejected for preliminary metric validation; final 2227 smoke replaces it. Source/pre-edit/build/path evidence retained, rejected metric raw outputs and binary removed.
- Completed/total: 17/17 unit tests and 6/6 SE; no task-owned process left. No SQLite produced.
- Failed or retried workloads: no SE/unit failure. Old-root FS runner skipped TPCC2 because checkpoint path migrated; no gem5 or stats created. Path parser fixed and data2 inputs validated separately; no artifact mixing.
- Evidence links: pre-edit/, preexisting-source.patch, build.log, unit-tests.log, binary/SHA256SUMS, analysis-se/metrics-v2.csv, validation.json, metrics-v2.png/pdf.
- Interpretation: counter definitions, instance emission, strict ready-time classification, attribution, carry-in and closures validated. Existing predictor algorithm/legacy feedback unchanged.
- Causal/performance claims and limits: instrumentation validation only; historical measurements cannot contain these new counters.
