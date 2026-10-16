# Experiment record

## Identity and timing

- Experiment ID: pdip-buffered-return-11point-1m10m-20261016-164642
- Status: complete; user launched the formal matrix; all 22 runs accepted and archived.
- Purpose: Compare committed buffered triggers including Return against historical PDIP event triggers ignoring Return over the fixed 11 points.
- Hypothesis or question: Does the Return-inclusive buffered policy improve IPC versus PDIP base after 1M warmup and during a 10M ROI?
- Start time (ISO 8601 with timezone): 2026-10-16T16:53:36+08:00; prepared 2026-10-16T16:46:42.503125+08:00.
- End time (ISO 8601 with timezone): 2026-10-16T17:09:38+08:00; analysis/archival completed 2026-10-16T17:16:59.237450+08:00.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip.
- Source commit: 5e55ff866718b3a0c951d54f7bc809079b131d66 (configuration/control code). Binary was built from 7628580fade227ba8aafdd1f00bdadde6a3ce017 plus captured source-pdip.patch, then validated and committed as eefd7400a4; Return configuration committed as 5e55ff8667. No rebuild from the current dirty tree.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/binary/gem5.fast
- Binary SHA256: 01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/runtime-snapshot/gem5-configs/svr-simpoint-run-x86.py; PDIP512x8, tag10, 2 targets/entry, training25%, unified-trigger FTQ line lookup, full raw VA targets, no source-relative encoding or target encoding feedback; BTB8192; L1 TLB64, L2 TLB1536/8; PTW cache disabled; no FEC/ideal/victim BTB, no debug SQL.
- Base: event_trigger_training=true, buffered_trigger_training=false, ignore_returns=true (no --pdip-include-returns).
- Candidate: event_trigger_training=false, buffered_trigger_training=true, ignore_returns=false, buffer entries6, queue margin10.
- Baseline definition is imported from frozen pdip_baseline.py EVENT_TRIGGER_BASELINE_PROFILE; replace PTW32 with the historical matched diagnostic L2TLB1536/PTWoff override. This is not a reusable standard PTW32 baseline measurement/registry.
- Frozen provenance: provenance.json, manifest.json (all 22 exact argv, runtime/code/binary hashes, 59 shared input fingerprints), provenance-evidence/. Large external disk/pmem inputs are pinned by resolved path/size/mtime_ns rather than copied/content-hashed; metadata/kernel <=4MiB are hashed. The runner rejects any input/runtime changes before launching. This does not prove external large-file content immutability if size and mtime are deliberately preserved.
- Dirty changes: source-worktree-status.txt; unrelated work and running matrices are preserved.

## Scope and launch

- Workload/SimPoint list: exactly the 11 fixed points below, point rows copied from the user's original ablation quick-points.csv (CRLF normalized to LF); two arms per point, 22 tasks. Historical selection scores are retained as provenance only and never used for this comparison.
- Warmup instructions: 1000000 per arm/point.
- Measurement instructions: 10000000 per arm/point, after m5.stats.reset(); --test-insts is absent.
- Per-workload timeout: 3600 seconds; wrapper wall-timeout 14400 seconds.
- Concurrency: 16 maximum in both runner and outer wrapper.
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --expected-runs 22 --jobs 16 --marker 'end of SimPoint interval' --interval 15 --wall-timeout 14400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/run_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --jobs 16 --timeout 3600`
- User entry point (wrapper followed by full analysis): `bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/launch.sh`.
- Launch ownership: AGENTS.md requires the wrapper, runner and gem5 children for non-test measurements to be started by the user. Agent ran only prepare-only/static checks and revalidated existing smoke evidence.

| Workload | SimPoint | Historical point weight (not used for suite weighting) |
| --- | ---: | ---: |
| verilator | 0 | 0.215936 |
| kafka.final | 2 | 0.584 |
| benchbase-tpcc2.no_security_features | 2 | 0.00884956 |
| tomcat.dacapo-new | 1 | 0.0548387 |
| benchbase-ycsb | 3 | 0.221774 |
| benchbase-twitter | 3 | 0.054878 |
| benchbase-voter | 3 | 0.184397 |
| benchbase-smallbank | 1 | 0.2 |
| benchbase-tatp | 0 | 0.00607903 |
| benchbase-sibench | 0 | 0.303867 |
| benchbase-noop | 0 | 0.188525 |

## Statistics to validate

No new C++ counters/instrumentation. Configured measurement core is board.processor.cores1.core (O3); PDIP is board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1, FDIP is prefetchers0; both children share the l1icaches1 MultiPrefetcher metrics denominator.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| commitStats0.numInsts, numCycles | board.processor.cores1.core | warmup block and final complete stats.txt block | committed instructions and cycles; IPC=insts/cycles | exactly two complete blocks; warmup [1M,1M+100), ROI [10M,10M+100); cycles>0; unique warmup/SimPoint markers |
| prefetchMetricsV2.* | l1icaches1 MultiPrefetcher and FDIP/PDIP children | both blocks, report final ROI only | ROI cohorts; carryIn* describes pre-ROI accepted requests separately | accepted=timelyUseful+lateUseful+unused+otherClosed+unknown+pending; dequeued=accepted+duplicateDropped; late/duplicate/other categories close; firstDemandSamples=useful |
| candidates, translation*, physicalCandidates, pfq*, preQueueDropped | same MetricsV2 instances | both blocks | request stages including unresolved requests at ROI end | candidate, translation (including translationPending), prequeue and PFQ cohort closures; child sums equal wrapper except shared denominators |
| demandEpisodes, timelyEpisodes, demandMissEpisodes, demandUnknownEpisodes | same MetricsV2 instances | both blocks | first demand episodes with provenance, not all I-cache accesses | common denominator and wrapper demandEpisodes=sum child timelyEpisodes+miss+unknown; ratio formulas checked |
| pdipAcceptedRefills, pdipOutstandingInflight | configured PDIP | final ROI | accepted request refill/inflight accounting | accepted=acceptedRefills+outstandingInflight |
| retiredMisses, finalizedFECs, filteredNoDecodeStall, criticalBlocks | configured PDIP | final ROI | final committed FEC classification | retiredMisses=finalizedFECs+filteredNoDecodeStall; criticalBlocks<=finalizedFECs |
| ftqInsertions, predictorHits, predictorMisses | configured PDIP | final ROI | current FTQ lookup activity | hits+misses=insertions |
| bufferedTriggerSelected, timely/fallback, bufferedTriggerLeadCycles | configured PDIP | final ROI | refill assignment to one buffered event and commit-to-miss age | selected=timely+fallback=histogram samples; base selected=0; report median/mean/>1000 count |
| bufferedRedirectSeen, Observed, Ignored, Rejected, Duplicate, source lookup classification | configured PDIP | final ROI | speculative candidate diagnostics, not committed admissions/training totals | redirect/source categories close; ignored=0 for Return-inclusive candidate (and inactive base buffer) |
| fecEventsByTriggerBranchType::Return | configured PDIP | final ROI | FTQ context tag, not selected buffered trigger type | report raw count without demanding nonzero on every point or treating it as coverage/causality |

### Smoke validation

- Smoke command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --smoke-evidence` (read-only replay of completed smoke artifacts; no simulation launch).
- Expected completion marker: end of short instruction test in each historical smoke run; end of SimPoint interval for this formal matrix.
- Expected values, bounds, or closure relations: actual base ignore_returns=true and candidate false, same binary SHA; config matches all structural parameters; MetricsV2, request stages, FEC, FTQ, selection and diagnostic closures above pass. ROI cohorts include pending/carry-in; never assume translationPending/otherClosed are zero.
- Smoke result and evidence: PASS, analysis/smoke-validation.json; historical base-ignore Twitter/SP3 from canonical-fec-v2-1541 smoke, candidate-include from return-inclusive-162852 smoke; both 10M short tests with same frozen binary. Original build exit0 in provenance-evidence/binary-build-build.log. No new statistics or C++ build this round; this replay is not a new 1M+10M performance result.
- Static/preparation validation: prepare-only passed, 22 argv/59 input files verified; script compile and preflight validation recorded in preflight-check.json.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval, and exactly one warmup-to-measurement marker.
- Required nonempty files: config.json, command.json, gem5.log, stats.txt (two complete blocks), process.json, exit-status.json, time.txt; runner-results.json and wrapper run-status.json.
- Required database integrity checks: no SQL requested; analyzer rejects unexpected .db/.sqlite/.sqlite3 artifacts rather than ignoring them. If enabling SQL later, create a new experiment with integrity checks.
- Required residual-process check: analyzer scans /proc for matching runner/wrapper/gem5 after wrapper completion; must be empty. Other experiment processes are not touched.
- Required completed/total count: 22/22, runner and wrapper exit0, all exit statuses complete and no timeout/cancel; wrapper state complete; exact frozen command/config/input/binary checks pass. Retrying/modifying inputs requires a new experiment directory; no overwrites.
- Completion time/failures/retries: 2026-10-16T17:09:38+08:00, 22/22, failures0, retries0; wrapper and runner/gem5 exit0; no matching residual process, no SQLite. User launched measurements; agent only ran analysis.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --follow`
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642`
- Figure command: same analyzer invocation writes both PNG and PDF after 22/22 acceptance.
- Expected per-workload tables/figures: analysis/per-arm.csv (22 rows, all raw counters/carry-ins/unknown/pending and lead age); analysis/per-point.csv (11 baseline and candidate IPC/cycles pairs); analysis/summary.json; analysis/performance.png and .pdf (all points plus GeoMean); analysis/validation.json.
- Normalization and GeoMean rule: per-point candidate IPC / newly measured PDIP base IPC; show IPC/cycle percent differences. GeoMean of eleven IPC ratios with equal workload weight, labelled 11 fixed points; sum raw counters, never GeoMean raw counts. Do not weight workloads by a single selected SimPoint's historical weight or claim a complete SimPoint-weighted suite.
- Known limitations and unknown_or_overlap cases: Return policy and buffered strategy both differ, so this comparison measures their combined effect; it cannot isolate buffered-only improvement. Lead age is commit-to-miss assignment, not cache fill-to-use residence; pending/unknown/carry-in are explicitly reported. Observed redirect candidates are speculative, selection samples are refill assignments, trainingEvents are committed predictor updates. Single selected point per workload and 10M ROI do not establish full-suite speedup or causality. This is a separate diagnostic matrix, not the governed online 77-run normalization baseline.

## Final result

- Final status: complete, archived at /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642; original runtime/command/provenance files retain the 06_running path.
- Completed/total: 22/22; all unique SimPoint markers, correct two-block ROI, matching configuration/argv/hashes, lifecycle/counter gates pass.
- Failed or retried workloads: 0 failures, 0 retries, no timeout/cancel; no matching residual process or database.
- Evidence links: analysis/validation.json; analysis/details-validation.json; analysis/per-point.csv; analysis/per-arm.csv; analysis/diagnostic-per-point.csv; analysis/diagnostic-per-arm.csv; analysis/performance.png/.pdf; analysis/diagnostics.png/.pdf; archive-record.json.
- Current completion/CSV/performance figure replay: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642`.
- Diagnostic CSV/figure replay: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642`.
- Historical Scope and launch commands above record original argv only; new simulation launches require a new experiment ID. Use these archived-root commands for read-only analysis. All original binary/runtime/manifest hashes verified after moving.
- New analysis fields (no instrumentation change): core.fetchStats0.icacheStallCycles (cross-checked equal fetch.status::icacheWaitResponse), fetch.status::itlbWait, decode.status::Idle; l1icaches1.demandMisses::total and demandAccesses::total; core.mmu.itb.walks/exMisses; FDIP/PDIP/wrapper prefetchMetricsV2 timelyEpisodes/demandEpisodes. All read from the last of exactly two stats blocks. Aggregate ratios use summed numerators/denominators, raw counters use sums. These cycle counts describe concurrent/overlapping pipeline observations and cannot be added into a cycle attribution budget.
- Analysis implementation: util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_return_details.py; SHA recorded in details-validation.json; static parse, 22 rows/11 pairs, IPC consistency, accepted outcomes and raw-sum cross-checks passed.

| Workload/SP | PDIP base IPC | Buffered IPC | IPC变化 | cycles变化 |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 0.996038 | 0.997979 | +0.195% | -0.194% |
| kafka.final/2 | 0.548339 | 0.548884 | +0.099% | -0.099% |
| tpcc2/2 | 0.592076 | 0.596682 | +0.778% | -0.772% |
| tomcat.dacapo-new/1 | 0.619278 | 0.618480 | -0.129% | +0.129% |
| ycsb/3 | 0.854132 | 0.861148 | +0.821% | -0.815% |
| twitter/3 | 0.852541 | 0.859256 | +0.788% | -0.781% |
| voter/3 | 0.850846 | 0.851748 | +0.106% | -0.106% |
| smallbank/1 | 0.496823 | 0.515982 | +3.856% | -3.713% |
| tatp/0 | 0.553888 | 0.561271 | +1.333% | -1.315% |
| sibench/0 | 0.573208 | 0.581924 | +1.521% | -1.498% |
| noop/0 | 0.521759 | 0.554278 | +6.232% | -5.867% |
| GeoMean（11固定点等权） | — | — | +1.402% | — |

| Workload/SP | accepted变化 | timely useful变化 | late useful变化 | unused变化 | accuracy base→buf | I-cache等待变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | +2.23% | +9.50% | -70.71% | -21.16% | 83.67%→87.41% | -0.62% |
| kafka.final/2 | +40.75% | +22.41% | -64.60% | +91.65% | 69.41%→58.41% | +0.71% |
| tpcc2/2 | +24.13% | -3.74% | -75.75% | +50.80% | 43.81%→31.75% | +0.10% |
| tomcat.dacapo-new/1 | +33.45% | +10.49% | -93.62% | +103.93% | 70.96%→55.62% | +0.56% |
| ycsb/3 | +21.33% | +24.56% | -80.66% | +53.44% | 89.58%→86.82% | -1.92% |
| twitter/3 | +22.63% | +17.31% | -34.99% | +125.10% | 92.68%→86.56% | -1.72% |
| voter/3 | +19.55% | +19.89% | -71.42% | +55.79% | 89.49%→86.31% | -1.01% |
| smallbank/1 | +18.79% | +16.42% | -71.71% | +50.70% | 72.10%→64.61% | -5.46% |
| tatp/0 | +15.69% | +10.09% | -80.04% | +65.86% | 77.37%→67.56% | -2.84% |
| sibench/0 | +15.55% | +12.20% | -79.49% | +63.61% | 80.02%→71.71% | -2.65% |
| noop/0 | +21.80% | +21.50% | -68.36% | +51.02% | 67.02%→59.11% | -7.25% |

| 11点原始计数求和或计数比率 | PDIP base | Buffered | 变化 |
| --- | ---: | ---: | ---: |
| accepted | 2,245,458 | 2,668,736 | +18.85% |
| timelyUseful | 1,542,204 | 1,772,411 | +14.93% |
| lateUseful | 165,041 | 43,098 | -73.89% |
| unused | 537,944 | 852,853 | +58.54% |
| trainingEvents | 47,141 | 37,239 | -21.01% |
| criticalBlocks | 191,719 | 151,578 | -20.94% |
| targetTranslationRequests | 52,051,995 | 60,295,288 | +15.84% |
| l1iDemandMisses | 1,660,158 | 1,542,690 | -7.08% |
| fetchIcacheWaitCycles | 58,378,243 | 56,865,644 | -2.59% |
| fetchItlbWaitCycles | 2,630,053 | 2,495,886 | -5.10% |
| decodeIdleCycles | 65,655,090 | 63,978,425 | -2.55% |
| pdipAccuracyPct | 76.0310% | 68.0288% | -8.0022 pp |
| pdipUnusedPct | 23.9570% | 31.9572% | +8.0002 pp |
| combinedTimelyCoveragePct | 73.8092% | 76.0627% | +2.2535 pp |

| Workload/SP | commit→miss median cycles | mean cycles | >1000 samples / total | >1000比例 |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 129 | 528.48 | 10543/61224 | 17.220% |
| kafka.final/2 | 43 | 157.57 | 1087/42090 | 2.583% |
| tpcc2/2 | 67 | 180.98 | 2204/92835 | 2.374% |
| tomcat.dacapo-new/1 | 42 | 162.31 | 1141/48503 | 2.352% |
| ycsb/3 | 35 | 47.12 | 13/98578 | 0.013% |
| twitter/3 | 35 | 45.67 | 50/91638 | 0.055% |
| voter/3 | 37 | 52.16 | 48/86649 | 0.055% |
| smallbank/1 | 42 | 60.24 | 25/293992 | 0.009% |
| tatp/0 | 41 | 61.13 | 378/251394 | 0.150% |
| sibench/0 | 40 | 52.70 | 86/246756 | 0.035% |
| noop/0 | 49 | 89.03 | 227/213026 | 0.107% |

收益集中在 Noop、Smallbank：Noop IPC+6.232%，cycles少1,124,426，fetch I-cache等待7,394,196→6,857,776（−7.25%），L1I demand misses239,681→220,732（−7.91%）；Smallbank IPC+3.856%，cycles少747,371，I-cache等待8,141,688→7,696,773（−5.46%），L1I demand misses324,909→297,808（−8.34%）。这些测量与指令供应改善一致，但各等待/空闲周期重叠，不能相加当作严格的cycle归因。两点合计减少1,871,797 cycles，占所有点净减少2,717,250 cycles的68.89%；该占比是raw cycles之和，不是GeoMean贡献拆分。

Tomcat只有−0.129%的小幅回退：accepted45,637→60,901（+33.45%），timelyUseful30,551→33,756，但unused13,238→26,996（+103.93%），accuracy70.96%→55.62%；target translations+65.12%，fetch I-cache等待+0.56%、ITLB等待+3.58%、decode Idle+1.02%。更多预取没有改善此点的等待时间；额外流量、污染或关键路径覆盖差是候选解释，现有计数不足以验证哪项主导。没有多次重复，不能将±0.1%量级当成稳定普遍收益/退化。

TPCC2也不支持“性能提升必定来自更高I-cache覆盖率”：IPC+0.778%，但PDIP及时有用数−3.74%、combined timely coverage−0.404pp、L1I demand misses+1.21%、I-cache等待+0.10%；ITLB等待−9.25%。这是同时发生的供应/翻译时序变化，不能从aggregate统计证明某单一因果链。

总体PDIP accepted+18.85%、timelyUseful+14.93%、lateUseful−73.89%，但unused+58.54%、accuracy76.03%→68.03%。FDIP timelyUseful3,680,760→3,606,174（−2.03%），说明部分PDIP owner收益会伴随原有FDIP供应减少；不能把PDIP全部增量当作系统净增量。FDIP+PDIP combined timely episode coverage（及时供应首次demand episodes /全部首次demand episodes）73.81%→76.06%，实际L1I demand miss计数−7.08%、fetch I-cache等待−2.59%，与净性能改善一致。该coverage不是全部I-cache访问hit rate。PDIP criticalBlocks与trainingEvents都下降约21%，不能据训练数减少判定退化，因为它们与剩余critical miss和25%训练抽样相关，且TPCC/Kafka/Tomcat反而上升。

纳入Return后，YCSB/Twitter/Voter/Smallbank/TATP/Sibench/Noop所选event的median为35–49cycles；但Verilator仍median129、mean528.48cycles，>1000占17.220%，Kafka/TPCC/Tomcat仍约2.35–2.58%。这证明长滞留并未在所有workload消失。该年龄是event commit→miss分配间隔；不能直接据此断定预取cache line在使用前被踢出，unused也未区分提前驱逐和永不需求。

本比较同时改变buffer与Return资格，不能隔离buffer本身或Return本身的贡献。范围仅11个固定点和10M ROI，不作全SimPoint权重suite结论；历史quick-points.csv中的weight仅作选择记录，真实权重以日志/冻结SimPoint输入为准，diagnostic-per-arm.csv已保存actualSimpointWeight，未用于本次等权GeoMean。
