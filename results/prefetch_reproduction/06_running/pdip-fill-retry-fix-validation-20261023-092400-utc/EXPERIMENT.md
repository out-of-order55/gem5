# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: pdip-fill-retry-fix-validation-20261023-092400-utc
- Status: complete
- Purpose: 修复填入身份、selected update准入丢弃及重复负查询；验证功能与新增统计，不测量性能。
- Hypothesis or question: B填入正确登记B；64key/64waiter/分配反压不丢训练；负缓存不隐藏新记录；重试队列按epoch收支闭合。
- Start time (ISO 8601 with timezone): 2026-10-23T09:23:24+00:00（源码快照；FS短测准备完成 2026-10-23T09:32:07.444926+00:00）
- End time (ISO 8601 with timezone): 2026-10-23T09:39:25.993818+00:00
- Replacement experiment, if rejected: 不适用，旧性能数据仍为旧版本历史测量

## Source and binary

- Repository branch: pdip
- Source commit: 5f1a00b046；原dirty依赖保留，本轮task-only.patch与source-evidence冻结当前实际闭包。
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc/binary/gem5.fast
- Binary SHA256: 56047c152afa91d29597f940c46e45f7b2de21bce4c72c482c32241d2bf10b74
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc/configuration/svr-simpoint-run-x86.py；普通4096项/virtual512项；40KiB backing；BTB8192；同此前冻结配置，quick checkpoint，不重新hash外部disk/checkpoint。

## Scope and launch

- Workload/SimPoint list: noop/SID0、smallbank/SID1，各pdip/virtual-pdip，共4个1M指令FS正确性测试。
- Warmup instructions: 无正式warmup；恢复quick checkpoint后执行短测。
- Measurement instructions: --test-insts 1000000；非1M+10M性能测量。
- Per-workload timeout: 180s（FS）；fixture编译120s/执行60s。
- Concurrency: FS 4；构建-j16；独立fixture并行5，均为测试。
- Launch command: python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc --instructions 1000000

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| negativeHits | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.negativeHits | 最后完整core1短测stats block | 由负缓存回答的恢复操作（可含lookup/update/fill） | virtual>0；普通=0；fixture验证一次重复查询只发1读 |
| lookupDropped | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.lookupDropped | 最后完整core1短测stats block | 恢复准入上限拒绝的lookup回调 | <=requestFull；不等于训练丢弃 |
| retryAtReset | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.retryAtReset | 最后完整core1短测stats block | stats reset时保留的重试更新数量 | 与下三项收支闭合 |
| retryEnqueued | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.retryEnqueued | 最后完整core1短测stats block | 当前stats epoch重试入队次数，含重复排队 | AtReset+Enqueued=Dequeued+AtDump |
| retryDequeued | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.retryDequeued | 最后完整core1短测stats block | 当前stats epoch出队尝试次数 | AtReset+Enqueued=Dequeued+AtDump |
| retryAtDump | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.retryAtDump | 最后完整core1短测stats block | dump时未重试成功的更新数量 | AtReset+Enqueued=Dequeued+AtDump |

### Smoke validation

- Smoke command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_repair.py --out <new-output-directory>；FS命令同上。
- Expected completion marker: fixture18/18 case通过；FS每组end of short instruction test且exit0；无DB。
- Expected values, bounds, or closure relations: 负缓存命中virtual>0/普通=0；retryAtReset+retryEnqueued=retryDequeued+retryAtDump；lookupDropped<=requestFull；pendingAtDump<=64；已有direct响应/outcome和metadata reads=hits+misses闭合；virtual directPackets/Fills>0。
- Smoke result and evidence: 完整最终构建exit0；18case ASan/UBSan、NRU 2热序列+6edge、dirty9case、record169roundtrip/160reject/4096slot/512crossing/6feedback、direct6check全部通过；4/4 FS短测及新增统计验证通过，无残留进程。

## Formal acceptance gate

- Required completion marker for every workload: end of short instruction test；本轮不使用正式ROI marker。
- Required nonempty files: 4组gem5.log/stats.txt/config.json/exit.json，fs-smoke/validation.json及stat-validation/validation.json。
- Required database integrity checks: 不生成DB。
- Required residual-process check: 4组subprocess回收，无本目录相关gem5/runner残留。
- Required completed/total count: 4/4 FS +18/18新定向case及原功能回归。

## Analysis and outputs

- Completion-check command: python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc --instructions 1000000 --validate-only
- Analysis/CSV command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_stats.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc/fs-smoke --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fill-retry-fix-validation-20261023-092400-utc/stat-validation
- Figure command: 两个验证脚本自动生成逐case/逐workload PNG/PDF；复现须使用新输出目录。
- Expected per-workload tables/figures: smoke.csv和stat-validation/counters.csv覆盖4组；repair-final/cases.csv覆盖18case。
- Normalization and GeoMean rule: 正确性测试不做性能归一化/GeoMean。
- Known limitations and `unknown_or_overlap` cases: 更新重试FIFO是无显式容量上限的模拟器重放存储，读队列仍64key、每key64waiter；每周期最多64个重试。负缓存为256key sidecar，未计入原metadata SRAM预算；不能声称等面积硬件实现。未确认IPC因果或收益。

## Final result

- Final status: complete；构建/定向测试/4组FS正确性和统计验证通过，无正式性能测量。
- Completed/total: 4/4 FS；18/18定向通过，失败/重试/超时均0。
- Failed or retried workloads: 目前0；定向retry是被测功能，非workload重跑。
- Evidence links: build-final.log、repair-final/validation.json、replacement/validation.json、feedback/validation.json、record/validation.json、direct/validation.json、fs-smoke/validation.json、stat-validation/validation.json。
- Interpretation: 功能回归与新增统计有效性通过；noop更新重试7入/7出/0残留，smallbank本轮0；负缓存命中两组均非零。
- Causal/performance claims and limits: 无正式性能数据；source eviction仍只清驻留、不写回；L1 metadata替换才写L2。

## Final verification and commit boundary

`validation-summary.json`包含4/4完成、0失败/超时/重跑、source/binary SHA对照和无残留审计。每组唯一end of short instruction test，无DB；原index diff逐字节保持。图片已目视检查。`fs-smoke/EXPERIMENT.md`保留启动时预检文本，最终状态以本文件为准。为保留冻结二进制/配置/argv绝对路径，本目录保留原路径且状态为complete，不得复用启动。

生产三文件依赖原有大量dirty源码，其中pdip_virtual.cc在开始HEAD尚不存在；提交全文件会夹带未验收功能。因此采用本仓库此前修复相同边界：实际源码已修改，独立提交task-only补丁和回归脚本/验证证据，保留原暂存依赖。补丁为`util/prefetch_reproduction/plots/05_smoke_setup/patches/pdip_fill_retry_negative_fix.patch`；反向apply检查通过。此提交不能脱离原dirty依赖声称包含完整虚拟化实现。
