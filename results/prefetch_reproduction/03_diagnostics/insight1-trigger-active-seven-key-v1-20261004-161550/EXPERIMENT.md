# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: `insight1-trigger-active-seven-key-v1-20261004-161550`
- Status: `rejected`
- Purpose: active validation of the seven replay key field sets with a separate legacy PDIP control; identical table capacity/training probability across eight arms.
- Hypothesis or question: successor/type/cause/context fields may improve online IPC; bounded history may increase table pressure or traffic without payoff. Offline tuple accuracy is not online performance evidence.
- Start time (ISO 8601 with timezone): `2026-10-04T16:26:59.453676+08:00` (preflight; phase timestamps in status.json)
- Formal start time (ISO 8601 with timezone): `2026-10-04T16:57:54.838708+08:00`; orchestrator PID `2577808`.
- End time (ISO 8601 with timezone): `2026-10-05T05:10:25.589512+08:00`.
- Replacement experiment, if rejected: this replaces rejected `insight1-trigger-active-seven-key-v1-20261004-154246`.

## Rejection after address-path audit

- Rejected at: 2026-10-05T12:58:06.075799+08:00.
- Reason: direct PDIP trains VA (`miss.pc`) instead of the documented physical target, and builds a virtual Request without translation/PAddr before constructing Packet. The fast binary disables assertions and uses the Packet default address 0. All 88 arms/workloads have source_relative_target_encoding=false and are affected.
- Previous completion gates checked run completion and table arithmetic, but did not validate target address construction. Their earlier performance acceptance is withdrawn. IPC/GeoMean/online-benefit figures from this matrix are invalid for intended PDIP semantics.
- Repair validation: [pdip-physical-request-t0-fix-v1-20261005-124825](../pdip-physical-request-t0-fix-v1-20261005-124825/EXPERIMENT.md); this is short repair validation, not a replacement formal performance matrix.
- Formal replacement: pending explicit workload/configuration launch scope. Artifact cleanup is deferred until that replacement is recorded; current output is rejected and excluded from valid aggregates.

## Source and binary

- Repository branch: `pdip`
- Source commit: `878a988d37799f90a6a14b7661e820f723c2479a` plus captured dirty source; `source-tree.tar.gz`, `source-files.json`, `source-worktree.patch` and `source-status.txt` retain source provenance. Oracle implementation is present in the binary but is disabled in all arms and checked in config.json.
- Verified implementation commit: `93f7d96f3004600324fce51c38d0e228225f80c8`; build-source provenance remains the captured base commit plus dirty archive. Subsequent CSV changes only normalize line endings.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/binary/gem5.fast` (immutable copy of the completed `build/X86/gem5.fast`; independent from future workspace builds).
- Binary SHA256: `1e9b4087c3e19c8e11482fb19b456040efbfc47263b363e9deec621e31172195` (verified copied binary matches the completed build).
- Configuration file and relevant parameters: `results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/configuration/svr-simpoint-run-x86.py`, copied with configuration/util. FDIP+PDIP; 512 sets x 8 ways; 10-bit tag; 2 base targets; 25% training; BTB 8192; direct target encoding; no timely trigger, oracle, FEC-BTB or per-event SQLite. Baseline uses legacy lookup/training; T0 is unified trigger.

## Scope and launch

- Workload/SimPoint list: pinned `quick-points.csv` (copied values, normalized LF line endings): verilator/0; kafka.final/2; benchbase-tpcc2.no_security_features/2; tomcat.dacapo-new/1; benchbase-ycsb/3; benchbase-twitter/3; benchbase-voter/3; benchbase-smallbank/1; benchbase-tatp/0; benchbase-sibench/0; benchbase-noop/0. All 11 workloads for all 8 configurations.
- Warmup instructions: `10,000,000` per formal run; smoke uses short-test mode without formal warmup.
- Measurement instructions: `100,000,000` per formal run; `500,000` per smoke run.
- Per-workload timeout: `24000` seconds.
- Concurrency: B0 baseline/T0; B1 T0C/T1a; B2 T1b/T1; B3 T2/T3. At most two configuration runners, each `--jobs 16` (11 actual formal gem5 jobs per runner, one actual smoke job).
- Launch command: `nohup setsid python3 util/prefetch_reproduction/run_active_seven_key.py --out results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550 --binary results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550/binary/gem5.fast --jobs 16 --timeout 24000 --warmup-insts 10000000 --measurement-insts 100000000 --phase formal > results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550/formal-launch.log 2>&1 &` then save `$!` to `results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550/formal-orchestrator.pid`. Every arm writes independent launch.log, runner.pid, status.json and command.sh; every workload has gem5 command.sh.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `pdip_key_mode`, CPU/config flags | measurement core1 PDIP | `config.json` object `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | arm identity and active FDIP+PDIP | exact mode, 512x8, 25%, enabled active, no DB/oracle/timely/relative encoding |
| `tableLookups`, `predictorHits`, `predictorMisses` | same | final complete measurement stats block | lookup outcomes | nonzero lookup; hits+misses=lookups; missing stats fail |
| `pdipWindowHits`, `pdipWindowsClosed`, `pdipWindowsUnclosed` | same | final stats block | windows associated with table hits | windowHits=hits; closed+unclosed=windowHits; all non-negative |
| `trainingEvents`, `tableInsertions`, `tableReplacements` | same | final stats block | training/table pressure | replacements<=insertions<=training; training nonzero |
| `candidates`, `issued` | same | final stats block | candidate/accepted request volume | issued<=candidates |
| `admissionTimelyUsefulPrefetches`, `admissionLatePrefetches`, `admissionUnusedPrefetches` | same | final stats block | existing outcome counters | emitted finite nonnegative; zero useful/late remains observation limit |
| `admissionLiveDuplicateTargetReferences`, `admissionUniqueLiveTargets`, `admissionLiveTargetsWithMultipleTriggers`, `admissionMaxTriggersPerLiveTarget` | same | preDumpStats/final stats block | final live target references/fanout | multi-trigger targets<=unique live targets; report per workload |
| `finalizedFECs`, `fecDecodeStallCycles` | same | final stats block | correct-path FECs/stall | finite nonnegative; raw counts summed; context not causality |
| `ipc`, `numCycles`, `commitStats0.numInsts` | `board.processor.cores1.core` | final complete stats block | IPC/cycles/instruction scope | positive IPC; measurement count in [100M,100M+64]; exactly two complete formal stats blocks |
| key fields (no new statistics) | FTQ insertion snapshot | `predictorKey`, `lookupKey`, `trainingKey` | T0/T0C/T1a/T1b/T1/T2/T3 | compiled production-method test perturbs each included/excluded field; active lookup=training even with different legacy arguments; target/resolved/retirement/path-hash excluded |

### Smoke validation

- Smoke command: `nohup setsid python3 util/prefetch_reproduction/run_active_seven_key.py --out results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550 --binary results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550/binary/gem5.fast --jobs 16 --timeout 24000 --warmup-insts 10000000 --measurement-insts 100000000 --phase smoke > results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550/smoke-launch.log 2>&1 &` then save `$!` to `results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550/smoke-orchestrator.pid`; all eight arms run benchbase-noop sid=0, 500K, no DB. Checker after archive: `python3 util/prefetch_reproduction/plots/03_diagnostics/validate_active_key_smoke.py --root results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/smoke`.
- Expected completion marker: `end of short instruction test`.
- Expected values, bounds, or closure relations: all rows above; exactly one complete smoke stats block; core1 instructions in [500000,500064]; JSON mode and target instance correct; no fatal/panic/assert/timeout. Compiled production key test verifies exact field membership and lookup/training equivalence.
- Smoke result and evidence: **8/8 passed**, completed `2026-10-04T16:44:42.896327+08:00`; `smoke/smoke-validation.csv` and `smoke-complete.json`; no residual smoke processes. All modes have correct core1 instance/configuration, exactly one complete stats block, 500K (+<=64) committed instructions, nonzero lookup/training, and all listed closures; no fatal/panic/assert/timeout. Static field-membership checks prove T0C/T1a/T1b participate in both lookup and training. Seven static/compiled-method tests passed. Completed shared-tree build logged `scons: done building targets`; source manifest remained unchanged and dry-run dependency checking found no source compilation pending. Actual build logs select `python3-config`, Python 3.8.10. Earlier concurrent builds failed and are retained separately, not counted as passes. Direct source-directory copies failed on protected log-related paths; the complete source archive is authoritative. No replacement gem5 run was launched before binary pinning.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval` on all 88 requested quick points; status.json return_code=0 and 11/11 for each arm.
- Required nonempty files: 88 stats.txt, gem5.log, command.sh, config.json; all requested counters must be present in measurement block.
- Required database integrity checks: formal per-event DB disabled; every DB encountered is checked with PRAGMA integrity_check=ok before acceptance. Lifecycle evidence remains prior diagnostic evidence, not matched formal rows.
- Required residual-process check: inspect /proc for this experiment ID and runner/gem5 command; no matching children or orchestrator after it exits. Unrelated experiments are preserved.
- Required completed/total count: `88/88` formal plus `8/8` smoke; no partial aggregates. A failed arm stops later batches and records errors; this is not a completed matrix.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --root results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/formal --out results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis --quick-points results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/quick-points.csv --allow-missing-db`; this validates every run before writing output. Also inspect `results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/formal-complete.json` and per-arm status.json, plus `ps -eo pid,args | rg insight1-trigger-active-seven-key-v1-20261004-161550`.
- Analysis/CSV and figure command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --root results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/formal --out results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis --quick-points results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/quick-points.csv --warmup-insts 10000000 --measurement-insts 100000000 --allow-missing-db`. Finalization already archived the experiment; the historical finalizer invocation was `python3 util/prefetch_reproduction/plots/03_diagnostics/finalize_active_seven_key.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/insight1-trigger-active-seven-key-v1-20261004-161550`.
- Figure command: emitted by the same analyzer command; fixture checks validate PNG/PDF generation without publishing synthetic results.
- Expected per-workload tables/figures: active-seven-key-per-workload/comparison/table-pressure/outcomes CSV; increments, counter-totals, and lifecycle-availability CSV; IPC, FEC stall, hit/issued/table-pressure, trigger-key incremental IPC PNG/PDF. Includes T1-vs-T1a and T1-vs-T1b comparisons.
- Normalization and GeoMean rule: per-workload A0 baseline ratios (ipc_ratio_vs_A0); IPC ratio GeoMean only across all 11 workloads; raw counters/cycles summed. Live gauges reported per workload, with sums across independent runs; max fanout not summed/geomeaned.
- Known limitations and `unknown_or_overlap` cases: single quick point per workload, no statistical repetitions; offline field tuples use exact identity while online finite tags may alias; useful/late zeros do not mean zero prefetch benefit; FEC/trigger labels are observations, not root causes. Prior lifecycle DBs are not per-event evidence for this formal matrix.

## Final result

- Final status: `rejected`
- End time: `2026-10-05T05:10:25.589512+08:00`
- Completed/total: `88/88` formal and `8/8` smoke runs.
- Failed or retried workloads: none.
- Residual-process check: no matching orchestrator, runner, or gem5 process after orchestration exited.
- SQLite integrity: formal SQLite disabled; validation checks any unexpected DB before accepting output.
- Evidence: per-arm status.json, per-run command.sh/config.json/gem5.log/stats.txt; analysis CSV and PNG/PDF.
- Archived location: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550`. Commands and launch metadata above retain the original running location.
- Normalization: all workload IPC ratios vs A0 baseline; GeoMean only over normalized IPC ratios. Raw counters are summed in counter-totals.csv.
- Limits: zero useful/late counters are an observation limit, not proof of zero benefit; context labels and replay accuracy do not establish causal attribution.

## Build and static verification commands

- Build: successful same-tree command `scons build/X86/gem5.fast -j8 PYTHON_CONFIG=/usr/bin/python3.12-config` (actual log selects Python 3.8.10); `build-success.log`. Dependency check: `scons -n build/X86/gem5.fast -j16 PYTHON_CONFIG=/usr/bin/python3-config`, no pending source compile; `build-dependency-check.log`. Pinned binary copied at 2026-10-04T16:40:49.436860+08:00. Failed overlapping attempts are retained as `*-failed.log`.
- Tests: `python3 -m unittest discover -s util/prefetch_reproduction/plots/03_diagnostics -p "test_*key*.py"` (compiled actual C++ field/lookup/training checks plus measurement/missing-stat/full-matrix acceptance; 7 tests passed).
- Finalization verification: fixture-only full 88-row analyzer/finalizer rerun passed after making archive-category creation explicit. All eight PNG/PDF files, completion timestamp, preserved build commands/unrelated report section, and relocated CSV paths were checked; no synthetic data was written into this experiment. Metric definitions and formal inputs are unchanged.
- Static: `python3 -m py_compile util/prefetch_reproduction/run_active_seven_key.py util/prefetch_reproduction/plots/03_diagnostics/active_seven_key_common.py util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py util/prefetch_reproduction/plots/03_diagnostics/finalize_active_seven_key.py`; `git diff --check`.

## Independent final review

- Reviewed at: `2026-10-05T10:24:53.407933+08:00` (Asia/Shanghai).
- Strict simulator/configuration/stats validation rerun: 88/88 formal and 8/8 smoke; no matching runner/gem5 processes; no failures or retries. `progress.json` now records the final matrix rather than the historical Batch 0 snapshot.
- Derived-artifact validation: 88 per-workload/table-pressure/outcome/lifecycle rows; 96 comparison/increment rows; 8 counter-total rows; 4 decoded PNGs and 4 valid PDF signatures; all pinned reproduction hashes match. Raw counter totals and IPC incremental GeoMeans were independently recomputed from the per-workload CSV.
- Current smoke evidence and analysis CSV paths point to this archive. Original command.sh, launch JSON/log and PID files remain historical execution evidence; the binary was moved after all processes exited.
- Offline scope comparison: the prior passive replay uses sid=0 for all workloads. Seven active quick points differ (Kafka/TPCC=2, Tomcat/smallbank=1, YCSB/twitter/voter=3); four match. Exact-tuple held-out replay and active finite-tag IPC are different metrics; no paired event conversion or causal claim is made.
- Performance result and all-workload evidence: marked section in `results/prefetch_reproduction/EXPERIMENT_RESULTS.md`; strongest IPC GeoMean is T1=1.013226x baseline, T2=1.012142x, T3=1.001627x. Existing zero useful/late counters limit usefulness attribution.
- Review evidence: `review-validation.json`. Source/build/static acceptance, 8/8 smoke acceptance and 88/88 formal performance acceptance are recorded separately above.
- Version-control scope: completion/validation/provenance manifests, historical commands/logs/PIDs, derived CSV/figures, and this experiment's marked unified report section. Pinned binary, raw simulator outputs, frozen configuration and full source archive/patch remain locally preserved byte-for-byte; they are not changed to satisfy whitespace checks. Rejected predecessor reason/replacement and initial smoke evidence remain in the unified report.

## Supplemental workload and GeoMean figure

- User-requested presentation of the accepted complete matrix: `analysis/active-seven-key-ipc-workload-geomean.png` and `.pdf`; all eight configurations and eleven workloads plus the GeoMean column, with every percentage annotated. This changes only presentation, retaining the accepted workload scope and normalization.
- Reproduction command: `python3 util/prefetch_reproduction/plots/03_diagnostics/plot_active_seven_key_workload_geomean.py --comparison results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-comparison.csv --out results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-ipc-workload-geomean`.
- Validation: all 96 comparison rows and their unique key/workload identities required; all 88 workload ratios checked against measured baseline IPC; all eight GeoMeans recomputed from unrounded ratios and checked; py_compile, PNG decoding, PDF signature and visual review passed. No new simulation or measurement definition.

## IPC speedup bar figure without baseline series

- User-requested bar presentation: `analysis/active-seven-key-ipc-speedup.png` and `.pdf`; seven active-key panels, each with all eleven workloads and GeoMean, zero-percent reference and numerical labels. Baseline is used only in the denominator. Speedup is `100 * (IPC_key / IPC_baseline - 1)`; GeoMean is computed from unrounded IPC ratios before subtracting one.
- Reproduction command: `python3 util/prefetch_reproduction/plots/03_diagnostics/plot_active_seven_key_workload_geomean.py --comparison results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-comparison.csv --out results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-ipc-speedup --style speedup-bars`.
- Definitions: T0=trigger; T0C=T0+cause; T1a=T0+cfi_type; T1b=T0+predicted successor; T1=T0+cfi_type+predicted successor; T2=T1+previous CFI 1; T3=T2+previous CFI 2. Actual cfi_type encoding is 0=no exit branch, 1=predicted taken, 2=predicted not taken. Successor is the predicted target block or not-taken fall-through block; previous CFI fields retain preceding CFI block addresses. All active lookup/training fields come from the FTQ insertion snapshot.
- Validation: complete 96-row input accepted; 88 workload IPC ratios and eight GeoMeans checked; seven plotted series, 12 bars/labels per series (84 total), every bar height matches its speedup, zero tick present and baseline series absent. PNG decoding, PDF signature and py_compile passed. Presentation only: no changes to accepted measurement, normalization, statistics or scope.

## Compact grouped IPC speedup presentation

- User-requested return to the original grouped bar layout: `analysis/active-seven-key-ipc-speedup-grouped.png` and `.pdf`. One axis shows all eleven workloads and GeoMean; seven active keys, no baseline series; short key definitions in the legend and numerical annotations only on the seven GeoMean bars. The percentage metric and accepted input matrix are unchanged.
- Reproduction command: `python3 util/prefetch_reproduction/plots/03_diagnostics/plot_active_seven_key_workload_geomean.py --comparison results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-comparison.csv --out results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-ipc-speedup-grouped --style grouped-speedup`.
- Validation: all 88 workload ratios and eight GeoMeans checked by the plotting command; one axis, seven series, 84 bar heights match input speedups, zero tick and GeoMean column present, seven GeoMean labels, no baseline series. PNG decoding, PDF signature, visual review and py_compile passed. No new simulation or analysis definition.

## Selected context-key presentation

- User-requested removal of the T0 series from the current compact figure: `analysis/active-context-key-ipc-speedup-grouped.png` and `.pdf`. It shows T0C, T1a, T1b, T1, T2 and T3, all eleven workloads and GeoMean, with the existing short definitions, colors and baseline-relative speedup. T0 and baseline have no plotted series. The complete measured matrix and all raw results remain preserved; this is a display selection only.
- Reproduction command: `python3 util/prefetch_reproduction/plots/03_diagnostics/plot_active_seven_key_workload_geomean.py --comparison results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-comparison.csv --out results/prefetch_reproduction/03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-context-key-ipc-speedup-grouped --style grouped-speedup --exclude-t0`.
- Validation: complete input ratios/GeoMeans verified by the command; exactly six expected series, 72 bar heights equal the original baseline-relative speedups, six GeoMean annotations, all twelve x-axis categories and zero tick retained. PNG decoding, PDF signature, visual review and py_compile passed. No new simulation, normalization or metric definition.
