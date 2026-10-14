# Experiment record

## Identity and timing

- Experiment ID: `pdip-va-ptw-baseline-v1-20261014-165338`.
- Status: `planned`; smoke and formal execution have not been launched.
- Purpose: Establish a matched PDIP baseline with source-relative virtual target encoding and the existing per-core 32KiB physical page-table data cache.
- Hypothesis or question: With VA encoding and PTW cache held constant, quantify the IPC, accuracy, timeliness, translation traffic and accepted prefetch difference caused by buffered-trigger training.
- Start time (ISO 8601 with timezone): planned 2026-10-14T16:53:38+08:00; runtime start pending user execution.
- End time (ISO 8601 with timezone): pending formal completion.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: `pdip`.
- Source commit: `fc64bcfae0bf437d8567350adaf664dbfb42fec3` recorded in the reused binary provenance.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/binary/gem5.fast`.
- Binary SHA256: `15508a13d8cee7837250565698f39b9167e9d137c40088ccf80a873d8fa7ed29`.
- Configuration file and relevant parameters: reused frozen `svr-simpoint-run-x86.py`; FDIP+PDIP, PDIP 512x8/tag10/train25%, `pdip_key_mode=unified-trigger`, source-relative VA target encoding payload60/confidence2/usefulness feedback enabled, `buffered_trigger_training=false`, BTB8192, existing MMUCache32KiB/4-way/64B/1-1-1/20MSHR, no TLB or final translation cache change, no dictionary/FEC-BTB/ideal/victim/SQLite.

## Scope and launch

- Workload/SimPoint list: `verilator:0`, `kafka.final:2`, `benchbase-tpcc2.no_security_features:2`, `tomcat.dacapo-new:1`, `benchbase-ycsb:3`, `benchbase-twitter:3`, `benchbase-voter:3`, `benchbase-smallbank:1`, `benchbase-tatp:0`, `benchbase-sibench:0`, `benchbase-noop:0`, from the frozen `quick-points.csv`.
- Warmup instructions: `10000000`.
- Measurement instructions: `100000000`.
- Per-workload timeout: `24000` seconds.
- Concurrency: `16` maximum, `11` formal jobs.
- Launch command: see the exact user command in [HANDOFF.md](../HANDOFF.md), under “Formal 11-point launch”.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `source_relative_target_encoding`, `buffered_trigger_training`, `ptw-cache-size` | actual PDIP child and `board.cache_hierarchy.mmucaches*` | `config.json` | matched VA + PTW baseline configuration | VA=true, buffered=false, cache=32768, all cores identical; no final translation-cache/TLB fields |
| `core1.commitStats0.numInsts`, `core1.numCycles`, `core1.ipc` | measurement core 1 | final stats block | ROI IPC | committed instructions and cycle bounds; IPC equals insts/cycles |
| `prefetchMetricsV2` | L1I PDIP and MultiPrefetcher | final stats block | issued, dequeued, accepted, translation and usefulness lifecycle | child-to-Multi sums; accepted equals L1I HardPFReq MSHR admission |
| `pdipQueueIssued`, `pdipAccepted`, `pdipDropped`, `pdipAcceptedRefills`, `pdipOutstandingInflight` | L1I PDIP | final stats block | PDIP request cohort | issued=accepted+dropped; accepted=refills+inflight; refills=V2 fill samples |
| `translationStarted`, `translationSuccess`, `translationFailed` | L1I PDIP | final stats block | VA target translation activity | success+failed is bounded by started; translationStarted is not itself page-walk count |
| `overallAccesses`, `overallHits`, `overallMisses` | each `board.cache_hierarchy.mmucaches*` | final stats block | physical PDE/PTE data-cache activity | accesses=hits+misses |
| `end of SimPoint interval` | each formal `gem5.log` | log | complete SimPoint ROI | exactly one marker, exit 0, no fatal/panic/assert/timeout |

### Smoke validation

- Smoke command: both commands in [HANDOFF.md](../HANDOFF.md), under “Smoke and short ROI validation”; user executes them before formal launch.
- Expected completion marker: exactly one short-run completion record for the 1M instruction run; valid warmup/measurement stats for the 100K/100K reset run.
- Expected values, bounds, or closure relations: actual config has source-relative encoding true, buffered trigger false and PTW cache 32KiB; VA translation success/failure is exercised; PDIP/V2/Multi/cache closure passes; MMUCache has both hits and misses.
- Smoke result and evidence: pending user execution; no formal launch is authorized by this document.

## Formal acceptance gate

- Required completion marker for every workload: exactly one `end of SimPoint interval` in each formal `gem5.log`.
- Required nonempty files: `gem5.log`, `stats.txt`, `config.json`, `command.json`, `exit-status.json` for all 11 runs, plus wrapper `launcher.log`, `progress.log` and `run-status.json`.
- Required database integrity checks: SQLite is disabled; any formal SQLite artifact rejects the arm.
- Required residual-process check: no owned wrapper, runner or gem5 process after completion.
- Required completed/total count: `11/11`, all exit 0, no retries/failures/timeouts/cancellations, all config/ROI/statistic closures passing.

## Analysis and outputs

- Completion-check command: `/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-va-ptw-baseline-v1-20261014-165338/formal --follow`.
- Analysis/CSV command: after completion, validate each selected run with `util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py --mode formal --run-dir <run> --out <run>/metrics-validation`, then use a new paired VA/PTW comparator under `util/prefetch_reproduction/plots/03_diagnostics/` that reads this arm and the completed treatment. The comparator must refuse incomplete arms and emit per-workload CSV plus validation JSON.
- Figure command: the paired comparator must emit PNG and PDF with per-workload IPC speedup, accuracy, timeliness and a GeoMean IPC speedup bar.
- Expected per-workload tables/figures: both arm IPC, IPC ratio, PDIP accepted/issued, translation started/success/failed, accuracy, timely rate, MMUCache accesses/hits/misses; 11 workload rows and a GeoMean row only for IPC ratios.
- Normalization and GeoMean rule: `speedup = treatment IPC / this baseline IPC`; equal-weight GeoMean over 11 ratios after 22/22 acceptance. Sum raw events before aggregate accuracy/timeliness; no GeoMean for raw counts or percentages.
- Known limitations and `unknown_or_overlap` cases: same VA encoding and PTW cache are intentionally shared, so this arm isolates buffered-trigger training only; stage wait counters overlap; translationStarted is not page-walk count; pending/unknown outcomes remain explicit; one selected SimPoint per workload is not full SimPoint-weighted performance.

## Final result

- Final status: planned; no runtime result yet.
- Completed/total: 0/11 formal before user launch.
- Failed or retried workloads: none attempted.
- Evidence links: [experiment handoff](../HANDOFF.md); final raw results, CSV, figures and validation are pending user execution and acceptance.
- Interpretation: none until 11/11 passes the formal gate.
- Causal/performance claims and limits: this arm is designed to compare against the completed buf+VA+32KiB arm with only buffered-trigger training changed; it must not be compared as the primary baseline to the old physical-target or 8KiB historical T0.
