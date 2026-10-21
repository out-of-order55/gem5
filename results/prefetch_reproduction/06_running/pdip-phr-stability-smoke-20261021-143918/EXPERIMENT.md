# PHR stability instrumentation smoke

## Identity and timing

- Experiment ID: pdip-phr-stability-smoke-20261021-143918
- Status: complete (directed smoke only)
- Purpose: Validate passive DJOLT/global-cond/call-frozen histories and FEC association, without changing the PDIP trigger policy.
- Hypothesis or question: Do callback-order temporal reuse and DB lifecycle counts match the intended core and final stats epoch?
- Start time (ISO 8601 with timezone): 2026-10-21T14:39:18+08:00
- End time (ISO 8601 with timezone): acceptance 2026-10-21T06:57:41+00:00; each actual simulator completion recorded in its log.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip; unrelated dirty work preserved under pre-edit/.
- Source commit: 380adab43c plus the scoped PHR observation patch and the pre-existing dirty source, frozen in source evidence before formal preparation.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/binary/gem5.fast
- Binary SHA256: 3e7633628dfee4c6a4ba59519b77a4ab267143ad4fdf8c86ad022fc45b3028fc
- Configuration file and relevant parameters: util/prefetch_reproduction/plots/05_smoke_setup/phr_stability_smoke.py; 1KiB direct-mapped L1I, FDIP+PDIP event-trigger/raw-VA; observer off/on; call FIFO 7, conditional history 16, 23-bit signatures; only committed branch events update the histories. Call snapshots persist across returns until next call, and syscall clears all histories/domain. Local conditional path resets at call/return, not per-PC local history. DJOLT signature update math is exact FIFO_RETCNT, stage and distance queue intentionally differ from D-JOLT prefetcher. Conditional path is a new observer, not TAGE internal PHR.

## Scope and launch

- Workload/SimPoint list: bounded SE nested-calls directed workload, no SimPoint measurement. Three tests: off/on plus on with explicit mid-execution stats reset.
- Warmup instructions: not a performance experiment; explicit 1000000-tick reset test checks warmup/ROI histories.
- Measurement instructions: bounded by 1000000 instructions and 2000000000 ticks; normal process exit required.
- Per-workload timeout: 120 seconds.
- Concurrency: 3.
- Launch command: each test uses the frozen binary with --outdir=<this-root>/off|on|reset, script phr_stability_smoke.py --binary <this-root>/binary/nested-calls; on/reset add --observe; reset adds --reset-tick 1000000. Agent-run smoke, formal wrapper not applicable.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| FEC count/stall cycles | system.cpu.icache.prefetcher.prefetchers1 | finalizedFECs/fecDecodeStallCycles final stats | Correct-path retired demand miss with decode starvation | DB fec rows and sum(stall_cycles) equal stats per epoch |
| Candidate histories | same PDIP object, standalone DB | fec.global_sig/local_sig/call_sig/call_global/call_cond | Three simultaneous frozen FTQ candidates | 23-bit bounds; call_sig=combine(call_global,call_cond); no zero sentinel for valid signature |
| Timing and training | same PDIP object | query_order/train_order/query_tick/miss_tick/refill_tick/finalize_tick | Query precedes target demand, training only on confirmation | Temporal replay requires previous train_order < query_order, not just equal tick |
| counters | same PDIP object | counters/epochs | Per-stats-epoch queries, FEC, calls/returns/conds, missing/boundary | counters.fecs=COUNT(fec); missing/boundary explicitly excluded from valid cohorts |
| Noninterference | same binary, off/on arms | cycles/instructions + prefetch counters | Observation does not schedule requests or consume RNG | off/on exact cycles, committed instructions, accepted counts and FEC counts equal |

### Smoke validation

- Smoke command: exact reconstructed argv record smoke-commands.json; validator: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_phr_stability_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918
- Expected completion marker: PHR stability smoke exit: exiting with last active thread context (code 0).
- Expected values, bounds, or closure relations: nonzero calls/returns/conds and FEC rows; all three valid modes nonzero; all relationships above; sqlite integrity_check=ok; reset preserves histories while incrementing epoch; missing/boundary excluded.
- Smoke result and evidence: PASS 3/3; smoke-validation.json; 2220 exact functional counters off/on; on final FEC1833, reset final FEC1858; final counts and stall cycles close per epoch.

## Formal acceptance gate

- Required completion marker for every workload: formal matrix, prepared separately after smoke, requires end of SimPoint interval.
- Required nonempty files: gem5.log, config.json, stats.txt, phr.sqlite.
- Required database integrity checks: integrity_check=ok and all FEC/stat/order closures.
- Required residual-process check: no simulator using this smoke root after test completion.
- Required completed/total count: 3/3 directed smoke tests, 2/2 C++ history tests, analyzer temporal replay tests.

## Analysis and outputs

- Completion-check command: inspect each test gem5.log and compare stats/SQLite using validate_phr_stability_smoke.py --root <this-root>.
- Analysis/CSV command: python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_phr_stability.py --db <this-root>/on/phr.sqlite --stats <this-root>/on/stats.txt --prefix system.cpu.icache.prefetcher.prefetchers1 --workload nested-calls-smoke --out <this-root>/analysis/on
- Figure command: same command creates stability.png/pdf plus summary/per-line/temporal-reuse/fec CSV.
- Expected per-workload tables/figures: three candidate modes for this one bounded test; not a workload performance conclusion.
- Normalization and GeoMean rule: raw event sums and ratios only; no IPC speedup or GeoMean.
- Known limitations and unknown cases: commit-only histories are available at FTQ insertion but can lag fetched path; no speculative recovery model, bounded-table replay or full-query precision. FEC-only target concentration is observational. Early lead measured from query; anchor timing separately indicates when value last changed, not necessarily an earlier lookup opportunity. Missing FTQ contexts, epoch-crossing snapshots and invalid startup histories explicitly excluded.

## Final result

- Final status: COMPLETE instrumentation validation; no formal matrix launched.
- Completed/total: 3/3 smoke; C++ history tests 2/2 and Python temporal replay tests 2/2 passed.
- Failed or retried workloads: none at preparation.
- Evidence links: build.log; history-tests.log; analysis-tests.log; smoke-validation.json; analysis/on/summary.csv and stability.png/pdf.
- Interpretation: implementation readiness only.
- Causal/performance claims and limits: no performance or workload-wide stability result claimed.

Build command: `/usr/bin/scons build/X86/gem5.fast -j16 PYTHON_CONFIG=/home/gb515897968/miniforge3/bin/python3.10-config`; PASS. Binary and directed test binary retained under binary/. SQLite WAL checkpointed only after processes exited; standalone DB and stats hashes retained by analyzer validation.json. No residual gem5 processes. Figure is directed-test evidence, not workload-wide stability.
