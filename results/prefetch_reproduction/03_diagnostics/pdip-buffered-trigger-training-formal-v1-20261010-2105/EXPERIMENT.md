# Experiment record

## Identity and timing

- Experiment ID: `pdip-buffered-trigger-training-formal-v1-20261010-2105`
- Status: `complete`
- Purpose: Measure PDIP with CRFT-style buffered selection of original `resteer`/`lastTaken` training triggers.
- Hypothesis or question: Selecting the latest trigger with at least 40 cycles of lead improves training timeliness while preserving the existing PDIP lookup and issue path.
- Preflight time (ISO 8601 with timezone): `2026-10-10T21:05:00+08:00`
- Start time (ISO 8601 with timezone): `2026-10-10T21:44:25+08:00` (actual user launch)
- End time (ISO 8601 with timezone): `2026-10-11T00:13:35+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `304e81ce6e66d7467bfe688c23554e33e3e4465f` plus the working-tree changes under test
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `509298471ebd5d3377b0d46e2e8fb216cc8299bfbf5c5f0db17f2dd8a7deb260`
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; FDIP+PDIP, `pdip_key_mode=unified-trigger`, 512 sets x 8 ways, 10-bit tags, 25% training, primary BTB 8192, source-relative/timely/FEC-BTB/victim-BTB disabled, buffered trigger entries 6, estimated service latency 40 cycles.

## Scope and launch

- Workload/SimPoint list: the fixed 11-workload quick-point set from `results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv`: `verilator`, `kafka.final`, `benchbase-tpcc2.no_security_features`, `tomcat.dacapo-new`, `benchbase-ycsb`, `benchbase-twitter`, `benchbase-voter`, `benchbase-smallbank`, `benchbase-tatp`, `benchbase-sibench`, `benchbase-noop`.
- Warmup instructions: 10,000,000 per SimPoint
- Measurement instructions: 100,000,000 per SimPoint
- Per-workload timeout: 24,000 seconds
- Concurrency: wrapper 11 jobs; inner runner 11 jobs
- Launch command: historical user-executed command from `/data1/GB/gem5`, retained below. This output is complete and archived; a rerun requires a new experiment ID and directory.

```bash
util/prefetch_reproduction/run_experiment.sh run \
  --out results/prefetch_reproduction/06_running/pdip-buffered-trigger-training-formal-v1-20261010-2105 \
  --expected-runs 11 --jobs 11 --interval 30 --wall-timeout 604800 -- \
  python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip \
  --pdip-profile buffered-trigger \
  --workload verilator \
  --workload kafka.final \
  --workload benchbase-tpcc2.no_security_features \
  --workload tomcat.dacapo-new \
  --workload benchbase-ycsb \
  --workload benchbase-twitter \
  --workload benchbase-voter \
  --workload benchbase-smallbank \
  --workload benchbase-tatp \
  --workload benchbase-sibench \
  --workload benchbase-noop \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --btb-entries 8192 --jobs 11 --timeout 24000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --out results/prefetch_reproduction/06_running/pdip-buffered-trigger-training-formal-v1-20261010-2105/formal
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `bufferedTriggerObserved` | measurement-core PDIP instance | `notifyFTQInsert()` | Original valid `resteer`/`lastTaken` trigger instances retained | `observed` counts FTQ insertion snapshots, including repeated trigger addresses; not distinct triggers |
| `bufferedTriggerSelected` | measurement-core PDIP instance | `selectBufferedTrigger()` | I-cache misses assigned a buffered trigger before FEC eligibility filtering | `timely + fallback = selected`; lead histogram samples = selected |
| `bufferedTriggerTimelySelected` | measurement-core PDIP instance | deadline branch | Selected trigger has 40-cycle lead | `readyTick <= missTick - 40 cycles` |
| `bufferedTriggerFallback` | measurement-core PDIP instance | fallback branch | Earliest valid pre-miss trigger when deadline has no candidate | `readyTick <= missTick` |
| `bufferedTriggerNoEligibleHistory` | measurement-core PDIP instance | no-candidate branch | No non-squashed original trigger in the bounded buffer | Nonnegative |
| `bufferedTriggerSquashed` | measurement-core PDIP instance | `notifyFTQSquash()` | History entries invalidated by squash | Squashed entries are never selected |
| `criticalBlocks`, `trainingEvents` | measurement-core PDIP instance | `finalizeFEC()`/`train()` | Existing PDIP FEC training and table updates | Existing high-cost/backend-stall gates remain unchanged |
| `bufferedTriggerLeadCycles` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | final stats block, sparse histogram | miss minus snapshot ready time in PDIP clock cycles | sum of bins = selected; bins >=40 = timely; bins <40 = fallback |
| `prefetchMetricsV2.*` | measurement-core FDIP/PDIP children and Multi wrapper | warmup and final stats blocks | actual request outcomes, admission and first demand supply | Q=A+D; A=T+L+N+O+X+P; wrapper=sum(children); shared demand denominators and cache requestor acceptance agree |

### Smoke validation

- Smoke command: `python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-trigger-training-v1-20261010-2058/smoke-v2`
- Expected completion marker: `end of short instruction test`
- Expected values, bounds, or closure relations: smoke already passed with `observed=17497`, `selected=19`, `timely=16`, `fallback=3`, `squashed=4086`, and `lead samples=19`.
- Smoke result and evidence: see the completed smoke experiment directory named above.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval`.
- Required nonempty files: every selected SimPoint has `stats.txt`, `gem5.log`, `config.json`; wrapper records `run-status.json`, `launcher.log`, and `progress.log`.
- Required database integrity checks: SQLite integrity only if a debug database is enabled; this command does not enable one.
- Required residual-process check: no wrapper, runner, or gem5 child remains.
- Required completed/total count: 11/11 workload quick-points.

## Analysis and outputs

- Completion-check command: `python3 -m json.tool results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/run-status.json`; the archived status retains the historical launch path. The launcher status subcommand only accepts `06_running/` paths.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_trigger_formal.py --root results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/formal --out /tmp/pdip-buffered-trigger-analysis-recheck-20261011`
- Figure command: the same analysis command generates `buffered-trigger-selection.png/.pdf`, `ipc-by-workload.png/.pdf`, and `pdip-request-outcomes.png/.pdf` in the explicit output directory.
- Expected per-workload tables/figures: `analysis/per-workload.csv`, `analysis/aggregate.json` and the three PNG/PDF pairs. All 11 workload/SimPoint pairs are included.
- Normalization and GeoMean rule: no matched same-binary buffering-disabled T0 arm exists in this run. Historical baselines use different binaries and are excluded; no speedup or GeoMean is published.
- Known limitations and `unknown_or_overlap` cases: buffer selection is counted at I-cache miss arrival, before high-cost/backend-stall FEC eligibility. Six buffer slots store FTQ insertion snapshots, including repeated trigger addresses. The timely-selection percentage is not the timely proportion of final FEC training. No final-training timely/fallback breakdown was instrumented. Legacy `pfUnused` is shared and is not attributed to PDIP; request outcomes use the independent `prefetchMetricsV2` cohort.

## Final result

- Final status: complete, archived in `03_diagnostics` on 2026-10-11 (Asia/Shanghai).
- Completed/total: 11/11; wrapper exit0, failed0, incomplete0, retries0. Every run has one `end of SimPoint interval`, nonempty raw stats/config/command/status, 10M warmup and approximately 100M core1 measurement instructions.
- Failed or retried workloads: none; per-run exit0, not timed out, not cancelled.
- Residual-process check: no wrapper/runner/gem5 processes reference this experiment's original or archived directory, checked before moving output and again during final analysis.
- Configuration: all actual core1 configs pass unified-trigger/512x8/tag10/train25%/targets2, BTB8192, six buffered snapshots, 40-cycle deadline; source-relative/dictionary/timely-trigger/FEC-BTB/oracle/victim modes disabled. SQL files absent.
- Statistic validation: warmup/final metrics V2 closures, cache requestor admission, Multi/child sums and demand denominator closure pass; final IPC matches committed instructions/cycles. Buffer timely+fallback=selected=lead samples; lead histogram bins >=40 match timely and bins <40 match fallback. PDIP queue/accepted/refill/inflight and lookup closures pass. Sibench and TATP each retain one outstanding request at measurement end, included in accepted=refills+inflight.
- Buffer totals: observed=1,355,417,300 FTQ snapshots; selected=17,374,647 I-cache misses; timely=1,788,313 (10.2927% of selected); fallback=15,586,334 (89.7073%); noEligible=1; squashed=345,852,400; lead samples=17,374,647.
- Training: criticalBlocks=1,497,863; trainingEvents=372,065. These are FEC eligibility/update counters and have different denominators from buffer-selected misses.
- PDIP request outcomes: dequeued=11,795,153; accepted=10,134,726; duplicateDropped=1,660,427; timelyUseful=5,384,715; lateUseful=1,452,548; unused=3,297,307; pending=156; otherClosed/unknown=0. V2 pooled accuracy=(T+L)/A=67.4637%; timelyRate=T/(T+L)=78.7554%.
- Evidence links: `run-status.json`, `formal/<workload>/pdip/simpoint-<sid>/`, `analysis/per-workload.csv`, `analysis/aggregate.json`, `analysis/buffered-trigger-selection.png`, `analysis/ipc-by-workload.png`, `analysis/pdip-request-outcomes.png`.
- Interpretation: the buffer selects original resteer/lastTaken snapshots and its counters close. Most selected misses use the fallback because the retained six snapshots do not meet the 40-cycle deadline. This does not measure the final FEC training split or an IPC improvement over unbuffered PDIP.
- Causal/performance claims and limits: no same-binary buffering-disabled T0 comparison, controlled speedup/GeoMean, or reusable baseline registration. The explicitly requested historical per-workload comparison is recorded below.
- Provenance limits: binary SHA256 was recorded before launch and the current build binary independently matches it during this analysis. The formal run did not freeze a pre-launch source/config/binary/input snapshot or record a per-process binary hash; this archive does not retroactively claim those stronger guarantees. Quick-point historical performance/weight columns only select workload/SID and are not used as current measurement data.
- Analysis revision: the initial analysis is retained at `analysis-initial-20261011/`; `analysis/` is the accepted V2-aware result. Script syntax check, full analysis execution, independent V2 closure checks, and PNG visual checks passed. No simulator source or raw statistics changed during analysis.

## Historical original-PDIP comparison (2026-10-11)

- Analysis completed at 2026-10-11T13:13:40+08:00. No new simulation was launched.
- Reference: PDIP arm of `pdip-crft-metrics-v2-11workloads-20261009-2254`, accepted 22/22 matrix, frozen binary SHA256 `58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59` independently matches preflight. All 11 raw instructions/cycles match the canonical 2026-10-08 baseline CSV exactly.
- Gate: original/buffered workload/SID, command input paths and ROI, actual FDIP parameters and non-buffer PDIP parameters match; warmup/final V2, requestor, Multi/child, buffered selection and PDIP lifecycle checks pass. No owned runner/gem5 process remains.
- Historical per-workload IPC increases on 8 representatives and decreases on 3; largest increase YCSB +3.248%, largest decrease TPCC2 -2.570%. Different binaries prevent isolating the buffer effect.
- Pooled V2 accuracy 67.1935% -> 67.4637%, timelyRate 79.1509% -> 78.7554%, timelyCoverage 7.5562% -> 7.7101%. Raw counters were pooled before forming ratios; no legacy/V2 or pooled/arithmetic-mean mixing.
- Outputs: `analysis/historical-pdip-comparison-20261011/{per-workload.csv,summary.json,validation.json,ipc-comparison.png,ipc-comparison.pdf,v2-comparison.png,v2-comparison.pdf}`. Chinese tables and interpretation are in the unified EXPERIMENT_RESULTS.md.
- Validation: analyzer execution and syntax check passed; independent CSV IPC calculation, accepted lifecycle closure, pooled counter sums, four figure artifacts and visual inspection passed. No raw results or simulator source changed.
- Limits: no matched binary or frozen buffered input snapshot, no causal IPC claim, normalized overall speedup/GeoMean, or reusable baseline registration. Existing source/binary provenance limitations remain.
- Completion checking, CSV and plot regeneration (from `/data1/GB/gem5`; write to a separate temporary directory):

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_buffered_historical.py \
  --original-root results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254 \
  --buffered-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105 \
  --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 \
  --out /tmp/pdip-buffered-historical-comparison-recheck-20261011
```

- Additional change figure: `analysis/historical-pdip-comparison-20261011/metric-changes-20261011-verified/metric-changes.png` and `.pdf`, with derived CSV and source/script SHA256 provenance. All 11 workload changes independently reconstructed from V2 counts and core1 instructions/cycles; Chinese font and value labels visually checked. No aggregate normalized performance added.
- Figure regeneration: `python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_buffered_historical_changes.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011 --out /tmp/pdip-buffered-metric-changes-recheck-20261011`. First font-missing export was excluded and replaced by this verified figure.
- Requested grouped bar figure with values and GeoMean: `analysis/historical-pdip-comparison-20261011/metric-bars-speedup-geomean-20261011/metric-bars-speedup-geomean.png` and `.pdf`; the CSV includes all 11 workloads plus a GeoMean row. Accuracy and timelyRate bars show original and buffered percentages; the IPC panel shows hist buf speedup directly, without a 100% baseline bar. GeoMean values are accuracy `65.147% -> 64.414%`, timelyRate `81.157% -> 79.938%`, and IPC speedup `+0.448%`.
- Grouped bar regeneration: `python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_buffered_historical_bars.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011 --out /tmp/pdip-buffered-metric-bars-speedup-recheck-20261011`. The 12-row CSV, raw-count/instruction-cycle reconstruction, speedup GeoMean, provenance hash, PNG and PDF checks passed.
