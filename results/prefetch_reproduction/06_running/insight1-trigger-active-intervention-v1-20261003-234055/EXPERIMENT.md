# Experiment record

## Identity and timing

- Experiment ID: `insight1-trigger-active-intervention-v1-20261003-234055`
- Status: `smoke`
- Purpose: active PDIP intervention after the seven-key offline replay, testing whether the same online key used for lookup and training changes table behavior and frontend outcomes.
- Hypothesis or question: A1 removes the current lookup/training identity mismatch; A2 adds the online T1 context (`trigger + cfi_type + predicted_successor`) to both operations. Improvements must be checked against IPC, FEC stall, actual useful/late/unused outcomes, and table pressure.
- Start time (ISO 8601 with timezone): `2026-10-03T23:40:55+08:00`
- End time (ISO 8601 with timezone): pending
- Replacement experiment, if rejected: pending

## Source and binary

- Repository branch: `pdip`
- Source commit: `59c8d3f759129fc30c80c900d559db31b1060f1a` plus the uncommitted active-key implementation recorded in the worktree before launch.
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256 at smoke start: `818eff8634c30b47bc6b20b646d12a1aca85467da34be021bcb5f8485c29816e`
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; FDIP + PDIP, 512 sets x 8 ways, 25% training, 2 targets/entry, 8192-entry BTB, direct target encoding (`source_relative_target_encoding=false`), 10M warmup + 100M measurement for formal runs.

## Variants and scope

| Variant | `pdip_key_mode` | Lookup key | Training key |
| --- | --- | --- | --- |
| A0 | `baseline` | current FTQ lookup | `state.trigger` |
| A1 | `unified-trigger` | `state.trigger` | `state.trigger` |
| A2 | `t1-context` | `trigger + cfi_type + predicted_successor` | same T1 tuple |

The original trigger remains in the FTQ state and debug stream. A2 hashes only fields available at FTQ insertion; `target_pc` is used only as the training label. Context modes are rejected with source-relative target encoding because the existing decoder requires the original source trigger.

- Workload/SimPoint list: `verilator`, `kafka.final`, `benchbase-tpcc2.no_security_features`, `tomcat.dacapo-new`, `benchbase-ycsb`, `benchbase-twitter`, `benchbase-voter`, `benchbase-smallbank`, `benchbase-tatp`, `benchbase-sibench`, `benchbase-noop`; all use `sid=0`.
- Warmup instructions: `10,000,000` formal; disabled for smoke.
- Measurement instructions: `100,000,000` formal; smoke uses `100,000` and `500,000` instruction runs.
- Per-workload timeout: `24000` seconds.
- Concurrency: `jobs=11` within each variant; variants have separate output trees and may be launched independently.
- Formal launch commands:
  - `python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind simpoint --config pdip --pdip-profile baseline --pdip-key-mode baseline --pdip-debug-db --jobs 11 --timeout 24000 --warmup-insts 10000000 --measurement-insts 100000000 --workload ... --out results/prefetch_reproduction/06_running/insight1-trigger-active-intervention-v1-20261003-234055/A0-baseline`
  - replace `--pdip-key-mode baseline` and output `A0-baseline` with `unified-trigger` / `A1-unified-trigger`, then `t1-context` / `A2-t1-context`.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `tableLookups`, `predictorHits`, `predictorMisses` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0` active PDIP | `stats.txt` | key lookup volume and hit/miss | hits + misses = lookups, subject to early MSHR drop after a hit |
| `trainingEvents`, `tableInsertions`, `tableReplacements` | same active PDIP | `stats.txt` | accepted training and table pressure | insertions are bounded by accepted training; replacements imply full-set allocation |
| `active_lifecycle_events` | active PDIP `pdip-debug.sqlite.core1` | SQLite table | candidate/admission/lookup/replacement/outcome lifecycle | SQLite integrity; event action counts nonzero in smoke; lookup/outcome rows reference live or historical keys |
| `finalizedFECs`, `criticalBlocks`, `fecDecodeStallCycles` | same active PDIP | `stats.txt` | FEC observation and frontend stall cost | finalized FECs are not lower than critical blocks; no fatal/assert |
| `admissionTimelyUsefulPrefetches`, `admissionLatePrefetches`, `admissionUnusedPrefetches` | same active PDIP | `stats.txt` | active usefulness outcome labels | useful + late + unused is checked against measured PDIP outcomes where the implementation exposes the complete partition |
| `board.processor.cores1.core.ipc` | configured measurement core | `stats.txt` | performance result | report per workload; no aggregate claim from partial runs |

### Smoke validation

- Smoke command: run `benchbase-noop` separately for A0, A1, and A2 at `--test-insts 100000`, then repeat at `--test-insts 500000`, with `--jobs 1 --timeout 24000 --pdip-debug-db` and output under `smoke-100k/<variant>` and `smoke-500k/<variant>`.
- Expected completion marker: `end of short instruction test`.
- Expected values, bounds, or closure relations: nonempty `stats.txt`; active SQLite `PRAGMA integrity_check = ok`; `pdip_key_mode` appears in `config.json`; at least one lookup and one training/lifecycle action where the short run reaches a PDIP event; no `fatal`, `panic`, `assert`, or timeout; lookup closure is checked from emitted counters.
- Smoke result and evidence: passed 6/6 runs. Both `100000` and `500000` instruction runs for A0/A1/A2 contain `end of short instruction test` and nonempty `stats.txt`. All six core1 SQLite files return `PRAGMA integrity_check = ok`; each has nonzero `train_candidate`, `train_accept`, `row_allocate`, `target_insert`, `target_update`, `lookup`, and `outcome` actions. A2/500K core1 closure is `tableLookups=938845`, `predictorHits=27787`, `predictorMisses=911058` (`hits + misses = lookups`), with `criticalBlocks=3245` and `trainingEvents=808`. Config JSON records the requested `pdip_key_mode` and `source_relative_target_encoding=false` for every variant.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval` in each variant's `gem5.log`.
- Required nonempty files: `stats.txt`, `gem5.log`, and active core1 `pdip-debug.sqlite` for every workload and variant.
- Required database integrity checks: `PRAGMA integrity_check = ok` for all active core1 DBs; verify `active_lifecycle_events` schema and action counts.
- Required residual-process check: no runner, `gem5.fast`, or child process remains for this experiment after completion.
- Required completed/total count: `33/33` workload-variant runs (11 workloads x A0/A1/A2); any retry is recorded and the affected output is excluded until complete.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --root results/prefetch_reproduction/06_running/insight1-trigger-active-intervention-v1-20261003-234055 --out results/prefetch_reproduction/06_running/insight1-trigger-active-intervention-v1-20261003-234055/analysis`
- Analysis/CSV command: same command; it must emit per-workload A0/A1/A2 CSVs for IPC, FEC stall, usefulness, key pressure, and lifecycle counts.
- Figure command: same command; it must emit PNG and PDF for per-workload IPC and outcome metrics, with `GeoMean` only for normalized IPC ratios.
- Expected per-workload tables/figures: all 11 workloads for every metric family, plus A0-normalized IPC ratios and a separately labeled GeoMean row.
- Normalization and GeoMean rule: sum raw event/cycle counters per workload; use GeoMean only for normalized IPC ratios.
- Known limitations and `unknown_or_overlap` cases: active lifecycle outcomes are implementation evidence, not proof that every FEC stall was caused by PDIP; passive and active arms are distribution-level comparisons, not event-paired traces; `target_pc` remains unavailable online.

## Final result

- Final status: pending smoke and formal runs.
- Completed/total: pending.
- Failed or retried workloads: pending.
- Evidence links: pending.
- Interpretation: pending active intervention results.
- Causal/performance claims and limits: offline replay supports A1/A2 as candidates; only completed active runs with unchanged configuration can support online performance conclusions.
