# Call 内条件分支 taken 备用路径：L1-I miss 与 FEC 测试方案

制定时间：2026-10-03，Asia/Shanghai。状态：用户已授权测试；被动观察器、构建、定向及真实短测已通过，正式矩阵按下述固定范围启动。用户确认的主对象是函数内第一个实际 taken 的条件分支。

本方案以 **L1-I demand miss 为主指标**，不要求 miss 产生 decode stall；同时输出这些 miss 中形成 FEC 的数量和 stall cycles。第一阶段测量机会大小，第二阶段才验证真实预取收益。方案文档不代表实验启动授权。

## 1. 要回答的问题

研究以下动态路径：

```text
call -> 函数 F -> 若干 NT cond -> 首个实际 taken 的 cond B -> taken target T
                 历史倾向 taken
                 本次前端却走 fallthrough
                 实际需要转向 T
```

需要逐 workload 回答：

1. call 内首个实际 taken 的条件分支，其 target 第一行及后续路径发生多少 L1-I demand miss？其中多少没有 FEC，多少形成 FEC？
2. “历史 strong T、本次 fallthrough、实际 taken”这一子集承担多少 miss、FEC 和 stall cycles？
3. call 时可用的历史表能否提前给出正确 target？错误路径 call、历史候选分支本次未 taken、首个 taken cond 改变和历史 target 失效造成多少错误候选？
4. call 时触发与 cond 被识别时触发相比，有多少提前量？候选是否已驻留、已有请求或信息不足？

全局/局部窗口占比仅提供研究背景，不作为上述子集的分母或因果证据。本实验不需要等待一次 FEC 才记录 call、cond 或 target miss。

## 2. 固定口径

### 2.1 调用与条件分支

- 主对象为正确路径动态 call frame；call 的实际 callee entry 使用执行 successor，并以随后正确路径宏指令确认。预测 callee entry 单独保存，不能拿 `readPredTarg()` 当实际入口。
- 每个 frame 分别计数其自身的条件分支。嵌套 call 推入新 frame，return 后恢复父 frame，子函数的 cond 不增加父 frame 的序号。
- 主序号 `taken_cond_ordinal` 仅在架构条件分支实际 taken 时增加；`taken_cond_ordinal=1` 是本次调用的第一个实际 taken cond，前面的 NT cond 不占该序号。预测 taken 但实际 NT 也不占该序号。
- 另记录所有条件分支的 `cond_ordinal`，包括正确预测 NT；actual NT 的 `taken_cond_ordinal=NULL`。NT 记录用于确认首个 taken 的身份、前序路径和历史候选的方向变化，不进入主 target 集合。
- 主表报告 taken ordinal=1；补充表报告 taken ordinal=2、3、4 和 5+。循环内同一 cond 多次执行时，每次 T 增加 taken ordinal，每次 NT 只增加 cond ordinal。额外报告 `nt_conds_before_first_taken`。
- x86 宏指令只计一次；REP 等内部 micro-control 单列，不冒充程序的首个 Jcc。无法确定宏指令语义时标记 unknown。
- 调用结束没有任何 taken cond 时，分成无 cond、cond 全部 NT 两类；ROI 结束前未出现 taken cond、tail jump、异常/syscall、调用栈不连续另列 boundary/unknown，不能用未完成 frame 证明“没有 taken”。tail jump 不自动作为新 call。
- 跨 ROI 的 frame 标记 boundary；用于主表的 call 必须在 ROI 内首次生成。既有 frame 中的 ROI miss仍计入全局 miss分母及 boundary组。

### 2.2 历史 strong T 的两个独立定义

| cohort | 定义 | 用途 |
|---|---|---|
| H：历史预测 T 且接口 confidence 高 | 本次 call 查询时，已提交历史首个 taken cond 的记录中，`lookup_valid=1`、`condPred=T`、`reported_confidence=High`，且已保存 taken target | 直接检验用户提出的“之前预测 strong T、本次 fallthrough”现象 |
| C：独立历史方向计数器 strong T | 观测用 call→cond 表中候选 cond 的 2-bit `direction_ctr=3`，且历史首个 taken cond PC 和 target 有效 | 测量在线可学习的 call-based 预取策略 |

H、C 分别输出，并报告交集；不合并为一个 strong-T 数字。当前 TAGE-SC-L 的 `getConfidence()` 来自保存的 TAGE confidence 标志，不能把该接口的 High 自动称为整个 SC/loop 最终预测的饱和计数器状态。可补充记录 TAGE/alternate/loop/SC provider 与原始 confidence 字段解释分歧。

观测表的基本 key 为 `(address_space_epoch, thread, callee_entry)`，表项保存 `first_taken_cond_pc`、`taken_target_va`、该候选 cond 的 `direction_ctr` 和 H 所需的历史访问状态。另以 `(epoch, thread, call_pc, callee_entry)` 重放，判断 callsite 是否能改善首个 taken cond/target 稳定性。call 时选择的只是历史候选；本次实际首个 taken 的身份在正确路径提交时确认。

新候选 `direction_ctr=1`，学习该 taken target 时按 T 更新；之后每次实际执行表项所保存的同一个 cond PC，都按 T 加一、NT 减一，饱和于 0..3，包括它本次不是首个 taken 或实际 NT 的情况。发现本次首个 taken cond PC 改变时，使旧 candidate identity/target 失效，按新 PC 重置计数器并训练新 target。未出现 taken 的完整调用保留 no_taken 状态；未执行到历史候选分支不能伪造一次 NT 更新。预测记录缺失时 H=unknown，不能默认 High。所有训练只在正确路径提交后发生。

不能只对选出的“首个实际 taken”样本更新方向计数器：这些样本的实际方向恒为 T，会造成 confidence 自动饱和，无法检测历史候选在其他调用中转为 NT。

本轮实现按事件时序更新的无容量限制观测表，评估历史可学习性。4096-entry、8-way、LRU 有限表列为后续研究；当前 warmup snapshot 不含有限表访问顺序，不能声称已精确重放容量/LRU。有限表是设计候选，需记录完整 key 的功能模型和未来硬件 tag/aliasing 的区别，不作面积结论。

### 2.3 本次 fallthrough 分类

| 分类 | 所需证据 |
|---|---|
| direction_NT | 确实进行了方向查询，`condPred=NT`，最终 successor 为 fallthrough |
| taken_without_target | 方向查询为 T，但 target provider 缺失，最终 successor 为 fallthrough |
| branch_not_detected | BAC/FTQ 未识别这个 cond，原路径按顺序前进；不存在有效方向查询 |
| other_or_unknown | 类型修正、predecode 重预测、身份缺失或其他无法确认的情形 |

第一版保存 BAC 是否早期识别、实际方向查询有效性与原始 direction/confidence，以及 fetch 最终预测；未保存独立的最早 BAC successor/预测 tick。dummy history 保持 direction/confidence invalid；cond-ready 使用最终 fetch_tick 加一周期的 proxy，不声称为最早识别时刻。对 branch_not_detected，方向和 confidence 保持 invalid；它不等同于方向预测 NT。完整历史候选记录中进一步分 actual T/NT、correct target/wrong target；主集合选中的首个 taken cond 的 actual direction 恒为 T。

## 3. 在哪里采集

当前基线检查：分支 `pdip`，HEAD `02754809845a4429176e4e510be9815b2dad01c1`，工作树已有其他修改。实现和启动时必须重新检查，冻结实际使用的源码与二进制；此处 HEAD 不代表未来实验的源码快照。

| 位置 | 需要增加或转发的观测 |
|---|---|
| `src/cpu/o3/bac.cc`：FT 生成、predict、updatePreDecode | 最早 call/cond 被识别的 tick、FTSeqNum、预测 target；predecode 是否首次发现分支、是否替换原 history |
| `src/cpu/pred/bpred_unit.cc/.hh` | 原始 `condPred`、reported confidence、BTB 各级命中、target provider、最终 predTaken/target；保留 stage 与 lookup_valid |
| `src/cpu/o3/ftq.hh`、`dyn_inst.hh` | 将预测快照和稳定关联 ID 带到动态指令，区分 FTSeqNum 和 InstSeqNum，避免同 PC 或序号改写后误配 |
| `src/mem/cache/prefetch/pdip.cc/.hh`：notifyCommit | 宏指令级 frame/ordinal 确认，正确路径训练事件，actual taken 和 successor；不以是否 FEC 为记录 gate |
| `fec_line_monitor.cc/.hh` 与 `FecLineEvidence` | target 宏指令消费的真实 request ID、hit/miss、buffer reuse、refill；包括无 stall 的 miss |
| L1-I access/fill/removal 与 fetch request 生命周期 | demand/prefetch 区分、实际 request、ROI、正确路径确认、共享请求、fill 与 squash；补足候选时刻的驻留/请求证据 |

观测模式不得改变 BPU 查询次数、预测/训练、FTQ 内容、iTLB/cache replacement、或产生额外请求。候选时需要翻译但尚无有效映射时记录 unknown；不发试探翻译来获得信息。旧 DB 缺少全部 cond、原始方向/实际方向和历史 confidence；本问题需要新 trace，旧结果不能补出这些字段。

### 3.1 建议的新 SQLite 表

下表保留完整设计 schema。第一版实际表为 `cc_calls/cc_candidates/cc_initial/cc_train/cc_branches/cc_visits/cc_discontinuities/cc_metadata`；配置和二进制 hashes 写入实验文件。额外的 provider 细节和完整双阶段预测表未实现。

| 表 | 主要字段 |
|---|---|
| `call_cond_calls` | call_event_id、core/thread/epoch、FTSeqNum、InstSeqNum、macro_id、call_pc、predicted/actual_callee、parent_frame_id、首次信息可用 tick、commit tick、first_taken_branch_id、nt_conds_before_first_taken、no_taken/complete/boundary outcome |
| `call_cond_predictions` | prediction_id、stage、lookup_valid、FTSeqNum/InstSeqNum/macro_id、pc、prediction tick、condPred、confidence、provider、BTB hit、final predTaken/target、supersedes_id |
| `call_cond_branches` | branch_event_id、frame_id、cond_ordinal、taken_cond_ordinal（NT 为 NULL）、is_first_taken_cond、macro_id、cond_pc、actual_taken、actual_successor、commit tick、早期/最终 prediction_id、continuity |
| `call_cond_training` | training_event_id、tick、同 tick 顺序号、key、cond PC、target、counter_before/after、历史预测状态；含 warmup 后可重放初始状态 |
| `call_cond_candidates` | candidate_id、call_event_id、key 类型、H/C cohort、查询 snapshot 版本、历史候选 cond/target VA、candidate_ready_tick、信息来源、本次 first_taken_branch_id、identity/target match、历史候选执行次数及 T/NT 次数、squash/no_taken/失配/使用/边界 outcome |
| `call_cond_target_visits` | branch_event_id、scope、position、visit_id、VA/PA line、source_request_id、访问状态、new/reused request、miss、access/refill tick、FEC ID、canonical stall cycles |
| `call_cond_metadata` | schema/source/binary/scope hashes、ROI ticks、CPU period、trace completion、warmup 初始化、无采样声明 |

原 request 的身份、FEC event、fill/removal 可引用既有表；若已有表未逐项保存 hit 或无 FEC 的 miss确认信息，必须补充，不能从 FEC 表反推请求分母。主指标不采样；日志容量先在 smoke 测量。

## 4. 两套指标和计数闭合

### 4.1 L1-I miss 为主表

主对象是 `taken_cond_ordinal=1` 后正确路径 target 的第一个 64B line segment；补充统计后续 taken ordinal 及每个 target 后最多 N=2/4/8 个动态 segment，到下一次实际控制流改变即关闭。target 宏指令跨行时，第一行与额外字节来源分开，不能把两个 request 算成两次 target 出现。

每个 target 第一行 visit 互斥分类为：新确认 ROI 请求 hit、新确认 ROI 请求 miss、已有请求/字节复用、ROI boundary、unknown。“新确认”表示此 request 首次被正确路径使用，不表示请求一定在分支后发出。保留 access_tick。第一版未在 candidate 时采样 PA/驻留/outstanding，相关结果全部明确保留 unknown，不用未来翻译反推。

主表输出：calls、calls_with_first_taken_cond、calls_without_taken_cond、no_cond/all_NT/boundary breakdown、nt_conds_before_first_taken、history_available、H/C candidates、首个 taken cond 的 fallthrough 分类型、target visits、unique confirmed requests、hits、**misses**、buffer reuse、unknown、first-taken identity/target match。历史候选分支的实际 T/NT 和未执行状态在候选表独立输出。

定义：

```text
target_request_miss_rate = M / (H + M)
miss_share_all_correct_path_L1I = unique_target_miss_requests / all_correct_path_ROI_L1I_miss_requests
first_taken_match_rate = matched_first_taken_identity_and_target / candidates_with_complete_call_outcome
```

主集合的 actual_taken 恒为 T，不把筛选后必然为 100% 的 taken rate 当作预测准确率。历史候选是否命中本次首个 taken 的 PC 和 target、是否在完整调用中实际使用，才是在线预测的验证指标；complete outcome 包含已确认 squash、no_taken 和失配，不只包含成功匹配。

`M/(H+M)` 只包含真正发出的、被正确路径确认的 ROI demand request，buffer reuse 不混入 cache miss rate 的分母。另报告 miss-backed target visits，表达一个历史 miss请求被多个 target 使用的情况。候选准确率以所有已生成候选为基础，逐类报告错误路径 call、no_taken、历史候选仅 NT/未执行、首个 taken PC/target 失配、边界和 unknown；不能只保留退休成功候选。候选曾 NT 后又成为首个 taken 时，可算 first-taken match，同时保留前序 NT 次数；候选只在后续其他 taken 后使用时另标 later_use，不当作首个 taken 命中。

请求以 `(run, core, thread, request_id)` 去重；一个 request 只归属其首次正确路径消费的 canonical owner。后续 target 使用同一 request 是 reuse，不能再计新 miss。N 窗口按最近实际控制事件互斥归属；candidate 关联允许多个引用，但聚合用 request ID/FEC ID 并集，不能直接累加重叠候选的计数。

全局分母也报告所有实际 demand misses，包括 wrong-path 与未确认请求，保持与 cache access 统计的闭合；主表只使用明确的正确路径子集。prefetch 请求及其 miss 单列，不混入 demand 分母。

### 4.2 FEC/stall 为并列表

对主表中的同一 request 集合再输出：

```text
M = M_no_FEC + M_with_FEC + M_FEC_status_unknown
FEC events = count(unique finalized FEC event IDs)
FEC stall cycles = sum(canonical cycles for those unique FEC IDs)
FEC conversion rate = M_with_FEC / M_with_known_FEC_status
FEC stall share = target_FEC_stall_cycles / all_finalized_FEC_stall_cycles
```

其中 `M_with_known_FEC_status = M_no_FEC + M_with_FEC`。

只有正确路径请求已完成确认/退休和 FEC finalization，才能把缺少 FEC 行解释成 no_FEC；ROI 截断或生命周期不完整保留 unknown。不能通过 SQL 内连接 FEC 表丢弃无 stall 的 miss。request 数和 FEC event 数分别保留，不预设二者一一对应。

现有 monitor 已有下面四个基准统计，可用来验证新 trace 的总量，而无需把主指标限定为 FEC。configured instance 以本次 config 验证的 monitor 为准，通常是 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`：

| stats.txt 字段后缀 | 含义 | 验证 |
|---|---|---|
| `retiredMisses` | 正确路径确认并 finalization 的 demand miss，包含无 stall 的 miss | DB 完整确认/退休请求数；ROI access 与 warmup-boundary 请求分开后再闭合 |
| `filteredNoDecodeStall` | 上述 miss 中 decode stall 为零 | DB 完整请求的 canonical cycles=0 |
| `finalizedFECs` | 上述 miss 中 decode stall>0 的 finalized FEC | finalized event ID 与独立 request stall 记录 |
| `fecDecodeStallCycles` | finalized FEC 的 decode stall cycles | DB canonical stall cycles 加总 |

当前源码的全局关系为 `retiredMisses = filteredNoDecodeStall + finalizedFECs`。该关系用同一对象、同一 measurement block核验；新指标的 ROI-access 分母不能直接等同于包含 warmup-boundary finalization 的 retiredMisses。另对新 trace 独立核验，不仅依靠这四个已有计数器。

### 4.3 所有阶段必须验证的关系

- 已生成 call = 正确路径确认 + squash + boundary/incomplete + unknown；正确路径 call = 有首个 taken cond + 完整调用无 taken cond + taken 未到达/其他未知；完整调用无 taken cond = 无 cond + cond 全部 NT。
- 每个 frame 至多有一个 taken_cond_ordinal=1，且该事件 actual_taken=1；其之前本 frame 的所有 cond actual_taken=0。raw cond ordinal 保持独立，child frame 的 taken 不得抢占 parent 的第一名。
- 候选查询 snapshot 中每次训练的事件顺序都早于 candidate 查询，禁止使用本次实际首个 taken 的 PC、target 或训练后的状态生成本次 call 候选。
- 有效 fallthrough 分类互斥；完整候选分支轨迹的 actual T/NT/unknown 闭合；缺失 lookup 不得填 NT 或 High。
- target visits 的五类闭合；unique confirmed demand requests = hits + misses；miss-backed reuse 单列，不能再增加 M。
- 全局 demand misses = 正确路径确认 + wrong-path + pending/boundary/unknown；同时对齐该 cache 的实际 demand miss 统计口径。
- M 的 FEC/no-FEC/unknown 闭合；全局 DB FEC events/cycles 对齐配置 monitor 的 finalizedFECs/fecDecodeStallCycles，候选覆盖集合不能大于对应全局集合。
- 已完成 observed target 需与执行 successor 一致；涉及 VA/PA 的地址按 uint64 解释，SQLite 负地址不能一律判缺失；missing sentinel 单独定义。

## 5. 提前量与无效候选

call 时不可能提前知道本次哪个 cond 会首次 taken，也不知道它本次会不会走 fallthrough。在线候选只能按当前可用 H 或 C 历史生成；“本次首个实际 taken、本次 fallthrough、target miss”作为之后的分析筛选。

`candidate_ready_tick` 取 call 的预测 callee 已知、历史查询完成并且 target VA 已知的时刻。第一版为 FTQ insert/predecode tick 加一周期；cond_target_ready_tick 为最终 fetch_tick 加一周期，均为明确的 proxy。若第一版未模拟硬件查询延迟，固定假设 1 个目标 CPU cycle，并在元数据注明；0/2/4 cycle 作为离线敏感性分析，不包装成真实 issue tick。

分别报告：

```text
lead_call = target_request_access_tick - candidate_ready_tick
lead_cond = target_request_access_tick - cond_target_ready_tick
extra_lead = cond_target_ready_tick - candidate_ready_tick
demand_service = target_request_refill_tick - target_request_access_tick
```

全部用 tick 差除以本次 config 的 CPU period 转周期，保留负提前量。`lead_call >= demand_service` 仅作 demand-service proxy；VA→PA 延迟、队列、MSHR、带宽及额外污染未建模时，不能称真实及时性，更不能直接折算节省的 cycles。

候选按 target 已驻留、已有 outstanding 请求、本次首个 taken 使用、later_use、完整调用 no_taken、历史候选仅 NT/未执行、call squash、首个 taken PC/target 失配、地址/生命周期未知分层。候选时 PA/驻留信息必须来自该时刻已经可见的映射与 fill/removal 历史；使用未来 demand 翻译进行匹配只可标记 offline oracle。

## 6. 测试顺序

### A. 实现与 smoke：独立验收

仅在获得实现/运行授权后开始。先增加观察接口及分析器，构建实际使用的 `build/X86/gem5.fast`，冻结二进制 SHA256；不改变预测器行为，不实现真实预取。

可控小程序需包含以下案例，并以符号、动态 trace 和独立预期值核验：

| 场景 | 预期检查 |
|---|---|
| NT cond A -> NT cond B -> taken cond C | C 的 cond_ordinal=3、taken_cond_ordinal=1；A/B 不进入主 target 集合 |
| 同一 cond 连续 NT、NT、T | 第三次执行才是首个 taken；保留之前两次 NT 和独立方向训练 |
| 所有 cond 均 NT 后返回 / 无 cond 后返回 | 两类 complete no_taken 分开，主 target miss/FEC 集合为空；历史候选仍计成本 |
| 历史 T，当前 direction NT，实际 T | history snapshot、方向分歧和 target match 均可证实 |
| BTB conflict 使 cond 未识别 | branch_not_detected 非零，原始方向/confidence invalid |
| direction T 但无可用 target | 在适用预测接口/定向组件测试中验证 taken_without_target，不与未识别分支混淆；正式配置不可达时报告零 |
| target miss，不产生 decode starvation | M_no_FEC 非零，FEC/cycles 为零 |
| target miss，产生 decode starvation | M_with_FEC、finalized event 和 cycles 闭合 |
| target 已驻留 / 同 line / 字节复用 | hit/reuse 明确，不能制造 miss；第一行身份正确 |
| 嵌套调用、递归、无 taken cond 函数 | parent/child frame 独立判定首个 taken；子函数 taken 不成为父函数首个 taken |
| 首个 taken cond/target 随入口路径改变 | 历史候选与本次首个 taken 的失配被记录，旧表项重置规则正确 |
| 两个 target 共享 request 或一个宏指令跨两行 | request去重、canonical owner、第一行与额外字节来源正确 |
| wrong-path call / ROI 跨界 | 生成候选仍保留，不能通过只看 commit 人为提高准确率 |

真实 TAGE-SC-L 下的分歧必须由实际 trace 验证，不能给事件强加假标签。不可达接口场景可做独立组件测试，并明确该测试不提供正式 workload 发生率。

再做一个 `benchbase-noop`、SimPoint 0、100K warmup + 500K measurement、jobs=1、timeout=3600s 的真实 workload smoke，检查配置对象、stats measurement block、DB完整性和全部闭合。短测沿用 SimPoint 机制，必须有 `end of SimPoint interval`；不用关闭该 marker 的 `--test-insts` 替代。

增加同一短测 trace on/off 检查：目标 CPU instruction/cycle/IPC、cache 请求/miss、BPU lookup、FDIP issued 计数一致；只允许墙钟开销增加。有差异时先调查观测副作用，不进入正式矩阵。定向时序重放测试需验证同 tick 顺序、禁止未来训练、warmup snapshot 和去重，避免只镜像实现逻辑。

统计验证通过后只提交该功能涉及的源码/配置/分析器，记录构建和 smoke 范围；已有其他修改不纳入。统计修正后必须新建实验 ID/目录，旧统计产物不得混用。

### B. 第一轮正式数据：只运行一组 passive

| 参数 | 范围 |
|---|---|
| 配置 | FDIP + monitor-only PDIP + call-cond 观察；PDIP 不训练/分配/发请求 |
| BPU / BTB | 当前 TAGE-SC-L；primary BTB=8192；victim=0，FEC-BTB disabled |
| workload / SimPoint | 固定现有 quick-points.csv 的 11 个点，见下表 |
| warmup / measurement | 10M / 100M instructions |
| 并行度 | jobs=11，只运行这一配置组；不超过用户已有 13-workload-thread 上限 |
| timeout | 每 workload 24000s；到时记录失败，不自动减少 measurement 或改 scope |
| trace | 所需事件全量，无 sampling；额外记录 schema/source/binary/points hashes |
| 历史初始化 | 从 warmup 收集并训练观测历史；ROI 只重置计数，不清空历史表 |
| 输出路径 | `06_running/call-cond-altpath-passive-v1-<YYYYMMDD-HHMMSS>/` |

| workload | sid |
|---|---:|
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

启动前按 [EXPERIMENT_TEMPLATE.md](../../util/prefetch_reproduction/EXPERIMENT_TEMPLATE.md) 写全 `EXPERIMENT.md`，登记实际 source commit/dirty snapshot、binary path/SHA256、开始时间 +08:00、全部新增字段和验证关系。冻结 warmup-end 表快照与跨界 request/frame 摘要，保证离线重放不是从空表重新开始。

目标 CPU/monitor 需由本次 config.json/config.ini 选择，常见为 `board.processor.cores1.core`、`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` 和 `pdip-debug.sqlite.core1`，禁止按文件名默认 core0。统计以目标 core 的 measurement block 为准；所有产生的 core DB 均做 integrity 检查。

### C. 后续真实收益验证：单独计划、单独授权

只有 B 的完整数据支持后，才选 H 或 C、key、表容量、预取范围和资源约束，建立真实 call-based prefetch。先预取 target 第一行，再考虑 N=2/4/8。依次运行 matched baseline 与新机制，两组不并行启动；每组各 11/11、相同点和测量范围。

真实验证同时报告 L1-I misses、FEC events/cycles、IPC、useful/late/unused、重复请求、iTLB/队列/MSHR压力以及带宽。对 issue→arrival→correct-path use 生命周期建立证据，错误路径候选也计成本。B 的机会比例不当作 C 的 miss/stall 降幅。

## 7. 启动与分析接口

下列 `run/analyze_call_cond_altpath.py` 已实现，flag 贯穿 runner/config/SimObject，已通过 dry-run、定向 SE、真实 FS on/off 和独立 request fixture 验证。正式启动要求传入已通过的 `--smoke-root`，binary SHA256 必须一致。

```bash
# 从仓库根目录执行；每个阶段使用独立的时间命名目录。
CALL_COND_STAMP=$(date +%Y%m%d-%H%M%S)
CALL_COND_SMOKE_OUT="results/prefetch_reproduction/06_running/call-cond-altpath-smoke-v1-${CALL_COND_STAMP}"
CALL_COND_FORMAL_OUT="results/prefetch_reproduction/06_running/call-cond-altpath-passive-v1-${CALL_COND_STAMP}"

/usr/bin/scons build/X86/gem5.fast -j16 PYTHON_CONFIG=/usr/bin/python3.12-config

python3 util/prefetch_reproduction/plots/03_diagnostics/run_call_cond_altpath.py \
  --stage smoke --arm passive --binary build/X86/gem5.fast \
  --workload benchbase-noop --sid 0 --warmup-insts 100000 \
  --measurement-insts 500000 --jobs 1 --timeout 3600 \
  --out "$CALL_COND_SMOKE_OUT"

python3 util/prefetch_reproduction/plots/03_diagnostics/run_call_cond_altpath.py \
  --stage formal --arm passive --binary build/X86/gem5.fast \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --btb-entries 8192 --warmup-insts 10000000 --measurement-insts 100000000 \
  --jobs 11 --timeout 24000 \
  --smoke-root "$CALL_COND_SMOKE_OUT" \
  --out "$CALL_COND_FORMAL_OUT"

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_call_cond_altpath.py \
  --root "$CALL_COND_FORMAL_OUT" \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --check-only

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_call_cond_altpath.py \
  --root "$CALL_COND_FORMAL_OUT" \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out "$CALL_COND_FORMAL_OUT/analysis" \
  --taken-ordinals 1 2 3 4 --n 1 2 4 8 --figures png pdf
```

本轮 runner 已将新 monitor 开关贯穿现有 `run_prefetchers.py`、`common.py`、config 和 SimObject 参数；只有启用新 schema 的新二进制才可启动。已有 `run_fec_control_line_window.py` 会并行启动两组，不直接复用其启动策略。实际 EXPERIMENT.md 中需以已经实现且验证的命令替换上述设计接口。

## 8. 验收与输出

正式完成要求 11/11：每个 log 有 `end of SimPoint interval`、无 fatal/panic/assert/timeout，stats非空且 measurement block/object正确，所有 DB `PRAGMA integrity_check=ok`，第4节全部闭合通过，runner和该实验全部 gem5进程/进程组退出。记录开始/结束时间、失败/重试、binary hash、完成数与残留进程检查。缺一个点就保留为 incomplete，不发布部分 Aggregate。

每个 metric family 输出全部 11 workload，Aggregate 用原始 request/event/cycle 加总后求比例。零分母标 undefined，不填零；机会比例不强制做 GeoMean。C 阶段 IPC 等归一化比值另做独立 GeoMean，不对原始计数取 GeoMean。

预期产物：

- `call-cond-by-workload.csv`：calls、taken ordinal、前序 NT 数、no_taken breakdown、H/C、首个 taken 的 fallthrough 分型与历史候选匹配结果。
- `altpath-icache-miss-by-workload.csv`：第一行/后续 N 的 visits、requests、hits、misses、reuse、边界与 unknown。
- `altpath-fec-by-workload.csv`：同一 miss集合的 no-FEC/FEC/unknown、events、cycles与全局 stall share。
- `candidate-outcomes-by-workload.csv`：所有候选的首个 taken identity/target match、later_use、no_taken、历史候选仅 NT/未执行、squash、失配、未完成/unknown；第一版输出无界表；有限表延后。
- `lead-time-by-workload.csv`：call/cond提前量、需求服务时间、负提前量、proxy coverage和时序未知。
- `verification.json`、`run-status.json`、配置和输入 hashes、warmup snapshot。
- PNG/PDF：各 workload taken target miss rate；核心子集占全部正确路径 L1-I miss份额；同一 miss集合 no-FEC/FEC/unknown 堆叠；对应 FEC stall share；call/cond提前量分布；候选结果分布。

统一运行状态与完成结果写入 [EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md)，本文件只维护测试设计。所有门禁通过且进程退出后才归档至 `03_diagnostics/`，更新相对链接。

本轮判断依据是“可在线预测的 target 是否覆盖足够多的 L1-I miss，以及是否有提前量”，并同时看 FEC代价和错误候选成本。即使 stall很少，只要 miss机会明确仍可继续研究；即使 FEC关联很高，也必须经真实发射实验验证收益。
