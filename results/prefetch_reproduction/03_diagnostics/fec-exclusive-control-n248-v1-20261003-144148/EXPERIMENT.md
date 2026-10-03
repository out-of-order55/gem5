# Experiment record

## Identity and timing

- Experiment ID: fec-exclusive-control-n248-v1-20261003-144148
- Status: complete; conservative offline reconstruction; all 22 inputs accepted
- Purpose: reconstruct mutually exclusive control windows from the latest completed 22 input runs, with conservative handling of unresolvable actual-direction labels.
- Hypothesis or question: close global on local control and select only the latest anchor; quantify scope/position coverage and trace limitations.
- Start time (ISO 8601 with timezone): 2026-10-03T14:41:48.302380+08:00
- End time (ISO 8601 with timezone): 2026-10-03T14:54:25.543423+08:00
- Replacement experiment: none; prior analyses retain their explicitly historical overlapping-window meaning.

## Source and binary

- Repository branch: pdip
- Source commit: da7aae459670e32df43a6d5c617c5992025a1ba2
- Input trace experiment: results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600
- Binary path: results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600/binary-gem5.fast; no new simulation
- Parent binary SHA256: 5a465e0e1320adfb2511bb8365f4f9f6db76642def85f6bbcd54dd580c628e23
- Parent configuration: BTB=8192; passive FDIP + monitor-only PDIP; active FDIP + baseline PDIP; 64B cache lines; schema v4.

## Scope and launch

- Workload/SimPoint list: all 11 entries in results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv, both arms, 22 runs.
- Warmup instructions: inherited 10,000,000
- Measurement instructions: inherited 100,000,000
- Per-workload simulation timeout: inherited 24,000 seconds; new analysis has no simulator timeout.
- Concurrency: 3 offline database readers; no gem5 launch.
- Launch/analysis/figure command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out results/prefetch_reproduction/06_running/fec-exclusive-control-n248-v1-20261003-144148 --n 1 2 4 8 16 32 --workers 3`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| finalizedFECs / fecDecodeStallCycles | config.json target-core PDIP path | last measurement stats block | finalized demand misses with decode starvation | independent observed request cycles/events match stats and parent verification |
| line_window_counts | core1 SQLite | aggregate six window dimensions | visits/ROI confirmed requests/hits/misses | requests=hits+misses; latest local overrides global, even beyond N |
| line_window_requests | core1 SQLite | stable miss lifetime | independent confirmed miss/FEC counts and positions | canonical=observed cycles; retirement follows confirmation; ROI misses match counts |
| global/local IDs and positions | core1 SQLite | line_window_requests | first correct-path request association | local ID is newer than global when both present; global position >= local position |
| strict window scope | analysis derived | latest anchor, prediction, known fields | actual-control window membership where direction is unambiguous | call+return+local+outside+window_unknown=all counters, zero overlap |
| recorded-control scope | analysis diagnostic | all recorded anchors | exact projection of old event-boundary semantics into exclusive windows | same closure, explicitly includes unresolved direction-recovery anchors |
| window_unknown | analysis derived | local_prediction=2 or association_known=0 | direction mismatch lacks per-control actual_taken | preserve all counts; never relabel as outside or root unknown |
| Aggregate / independent GeoMean | analysis derived | every workload | ratio of sums / geometric mean of 11 ratios | Aggregate raw counts=sum11; GeoMean includes zero and is not additive |

### Smoke validation

- Smoke command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --self-test`
- Expected values: later local beyond N stays outside even if an old global exists; direction-mismatch local is unknown in strict mode at every N; known call/return/local positions stay exact; same-line target remains position 1 from recorded newTarget semantics.
- Real-data validation: all 22 inputs are required before Aggregate/GeoMean output.
- Smoke result: passed; 30,000 independent state-machine comparisons plus explicit boundary/unknown cases; Python compile and git diff --check passed.

## Formal acceptance gate

- Every input gem5.log must contain end of SimPoint interval with no fatal/panic/assert/timeout.
- Every stats.txt nonempty; config-selected monitor and measurement block checked.
- Parent integrity gate: all 66 core DBs previously passed PRAGMA integrity_check, recorded in the parent EXPERIMENT.md and 22 verification rows. No new DB is created. This offline analysis inherits that completed gate rather than claiming a new 131 GiB scan.
- Read databases using mode=ro/query_only. Retain input descriptors before/after plus hashes of provenance/CSV/stats/config/log inputs.
- Residual process check: no process uses parent or this output path.
- Required count: 22/22.
- Completion-check command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out results/prefetch_reproduction/06_running/fec-exclusive-control-n248-v1-20261003-144148 --n 1 2 4 8 16 32 --workers 3 --check-only`

## Analysis and outputs

- scope-by-workload.csv: strict and recorded-control variants, N=1/2/4/8/16/32, all workloads/Aggregate/independent GeoMean.
- scope-by-position.csv: mutually exclusive known call/return/local positions 1..32; unknown excluded from position-conditioned denominators and retained in workload scope.
- reconstruction-audit.csv: validation and irrecoverable fields per workload.
- validation.json: provenance, parent gates, closure, raw input descriptor stability.
- strict-scope-n2/4/8.png/pdf: all workloads/Aggregate plus separate independent GeoMean panel.
- recorded-scope-n2/4/8.png/pdf: diagnostic projection, clearly labelled as recorded events including direction recovery.
- strict-position-miss-rate.png/pdf and strict-position-stall-share.png/pdf.
- n-coverage.png/pdf: both variants, all workloads/Aggregate/GeoMean.
- Exact new per-window length/truncation histogram cannot be promised: old global lines include later locals, counts omit control IDs and full ordered hit visits. Record unavailable fields instead of fabricating lengths.
- Strict actual-taken interpretation is conservative: the old control table has no actual_taken/predicted_taken pair; local prediction=2 intervals remain window association unknown. This is separate from coarse root-cause unknown_or_overlap.

## Final result

- Final status: complete; strict window-unknown population retained, recorded projection labelled diagnostic.
- Completed/total: 22/22; all event/cycle/per-bin miss, position, partition, Aggregate and GeoMean checks passed.
- Failures/retries: none.
- Evidence links: [validation](validation.json), [scope data](scope-by-workload.csv), [position data](scope-by-position.csv), [audit](reconstruction-audit.csv), [N8](strict-scope-n8.png).
- Causal/performance claims: window membership is association; no IPC speedup or root-cause claim.

## Final archive and verification

- Final output: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148
- Archived after all analysis gates and residual-process checks passed at 2026-10-03T14:54:25.543423+08:00.
- 9 PNG decode / 9 PDF signature checks passed; representative strict/recorded N8, position miss and N-coverage figures visually inspected.
- Analysis statistics changed only in this new script; original simulator source and DBs untouched.
- Parent binary SHA256 freshly matches recorded snapshot.
- Input main/WAL descriptors and provenance/config/log/stats hashes unchanged during read-only analysis.
- Exact new length/truncation distributions remain unavailable; this result is complete for the reconstructed scope/position population, with ambiguous actual-direction intervals explicitly unknown.
- Reproduce completion/closure check: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148 --n 1 2 4 8 16 32 --workers 3 --check-only`
- Reproduce CSV/figures: same command without `--check-only`.
