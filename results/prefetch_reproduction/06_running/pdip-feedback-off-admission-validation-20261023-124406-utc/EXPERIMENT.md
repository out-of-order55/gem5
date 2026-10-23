# Experiment record

## Identity and timing
- Experiment ID: pdip-feedback-off-admission-validation-20261023-124406-utc
- Status: complete
- Purpose: 关闭虚拟化PDIP运行时置信度反馈；取消retry非空即拒绝新查询的条件。
- Hypothesis or question: virtual反馈计数归零且不因反馈分配本地；训练重试不阻断空闲pending槽位，64key/64waiter限制保持。
- Start time (ISO 8601 with timezone): 2026-10-23T12:49:18.605854+00:00
- End time (ISO 8601 with timezone): 2026-10-23T12:52:14.679005+00:00
- Replacement experiment, if rejected: 不适用

## Source and binary
- Repository branch: pdip
- Source commit: 1957770e490c4b6f08ca2ad0c030fc3c12d45d31，加当前工作区依赖与本轮patch；保留原索引。
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/binary/gem5.fast
- Binary SHA256: a93da8c65d2d069e094c26db8384d019a9fa2ba48084edfa1188053c3aba60a6
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/configuration/svr-simpoint-run-x86.py；virtual512项/普通4096项、40KiB backing、BTB8192；virtual target_encoding_usefulness_feedback=false；普通沿用true；保留编码/训练/置信度选择规则。

## Scope and launch
- Workload/SimPoint list: noop SID0、smallbank SID1，各普通/virtual，4组正确性短测。沿用quick checkpoint，不重新hash外部disk/checkpoint。
- Warmup instructions: 无正式warmup。
- Measurement instructions: 无正式ROI；--test-insts 1000000。
- Per-workload timeout: FS180s；fixture编译120s/执行60s。
- Concurrency: FS4；构建-j16。
- Launch command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc --instructions 1000000`

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| targetEncodingConfidenceIncrements/Decrements/Invalidations | core1 L1I PDIP prefetchers1 | 最后完整stats block | runtime反馈修改 | virtual全0；普通保留原行为 |
| virtualMetadata.staleFeedback | 同上 | 同上 | 过期反馈 | virtual=0 |
| directResponses/Hits/Misses/Issued/Packets/Fills | 同上virtualMetadata | 同上 | 直接查询及L1I预取 | responses=hits+misses，hits=issued+squashed+contextChanged，virtual packets/fills>0 |
| retryAtReset/Enqueued/Dequeued/AtDump | 同上virtualMetadata | 同上 | 重试收支 | reset+enqueued=dequeued+dump |
| fillRequests/earlyHits | 同上virtualMetadata | 同上 | 旧fill自动回填 | 全0 |
| reads/hits/misses | core1 L2 pdipMetadata | 同上 | backing读收支 | reads=hits+misses |

### Smoke validation
- Smoke command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_repair.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/admission-fixture`；`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_feedback_disabled.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/feedback-fixture`；FS命令见上。
- Expected completion marker: 29项metadata定向case、5项feedback/policy case；4组end of short instruction test且exit0。
- Expected values, bounds, or closure relations: 新key有空闲槽位可进入，64key满则拒绝，同key可合并；训练恰好应用一次；关闭反馈不restore/dirty/confidence修改；ASan/UBSan无报错。
- Smoke result and evidence: build.log构建成功；29项metadata和5项反馈检查通过；FS4/4与统计闭合验收通过，无残留。

## Formal acceptance gate
- Required completion marker for every workload: end of short instruction test，正确性测试，非正式SimPoint ROI。
- Required nonempty files: 每组gem5.log/stats.txt/config.json/exit.json；两fixture及FS/stat-validation的validation.json。
- Required database integrity checks: 不产生数据库。
- Required residual-process check: 与本目录相关的runner/gem5残留为0。
- Required completed/total count: FS4/4；29+5定向检查。

## Analysis and outputs
- Completion-check command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc --instructions 1000000 --validate-only`
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_stats.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/fs-smoke --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-feedback-off-admission-validation-20261023-124406-utc/stat-validation --expect-no-refill --expect-virtual-feedback-disabled`
- Figure command: 上述验证脚本生成CSV及PNG/PDF。
- Expected per-workload tables/figures: fs-smoke/smoke.csv、stat-validation/counters.csv和对应PNG/PDF；admission-fixture/cases.csv。
- Normalization and GeoMean rule: 功能测试及事件计数，不提供IPC归一化/GeoMean。
- Known limitations and unknown_or_overlap cases: 未解决反馈版本身份，只暂时关闭；仍保留编码和训练路径中的confidence；仍非exclusive，无界retry和L2普通请求绝对优先未改；本轮无性能因果结论。

## Final result
- Final status: complete，功能验证通过。
- Completed/total: 定向34/34，FS4/4。
- Failed or retried workloads: 0；测试脚本初版转义语法错误已修复后通过。
- Evidence links: build.log、admission-fixture/validation.json、feedback-fixture/validation.json。
- Interpretation: 限定本轮改动为反馈开关与lookup准入。
- Causal/performance claims and limits: 无正式测量，不判断IPC变化。

验收：validation-summary.json；4/4唯一完成标记与exit0；virtual反馈相关计数全0；无DB、无残留、失败/超时/重跑均0。保留绝对冻结路径，本目录不可复用启动。本轮生产代码已在工作区修改；独立提交task-only patch、验证脚本和小型证据，避免夹带原有暂存虚拟化实现。
