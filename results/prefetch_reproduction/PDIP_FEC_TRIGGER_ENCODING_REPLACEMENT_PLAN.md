# PDIP：FEC、trigger、target 编码与替换的研究方案

制定时间：2026-10-05，Asia/Shanghai。

文档类型：已有证据核对与后续研究安排。

整理时仓库分支：`pdip`；HEAD：`e5882a3c4ed2e8795bc6f2775a1a4c30b3c0bce5`。

本文保存本轮讨论的三项判断及其验证方案。实验的正式运行记录和最终结果仍统一维护在 [EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md)；本文件中的候选设计与已验证结果分开表述。

## 1. 三项判断的修订表述

### 1.1 FEC stall 与控制流及 I-cache 不驻留密切相关

FEC stall 的直接条件主要是目标 I-cache line 不驻留，需要等待 refill。约 80% 的数字可以作为特定控制窗口下的关联覆盖率，不能写成“80% 的 stall 已被证明由控制流改变唯一造成”。

已完成的 **strict N=8 互斥控制窗口**分析中，控制窗口关联的 stall-cycle Aggregate share 为 passive **79.283%**、active **78.870%**。N 按正确路径动态 64-byte line segments 计数，目标 segment=1；local 建立后关闭旧 global，local 超出窗口时不能回落到旧 global。

| Arm | call/return 窗口 | local 窗口 | 窗口外 | window association unknown |
| --- | ---: | ---: | ---: | ---: |
| passive | 50.148% | 29.135% | 0.396% | 20.321% |
| active | 50.033% | 28.837% | 0.426% | 20.704% |

这里 unknown 来自旧 trace 不能区分部分方向恢复事件的实际 T/NT，不能填成零。控制窗口覆盖了约 90.2% 的 demand requests，故高 stall 覆盖率本身不能证明窗口内 miss 风险更高；必须保留请求分母与 miss rate。控制流窗口也包含预测成功的路径选择，不等于分支预测错误。

另一组 **v2 upstream attribution**采用控制流完整时间链的优先级归因，得到 passive/active 的 control-flow stall-cycle share 为 **39.506% / 39.573%**。active 的其余分量为 prefetch **26.764%**、ITLB residency **2.146%**、unknown/overlap **31.517%**。完整控制流链中，目标行在 redirect 前或同 tick 已被淘汰，覆盖该链 stall cycles 的 **99.726% / 99.715%**。

同一 coarse-cause active 数据的 L1-I miss blocking 为 **95.678% stall cycles**，L1-I refill service 为 **80.980% events / 87.809% stall cycles**。这些数字分别回答阻塞条件、服务路径和时间链归因；它们与控制窗口分析的样本、分母不同，不能混合成一套因果分解。

**保留结论：**控制流把执行带到不驻留目标，是重要的 FEC 研究方向；应研究如何在目标 demand 前准备代码行。大量目标行在 redirect 前已经被淘汰，这不支持“redirect 本身淘汰了代码行”。cold state 在本文中指“不驻留/已淘汰”，不等同于严格的首次访问 compulsory miss。

证据及逐 workload 数值：

- [Strict/recorded 窗口原始计数与分母](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/scope-by-workload.csv)、[重建能力边界](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/reconstruction-audit.csv)。
- [Upstream attribution 汇总](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-summary.csv)、[逐 workload attribution](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-workload.csv)。
- [淘汰与 redirect 时间关系](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-control-flow-eviction-timeline.csv)、[blocking condition](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-blocking-condition.csv)、[service path](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-service-path.csv)。

### 1.2 当前 trigger 需要修订身份、上下文和可用时刻

Legacy PDIP 的 `state.trigger` 来自 resteer 窗口或最近的 `lastTakenBranches`；当前 FTQ lookup 则单独由 exit-branch/end/start block 计算。issue 使用 lookup，training 使用 `state.trigger`。该规则是时间邻近代理，并没有直接表达一个统一的当前 CFI successor/path-selection 事件。

已完成的七种 key held-out replay 使用每个 workload 前 70% event 训练、后 30% 测试，目标 label 不进入 key。11 workload 合并结果如下：

| Key | 定义 | 可预测 coverage | 有预测时 Top-1 | 全事件 Top-1 | 全事件 proxy-timely Top-1 | stall-weighted proxy-timely |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| T0 | trigger | 40.36% | 51.87% | 20.93% | 8.61% | 3.56% |
| T1 | trigger + CFI type + predicted successor | 38.71% | 82.06% | 31.77% | 16.17% | 8.07% |
| T2 | T1 + previous CFI 1 | 37.18% | 89.81% | 33.39% | 17.76% | 8.97% |
| T3 | T2 + previous CFI 2 | 36.27% | 89.94% | 32.62% | 17.37% | 8.77% |

该 replay 中 T1b（只加入 predicted successor）几乎解释了 T1 的全部离线改善。T2 增量有限；T3 虽进一步降低 entropy，却损失 coverage 和全事件及时覆盖，不支持无条件增加历史。

修复 refill probe 后，另一项在线更新历史的 exact-trigger shadow baseline 得到 coverage **99.42%**、有预测时 Top-1 **55.33%**、Top-1-or-Top-2 **76.14%**、timing coverage **91.05%**、以 predicted events 为分母的 proxy-timely Top-1 **15.65%**、stall-weighted proxy-timely **6.93%**。它与上述冻结训练集的 held-out replay 协议不同，不能横向混用 coverage。

Shadow 的 timing 判定是 `miss_tick - ftq_insert_tick >= refill_tick - miss_tick`。FTQ insert 是 proxy，passive run 没有真实预取 issue/arrival；剩余 8.95% timing unavailable 主要没有匹配 refill，不能直接算成 trigger late。

**2026-10-05 更新：**七种 key 加独立 legacy control 的正式 active 矩阵已完成 **88/88**，采用 10M warmup + 100M measurement。本轮复核到 88 个 completion marker 与 88 份非空 stats，完成记录给出无残留进程。下表是相对该矩阵自身 matched baseline 的实际 IPC 比，不能与旧 screening 的 SimPoint-0 数字拼接。

| Workload | T0 IPC 比 | T1 IPC 比 | T2 IPC 比 | T3 IPC 比 |
| --- | ---: | ---: | ---: | ---: |
| verilator | 0.999165 | 0.995808 | 0.996682 | 0.995373 |
| kafka.final | 1.044525 | 1.106850 | 1.063994 | 1.000460 |
| benchbase-tpcc2.no_security_features | 0.987052 | 0.987514 | 1.033290 | 0.996296 |
| tomcat.dacapo-new | 1.001612 | 1.003337 | 1.000865 | 1.005874 |
| benchbase-ycsb | 1.024885 | 1.019377 | 1.019180 | 0.987599 |
| benchbase-twitter | 1.001937 | 1.013904 | 1.002960 | 0.995537 |
| benchbase-voter | 1.009870 | 1.008947 | 1.010332 | 0.996006 |
| benchbase-smallbank | 0.991537 | 0.990325 | 0.998012 | 0.992142 |
| benchbase-tatp | 1.002242 | 1.005604 | 1.003625 | 1.020927 |
| benchbase-sibench | 0.983919 | 1.026558 | 1.010830 | 1.035261 |
| benchbase-noop | 0.988442 | 0.992488 | 0.995809 | 0.993415 |
| GeoMean | 1.003054 | 1.013226 | 1.012142 | 1.001627 |

**保留结论：**T1 已有单 SimPoint 正式在线性能支持，作为下一阶段优先候选；T2 为对照，T3 不优先。T1 仍存在 workload 退化，且该实验没有重复运行或完整请求级 timely/useful 证据，因此不能声称所有 workload 获益，也不能把 IPC 变化直接归因于更早到达。离线 T1b 的改善不能替代在线 T1 type+successor 的联合结果。

证据及完整逐 workload 数值：

- [七种 key replay](06_running/insight1-trigger-key-ablation-v1-20261003-202503/analysis-formal/trigger-key-ablation-summary.csv)。
- [Refill-fixed exact-trigger shadow](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/trigger-prediction-summary.csv)。
- [正式 active 实验记录](03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/EXPERIMENT.md)、[完成记录](03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/formal-complete.json)、[全部 key IPC/FEC 对照](03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-comparison.csv)、[原始 counter](03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/analysis/active-seven-key-per-workload.csv)。

### 1.3 Target 表达、共享与替换存在不同层次的问题

完整 11-workload refill-fixed passive 数据中，47,206 个 trigger key 有 27,804 个对应多个 target（**58.90%**）；62,409 个 physical target line 有 29,856 个对应多个 trigger（**47.84%**）。Relation frequency <=16 的 125,944 条关系中，59,753 条落在 target line frequency >=17 的行上（**47.44%**）。对象按 workload/SimPoint 作用域统计。

这些现象支持两类结构诊断：单 trigger 多 target 的 context aliasing/target ambiguity 候选，以及多 trigger 单 target 的 target fragmentation 候选。Fan-out 可以包含同一路径上多个合法预取目标，fan-in 可以包含合法 join target；两者本身不能证明错误关联或可无损合并。

| 实验 | 已测结果 | 支持的判断与限制 |
| --- | --- | --- |
| Query-relative XOR，11 workload | IPC GeoMean 1.011647x；FEC stall 比 GeoMean 1.159578x；translation 329,665,812 次，success 324,648,887 次（98.478%），failure 5,016,921 次；payload victim eviction 34,086 次 | 编码可运行、可增加 row 内 target 表达能力；没有同时改善全部 FEC 指标，不能证明收益单独来自 encoding，也不能解决跨 trigger sharing |
| Target dictionary quick，11 workload | IPC GeoMean 0.994170x；FEC stall 总数比 1.035114x；set-full 63.965%；peak occupancy 94.434%；最终 live duplicate references 加总 4,580，最大单 target 引用 trigger 数 24 | 共享发生，但 dictionary 容量和 set-full 处理有压力；当前实现可能先覆盖 victim 再插入失败，留下无有效 target 的 row |
| Bare/Bloom 1024-entry replacement shadow，各 11 workload | victim 仅有 1–4 次 event 的比例 95.46% / 95.12%，后续 reuse 80.98% / 84.28%；dead insertion 7.46% / 11.05% | 低 event count 不等于无后续价值；reuse/lookup 不等于 demand-useful，不能凭此直接选择 utility policy |
| Admission shadow，11 workload | 16,483 次 confirmed allocation 中 12,203 次 replacement（74.03%）；643 次在首次 lookup 前淘汰 | 存在 row 压力和分配后尚未使用就淘汰的损失，需要关联具体 victim targets 与后续 demand |

**保留结论：**需要分别解决 trigger 消歧、row 内 payload 容量、跨 row target sharing、row/target 回收与发射选择。当前 active lifecycle 缺少被淘汰 row 的完整 target 列表，尚不能严格证明“低频 target 引用导致高价值 target displacement”。既有 position-explicit-1target 同时改变 position key 和每 row target 数，其结果不能单独判断 position 是否有效。

证据及逐 workload 数值：

- [完整 11-workload fan-in/fan-out](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/trigger-fan-in-fan-out-summary.csv)、[低频 relation 与高频 target](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/low-frequency-relation-recurrent-target-summary.csv)。不使用 `analysis-completed-9` 的部分结果。
- [Query-XOR 汇总](06_running/pdip-query-xor-targets-v1/query-xor-targets-summary.csv)、[逐 workload](06_running/pdip-query-xor-targets-v1/query-xor-targets-per-workload.csv)。
- [Dictionary 汇总](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-summary.csv)、[逐 workload](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-per-workload.csv)。
- [Replacement shadow](02_final_pdip_bloom/pdip-replacement-1024-breakdown.csv)、[逐 workload](02_final_pdip_bloom/pdip-replacement-1024-per-workload.csv)。
- [Admission 原始统计](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/admission-summary.csv)、[逐 workload lifetime](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/admission-lifetime-by-workload.csv)。

## 2. 方案 A：把控制窗口关联补成逐事件机制证据

目标：区分“控制流选择了不驻留路径”“先前容量/冲突淘汰”“预取太晚/已被淘汰”与其他重叠因素。

复用既有正确路径动态 ID 和 cache 生命周期，以实际 L1-I demand requests/misses 为主统计，FEC events/stall 为辅助成本；分别记录 call、return、local 的互斥窗口及 unknown。分析 N=2/4/8 的敏感性，逐 workload 同时报窗口内外 requests、misses、miss rate、stall cycles 和覆盖率。

重点补齐联合链：`前次 resident/fill -> 使用 -> eviction -> CFI path selection/redirect -> target demand -> refill -> stall 结束`。标明 eviction 发生在控制事件之前还是之后，逐事件同时保存前次驻留 uses、reuse distance、当前 prefetch 状态，而不是用多个独立 marginal 拼出因果。

验收：窗口范围闭合、正确路径请求分母闭合、unknown 保留；缺失实际 T/NT 或 eviction evidence 的样本不能补推为已确认根因。被动时间链用于机制判断；真实 cycle reduction 由 active intervention 测量。

## 3. 方案 B：以统一 path-selection 身份验证 trigger

目标：先稳定定义“何时用什么在线信息预测哪些未来 demand lines”，再优化表结构。

优先复用正式 active T1 的统一 lookup/training key；核验同一个动态 CFI 的 PC、type、predicted successor 在 prediction 时冻结并传递，不能在 training 时换成未来 resolved successor。以 thread/address space/code version 区分统计身份；target 使用 VA identity，PA 用于 cache residency 与请求生命周期。

后续比较：legacy、已验证 T1、bounded T2，以及必要的字段单独消融 T1a/T1b。T3 保留已有对照，不作为默认增强。将 FPST 定义为前端首次选择预测 successor path 的在线事件，明确该时刻与旧 FTQ-insert proxy 的区别；lookahead 目标窗口与标签定义在新实验前冻结。

需要测量：

- Key/metadata 首次可用 tick、lookup tick、target selected tick、translation start/end、issue、fill、first correct-path demand、eviction、resolve/commit。
- Held-out accuracy、no-prediction、wrong target、coverage、lead-time 与实际 service latency。
- 请求级 timely/late/unused/pending，以及真实 cycles、IPC、L1-I misses、FEC stall、带宽和 replacement；FDIP-only、组合中的 FDIP、PDIP-own 及 combined 流量分别报告。

验收：无 future/oracle 字段进入在线 key；lookup/train 使用同一冻结身份；新及时率基于真实 issue/arrival/demand。正式 T1 的约 1.32% IPC GeoMean 是已有特定配置结果，不能预先赋给新 FPST 时机设计。

## 4. 方案 C：隔离 target encoding 与 branch position

目标：在 trigger 与 issue 规则冻结后，测清 row payload 限制、编码淘汰与翻译损失。

第一轮固定 T1 或明确的 legacy control，只比较 direct encoding 与 query-relative XOR；先保持 row 数、tag、training、confidence 和 issue 一致，并完整报告逻辑存储。若进一步比较相同面积预算，则另建预算归一化实验，不能把“相同 row 数”和“相同存储预算”混为一组控制条件。

记录每个 row 的 code width、可保存 base 数、base/mask selection、overflow/re-encode、payload victim targets、translation success/failure、最终需求匹配与 outcome。增加 mask bit 后必须报告实际需求覆盖与无用流量，不能只看候选数量。

Branch position 使用 `block/position × 1/2 targets` 的 2×2 消融；position-missing fallback 单列。旧 position-explicit-1target 联合实验仅提供背景，不用于单变量因果结论。

验收：同一编码选出的目标与原始 VA metadata 一致，跨行/地址空间/代码版本行为明确；encoding 成功、translation 成功和 useful 是三个独立事件。

## 5. 方案 D：独立验证跨 trigger target sharing

目标：确认当前重复引用中哪些能共享，以及共享是否减少真实 live storage 和回收损失。

比较固定 trigger 下的原始 trigger-centric 表、离线 sharing oracle 和最小在线 dictionary。Oracle 只用于容量诊断，不能作为在线性能。Dictionary/index/tag/refcount/mask/confidence/替换元数据全部计入存储；同 row 数与同存储预算的实验分开。

先修复 set-full 的分配顺序：在破坏旧 row 前确认新 target/ref 的分配可完成，或提供可验证的回滚；不能在分配失败后留下由旧 victim 覆盖形成的空 row。容量、associativity/indexing 和引用保护策略分别消融。

补齐 row generation、victim row 的全部 target references、每个 target 的 VA/PA generation、refcount、release 和后续 demand。报告 live unique targets、duplicate references、set-full、空 row、replacement、missed opportunity 和真实 outcome。

验收：所有 live references 都指向有效且版本一致的 target；refcount 与实际引用相符；set-full/失败路径闭合。只有共享在完整 active 运行中降低存储/替换压力并保持有效覆盖，才进入组合设计。

## 6. 方案 E：把 replacement 与 confidence feedback 分开

目标：判定丢失收益来自 victim 选择、confidence 语义还是 trigger/issue，而不是只按 event count 淘汰。

保持 trigger、encoding、row/target 容量、training 与 issue 规则一致，做以下 2×2：

| | 旧 correlation confidence | 请求 outcome feedback |
| --- | --- | --- |
| NRU replacement | R0 | R1 |
| 明确冻结的 utility replacement | R2 | R3 |

Utility 候选可参考 timely demand use、复用间隔和 exposed cost，但定义必须在运行前冻结；不能把 lookup hit 自动当作 demand benefit，也不能把 stale 或尚未结算的请求默认计为 unused。

每次 allocation/eviction 保存 generation ID、全部 victim targets、首次 lookup/issue 时刻、event count、age/gap、后续 reuse/reinsert、真实需求 outcome 和因替换失去的机会。区分 row replacement 与 row 内 target replacement。

验收：分别核对 allocation、first lookup、eviction、pending 的生命周期闭合；tracked request 的互斥终态与 pending 闭合。Late 与后续 useful/unused 可能重叠，必须明确交叉维度或定义互斥结果，不能直接相加。R2 对 R0、R3 对 R1 才检验固定 feedback 下的 replacement 改善。

## 7. 配套：在线 ideal FEC-BTB 测真实性能上界

此实验回答 metadata 信息缺失的上界，与 trigger/target 编码实验独立。复用已冻结 baseline，只新增 ideal arm，不读取 baseline 动态序列，也不强制方向 replay。

PDIP 选择 FEC base/mask VA line 时在线建立无限容量、零查询延迟侧表；正常主 BTB、victim BTB 均 miss 后才恢复 direct conditional/jump/call metadata，随后继续正常方向预测。Indirect/return 不虚构动态 target。条件历史只用已提交实际方向更新，cold/history-T/history-NT 用于分类，不把所有条件分支强制设为 taken。

以 thread/address space、FTQ ID、source VA line、visit ID 定义动态 FEC visit；BTB miss visit 去重，BTB miss event 单列，记录 base/mask 来源、真实 demand 关联、metadata-ready/resolve/commit 时刻。要求 `btb_miss_visits <= branch_visits <= fec_visits`、recovered <= metadata hits、条件分类与来源分类闭合，计数使用一致单位。

正式收益仅使用实际 ideal cycles：`speedup = baseline_cycles / ideal_cycles`。`metadata hit + actual taken` 的离线 counterfactual 只描述剩余方向上界，不算正式收益。

整理时 [运行状态](06_running/ideal-fec-btb-v1-20261004-174341/run-status.json) 的更新时间为 `2026-10-05T10:17:57+08:00`，显示完成 0/11、active 11；这是时间快照，后续以正式验收结果为准。配置、binary SHA、smoke、启动与分析命令见 [ideal EXPERIMENT.md](06_running/ideal-fec-btb-v1-20261004-174341/EXPERIMENT.md)。

## 8. 实施顺序、共同控制条件与输出

1. 保留已有正式 baseline/replay/active 数据；优先利用现有 T1 结果检查 workload 差异与请求计数，不重复已完成的同定义矩阵。
2. 完成方案 A/B 的时间链与真实请求 outcome，冻结 trigger/target 语义；ideal FEC-BTB 独立完成其 upper-bound 验收。
3. 在冻结 trigger 下分别做 encoding/position、sharing 和 replacement 的隔离消融。
4. 单项通过后再做组合实验，报告增量贡献；组合收益不能由独立实验比例相乘推导。

正式 workload/SimPoint 固定为：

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

共同对照条件为 10M warmup、100M measurement、主 BTB 8192、PDIP 512 sets ×8 ways、25% training、2 base targets、4 mask bits；CPU、cache、checkpoint 与 SimPoint 配置匹配已有 baseline。容量/编码/position 等被消融参数在对应实验单独列明。后续新实验采用全局最多 11 个 gem5 并发，并在 preflight 记录并发分配；ideal 延用 timeout 86400 秒，其他实验在各自 preflight 中冻结 timeout 与失败规则。已经启动的实验按其冻结记录核验实际调度口径。

每组运行前创建唯一 `06_running/<ID>-<timestamp>/EXPERIMENT.md`，填写实际源码快照、binary path/SHA256、完整命令、统计实例、smoke 与 closure。新 instrumentation 必须先通过 build、directed/短 FS、统计语义与闭合验收，再提交并运行正式矩阵。

Formal 数据只在全部 workload 具有 `end of SimPoint interval`、正确 final measurement stats/config、DB integrity（若产生 DB）、统计闭合且无本组残留进程后聚合。缺失字段保持 invalid/unavailable，不能当零；partial 数据只用于状态和逐 workload 诊断。发现统计错误时停止旧组、标 invalid、修复重建，在新目录重跑，不混合前后数据。

输出逐 workload baseline/candidate cycles、IPC、L1-I requests/misses、FEC events/stall、trigger accuracy/timing、target/outcome、traffic、storage/replacement CSV 与图。Raw event/cycle 求和；完整 11-workload 的归一化性能比使用 GeoMean。派生分析脚本放对应 `util/prefetch_reproduction/plots/<category>/`，正式结果与解释写入统一结果日志。

## 9. 各方案的决策出口

| 观察 | 后续决策 |
| --- | --- |
| 控制窗口关联高，但缺少完整 eviction/path/request 联合链 | 保留机制假设，补证据，不升级为唯一根因 |
| 新 trigger 预测更准，但真实 arrival 仍晚 | 优先改 trigger 可用时刻、翻译和 issue 路径 |
| T1 在部分 workload 退化，且 table hit/流量与 IPC 不一致 | 按实际请求 outcome、有限 tag alias、表压力逐项诊断 |
| Encoding 只增加 target 数，却增加 wrong/unused 或 payload eviction | 拒绝单纯增加 row fan-out，检查目标选择与表示边界 |
| Sharing 降低 duplicate references，却没有降低 storage/replacement 或有效覆盖下降 | 不把 sharing 纳入组合设计 |
| 固定 feedback 后 utility replacement 无改善 | 回查 feedback、admission、lookup 和 issue，不能宣称替换有效 |
| Ideal metadata hits 很多，实际 cycles/FEC stall 改善小 | 说明总体性能对该 metadata 干预不敏感；关键路径比例需额外证据 |
| 完整 ideal 运行有可复现收益 | 再验证有限容量、有限 ready 时刻和真实 lookup 延迟的 FEC-BTB |

已有背景设计参见 [研究框架](PDIP_RESEARCH_FRAMEWORK_AND_DESIGN_DIRECTIONS.md)、[Insight 与预实验](PDIP_RESEARCH_INSIGHTS_AND_PREEXPERIMENTS.md)、[Query-relative XOR](PDIP_QUERY_RELATIVE_XOR_DESIGN.md)、[Target dictionary](PDIP_TARGET_DICTIONARY_DESIGN.md)。本文件以逐项验证结果决定方案取舍，不预设三项优化必然叠加获益。
