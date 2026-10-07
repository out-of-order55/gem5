# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: `crft-oldbinary-provenance-20261007-1905`
- Status: `complete`
- Purpose: Reproduce the previously reported CRFT 0.51 IPC with the preserved 504f binary.
- Hypothesis or question: Determine whether the 0.51 result is tied to the preserved binary/source state rather than the restored two-field key alone.
- Start time (ISO 8601 with timezone): `2026-10-07T19:10:12+08:00`
- End time (ISO 8601 with timezone): `2026-10-07T19:13:59+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `f5d78b6b9c` according to the historical provenance record. Binary inspection shows that FDIP/UDP listener guards present in that commit are absent from the actual saved binary; this commit is not a verified reconstruction of the binary's compiled source.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/gem5.fast`
- Binary SHA256: `504f1158f3136c014111c642bb0918152edb7caf0cf39d9d41cff33e5a167c38`
- Configuration file and relevant parameters: X86 O3 full-system TPCC2 SimPoint 2; BTB8192; `--crft --fdp`; CRFT two-field `(callPc, regionBase)` key; 1M warmup plus 1M measurement.

## Scope and launch

- Workload/SimPoint list: `benchbase-tpcc2.no_security_features`, `benchbase-tpcc`, SimPoint 2
- Warmup instructions: 1,000,000
- Measurement instructions: 1,000,000
- Per-workload timeout: 24,000 seconds
- Concurrency: 1
- Launch command: `timeout 24000 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/gem5.fast --outdir=results/prefetch_reproduction/06_running/crft-oldbinary-provenance-20261007-1905/formal/benchbase-tpcc2.no_security_features/simpoint-2 gem5-configs/svr-simpoint-run-x86.py --workload benchbase-tpcc --sid 2 --kernel /data1/GB/gem5-svr-bench/wkdir/amd64-java/kernel --disk /data1/GB/gem5-svr-bench/wkdir/amd64-java/disk.img --checkpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-checkpoints --simpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-clusters --btb-entries 8192 --warmup-insts 1000000 --measurement-insts 1000000 --crft --fdp`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `thread_0.numInsts,numCycles,ipc` | `board.processor.cores1.core` | O3 core final block | measurement performance | IPC = instructions / cycles; instructions near 1,000,000 |
| `demandMisses` | `board.cache_hierarchy.l1icaches1` | L1I final block | demand instruction misses | nonzero and equal to CRFT miss observation |
| `lookups,hits,misses,pfIssued,pfUseful` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0` | CRFT stats | lookup, issue and usefulness activity | lookups = hits + misses; request/usefulness fields finite |
| `pfIssued,pfUseful` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | FDIP stats | FDIP activity | fields finite and nonzero |

### Smoke validation

- Smoke command: not run; preserved binary provenance is tested directly with the formal scope.
- Expected completion marker: `end of SimPoint interval`
- Expected values, bounds, or closure relations: CRFT `icacheMissesObserved == L1I demandMisses`; CRFT lookup/request closures pass; no fatal/assert/timeout.
- Smoke result and evidence: not applicable; formal run is the authorized reproduction.

## Formal acceptance gate

- Required completion marker for every workload: `end of warmup, starting to simulate SimPoint` and `end of SimPoint interval`
- Required nonempty files: `gem5.log`, `stats.txt`, `config.json`, `config.ini`, `time.txt`
- Required database integrity checks: not applicable
- Required residual-process check: no gem5 or runner process references this experiment directory
- Required completed/total count: 1/1 workload

## Analysis and outputs

- Completion-check command: `rg -n 'end of SimPoint interval|fatal|panic|assert|timeout' results/prefetch_reproduction/06_running/crft-oldbinary-provenance-20261007-1905/formal/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log`
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir results/prefetch_reproduction/06_running/crft-oldbinary-provenance-20261007-1905/formal/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/06_running/crft-oldbinary-provenance-20261007-1905/analysis`
- Figure command: analysis command emits `crft-fdip.png` and `crft-fdip.pdf`
- Expected per-workload tables/figures: one TPCC2 row with IPC, cycles, L1I misses, CRFT and FDIP counters
- Normalization and GeoMean rule: single workload; report raw provenance comparison only, no aggregate claim
- Known limitations and `unknown_or_overlap` cases: preserved binary was built from a dirty source tree and is not a clean current-source baseline. Select the final measurement stats block, not the warmup block. The historical raw measurement stats and CSV agree. FDIP/UDP listener behavior in the saved binary differs from the recorded source commit; isolate this difference before attributing performance to CRFT architecture.

## Final result

- Final status: `complete`; archived under `03_diagnostics/crft-oldbinary-provenance-20261007-1905` after all completion/analysis gates.
- Completed/total: 1/1
- Failed or retried workloads: none
- Evidence links: `formal/benchbase-tpcc2.no_security_features/simpoint-2/{gem5.log,stats.txt,config.json,time.txt}`; `analysis/{crft-fdip.csv,validation.json,crft-fdip.png,crft-fdip.pdf}`.
- Interpretation: instructions=1,000,001; cycles=1,928,116; IPC=0.518642; L1I demand misses=22,723; CRFT accepted/useful=13,661/2,083; FDIP accepted/useful=99,991/46,758. These exactly reproduce the historical measurement. Exit status=0, wall time=2:11.85; both completion markers and all analyzer closures pass. No retries, database, or process referencing this experiment remains.
- Causal/performance claims and limits: the old 0.51 result is reproducible with the frozen binary, so restoring only the CRFT key did not restore its full execution behavior. This experiment alone does not identify which binary difference caused the regression and is not a normalized CRFT-vs-PDIP comparison.

Archived completion/analysis/figure commands (from `/data1/GB/gem5`):

```sh
rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' results/prefetch_reproduction/03_diagnostics/crft-oldbinary-provenance-20261007-1905/formal/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir results/prefetch_reproduction/03_diagnostics/crft-oldbinary-provenance-20261007-1905/formal/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/03_diagnostics/crft-oldbinary-provenance-20261007-1905/analysis
```

The analysis command emits CSV and PNG/PDF. Original launch command above records the active path; a future launch requires a new timestamped directory and preflight record, and must not overwrite this completed result.
