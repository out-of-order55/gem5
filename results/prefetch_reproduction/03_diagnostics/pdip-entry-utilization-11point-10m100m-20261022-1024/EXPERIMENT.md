# Experiment record

## Identity and timing

- Experiment ID: `pdip-entry-utilization-11point-10m100m-20261022-1024`
- Status: `complete`; formal launch was user-executed and independently validated
- Purpose: measure PDIP table-entry usage and entry generations with more than three useful outcomes over the fixed 11-point workload scope.
- Hypothesis or question: the smoke-validated counters will be emitted by the configured PDIP instance for every 100M-instruction ROI; report resident-slot usage and cumulative entry-generation counts separately.
- Start time (ISO 8601 with timezone): `2026-10-22T10:31:37+08:00` (`run-status.json`: `2026-10-22T02:31:37+00:00`).
- End time (ISO 8601 with timezone): `2026-10-22T13:10:19+08:00` (`run-status.json`: `2026-10-22T05:10:19+00:00`).
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: smoke build used `1cea255f6e8b47b55dc3861993ba029daa6d88ee` plus the dirty worktree recorded in its experiment document; the utilization instrumentation was committed as `a31e347c2445262c25a65b84ad3d688dd12be278`.
- Binary path: `results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/build/X86/gem5.fast`
- Binary SHA256: `b05ed43514798c60868c8040a5fa65abba34c499390f18d292737b845f3e673e`
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; `--config pdip`, profile `baseline`, key `unified-trigger`, 512 sets x 8 ways, 10-bit tag, 25% training, event-trigger training, virtual targets, 32KiB PTW cache, BTB8192; returns, source-relative encoding, buffered training, and repeat filtering are disabled. The binary and counters passed the YCSB short smoke in `pdip-entry-utilization-smoke-20261022-0947/EXPERIMENT.md`.

## Scope and launch

- Workload/SimPoint list: 11 fixed points from `inputs/quick-points.csv`: `verilator/0`, `kafka.final/2`, `benchbase-tpcc2.no_security_features/2`, `tomcat.dacapo-new/1`, `benchbase-ycsb/3`, `benchbase-twitter/3`, `benchbase-voter/3`, `benchbase-smallbank/1`, `benchbase-tatp/0`, `benchbase-sibench/0`, `benchbase-noop/0`.
- Warmup instructions: 10,000,000 per point.
- Measurement instructions: 100,000,000 per point.
- Per-workload timeout: 24,000 seconds.
- Concurrency: 16.
- Wrapper wall timeout: 86,400 seconds.
- Frozen quick-points SHA256: `790b2da62e72df5e53ae3cbd6918915e8d213541d72f733b11c98d5300a69672`; the runner loader accepted all 11 workload/SID pairs.
- Launch command: run the following from `/data1/GB/gem5`.

```bash
util/prefetch_reproduction/run_experiment.sh run \
  --out results/prefetch_reproduction/06_running/pdip-entry-utilization-11point-10m100m-20261022-1024 \
  --expected-runs 11 --jobs 16 --marker "end of SimPoint interval" \
  --wall-timeout 86400 -- \
  env PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/build/X86/gem5.fast \
  python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile baseline --pdip-key-mode unified-trigger \
  --ptw-cache-size 32KiB --btb-entries 8192 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --timeout 24000 --jobs 16 \
  --quick-points results/prefetch_reproduction/06_running/pdip-entry-utilization-11point-10m100m-20261022-1024/inputs/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-entry-utilization-11point-10m100m-20261022-1024/formal
```

## Statistics to validate

Configured instance: `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; source block: that instance in each `formal/<workload>/pdip/simpoint-<sid>/stats.txt`.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `tableEntryGenerationsUsed` | core 1 PDIP | `stats.txt` | Entry generations hit at least once during the statistics interval; replacement can create another generation for a slot. | Nonnegative and no greater than `predictorHits`. |
| `tableEntryGenerationsDemandUsedGt3` | core 1 PDIP | `stats.txt` | Entry generations with more than three timely-or-late demand uses. | No greater than generations used. |
| `tableEntryGenerationsTimelyUsefulGt3` | core 1 PDIP | `stats.txt` | Entry generations with more than three lifecycle resident-hit outcomes. | No greater than demand-used generations over threshold. |
| `tableEntryCapacityAtDump` | core 1 PDIP | `stats.txt` | Configured PDIP table capacity. | Equals 512 x 8 = 4096. |
| `tableEntriesResidentAtDump` | core 1 PDIP | `stats.txt` | Valid entries resident at stats dump. | No greater than capacity. |
| `tableEntriesUsedAtDump` | core 1 PDIP | `stats.txt` | Resident entries hit during this statistics interval. | No greater than resident entries. |
| `tableEntriesDemandUsedGt3AtDump` | core 1 PDIP | `stats.txt` | Resident entries with more than three timely-or-late demand uses. | No greater than resident entries used. |
| `tableEntriesTimelyUsefulGt3AtDump` | core 1 PDIP | `stats.txt` | Resident entries with more than three lifecycle resident-hit outcomes. | No greater than resident demand-used entries over threshold. |

`tableEntryGenerationsUsed` is the cumulative generation count for the interval and can include replaced entries; the `tableEntries*AtDump` counters describe entries still resident at the final dump. `tableEntryGenerationsTimelyUsefulGt3` counts entries over the threshold, not the total number of individual successful prefetches.

### Smoke validation

- Smoke command: `python3 results/prefetch_reproduction/06_running/pdip-entry-utilization-smoke-20261022-0947/run_smoke.py`
- Expected completion marker: `end of short instruction test` exactly once; exit code 0.
- Expected values, bounds, or closure relations: configured capacity 4096; resident counts within capacity; all `used` and `>3` counters nested; timely-useful `>3` <= demand-used `>3` <= generations used <= `predictorHits`.
- Smoke result and evidence: PASS. `analysis/validation.json` reports capacity 4096, 639 used entry generations, 508 demand-used generations over threshold, and 494 timely-useful generations over threshold; all closure checks passed.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval`.
- Required nonempty files for every point: `gem5.log`, `stats.txt`, `config.json`, and `exit-status.json` under `formal/<workload>/pdip/simpoint-<sid>/`.
- Required database integrity checks: not applicable; no database is enabled.
- Required residual-process check: no wrapper, runner, or gem5 child process remains after completion.
- Required completed/total count: 11/11, exit code 0, wrapper state `complete`.
- The wrapper-level completion check is `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-entry-utilization-11point-10m100m-20261022-1024 --follow`.

## Analysis and outputs

- Completion check: the archived `run-status.json` records wrapper state `complete`, exit 0, and 11/11 complete; the analysis command below revalidates each job and checks recorded PIDs are absent. The wrapper `status` subcommand only accepts active paths under `06_running`, so it is not applicable after archival.
- Analysis/CSV/figure command:

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_entry_utilization.py \
  --root results/prefetch_reproduction/03_diagnostics/pdip-entry-utilization-11point-10m100m-20261022-1024
```

- Output files: `analysis/validation.json`, `analysis/per-workload.csv`, `analysis/summary.json`, `analysis/REPORT.md`, `analysis/entry-utilization.png`, `analysis/entry-utilization.pdf`, `analysis/entry-utilization-geomean.png`, and `analysis/entry-utilization-geomean.pdf`.
- Normalization and GeoMean rule: not applicable to raw entry and event counts.
- Known limitations and `unknown_or_overlap` cases: cumulative entry generations can exceed 4096 because a table slot can be replaced and used again; use the resident-at-dump counters for an end-of-interval slot snapshot. The lifecycle Timely class includes resident demand hits without the stricter Metrics V2 `whenReady` test. The run does not record the union of physical `(set, way)` slots ever used or time-average occupancy.

## Final result

- Final status: complete and archived under `03_diagnostics` after validation.
- Analyzer validation: `python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_entry_utilization.py` and the archived analysis command passed. The analyzer checks the shared `EVENT_TRIGGER_BASELINE_PARAMS`, all 11 wrapper completions, nonnegative integer counts, resident-generation subset and fourth-outcome lower bounds, and frozen binary/input SHA256 equality before writing results. A temporary input copy with one extra newline was rejected with `provenance_hash_mismatch`; the original inputs and formal results were unchanged.
- Completed/total: 11/11; every job has exit code 0, one completion marker, two complete stats blocks, and the intended config.
- Failed or retried workloads: none.
- Evidence links: `run-status.json`, `analysis/validation.json`, `analysis/per-workload.csv`, `analysis/REPORT.md`, and `analysis/entry-utilization.{png,pdf}`.
- Interpretation: TPCC2 ends at 4078/4096 resident entries and experiences 5918 ROI replacements; other workloads end at 11.0%--57.3% occupancy. Qualifying demand-use share among resident-used entries ranges from 51.1% to 96.3%.
- Causal/performance claims and limits: this measurement reports table-entry generations and end-of-ROI residency only. It does not establish time-average occupancy, unique physical-slot coverage, capacity-reduction performance, or a causal relation between replacement and IPC.
