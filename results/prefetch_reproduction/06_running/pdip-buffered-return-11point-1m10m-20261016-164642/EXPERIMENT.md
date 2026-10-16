# Experiment record

## Identity and timing

- Experiment ID: pdip-buffered-return-11point-1m10m-20261016-164642
- Status: planned; prepared and verified, not launched by agent.
- Purpose: Compare committed buffered triggers including Return against historical PDIP event triggers ignoring Return over the fixed 11 points.
- Hypothesis or question: Does the Return-inclusive buffered policy improve IPC versus PDIP base after 1M warmup and during a 10M ROI?
- Start time (ISO 8601 with timezone): prepared 2026-10-16T16:46:42.503125+08:00; actual start will be recorded by the user-started wrapper in run-status.json.
- End time (ISO 8601 with timezone): pending user launch and full acceptance.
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
- Completion time/failures/retries: pending actual execution. No new gem5 process has been launched by the agent.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --follow`
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642`
- Figure command: same analyzer invocation writes both PNG and PDF after 22/22 acceptance.
- Expected per-workload tables/figures: analysis/per-arm.csv (22 rows, all raw counters/carry-ins/unknown/pending and lead age); analysis/per-point.csv (11 baseline and candidate IPC/cycles pairs); analysis/summary.json; analysis/performance.png and .pdf (all points plus GeoMean); analysis/validation.json.
- Normalization and GeoMean rule: per-point candidate IPC / newly measured PDIP base IPC; show IPC/cycle percent differences. GeoMean of eleven IPC ratios with equal workload weight, labelled 11 fixed points; sum raw counters, never GeoMean raw counts. Do not weight workloads by a single selected SimPoint's historical weight or claim a complete SimPoint-weighted suite.
- Known limitations and unknown_or_overlap cases: Return policy and buffered strategy both differ, so this comparison measures their combined effect; it cannot isolate buffered-only improvement. Lead age is commit-to-miss assignment, not cache fill-to-use residence; pending/unknown/carry-in are explicitly reported. Observed redirect candidates are speculative, selection samples are refill assignments, trainingEvents are committed predictor updates. Single selected point per workload and 10M ROI do not establish full-suite speedup or causality. This is a separate diagnostic matrix, not the governed online 77-run normalization baseline.

## Final result

- Final status: prepared; waiting for user-started wrapper.
- Completed/total: 0/22 (no new matrix process launched).
- Failed or retried workloads: none; no new measurement attempted.
- Evidence links: manifest.json; provenance.json; analysis/smoke-validation.json; preflight-check.json.
- Interpretation: pending all 22 accepted measurements. Existing smoke results are configuration/counter evidence only.
- Causal/performance claims and limits: no new performance claim before full acceptance; final interpretation must use all eleven per-point rows and distinguish policy changes from demonstrated causes.
