# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: pdip-lookup-no-refill-validation-20261023-115600-utc
- Status: complete
- Purpose: 实现预取查询L1表miss/L2metadata hit直接使用记录，不回填本地表；含writeback旁路和instruction fill边界。
- Hypothesis or question: 纯查询不调用allocateMetadata、不替换本地行；L2记录仍能驱动L1I预取。训练/反馈更新维持现有本地更新语义。
- Start time (ISO 8601 with timezone): 2026-10-23T11:54:53.686170+00:00（初始源码快照）；FS预检完成 2026-10-23T12:21:27.040785+00:00
- End time (ISO 8601 with timezone): 2026-10-23T12:25:20.706872+00:00
- Replacement experiment, if rejected: 不适用

## Source and binary

- Repository branch: pdip
- Source commit: 16aa1b8bf9；实际生产dirty依赖保留并冻结source-evidence；本轮源码改动仅pdip_virtual.cc。
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc/binary/gem5.fast
- Binary SHA256: d9acf5e48050adc7e422e962f36c5aa9d9d112e3221e6d637c93a615d060a8a6
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc/configuration/svr-simpoint-run-x86.py；普通4096项/virtual512项，backing40KiB、BTB8192；沿用quick checkpoint，不重新hash外部disk/checkpoint。

## Scope and launch

- Workload/SimPoint list: noop/SID0、smallbank/SID1，各普通和virtual，共4组FS正确性短测。
- Warmup instructions: 无正式warmup；从quick checkpoint恢复。
- Measurement instructions: --test-insts 1000000；非warmup+ROI性能测量。
- Per-workload timeout: FS180s；fixture编译120s/执行60s。
- Concurrency: FS4；构建-j16。
- Launch command: python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc --instructions 1000000

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| fillRequests/earlyHits | core1 L1I PDIP virtualMetadata | 最后完整短测stats block | 旧fill自动回填及其首次命中 | 四组均0 |
| directResponses/directHits/directMisses | 同上 | 同上 | 异步查询响应 | responses=hits+misses |
| directIssued/directPackets/directFills | 同上 | 同上 | 直接解码并进入L1I | virtual均>0；普通=0 |
| retryAtReset/Enqueued/Dequeued/AtDump | 同上 | 同上 | 更新重试收支 | AtReset+Enqueued=Dequeued+AtDump |
| pdipMetadata.reads/hits/misses | core1 L2 | 同上 | backing读请求收支 | reads=hits+misses |

### Smoke validation

- Smoke command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_repair.py --out <new-output-directory>；FS命令同Launch command。
- Expected completion marker: 26/26定向case，FS四组唯一end of short instruction test且exit0。
- Expected values, bounds, or closure relations: fixture纯查询allocationCalls=0；合并训练允许安装并正确更新；FS fillRequests=earlyHits=0；virtual directIssued/directPackets/directFills>0；普通direct与新增计数全0；metadata reads=hits+misses；direct响应/outcome及retry收支闭合。
- Smoke result and evidence: 完整构建exit0，ASan/UBSan 26case通过；4/4 FS正确性与统计验收通过，无残留。

## Formal acceptance gate

- Required completion marker for every workload: end of short instruction test（正确性测试，不使用正式ROI marker）。
- Required nonempty files: 每组gem5.log/stats.txt/config.json/exit.json；fs-smoke/validation.json、stat-validation/validation.json、no-refill-validation.json。
- Required database integrity checks: 不产生DB。
- Required residual-process check: 测试子进程回收，相关gem5/runner残留为0。
- Required completed/total count: 4/4 FS、26/26定向case。

## Analysis and outputs

- Completion-check command: python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc --instructions 1000000 --validate-only
- Analysis/CSV command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_stats.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc/fs-smoke --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-lookup-no-refill-validation-20261023-115600-utc/stat-validation --expect-no-refill
- Figure command: 上述定向及FS验证脚本自动生成PNG/PDF。
- Expected per-workload tables/figures: fs-smoke/smoke.csv和stat-validation/counters.csv覆盖4组，lookup-fixture/cases.csv覆盖26case。
- Normalization and GeoMean rule: 功能正确性、原始事件计数，不做IPC归一化/GeoMean。
- Known limitations and `unknown_or_overlap` cases: 训练/反馈更新仍可安装本地表项，本轮不实现直接L2训练，也不实现exclusive；继承256key negative sidecar和无显式容量上限retry FIFO。无性能收益结论。

## Final result

- Final status: complete；无正式性能测量。
- Completed/total: 26/26定向；4/4 FS；失败/重跑/超时0。
- Failed or retried workloads: 目前0；无正式测量。
- Evidence links: build.log、lookup-fixture/validation.json、fs-smoke/validation.json、stat-validation/validation.json、validation-summary.json。
- Interpretation: 查询直接解码、不安装本地表；更新语义不变；FS确认真实进入L1I。
- Causal/performance claims and limits: 未重跑1M+10M，不能宣称IPC恢复。

Final verification: validation-summary.json; 4/4 unique correctness markers, exit0, no DB or residual processes; 26 sanitizer cases passed. Figures inspected. Frozen absolute binary/config/argv paths retained; directory complete and must not be reused. Actual source repaired; commit task-only patch and regression evidence to preserve existing dirty prerequisites and index. Training/feedback may still install local rows; no exclusive or direct-L2-training claim.
