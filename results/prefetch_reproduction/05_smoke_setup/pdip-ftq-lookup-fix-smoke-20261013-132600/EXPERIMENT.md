# Experiment record

## Identity and timing

- Experiment ID: `pdip-ftq-lookup-fix-smoke-20261013-132600`
- Status: `complete: build, 21/21 unit tests and 2/2 smoke validations passed`
- Purpose: 修正 PDIP FTQ 查表地址及 buffer 训练 key；buf 只控制训练候选及时性。
- Hypothesis or question: unified-trigger 查表使用当前 FTQ 插入项的 lookup；没有有效 redirect 时仍查询；buffer 保存首次关联 FTQ 的实际查询 key/time，训练复用该 key。
- Start time (ISO 8601 with timezone): `2026-10-13T13:35:29.926745+08:00`
- End time (ISO 8601 with timezone): `2026-10-13T13:48:18.980511+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `96b810374fd0cad0edc7fe5fc533f7adf10b11d4` plus preserved dirty work and this task patch; `pre-edit/`, `preexisting-tracked.patch`, `task.patch` distinguish them.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/binary/gem5.fast`; freeze from built `build/X86/gem5.fast` before smoke.
- Binary SHA256: `0bbef5aeb75e2299bc48165718390dd7cca6e549c81bff5682dbfaacec96e047` (built/frozen before launch).
- Configuration: frozen `configuration/svr-simpoint-run-x86.py`; FDIP+PDIP unified-trigger, 512x8, tag10, train25%, BTB8192, buffer6, margin10 cycles, ignore_returns=true; no source-relative/timely/FEC/victim/SQL.
- Shared unified-trigger query uses the FTQ lookup key. Buffer-off training uses the same saved FTQ key; buffer-on uses its selected event's saved table key. Old measurements are retained as historical implementation evidence and are not measurements of the corrected code.

## Scope and launch

- Workload/SimPoint list: functional compression checkpoint SID0; two tests (buffer-on/off), not formal measurement.
- Warmup: no separate warmup.
- Measurement: --test-insts 100000 per arm; core1 macro instructions.
- Timeout: 120 seconds per test.
- Concurrency: 1; sequential smoke tests. Build -j16.
- Launch command (tests only; fill binary SHA256 first):

```bash
cd /data1/GB/gem5
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/configuration/svr-simpoint-run-x86.py python3 /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/buffer-on
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/configuration/svr-simpoint-run-x86.py python3 /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/buffer-off
```

Build: `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16`.
Unit: `build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt`.
Static: Python compile and task-only diff whitespace checks.

## Statistics to validate

Instance: `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; one final short-test stats block; actual target CPU core1 must match config.

| Statistic/field | Instance / source | Meaning | Validation |
| --- | --- | --- | --- |
| ftqInsertions/tableLookups/branchBlockLookups/nipLookups | core1 PDIP / FTQInsert, issueTargets | every FTQ queries its own key | tableLookups=ftqInsertions=branchBlockLookups+nipLookups, both arms, block-key profile |
| bufferedTriggerNoSourceLookups | core1 PDIP / FTQInsert | **Changed meaning**: FTQ queries performed without current redirect; formerly skipped queries | >0 buffer-on and still all FTQs queried; zero buffer-off |
| bufferedRedirectSeen/Observed/Ignored/Rejected/Duplicate | all PDIP / applied redirect | admission dispositions unchanged | seen=observed+ignored+rejected+duplicate; ignored>0 core1 buffer-on |
| bufferedTriggerLookups | core1 PDIP / bindLookup | first real FTQ key/time binding per event | 0<bound<=observed<FTQinsertions; production-helper tests preserve first key/time and separate it from branch PC |
| tableKey/lookupTick | BufferedPdipTrigger / bindLookup | actual queried table identity and time | missing key/time cannot bind; subsequent FTQs cannot overwrite key or timestamp; selected training key=bound tableKey |
| bufferedTriggerSelected/TimelySelected/Fallback/LeadCycles | core1 PDIP / refill selector | unchanged miss-refill+10 selector | selected=timely+fallback=histogram samples=sum bins; selected>0; boundary/ticks/overflow unit checks |
| originalRedirect/NoSourceTraining/lastTakenTriggers | core1 PDIP / final FEC gate | training-only source handling | lastTakenTriggers=0 buffer-on; missing candidate only suppresses training |
| prefetchMetricsV2 | FDIP/PDIP/Multi final block | unchanged lifecycle semantics | intended instances, event/stage/outcome/shared-demand/requestor closure via V2 validator |

## Smoke validation

- Smoke commands: above.
- Expected marker: one `end of short instruction test`, exit0, complete=true; no timeout/cancellation/fatal/panic/assert/traceback.
- Expected scope and relations: one complete stats block, 100K core1 macro instructions, correct configuration, all relations above.
- Result: build passed; 21/21 production-selector/history unit tests passed; 2/2 short tests passed; actual config/core1/sole block, admission/selection/histogram and all V2 closure checks passed. Figure reviewed; no IPC claim.

## Formal acceptance gate

- Formal launch: not applicable; this request authorizes code correction and tests only.
- Test gate: both short tests complete, nonempty stats/config/log/command/exit files; configured core1 and sole stats block correct; statistics closure and production helper tests pass.
- DB integrity: not applicable, SQL disabled.
- Residual processes: no runner/gem5 child with this test output root.
- Completed/total: required 2/2 short-test arms.

## Analysis and outputs

- Completion/CSV/figure command:

```bash
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600 --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/analysis --redirect-events --queue-margin 10 --ftq-lookup
```

- Expected files: analysis/per-workload.csv, validation.json, selection-smoke.png/pdf; build.log, unit-tests.log, task.patch, configured-source-sha256.json, binary hash, residual-processes.json.
- Normalization/GeoMean: not applicable to smoke counters; no performance result.
- Limitations: source-relative/context arms untested; selector still uses six redirect records at refill, with fixed10 margin and no per-miss candidate freezing or cache-ready/adaptive PQ redesign. Short tests do not establish IPC change or prove Kafka causality.

## Final result

- Status: complete, smoke validation passed
- Completed/total: 2/2
- Failures/retries: none
- Evidence/interpretation: analysis/validation.json, analysis/per-workload.csv, analysis/selection-smoke.png/pdf, build.log, unit-tests.log, both exit-status.json, residual-processes.json. Binary and final source hashes verified; no task-owned runner/gem5 remains.
- Performance claims: none; fresh same-binary formal baseline/buf runs would be required separately.


| compression arm | FTQ insertions | table lookups | no-redirect queries | ignored Return redirects | admitted events | first key/time bindings | selected | timely | fallback | training updates |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| buffer-on | 117392 | 117392 | 1046 | 33 | 1641 | 1637 | 148 | 146 | 2 | 7 |
| buffer-off | 117401 | 117401 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 7 |

- Core1 buffer-on branchBlockLookups=91406, nipLookups=25986, sum117392. buffer-off=91415+25986=117401.
- Admission closure: 1674=1641 admitted+33 ignored+0 rejected+0 duplicate.
- Selection closure: 148=146 timely+2 fallback=histogram samples=sum bins; noEligibleHistory=1, noSourceTraining=0, lastTakenTriggers=0 buffer-on.
- V2 acceptance/outcome stages and configured requestor accounting pass. PDIP accepted1 buffer-on,0 buffer-off; trainingEvents7 emitted from the intended object. The request count is smoke evidence only.
- Build/static and helper validation separately verify first FTQ query identity/time binding, non-overwrite, missing key/time, and shared squash validity. The new timing rule remains miss-to-refill+10 cycles.
- Actual test execution: buffer-on2026-10-13T13:42:55+08:00 to13:43:16+08:00; buffer-off13:44:07+08:00 to13:44:26+08:00. No failures/retries/residual process.
- Old redirect-margin measurements describe the prior source-gated lookup implementation; they are excluded from corrected-code claims and baseline reuse. No formal workload or Kafka rerun was started.
- After full test acceptance and residual-process check, output archived from06_running to05_smoke_setup. Raw commands retain their original execution paths; reproduction commands use archive paths and require a fresh output directory for new tests.
