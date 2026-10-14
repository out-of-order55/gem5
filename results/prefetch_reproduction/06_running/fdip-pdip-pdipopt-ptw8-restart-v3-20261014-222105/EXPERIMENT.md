# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105
- Status: `planned`; planned/ready; restart preflight and fresh6/6 smoke checks passed. Predecessor stopped bySIGTERM after30seconds,0/33. Formal not launched.
- Purpose: Prepare same-binary FDIP vs raw-VA PDIP vs PDIP-OPT with per-core8KiB PTW data cache.
- Hypothesis or question: Does buffered-trigger+source-relative encoding+encoded usefulness feedback improve IPC over raw-VA PDIP at the same8KiB MMUCache size?
- Start time (ISO 8601 with timezone): 2026-10-14T22:21:43.877334+08:00
- End time (ISO 8601 with timezone): pending; formal not launched.
- Replacement experiment, if rejected: replaces rejected v1 raw+encoded simultaneous layout argv; a new8KiB measurement scope; prior32KiB data retained.

## Source and binary

- Repository branch: pdip
- Source commit: c01290b53f66a6f42b9d3d8fae5d70a586328dc5 (launcher preparation); binary reused from raw-VA-v2 built source snapshot, inherited dirty source.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/binary/gem5.fast
- Binary SHA256: b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32 (all33 jobs).
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/configuration/svr-simpoint-run-x86.py; explicit --ptw-cache-size8KiB: physical PDE/PTE MMUCache per core8192bytes/4-way/64B/1-1-1/20MSHR/12targets. TLB64 entries and walker/topology unchanged; BTB8192, L2LRU, no FEC/ideal/victim/monitor/dictionary/Bloom/DB. FDIP only: --fdp. PDIP: FDIP+PDIP unified-trigger512x8/tag10/train25%, full VA, buf/encoding/encoded feedback off. PDIP-OPT: same FDIP+PDIP plus buf6/margin10, source-relative payload60/confidence2, encoded feedback on. PDIP virtual_targets=true; OPT virtual_targets=false and source_relative_target_encoding=true, which enables VA targets internally. Raw and encoded layout flags are mutually exclusive. Defaults32KiB remain historical; this experiment explicitly overrides to8KiB.

## Scope and launch

- Workload/SimPoint list: /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/inputs/quick-points.csv;11 fixed pairs x3 arms=33: verilator0, kafka2, tpcc2:2, tomcat1, ycsb3, twitter3, voter3, smallbank1, tatp0, sibench0, noop0; identical frozen external inputs inherited from accepted raw-VA-v2.
- Warmup instructions: 10000000 formal;100000 reset-smoke.
- Measurement instructions: 100000000 formal;1000000 short smoke;100000 reset-smoke.
- Per-workload timeout: 24000s formal;600s smoke;wrapper wall-timeout86400s.
- Concurrency: 16 shared worker slots TOTAL across all three arms;33 jobs workload-major interleaving. Smoke3 workers. Not16 workers per arm.
- Launch command: /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/formal --expected-runs 33 --jobs 16 --interval 30 --wall-timeout 86400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105 --action formal --jobs 16

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| Existing IPC (no new statistics) | board.processor.cores1.core | final commitStats0.numInsts / numCycles, ipc | final ROI throughput | exact final block; measurement bounds; ratio matches ipc within1e-6 |
| prefetchMetricsV2 | actual L1I Multi and child paths on all cores | final stats for reporting; both blocks for checks | candidates, translations, PFQ, accepted lifecycle and usefulness | candidate/translation/prequeue/PFQ/dequeue/accepted closures, cache admission=accepted, Multi=sum children except shared demand fields |
| PDIP FTQ/source/buffer/encoding/cohort | actual PriorityDirectedPrefetcher | both blocks | lookup source binding, buf selection, decoded VA translation and packet lifecycle | lookup=hit+miss=FTQ insertions; source closure; buf hist sums; issued=accepted+dropped, accepted=refills+inflight; physicalCandidates0; PDIP disabled paths0, OPT selected>0 smoke |
| MMUCache accesses/hits/misses | every mmucaches instance; core1 reported | both blocks overall*::total | physical page-table data-cache traffic | accesses=hits+misses;8192bytes actual config; hits/misses exercised |

### Smoke validation

- Smoke command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105 --action smoke --jobs 3; then --action smoke-reset --jobs 3; then --action validate-smoke --jobs 3 (same root/runner).
- Expected completion marker: short smoke exactly one end of short instruction test; reset/formal exactly one end of SimPoint interval plus one warmup marker.
- Expected values, bounds, or closure relations: all actual configs match three-arm definition and8192byte MMUCache; emitted core1 counters on last ROI stats block; candidate/translation/PFQ/accepted/V2/Multi/PDIP/MMU closures; short VA translation+acceptance nonzero, OPT bufferSelected>0, PDIP bufferSelected/encoded feedback counters=0, MMU hits/misses nonzero.
- Smoke result and evidence: all6/6 simulations exit0, markers/config/ROI/V2/PDIP/buffer/MMU closure passed; smoke-validation/validation.json and smoke-validation-recheck/validation.json ready=true, per-workload.csv and metrics.png/pdf generated. FDIP/PDIP/OPT acceptance and MMU hit/miss paths nonzero; OPT buf selected>0, PDIP disabled counters0. No simulation retry in replacement v2; no owned runner/gem5 remains. Formal0/33 not launched.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval and one warmup marker;exit0;no fatal/panic/assert/timeout.
- Required nonempty files: config.json, stats.txt, gem5.log, command.json, exit-status.json each; wrapper run-status.json, launch-command.sh, launcher.log, progress.log.
- Required database integrity checks: SQLite disabled; reject any *.sqlite* file. No DB in this scope.
- Required residual-process check: none belonging to this experiment including wrapper/runner/time/gem5; do not disturb unrelated jobs.
- Required completed/total count: 33/33 (11/11 for each arm), all config/ROI/closure gates; wrapper complete exit0; no partial aggregate.

## Analysis and outputs

- Completion-check command: /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/formal --follow
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105 --action analyze --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis
- Figure command: same analyzer writes metrics.png/pdf after33/33 gates pass.
- Expected per-workload tables/figures: analysis/per-workload.csv:core1 final IPC and child prefetch metrics;ipc-ratios.csv three ratios and GeoMean;summary.json;validation.json;metrics.png/pdf. FDIP metrics refer FDIP child; PDIP metrics refer PDIP child. No comparison of unlike child rate as total system rate.
- Normalization and GeoMean rule: PDIP/FDIP and OPT/FDIP; primary optimization comparison OPT/PDIP. Equal-weight GeoMean over11 ratios only after33/33. Use sum raw counts for any pooled accuracy/timeliness, never GeoMean percentages. No reuse32KiB results and no77-run matrix claim.
- Known limitations and `unknown_or_overlap` cases: one fixed SimPoint each, not whole-workload weighting; OPT changes buf+encoding+feedback+target capacity jointly. Translation requests not PTW walks; MMUCache stores page-table data, not final translations.8KiB is user-requested measurement version.

## Final result

- Final status: planned; formal not launched.
- Completed/total: formal0/33 (not launched); smoke6/6 accepted.
- Failed or retried workloads: formal none launched; replacement v2 smoke0 failures/0 retries. Rejected v1 configuration documented in unified log and removed.
- Evidence links: provenance.json, dry-run-commands.json, smoke-validation/validation.json, smoke-validation/per-workload.csv, smoke-validation/metrics.png/pdf.
- Interpretation: configuration/measurement plan; no performance result yet.
- Causal/performance claims and limits: same-binary matched three-arm matrix ready only after smoke; OPT bundled effect, no single-factor attribution.

## Detached user restart

Restart preflight, shell syntax, frozen artifacts,33 unique commands and fresh6/6 smoke validation passed; no owned runner/gem5 remains. New formal/run-status.json does not exist. User launch command: `sh /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/launch-detached.sh`. It runs the exact documented wrapper via nohup with stdin /dev/null and logs to launch-console.log; wrapper.pid records the launcher PID. Monitoring via documented status --follow does not launch jobs and can be closed without stopping the detached experiment. Old interrupted data remain isolated.
