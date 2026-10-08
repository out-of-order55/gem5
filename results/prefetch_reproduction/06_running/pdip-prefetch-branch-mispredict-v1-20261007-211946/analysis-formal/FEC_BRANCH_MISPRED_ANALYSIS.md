# PDIP FEC 行 Branch Mispred 分析

- 范围：11/11 固定 workload/SimPoint，10M warmup + 100M measurement，formal SQL-off。
- 归因集合：动态 control instruction 在真实 PDIP L1I refill residency 中被取指，并最终 commit；PDIP 选中但已经在 L1I 的行不计入。
- `BaseFec` 是 `targetOffset=0`；`Successor1..3` 对应 mask successor，`Successor4Plus` 是统计中的 offset 4 及以上桶。
- 统计对象：`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`；所有 mispred 只在 commit 路径计数，已通过 per-workload offset/type/cause closure。

- 逐 workload 图：[`mispredict-by-offset.png`](mispredict-by-offset.png) 和 [`mispredict-rate.png`](mispredict-rate.png)；原始明细见 `pdip-prefetch-branch-mispredict.csv`。

## 覆盖范围与预热收益边界

本轮 11 个 workload 的 measurement 共提交 `1,100,000,029` 条指令。PDIP-filled FEC 行中最终提交的 control instruction 为 `18,885,032`，只占总提交指令的 `1.717%`；其中 FEC 行 mispred 为 `4,067,071`，只占总提交指令的 `0.370%`。这些 FEC 行 mispred 占 core 总 branch mispred 的 `10.65%`。`9,898,382` 个 `pdipPrefetchFilledLines` 是 residency 数量，不能直接当作指令覆盖率，因为一条 cache line 可以供多个普通指令和 control instruction 使用。

因此当前数据支持的结论是：FEC 行对 branch-prediction 侧的直接覆盖范围较小，不能显示出明显的整体预测收益。它不能单独证明 L1I 预热收益很小，因为预热可能减少普通指令的取指等待或 frontend stall，而这些效果不会反映在 branch mispred 计数中。

仅作周期敏感性参考，若假设每个 FEC-line mispred 都能完全消除，则在累计 `1,959,694,239` cycles 上，假设每次 mispred 代价为 10 cycles 时的理想 speedup 为约 `2.119%`；只消除 `DirectionMispredict` 时约 `0.129%`，只消除 `BtbTargetMiss` 时约 `0.799%`。这些是反事实上限模型，不是实测收益，且没有计入修复机制的额外开销或重叠。

要判断真实的 FEC 预热收益，仍需同 binary、同 workload/SimPoint、同 warmup/measurement 的 PDIP-disabled matched baseline，对比 L1I demand miss/refill、frontend stall cycles、总 cycles 和 IPC。当前 formal 只有 PDIP treatment，不能发布预热 speedup 或因果结论。

## Pooled 结果

11 个 measurement 共观察到 `9,898,382` 个 PDIP-filled line residency、`18,885,032` 个 FEC 行 control commits，其中正确预测 `14,817,961`，mispred `4,067,071`，总体 mispred rate 为 `21.536%`。
Base 行贡献 `12,270,127` 个 commits 和 `2,654,678` 个 mispred；mask successor 合计 `6,614,905` / `1,412,393`。两者 rate 分别为 `21.635%` 和 `21.352%`，总体上非常接近。

### Offset

| offset | commits | mispred | mispred rate | commit share | mispred share |
|---|---:|---:|---:|---:|---:|
| BaseFec | 12,270,127 | 2,654,678 | 21.635% | 64.973% | 65.272% |
| Successor1 | 4,121,425 | 840,749 | 20.399% | 21.824% | 20.672% |
| Successor2 | 1,584,731 | 354,640 | 22.379% | 8.391% | 8.720% |
| Successor3 | 642,883 | 145,814 | 22.681% | 3.404% | 3.585% |
| Successor4Plus | 265,866 | 71,190 | 26.777% | 1.408% | 1.750% |

`Successor4Plus` 的 rate 最高，但只占 `1.408%` 的 commits；不能根据它的高 rate 推断整体 mask 行是主要问题。Base 行占约 `65.273%` 的 commits，也占约 `65.273%` 的 mispred，说明 pooled 计数主要由 base 行的暴露量决定。

### Branch type

| branch type | mispred | mispred share |
|---|---:|---:|
| NoBranch | 10,742 | 0.264% |
| DirectCond | 1,061,563 | 26.101% |
| DirectUncond | 119,297 | 2.933% |
| IndirectCond | 0 | 0.000% |
| IndirectUncond | 51,377 | 1.263% |
| CallDirect | 308,799 | 7.593% |
| CallIndirect | 17,121 | 0.421% |
| Return | 2,498,172 | 61.424% |

Return 和 DirectCond 合计 `3,559,735` 个 mispred，占 `87.526%`；因此当前 FEC 行 mispred 主要由 return/conditional control 构成，而不是 indirect conditional。`IndirectCond` 在 11 个 workload 中为 0。

### Mispredict cause

| cause | mispred | mispred share |
|---|---:|---:|
| NoControlFlow | 0 | 0.000% |
| LastTaken | 0 | 0.000% |
| Resteer | 2,260,341 | 55.577% |
| DirectionMispredict | 253,123 | 6.224% |
| BtbTargetMiss | 1,553,607 | 38.200% |

`Resteer` 是最大桶（`55.577%`），`BtbTargetMiss` 为 `38.200%`，`DirectionMispredict` 仅 `6.224%`。这里的 `Resteer` 是 `classifyMispredict()` 在没有方向错误且不满足 primary BTB miss 条件时的剩余控制流重定向类别；它不是一个已经证明的单一硬件根因。

## Per-workload

| workload | IPC | FEC commits | mispred | rate | base mispred share | dominant type | dominant cause |
|---|---:|---:|---:|---:|---:|---|---|
| tomcat.dacapo-new | 0.802586 | 274,052 | 87,540 | 31.943% | 93.279% | Return | Resteer |
| verilator | 0.962929 | 266,206 | 62,456 | 23.462% | 30.047% | DirectCond | DirectionMispredict |
| benchbase-noop | 0.359289 | 3,484,124 | 810,819 | 23.272% | 63.805% | Return | Resteer |
| benchbase-smallbank | 0.364894 | 4,020,163 | 922,383 | 22.944% | 63.846% | Return | BtbTargetMiss |
| benchbase-tatp | 0.392812 | 3,798,806 | 838,333 | 22.068% | 61.126% | Return | Resteer |
| benchbase-sibench | 0.419597 | 3,133,204 | 672,879 | 21.476% | 62.521% | Return | Resteer |
| benchbase-ycsb | 0.788377 | 783,098 | 155,342 | 19.837% | 78.236% | Return | Resteer |
| kafka.final | 0.730906 | 338,197 | 62,778 | 18.563% | 91.140% | Return | Resteer |
| benchbase-twitter | 0.741421 | 757,621 | 138,886 | 18.332% | 55.692% | Return | Resteer |
| benchbase-voter | 0.604272 | 1,312,376 | 231,289 | 17.624% | 78.590% | Return | Resteer |
| benchbase-tpcc2.no_security_features | 0.820038 | 717,185 | 84,366 | 11.763% | 91.271% | Return | Resteer |

## 结论

- 最高 FEC 行 mispred rate 是 `tomcat.dacapo-new`（`31.943%`），最低是 `benchbase-tpcc2.no_security_features`（`11.763%`），约 `2.72x`。
- Base 与 mask successor 的 pooled mispred rate 几乎相同（约 `21.64%` vs `21.35%`）；当前数据更支持“不同 workload 的 branch mix / prediction context 不同”，不支持简单归因于 mask successor 行。
- tomcat 的高 rate 主要来自 Return + Resteer；verilator 则由 Successor3 暴露量和 DirectionMispredict 占比较高。这个差异说明需要保留 offset、branch type、cause 三个维度，不能只看一个总 rate。
- FEC 行 mispred count 与 IPC 的关系不能直接解释：所有 workload 的 measurement 指令数近似相同，raw count 主要受 branch density 和 PDIP 行暴露量影响；本轮没有 PDIP-disabled matched baseline，因此没有性能差值或因果结论。

## 验证与限制

- closure：offset/type/cause 各自求和等于 scalar mispred；`correct + mispred = commits`；PDIP mispred 不超过 core total branch mispred。校验状态：`valid`。
- formal SQL-off 没有逐事件 SQLite；本报告基于最终 measurement stats block。SQL-on 只用于 smoke closure，不与 formal 数值混合。
- cause 分类来自 `classifyMispredict()`：方向错误、primary BTB target miss 和剩余 resteer 的边界是实现定义，不能直接当作完整微架构因果分解。
