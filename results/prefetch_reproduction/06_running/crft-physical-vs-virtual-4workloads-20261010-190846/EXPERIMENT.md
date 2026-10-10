# Experiment record

## Identity and timing

- Experiment ID: `crft-physical-vs-virtual-4workloads-20261010-190846`
- Status: `planned`
- Purpose: Measure whether the PDIP-style CRFT physical request path removes the CRFT virtual translation and frontend TLB cost on the four affected server workloads.
- Hypothesis or question: `crft-physical` should reduce CRFT translation activity and core1 iTLB wait relative to virtual `crft`, while preserving the same CRFT predictor, PFQ, cache admission, and fill lifecycle; compare both against PDIP T0.
- Start time (ISO 8601 with timezone): `2026-10-10T19:08:46+08:00` (planned; user launch time is recorded by the wrapper)
- End time (ISO 8601 with timezone): pending user launch
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `9cad74696904861c5a6268d99df27aaca62fd7f1` (`Add CRFT physical request path`)
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `0e4ca836767ce9c49a692041a41846351f4c5d7794adfd6a5abb116dc2684f6c`
- Configuration file and relevant parameters: `/data1/GB/gem5/gem5-configs/svr-simpoint-run-x86.py`; X86 O3 core1 measurement, 2GHz, width12, primary BTB8192, L1I CRFT 512x8/PFQ40/TQ40/budget4, FDIP enabled for all three arms. PDIP is T0 `unified-trigger`, 512x8, 10-bit tag, 25% training. CRFT virtual uses MMU timing translation; `crft-physical` uses demand VA-line to PA-line mapping and `--crft-physical-requests`. SQL/source-relative/timely-trigger/FEC-BTB/ideal/victim-BTB are disabled.

## Scope and launch

- Workload/SimPoint list: `benchbase-sibench` sid0, `benchbase-tatp` sid0, `benchbase-smallbank` sid1, and `benchbase-tpcc2.no_security_features` sid2, selected by `inputs/quick-points.csv`; 4 workloads x 3 arms = 12 runs.
- Warmup instructions: 10,000,000 committed instructions on core1 per run.
- Measurement instructions: 100,000,000 committed instructions on core1 per run.
- Per-workload timeout: 24,000 seconds.
- Concurrency: wrapper monitor jobs `12`; underlying runner jobs `12` (maximum allowed is 16).
- Launch command: from `/data1/GB/gem5`, execute the following command as the user:

  ```bash
  util/prefetch_reproduction/run_experiment.sh run \
    --out results/prefetch_reproduction/06_running/crft-physical-vs-virtual-4workloads-20261010-190846 \
    --expected-runs 12 \
    --jobs 12 \
    --interval 30 \
    --wall-timeout 604800 \
    -- \
    python3 util/prefetch_reproduction/run_prefetchers.py \
      --config pdip \
      --config crft \
      --config crft-physical \
      --workload benchbase-sibench \
      --workload benchbase-tatp \
      --workload benchbase-smallbank \
      --workload benchbase-tpcc2.no_security_features \
      --quick-points results/prefetch_reproduction/06_running/crft-physical-vs-virtual-4workloads-20261010-190846/inputs/quick-points.csv \
      --pdip-key-mode unified-trigger \
      --btb-entries 8192 \
      --jobs 12 \
      --timeout 24000 \
      --warmup-insts 10000000 \
      --measurement-insts 100000000 \
      --out results/prefetch_reproduction/06_running/crft-physical-vs-virtual-4workloads-20261010-190846/formal
  ```

- Do not start the command from an existing experiment directory and do not add `--force`; the output directory is new and the wrapper records the exact argv.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `thread_0.numInsts`, `thread_0.numCycles`, `thread_0.ipc` | actual core1 path from each run `config.json` | core1 final measurement block | ROI instructions, cycles, IPC | instructions in `[100000000,100000012]`; `ipc = numInsts / numCycles` |
| `fetch.status::itlbWait` | `board.processor.cores1.core` | core fetch status | frontend cycles waiting on iTLB | compare virtual CRFT to physical CRFT and PDIP on identical input |
| `mmu.itb.exAccesses`, `mmu.itb.exMisses` | core1 MMU ITB | MMU stats | instruction TLB accesses and misses | nonnegative; report accesses, misses, miss rate per arm |
| `translationRequests`, `translationSuccess`, `translationFailures` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` for CRFT arms | `CallRegionPrefetcher::Stats` | CRFT virtual translation lifecycle | virtual: `success + failures <= requests`; physical: `translationRequests == 0` |
| `physicalMapHits`, `physicalMapMisses`, `physicalRequests` | same CRFT instance for `crft-physical` | `CallRegionPrefetcher::Stats` | demand VA-line to PA-line mapping and direct physical request path | physical: `physicalRequests <= physicalMapHits`; report misses separately; virtual values must be zero |
| `pfIssued` | CRFT child and shared L1I prefetch stats | `Base::StatGroup` / cache stats | accepted CRFT requests | compare child request volume; do not infer usefulness from issued count |
| `prefetchMetricsV2` accepted/timely/late/coverage fields | actual child instance from `config.json` | metrics V2 final block | accepted supply and timely contribution | apply existing `Q=A+D`, `A=T+L+N+O+X+P`, `L=M+R` closures |
| `demandMisses::processor.cores1.core` | `board.cache_hierarchy.l1icaches1` | L1I cache stats | core1 instruction demand misses | nonnegative; derive MPKI using measured instructions |

### Smoke validation

- Smoke command: completed before this formal launch with `/tmp/crft-physical-smoke-20261010/`; virtual and physical CRFT plus FEC-BTB and metrics V2 smoke passed using the binary SHA256 above.
- Expected completion marker: `end of SimPoint interval` for every SimPoint run.
- Expected values, bounds, or closure relations: `config.json` must show `CallRegionPrefetcher` at the CRFT child; `crft-physical` must contain `crft_physical_requests=true`; physical smoke behavior is `physicalMapHits=1463`, `physicalMapMisses=0`, `physicalRequests=1463`, `translationRequests=0`, `pfIssued=308`; no fatal/panic/timeout.
- Smoke result and evidence: PASS; the smoke evidence is request-path validation only and is not a formal IPC result.

## Formal acceptance gate

- Required completion marker for every workload: one `end of warmup, starting to simulate SimPoint` and one `end of SimPoint interval` in each run log.
- Required nonempty files: each of 12 runs must contain nonempty `gem5.log`, `stats.txt`, `config.json`, `config.ini`, `command.json`, `exit-status.json`, and `time.txt`; wrapper `run-status.json` must be `complete` with expected 12.
- Required database integrity checks: SQL is disabled; if any SQLite file appears, run `PRAGMA integrity_check` and reject it from analysis if it fails.
- Required residual-process check: no runner or gem5 process may reference this experiment directory after completion.
- Required completed/total count: 12/12, failures 0, incomplete 0, pending 0; no aggregate or causal claim from partial output.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/crft-physical-vs-virtual-4workloads-20261010-190846`; then inspect `run-status.json` and all 12 `exit-status.json` files.
- Analysis/CSV command: after 12/12 completion, run the existing CRFT/PDIP metrics analyzer against `formal/` and write CSV/validation output under `analysis/`; retain per-workload rows for `pdip`, `crft`, and `crft-physical`. If the existing analyzer does not recognize `crft-physical`, stop and extend its arm whitelist before reporting aggregates.
- Figure command: generate per-workload IPC, iTLB wait, ITB miss-rate, translation, physical-map and timely-coverage figures from the validated analysis CSV; no figure is valid before the 12/12 gate.
- Expected per-workload tables/figures: four rows with IPC/cycles, iTLB wait, ITB accesses/misses, CRFT translation/physical counters, accepted/pfIssued, demand misses, and metrics V2 timely coverage; one arm-paired comparison for each workload.
- Normalization and GeoMean rule: report raw counters per workload; compute IPC ratios as `crft / pdip` and `crft-physical / pdip`, with an unweighted GeoMean over these four fixed representatives only. Do not take GeoMean of raw counters or reuse the previous 11-workload result.
- Known limitations and `unknown_or_overlap` cases: physical map misses can suppress CRFT candidates and may trade translation savings for lower request coverage; a lower iTLB wait count alone does not prove IPC causality. This three-arm experiment has no FDIP-only counterfactual, and `timelyCoverage` is child supply contribution rather than incremental demand-miss reduction.

## Final result

- Final status: pending user launch
- Completed/total: 0/12
- Failed or retried workloads: pending
- Evidence links: `inputs/quick-points.csv`, `EXPERIMENT.md`, wrapper `run-status.json`, `formal/`, and post-gate `analysis/`
- Interpretation: pending formal run
- Causal/performance claims and limits: pending; smoke evidence does not establish workload IPC improvement.
