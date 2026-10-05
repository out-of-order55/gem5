# Experiment record

## Identity and timing

- Experiment ID: `pdip-physical-request-t0-fix-v1-20261005-124825`
- Status: `complete`
- Purpose: 修复 PDIP direct 请求缺少 PAddr 和 direct 训练错误使用 VA；默认采用 T0 的 FTQ 插入 trigger，同一快照用于 lookup/training。
- Hypothesis or question: 正确的物理目标应生成对应物理 Packet；useful/late 可被在线观察。短验证不评价 IPC 收益。
- Start time (ISO 8601 with timezone): `2026-10-05T12:56:32.402228+08:00`
- End time (ISO 8601 with timezone): `2026-10-05T13:04:10.312266+08:00`.
- Replacement experiment, if rejected: 撤回旧 `insight1-trigger-active-seven-key-v1-20261004-161550` 的 active 性能结论；本目录仅替代代码验证，完整性能矩阵尚未重跑。

## Source and binary

- Repository branch: `pdip`
- Source commit: `04dfc8223f8e113ebc05f8405e2d941373ea9732` plus recorded dirty source; unrelated edits preserved.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-physical-request-t0-fix-v1-20261005-124825/binary/gem5.fast`
- Binary SHA256: `399f26fc3cdd4579f6fc2d5e0af30b9f9237b28c0a965b85e3e30700ca7818be`
- Configuration file and relevant parameters: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-physical-request-t0-fix-v1-20261005-124825/configuration/svr-simpoint-run-x86.py` with frozen util; FDIP+PDIP, 512x8, 10-bit tag, training 25%, BTB8192. All three runs use default `unified-trigger`, monitor/oracle/FEC-BTB/timely_trigger disabled. Relative arm uses the existing source-relative-targets profile.
- Source provenance: source-worktree.patch, source-files.json, source-base.txt, source-status.txt; source snapshots include unrelated existing dirty code required by the build.
- Build command: `scons build/X86/gem5.fast -j8 > /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-physical-request-t0-fix-v1-20261005-124825/build.log 2>&1`; exit 0.
- Unit command: `python3 -m unittest discover -s util/prefetch_reproduction/plots/03_diagnostics -p 'test_pdip*py' > /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-physical-request-t0-fix-v1-20261005-124825/unit-tests.log 2>&1`; six tests passed. Address harness uses actual Request/Packet constructors and production PDIP methods with NDEBUG; tests distinct VA/PA, two contexts, zero valid PA, mask successor, and rejection before translation.

## Scope and launch

- Workload/SimPoint list: direct T0 benchbase-noop/0 and benchbase-sibench/0; relative T0 benchbase-noop/0.
- Warmup instructions: 0; short instruction test mode, no formal warmup/reset.
- Measurement instructions: 500000 per run, diagnostic short scope.
- Per-workload timeout: 1200 seconds.
- Concurrency: at most two configuration runners; each jobs=16, two direct workload jobs and one relative workload job.
- Launch command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-physical-request-t0-fix-v1-20261005-124825/launch-smoke.py > /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-physical-request-t0-fix-v1-20261005-124825/smoke-launch.log 2>&1` launched in a detached process; root smoke-orchestrator.pid and per-arm runner.pid/status.json/launch.log retained. The copyable driver contains exact arguments and binary/config environment.
- Authorization: user requested 开始修复 and consistent T0 trigger; bounded smoke belongs to repair acceptance. No new formal matrix is launched by this driver.

## Statistics to validate

All counters come from the only final short-test stats block. PDIP instance is `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; CPU is `board.processor.cores1.core`.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pdip_key_mode | core1 PDIP config.json | emitted config | default T0 identity | unified-trigger, active enabled, timely false |
| tableLookups/predictorHits/predictorMisses | core1 PDIP | stats.txt | table queries | hits+misses=lookups; lookup/training nonzero |
| pdipWindowHits/Closed/Unclosed | core1 PDIP | stats.txt | lookup windows | hits=predictorHits; closed+unclosed=hits |
| trainingEvents/tableInsertions/tableReplacements | core1 PDIP | stats.txt | table updates | replacements<=insertions<=training |
| candidates/issued/pfIssued | core1 PDIP | stats.txt | queue issue count including later cache drops | issued<=candidates; issued=pfIssued |
| pfUseful/admissionTimelyUsefulPrefetches | core1 PDIP | base.cc probeNotify / pdip.cc notifyCacheHit | attributed demand use | both nonzero; timely<=pfUseful<=pfIssued |
| admissionLatePrefetches | core1 PDIP | notifyCacheMiss | demand miss matches in-flight PDIP | nonzero in at least one short run; late<=issued |
| admissionUnusedPrefetches/pdipPrefetchFills | core1 PDIP | notifyEvict / notifyFill | filled lines evicted without subsequent counted hit | timely+unused<=fills; fills nonzero; no disjoint useful+late+unused assumption |
| targetTranslationRequests/Success/Failures | core1 PDIP | stats.txt | VA translation path | direct requests=0; relative requests and success nonzero |
| target_addr/target_physical_line | core1 diagnostic DB | active_lifecycle_events train_accept | trained target identity | direct target_addr=physical_line for every accepted training row; rows nonzero |
| commitStats0.numInsts | core1 CPU | stats.txt | short interval size | 500000..500064 |
| Packet physical address | PDIP request creation | createPkt runtime panic plus C++ harness | no invalid PA enters cache | hasPaddr required even in gem5.fast; direct PAddr=target; relative PAddr=translated address |

### Smoke validation

- Smoke command: launch-smoke.py above; diagnostic per-event SQLite allowed only for these bounded 500K runs.
- Expected completion marker: `end of short instruction test` for all three runs.
- Expected values, bounds, or closure relations: table above; no fatal/panic/assert/timeout, nonempty command.sh/stats.txt/config.json; SQLite integrity_check=ok.
- Smoke result and evidence: 3/3 passed; analysis/validation.json and request-smoke-validation.csv. All 9 SQLite DBs pass integrity_check; PNG/PDF decoded; no matching residual processes.

## Formal acceptance gate

- Required completion marker for every workload: short scope requires end of short instruction test. A future formal matrix requires end of SimPoint interval and a fresh experiment ID; it is not part of this repair driver.
- Required nonempty files: command.sh, gem5.log, stats.txt, config.json, launch.log, PID and completion status per runner.
- Required database integrity checks: all diagnostic DBs, especially configured core1 DB, must pass integrity_check.
- Required residual-process check: no gem5/run_prefetchers/launch-smoke process using this experiment directory after exit; unrelated experiments preserved.
- Required completed/total count: 3/3 short diagnostic runs. No formal aggregate/speedup/GeoMean from this scope.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/03_diagnostics/validate_pdip_request_smoke.py --root results/prefetch_reproduction/03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825`.
- Analysis/CSV command: same validator, outputs analysis/request-smoke-validation.csv and analysis/validation.json.
- Figure command: same validator; diagnostic counters only, analysis/request-smoke-counters.png and .pdf; no GeoMean for these raw counts.
- Expected per-workload tables/figures: all three arm/workload rows with raw counters; no IPC comparison.
- Normalization and GeoMean rule: none; raw diagnostic counters per run; no aggregate performance metric.
- Known limitations and unknown_or_overlap cases: 500K test is repair evidence, not workload performance; base pfIssued counts queue issue including downstream drops; FDIP overlap remains possible; admissionLate and unused are not disjoint; generic child pfUnused broadcast is not a PDIP-only lifecycle total. Relative address regression retains translation behavior; legacy baseline only explicit.

## Final result

- Final status: complete short repair validation; not a formal performance experiment.
- Completed/total: 3/3 short runs.
- Failed or retried workloads: none.
- Evidence links: build.log, unit-tests.log, smoke runner status/logs and future analysis outputs.
- Interpretation: build, six unit tests, default key configuration, three 500K simulator runs, physical training-address audit, nonzero useful/late, counter closures, DB integrity and residual checks passed. No formal IPC claim.
- Causal/performance claims and limits: old seven-key IPC conclusion revoked due invalid requests; no new performance result.

## Accepted short-run evidence

| Arm | Workload | Issued | Filled | Generic useful | Timely useful | Late | Unused |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| t0 | benchbase-noop | 845 | 616 | 331 | 306 | 68 | 306 |
| t0 | benchbase-sibench | 4314 | 3204 | 1916 | 1850 | 411 | 1342 |
| relative-t0 | benchbase-noop | 1415 | 195 | 218 | 116 | 36 | 76 |

- Final archive: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825`. Historical command.sh/config.json and launch metadata retain original 06_running paths. New validator locates the configured DB basename in each archived run.
- Source archive: source-tree.tar.gz captures actual build inputs, including unrelated dirty source; source-worktree.patch and source-files.json record provenance. Pinned binary remains independent of future builds.
- Dependency check: `scons -n build/X86/gem5.fast -j8` shows no pending source CXX compilation; version tags/relink may be scheduled by changed git metadata.
- Explicit legacy forwarding dry-run passed: run_prefetchers.py --pdip-key-mode baseline emits the explicit baseline argument instead of silently using the new T0 default.
- Generic useful and admission timely are distinct counters and differ in these rows. This repair makes their paths observable; it does not establish a mutually exclusive FDIP/PDIP outcome partition or a new formal rate.
