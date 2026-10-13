# Experiment record

## Identity and timing

- Experiment ID: `pdip-redirect-margin-buf-v1-20261012-191723`
- Status: `complete; 11/11 accepted`
- Purpose: 只测动态redirect buf + miss→refill +10 cycles，记录逐workload原始IPC、PDIP accuracy/timelyRate、请求计数及trigger选择；用户不要求运行T0。
- Hypothesis or question: 新trigger选择和+10cycles时间条件在正式workload中的行为、统计闭合和请求结果如何；单臂没有性能比较或因果归因。
- Start time (ISO 8601 with timezone): `2026-10-12T19:25:08+08:00`; preflight `2026-10-12T19:17:23.507041+08:00`.
- End time (ISO 8601 with timezone): `2026-10-12T21:55:37+08:00`; acceptance `2026-10-12T22:10:55.613937+08:00`.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: `pdip`
- Source commit: `24f07a2797b5cd9c57027120cf23f0c9670e4033`; tested binary built from prior commit plus task patch and preserved dirty dependencies. See `source/`, `provenance.json` and accepted smoke.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/binary/gem5.fast`
- Binary SHA256: `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`
- Configuration file and relevant parameters: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/configuration/svr-simpoint-run-x86.py`; buffered_trigger_training=true; unified-trigger,512sets×8ways,tag10,train25%,BTB8192,6 history entries,queue margin10cycles. Direct target encoding; target dictionary,source-relative,timely-trigger,FEC-BTB,ideal-FEC,victim-BTB and SQLite disabled. ignore_returns=true as in the accepted smoke.
- Frozen artifacts: binary/configuration/runner/runtime/inputs/source hashes in `provenance.json`. External checkpoint/kernel/disk/SimPoint files have SHA256 and stat identities; all70 identities verified unchanged at preparation and rechecked at each arm launch. No T0 run is scheduled and no historical baseline measurement is used.

## Scope and launch

- Workload/SimPoint list: verilator:0; kafka.final:2; benchbase-tpcc2.no_security_features:2; tomcat.dacapo-new:1; benchbase-ycsb:3; benchbase-twitter:3; benchbase-voter:3; benchbase-smallbank:1; benchbase-tatp:0; benchbase-sibench:0; benchbase-noop:0; frozen `inputs/quick-points.csv`, one selected SimPoint per workload.
- Warmup instructions: 10000000 (10M).
- Measurement instructions: 100000000 (100M).
- Per-workload timeout: 24000 seconds.
- Concurrency: jobs16 cap; buffer-on only, 11 tasks total.
- Launch command: run from `/data1/GB/gem5`; `util/prefetch_reproduction/run_experiment.sh run --out results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/buffer-on --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- python3 results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py --root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --arm buffer-on --jobs 16 --timeout 24000`

```bash
util/prefetch_reproduction/run_experiment.sh run --out results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/buffer-on --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- python3 results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py --root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --arm buffer-on --jobs 16 --timeout 24000
```

All formal processes must be started by the user through `run_experiment.sh run`. Preparation and dry-run do not create gem5 processes. Wrapper wall-timeout604800seconds, progress interval30seconds, expected completion marker `end of SimPoint interval`. No `--force` or result overwriting.

## Statistics to validate

Use measurement core1 and its configured PDIP `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; parse final/second stats block, separately check warmup/first. Core0/core2 are service CPUs, no decoupled FTQ. Trigger counters describe ROI transitions; history survives reset so lookup/selection need not be bounded by new ROI admissions.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| bufferedTriggerObserved; bufferedRedirectSeen/Ignored/Rejected/Duplicate | core1 PDIP | redirect probe; warmup and final stats blocks | each applied dynamic event admitted once; mutually exclusive dispositions | seen=observed+ignored+rejected+duplicate; buffer-off all zero |
| bufferedTriggerLookups; bufferedTriggerSquashed | core1 PDIP | first FTQ binding and FetchSquash | lookup bound once; invalidation by branch sequence | first-only/dedup/capacity/squash verified by unit tests; nonnegative interval counters, no false observed>=lookup ROI gate |
| bufferedTriggerSelected/TimelySelected/Fallback/NoEligibleHistory/LeadCycles | core1 PDIP | corresponding refill callback | latest timely / earliest valid pre-miss source | selected=timely+fallback=histogram samples=sum(numeric bins); fixed +10 exact boundary tested |
| bufferedTriggerNoSourceLookups/OriginalRedirect/NoSourceTraining; lastTakenTriggers | core1 PDIP | lookup/train source gate | redirect-only buffer-on; skip if no valid source | all buffer counters zero when disabled; buffer-on lastTakenTriggers=0 |
| pdipQueueIssued/Accepted/Dropped/AcceptedRefills/OutstandingInflight | core1 PDIP | each stats block | queue admission and measured request cohort | issued=accepted+dropped; accepted=acceptedRefills+inflight; acceptedRefills=V2.fillSamples; accepted=V2.accepted |
| tableLookups/predictorHits/predictorMisses | core1 PDIP | final stats block | prediction lookup dispositions | lookups=hits+misses |
| prefetchMetricsV2 counters/formulas | core1 FDIP/PDIP/Multi and L1I | final stats block | accepted/outcomes/PFQ/shared-demand/cache-requestor accounting | frozen validate_prefetch_metrics_v2.py, all emitted instance/counter/lifecycle closures |
| commitStats0.numInsts; numCycles; ipc; thread_0.numInsts | board.processor.cores1.core | both stats blocks | committed instruction ROI, IPC |10M warmup/100M measurement interval checks; IPC=instructions/cycles within rounding |
| SQL fields | none | not enabled | no SQL instrumentation changed | no SQLite expected; if unexpected database appears reject before aggregate |

### Smoke validation

- Smoke command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023 --out /tmp/pdip-redirect-margin-preflight-smoke-recheck --redirect-events --queue-margin 10`; accepted source/build smoke launch commands in `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/EXPERIMENT.md`.
- Expected completion marker: exactly one `end of short instruction test` for each compression100K smoke arm; exit0.
- Expected values, bounds, or closure relations: redirect admission and selection/histogram closures above, config margin10, buffer-on lastTaken0, buffer-off zero, V2 closure.
- Smoke result and evidence: already passed 2/2, X86 fast build passed,20/20 C++unit tests passed; binary hash exactly matches this formal binary. Buffer-on observed1641,lookup1637,selected149=147timely+2fallback; no history1,squashed123. `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/analysis/validation.json` and build/unit logs.
- Validation limits: short buffer-on smoke has zero issued PDIP resteer targets; it validates selection and statistics, not performance or PDIP usefulness. Formal data must pass its own completion/closure gates.

## Formal acceptance gate

- Required completion marker for every workload: exactly one `end of SimPoint interval` and expected warmup marker; exit0,no timeout,cancellation,fatal,panic or traceback.
- Required nonempty files: gem5.log,stats.txt,config.json,config.ini,command.json,command.sh,exit-status.json,time.txt; arm wrapper status/launch/progress records.
- Required database integrity checks: SQL disabled; no SQLite allowed. Not applicable otherwise.
- Required residual-process check: no pair-owned shell,wrapper,runner or gem5 child after completion; analyzer inspects /proc.
- Required completed/total count: 11/11 in this arm; single configuration, no paired report; wrapper complete/exit0,expected11/discovered11/completed11 per arm. Results only after all11 runs pass input/hash/config/ROI/closure gates.
- Legacy per-line fills: acceptedRefills and V2 fillSamples are the exact measured cohort; legacy fill difference may only be within warmup-end inflight, recorded separately and excluded from accuracy/timely denominators.

## Analysis and outputs

- Completion-check command: same strict analysis command below validates all11 completion/exit/scope/ROI/config/hash/closure/process gates.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --out /tmp/pdip-redirect-margin-buf-recheck-new`
- Figure command: same analyzer emits PNG/PDF after11/11acceptance.
- Expected per-workload tables/figures: analysis/per-workload.csv,validation.json,buffer-on.png/.pdf; all per-workload raw V2/trigger/event counts are in the CSV.
- Normalization and GeoMean rule: raw IPC and event/cycle counters only; accuracy=(timely+late)/accepted,timelyRate=timely/(timely+late). No baseline normalization, speedup or GeoMean; no partial aggregate/reusable baseline registration/77run claim.
- Known limitations and `unknown_or_overlap` cases: single configuration; +10 is a fixed PQ allowance, not full request-service measurement. Current six-entry history searched at refill; candidate freezing/adaptivePQ/cache-ready not introduced. Same selected SimPoint scope as earlier diagnostics, no multi-seed/all-SimPoint weighting. ROI history can carry warmup events. Natural measurements need not exercise all unit-covered edge cases.

```bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/buffer-on --follow
python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis
```

## Final result

- Final status: **complete; all11 runs accepted**.
- Completed/total: **11/11**; wrapper complete/exit0; each unique warmup and SimPoint completion marker and two ROI stats blocks.
- Failed or retried workloads: **0 failures,0 retries**, no timeout/cancellation; no experiment-owned processes.
- Evidence links: `analysis-v2-20261012-220721/validation.json`, `completion.json`, `per-workload.csv`, `totals.json`, `parser-validation.json`, `buffer-on.png/.pdf`; frozen provenance and raw per-run artifacts.
- Analysis version: `buffer-only-v2-numeric-histogram-labels`. Original frozen analyzer failed the Tomcat final histogram because it counted only decimal labels. Raw text contains `bufferedTriggerLeadCycles::1.08308e+06 = 1`; including every numeric label closes `250177=249672+505=samples=sum(bins)`. This is a parser-only correction; raw data, simulator, instrumentation, binary, config and measurement unchanged. No closure tolerance introduced. Original analyzer/provenance retained; new analysis outputs have a distinct directory.
- Validation: frozen hashes/70external identities; actual core1 topology/config,6history entries,margin10; warmup/final V2,PDIP admission/refill/queue/lookup,redirect and histogram closure; serviceCPU gating; core1 lastTakenTriggers=0 in all11runs. Parser regressions reject malformed/negative/fractional bucket inputs and an intentionally corrupted count. Figure inspected.
- Totals: accepted=7,971,416; timelyUseful=6,489,551; lateUseful=437,700; unused=1,044,105; pending=60; unknown=0; otherClosed=0. All events sum exactly to accepted.
- Pooled request accuracy=86.901135%; timely/useful=93.681476%. Use summed raw counts for these ratios, not mean workload percentages.
- Trigger selections=11,928,956=11,888,983timely+39,973fallback; timely/selected=99.664908%; noHistory=7,019. These selection counts have a different denominator from actual accepted prefetch outcomes.
- Interpretation: latest timely/earliest fallback selection and configured+10criterion operate under formal workload scope. Accuracy is lowest in TPCC2(43.454737%) and Kafka(58.533892%), reflecting many accepted requests that remain unused. A high selector timely fraction is not an actual prefetch timely outcome or accuracy guarantee.
- Causal/performance claims and limits: **single arm only**. RawIPC is reported perworkload; no baseline-normalized speedup orGeoMean, no proof of performance improvement and no isolated+10causal claim. No historicalT0mixed/no baseline registry entry/no77matrix claim. One chosen SimPoint perworkload, no multiseed/all-SimPoint weighting. pending60 stays in accepted denominator. Scientific lead labels have gem5text precision; bucket count closure is exact, original exact large lead value cannot be reconstructed from the printed key.

Full per-workload tables and raw count definitions are recorded in the unified `EXPERIMENT_RESULTS.md` and `analysis-v2-20261012-220721/per-workload.csv`.

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --out /tmp/pdip-redirect-margin-buf-recheck-new
```

The command checks completion, generates CSV/validation and PNG/PDF in one step. Use a new output directory each time. Raw launch commands retain the actual execution path after archival; never rerun into accepted outputs.

Archived after11/11 completion,configuration/hash/ROI/closure and process gates. Raw wrapper/runner argv and provenance are retained at the original launch paths; frozen artifact bytes are unchanged. Start a new timestamped directory for any new measurement.


## Additional historical IPC analysis requested by the user

- Analysis completed: 2026-10-12T22:43:46+08:00; independent raw-count/formula and recent-T0 checks passed.
- Compare this accepted buf-only arm against the registered FDIP+PDIP unified-trigger baseline `fdip-pdip-unified-nosql-11workload-20261008-160802`, using all 11 matching workload/SID pairs and final core1 instructions/cycles.
- 70 accepted external content fingerprints match; both use 10M warmup/100M measurement. Actual core1 configuration, completion markers, raw hashes and both frozen binaries verified.
- Baseline IPC exactly equals the more recent accepted T0 on all 11 workloads. Historical per-workload IPC increases on 7 workloads and decreases on 4; all values and interpretation are in the unified result log.
- Binary SHA256 differs. This additional analysis does not change the accepted single-arm experiment, register a baseline, or establish causal trigger/+10 effects; no controlled aggregate speedup/GeoMean is reported.
- Output: `ipc-baseline-comparison-20261012-224345/per-workload.csv`, `validation.json`, `cross-check.json`, `ipc-comparison.png` and `.pdf`. Figure reviewed; all 11 labels/values present.
- Read-only completion/analysis/CSV/figure command, using a new output directory:

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_redirect_margin_ipc.py --registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 --buf-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --buf-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --out /tmp/pdip-redirect-margin-ipc-baseline-recheck-new
```


## User-requested historical GeoMean figure (2026-10-13)

- The user explicitly requested a complete GeoMean plot of the accepted IPC comparison. Added all 11 workload values plus GeoMean, with absolute IPC and relative IPC change panels.
- Equal-weight IPC ratio GeoMean = 1.0100603126843528x (+1.0060312684352812%); baseline IPC GeoMean = 0.5985922094551053, buf IPC GeoMean = 0.6046142342526412.
- This is a historical mathematical summary across different binaries, without controlled causal attribution, full-workload/SimPoint weighting or baseline registration. No simulation launched and no accepted measurement changed.
- Output: `ipc-baseline-comparison-20261012-224345/geomean-20261013-110058/`; CSV has 12 rows, all 66 accepted raw stats/config/log hashes rechecked. Independent 64-digit Decimal formula check and figure review passed.
- Reproduce figure/CSV/provenance in a new output directory:

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_redirect_margin_geomean.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345 --out /tmp/pdip-redirect-margin-geomean-recheck-new
```


## Accuracy / timely rate / IPC comparison requested by the user (2026-10-13)

- Compare all 11 workloads and GeoMean against the accepted historical buffer-off T0 from `pdip-buffered-refill-pair-v1-20261011-233254`. Registered Oct8 baseline lacks V2 timelyUseful/lateUseful fields; T0 IPC exactly matches it on all workloads, so the V2-capable T0 is the common reference for all three metrics.
- Source: final core1 PDIP child prefetchMetricsV2. accuracy=(timelyUseful+lateUseful)/accepted, timelyRate=timelyUseful/(timelyUseful+lateUseful); IPC=committed instructions/numCycles. pp denotes percentage-point difference, relative change is (buf/base-1)*100%.
- Both configurations/ROI/input fingerprints verified; identical frozen V2 validator, accepted raw hashes and all 22 runs' FDIP/PDIP/Multi V2 closures rechecked. T0 supervisor orphaned state remains preserved under existing accepted task-level reconciliation.
- GeoMean accuracy=65.146774% -> 78.860364% (+21.050299% relative); timelyRate=81.156815% -> 95.008576% (+17.067896% relative); IPC ratio=1.010060313x (+1.006031%). Rates improve on all workloads, IPC rises on 7 and falls on 4.
- Different binaries; historical mathematical summary without controlled causality, reusable baseline registration or full-workload weighting. Rate GeoMean is not pooled request rate. No simulation launched.
- Outputs `metrics-baseline-comparison-20261013-113433/`: two PNG/PDF comparison figures, 12-row per-workload.csv, 22-row raw-counts.csv, validation.json and independent-validation.json. Raw counts/rates/IPC/ratios/GeoMean independently checked at Decimal precision64; figures reviewed.

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_redirect_margin_metrics.py --t0-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 --t0-analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600 --buf-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --buf-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --ipc-comparison results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345 --out /tmp/pdip-redirect-margin-metrics-baseline-recheck-new
```


## Kafka raw-counter IPC diagnosis (2026-10-13)

- Read-only diagnosis of Kafka SimPoint2 from accepted old paired 22/22 and new buf 11/11 experiments; no simulator/statistics changes or simulation launch.
- Final core1 block, 10M warmup / 100M measurement. Three task markers/exit0/ROI/config and both blocks' V2 closures rechecked; accepted raw and frozen binary hashes match, external input fingerprints and guest script content match.
- T0 IPC=0.730906096028; old buf=0.700038231188 (-4.223233%); new buf=0.700054476839 (-4.221010%). New buf uses 3,315 fewer cycles than old buf. The loss predates the new redirect/+10 version; there is no independent +10 ablation.
- New vs T0: non-user instructions +4,325,131; committed returns +188,161; return errors +186,325, all branch errors +184,301. User-work composition differs despite the fixed full-system 100M-instruction ROI. Do not attribute this to a specific scheduler/GC event or RAS damage without event-level evidence.
- PDIP timelyUseful=88,652 -> 66,416 and timelyCoverage=3.513813% -> 2.442244%, while accuracy/timely rate improve. Return ignore/reset followed by no-source lookup gate explains lookup shrinkage. Overall Multi timelyCoverage rises slightly; old buf already lost IPC with more timely useful requests.
- Mean PDIP PQ delay falls 5.252456 -> 3.718394 cycles. I-cache miss rate/mean latency do not worsen. I-cache stalls, wrong-path and rename serialize stalls rise, as does data-side demand miss cost. These counters overlap and cannot additively partition the extra 6,029,545 CPU cycles.
- Outputs: `kafka-diagnosis-20261013-124100/` (3-arm metrics CSV, 107-field comparison CSV, 250 selected raw stat paths/counts, PNG/PDF, validation and independent-validation). Independent raw text / Decimal precision64 verification and figure review passed. Full Chinese interpretation remains in the single unified `EXPERIMENT_RESULTS.md`.

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/diagnose_pdip_kafka_ipc.py --old-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 --old-analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600 --new-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --new-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --out /tmp/pdip-kafka-diagnosis-recheck-new
```
