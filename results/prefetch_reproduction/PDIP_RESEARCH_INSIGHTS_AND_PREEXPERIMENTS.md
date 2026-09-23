# PDIP 改进方向：研究 Insight 与预实验计划

## 1. 研究目标

本文档不直接提出已经验证的硬件机制，而是把 PDIP 当前暴露出的现象整理成可以被证伪的研究问题，并给出最小化预实验。核心问题是：

> PDIP 是否把 FEC、trigger 和 prefetch outcome 过度简化成了同质事件，从而限制了收益？

这里的目标不是先设计一个更复杂的表，而是沿着 PDIP 的因果链识别错误抽象：

1. FEC event/stall event 的边界和统计单位是否定义正确，关联到该事件的 trigger 是否有因果依据；
2. 哪些事件有可学习性、可挽救的成本是否不同；
3. 裸 PDIP 命中后是否发出预取，以及发出的预取是否有用。

## 2. Insight 1：FEC 事件及其 trigger 归因是否有效

这一 insight 不是单纯统计 FEC 的频次或事件边界，而是检验论文的核心抽象：

> 将“正确路径上的 L1I demand miss，并且观察到 decode stall”定义为 FEC，是否足以代表一次可归因、可挽救的 frontend control-flow stall；与该事件关联的 trigger 是否能解释路径变化，并提供有效预测提前量？

当前定义可能把相关但不同的现象合并在一起：L1I miss 可能只是 stall 的表现，而真正限制前端的原因还可能是 BTB/target miss、错误的 fetch path、FTQ/取指队列断流、iTLB translation、MSHR/带宽竞争、backend/IQ-empty，或多个未完成 miss 的重叠等待。本研究中的“裸 PDIP”指论文基线的 FDIP+PDIP 组合，不叠加 Bloom/confirmation、target dictionary、FEC-BTB 等扩展机制；被动观测关闭的是 PDIP 学习/请求，FDIP 基础取指流仍保留。

因此，Insight 1 要验证的是 **FEC label 的因果充分性、trigger 归因有效性和可挽救性**，而不只是它是否可重复统计。

分析时应分开记录而不是预先混为一谈：

1. `FEC candidate/event`：按当前实现条件检测到的一次候选事件；
2. `FEC stall event`：在明确观察窗口内，有证据表明该事件造成了 frontend/decode stall 或 demand 取指延迟；
3. `FEC identity`：用于跨动态事件判断是否为同一可训练对象的关联键，必须与现有 PDIP 索引、tag、payload 和更新语义对齐；
4. `trainable pattern`：硬件可观测状态下能够区分、可训练且存在未来预测机会的事件模式。

关键问题与预实验判据：

- 当前 FEC 条件对真实 stall 的 precision/coverage 如何？
- 没有 stall 的 candidate 是否仍是潜在风险事件，或属于事件窗口/归因问题？
- 一个 FEC event 的边界和观察窗口如何确定，是否会重复计数或合并独立事件？
- 当前 identity 是否把不同 target/context 错误合并，或把可复用模式拆散？
- 若修改离线分析定义，哪些新增字段是硬件可观测的，哪些只是 oracle 标签？后者只能用于上界/归因，不能假设现有硬件可直接学习。

该 insight 的目标不是先宣称现有定义错误，而是比较 FEC 与其他前端 stall 原因的独立贡献、重叠关系和可挽救上限，并验证关联到 FEC 的 trigger 是否能解释路径变化或取指缺口，判断论文 FEC/trigger 抽象是否充分，还是只覆盖多个 frontend bottleneck 中的一部分。

### 当前 FEC 定义需要验证的问题

当前实现的事实定义是：一个 instruction-cache demand miss 被 FTQ 记录后，只有当该 cache line 上的指令在正确路径退休，并且该 miss 累积了 `decodeStallCycles > 0`，才在 `finalizeFEC()` 中计为 `finalizedFECs`。`highCostCycles` 和 `requireBackendStall` 位于之后的训练 gate，不属于基础 FEC 分类。

这个定义需要针对以下问题进行证伪，而不是直接假定它正确：

| 问题 | 当前可能的偏差 | 需要验证的证据 |
|---|---|---|
| FEC 是否是 stall 根因而非相关标签 | 观察到 miss 不等于该 miss 独自造成 stall | miss 与 BTB/target/FTQ/TLB/MSHR/backend 事件的先后和重叠 |
| FEC 是否覆盖主要 frontend stall | 其他没有 FEC 标签的 starvation 可能占主要比例 | 全部 frontend starvation episode 的原因分解 |
| line event 是否等于 stall episode | 一个连续 starvation 可能涉及多个 line，或一个 line 可能跨多个等待区间 | starvation 区间与关联 line 的 overlap/合并关系 |
| 正确路径退休是否造成选择偏差 | 只有最终退休的 line 才被确认，错误路径或未退休事件被排除 | squash、redirect、未退休 miss 的数量及原因 |
| `decodeStallCycles` 归因是否唯一 | 多个未完成 miss 可能共享或竞争同一段前端等待 | 同一 stall 周期是否被多个 miss 计数 |
| 物理 line identity 是否足够 | 同一 physical line 可能由多个 trigger/target/context 触发 | `(trigger,target,line,context)` fan-in/fan-out |
| FEC 与可学习性是否混淆 | 真实 FEC 不一定有预测提前量或未来复用 | trigger lead、复用间隔、后续可预测机会 |
| 当前定义是否漏掉潜在可学习事件 | 没有 decode stall 的 candidate 可能是预取前瞻风险或事件窗口问题 | candidate 的后续路径、stall 和裸 PDIP provenance |
| FEC cost 是否能代表可挽救收益 | raw decode stall 可能由不可归因的重叠等待组成 | raw/PDIP-exposed/attributable stall 的差异 |

因此，Insight 1 的结论不能只写成“FEC 数量很多/很少”，而应回答：FEC 覆盖了多少 frontend stall；其中多少是 FEC 独立造成的；多少与 BTB、TLB、队列或其他原因重叠；以及 PDIP 理论上最多能挽救多少。如果 FEC 只解释少数 stall，或大部分 FEC stall 与其他瓶颈重叠，那么“优化 FEC”不能直接等价为“优化 frontend”。

### 当前 trigger 归因需要验证的问题

在 FEC event 定义清楚后，再问被关联到该事件的 trigger 是否真的解释了路径变化或取指缺口。当前 trigger 若主要选择最近一次 taken branch、resteer、BTB miss 或满足及时性条件的 CFI，可能存在因果归因偏差。真正造成路径偏离的可能是更早的条件分支、间接跳转、返回，或发生 target/BTB miss 的 CFI。

候选 trigger 的合理性应由动态路径证据检验：

1. trigger 在时间上先于对应的路径偏离、redirect 或 demand 缺口；
2. 其实际方向/target 与预测结果之间的差异能解释后续 fetch path 改变；
3. trigger 到 FEC stall event 的关联在定义明确的时间/指令窗口内稳定；
4. 相较“最近 last-taken branch”，该候选对 FEC event 和成本的解释覆盖更高、误归因更低。

候选标签包括最近一次 taken conditional branch、预测 target 与实际 target 不同的 CFI、BTB/target miss 的 CFI、首次造成预测 path 偏离的 CFI、indirect/return，以及 redirect 到首次 demand miss 之间最近的 CFI。Oracle path/commit 信息可用于离线建立上界标签，但应与硬件可观测的 trigger 特征分开报告。

E0.2 中的 trigger cause、`(trigger,target)` 频次、physical-line fan-in/fan-out 和 stall 分布是必要的关联分析，但它们本身不能证明因果归因。`trigger-misattributed` 只有在动态 path/redirect/target-miss 证据支持时才能标记；Oracle path/commit 信息用于离线上界时，必须和硬件可观测标签分开。该子问题要回答：当前 trigger 是可实现且有预测价值的代理，还是只是在时间上最近但因果上无关的 branch？若归因错误，训练得到的 trigger-target 关联可能没有泛化预测能力。

## 3. Insight 2：FEC 的可学习性和动态成本是否被等价化

只有在 event 和 trigger 的定义可用后，才有意义讨论不同 FEC 是否值得学习、各自能挽救多少 stall。该 insight 不预设所有 one-shot 都不可学习，也不预设所有 recurrent 都可学习，而是区分精确 identity 的复用与模式级泛化。

- `identity-one-shot`：精确 FEC identity 只出现一次，不能依赖该 identity 的直接复用；
- `pattern-recurrent`：精确 identity 只出现一次，但相似模式/context 在其他位置或时间重复，理论上可能泛化；
- `pattern-one-shot`：精确 identity 与可泛化模式均只出现一次，通常没有历史训练和未来复用机会；
- `recurrent identity`：同一 identity 多次出现，但仍需检查 target 稳定性、训练可见性和有效预测窗口，不能自动视作可学习。

对每类事件至少区分：

```text
per_event_cost  = 单次事件平均暴露的 stall
aggregate_cost  = 同一 identity/pattern 累计的暴露 stall
learnable_cost  = 在训练可见性与未来预测机会约束下可覆盖的暴露 stall
```

其中 raw stall 与裸 PDIP intervention 后剩余的 stall 也要分开：

```text
raw_cost     = decode/frontend stall cycles
exposed_cost = 未被裸 PDIP 预取隐藏的 stall cycles
```

频次只是价值分析的一个维度。one-shot 事件要统计其总 stall 贡献和 pattern-level 泛化可能，不能仅因一次出现就直接过滤，也不能仅因 stall 很长就计作可学习收益。recurrent 事件则要比较频次、单次 exposed cost、累计 exposed cost、target/context 稳定性及可预测提前量。例如，高频但每次很短的 FEC 可能累计成本很高；低频 recurrent FEC 可能单次成本很大；最终排序应基于可学习成本和表项资源，而不只是 frequency 或固定 `highCostCycles`。

该 insight 要回答：不同频次与模式类别的 FEC，其单次成本、累计成本和可实现收益是否不同；one-shot stall 中有多少通过共享模式存在训练可能；哪些 recurrent pattern 值得训练或优先保留？

## 4. Insight 3：裸 PDIP 命中后是否发出预取，发出的预取是否有用

PDIP table hit 只说明索引/tag/payload 被匹配，不说明目标指令已经及时到达，也不说明它避免了 FEC stall。需要把 hit 拆成结果分类：

| outcome | 含义 |
|---|---|
| useful/early | 目标 cache line 在 demand 前到达，并减少暴露 stall |
| useful/late | 目标被请求，但到达太晚，仍有部分 stall |
| redundant | 目标已经由 demand 或其他 prefetch 覆盖 |
| wrong-target | payload 命中但目标路径不正确 |
| unused | 预取发出后在观察窗口内没有被使用 |
| no-hit | 没有匹配的 PDIP entry |

需要把**发射决策**与**发射结果**分开：裸 PDIP 在何种 hit、confidence、队列/带宽状态下发请求，是 action；请求是否正确、及时、被 demand 使用并减少暴露 stall，是 outcome。hit 不应直接作为 useful 的代理。

本研究实验范围限定为论文基线 FDIP+PDIP，不叠加其他 PDIP 扩展。因此这里只研究 PDIP 自身在何种 hit、confidence、队列/带宽状态下发射，以及请求是否及时、有用；FDIP 的基础请求流在基线中保持开启。

### 跨 Insight 的机制归因：representation、selection 与 action

target payload 编码、置信度控制、替换策略和裸 PDIP 发射条件不应被当作四个独立的局部优化。它们共同决定一个表项是否值得保留、何时使用以及是否发出 PDIP 请求。

需要区分三个层次：

1. `representation`：payload 能否表达正确 target、距离、类型或上下文；
2. `selection`：多个候选中保留哪一个，是否考虑 cost/reuse/coverage；
3. `action`：命中后是否发射、何时发射，以及如何受裸 PDIP 队列/MSHR 状态约束。

因此，预实验阶段只需回答：错误主要来自 payload 表达能力、entry 被错误替换，还是命中后的 action 决策。只有完成归因后，才有必要提出联合机制。

## 5. 现有实现与 Insight 的归类

下面按当前代码和已完成实验中的实际机制归类。一个实现可以有一个主归属和多个依赖 insight；归类不代表该实现已经验证有效，只表示它主要改变了哪一层行为。

| 现有实现 | 主归属 | 依赖/关联 insight | 当前解释边界 |
|---|---|---|---|
| 正确路径退休的 L1I miss + `decodeStallCycles > 0` 的 FEC 确认 | Insight 1：FEC event validity | Insight 2：cost | 这是 line-level FEC event 定义，不等于独立 stall episode，也不自动等于可训练事件 |
| `highCostCycles`、`requireBackendStall` 训练 gate | Insight 2：learnability/cost | Insight 1：FEC event validity | 只筛选训练样本，不应改变基础 FEC event 的统计分母 |
| `monitor_only`、physical FEC-line recurrence、event-count/gap 统计 | Insight 1：FEC event validity | Insight 2：learnability/cost | 用于观察 FEC 分布和复用，不能直接证明 pattern-level 泛化 |
| resteer/BTB-target-miss trigger | Insight 1：trigger attribution | Insight 1：FEC event validity | 当前 trigger 候选，需与 path divergence/redirect 进行归因对照 |
| `lastTakenBranches` trigger | Insight 1：trigger attribution | Insight 2：learnability | 是时间邻近的代理 trigger，不等于真实造成 FEC 的 CFI |
| timely trigger（按 refill latency 选择历史 FTQ lookup） | Insight 1：trigger attribution | Insight 2、Insight 3 | 优化的是 trigger 的发射时机和 lead time，不自动证明因果归因正确 |
| trigger position（block + branch byte position） | Insight 1：trigger attribution | Insight 3：representation/selection | 解决同一 cache line 内多个 branch 的 key 混合，但会减少可用 lookup 覆盖 |
| query-relative XOR target encoding | Insight 3：representation | Insight 2：wrong/late outcome | 改变 target 表达和 VA->PA 解码路径，不改变 FEC 定义或 trigger 因果 |
| target payload width、target overflow 检查 | Insight 3：representation | Insight 2：wrong-target | 反映编码容量边界；overflow 被抑制不等于目标预测一定正确 |
| 多 target、4-bit contiguous-line mask | Insight 3：representation/action | Insight 2：useful/redundant outcome | 提高一个 trigger 的空间覆盖，也可能增加冗余流量和错误目标数量 |
| per-target confidence、timely/useful 加分、unused 扣分 | Insight 3：action/selection | Insight 2：outcome | 将运行时结果反馈到发射和保留；late/unused 的因果含义仍需单独验证 |
| NRU row replacement | Insight 3：selection | Insight 2：cost/reuse | 是基线替换策略，不使用 FEC cost 或 usefulness 进行选择 |
| `max-confidence`、`max-confidence-coverage`、`sum-confidence` replacement | Insight 3：selection | Insight 2：outcome；Insight 1：reuse | 用 confidence/coverage 近似 entry utility；当前实验不能把 confidence feedback 与 replacement 影响完全分离 |
| target dictionary、XOR index、引用保护 | Insight 3：representation/selection | Insight 1：reuse/fanout | 解决共享 target 的存储与回收；set-full 和高 fan-out 反映容量/selection 问题，不直接证明 FEC 定义错误 |
| PDIP hit 后 target issue、MSHR/queue/cache duplicate 抑制 | Insight 3：action | Insight 2：outcome | 决定是否发射和是否接受请求，需用 early/late/redundant/unused 结果评估 |
| FDIP 与 PDIP 并行发射、PDIP hit 后是否继续 FDIP | 当前实验范围之外 | Insight 3 的后续扩展 | 本轮以论文 FDIP+PDIP 基线为对象，不单独评估 FDIP 的边际收益 |
| FEC-BTB promotion/predecode | Insight 3：action/representation | Insight 1、Insight 2 | 利用 FEC line 填充 BTB 并影响后续控制流预测，需区分 target 正确和 BTB recovery 收益 |

其中最容易混淆的是三组关系：

1. **FEC 定义与训练 gate**：`decodeStallCycles > 0` 决定是否是 FEC stall event；`highCostCycles` 和 `requireBackendStall` 只决定是否训练，不能把后者当成 FEC 定义。
2. **trigger 与 target encode**：trigger 决定“由谁索引和关联 target”；target encode 决定“target 如何被表示”。position key 属于两者交界处，但不能用编码成功率证明 trigger 因果正确。
3. **confidence/replacement 与实际收益**：confidence 和 replacement 是 selection/action 机制；它们是否合理必须用 Insight 3 的 useful、late、wrong、redundant、unused outcome 验证，不能仅看 hit rate 或表项占用。

## 6. Insight 1 预实验：FEC 频次、stall cost、trigger 归因与训练覆盖

### 研究目的

论文已报告少量 FEC line 贡献大部分 frontend stall。本预实验不重新质疑这一集中性结论，而是在相同 FEC line 定义上继续回答：

1. FEC line 的复现频次和复现周期是什么分布？不同频次 FEC 的平均单次 stall 与累计 stall 有何差异？
2. 低频 `(trigger,target)` 关系是因为 physical FEC line 本身少见，还是当前 trigger 归因/key 粒度把重复事件拆散或归错？
3. baseline FDIP+PDIP 中 PDIP 的 25% training probability 实际能覆盖哪些 FEC line 和 stall？高频与低频 FEC 各自贡献多少未覆盖 stall？

目标是把论文中的 FEC stall 集中性，分解成 **line frequency -> trigger-target attribution -> sampling/training coverage -> residual stall**，找出当前 PDIP 没有训练到高价值 FEC 的原因。

### 统计口径与事件记录

保持论文/当前实现的 FEC line 定义作为主口径：正确路径退休的 L1I demand-miss line，且该 miss 有 `decodeStallCycles > 0`。基础 recurrence identity 使用 physical instruction-cache line；PDIP 学习关系另用 `(trigger,target)` correlation 统计，二者不得混称为同一种 recurrence。

所有实验都限定为论文基线 FDIP+PDIP：FDIP 基础取指预取流始终启用，不叠加其他预取器，也不启用 Bloom/confirmation、target dictionary、FEC-BTB 等 PDIP 扩展机制。实验分为两个运行阶段，不能混用数据：

1. **E0.1/E0.2 被动观察阶段**：运行 FDIP+observation-only PDIP FEC monitor，关闭 PDIP training 和 PDIP prefetch issuance，保留 FDIP 基础请求流。monitor 记录当前实现看到的 FEC、trigger/target/cause、stall 和 recurrence，不调用 `train()`、不分配/更新 PDIP 表项、不发出 PDIP 请求。该配置可观察 FDIP 已介入下的 FEC stream，不代表“无任何预取器干预”。
2. **E0.3 基线 FDIP+PDIP 阶段**：启用 PDIP 的 25% training 和 prefetch issuance，观察实际 sampling、训练和发射覆盖。该阶段结果用于和 E0.1/E0.2 的 FDIP+monitor stream 对照，但不能反过来替代被动 recurrence/trigger 分布。

被动 monitor 的 `trigger/target` 是按 PDIP 当前 eligibility/trigger 规则观察到的关联，不等于所有理论候选 trigger；如果需要比较替代 trigger，应在同一条被动动态轨迹上离线重放候选规则，不启用新的 PDIP 训练/发射行为。FDIP 流仍在运行，所以该阶段是 PDIP 被动、不是无预取干预。

每次 FEC event 至少记录：

- workload、SimPoint、thread、FEC epoch 和 commit/tick 时间；
- physical line、virtual PC、FEC row、trigger PC/key、trigger cause、target；
- 本次 `decodeStallCycles`、backend/IQ-empty 标志、是否超过 `highCostCycles`；
- 当前 observation 是否满足 PDIP training gate、25% sampling 是否抽中、是否调用 train、是否分配/更新表项；
- active-PDIP run 中后续该 trigger 的 lookup/hit/issue、target 是否正确与及时，以及 usefulness outcome；passive run 中确认 PDIP 没有发射。

epoch 定义必须沿用实现中的 commit-based `FecEpochCommits`，报告每个 epoch 的 commit 数，并额外给出相邻事件的实际 commit/tick 间隔，避免把 epoch gap 误读成固定时间周期。

### E0.1：FEC line 频次与周期 breakdown

运行模式：使用 FDIP+PDIP monitor-only 被动观察阶段；PDIP training 和 PDIP prefetch issuance 关闭，FDIP 保持开启。频次统计来自 FDIP 已运行时观察到的 FEC stream。

对 measurement 区间内每条 physical FEC line 统计总出现次数、相邻出现的 epoch/commit/tick gap、每次 stall 和累计 stall。频次 bucket 固定为：

```text
1, 2, 3, 4, 5-8, 9-16, 17+
```

**图 1：FEC line frequency breakdown**

- x 轴：上述频次 bucket；
- y 轴：每个 bucket 的 unique physical FEC line 数量；
- 同图或附图报告占全部 unique FEC line 的比例，以及该 bucket 对应的动态 FEC event 比例。

**图 2：按 FEC line 频次分组的 stall cost**

每个 bucket 至少报告：

- 平均每次 FEC event 的 stall cycles（per-event mean）；
- 平均每条 FEC line 的累计 stall cycles（per-line aggregate mean）；
- bucket 的累计 stall cycles 及占总 FEC stall 的比例；
- 每条 line 相邻复现间隔的 median/p95，按 epoch 和 commit 分别统计。

图中应区分“高频但每次低成本”和“低频但单次高成本”，不能只画 event 数量或只画平均 stall。

### E0.2：trigger cause、低频关系与路径归因

运行模式：与 E0.1 使用同一 FDIP+PDIP monitor-only 配置和同一动态轨迹；PDIP 不训练、不分配表项、不发请求，FDIP 保持开启。trigger 分类与低频 `(trigger,target)` 分布反映当前规则在 FDIP 基础流上的投影，而非 PDIP 请求介入后的反馈结果。

**图 3：当前 trigger cause breakdown**

按代码中的 trigger cause 分类（至少区分 BTB target miss/resteer、其他 resteer、last-taken、timely-selected、no/invalid trigger；分类以实际 enum 和训练路径为准）报告：

- trigger event 数、unique trigger 数、unique `(trigger,target)` relation 数；
- 关联的 FEC line 数和 FEC event 数；
- 总/平均 FEC stall cycles；
- 每个 trigger 的 target fanout，以及每个 target 的 trigger fan-in。

**图 4：低频 `(trigger,target)` relation 原因分解**

先明确低频关系 bucket（主结果按 1 次、2-4 次、5-8 次；另给频次阈值敏感性分析）。对每条低频关系回查 physical-line recurrence、trigger/target fan-in/fan-out、trigger cause、path divergence/redirect 一致性、lead time 和 pattern recurrence，并分为：

```text
line-one-shot
line-recurrent-trigger-split
trigger-misattributed
target-unstable
pattern-recurrent
insufficient-evidence
```

图 4 按低频 relation 数量和关联 stall cycles 分别展示上述原因的占比。这样可区分：底层 FEC line 本身确实少见，还是重复 line 被多个 trigger 拆分、trigger 选取不合理、target 不稳定，或仅有离线 pattern-level 复用证据。

“trigger-misattributed” 必须由动态 path/redirect/target-miss 对照支持；仅仅 trigger 不同或频次低不能作为误归因证据。使用 commit/verified path 得出的 pattern/oracle 分类必须与硬件可观测分类分开报告。

### E0.3：裸 PDIP 25% training 覆盖与高/低频 stall 分解

本实验限定为论文基线 FDIP+PDIP：PDIP 为 512 sets x 8 ways、25% sampling，关闭 Bloom/confirmation 等额外准入机制，FDIP 与 workload/SimPoint 和 measurement 范围保持不变。需要同时记录 sampling 前的 eligible FEC stream 和 sampling 后真正进入 `train()` 的 event，避免只从 table allocations 反推训练概率。

E0.3 是独立的 active-PDIP 运行，不与 E0.1/E0.2 的 passive monitor run 混为同一次运行。使用相同 workload、SimPoint、warmup/measurement 和 FDIP 基础配置，对照 PDIP 从 passive observation 到 active prefetch 的整体变化；由于 PDIP 预取会改变后续执行，二者差异应解释为 PDIP 介入后的变化，而非逐事件一一配对的反事实因果结果。

对每个 identity/pattern 频次 bucket 报告：

- eligible FEC line/event 数与被 25% sampler 选中的 event 数；
- sampler 至少选中一次的 unique line/relation 比例；
- high-cost/backend gate 通过率；
- training event、表项 allocation/update、replacement-before-first-lookup 数；
- 对应总 raw stall、exposed stall、被训练对象关联 stall、未被训练对象关联 stall；
- 被训练后最终 timely-useful/late/unused 的 stall 分解（可用时）。

如果每次 eligible observation 独立以 `p=0.25` 抽样，同一 identity 出现 `n` 次至少被抽中一次的理论概率为：

```text
P(sampled at least once | n) = 1 - (1 - 0.25)^n = 1 - 0.75^n
```

这是理想采样基线，不是实际训练覆盖率。实际结果必须以 instrumented sampler/train counters 为准，并进一步区分 gate rejection、entry replacement、trigger lookup 缺失和 prefetch outcome 失败。

频次汇总主图分组建议为 low `1-4`、middle `5-8`、high `9+`，并单独列出 `17+`。这既与图 1 的原始 bucket 对齐，也能回答高频/低频训练覆盖差异。

**图 5：高频与低频 FEC stall/training coverage breakdown**

每组展示 unique FEC line 数、动态 event 数、总 stall cycles、stall 占比、理论至少 sample 一次概率、实际 sampler coverage、实际 train coverage 和未训练 stall。应把 sampling 没抽中与抽中后被 gate/replacement/lookup/outcome 丢失分开，不将它们统称为“25% 没训练到”。

### 预期结论判据

- 若大部分总 stall 来自 `9+`/`17+` recurrent lines，且实际 sampler/training coverage 高，问题更可能在 trigger、target representation、timeliness 或发射结果，而非采样概率；
- 若低频 lines 数量多但累计 stall 占比低，25% training 对总收益上限的影响可能有限；
- 若 `1-4` 次 lines 贡献显著 stall，且其中很多属于 `line-recurrent-trigger-split` 或 pattern-recurrent，则存在 trigger/key 粒度或泛化缺口；
- 若低频 relation 主要由 `trigger-misattributed` 解释，应优先修 trigger attribution；若主要是 `line-one-shot`，则是 workload 的低复用限制，不能靠同一 exact key 的训练解决；
- 若高频高 stall FEC 已被 sampler 抽中，但未训练/未命中，需分别检查 high-cost/backend gate、表容量/replacement、trigger lookup 与 target outcome；
- 理论 sampling coverage 与真实 sampler coverage 不符时，先核查采样随机数/eligible stream 语义，不能据理论公式推断实现行为。

### 结果边界

本实验固定论文 FEC line 定义，不以其他 frontend stall 类别取代它。trigger 原因分解用于解释低频 correlation 与训练缺口；除非另做全 frontend stall episode instrumentation，不据此声称已经解释全部 frontend stall。实验结论应明确区分：FEC line recurrence、`(trigger,target)` recurrence、pattern-level recurrence，以及裸 PDIP 实际训练覆盖。

### Insight 1 实验矩阵与运行批次

自动编排入口为 `util/prefetch_reproduction/run_insight1_matrix.py`。该入口按批次顺序执行，每批最多同时启动两个实验配置；每个实验内部默认最多 11 个 workload job（`--jobs` 上限 11）。每个实验结束后检查目标 workload 的完成标记和非空 `stats.txt`，passive 还验证 core1 的 FDIP+monitor-only PDIP 配置、无 active PDIP、非空事件数据库及零训练/PDIP发射，并打印完成状态。事件数据库为每个 SimPoint 下的 `pdip-debug.sqlite.core1`。B2 显式传入 `--passive-complete` 后重验 B1；若 B1 仍在运行，可加 `--wait-for-passive` 排队等待，而不会提前启动 active 实验。

从仓库根目录按顺序执行。先做单 workload smoke，再运行完整被动观察；以下命令会启动仿真：

```bash
# B0: FDIP+monitor-only PDIP 与 FDIP+active PDIP smoke，各一项 workload
python3 util/prefetch_reproduction/run_insight1_matrix.py --batch B0 --jobs 1

# B1: 完整 FDIP+monitor-only PDIP 观察；默认最多 11 个 workload 并发
python3 util/prefetch_reproduction/run_insight1_matrix.py --batch B1 --jobs 11

# B1 passive 结果完成并验收后，再运行 B2 active 25% 配置
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B2 --passive-complete --wait-for-passive --jobs 11
```

B2 命令的输出目录为 `results/prefetch_reproduction/06_running/insight1-matrix-v1/B2/A-25P-COVERAGE/`。它为每个 active FEC 记录物理行、stall、eligible、sampled 和 trained 状态，并在完成后生成逐事件/逐行 CSV、频次 coverage 汇总及 `figure5-active-training-coverage.png/.pdf`。最多两个实验同时运行，因此最坏情况下会有 22 个 workload 子任务并行（2 个实验 × 11 jobs）。B3 当前仅保留为离线分析计划，不由脚本启动。

运行约束：每个批次最多启动两个实验配置；所有配置均保留 FDIP 基础请求流，不叠加其他预取器，也不启用 Bloom/confirmation、target dictionary 或 FEC-BTB。每个 full run 使用同一组 workload/SimPoint、warmup/measurement、BTB、L1I 和内存配置；只改变 PDIP 的 passive/active 状态。passive 与 active 结果不可逐事件配对，只做同 workload 的整体对照。

| 批次 | 配置/实验 | 运行行为 | 主要产物 | 进入条件 |
|---|---|---|---|---|
| B0 smoke | `S-PASSIVE` + `S-ACTIVE`（最多 2 个） | 两组均保留 FDIP；passive 为 monitor-only，无 PDIP train/issue；active 为 baseline FDIP+PDIP，25% training/issue | 检查 FDIP request stream、FEC stream 非零、passive 无 PDIP train/issue、active 有 sampling/train 计数 | 先完成 smoke，确认 stats 字段和 active/monitor 实例索引正确 |
| B1 passive full | `P-FREQ-TRIGGER`（1 个） | FDIP + PDIP monitor-only；关闭 PDIP 训练和发射 | 图 1：frequency breakdown；图 2：按频次 stall；图 3：trigger cause；图 4：低频 `(trigger,target)` 原因；passive CSV | B0 passive smoke 通过 |
| B2 active full | `A-25P-COVERAGE`（1 个） | baseline FDIP+PDIP，512 x 8、25% training、允许 PDIP issue；关闭其他扩展机制 | 图 5：高/低频 stall 与 sampling/train coverage；eligible -> sampled -> train -> allocation/update -> lookup/issue/outcome 分解 | B1 passive full 完成，且其频次/trigger identity 可解析 |
| B3 conditional replay | `R-TRIGGER-REPLAY` 或 `R-PATTERN-UPPER`（最多 2 个） | 不修改硬件行为；在 B1 passive trace 上离线重放候选 trigger/pattern。若必须重新仿真，仍保持裸 PDIP且一次最多两个配置 | 低频关系原因敏感性、trigger misattribution 或 pattern-level learnability 上界 | 仅在 B1/B2 显示低频 stall 或 trigger-split 占比高时执行 |

其中 B1 的 `P-FREQ-TRIGGER` 同时产生 E0.1 和 E0.2 的分析结果，因为两者需要同一条 passive 动态轨迹。不能将 frequency 图从 active PDIP 运行中提取，再将 trigger 图从 passive 运行中提取后直接拼接为同一分布。

每个批次的停止/验收条件：所有目标 workload 的 `gem5.log` 含 `end of SimPoint interval`，`stats.txt` 非空；passive 还必须验证 `trainingEvents=0`、`tableInsertions=0`、`pfIssued=0`（字段名按实际配置映射），active 必须能区分 eligible observation、sampling、train 和 issue 计数。任一批次不完整时，只保留在 `06_running/`，不生成最终 aggregate/GeoMean 结论。

推荐顺序为：`B0 -> B1 -> B2 -> B3(条件执行)`。B1 是 Insight 1 的核心被动实验，B2 只回答 baseline FDIP+PDIP 的 25% sampling 对 B1 观察到的 FEC 分布覆盖到什么程度；B3 不得在 B1/B2 完成前先设计成机制结论。

## 7. 其他 Insight 的补充预实验

### E1：模式级 learnability 上界

目的：在 Insight 1 的 E0 完成 line frequency、trigger relation 和裸 PDIP sampling coverage 后，进一步判断 identity-one-shot/低频关系能否由硬件可观测的共享 pattern 泛化。

对 E0 中 `line-one-shot`、`line-recurrent-trigger-split` 和低频 `(trigger,target)` relation，离线构造严格分离的候选 pattern key（只用硬件可能观察到的 trigger type、line offset、CFI 类别和可用 context），用前序事件训练、后序事件测试，避免同一执行样本同时用于归纳与验证。oracle path/commit 字段仅用于上界对照。

输出：pattern coverage、target consistency、训练到测试的泛化准确率、可用 lead time、pattern 级可覆盖 stall，以及相对 exact `(trigger,target)` key 的增益。若没有前序样本可训练，不能把该 one-shot 事件计为硬件可学习。

判据：若 oracle pattern 有增益但硬件可观测 pattern 没有增益，则当前 one-shot stall 不能靠可实现泛化解决；若硬件可观测 pattern 在时间分离测试中保持 target 稳定且有足够 lead time，才支持后续研究 pattern-level training。

### E2：bare-PDIP action and outcome classification

目的：判断 baseline FDIP+PDIP 中 PDIP 在什么条件下发出预取，以及命中/发射最终是否产生收益，为 PDIP 自身的发射和抑制策略提供证据。

为每次预取请求建立请求级生命周期：发射时间、目标 line、到达时间、首次 demand 时间、是否命中 L1I、是否由其他预取重复覆盖。重点切分：

- PDIP hit，PDIP early；
- PDIP hit，PDIP late；
- PDIP wrong-target；
- PDIP redundant with demand/other non-prefetch source；
- PDIP unused。

输出：各类比例、平均 saved stall、重复流量、端口/带宽压力和不同 trigger 类型下的 outcome。

判据：若 PDIP timely-useful 比例低、late/wrong/unused 比例高，则按损失类别研究 PDIP target 表达、confidence、发射时机或队列抑制；本实验以 FDIP+PDIP 基线为背景，不单独评价 FDIP 边际收益。

### E3：combined limit study

目的：把 cost、trigger 和 outcome 三个因素放在同一张分析表中，避免单指标优化。

按以下维度分桶：

- event definition/current-vs-alternative；
- low/high exposed cost；
- identity-one-shot/pattern-recurrent/pattern-one-shot/recurrent；
- current-trigger/candidate-trigger/oracle-trigger；
- PDIP early/late/wrong/no-hit；
- bare-PDIP issued/not-issued。

每个桶报告事件数、总 stall、可覆盖 stall、表项占用、预取流量和理论上限收益。该实验只做上限分析，不实现新机制。

## 8. 结果驱动的后续主线

预实验之后再根据证据选择主线：

- 若当前 FEC candidate 与真实 stall 的关联弱或边界不稳定：先重新定义事件和观察窗口；
- 若 trigger 误归因突出：研究基于可观测 path divergence/target miss 的 causal trigger；
- 若 recurrent FEC 的 learnable cost 长尾或分布不均：研究 cost-aware training/replacement；若多数 stall 属于 pattern-one-shot，则报告收益上限，不把不可泛化事件当作硬件训练目标；
- 若 trigger 与 payload 正确但预取 late/wrong 较多：研究 payload 表达、confidence 和 action timing；
- 若裸 PDIP timely-useful coverage 偏低：根据 wrong/late/unused 分类研究 PDIP representation、selection 或 action；FDIP 联合策略不在当前实验范围内。

一个可写成论文的统一表述是：

> baseline FDIP+PDIP 的性能瓶颈不一定来自表容量，也可能来自 FEC 频次、trigger 归因、25% sampling 覆盖、可学习成本或命中后的发射/收益判断。本文在统一保留 FDIP 的配置下先被动观察 FEC stream，再测量 active PDIP 的训练覆盖和预取结果，最后针对证据最强的限制因素设计机制。

## 9. 当前阶段的边界

本文档中的 insight、标签和判据都是研究假设与预实验计划，不是已经验证的结论。当前阶段不修改 PDIP RTL/C++ 机制，不宣称某种 FEC 定义、trigger、confidence 或 replacement 已经优于现有设计。下一步应先完成 Insight 1 的 E0，再根据结果决定是否开展 E1-E3。
