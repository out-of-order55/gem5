# Passive PHR trigger stability: fixed 11 points

## Identity and timing

- Experiment ID: pdip-phr-stability-11point-1m10m-20261021-150400
- Status: planned; prepared only, no formal process started.
- Purpose: Compare DJOLT global, global+conditional path, and call-frozen full-history signatures on identical correct-path FEC events.
- Hypothesis or question: Does the same FEC physical line recur with an identical usable history signature, already trained before its FTQ query?
- Start time (ISO 8601 with timezone): preparation 2026-10-21T07:04:03+00:00; actual launch recorded by formal/run-status.json.
- End time (ISO 8601 with timezone): not started; completion will be recorded by runner.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip
- Source commit: 380adab43c1cca2ff839b6a4f10abd6b1238beff plus dirty-source.patch and source-evidence/untracked; pre-existing dirty changes retained, not a clean-commit build.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/binary/gem5.fast
- Binary SHA256: 3e7633628dfee4c6a4ba59519b77a4ab267143ad4fdf8c86ad022fc45b3028fc
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py and util/*.py; FDIP+PDIP baseline event-trigger/raw-VA, 512x8/tag10, train25%, ignore_returns=true, buffering/encoding/repeat filters off, BTB8192, L2TLB1536/8 cycles, PTW cache off. Observer independently includes committed returns; calls7, cond16, signature23 bits. Full exact argv per point in manifest.json. No functional PHR-trigger prefetching yet.

## Scope and launch

- Workload/SimPoint list: verilator:0; kafka.final:2; benchbase-tpcc2.no_security_features:2; tomcat.dacapo-new:1; benchbase-ycsb:3; benchbase-twitter:3; benchbase-voter:3; benchbase-smallbank:1; benchbase-tatp:0; benchbase-sibench:0; benchbase-noop:0
- Warmup instructions: 1000000 per point.
- Measurement instructions: 10000000 per point, target core1.
- Per-workload timeout: 24000 seconds; outer wall timeout 28800 seconds.
- Concurrency: 16 configured, at most 11 active jobs; one simulation records all three candidates.
- Launch command: `bash util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/formal --expected-runs 11 --jobs 16 --wall-timeout 28800 -- /usr/bin/python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/runtime/run_phr_stability.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400 --action run --jobs 16`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| FEC count/stall | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | final stats finalizedFECs/fecDecodeStallCycles; phr.core1.sqlite fec | Correct-path demand FEC before PDIP training filters | Each epoch COUNT(fec) and SUM(stall_cycles) equal its stats block |
| Histories | same PDIP instance | fec.global_sig/local_sig/call_sig/call_global/call_cond | Simultaneous FTQ-frozen candidate signatures | 23-bit bounds; call projection equality; explicit validity and missing/boundary exclusion |
| Query/training order | same PDIP instance | query_order/train_order and ticks | Query before demand, training after confirmation | Previously trained requires train_order strictly less than query_order, including same tick |
| Monitor counters | same PDIP instance | counters and epochs | Queries/calls/returns/conds/FEC/missing/boundary per reset | FEC/missing/boundary counts close to fec rows; every created core DB integrity_check=ok |
| Scope | board.processor.cores1.core | commitStats0.numInsts each stats block and config.json | 1M warmup, 10M ROI | Each instruction count within 100 instructions; actual params equal frozen plan |

### Smoke validation

- Smoke command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_phr_stability_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918`; exact simulation argv in /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/smoke-commands.json.
- Expected completion marker: smoke process exits normally; formal marker is end of SimPoint interval.
- Expected values, bounds, or closure relations: all 3 modes nonzero; DB/stat epoch event+cycle closure; exact off/on functional counters; no residual gem5.
- Smoke result and evidence: PASS 3/3 directed smoke, 2220 exact off/on counters, 2/2 C++ history and 2/2 Python replay tests; /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/smoke-validation.json. Full-system wiring smoke also PASS1/1 at /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-fs-smoke-20261021-145809: 10000/50002 instructions; all3 DB integrity and both core1 epoch event/cycle closures. Formal per-point validation still required.

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval, exit code zero, 11/11 accepted; no partial aggregate.
- Required nonempty files: gem5.log, stats.txt, config.json, command.json, exit.json, phr.core1.sqlite.
- Required database integrity checks: every created core DB integrity_check=ok; target core1 epoch counts/stall cycles close to every dumped stats block; final ROI valid samples for all modes.
- Required residual-process check: no runner/gem5 processes using this root at completion; gem5 inherits outer runner process group for timeout/signal cleanup.
- Required completed/total count: 11/11, no implicit retries or output reuse; interruption/failure leaves this experiment incomplete.

## Analysis and outputs

- Completion-check command: `bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/formal --follow`; then `/usr/bin/python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/runtime/run_phr_stability.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400 --action analyze` checks gates.
- Analysis/CSV command: `/usr/bin/python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/runtime/run_phr_stability.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400 --action analyze`; runner also runs this after all simulations exit.
- Figure command: same analysis command writes analysis/stability.png and stability.pdf with every workload and all three modes.
- Expected per-workload tables/figures: summary.csv, 33 workload/mode rows; per-point per-line.csv, temporal-reuse.csv, fec.csv, validation.json; validation.json and stability.png/pdf for complete scope.
- Normalization and GeoMean rule: stability event ratios per workload; raw count sums only when appropriate; no IPC normalization, speedup or GeoMean in this observational collection. Historical baseline identifies scope/policy, not a matched performance denominator.
- Known limitations and unknown cases: commit-only DJOLT FIFO_RETCNT folding is exact but update stage and absence of distance queue differ from DJOLT; conditional path is new observer, not TAGE internal folded PHR. Local cond path resets at call/return; call-frozen holds global-after-call plus rolling cond snapshot until next call, no return restore. Missing snapshots, reset-boundary snapshots, invalid startup excluded and reported. Warmup initializes histories after checkpoint. Pair of folded components is not the original full path. Index9/tag10 figures are hypothetical bit projections. Temporal association assumes unlimited storage and all FEC training, not PDIP train25%/finite-capacity hits. FEC-only target concentration is not prefetch accuracy. Only surviving base-policy FECs observed; full-query false positives and actual PHR prefetch performance remain unknown.

## Final result

- Final status: planned, user launch required by AGENTS.md.
- Completed/total: 0/11 formal; smoke accepted independently.
- Failed or retried workloads: none started.
- Evidence links: manifest.json; source-evidence/smoke-validation.json; frozen runtime and configuration.
- Interpretation: instrumentation validated; workload stability not measured yet.
- Causal/performance claims and limits: no performance claim; no formal aggregate before 11/11 acceptance.

Executed argv is recovered from archived gem5.log command line, since some command.json files retain paper workload labels. Actual canonical names include dacapo-kafka, benchbase-tpcc, dacapo-tomcat; labels and SimPoint IDs remain the fixed 11-point scope. No external checkpoint aliases are created.
