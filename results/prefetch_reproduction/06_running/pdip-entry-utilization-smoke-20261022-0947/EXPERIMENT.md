# Experiment record

## Identity and timing

- Experiment ID: `pdip-entry-utilization-smoke-20261022-0947`
- Status: smoke validation (bounded; no formal matrix)
- Purpose: validate per-entry PDIP utilization and useful-prefetch threshold counters.
- Hypothesis or question: a hit marks one entry generation used; each generation is counted once after its fourth demand-used outcome, while timely-useful outcomes are reported separately. Outstanding prefetches remain attributed to the generation that issued them after replacement.
- Start time (ISO 8601 with timezone): 2026-10-22T09:47:00+08:00
- End time (ISO 8601 with timezone): 2026-10-22T10:02:26+08:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `1cea255f6e8b47b55dc3861993ba029daa6d88ee` plus the current dirty worktree
- Binary path: `results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/build/X86/gem5.fast`
- Binary SHA256: `b05ed43514798c60868c8040a5fa65abba34c499390f18d292737b845f3e673e`
- Build result: PASS; SCons completed the isolated `gem5.fast` target.
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; `benchbase-ycsb`, SimPoint 0, FDIP+PDIP event-trigger with `unified-trigger`, 512 sets x 8 ways, 25% training, virtual targets, 32KiB PTW cache, BTB8192, and `--test-insts 1000000`.

## Scope and launch

- Workload/SimPoint list: `benchbase-ycsb`, SimPoint 0
- Warmup instructions: restored SimPoint checkpoint; no additional warmup
- Measurement instructions: 1,000,000 instructions (`--test-insts 1000000`)
- Per-workload timeout: 600 seconds
- Concurrency: 1
- Launch command: `python3 results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/run_smoke.py`
- Build command: `scons results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/build/X86/gem5.fast -j 16`

## Statistics to validate

Configured instance: `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; source block: that instance in `stats.txt`.

| Statistic | Expected meaning | Validation relation |
| --- | --- | --- |
| `tableEntryGenerationsUsed` | Distinct table-entry generations hit during this stats interval, including generations later replaced. | Positive in smoke; no greater than `predictorHits`. |
| `tableEntryGenerationsDemandUsedGt3` | Entry generations with more than three timely or late demand-used prefetches. | No greater than generations used or the sum of timely-useful and late outcomes. |
| `tableEntryGenerationsTimelyUsefulGt3` | Entry generations with more than three timely-useful prefetches. | No greater than demand-used generations over the threshold. |
| `tableEntryCapacityAtDump` | Configured table capacity at stats dump. | Equals 512 x 8 = 4096. |
| `tableEntriesResidentAtDump` | Valid table entries resident at stats dump. | No greater than capacity. |
| `tableEntriesUsedAtDump` | Resident entries hit during this stats interval. | No greater than resident entries. |
| `tableEntriesDemandUsedGt3AtDump` | Resident entries with more than three timely or late demand-used prefetches. | No greater than resident entries used. |
| `tableEntriesTimelyUsefulGt3AtDump` | Resident entries with more than three timely-useful prefetches. | No greater than resident demand-used entries over the threshold. |

### Smoke validation

- Smoke command: `python3 results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/run_smoke.py`
- Expected completion marker: `end of short instruction test` exactly once; exit code 0.
- Expected values, bounds, or closure relations: the configured instance has capacity 4096; resident count is within capacity; all used and `>3` snapshot counts are nested; cumulative timely-useful `>3` is no greater than demand-used `>3`, which is no greater than generations used and `predictorHits`; the smoke exercises a hit, a resident used entry, and a generation with more than three demand-used prefetches.
- Validation command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_entry_utilization.py --run results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/run --out results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/analysis/validation.json`
- Smoke result and evidence: PASS. `analysis/validation.json` confirms the active 512x8, 25%-training PDIP instance and all closure checks. The final stats block reports capacity 4096, 654 resident entries, 639 resident entries used during the interval, 639 used entry generations, 508 generations with more than three demand-used prefetches, and 494 with more than three timely-useful prefetches. The run completed in 70.64 seconds with exit code 0.

## Formal acceptance gate

- Formal experiment: not launched; this directory contains a bounded instrumentation smoke only.
- Required completion marker: `end of short instruction test`
- Required nonempty files: `run/gem5.log`, `run/stats.txt`, `run/config.json`, `run/exit-status.json`, and `analysis/validation.json`.
- Required database integrity checks: not applicable; this smoke does not produce a database.
- Required residual-process check: smoke PID 247055 exited; the runner returned successfully and no process from this smoke remains.
- Required completed/total count: 1/1.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_entry_utilization.py --run results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/run --out results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/analysis/validation.json`
- Analysis/CSV command: same validation command; the smoke reports counter semantics, not performance.
- Figure command: not applicable.
- Expected output files: `analysis/validation.json` and the run's gem5 log, config, stats, and exit status.
- Normalization and GeoMean rule: not applicable.
- Known limitations and `unknown_or_overlap` cases: this smoke validates instrumentation and counter closure only; it makes no workload-wide utilization or performance claim. Checkpoint restore emitted a legacy version-tag warning; the short test completed with the expected marker and no fatal or panic.

## Final result

- Final status: PASS (bounded instrumentation smoke only)
- Completed/total: 1/1; 0 failures, 0 retries; no residual smoke process.
- Evidence links: `run/stats.txt`, `run/config.json`, `run/exit-status.json`, `analysis/validation.json`.
- Interpretation: 639 of 4096 configured slots were both resident at dump and used during this interval (15.60% of capacity); 639 of 654 resident entries were used (97.71%). Across entry generations, 508 exceeded three demand-used prefetch outcomes including late uses, and 494 exceeded three timely-useful outcomes. The validator and Python syntax checks passed.
- Causal/performance claims and limits: no causal or performance claim
