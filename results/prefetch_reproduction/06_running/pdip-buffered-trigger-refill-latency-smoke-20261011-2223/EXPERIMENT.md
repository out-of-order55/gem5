# Experiment record

## Identity and timing

- Experiment ID: `pdip-buffered-trigger-refill-latency-smoke-20261011-2223`
- Status: `complete`
- Purpose: Validate that buffered trigger selection uses each demand miss's observed refill latency.
- Hypothesis or question: Selection occurs after `notifyFill()`, with `refillLatency = refillTick - missTick` and no fixed service-latency value in the deadline calculation.
- Start time (ISO 8601 with timezone): `2026-10-11T22:23:21+08:00`
- End time (ISO 8601 with timezone): `2026-10-11T22:25:10+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `3880eac06f0ffeb6cd8872c7c5fafff2e1842ae0` plus working-tree changes under test
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `6ee414c61dc916c3be8f15e2d80b5afbd968b7345f894b1925e70a4d3a648b5d`
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; functional `compression`, PDIP `unified-trigger`, 512 sets x 8 ways, 10-bit tag, 25% training, buffered trigger training enabled, 6 entries. The legacy service-latency parameter remains at its default only for compatibility and is not used by selection.

## Scope and launch

- Workload/SimPoint list: functional `compression`, short instruction test, no SimPoint interval
- Warmup instructions: disabled for short test
- Measurement instructions: disabled for short test; `--test-insts 10000`
- Per-workload timeout: 120 seconds
- Concurrency: 1
- Launch command: `python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-trigger-refill-latency-smoke-20261011-2223/smoke --force`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `bufferedTriggerObserved` | measurement L1I PDIP instance | `notifyFTQInsert()` | Original trigger snapshots inserted into the bounded buffer | Nonnegative; history is bounded by 6 live entries |
| `bufferedTriggerSelected` | measurement L1I PDIP instance | `selectBufferedTrigger()` | Misses assigned a buffered trigger after refill | `selected = timely + fallback` |
| `bufferedTriggerTimelySelected` | measurement L1I PDIP instance | `selectBufferedTrigger()` deadline branch | Selected snapshots satisfying the current miss's measured refill-latency deadline | `timely <= selected` |
| `bufferedTriggerFallback` | measurement L1I PDIP instance | `selectBufferedTrigger()` fallback branch | Earliest eligible pre-miss snapshot when no timely snapshot exists | `fallback <= selected` |
| `bufferedTriggerNoEligibleHistory` | measurement L1I PDIP instance | `selectBufferedTrigger()` no-candidate branch | Refill-observed misses without an eligible history record | Nonnegative |
| `bufferedTriggerLeadCycles` | measurement L1I PDIP instance | selected snapshot | Lead from selected `readyTick` to `missTick` | histogram samples equal `selected` |

### Smoke validation

- Smoke command: same as the launch command above.
- Expected completion marker: `end of short instruction test`
- Expected values, bounds, or closure relations: counters are emitted by the configured PDIP instance; `bufferedTriggerTimelySelected + bufferedTriggerFallback == bufferedTriggerSelected`; `bufferedTriggerLeadCycles::samples == bufferedTriggerSelected`; no runner or gem5 process remains.
- Smoke result and evidence: `compression/pdip/simpoint-0/gem5.log` contains `end of short instruction test`; the measurement L1I PDIP stats block reports `observed=17497`, `selected=14`, `timely=14`, `fallback=0`, `noEligible=4`, `squashed=4086`, and `bufferedTriggerLeadCycles::samples=14`. The run exited with code 0 and no matching smoke runner or gem5 process remains.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval` for a formal matrix
- Required nonempty files: each workload `stats.txt`, `gem5.log`, `config.json`, and launcher records
- Required database integrity checks: SQLite integrity only if debug DB is enabled
- Required residual-process check: no runner or gem5 child process remains
- Required completed/total count: all requested workloads and SimPoints

## Analysis and outputs

- Completion-check command: `rg -L "end of SimPoint interval" results/prefetch_reproduction/06_running/pdip-buffered-trigger-refill-latency-smoke-20261011-2223/formal/**/gem5.log`
- Analysis/CSV command: none for this smoke-only record
- Figure command: none for this smoke-only record
- Expected per-workload tables/figures: counter excerpt and closure check only
- Normalization and GeoMean rule: no performance aggregate is published from this smoke
- Known limitations and `unknown_or_overlap` cases: this short functional run validates event ordering, parameter wiring, and counter closure; it does not establish performance or causal effectiveness.

## Final result

- Final status: `complete`
- Completed/total: 1/1 smoke workload
- Failed or retried workloads: none
- Evidence links: `smoke/compression/pdip/simpoint-0/gem5.log`, `smoke/compression/pdip/simpoint-0/stats.txt`, `smoke/compression/pdip/simpoint-0/config.json`, `smoke/compression/pdip/simpoint-0/exit-status.json`
- Interpretation: current refill-latency-based selection wiring, parameter propagation, counter emission, and selection closure passed the short validation.
- Causal/performance claims and limits: none from smoke alone

This evidence covers the initial refill-latency revision. Final helper/boundary and buffer-off validation is recorded in [the final smoke record](../../05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/EXPERIMENT.md).
