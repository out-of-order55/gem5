# Experiment record

## Identity and timing

- Experiment ID: pdip-buffered-encode-return-candidate-1m10m-20261016-173033
- Status: complete; 11/11 new candidates and 11/11 reused baselines accepted, archived.
- Purpose: Compare buffered triggers plus source-relative encoded targets including Return against PDIP event triggers ignoring Return over the fixed 11 points.
- Hypothesis or question: Does adding target encoding to the Return-inclusive buffered candidate improve IPC versus PDIP base after 1M warmup and during a 10M ROI?
- Start time (ISO 8601 with timezone): 2026-10-16T17:31:43+08:00
- End time (ISO 8601 with timezone): 2026-10-16T17:46:14+08:00
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip.
- Source commit: 06c6716735b23153324b16adb9f1fdfce9e4435a plus prepared runner/analyzer configuration changes; binary provenance unchanged from the previous validated matrix, no C++ change or rebuild.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/binary/gem5.fast
- Binary SHA256: 01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/runtime-snapshot/gem5-configs/svr-simpoint-run-x86.py; common PDIP512x8/tag10/training25%, BTB8192, unified-trigger FTQ lookup, L1TLB64/L2TLB1536 latency8, PTWoff, no SQL, no FEC/ideal/victim BTB. Base raw virtual targets; candidate source-relative virtual target encoding payload60/confidence2. Usefulness feedback and issue-all disabled.
- Base: event_trigger_training=true, buffered_trigger_training=false, ignore_returns=true (no --pdip-include-returns).
- Candidate: event_trigger_training=false, buffered_trigger_training=true, ignore_returns=false, buffer entries6/margin10; source_relative_target_encoding=true, virtual_targets=false (the C++ encoding path uses virtual addresses), payload60/confidence2, target_encoding_usefulness_feedback=false, target_encoding_issue_all=false.
- Baseline definition is imported from frozen pdip_baseline.py EVENT_TRIGGER_BASELINE_PROFILE; replace PTW32 with the historical matched diagnostic L2TLB1536/PTWoff override. This is not a reusable standard PTW32 baseline measurement/registry.
- Frozen provenance: provenance.json, manifest.json (all 11 new candidate argv and 11 verified reused baseline argv, runtime/code/binary hashes, 59 shared input fingerprints), provenance-evidence/. Large external disk/pmem inputs are pinned by resolved path/size/mtime_ns rather than copied/content-hashed; metadata/kernel <=4MiB are hashed. The runner rejects any input/runtime changes before launching. This does not prove external large-file content immutability if size and mtime are deliberately preserved.
- Dirty changes: unrelated tracked/untracked/staged work preserved; no source/build modifications for encoding support.

- Baseline reuse: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642; same binary SHA, every frozen runtime file, shared input fingerprints, fixed SID and exact simulator argv except artifact paths must match; all 55 baseline command/config/stats/log/exit-status files are content hashed in manifest. Source matrix passed22/22; expected base ignore_returns=true/raw-VA/event training.

## Scope and launch

- Workload/SimPoint list: exactly the 11 fixed points below, point rows copied from the user's original ablation quick-points.csv (CRLF normalized to LF); one new candidate arm per point, 11 new tasks; reuse 11 accepted PDIP base tasks from /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642. Historical selection scores are retained as provenance only and never used for this comparison.
- Warmup instructions: 1000000 per arm/point.
- Measurement instructions: 10000000 per arm/point, after m5.stats.reset(); --test-insts is absent.
- Per-workload timeout: 3600 seconds; wrapper wall-timeout 7200 seconds.
- Concurrency: 16 maximum in both runner and outer wrapper.
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033 --expected-runs 11 --jobs 16 --marker 'end of SimPoint interval' --interval 15 --wall-timeout 7200 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/run_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033 --jobs 16 --timeout 3600`
- User entry point (wrapper, full acceptance and diagnostics): `bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/launch.sh`.
- Launch ownership: user explicitly said the agent may launch experiments and run only the requested candidate because baseline exists. This direct session instruction supersedes the repository user-start-only restriction for this experiment. The formal launcher remains mandatory and is used.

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
| targetEncodingModeEntries::Mode1Target/Mode2Targets/Mode3Targets/Mode4Targets | configured PDIP | final ROI | live encoded rows by payload capacity | base all zero; candidate sum<=4096; smoke candidate sum>0 |
| targetEncodingVictimEvictions, targetEncodingConfidenceIncrements/Decrements/Invalidations | configured PDIP | final ROI | encoded target replacement and feedback | report evictions; confidence increment/decrement/invalidation all zero because feedback disabled |

### Smoke validation

- Smoke command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033 --smoke-evidence` (read-only validation of completed smoke evidence); fresh candidate test launch recorded at /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-encode-return-smoke-20261016-172421/EXPERIMENT.md.
- Expected completion marker: end of short instruction test in each historical smoke run; end of SimPoint interval for this formal matrix.
- Expected values, bounds, or closure relations: actual base ignore_returns=true/raw VA/encoding=false; candidate ignore_returns=false/encoding=true/virtual_targets=false/payload60/confidence2/feedback=false. Live encoded rows>0 in fresh candidate smoke and <=4096; confidence update/invalidation counters=0. Existing MetricsV2/FEC/FTQ/histogram/classification closures pass.
- Smoke result and evidence: PASS fresh encoded+buffered+Return short test; live encoded rows330, encoding victim evictions265, feedback increments/decrements/invalidations0, buffer selections94218; candidate accepted124566. Evidence at /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-encode-return-smoke-20261016-172421; no performance comparison from one-arm smoke.
- Static/preparation validation: preflight-check.json records Python syntax, all 11 candidate argv and 11 reused base argv, all 59 shared inputs, binary/runtime hashes, mutually exclusive encoding/raw flags, previous raw-run compatibility, wrapper document validation and smoke validation.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval, and exactly one warmup-to-measurement marker.
- Required nonempty files: config.json, command.json, gem5.log, stats.txt (two complete blocks), process.json, exit-status.json, time.txt; runner-results.json and wrapper run-status.json.
- Required database integrity checks: no SQL requested; analyzer rejects unexpected .db/.sqlite/.sqlite3 artifacts rather than ignoring them. If enabling SQL later, create a new experiment with integrity checks.
- Required residual-process check: analyzer scans /proc for matching runner/wrapper/gem5 after wrapper completion; must be empty. Other experiment processes are not touched.
- Required completed/total count: new tasks11/11 and reused base11/11 (22 paired observations), runner/wrapper exit0 for11 new jobs, all frozen command/config/input/binary and counter checks pass; no residual process. Reused baseline artifact hashes pinned in manifest.
- Completion time/failures/retries: pending formal execution; no formal matrix launched.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033 --follow`
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`; diagnostics `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`.
- Figure command: same analyzer invocation writes both PNG and PDF after 22/22 acceptance.
- Expected per-workload tables/figures: analysis/per-arm.csv (22 rows with explicit reused/source_run labels), per-point.csv (11 matched pairs), summary.json, validation.json, performance.png/pdf, diagnostic-per-arm.csv, diagnostic-per-point.csv, diagnostics.png/pdf.
- Normalization and GeoMean rule: per-point candidate IPC / matching reused PDIP base IPC; show IPC/cycle percent differences. GeoMean of eleven IPC ratios with equal workload weight, labelled 11 fixed points; sum raw counters, never GeoMean raw counts. Do not weight workloads by a single selected SimPoint's historical weight or claim a complete SimPoint-weighted suite.
- Known limitations and unknown_or_overlap cases: candidate differs from base in buffered strategy, Return eligibility and target encoding; comparison does not isolate each contribution. Encoding uses variable target capacity within the existing 60-bit payload; targets_per_entry=2 remains the raw-target configuration field, not a cap on all encoded modes. Reuse the prior base only after verifying identical binary/runtime/input/config/interval; do not reuse the prior candidate. One selected point per workload, no full SimPoint weighting; overlapping pipeline counters cannot form a cycle attribution budget; lead age is commit-to-miss assignment, not cache residence.

## Final result

- Final status: complete; archived at /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033 after no-residual-process and full acceptance checks.
- Completed/total: 11/11 new candidate jobs; 11/11 existing baseline points revalidated, 22/22 paired observations.
- Failed or retried workloads: failures0, retries0; runner/wrapper/gem5 exit0, no timeout/cancel, no DB/residual process.
- Start/end: 2026-10-16T17:31:43+08:00 to 2026-10-16T17:46:14+08:00. User explicitly authorized agent launch and candidate-only execution; no baseline simulator was launched.
- Binary/runtime/input/argv baseline reuse verification: manifest.json reused_baseline section with55 measured artifact hashes, same binary SHA and all runtime hashes,59 matching shared inputs; per-arm.csv explicitly records reused and source_run.
- Current completion/analysis/CSV/PNG/PDF: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`.
- Diagnostic CSV/PNG/PDF: `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`.
- Comparison with raw buffered, CSV/PNG/PDF: `python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_encoded_buffered.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`; analysis/encoding-comparison-validation.json records actual config differences and same baseline matches.
- Historical launch.sh, manifest command argv and run-status.json retain original06_running paths; do not rewrite provenance when archiving. Replays use the archived --root commands above. New simulation launch requires a new experiment ID.
- Evidence links: analysis/validation.json, analysis/details-validation.json, analysis/per-arm.csv, analysis/per-point.csv, analysis/diagnostic-per-arm.csv, analysis/diagnostic-per-point.csv, analysis/encoding-comparison.csv, analysis/performance.png/.pdf, analysis/diagnostics.png/.pdf, analysis/encoding-comparison.png/.pdf, archive-record.json.

| Workload/SP | Base IPC | Buffered raw vs base | Buffered encode vs base | encode vs raw buffered |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 0.996038 | +0.195% | +0.148% | -0.047% |
| kafka.final/2 | 0.548339 | +0.099% | -0.454% | -0.553% |
| tpcc2/2 | 0.592076 | +0.778% | -0.141% | -0.911% |
| tomcat.dacapo-new/1 | 0.619278 | -0.129% | +0.210% | +0.339% |
| ycsb/3 | 0.854132 | +0.821% | +0.566% | -0.253% |
| twitter/3 | 0.852541 | +0.788% | +0.061% | -0.721% |
| voter/3 | 0.850846 | +0.106% | +0.002% | -0.104% |
| smallbank/1 | 0.496823 | +3.856% | +2.783% | -1.034% |
| tatp/0 | 0.553888 | +1.333% | +1.247% | -0.085% |
| sibench/0 | 0.573208 | +1.521% | +1.153% | -0.362% |
| noop/0 | 0.521759 | +6.232% | +5.597% | -0.598% |
| GeoMean（11固定点等权） | — | +1.402% | +1.002% | −0.394% |

| Workload/SP | encoded live rows | encoded victim evictions | feedback inc/dec/invalidation |
| --- | ---: | ---: | --- |
| verilator/0 | 888 | 356 | 0/0/0 |
| kafka.final/2 | 1056 | 274 | 0/0/0 |
| tpcc2/2 | 3213 | 1193 | 0/0/0 |
| tomcat.dacapo-new/1 | 1109 | 257 | 0/0/0 |
| ycsb/3 | 327 | 168 | 0/0/0 |
| twitter/3 | 332 | 219 | 0/0/0 |
| voter/3 | 331 | 334 | 0/0/0 |
| smallbank/1 | 1873 | 2748 | 0/0/0 |
| tatp/0 | 1738 | 1806 | 0/0/0 |
| sibench/0 | 875 | 2056 | 0/0/0 |
| noop/0 | 2265 | 2191 | 0/0/0 |

| 原始计数求和 / 比率 | 先前raw buffered | 新encoded buffered | 变化 |
| --- | ---: | ---: | ---: |
| accepted | 2,668,736 | 2,488,924 | -6.74% |
| timelyUseful | 1,772,411 | 1,696,297 | -4.29% |
| lateUseful | 43,098 | 44,562 | +3.40% |
| unused | 852,853 | 747,700 | -12.33% |
| targetTranslationRequests | 60,295,288 | 53,625,020 | -11.06% |
| criticalBlocks | 151,578 | 163,630 | +7.95% |
| trainingEvents | 37,239 | 36,192 | -2.81% |
| l1iDemandMisses | 1,542,690 | 1,587,806 | +2.92% |
| fetchIcacheWaitCycles | 56,865,644 | 57,131,125 | +0.47% |
| pdipAccuracyPct | 68.0288% | 69.9442% | +1.9154 pp |
| combinedTimelyCoveragePct | 76.0627% | 75.2494% | -0.8133 pp |

相对PDIP base，encoded候选9点正向、2点负向；Noop+5.597%、Smallbank+2.783%，Kafka−0.454%、TPCC2−0.141%。原始cycles合计171,298,371→169,301,459（−1,996,912 cycles）；GeoMean按11点IPC比值等权，不能由raw cycles求和代替。

与此前raw buffered相比，encoded的IPC GeoMean低0.394361%，10点下降、Tomcat上升。新旧候选的实际PDIP配置逐点比对，仅source_relative_target_encoding与virtual_targets两字段变化；编码路径仍以VA工作。这给出本次加入编码后的直接测量差别，但每点仅一次运行，无显著性/稳定性检验，不能把很小变化当普遍结论。

编码减少了accepted、翻译请求和unused，但timelyUseful也减少，combined timely episode coverage由76.06%降到75.25%，仍高于PDIP base73.81%。I-cache demand misses与fetch I-cache等待比raw buffered增加；因此节省预取流量没有转化成更高性能。配置/统计证明编码路径被执行，所有confidence feedback计数为0；victim eviction计数只描述编码payload满后的target替换，不能单凭它确定哪个关键target丢失或完整解释性能差距。需要target级证据才能分离编码容量、跨度、替换和关键路径覆盖的具体贡献。

与PDIP base的比较同时含buffer/Return/encoding差异；与先前raw buffered的逐点比较保持相同Return和buffer设置，用于观察新增encoding。仅11固定点、1M+10M，不是全SimPoint加权suite或标准PTW32归一化注册。Baseline实际复用且未重跑，source_run/reused字段明确标记来源；原始命令、binary/runtime/输入及baseline测量证据hash均保留。


## Offline mechanism inspection

Validated all 11 encoded/raw buffered pairs using final ROI blocks and captured build-source blob. Command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_encoding_mechanisms.py --root results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`. Passed mutation/target/confidence/live-row closure. Outputs: analysis/encoding-mechanisms.csv, encoding-mechanisms-validation.json, encoding-mechanisms.png/.pdf. No source/build/simulation change. Detailed Chinese reasoning and per-point metrics are in the unified EXPERIMENT_RESULTS.md entry. Confidence issue gates, 11,840 pre-sampling encoding-range rejects, target replacement and 6% saturated-target refresh are separate behavior changes; existing counters do not separate their causal contributions.
