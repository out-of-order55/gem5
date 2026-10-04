# Experiment record

## Identity and timing

- Experiment ID: `insight1-trigger-active-seven-key-v1-20261004-154246`
- Status: `smoke`
- Purpose: Validate the online PDIP payoff of baseline plus T0, T0C, T1a, T1b, T1, T2, and T3 keys under the same table and training capacity.
- Hypothesis or question: Trigger cause, CFI type, predicted successor, and bounded previous-CFI context may improve online lookup/training alignment; extra history may increase table pressure without improving IPC.
- Start time (ISO 8601 with timezone): `2026-10-04T15:42:46+08:00` (implementation record; matrix not launched)
- End time (ISO 8601 with timezone): `2026-10-04T15:49:27+08:00` (smoke gate)
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `dd2f1762698a106cb14742a67acdbb1fd6b12128` plus the uncommitted seven-key implementation recorded in this directory
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `f8bc17820841fc14fe9b6cc1aabcbfe945af826362648069e0ea7513c4c7d0a1`
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; FDIP + PDIP, 512 sets x 8 ways, 25% training, direct target encoding, 8192-entry BTB, `pdip_key_mode` selected by arm.

## Scope and launch

- Workload/SimPoint list: `verilator`, `kafka.final`, `benchbase-tpcc2.no_security_features`, `tomcat.dacapo-new`, `benchbase-ycsb`, `benchbase-twitter`, `benchbase-voter`, `benchbase-smallbank`, `benchbase-tatp`, `benchbase-sibench`, `benchbase-noop`; one `sid=0` quick SimPoint per workload.
- Configurations: `baseline`, `unified-trigger` (T0), `t0c-context` (T0C), `t1a-context` (T1a), `t1b-context` (T1b), `t1-context` (T1), `t2-context` (T2), `t3-context` (T3).
- Warmup instructions: `10,000,000` per workload.
- Measurement instructions: `100,000,000` per workload.
- Per-workload timeout: `24,000` seconds.
- Concurrency: at most two configuration runners per batch; each runner uses `--jobs 16`.
- Launch command (smoke): `nohup setsid python3 util/prefetch_reproduction/run_active_seven_key.py --batch all --out results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246 --jobs 1 --timeout 24000 --test-insts 500000 > results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246/smoke-launch.log 2>&1 &`
- Launch command (formal): `nohup setsid python3 util/prefetch_reproduction/run_active_seven_key.py --batch all --out results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246 --jobs 16 --timeout 24000 --warmup-insts 10000000 --measurement-insts 100000000 > results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246/formal-launch.log 2>&1 &`
- Formal run deliberately omits `--pdip-debug-db`; per-event SQLite lifecycle evidence comes from prior diagnostic runs and is not mixed into this matrix.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `pdip_key_mode` | every active PDIP instance on measurement core | `config.ini` / `config.json` | selected online key | exact arm mode string is present |
| `tableLookups` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | `PriorityDirectedPrefetcher::Stats` | active key lookup count | `predictorHits + predictorMisses = tableLookups` |
| `predictorHits`, `predictorMisses` | same | `PriorityDirectedPrefetcher::Stats` | lookup result counts | non-negative and close exactly with lookups |
| `pdipWindowHits` | same | `PriorityDirectedPrefetcher::Stats` | FDIP windows opened by PDIP hits | `pdipWindowHits = predictorHits` |
| `pdipWindowsClosed` | same | `PriorityDirectedPrefetcher::Stats` | closed observation windows | `pdipWindowsClosed <= pdipWindowHits` |
| `trainingEvents` | same | `PriorityDirectedPrefetcher::Stats` | accepted target updates/inserts | non-negative; report per workload |
| `tableInsertions`, `tableReplacements` | same | `PriorityDirectedPrefetcher::Stats` | table capacity pressure | report raw counts per workload |
| `candidates`, `issued` | same | `PriorityDirectedPrefetcher::Stats` | candidate and accepted request volume | `issued <= candidates` |
| `admissionTimelyUsefulPrefetches`, `admissionLatePrefetches`, `admissionUnusedPrefetches` | same | `PriorityDirectedPrefetcher::Stats` | observed request outcomes | report as observations; zero is a limitation |
| live-target counters | same | `PriorityDirectedPrefetcher::Stats` | duplicate references and fanout at dump | report raw counters; no GeoMean |
| `finalizedFECs`, `fecDecodeStallCycles` | same | `PriorityDirectedPrefetcher::Stats` | FEC events and stall cycles | per-workload values; no causal attribution |
| `trigger cause`, `cfi_type`, `predicted_successor`, `previous_cfi1/2` | FTQ state / passive diagnostic DB | FTQ insertion snapshot | fields used by active key | source-level unit test and prior passive schema; no target_pc/resolved successor/path hash |

### Smoke validation

- Smoke command: the recorded smoke launch command above, with `benchbase-noop` selected if a one-workload smoke is desired; the current code validation used the dry-run form for all eight arms.
- Expected completion marker: `end of short instruction test`.
- Expected values, bounds, or closure relations: nonempty `stats.txt`; exact `pdip_key_mode`; `predictorHits + predictorMisses = tableLookups`; `pdipWindowHits = predictorHits`; `pdipWindowsClosed <= pdipWindowHits`; no fatal/panic/assert/timeout.
- Smoke result and evidence: runtime smoke passed `8/8` on `benchbase-noop`, each with `end of short instruction test`, nonempty stats, exact key mode, all three counter closure relations, and no fatal/panic/assert/timeout text. Evidence: each arm's `status.json`, `config.ini`, `gem5.log`, and `stats.txt` below this directory; checker command was `python3 util/prefetch_reproduction/plots/03_diagnostics/validate_active_key_smoke.py --root results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246`.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval` in all `88` runs.
- Required nonempty files: `gem5.log`, `stats.txt`, and per-run `command.sh` for every configuration/workload.
- Required database integrity checks: no formal database; if a diagnostic database is supplied, `PRAGMA integrity_check` must be `ok` and it must not be mixed into formal aggregates.
- Required residual-process check: no `run_active_seven_key.py`, `run_prefetchers.py`, or gem5 child process remains.
- Required completed/total count: `88/88`; any failed/retried workload is excluded until its replacement arm is complete.

## Analysis and outputs

- Completion-check command: `rg -l --glob 'gem5.log' 'end of SimPoint interval' results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246 | wc -l` plus per-arm status files and residual-process check.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --allow-missing-db --root results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246 --out results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-154246/analysis`
- Figure command: emitted by the analysis command; PNG and PDF are written below `analysis/`.
- Expected per-workload tables/figures: `active-seven-key-per-workload.csv`, `active-seven-key-comparison.csv`, `active-seven-key-table-pressure.csv`, `active-seven-key-outcomes.csv`; IPC, FEC stall, hit/issued/table-pressure, and trigger-key-gain PNG/PDF figures.
- Normalization and GeoMean rule: IPC ratios use baseline IPC per workload and GeoMean is computed only over those normalized ratios; raw counters and stall cycles are summed/reported per workload.
- Known limitations and `unknown_or_overlap` cases: useful/late/unused counters may be zero without lifecycle tracing; trigger/FEC labels are observations and do not establish causality; formal light runs omit per-event SQLite.

## Final result

- Final status: `smoke`
- Completed/total: `8/8` smoke runs; formal matrix not launched
- Failed or retried workloads: none
- Evidence links: source/static test commands, `build/X86/gem5.fast`, and the per-arm `command.sh`, `runner.pid`, `status.json`, `launch.log`, `gem5.log`, and `stats.txt` artifacts below this directory.
- Interpretation: all eight key modes are accepted by the built binary and produce distinct smoke lookup/hit behavior under the same workload and capacity. This is instrumentation/configuration evidence only.
- Causal/performance claims and limits: no online performance claim is made before the complete matrix passes all gates.
