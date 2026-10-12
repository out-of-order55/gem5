# Experiment record

## Identity and timing

- Experiment ID: `pdip-redirect-margin-final-smoke-20261012-183023`
- Status: `complete: smoke validation passed`
- Purpose: 验证实际分支重定向事件 buf，以及本次 miss→refill + 10 cycles 的训练选择。
- Hypothesis or question: 同一动态重定向只入队一次，后续 FTQ 只绑定首次 lookup；buffer-on 的 lookup/训练来源不含 last-taken。
- Start time (ISO 8601 with timezone): `2026-10-12T18:30:23.822535+08:00`
- End time (ISO 8601 with timezone): `2026-10-12T18:40:35.590891+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `07e311bfc5ae1ce3a530061b102703d86ed760c2` plus task patch and pre-existing dirty changes; see `preexisting-tracked.patch`, `task.patch`, and `pre-edit/`.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/binary/gem5.fast` (frozen copy of the built `build/X86/gem5.fast`)
- Binary SHA256: `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`
- Configuration file and relevant parameters: frozen `configuration/svr-simpoint-run-x86.py`; FDIP+PDIP unified-trigger, 512×8, tag10, train25%, BTB8192, direct target encoding, no target dictionary/source-relative/timely/FEC-BTB/ideal/victim; buffered history 6, `buffered_trigger_queue_margin=10` cycles, `ignore_returns=true`.
- Functional history survives statistics reset. New admission/first-lookup/squash counters count interval transitions; a warmup event may be selected or invalidated during ROI without a new ROI admission. Canonical miss epoch resets clear its selected state, and selection only runs at a refill callback. `observed` is now admitted redirects, not FTQ snapshots.

## Scope and launch

- Workload/SimPoint list: functional compression checkpoint, sid=0; two short tests, no formal SimPoint measurement.
- Warmup instructions: no separate warmup interval.
- Measurement instructions: `--test-insts 100000`; functional checkpoint restoration then 100K instructions on core1.
- Per-workload timeout: 120 seconds.
- Concurrency: 1 (tests run sequentially).
- Launch command:

```bash
cd /data1/GB/gem5
PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/configuration/svr-simpoint-run-x86.py python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/buffer-on
PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/configuration/svr-simpoint-run-x86.py python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/buffer-off
```

Tests are explicitly authorized by the implementation request and repository instructions. No formal/non-test experiment is launched.

## Statistics to validate

Measurement buffer fields are from `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`, the only/final short-test stats block. Core0/core2 execute service code and can count their own applied redirects, but have no FTQ lookup/selection/training. Actual topology/CPU association/config must match.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| bufferedTriggerObserved | measurement PDIP | notifyFetchRedirect | admitted dynamic branch redirects | observed>0 and observed<FTQ insertions; never emitted by FTQ insertion |
| bufferedRedirectSeen/Ignored/Rejected/Duplicate | measurement PDIP | notifyFetchRedirect | mutually exclusive event admission dispositions | seen=observed+ignored+rejected+duplicate |
| bufferedTriggerLookups | measurement PDIP | first FTQ lookup binding | events with first lookup time | 0<lookups<=observed in this no-reset smoke; subsequent FTQs do not increment |
| bufferedTriggerSelected/TimelySelected/Fallback | measurement PDIP | selectBufferedTrigger after fill | latest timely / earliest valid pre-miss selection | selected=timely+fallback=lead histogram samples=numeric bin sum |
| bufferedTriggerLeadCycles | measurement PDIP | selected lookupTick to missTick | lead cycles | +10 exact boundary and tick conversion checked by selector unit tests |
| bufferedTriggerNoEligibleHistory/Squashed | measurement PDIP | selector / applied older recovery | no eligible history / invalidated dynamic branches | nonnegative; retained references follow shared squash validity |
| bufferedTriggerNoSourceLookups/OriginalRedirect/NoSourceTraining | measurement PDIP | lookup / FEC train gate | skipped lookup / original redirect fallback / skipped train gate | no last-taken fallback; lastTakenTriggers=0 in buffer-on |
| All buffer-specific counters | each PDIP object | stats | disabled behavior | zero in buffer-off; non-FTQ service CPUs may emit redirect observations, but lookup/selection/train counters are zero |
| prefetchMetricsV2 counters/formulas | FDIP, PDIP and Multi | final stats block | unchanged accepted/outcome/PFQ semantics | existing V2 validator closes admission, stages, outcomes, shared demand episodes, cache requestor accounting |

### Smoke validation

- Smoke command: two launch commands above.
- Expected completion marker: exactly one `end of short instruction test` per arm; exit status 0, complete=true, no timeout/cancellation/errors.
- Expected values, bounds, or closure relations: table above; +10 is fixed PQ allowance, not measured queue/ready service.
- Smoke result and evidence: **2/2 passed**. Both arms exit 0 and emit exactly one short-test completion marker. Actual config/topology, redirect admission, selection/histogram and Metrics V2 closure passed. The final history prunes invalidated entries before admission. Earlier development smokes were rejected and are excluded; see `rejected-development-smokes.json`.
- Build: `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16` passed, `build.log`.
- Unit tests: `build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt` passed 20/20, `unit-tests.log`. Tests exercise production selector/history helpers: per-miss service, boundaries, fallback, missing/reversed/overflow times, 10-cycle tick conversion, repeated dynamic admission, same-PC new event, repeated FTQ binding, capacity, retained references and thread/squash eligibility.
- Static checks: Python compilation and `git diff --check` passed; runner dry-run includes the intended margin option.

## Formal acceptance gate

- Required completion marker for every workload: this smoke uses `end of short instruction test`; formal work would require `end of SimPoint interval`.
- Required nonempty files: gem5.log, stats.txt, config.json, command.json, exit-status.json.
- Required database integrity checks: no SQLite enabled; not applicable.
- Required residual-process check: no runner/gem5 process with this output root.
- Required completed/total count: 2/2 short-test arms.

## Analysis and outputs

- Completion-check command: `rg -n 'end of short instruction test|fatal:|panic:|Traceback' /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/buffer-*/compression/pdip/simpoint-0/gem5.log`
- Analysis/CSV command:

```bash
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023 --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/analysis --redirect-events --queue-margin 10
```

- Figure command: same validator emits PNG/PDF.
- Expected per-workload tables/figures: `analysis/per-workload.csv`, `analysis/validation.json`, `analysis/selection-smoke.png`, `analysis/selection-smoke.pdf`.
- Normalization and GeoMean rule: none; this is implementation/closure validation, not a performance experiment.
- Known limitations and unknown_or_overlap cases: natural compression smoke need not exercise duplicate/rejected notifications or all capacity/squash cases; boundary/lifecycle helpers are tested directly. History selection searches the current six entries at refill; no per-miss candidate freezing, adaptive PQ estimate, cache-ready endpoint, confidence/key/capacity change is added. Context-key arms are not evaluated; both smoke arms use unified-trigger.

## Final result

- Final status: **complete, implementation smoke validated**.
- Completed/total: **2/2** (compression, buffer-on and buffer-off, 100K instructions each).
- Failed or retried workloads: none in this final smoke; earlier development smokes are rejected separately.
- Actual execution: buffer-on `2026-10-12T18:36:53+08:00` to `18:37:13+08:00`; buffer-off `18:37:39+08:00` to `18:37:59+08:00`.
- Evidence: `analysis/validation.json`, `analysis/per-workload.csv`, `analysis/selection-smoke.png/.pdf`, `analysis/residual-processes.json`, both `exit-status.json` and final/only stats blocks; build and unit logs above.
- Residual-process check: passed; no runner/gem5 child uses this smoke root.
- Archive: completed artifacts moved from `06_running/` to `05_smoke_setup/` after process and analysis gates. Raw runner commands retain the original execution paths; commands in this document point to the archived artifacts for reproduction. Use a new timestamped output directory for a new run.

| workload | arm | admitted redirects | first lookup | selected | timely | fallback | lastTaken training | issued resteer targets |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| compression | buffer-on | 1641 | 1637 | 149 | 147 | 2 | 0 | 0 |
| compression | buffer-off | 0 | 0 | 0 | 0 | 0 | 0 | 1 |

- Admission closure: `1674 = 1641 admitted + 33 ignored + 0 rejected + 0 duplicate`.
- Selection closure: `149 = 147 timely + 2 fallback = histogram samples = sum(bins)`.
- No eligible history: 1; invalidated dynamic branch events: 123; FTQ insertions: 117401. Observed redirects are distinct events, not every FTQ snapshot.
- Buffer-off emits zero for all buffer-specific counters. Service CPUs have no buffered lookup/selection/training; their own redirect observations are checked separately.
- Interpretation: this validates dynamic redirect admission/lookup binding, trigger selection, the configured fixed +10-cycle allowance and statistics integration.
- Causal/performance claims and limits: none. The short buffer-on smoke produced zero issued PDIP resteer targets; it validates selection and instrumentation but does not establish request issuance/usefulness or performance. The +10 allowance is fixed, not a measurement of queue congestion or full service of an in-flight prefetch. Unit tests cover the exact +10 boundary, overflow, dynamic deduplication, capacity and squash retention. Formal workload measurements are a separate step.
