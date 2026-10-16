# Experiment record

## Identity and timing

- Experiment ID: `pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541`
- Status: `complete`
- Purpose: Validate committed-only buffered resteer and canonical FEC lifecycle against matched event-trigger PDIP.
- Hypothesis or question: Include canonical request confirmation at commit and preserve last-taken fallback training key. Buffered mode previously used the old FTQ-owned miss path while event mode used request-owned canonical evidence; share the latter and compare training/request counts.
- Start time (ISO 8601 with timezone): `2026-10-16T15:41:50.171758+08:00`
- End time: `2026-10-16T15:46:27.395845+08:00`
- Replacement experiment: none; supersedes commit-only smoke for the current source.

## Source and binary

- Repository branch: `pdip`
- Source commit: `7628580fade227ba8aafdd1f00bdadde6a3ce017` plus captured local source-pdip.patch; unrelated worktree changes preserved.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/binary/gem5.fast`
- Binary SHA256: `01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574`
- Build: `scons build/X86/gem5.fast -j16`, exit 0; build.log.
- Configuration: PDIP 512 sets x 8 ways, tag10, training25%, unified-trigger lookup, virtual targets, BTB8192, encoding/feedback disabled. Explicit matched diagnostic override: L1 TLB64, shared L2 TLB1536/8, PTW Cache disabled, matching the previous smoke. This is not the standard PTW32 baseline registration.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter / 3; arms pdip and pdip-buffered.
- Warmup instructions: no separate warmup; short-test mode restores the same SimPoint checkpoint.
- Measurement instructions: 10,000,000 per arm via --test-insts.
- Per-workload timeout: 600s per arm; outer 1800s.
- Concurrency: 2 (two requested smoke jobs).
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/smoke --expected-runs 2 --jobs 2 --marker "end of short instruction test" --interval 10 --wall-timeout 1800 -- env PYTHONPATH=/data1/GB/gem5/util/prefetch_reproduction python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/run_smoke.py`

## Statistics to validate

All PDIP counters come from `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` in the only complete stats block. IPC uses `board.processor.cores1.core`.

| Statistic or DB field | Configured instance | Source block | Meaning | Validation |
| --- | --- | --- | --- | --- |
| prefetchMetricsV2.accepted, pdipAcceptedRefills, pdipOutstandingInflight | measurement PDIP child | stats.txt | accepted lifecycle | accepted = refills + inflight; accepted > 0 |
| prefetchMetricsV2.translationStarted, targetTranslationRequests | same | stats.txt | translation traffic | nonzero; report terminal/inflight closure where available |
| finalizedFECs, criticalBlocks, trainingEvents | same | stats.txt | confirmed FEC / training chain | nonzero; criticalBlocks <= finalizedFECs |
| bufferedTriggerSelected, bufferedTriggerTimelySelected, bufferedTriggerFallback | same | stats.txt | committed history selection | selected = timely + fallback; baseline zero |
| bufferedTriggerObserved, bufferedTriggerSquashed, source missing/mismatch | same | stats.txt | speculative candidate diagnostics | do not interpret observed as committed admissions |
| predictorHits, predictorMisses, ftqInsertions | same | stats.txt | FTQ lookup traffic | hits + misses = FTQ insertions in unified mode |
| resteerTriggers, lastTakenTriggers | same | stats.txt | training trigger labels | report raw counts; overlap/definition checked in source |
| commitStats0.numInsts, numCycles | measurement core1 | stats.txt | IPC | approximately 10M committed instructions, positive cycles |

### Smoke validation

- Smoke command: launch command above.
- Expected completion marker: exactly one `end of short instruction test` per arm.
- Expected values, bounds, or closure relations: 2/2, exit 0, nonempty configured stats; actual config validates arm flags and matching dimensions/TLBs; closure relations above.
- Result: passed; see Validated completion.

## Formal acceptance gate

- This is an authorized smoke, not a formal matrix.
- Required completion marker for every workload: `end of short instruction test`; 2/2, completion markers, exit-status zero without timeout/cancelled.
- Files: config.json, stats.txt, gem5.log, command.json, exit-status.json and wrapper records.
- Database integrity: no SQLite requested; verify absence.
- Residual processes: no matching runner or gem5 child after wrapper exits.

## Analysis and outputs

- Completion: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/smoke`
- Analysis/figure command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541`
- Outputs: analysis/per-arm.csv, metrics.csv, validation.json, comparison.png, comparison.pdf.
- Normalization: single-workload smoke ratios only; no suite aggregate or reusable baseline registration.
- Limits: trigger policy changes affect cache misses/timing; raw FEC counts need not equal across arms. Shared lifecycle code alone does not prove every dynamic difference causal.

## Final result

- Status: complete
- Completed/total: 2/2
- Failed/retried: 0/0
- Evidence: smoke/ and analysis/.




## Validated completion

- End time: `2026-10-16T15:46:27.395845+08:00`. Complete **2/2**, failures 0, retries 0; wrapper exit 0. Each gem5 exit 0 and exactly one short-test marker. No SQLite files and no matching residual runner/gem5 processes.
- Analyzer exit 0. Single stats block per run; configured measurement PDIP/core checked; fixed binary SHA verified. Accepted/refill/inflight, accepted usefulness outcomes, translation terminal outcomes, translation-to-PFQ, PFQ enqueue/dequeue/cancel/pending, dequeue accepted/duplicate, retired miss/FEC/no-stall, FTQ hit/miss, redirect/source diagnostics and selection closures passed.
- No statistic implementation added. Existing `bufferedTriggerObserved` counts redirect candidates before commit, not committed admissions. Selection counters count refill-time assignments, including misses that never become trained FECs. `resteerTriggers` and `lastTakenTriggers` increment only for non-timely critical blocks; their sum is not all critical blocks in buffered mode.

| Metric | PDIP | PDIP + committed buffer |
| --- | ---: | ---: |
| instructions | 10,000,000 | 10,000,001 |
| cycles | 12,012,666 | 12,095,466 |
| ipc | 0.832455 | 0.826756 |
| finalizedFECs | 38,880 | 44,857 |
| criticalBlocks | 7,129 | 12,247 |
| trainingEvents | 1,781 | 3,107 |
| predictorHits | 1,181,745 | 1,590,739 |
| targetTranslationRequests | 1,944,803 | 2,568,168 |
| droppedCacheSnoop | 1,699,501 | 2,379,525 |
| pfqEnqueued | 198,092 | 156,174 |
| pfqDequeued | 144,741 | 127,998 |
| pfqCanceled | 53,351 | 28,175 |
| duplicateDropped | 35,997 | 29,474 |
| accepted | 108,744 | 98,524 |
| timelyUseful | 95,535 | 87,573 |
| lateUseful | 5,164 | 882 |
| unused | 8,035 | 10,061 |
| pending | 10 | 8 |

中文解释：原来的“预取量减半”在当前修复后已大幅缓解。与同 binary 的 PDIP 相比，buffered accepted 低 9.398%，IPC 低 0.685%；相较历史 commit-only smoke 的 buffered accepted 49,143，当前为 98,524。历史比较只说明修复前后诊断趋势，正式对照使用本次同时重跑的两臂。

当前差异不再表现为训练量不足：buffered finalizedFECs 44,857、trainingEvents 3,107，高于 PDIP 38,880、1,781；predictorHits 也更多。候选翻译增至 2,568,168，但 droppedCacheSnoop 增至 2,379,525，最终 PFQ 入队反而从 198,092 降到 156,174。`translationComplete()` 会对 cache/MSHR 等 snoop 命中的候选提前过滤；preQueueDropped 还包括翻译失败、取消等情况，不能全部归为一种原因。accepted 后 timelyUseful 较少、unused 较多，与本次 IPC 略降同时出现；尚未通过事件级对齐证明其各自造成多少周期损失。

实现语义：只在 redirecting branch commit 时入 6-entry buffer；source FTQ lookup 仅诊断；FTQ insert 查表保持当前 FTQ cache line。refill 以 commitTick 选择一个历史 trigger；没有选择结果时用 FTQ 保存的 committed trigger / last-taken，fallback key 不再被 unified FTQ key 覆盖。buffer 保存多条候选，但每个 FEC 仍只选一个 trigger 训练，因此 predictor 内容不构成 baseline 的严格集合包含，不能据 buffer 容量推出性能单调提升。

验证限制：这只是 Twitter SimPoint 3 的 10M short test，无独立 warmup，无 suite aggregate/GeoMean，无通用性能结论；未启动任何正式矩阵。


归档位置：`/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541`。上面的 launch argv/provenance 保留实际运行时 06_running 路径。当前分析重放：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541`。当前完成检查：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541 # archive completion and closure checks`。
