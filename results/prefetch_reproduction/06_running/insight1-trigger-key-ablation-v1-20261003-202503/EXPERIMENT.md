# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: insight1-trigger-key-ablation-v1-20261003-202503
- Status: `running`
- Purpose: replay seven trigger-key variants on the completed 11-workload passive PDIP trace.
- Hypothesis or question: determine whether trigger-only is insufficient, and whether cause, current CFI/successor, or bounded previous CFI context explains target ambiguity.
- Start time (ISO 8601 with timezone): 2026-10-03T20:25:03+08:00
- End time (ISO 8601 with timezone):
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: 7a74902cf6d969d64b4782bd16c1e0c72983df07
- Binary path: N/A (analysis-only; reuses completed passive SQLite outputs)
- Binary SHA256: N/A (no gem5 process launched)
- Configuration file and relevant parameters: inherited passive trace `insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER`; 10M warmup + 100M measurement, 11 quick SimPoints, timeout 24000 s in source experiment.

## Scope and launch

- Workload/SimPoint list: verilator, kafka.final, benchbase-tpcc2.no_security_features, tomcat.dacapo-new, benchbase-ycsb, benchbase-twitter, benchbase-voter, benchbase-smallbank, benchbase-tatp, benchbase-sibench, benchbase-noop; inherited from the completed B1 passive arm.
- Warmup instructions: inherited 10,000,000 instructions; no new simulation.
- Measurement instructions: inherited 100,000,000 instructions; no new simulation.
- Per-workload timeout: N/A for analysis-only stage; inherited source experiment timeout 24000 s.
- Concurrency: N/A for analysis-only stage.
- Launch command: N/A; no gem5 process is launched in this analysis stage.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `passive_fec_events` fields | B1 `pdip-debug.sqlite.core1` | `trigger_addr`, `cause`, `cfi_type`, `predicted_successor`, `previous_cfi1/2`, `target_pc`, timing fields | online key fields plus held-out target label and timing | all 7 variants use only online fields; `target_pc` is never in a key |
| replay prediction counters | analysis-derived CSV | `trigger-key-ablation-replay.csv` | prediction availability, Top-1/Top-2, wrong/no prediction, timely labels | test rows are exactly the final 30% event-time slice |
| held-out entropy | analysis-derived CSV | `trigger-key-ablation-information.csv` | empirical `H(target | key)` and nested entropy deltas | T0/T0C/T1a/T1b/T1/T2/T3 share event splits |

### Smoke validation

- Smoke command: `python3 -m unittest discover -s util/prefetch_reproduction/plots/03_diagnostics -p 'test_insight1_trigger_context.py'`
- Expected completion marker: unittest exit code 0.
- Expected values, bounds, or closure relations: synthetic 70/30 split; all seven keys are tuples of online fields; `target_pc` is absent from key construction; test-event counts and timing counts are conserved.
- Smoke result and evidence: passed. `py_compile`, two unit tests, and `git diff --check` passed. The streamed benchbase-noop smoke produced 7 summary rows, 28 cause rows, and 7 information rows; `train_events + test_events = 882212` and `predicted_events + no_prediction = test_events` for every variant. All 11 input core1 SQLite databases passed `PRAGMA integrity_check = ok` and contained the required passive fields.

## Formal acceptance gate

- Required completion marker for every workload: N/A for analysis-only; all 11 passive DBs must be readable and contain the required table/columns.
- Required nonempty files: replay CSV, summary CSV, cause-stratified CSV, information CSV, PNG/PDF figures.
- Required database integrity checks: SQLite read-only schema access for all 11 core1 DBs; inherited parent experiment already passed integrity checks.
- Required residual-process check: no process is launched by this analysis.
- Required completed/total count: 11/11 input workloads.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_context.py --root results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER --out results/prefetch_reproduction/06_running/insight1-trigger-key-ablation-v1-20261003-202503/analysis`
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_context.py --root results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER --out results/prefetch_reproduction/06_running/insight1-trigger-key-ablation-v1-20261003-202503/analysis-formal`
- Figure command: same as the analysis command; it writes workload accuracy, coverage, all-event, timely, and lead-time PNG/PDF figures.
- Expected per-workload tables/figures: seven variants for all 11 workloads plus cause-stratified summary; no GeoMean for raw event/cycle or entropy counters.
- Normalization and GeoMean rule: raw event/cycle values are summed or reported per workload; no GeoMean is used for raw replay counts or entropy. Normalized ratios may be aggregated separately only with an explicitly labeled independent GeoMean.
- Known limitations and `unknown_or_overlap` cases: passive replay is an offline target-label study; `target_pc` is not an online feature; current FEC timing is a proxy and does not prove actual prefetch arrival; `cause` is an online key candidate only after its FTQ-insert availability is verified.

## Final result

- Final status:
- Completed/total:
- Failed or retried workloads: none recorded.
- Evidence links:
- Interpretation:
- Causal/performance claims and limits: this stage can establish held-out representation insufficiency, not active IPC or prefetch causality; active intervention requires a separate timestamped experiment and binary.
