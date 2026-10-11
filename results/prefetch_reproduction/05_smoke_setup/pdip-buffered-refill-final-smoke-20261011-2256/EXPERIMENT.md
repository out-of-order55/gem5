# Experiment record

## Identity and timing

- Experiment ID: `pdip-buffered-refill-final-smoke-20261011-2256`
- Status: `complete`
- Purpose: Validate the final refill-latency-based buffered-trigger implementation and its counter lifecycle.
- Hypothesis or question: The same selection helper uses each miss's own `refillTick - missTick`; buffer-off emits zero buffered counters while the normal PDIP path remains valid.
- Start time (ISO 8601 with timezone): `2026-10-11T22:56:00+08:00`
- End time (ISO 8601 with timezone): `2026-10-11T22:59:29+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `3880eac06f0ffeb6cd8872c7c5fafff2e1842ae0` plus working-tree changes under test
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `5661bb6e6a688ae10ba9368f809ead32ba8d51d2ee9dce80647fee35c2aec757`
- Configuration file and relevant parameters: functional `compression`, 10,000 instructions, core1 FDIP+PDIP, unified-trigger, 512 sets x 8 ways, tag10, train25%, BTB8192. `buffer-on` enables 6 buffered entries; `buffer-off` uses the baseline profile. The legacy service-latency parameter is compatibility-only.

## Scope and launch

- Workload/SimPoint list: functional `compression`, no SimPoint interval; two arms
- Warmup instructions: disabled for short test
- Measurement instructions: disabled for short test; `--test-insts 10000`
- Per-workload timeout: 120 seconds
- Concurrency: 1
- Launch commands:
  - `python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-final-smoke-20261011-2256/buffer-on --force`
  - `python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-final-smoke-20261011-2256/buffer-off --force`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `bufferedTriggerObserved` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | `notifyFTQInsert()` | Original trigger snapshots | Nonnegative and nonzero for buffer-on |
| `bufferedTriggerSelected` | measurement PDIP instance | `selectBufferedTrigger()` after `notifyFill()` | Snapshot selected for a refill-observed miss | `selected = timely + fallback = lead histogram samples` |
| `bufferedTriggerTimelySelected` | measurement PDIP instance | measured refill-latency branch | Selection whose lead covers this miss's own refill latency | `timely <= selected`; no fixed 40-cycle inference |
| `bufferedTriggerFallback` | measurement PDIP instance | fallback branch | Earliest eligible pre-miss snapshot | `fallback <= selected` |
| `bufferedTriggerLeadCycles` | measurement PDIP instance | selected snapshot | Selected miss lead histogram | numeric bins sum to `selected` |
| All buffered counters | inactive L1I PDIP instances | stats blocks | No cross-core charging | inactive instances remain zero |

### Smoke validation

- Smoke command: the two launch commands above. After archival, validate with `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root results/prefetch_reproduction/05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256 --out results/prefetch_reproduction/05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/analysis`. The recorded launch paths remain the original `06_running/` paths; rerunning requires a new timestamped directory.
- Expected completion marker: `end of short instruction test` in both arms
- Expected values, bounds, or closure relations: buffer-on has observed/selected/timely evidence and closes selected counters; buffer-off has all buffered counters zero; both arms have exit code 0, correct topology/config, and no residual process.
- Smoke result and evidence: 2/2 passed, exit code 0, each log contains one `end of short instruction test`. The configured instance is `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; buffer-on `observed=17497`, `selected=14`, `timely=14`, `fallback=0`, `noEligible=4`, `squashed=4086`, `samples=14`. Thirteen timely selections have lead below 40 cycles. Buffer-off and inactive-core buffer counters are all zero. `timely + fallback = selected = samples = numeric histogram bin sum` passes; `/proc` scan found no owned runner/gem5 process. Raw smoke started at `2026-10-11T22:58:56+08:00`. No retry or failure.
- Build/static validation: `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16` passed; after the request-owned reset correction, `scons build/X86/gem5.fast -j16` passed again. `git diff --check` and Python compilation passed. The frozen `binary/gem5.fast` and actual build executable have the SHA256 recorded above.
- Unit validation: `build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt` passed 9/9 tests: per-event latency, exact boundary, earliest fallback, eligibility, empty/post-miss history, missing/reversed refill, negative deadline, zero latency/ties, and large Tick values. Tests invoke the selector used by PDIP. Fallback is not exercised by this particular smoke workload; it is covered by the unit test.
- Analyzer compatibility: the historical 11/11 fixed-40 run passed a read-only analyzer rerun using `--trigger-latency-mode historical-fixed-40`; no historical artifacts were overwritten. Current mode checks counter/histogram closure without inferring timeliness from fixed histogram bins.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval` for a formal matrix
- Required nonempty files: each workload `stats.txt`, `gem5.log`, `config.json`, and launcher records
- Required database integrity checks: SQLite integrity only if debug DB is enabled
- Required residual-process check: no runner or gem5 child process remains
- Required completed/total count: all requested workloads and SimPoints

## Analysis and outputs

- Completion-check command: `rg -n "end of short instruction test|fatal:|panic:|Traceback" results/prefetch_reproduction/05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/buffer-*/compression/pdip/simpoint-0/gem5.log`
- Analysis/CSV command: the smoke validator command above
- Figure command: generated by the smoke validator as `analysis/selection-smoke.png` and `analysis/selection-smoke.pdf`
- Expected per-workload tables/figures: `analysis/per-workload.csv`, `analysis/validation.json`, and the two-arm counter plot
- Normalization and GeoMean rule: no performance aggregate or GeoMean from a short smoke
- Known limitations and `unknown_or_overlap` cases: the short run validates wiring and lifecycle closure; it does not establish performance, speedup, or causal usefulness.

## Final result

- Final status: complete for smoke only; no formal matrix launched
- Completed/total: 2/2 arms on one functional workload
- Failed or retried workloads: 0 failures, 0 retries; no owned residual process
- Evidence links: `buffer-on/compression/pdip/simpoint-0/{gem5.log,stats.txt,config.json,exit-status.json}`, corresponding `buffer-off/` files, `analysis/validation.json`, `analysis/per-workload.csv`, `analysis/selection-smoke.png`, `unit-tests.log`, and `build.log`
- Interpretation: measured refill-latency selection and buffer-off behavior passed integration smoke; the helper's timing and fallback boundaries passed unit tests.
- Causal/performance claims and limits: none from smoke alone
