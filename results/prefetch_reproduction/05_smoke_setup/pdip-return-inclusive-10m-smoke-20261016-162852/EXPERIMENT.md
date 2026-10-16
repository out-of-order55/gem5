# Experiment record

## Identity and timing

- Experiment ID: pdip-return-inclusive-10m-smoke-20261016-162852
- Status: complete
- Purpose: Include Return in both event and committed-buffer trigger paths and validate the requested return policy.
- Hypothesis or question: Return exclusion starves buffer updates. Check ignored returns become zero, Return context is exercised, and report event-age/performance changes for this single workload.
- Start time (ISO 8601 with timezone): 2026-10-16T16:28:52.767026+08:00
- End time: 2026-10-16T16:33:00+08:00
- Replacement experiment: none; valid historical return-excluding runs retained.

## Source and binary

- Repository branch: pdip
- Source commit: eefd7400a4fd029749d5116b8dece0d2af25eb44; configuration-only return-config-only.patch on the recorded dirty tree. C++ unchanged by this task.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/binary/gem5.fast
- Binary SHA256: 01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574
- Binary provenance: copied from /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/binary/gem5.fast; that binary's original source snapshot and build are retained there. It already implements ignore_returns in all four trigger paths; no rebuild is needed for a Python parameter override.
- Configuration: frozen runtime-snapshot; --pdip-include-returns sets ignore_returns=false in every configured PDIP. PDIP 512x8/tag10/train25%, unified FTQ lookup, raw virtual targets, encoding/feedback off, BTB8192, 6-entry buffered history, queue margin10. Matched diagnostic override L1TLB64, L2TLB1536/8, PTW cache off. This is not a new standard baseline registration.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter / 3; pdip and pdip-buffered, both return-inclusive.
- Warmup instructions: no separate warmup; same restored SimPoint checkpoint as previous smoke.
- Measurement instructions: 10,000,000 per arm via --test-insts; smoke only.
- Per-workload timeout: 600 seconds; outer1800 seconds.
- Concurrency: 2, one per requested arm.
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/smoke --expected-runs 2 --jobs 2 --marker "end of short instruction test" --interval 10 --wall-timeout 1800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/run_smoke.py`

## Statistics to validate

All values from the only complete stats block. PDIP configured instance board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1; core board.processor.cores1.core.

| Statistic or DB field | Configured instance | Source block | Meaning | Validation |
| --- | --- | --- | --- | --- |
| ignore_returns | measurement PDIP | config.json | Return policy | false for both arms |
| bufferedRedirectIgnored | same | stats.txt | excluded Return redirects | zero |
| fecEventsByTriggerBranchType::Return | same | stats.txt | FTQ-frozen Return trigger context | positive both arms; buffered context does not identify the finally selected buffer entry |
| bufferedTriggerObserved/Lookups/SourceLookupMissing/SourceLookupMismatch | same | stats.txt | redirect candidates and source diagnostics | observed=sum(source outcomes) |
| bufferedRedirectSeen/Rejected/Duplicate/Ignored | same | stats.txt | redirect notification split | seen=observed+rejected+duplicate+ignored |
| bufferedTriggerSelected/TimelySelected/Fallback | same | stats.txt | refill-time assignments | selected=timely+fallback; buffered positive, event zero |
| bufferedTriggerLeadCycles | same | stats.txt sparse histogram | commit-to-miss age across assignments, including untrained misses | integer buckets; sample count=selected; report mean and >1000 count |
| finalizedFECs/criticalBlocks/trainingEvents | same | stats.txt | canonical retired miss and training | positive; critical<=finalized; retired=finalized+no-stall |
| prefetchMetricsV2 lifecycle counters | same | stats.txt | candidates/translation/PFQ/accepted/outcomes | translation and queue lifecycle closures; accepted=timely+late+unused+pending=refills+inflight |
| commitStats0.numInsts/numCycles | measurement core1 | stats.txt | short-test performance | about10M, positive cycles; no suite aggregate |

### Smoke validation

- Smoke command: launch command above.
- Expected completion marker: end of short instruction test, exactly once per arm.
- Expected values, bounds, or closure relations: listed above, config arm matching and immutable binary SHA verified.
- Static check: py_compile changed Python files; gem5 configuration --help exposes --pdip-include-returns; no new C++ or statistics definitions.
- Smoke result and evidence: passed; analysis/validation.json and smoke/ completion records.

## Formal acceptance gate

- This is a smoke test; no formal matrix launched.
- Required completion marker for every workload: end of short instruction test.
- Required nonempty files: config.json/stats.txt/gem5.log/command.json/exit-status.json in both runs.
- Required database integrity: no SQLite/DB requested; check absence.
- Required residual-process check: no matching runner/gem5 after completion.
- Required completed/total count: 2/2, exit0, no timeout/cancellation.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/smoke`
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852 --include-returns`
- Figure command: same analysis command; writes comparison.png/pdf.
- Expected per-workload outputs: analysis/per-arm.csv, metrics.csv, validation.json, comparison.png/pdf.
- Normalization: per-workload two-arm smoke comparison only; no suite GeoMean or reusable baseline claim.
- Limits: event ages describe assignments, not cache residency or actual training-only ages; no eviction-to-later-demand event trace. Historical comparison can isolate the Return policy because binary SHA and pre-change runtime snapshot match; preserve original outputs.

## Final result

- Final status: complete
- Completed/total: 2/2
- Failed or retried workloads: 0/0
- Evidence: smoke/ and analysis/.


## Validated completion

- End time: 2026-10-16T16:33:00+08:00. Complete 2/2, failures0, simulation retries0; wrapper and gem5 exit0, exactly one short-test marker per arm and one complete stats block. No DB or matching residual runner/gem5 process.
- Initial wrapper invocation rejected before gem5 launch because the preflight completion-marker label lacked the exact required field name. Corrected the document and launched; no rejected simulation artifacts or mixed measurements.
- py_compile (five changed Python files), gem5 config --help, runner --dry-run argument propagation, diff check and analyzer all passed. No C++ change/new statistics; reused the same frozen binary deliberately.
- Actual measurement PDIP differs from matching historical arm only by ignore_returns true to false. Both new arms validate false, positive Return context FECs, bufferedRedirectIgnored=0, and all documented lifecycle/classification/selection/sample closures.

| Twitter/SP3/10M metric | PDIP incl Return | Buffered incl Return |
| --- | ---: | ---: |
| instructions | 10000007 | 10000001 |
| cycles | 12017794 | 11933584 |
| IPC | 0.8321000509744134 | 0.837971308535642 |
| Return context FECs (FTQ metadata) | 21619 | 22538 |
| ignored Return redirects | 0 | 0 |
| redirect candidates before commit | 0 | 363876 |
| squashed candidates | 0 | 55850 |
| refill assignments | 0 | 95007 |
| finalizedFECs | 42347 | 34127 |
| criticalBlocks | 6475 | 4295 |
| trainingEvents | 1599 | 1060 |
| accepted | 117344 | 133536 |
| timelyUseful | 97540 | 112324 |
| lateUseful | 8236 | 3466 |
| unused evicted | 11560 | 17727 |
| targetTranslationRequests | 1977299 | 2760705 |
| droppedCacheSnoop | 1726938 | 2497812 |
| PFQ enqueued | 200828 | 236788 |

| Buffered age metric, same workload/binary | Return excluded (1541 smoke) | Return included |
| --- | ---: | ---: |
| median cycles | 156 | 35 |
| mean cycles | 472.9887069911037 | 51.438925552854 |
| assignments | 98468 | 95007 |
| over1000 count | 13849 | 165 |
| over1000 fraction | 0.1406446764431084 | 0.0017367141368530739 |

新两臂 buffered/PDIP IPC = 1.007055951（+0.705595%）；cycles减少84,210（约0.701%）。历史不含Return时对应比值约0.993155。Return纳入后年龄长尾显著缩短，支持此前ignore_returns使更新稀疏的诊断。注意同时改变resteer和last-taken资格；没有拆分二者的贡献。unused从历史buffered的10,061增至17,727，不能宣称早期驱逐问题已消除或以年龄缩短解释全部性能变化。仅为Twitter/SP3的10M短测，无独立warmup，无suite结论或可复用基线注册。

历史默认保留以冻结现有baseline；当前及后续本对照显式使用 --pdip-include-returns。

归档：/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852。历史launch argv保留运行时06_running路径。当前分析/完成检查：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852 --include-returns`。
