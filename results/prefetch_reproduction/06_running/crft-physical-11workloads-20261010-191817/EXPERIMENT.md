# Experiment record

## Identity and timing

- Experiment ID: `crft-physical-11workloads-20261010-191817`
- Status: `complete`
- Purpose: Run the complete fixed 11-workload CRFT matrix with the PDIP-style physical request path.
- Hypothesis or question: Physical CRFT should avoid the per-candidate MMU timing translation and reduce core1 iTLB/frontend contention while retaining CRFT request, cache, fill, and feedback behavior.
- Start time (ISO 8601 with timezone): `2026-10-10T19:18:17+08:00` (planned; wrapper records actual launch time)
- End time (ISO 8601 with timezone): `2026-10-10T21:46:04+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `9cad74696904861c5a6268d99df27aaca62fd7f1` (binary source commit)
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `0e4ca836767ce9c49a692041a41846351f4c5d7794adfd6a5abb116dc2684f6c`
- Configuration file and relevant parameters: `/data1/GB/gem5/gem5-configs/svr-simpoint-run-x86.py`; one arm only: `--fdp --crft --crft-physical-requests`. X86 O3 core1, 2GHz, width12, primary BTB8192, CRFT 512x8/PFQ40/TQ40/budget4. SQL/source-relative/timely-trigger/FEC-BTB/ideal/victim-BTB disabled.

## Scope and launch

- Workload/SimPoint list: `verilator` sid0, `kafka.final` sid2, `benchbase-tpcc2.no_security_features` sid2, `tomcat.dacapo-new` sid1, `benchbase-ycsb` sid3, `benchbase-twitter` sid3, `benchbase-voter` sid3, `benchbase-smallbank` sid1, `benchbase-tatp` sid0, `benchbase-sibench` sid0, `benchbase-noop` sid0; exact rows are in `inputs/quick-points.csv`.
- Warmup instructions: 10,000,000 committed instructions on core1 per run.
- Measurement instructions: 100,000,000 committed instructions on core1 per run.
- Per-workload timeout: 24,000 seconds.
- Concurrency: wrapper monitor `11`; underlying runner `--jobs 11` (at most 16).
- Launch command: from `/data1/GB/gem5`, execute:

  ```bash
  util/prefetch_reproduction/run_experiment.sh run \
    --out results/prefetch_reproduction/06_running/crft-physical-11workloads-20261010-191817 \
    --expected-runs 11 \
    --jobs 11 \
    --interval 30 \
    --wall-timeout 604800 \
    -- \
    python3 util/prefetch_reproduction/run_prefetchers.py \
      --config crft-physical \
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
      --quick-points results/prefetch_reproduction/06_running/crft-physical-11workloads-20261010-191817/inputs/quick-points.csv \
      --pdip-key-mode unified-trigger \
      --btb-entries 8192 \
      --jobs 11 \
      --timeout 24000 \
      --warmup-insts 10000000 \
      --measurement-insts 100000000 \
      --out results/prefetch_reproduction/06_running/crft-physical-11workloads-20261010-191817/formal
  ```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `thread_0.numInsts`, `thread_0.numCycles`, `thread_0.ipc` | actual core1 path from each `config.json` | final measurement block | ROI instructions, cycles, IPC | instructions in `[100000000,100000012]`; `ipc = numInsts / numCycles` |
| `fetch.status::itlbWait` | `board.processor.cores1.core` | core fetch status | frontend cycles waiting on iTLB | nonnegative; report per workload |
| `mmu.itb.exAccesses`, `mmu.itb.exMisses` | core1 MMU ITB | MMU stats | iTLB accesses and misses | nonnegative; report miss rate |
| `translationRequests`, `translationSuccess`, `translationFailures` | CRFT child `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | `CallRegionPrefetcher::Stats` | virtual translation lifecycle | physical mode requires `translationRequests == 0` |
| `physicalMapHits`, `physicalMapMisses`, `physicalRequests` | same CRFT child | `CallRegionPrefetcher::Stats` | demand VA-line to PA-line mapping and physical request generation | `physicalRequests <= physicalMapHits`; report map misses separately |
| `pfIssued` | same CRFT child | `Base::StatGroup` | accepted CRFT requests | nonnegative; preserve raw count |
| metrics V2 accepted/timely/late/coverage fields | actual CRFT child from `config.json` | metrics V2 block | useful and timely supply | apply existing Q/A/D and accepted-outcome closure |
| `demandMisses::processor.cores1.core` | `board.cache_hierarchy.l1icaches1` | L1I stats | core1 demand instruction misses | nonnegative; derive MPKI |

### Smoke validation

- Smoke command: completed at `/tmp/crft-physical-smoke-20261010/` using the binary above.
- Expected completion marker: `end of SimPoint interval` for every formal run.
- Expected values, bounds, or closure relations: physical smoke had `physicalMapHits=1463`, `physicalMapMisses=0`, `physicalRequests=1463`, `translationRequests=0`, `pfIssued=308`; formal runs must have nonempty stats and no fatal/panic/timeout.
- Smoke result and evidence: PASS; this validates the path and counters, not workload IPC.

## Formal acceptance gate

- Required completion marker for every workload: one warmup marker and one `end of SimPoint interval` per run.
- Required nonempty files: every run has nonempty `gem5.log`, `stats.txt`, `config.json`, `config.ini`, `command.json`, `exit-status.json`, and `time.txt`; wrapper state is complete with expected 11.
- Required database integrity checks: SQL is disabled; check any unexpected SQLite output with `PRAGMA integrity_check` before analysis.
- Required residual-process check: no runner or gem5 process references this experiment directory after completion.
- Required completed/total count: 11/11, failures 0, incomplete 0, pending 0.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/crft-physical-11workloads-20261010-191817`; result was `complete`, 11/11, exit 0, failures 0.
- Analysis/CSV command: final measurement blocks were extracted from the 11 `formal/*/crft-physical/simpoint-*/stats.txt` files and written to `analysis/crft-physical.csv`; closure results are recorded in `analysis/validation.md`.
- Figure command: plot per-workload IPC, iTLB wait, ITB miss rate, physical map hit/miss counts, and timely coverage from the validated CSV.
- Expected per-workload tables/figures: 11 rows, one CRFT physical arm per workload; no PDIP or virtual CRFT rows.
- Normalization and GeoMean rule: raw counters remain per workload; no CRFT/PDIP speedup or GeoMean is reported by this single-arm run. Any later comparison must rerun matching arms with the same binary and inputs.
- Known limitations and `unknown_or_overlap` cases: physical map misses may suppress candidates; reduced iTLB wait does not alone prove IPC causality; timely coverage is CRFT supply contribution, not incremental demand-miss reduction.

## Final result

- Final status: complete
- Completed/total: 11/11
- Failed or retried workloads: none; wrapper exit 0; no residual runner or gem5 process.
- Evidence links: `run-status.json`, `formal/`, `analysis/crft-physical.csv`, and `analysis/validation.md`.
- Interpretation: physical CRFT issued no CRFT MMU translations, had zero VA-to-PA map misses, and achieved arithmetic-mean accuracy 84.80%, strict timely rate 96.28%, timely yield 81.69%, and timely coverage 16.30% over the 11 fixed representatives.
- Causal/performance claims and limits: the single-arm run establishes physical-path behavior and measured IPC/iTLB values. It does not isolate the physical-path IPC effect from source/binary or run-to-run variation; a matched virtual-CRFT rerun with this exact binary is required for a clean causal delta.
