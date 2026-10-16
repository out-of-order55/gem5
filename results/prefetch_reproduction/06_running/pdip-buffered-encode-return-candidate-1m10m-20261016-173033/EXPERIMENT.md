# Experiment record

## Identity and timing

- Experiment ID: pdip-buffered-encode-return-candidate-1m10m-20261016-173033
- Status: running; 11 candidate tasks launched by agent under explicit user authorization.
- Purpose: Compare buffered triggers plus source-relative encoded targets including Return against PDIP event triggers ignoring Return over the fixed 11 points.
- Hypothesis or question: Does adding target encoding to the Return-inclusive buffered candidate improve IPC versus PDIP base after 1M warmup and during a 10M ROI?
- Start time (ISO 8601 with timezone): prepared 2026-10-16T17:23:31.630641+08:00; actual start pending agent wrapper, recorded in run-status.json.
- End time (ISO 8601 with timezone): pending completion of explicitly authorized agent-started formal matrix.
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

- Final status: running; user authorized agent launch and baseline reuse.
- Completed/total: 0/11 new candidate tasks; prior matching baseline 11/11, verification recorded in preflight-check.json.
- Failed or retried workloads: none.
- Evidence links: manifest.json, provenance.json, preflight-check.json, analysis/smoke-validation.json.
- Interpretation: no new matrix performance result; target encoding is an existing binary feature enabled by configuration.
- Causal/performance claims and limits: full 11/11 new tasks plus 11/11 reused baseline acceptance required before normalized comparisons or GeoMean; no automatic reuse of previous baseline measurements.
