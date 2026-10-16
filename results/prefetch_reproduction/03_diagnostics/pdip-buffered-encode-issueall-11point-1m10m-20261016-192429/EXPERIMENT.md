# Experiment record

## Identity and timing

- Experiment ID: pdip-buffered-encode-issueall-11point-1m10m-20261016-192429
- Status: complete; 11/11 new jobs and 11/11 reused base observations accepted, archived after no-residual-process check.
- Purpose: Disable only confidence issue gating in encoded buffered PDIP including Return and compare against the accepted gated encoding, raw buffered and PDIP base.
- Hypothesis or question: Does issuing every stored encoded target recover timely coverage and IPC lost with confidence gating?
- Start time (ISO 8601 with timezone): 2026-10-16T11:27:20+00:00 (wrapper launch; UTC explicit).
- End time (ISO 8601 with timezone): 2026-10-16T11:42:37+00:00.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip.
- Source commit: 90520f7a12ab9cf43d9dc7ba06e3ae2dd84d6926 plus captured runner/analyzer issue-all parameter support. No new C++ or binary build.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/binary/gem5.fast
- Binary SHA256: 01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574
- Binary source: 7628580fade227ba8aafdd1f00bdadde6a3ce017 plus captured provenance-evidence/binary-build-source-pdip.patch; same actual binary as previous raw/gated matrices. Return Python/runtime snapshot unchanged.
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/runtime-snapshot/gem5-configs/svr-simpoint-run-x86.py. PDIP512x8/tag10/train25%, BTB8192, unified-trigger FTQ line lookup, buffered committed events entries6/margin10, Return included, source_relative_target_encoding=true, virtual_targets=false (C++ still uses VA), payload60/confidence2, usefulness feedback=false. ONLY new actual PDIP field is target_encoding_issue_all=true versus gated encoding. Confidence training/replacement, saturated exact-target 6% refresh, range checks and variable capacity remain. The existing issue-all switch also skips the confidence-descending sort in the same block, restoring stored target order; the intervention is confidence-based issue selection/order together, not threshold-only.
- Common diagnostic memory: L1TLB64/L2TLB1536 latency8/PTW cache off. No SQL/FEC/ideal/victim BTB. Not the registered PTW32 normalization baseline.
- Baseline reuse: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642; PDIP raw VA event trigger, Return ignored. Same binary SHA, all frozen runtime content, 59 input fingerprints, SID and exact simulator argv except artifact paths; manifest retains 55 base artifact SHA256s. Prior gated/raw buffered artifacts are additionally pinned in provenance comparison_files_sha256.
- Worktree: unrelated tracked/untracked/staged changes preserved. Only runner/analyzer files change for parameter/config validation.

## Scope and launch

- Workload/SimPoint list: exactly the existing 11 fixed points listed below; only 11 new issue-all candidate jobs, no base or prior candidates relaunched.
- Warmup instructions: 1000000 per new job.
- Measurement instructions: 10000000 after explicit stats reset; --test-insts absent.
- Per-workload timeout: 3600 seconds; outer wrapper wall timeout7200 seconds.
- Concurrency: 16 maximum, --jobs16 in wrapper and runner.
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429 --expected-runs 11 --jobs 16 --marker 'end of SimPoint interval' --interval 15 --wall-timeout 7200 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/run_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429 --jobs 16 --timeout 3600`
- Launch ownership: user explicitly instructed disabling this gate and rerunning, and previously authorized agent-side launch with baseline reuse. That direct authorization overrides repository user-start-only wording for this run. Mandatory outer wrapper retained.

| Workload | SimPoint |
| --- | ---: |
| verilator | 0 |
| kafka.final | 2 |
| benchbase-tpcc2.no_security_features | 2 |
| tomcat.dacapo-new | 1 |
| benchbase-ycsb | 3 |
| benchbase-twitter | 3 |
| benchbase-voter | 3 |
| benchbase-smallbank | 1 |
| benchbase-tatp | 0 |
| benchbase-sibench | 0 |
| benchbase-noop | 0 |

## Statistics to validate

No new or changed C++ counters; existing metrics, configured instance and final reset ROI semantics remain.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| commitStats0.numInsts, numCycles, ipc | board.processor.cores1.core | last of exactly two complete stats blocks | 10M ROI instruction/cycle performance | 10M<=numInsts<10M+100; ipc=numInsts/numCycles |
| predictorHits, predictorMisses, ftqInsertions | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | both blocks, final for reported values | FTQ lookups | hits+misses=insertions |
| bufferedTriggerSelected, TimelySelected, Fallback, LeadCycles, redirect classifications | same PDIP | final block | committed buffered trigger selection/age | selected=timely+fallback=sum lead histogram; redirect seen=observed+ignored+rejected+duplicate; ignored=0 for candidate |
| retiredMisses, finalizedFECs, filteredNoDecodeStall, criticalBlocks | same PDIP | final block | FEC miss classification and training candidates | retired=finalized+filtered; critical<=finalized |
| prefetchMetricsV2 accepted, timelyUseful, lateUseful, unused, pending, unknown and queue/translation counters | core1 L1I FDIP prefetchers0, PDIP prefetchers1 and wrapper | both blocks validated, final ROI reported | lifecycle, timing, shared demand episode coverage | validate_prefetch_metrics_v2.py check_counts; wrapper sums child non-shared counters; demandEpisodes=sum child timelyEpisodes+demandMissEpisodes+demandUnknownEpisodes; PDIP accepted=refills+outstanding |
| targetEncodingModeEntries, ConfidenceByTargetCount, GlobalTargetCount, GlobalConfidenceByTargetCount, victim/feedback, targetAddressOverflows | same PDIP | final live snapshots and reset mutation histogram | payload capacity, stored confidence, mutation samples, range rejection | live rows<=4096; actual target/confidence hist closures; mutation sample count=trainingEvents; feedback increments/decrements/invalidations=0; encoded rows nonzero; overflow nonnegative, pre-sampling counter |
| target_encoding_issue_all | config.json configured PDIP object | actual generated config and command.json | gate disabled | true; only changed PDIP field versus gated; only added simulator flag --pdip-target-encoding-issue-all after artifact paths |
| demandMisses::total, fetchStats0.icacheStallCycles, fetch.status::itlbWait, decode.status::Idle | board.cache_hierarchy.l1icaches1 and core1 | final ROI | demand misses and frontend waiting | icacheStallCycles aliases fetch.status::icacheWaitResponse; counter sums for event/cycle fields |

### Smoke validation

- Smoke command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429 --smoke-evidence`
- Expected completion marker: end of short instruction test for the two existing accepted 10M smoke evidence runs.
- Expected values, bounds, or closure relations: revalidate historical base-ignore Return and encoded-buffered-include Return (issue_all=false) instrumentation; all configured instances and lifecycle/FTQ/FEC/lead/redirect closures. Existing binary source shows issue_all bypasses only confidence selection block. Generated new argv must add precisely one issue-all flag. First/new formal configs validate issue_all=true; historical smoke does not claim to have exercised this new parameter.
- Smoke result and evidence: historical encoded combination smoke at /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-encode-return-smoke-20261016-172421/smoke/benchbase-twitter/pdip-buffered/simpoint-3; no new statistics or binary change, so no new instrumentation gate needed. Revalidation passed: analysis/smoke-validation.json; 11 exact argv additions passed in preflight-validation.json. All 11 generated configs have exactly one changed PDIP field, validated in live-config-validation.json.

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval, exactly once; unique warmup completion marker, exit0, no fatal/panic/assert/traceback.
- Required nonempty files: config.json, command.json, stats.txt, gem5.log, exit-status.json, process.json, time.txt; exactly two complete reset-separated stats blocks.
- Required database integrity checks: not applicable; no SQL enabled and no DB allowed.
- Required residual-process check: no wrapper/runner/gem5 process using this experiment root after completion; validate /proc before aggregates/archive.
- Required completed/total count: 11/11 new candidate jobs plus 11/11 revalidated identical existing base observations; 22/22 for base normalization. All 11 prior gated/raw candidate comparisons validated before intervention claims.

## Analysis and outputs

- Completion-check command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429` (emits no aggregate unless all acceptance gates pass).
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429` then `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/compare_pdip_issue_all.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`; also `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/compare_pdip_encoded_buffered.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429` and `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_encoding_mechanisms.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`.
- Figure command: same accepted analysis commands produce PNG and PDF, no separate plotting mutation.
- Expected per-workload tables/figures: analysis/per-arm.csv, per-point.csv, diagnostic-per-arm.csv, diagnostic-per-point.csv, issueall-four-arm.csv, issueall-comparison.csv, encoding-mechanisms.csv; validation JSONs; performance, diagnostics, issueall-comparison and encoding-mechanisms PNG/PDF.
- Normalization and GeoMean rule: per-point IPC ratio, equal-weight GeoMean of all 11 fixed-point ratios only after complete acceptance. Sum raw counters; combined coverage=sum timelyEpisodes/sum demandEpisodes. Per-workload values mandatory. Not full-suite SimPoint weighting or registered baseline.
- Known limitations and unknown_or_overlap cases: one run per point/no significance test; issue_all removes confidence issue filtering only, target capacity/replacement/refresh and range rejection remain; no direct confidence-suppressed lookup count, cannot assign all prior loss to gating without this intervention. Carry-in/pending/unknown remain explicit.

## Final result

- Final status: complete and archived; all measurement/analysis gates passed.
- Completed/total: 11/11 new candidates plus 11/11 revalidated base points, 22/22 observations and 11 matched gated/raw comparisons.
- Failed or retried workloads: simulation failures0/retries0, no timeout/DB/cancellation/residual processes; offline postprocess compatibility/plot fixes recorded in analysis/postprocess-validation.json.
- Evidence links: manifest.json, provenance.json, preflight-validation.json, analysis/smoke-validation.json, launcher.log, run-status.json, runner-results.json; final analysis outputs above.
- Interpretation: issue-all/gated IPC GeoMean+0.431581%, issue-all/base+1.437702%, issue-all/raw+0.035518%; 9/11 points improve over gated. Timely coverage recovers; unused and translation traffic rise.
- Causal/performance claims and limits: one actual config-field intervention bypasses both confidence sorting/filtering; training/replacement/capacity/range unchanged; one run per point, no significance or full-suite claim.


## Archived analysis replay and final evidence

Original launch/manifest paths retain 06_running provenance. Current archived path: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429. Do not relaunch this accepted experiment. Validated fixes are frozen in analysis-code/; original code/manifest unchanged. All five commands replayed after archive:

- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis-code/compare_pdip_issue_all.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/compare_pdip_encoded_buffered.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis-code/analyze_pdip_encoding_mechanisms.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`

Detailed Chinese all-point performance/traffic/frontend tables and figures are in unified EXPERIMENT_RESULTS.md. analysis/postprocess-validation.json records validated analysis SHA256s and the compatibility/plot corrections.


## Raw buffered incremental-gain inspection

Command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_issueall_vs_raw.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`. Read-only reanalysis of accepted final ROI stats; outputs analysis/issueall-vs-raw-diagnostics.csv, issueall-vs-raw-validation.json, issueall-vs-raw-diagnostics.png/.pdf. Shared timely episode attribution and live row/target histogram closure passed for all11 pairs; frozen measurement artifacts unchanged. Detailed Chinese per-point reasoning/table is appended in unified EXPERIMENT_RESULTS.md.
