# PDIP 当前设计交接文档

更新时间：2026-10-13
仓库：`/data1/GB/gem5`

本文是当前 PDIP 单 Trigger 多 Target 设计的交接入口，记录当前代码、面积模型、实验结果、已知问题和可复现实验命令。功能模型、逻辑位宽和最终 RTL 版图面积必须区分。

**最新交接（2026-10-13，Asia/Shanghai）：请先阅读 [14.11：当前 buf-trigger 实现及正式运行交接](#pdip-source-line-current-handoff)。源分支行/源 FTQ 查询时间修正已构建并通过单测和统计 smoke；用户已启动新 buffer-on 正式组，17:45 检查为 9/11，尚未通过全组验收。前面的 query-XOR、第 13 节、14.1–14.9 为历史方案或历史测量；当前运行使用 block key、direct target encoding。**

## 1. 当前结论

当前主线方案是 **query-relative XOR target encoding**：

```text
一个 Trigger -> 多个 Target：已支持，使用同一 row 的可变宽 XOR code + mask
多个 Trigger -> 同一个 Target：尚未跨 row 去重，Target dictionary 是独立替代方案
```

当前结构保留裸 PDIP Trigger 表、10-bit Trigger tag、60-bit target payload、每个 target 2-bit confidence；查表时使用当前 Trigger VA 解码 Target VA，再通过 iTLB 得到 PA，最后发出物理预取。

最新 replacement 消融为 `max-confidence-coverage`，但它不是最高 IPC 结果：

| 配置 | IPC GeoMean | 相对 bare PDIP |
|---|---:|---:|
| 旧 NRU/query-xor-targets-v1 | 1.011647x | +1.16% |
| normalized-all-confidence | 1.008900x | +0.89% |
| max-confidence-coverage | 1.007037x | +0.70% |
| sum-confidence | 1.003965x | +0.40% |

旧 NRU 与新策略不是纯 replacement 对照：旧运行中 `targetEncodingConfidenceIncrements=0`、`Decrements=0`，当前方案启用了 timely/late/unused 反馈。必须先做相同 confidence 语义下的 NRU 对照，才能判断 replacement 本身的影响。

## 2. 关键文件和工作树

当前工作树包含用户已有实验文件和未提交修改。不要使用 `git reset --hard` 或广泛 checkout。

| 文件 | 作用 |
|---|---|
| `src/mem/cache/prefetch/pdip.cc` | 训练、编码/解码、confidence、replacement、VA->PA 翻译、统计 |
| `src/mem/cache/prefetch/pdip.hh` | Entry/Target 数据结构和统计声明 |
| `src/mem/cache/prefetch/Prefetcher.py` | SimObject 参数 |
| `gem5-configs/util/arguments.py` | 命令行参数 |
| `util/prefetch_reproduction/run_prefetchers.py` | profile 和批量运行入口 |
| `results/prefetch_reproduction/EXPERIMENT_RESULTS.md` | 统一实验记录 |
| `results/prefetch_reproduction/PDIP_QUERY_RELATIVE_XOR_DESIGN.md` | 编码详细设计 |

基本检查和构建：

```bash
git status --short
scons build/X86/gem5.fast -j16
```

构建成功只表示接口和语法通过，不代表 SimPoint 实验完成。

## 3. 主表结构与面积

当前实验配置为 512 sets x 8 ways，共 4096 个 Trigger row；set index 由 SRAM 寻址隐含，Trigger tag 保持原设计的 10 bit。单 workload、单进程模型不保存 ASID、ThreadID 或完整 source VA line，并约定地址空间切换时清空 PDIP。

每个 row 的逻辑字段：

| 字段 | 位数 | 说明 |
|---|---:|---|
| valid | 1 | row 有效 |
| Trigger tag | 10 | 原 PDIP tag |
| NRU | 1 | replacement 状态 |
| code width `w` | 6 | 48-bit VA、64B line 时足够表示 0..42 |
| target payload | 60 | XOR code、4-bit mask、2-bit confidence |
| 合计 | **78 bit** | 不含 set index |

主表逻辑容量：

```text
4096 rows x 78 bit = 319,488 bit = 39 KiB
```

39 KiB 不是最终版图面积，不包含 SRAM 外围、译码、比较器、端口、布线、ECC/parity、iTLB、TQ/PFQ 和时序流水级；当前 C++ `uint64_t + vector<Target>` 也不能用 `sizeof` 代替固定 bit-packed RTL 面积。

此前保存 source identity 的版本按 103 bit/row 预算：`4096 x 103 bit = 51.5 KiB`。当前 query-relative XOR 为 78 bit，少 25 bit/row，即约 12.5 KiB 主表容量；删除的主要部分是 source prefix 和独立 row utility。面向通用 OS/SMT 时必须增加 ASID/thread/context 隔离字段，或可靠执行 context-switch flush，面积会相应变化。

## 4. XOR 编码和运行时流程

令 `S = triggerVA >> 6`，`T = targetVA >> 6`，`D = S XOR T`，`w = bit_width(D)`。每个 Base Target 使用 `w bit XOR code + 4 bit fall-through mask + 2 bit confidence`。行内公共宽度是所有 target 的最大 `w`，容量为：

```text
capacity(w) = clamp(floor(60 / (w + 6)), 1, 4)
```

| `w` | 每 target 位数 | row 可存 Base Target 数 |
|---:|---:|---:|
| 0-9 | 6-15 | 4 |
| 10-14 | 16-20 | 3 |
| 15-24 | 21-30 | 2 |
| 25-42 | 31-48 | 1 |

mask bit `n` 表示 `Base + (n+1)` 条连续 cache line；mask 不能替代离散 Base Target。

运行路径：

```text
FTQ 当前 Trigger VA
  -> 512-set x 8-way 表，10-bit tag compare
  -> row.w + 最多 4 个 {XOR code, mask, confidence}
  -> confidence 降序选择最多 2 个 Base Target
  -> T_line = (TriggerVA >> 6) XOR zero_extend(XOR_code)
  -> targetVA = T_line << 6
  -> 有界 translation queue / iTLB
  -> 翻译失败、FTQ squash 或 TQ full：不发物理预取
  -> target PA 经 ICache/MSHR 检查后发 HardPFReq
```

row 不保存 source VA，因为查表时 FTQ 已提供当前 Trigger VA。必须保存 XOR delta，不能只保存 target VA 低位，否则无法正确恢复 target VA。

## 5. 训练、confidence 和 replacement

训练确认的 `(triggerVA,targetVA)` 时，先精确匹配已有 Base；若落在 Base 后 1 至 4 line，则更新 mask；新离散 Base 计算 XOR code 和公共宽度，容量不足时淘汰 confidence 最低的 target。当前每个 target 使用 2-bit 饱和 confidence：timely/useful 加一，late/unused 减一，降到零立即删除。

confidence 同时用于行内发射排序、payload 满时 target 淘汰和 row 满时 replacement。这是当前主要风险：一次 late/unused 可能不是错误，直接扣分并在零值删除会造成“跌出 top-2 后失去再次证明机会”的负反馈。

可配置 row replacement：

- `max-confidence`：比较 row 中最高 target confidence，相同用 NRU。
- `max-confidence-coverage`：按 `(max confidence, 达到 max 的 target 数, confidence sum, NRU)` 升序选 victim。
- `sum-confidence`：比较所有 valid target confidence 之和，相同用 NRU。
- `nru`：只使用原始 NRU。

这些策略不增加 SRAM 位数，只增加 set-full 路径上的少量比较逻辑。

## 6. 已完成实验和证据

### 6.1 Query-XOR 基准编码

目录：[`06_running/pdip-query-xor-targets-v1/`](06_running/pdip-query-xor-targets-v1/)。11/11 workload 的 `gem5.log` 均包含 `end of SimPoint interval`，相对 matched bare PDIP：IPC GeoMean `1.011647x`（+1.16%）；FEC `decodeStallEvents` GeoMean `1.159578x`；VA translation requests `329,665,812`，成功 `324,648,887`、失败 `5,016,921`，成功率 `98.478%`；TQ full `0`；物理 PDIP issued `17,180,862`；payload victim evictions `34,086`。

产物：

```text
06_running/pdip-query-xor-targets-v1/query-xor-targets-per-workload.csv
06_running/pdip-query-xor-targets-v1/query-xor-targets.png
06_running/pdip-query-xor-targets-v1/query-xor-targets.pdf
```

### 6.2 Replacement 消融

`max-confidence-coverage` 目录：[`06_running/pdip-query-xor-max-confidence-coverage-v1/`](06_running/pdip-query-xor-max-confidence-coverage-v1/)。11/11 完成；IPC GeoMean `1.007037x`（+0.70%）；FEC GeoMean `1.161019x`；tpcc2 IPC `1.037923x`、FEC ratio `0.930979`；target encoding victim evictions `35,532`；translation success `98.635%`、failures `4,522,320`。

`sum-confidence` 目录：[`06_running/pdip-query-xor-sum-confidence-v1/`](06_running/pdip-query-xor-sum-confidence-v1/)，IPC GeoMean `1.003965x`。

### 6.3 为什么旧 NRU 不能直接证明 NRU 更好

旧 NRU 的 sibench 运行中 `tableReplacements=0`，IPC `1.025425x`；当前 coverage 运行同样 `tableReplacements=0`，IPC `0.979265x`，所以该下降不能由 row victim 选择直接解释。

旧 NRU 的 `targetEncodingConfidenceIncrements=0`、`Decrements=0`；当前 coverage 分别为 `1,300,772` 和 `119,520`，并发生 `29,242` 次 confidence invalidation。当前差距首先应归因于 confidence feedback 和 top-2 发射行为的改变，不能直接归因于 NRU replacement。

## 7. 已知问题与下一步

1. confidence 混合了 correlation 频率和 runtime usefulness；late 不一定是错误，unused 可能受 cache pollution、其他预取器或归因窗口影响。
2. confidence=0 立即删除，可能形成负反馈闭环。
3. translation requests 远多于最终 issued；TQ 未满不代表流量可接受，应增加 per-hit/per-useful gating 统计。
4. 10-bit tag 存在 alias 风险，错误 alias 可能生成错误 target VA，应增加 alias 诊断。
5. 当前未建模真实 60-bit packed SRAM、bank/port 冲突和固定译码时延。
6. 多 Trigger 单 Target 仍未解决；Target dictionary V1 是独立共享 layout，不能与当前面积或性能数字混合。

推荐先完成 2x2 消融：

| | 旧 correlation confidence | 新 usefulness feedback |
|---|---:|---:|
| NRU | A | B |
| max-confidence-coverage | C | D |

然后依次尝试：禁用 late/unused 扣分；late 不扣分而仅累计 unused；confidence=0 冷却而非立即删除；记录 top-2 drop、逐 target timely/late/unused、zero-confidence deletion、alias 和 translation gating。

## 8. 运行规范和完成判据

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets \
  --fec-monitor --jobs 16 --timeout 12000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/<experiment-name>
```

每个 workload 只有同时满足 `stats.txt` 非空、`gem5.log` 含 `end of SimPoint interval`、无 fatal/panic/assert/timeout 才计入汇总。IPC speedup 先按 workload 相对 matched bare PDIP 计算，再取 GeoMean；跨 workload 计数器求和不能当作 IPC GeoMean。新实验必须追加到 `EXPERIMENT_RESULTS.md`，并保存逐 workload CSV、PNG/PDF、命令和配置。

## 9. 历史替代方案

Target dictionary V1 将 Target 从 Trigger row 分离，通过共享 dictionary 和 TargetRef 跨 Trigger 复用，主要针对多 Trigger 单 Target 的重复存储。设计见 [`PDIP_TARGET_DICTIONARY_DESIGN.md`](PDIP_TARGET_DICTIONARY_DESIGN.md)，smoke/diagnostic 产物在 `05_smoke_setup/` 和 `06_running/`。它和 query-relative XOR 是替代性 layout，不得拼成一个“最终方案”。

## 10. 交接清单

- [ ] 查看 `git status --short` 并确认是否提交当前修改。
- [ ] 构建 `build/X86/gem5.fast`。
- [ ] 检查每个 workload 的 `gem5.log`、`stats.txt` 和完成标记。
- [ ] 先完成 2x2 confidence/replacement 消融，再更改默认策略。
- [ ] 不把 partial run、smoke 或 dictionary 分支写入当前 query-XOR 最终性能结论。
## 13. 最新 PDIP hist-buffer 实现交接（2026-10-11）

本节是当前 hist-buffer 实现和结果的交接入口。前面的 query-XOR、旧实验命令和 FEC 研究章节保留为历史记录；本轮使用 direct target encoding，正式启动遵循当前仓库的 wrapper 规则。

### 13.1 目标和架构边界

本轮实现把 CRFT 的“从历史记录中选择更及时 trigger”的思路加入 PDIP，但保留 PDIP 原有的 trigger 语义：

```text
原始 trigger 生成：resteer / lastTaken
        -> FTQ insertion snapshot
        -> 有界 hist buffer
        -> 对应 refill 事件后按本次 latency 选择 snapshot
        -> 仅用于 FEC finalize/train 的 trigger 和 training key
```

`pdip.cc:2518-2528` 仍然先在 `resteerWindows[tid]` 非零时选 `resteerTriggers[tid]`，否则选 `lastTakenBranches[tid]`。buffer 保存这些原始结果的 FTQ insertion snapshot，在对应 demand miss 的 refill 事件到达后完成选择，再由后续 finalize/train 消费已附着的 snapshot。

以下路径保持原样：

- FTQ lookup key 的生成和表查询；
- PDIP issue、target decode、prefetch queue、translation 和 cache request；
- `resteer`/`lastTaken` 的 cause 与 CFI metadata 产生逻辑；
- 非 buffered 模式下的原有 finalize/train 行为。

### 13.2 源码实现定位

| 阶段 | 实现位置 | 交接要点 |
| --- | --- | --- |
| 原始 trigger 选择 | [`pdip.cc:2518`](../../src/mem/cache/prefetch/pdip.cc:2518) | 仍为 `resteer` 优先，否则 `lastTaken` |
| snapshot 插入 | [`pdip.cc:2567`](../../src/mem/cache/prefetch/pdip.cc:2567) | 仅记录有效的 `resteer`/`lastTaken`，保存 trigger、cause、CFI metadata、FTQ number、thread 和 `readyTick` |
| buffer 上限 | [`pdip.cc:2587`](../../src/mem/cache/prefetch/pdip.cc:2587) | 默认最多保留 6 个 snapshot，淘汰最旧记录 |
| timely/fallback 选择 | [`pdip.cc:2687`](../../src/mem/cache/prefetch/pdip.cc:2687)、[`pdip_buffered_trigger.hh`](../../src/mem/cache/prefetch/pdip_buffered_trigger.hh) | 在对应 refill 事件之后，从新到旧查找；先找满足本次 refill latency deadline 的最新记录，再找最早的 miss 前记录作为 fallback |
| miss 关联 | [`pdip.cc:2723`](../../src/mem/cache/prefetch/pdip.cc:2723)、[`pdip.cc:3540`](../../src/mem/cache/prefetch/pdip.cc:3540) | `notifyFill()` 记录该 miss 的 refill tick 后，把按本次 refill latency 选出的 snapshot 附着到 `MissState`；每个 miss 只选择一次 |
| training 使用 | [`pdip.cc:3029`](../../src/mem/cache/prefetch/pdip.cc:3029) | finalize/FEC training 使用 buffered trigger；高代价、backend-stall 等既有 gate 不变 |
| unified training key | [`pdip.cc:1434`](../../src/mem/cache/prefetch/pdip.cc:1434) | buffered metadata 用于 `trainingKey()`；FTQ insertion lookup key 不被替换 |
| squash 处理 | [`pdip.cc:3103`](../../src/mem/cache/prefetch/pdip.cc:3103) | 同 FTQ/thread 的历史记录标记为 squashed，后续不会被选择 |

选择发生在对应 demand miss 的 refill 事件已经观测到之后，使用该事件自身的实际 latency。选择公式为：

```text
refillLatency = refillTick - missTick
deadline = missTick - refillLatency
timely candidate: missTick - readyTick >= refillLatency（等价于 readyTick <= deadline）
fallback candidate: readyTick <= missTick，但没有 timely candidate
```

当前实现从最新 snapshot 向前搜索，并检查同一 thread、有效 trigger 和未 squash。满足本次 refill latency deadline 时选择最新的 timely snapshot；没有满足 deadline 时选择 `readyTick <= missTick` 的最早有效 snapshot。有效 thread 没有可选历史时增加 `bufferedTriggerNoEligibleHistory`，finalize/train 回到当前 `state.trigger`；无效 thread 不进行 buffer 选择。没有 refill 证据时不进行 buffered 选择，也不增加 selection 计数。

候选来自 refill 回调时仍保留的有界 history；refill 之前已经被容量淘汰的 snapshot 不会再参与选择。实现直接比较 tick 间隔，避免负 deadline 被截为零后把 tick 0 候选误判为 timely。request-owned miss 跨 `resetStats()` 时也清除旧 selection 标记。最终 build、9/9 边界测试、buffer-on/off 2/2 smoke 和闭合证据见 [`pdip-buffered-refill-final-smoke-20261011-2256/EXPERIMENT.md`](05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/EXPERIMENT.md)；开启时 `selected=14, timely=14, fallback=0, samples=14`，关闭时所有 buffer 计数为 0。仅验证实现，没有当前版本正式性能结果。

这里的 `readyTick` 是 FTQ insertion 时间，不是 branch 信息最初产生的时间；`refillLatency` 直接由当前 miss 的两个事件 tick 相减得到，lead histogram 再按 `clockPeriod()` 转回 cycles。buffer 是每个 PDIP 实例的一条有界 deque，同一 trigger 地址在不同 FTQ 插入时可重复占用 slot；6 entries 不代表 6 个不同 branch。`resetStats()` 会清空 history，并清除活动/近期 FTQ 中 miss 的 buffered-valid 标记，预测表保留 warmup 状态，见 [`pdip.cc:1104`](../../src/mem/cache/prefetch/pdip.cc:1104)。

### 13.3 配置和 target encoding

命令行参数定义在 [`arguments.py:315`](../../gem5-configs/util/arguments.py:315)，经 [`svr-simpoint-run-x86.py:205`](../../gem5-configs/svr-simpoint-run-x86.py:205)、[`cache_configs.py:374`](../../gem5-configs/util/cache_configs.py:374) 和 [`Prefetcher.py`](../../src/mem/cache/prefetch/Prefetcher.py) 传到 C++：

```bash
--pdip-buffered-trigger-training
--pdip-buffered-trigger-entries 6
```

默认值是 buffer training 关闭、6 个 snapshot。`run_prefetchers.py` 的 `buffered-trigger` profile 会显式打开 buffer 参数。`--pdip-buffered-trigger-service-latency` 仍作为兼容参数保留，但不再参与 trigger 选择；当前算法只使用每个 miss 的实际 refill latency。

target encoding 是独立选项，不改变 hist-buffer 的 trigger 选择：

- 默认使用 direct target encoding；
- `--pdip-source-relative-target-encoding` 可选，用于 source-relative target encoding；
- target dictionary 由 `--pdip-v1`/dictionary 参数独立控制；
- 本轮正式 buffered run 使用 `source_relative_target_encoding=false`、`target_dictionary=false`、`timely_trigger=false`。

正式配置仍是 FDIP + PDIP、`pdip_key_mode=unified-trigger`、512 sets x 8 ways、10-bit tag、25% training、primary BTB 8192。target encoding、timely trigger、FEC-BTB、victim-BTB 和 oracle 模式没有混入本轮结果。

### 13.4 历史正式实验和验证结果（固定 latency 版本）

完整实验记录、用户启动命令、实际配置和完成门禁见 [`pdip-buffered-trigger-training-formal-v1-20261010-2105/EXPERIMENT.md`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/EXPERIMENT.md)。这组正式矩阵是在本次 refill-latency 改动之前运行的固定 service-latency 版本，使用 11 个固定 SimPoint，10M warmup + 100M measurement，11/11 完成，wrapper exit 0，无失败、重试或残留进程。它保留作历史参考，不是当前实现的验证结果。

历史正式矩阵的用户实际启动时间为 `2026-10-10T21:44:25+08:00`，完成时间为 `2026-10-11T00:13:35+08:00`；timeout 为每任务 24000 秒、wrapper wall timeout 604800 秒，并发 11。本次改动只重建并运行短 smoke，没有重跑正式矩阵。

历史实验记录的源码是 `304e81ce6e66d7467bfe688c23554e33e3e4465f` 加当时工作区修改，binary SHA256 为 `509298471ebd5d3377b0d46e2e8fb216cc8299bfbf5c5f0db17f2dd8a7deb260`。当前 binary 已重建，不能用当前路径上的 executable 代表历史正式 run。该正式 run 没有冻结完整的启动前 source/config/input/binary 副本，也没有逐进程 binary hash；新实验必须另外冻结这些输入。

前置 smoke 记录见 [`pdip-buffered-trigger-training-v1-20261010-2058/EXPERIMENT.md`](06_running/pdip-buffered-trigger-training-v1-20261010-2058/EXPERIMENT.md)：compression 10K instruction test 完成，使用的是旧固定 latency 选择代码。本次当前实现的 smoke 记录见 [`pdip-buffered-trigger-refill-latency-smoke-20261011-2223/EXPERIMENT.md`](06_running/pdip-buffered-trigger-refill-latency-smoke-20261011-2223/EXPERIMENT.md)，其 `observed=17497`、`selected=14`、`timely=14`、`fallback=0`、`noEligible=4`、`squashed=4086`、`lead samples=14`，并已重新构建和运行。

buffer 计数来自最终 measurement stats block 的 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`；IPC 使用 core1 的指令数和 cycles：

| counter | value | meaning |
| --- | ---: | --- |
| `bufferedTriggerObserved` | 1,355,417,300 | FTQ insertion snapshots；不是 distinct trigger 数 |
| `bufferedTriggerSelected` | 17,374,647 | miss 到达时选中的 snapshot 数（旧版本） |
| `bufferedTriggerTimelySelected` | 1,788,313 | 旧版本固定 40-cycle deadline 内的选择，10.2927% of selected |
| `bufferedTriggerFallback` | 15,586,334 | 旧版本只有 miss 前历史、但没有达到固定 40-cycle deadline |
| `bufferedTriggerNoEligibleHistory` | 1 | 没有有效历史记录 |
| `bufferedTriggerSquashed` | 345,852,400 | 因 FTQ squash 被作废的历史记录 |
| `bufferedTriggerLeadCycles::samples` | 17,374,647 | 与 selected 完全闭合 |

验证关系通过：

```text
timely + fallback = selected
lead histogram samples = selected
```

旧版本中：

```text
lead bins >= 40 cycles = timely
lead bins < 40 cycles = fallback
```

当前实现的 timely/fallback 分类必须按每个 miss 的 `refillLatency` 重新统计，不能复用本表的 40-cycle 分界。

选择函数在代码中跳过已标记为 squashed 的 history entry。上述计数闭合不单独证明 selection 之后所有 copied snapshot 的 squash 生命周期。

注意 `selected` 统计发生在 FEC eligibility/filter 之前，因此 `10.2927%` 是 buffer selection timeliness，不是最终训练事件的及时率。正式 run 的既有 PDIP FEC 计数为 `criticalBlocks=1,497,863`、`trainingEvents=372,065`，两者不能与 selected 直接作同分母比较。

源码内部的 `timely_trigger` 布尔变量在存在 buffered snapshot 时也会置 true，包括 fallback；不能拿它或 legacy `resteerTriggers/lastTakenTriggers` 反推最终训练的 timely/fallback breakdown。本轮没有该 breakdown 的独立计数。

独立的 V2 request outcome 为：

| metric | value |
| --- | ---: |
| dequeued | 11,795,153 |
| accepted | 10,134,726 |
| duplicate dropped | 1,660,427 |
| timely useful | 5,384,715 |
| late useful | 1,452,548 |
| unused | 3,297,307 |
| pending | 156 |
| accuracy `(timelyUseful+lateUseful)/accepted` | 67.4637% |
| timely rate `timelyUseful/(timelyUseful+lateUseful)` | 78.7554% |
| timely coverage `timelyEpisodes/demandEpisodes` | 7.7101% |

V2 验收满足 `dequeued=accepted+duplicateDropped`、`accepted=timelyUseful+lateUseful+unused+pending`（本轮 otherClosed/unknown 均为 0）。coverage 使用同一 cache 的 demand episode 分母，包含单独记账的 carry-in timely supply；它不是 demand miss reduction。legacy `pfUnused` 为共享统计，不用于 PDIP 独立准确率。

逐 workload 原始数据和图表位于：

- [`analysis/per-workload.csv`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/per-workload.csv)
- [`analysis/aggregate.json`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/aggregate.json)
- [`analysis/buffered-trigger-selection.png`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/buffered-trigger-selection.png)
- [`analysis/pdip-request-outcomes.png`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/pdip-request-outcomes.png)

### 13.5 与原版 PDIP 的历史对比边界

历史对比使用 [`pdip-crft-metrics-v2-11workloads-20261009-2254`](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/) 的原版 PDIP arm。输入 workload、SimPoint、ROI 和配置门禁匹配，但 binary 不同：

```text
original: 58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59
buffered: 509298471ebd5d3377b0d46e2e8fb216cc8299bfbf5c5f0db17f2dd8a7deb260
```

所以以下 IPC 只能作为历史参考，不能作为同 binary 的 buffer 因果 speedup，也不能注册为新的 reusable baseline。speedup 定义为 `IPC_buffered / IPC_original - 1`，图和表直接显示百分比变化，不显示 100% 基线：

| workload | hist-buffer IPC speedup |
| --- | ---: |
| noop | +0.127% |
| sibench | -0.038% |
| smallbank | +0.449% |
| tatp | +1.446% |
| tpcc2 | -2.570% |
| twitter | +1.264% |
| voter | +1.330% |
| ycsb | +3.248% |
| kafka | +0.126% |
| tomcat | +0.003% |
| verilator | -0.358% |
| GeoMean | +0.448% |

逐 workload 的 V2 accuracy 和 timelyRate（百分比，格式为原版 -> hist-buffer）为：

| workload | accuracy | timelyRate |
| --- | ---: | ---: |
| noop | 65.829% -> 66.751% | 75.378% -> 75.533% |
| sibench | 66.430% -> 66.997% | 78.355% -> 78.452% |
| smallbank | 62.717% -> 63.717% | 78.069% -> 77.659% |
| tatp | 66.818% -> 67.242% | 79.932% -> 79.961% |
| tpcc2 | 37.743% -> 37.241% | 88.023% -> 87.912% |
| twitter | 86.906% -> 88.417% | 83.130% -> 81.845% |
| voter | 87.881% -> 86.889% | 84.671% -> 82.907% |
| ycsb | 87.067% -> 84.707% | 75.210% -> 74.970% |
| kafka | 48.852% -> 47.313% | 87.694% -> 82.747% |
| tomcat | 58.081% -> 52.094% | 86.374% -> 84.419% |
| verilator | 68.741% -> 69.211% | 77.329% -> 74.092% |
| GeoMean | 65.147% -> 64.414% | 81.157% -> 79.938% |

这里的 `GeoMean` 是 11 个 workload 百分比的几何均值；raw-counter pooled 结果则为 accuracy `67.1935% -> 67.4637%`、timelyRate `79.1509% -> 78.7554%`。完整原始数据见 [`historical-pdip-comparison-20261011/per-workload.csv`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/per-workload.csv)，带数值和 GeoMean 的 grouped bar 图见 [`metric-bars-speedup-geomean-20261011/metric-bars-speedup-geomean.png`](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/metric-bars-speedup-geomean-20261011/metric-bars-speedup-geomean.png)。

对比分析记录明确标记 `controlled_buffer_comparison=false`：本轮没有同 binary、同输入且仅关闭 hist buffer 的 T0 对照。不要把 workload 间 IPC 差异归因于 buffer；TPCC2 的 `-2.570%` 和 YCSB 的 `+3.248%` 都只能作为待复现实验现象。

### 13.6 复现命令

正式实验的完整用户启动命令保存在上面的 `EXPERIMENT.md`。分析和图表可在不启动 gem5 的情况下重建到新的临时目录：

```bash
cd /data1/GB/gem5

python3 -m json.tool \
  results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/run-status.json

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_trigger_formal.py \
  --root results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/formal \
  --trigger-latency-mode historical-fixed-40 \
  --out /tmp/pdip-buffered-trigger-analysis-recheck-20261011

python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_buffered_historical.py \
  --original-root results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254 \
  --buffered-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105 \
  --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 \
  --out /tmp/pdip-buffered-historical-comparison-recheck-20261011

python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_buffered_historical_bars.py \
  --analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011 \
  --out /tmp/pdip-buffered-metric-bars-speedup-recheck-20261011
```

这些命令读取已完成结果，写出派生分析/图表；示例 `/tmp/` 目录若已存在，应另选新 `--out`。归档的 `run-status.json` 保留启动时的 `06_running/` 路径，wrapper 的 `status` 子命令只接受运行目录；查看 JSON 不能替代完整 analyzer 门禁。若要重新测量，必须新建带时间戳的 `06_running/` 目录、重新填写 `EXPERIMENT.md`，并由用户通过 `run_experiment.sh run` 启动。

### 13.7 下一步交接动作

1. **重测共同 baseline 并建立受控对照**：共同 baseline 始终是既定 FDIP+PDIP unified-trigger T0；在同一冻结 source/binary/input 上重测 T0（buffer off）和 buffer on 两个 arm，均完成 11/11，共 22/22 后才能评估 buffer speedup。通过 `pdip_baseline.py` 和实际 `config.json` 验证 T0，不能用历史测量替代新 binary 的 baseline。
2. **保持统计分母分离**：同时报告 snapshot observed/selected/timely/fallback、FEC eligible/training 和 V2 request outcome，不把 buffer timely selection 当作 final training timeliness。
3. **可选 buffer 参数消融**：后续可比较 entries `1/3/6/12`，观察 timely selection、training coverage、replacement 和 request outcomes。service latency 始终使用本次 refill 的实际值，兼容参数不作为消融变量；尚未准备或启动对应矩阵。
4. **保留 target encoding 独立变量**：先完成 direct encoding 的 buffer 对照，再单独评估 source-relative 或 target dictionary，避免把 encoding layout 与 trigger timing 混成一个结论。
5. **结果登记**：受控矩阵通过 completion、stats、closure、binary provenance 和 residual-process 门禁后，再更新 `EXPERIMENT_RESULTS.md` 和 baseline registry；当前历史 speedup 不满足 reusable baseline 条件。

### 14.9 用户澄清后的 FTQ lookup 修正（2026-10-13）

用户明确：查表使用当前 FTQ 插入项；buf 只为训练选择及时的历史 trigger。此前“lookup/训练都来自当前 redirect”的描述已被这次澄清替代，不应继续作为实现要求。

- `unified-trigger` 查表 key 改为当前 FTQ 的实际 lookup 地址；没有当前 redirect 或 Return 被忽略时仍执行查询。
- buf 继续每个实际动态分支重定向入队一次，首次关联 FTQ 插入时同时保存其实际查询 `tableKey` 和 `lookupTick`；后续 FTQ 查询各自的 key，不覆盖首次绑定。
- refill 时仍按 `missTick-lookupTick >= refillTick-missTick+10cycles` 选择最近 timely / 最早 pre-miss fallback；训练使用被选记录保存的 `tableKey`，保证训练与未来 FTQ 查询地址一致。共同 buffer-off 的 unified-trigger 训练保存本 FTQ 查询 key，不能继续训练到被 lookup 忽略的 redirect/last-taken key。
- `bufferedTriggerNoSourceLookups` 从“无 redirect 而跳过查询”改为“无 redirect 仍执行的查询”，需要按 binary/统计版本区分；旧结果保留为先前实现的历史证据，不能作为修正代码的性能结果或 reusable baseline。
- 已通过 `gem5.fast` 构建、21/21生产 helper单测、compression两臂各100K短测试2/2及配置/统计闭合。buffer-on `tableLookups=ftqInsertions=117392`，其中1046次没有当前 redirect；Return ignored33次；selected148=timely146+fallback2。buffer-off全部专用buf计数零，`tableLookups=ftqInsertions=117401`。
- 新 binary SHA256：`0bbef5aeb75e2299bc48165718390dd7cca6e549c81bff5682dbfaacec96e047`。证据：[EXPERIMENT.md](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/EXPERIMENT.md)；统一结果记录在 `EXPERIMENT_RESULTS.md`。本次未启动 Kafka 或正式矩阵，尚无修正后的 IPC 结论。


### 14.10 redirect 源行及源 FTQ 查询时间修正（2026-10-13）

本节替代14.9中“绑定redirect之后首次FTQ key/time”的实现要求。用户明确：buf训练key应为redirect源分支PC所在行，不能是target行；每个FTQ仍以自己的插入项查表，buf用于选择具有合适提前量的训练源。

- 在实际FTQ查表处保存 `pdipLookupKey/pdipLookupTick`；Fetch在源FTQ移除前将ftNum/key/tick复制到该动态指令；实际redirect从该指令读取源查询证据，避免同PC不同动态事件混用。
- buf `tableKey=blockAddress(redirect source PC)`，`lookupTick=source FTQ query tick`。仅在真实source query key匹配、query tick≤redirect tick时绑定；不使用redirect后的后继FTQ或target key/time。缺失/不匹配计数明确保留，不参与timing选择和original fallback。
- 每个FTQ仍独立查询自身key。refill按所有最多6条有效源查询时间选最新timely，否则最早pre-miss fallback；条件仍为 `missTick−sourceLookupTick >= refillTick−missTick+cyclesToTicks(10)`，无需源查询顺序等于redirect入队顺序。
- 新增 `bufferedTriggerSourceLookupMissing/Mismatch`；`bufferedTriggerLookups`改为redirect入队时源查询绑定次数。闭合observed=bound+missing+mismatch；专用counter按本binary版本解释。
- 构建通过，生产helper单测27/27；compression两臂各100K短测试2/2、actual config、FTQ查询/source/admission/selection/histogram/V2闭合通过，无残留。core1 on：FTQ查询117392，observed1641=bound1559+missing0+mismatch82，selected147=timely147+fallback0。82个mismatch的具体原因未逐事件追踪，不归因BTB。
- 新binary SHA256：`d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`。证据和可复制命令：[EXPERIMENT.md](05_smoke_setup/pdip-source-line-smoke-20261013-145928/EXPERIMENT.md)；逐workload CSV/PNG/PDF及拒绝记录统一在[EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md)。
- 旧正式组 `pdip-ftq-lookup-buf-v1-20261013-141022` 因错误后继绑定已停止、rejected、排除并删除artifact。14.9的旧smoke仅证明当时实现闭合，不能证明源行绑定正确。没有启动新正式组，也没有修正后的IPC结论；正式组须新预检/ID并由用户执行wrapper，baseline复用规则不变。

仅验证unified-trigger/block/direct profile；仍是refill时6条历史选择和固定+10余量，没有引入候选冻结、cache-ready或动态PQ估计。所有原有无关source/worktree/index改动保留。

<a id="pdip-source-line-current-handoff"></a>

### 14.11 buf-trigger 正式运行交接（2026-10-13 17:45，Asia/Shanghai）

#### 当前实现

本轮代码已经提交为 `ccda745ce2d544887daf3437c9d9bad1cf7d10b5`；准备运行记录随后提交为 `472ceb23d291147e4e05a6d1688cb71b4a7a3751`。核心语义如下：

1. FTQ 插入时，PDIP 对当前 FTQ 插入项执行一次查表。查表 key 是该 FTQ 的实际 lookup key；`ftqInsertions = tableLookups = branchBlockLookups + nipLookups` 应成立。没有当前 redirect 时仍查表，Return 被忽略时也不把查询删掉。
2. buf-trigger 只接收实际应用的动态 branch redirect。redirect 的 `trigger` 是源分支 PC 所在 cache line；不是 redirect 后 successor FTQ 的 target line。
3. 源 FTQ 查询的 `ftNum/key/tick` 在 FTQ 查询处保存，Fetch 在 FTQ 被消费前复制到动态指令，redirect 通知从这条动态指令取回。这样同一个 PC 的不同动态实例不会混用时间，也不会把后继 FTQ 的查询时间借给源 redirect。
4. buf 训练使用选中记录的 `tableKey`，即源分支行到目标行的 PDIP 关联。源查询 key 不等于源 branch line、查询时间缺失或查询时间晚于 redirect 时，记录保留为 redirect 事件，但没有可用 timing 证据，不参与 timely/fallback/original-source 训练。
5. refill 选择扫描当前最多 6 个有效历史事件：在满足条件的候选中选最新源查询时间；没有 timely 候选时选最早有效的 pre-miss 查询。条件按 tick 直接比较：

   ```text
   required_lead = refillTick - missTick + cyclesToTicks(10)
   timely = missTick - sourceLookupTick >= required_lead
   ```

   `--pdip-buffered-trigger-queue-margin 10` 表示 PQ 保守余量 10 cycles；溢出、MaxTick、未来查询和边界相等均有单测。

#### 一个具体例子

假定 redirect 源分支 PC 在 `0x1000` 行。它所属源 FTQ 曾在 `t=100` 查询 `0x1000`；redirect 在 `t=140` 应用；后继两个 FTQ 分别查询 `0x8000`、`0x8040`。

```text
源 FTQ 查询：key=0x1000，tick=100 → 保存到源动态指令
redirect 入 buf：trigger=tableKey=0x1000，lookupTick=100
后继 FTQ 查询：分别查询0x8000、0x8040，不改上面这条buf记录
某FEC目标行：target=0x9000
若选中该buf记录：训练0x1000 → 0x9000
未来查询0x1000命中PDIP表：提出0x9000的预取候选
```

若 `miss=200`、`refill=250`、时间单位为 cycles，则所需提前量为 `50+10=60`；源查询提前量 `200−100=100`，满足timely条件。这里的训练目标是FEC target；它不必等于redirect target。

FTQ自身的 lookup 地址由当前代码决定：有BTB预测出口分支时使用出口分支行，否则使用FTQ start/NIP行。不能简化成“一律查target行”，也不能把“实际redirect source PC”替换所有FTQ的查表key。若源FTQ实际查了另一行，本条source key不匹配，计入mismatch并排除其timing。

#### 修改入口

| 文件或函数 | 当前职责 |
| --- | --- |
| [ftq.hh](../../src/cpu/o3/ftq.hh) `FetchTarget::pdipLookupKey/pdipLookupTick` | 保存这条动态FTQ的实际查表快照 |
| [dyn_inst.hh](../../src/cpu/o3/dyn_inst.hh) `pdipSourceFtqId/pdipSourceLookupKey/pdipSourceLookupTick` | 源查询快照随动态指令存活 |
| [fetch.cc](../../src/cpu/o3/fetch.cc) `Fetch::fetch` | 在ppFetch通知及BAC更新前复制curFT快照 |
| [pdip.cc](../../src/mem/cache/prefetch/pdip.cc) `notifyFTQInsert` | 插入项自身查表，在issueTargets前保存key/tick；删除后继FTQ绑定 |
| 同文件 `notifyFetchRedirect` | 用实际源branch PC行建立buf事件，绑定动态指令的源查询证据 |
| 同文件 `selectBufferedTrigger` / 训练gate | 用源查询时间选取，训练到选中的源tableKey；original fallback同样要求有效源证据 |
| [pdip_buffered_trigger.hh](../../src/mem/cache/prefetch/pdip_buffered_trigger.hh) `bindSourceLookup/selectRefillTrigger` | key/time合法性、源查询时间乱序比较、去重与squash helper |
| [生产helper单测](../../src/mem/cache/prefetch/pdip_buffered_trigger.test.cc) | 27个选择/绑定/动态实例/生命周期/边界用例 |
| [smoke验证器](../../util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py) | 用--redirect-events --ftq-lookup --source-lookup执行新统计闭合 |
| [正式分析器](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py) | provenance的ftq_lookup=true、source_lookup=true开启对应完整验收 |

#### 已验证证据

- 新二进制：`results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/binary/gem5.fast`，SHA256：`d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`。
- 构建 `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16` 通过；生产 helper 单测 **27/27** 通过。
- compression 功能测试的 buffer-on/off 两臂各 100K 指令，**2/2** 通过；FTQ、source binding、admission、selector/histogram、V2 生命周期及所有 PDIP 实例的闭合检查通过。buffer-on core1 统计为：`ftqInsertions=tableLookups=117392`，`observed=1641=bound1559+missing0+mismatch82`，`selected=147=timely147+fallback0`；`noSourceLookups=1046`，`lastTakenTriggers=0`。这些是实现 smoke 证据，不能作为 IPC 结果。
- 旧的 successor-binding 正式运行 `pdip-ftq-lookup-buf-v1-20261013-141022` 已停止、rejected 并排除；其 6/11 完成标记不得进入 aggregate。不要重启旧 launcher。

smoke完整记录与复查命令：[EXPERIMENT.md](05_smoke_setup/pdip-source-line-smoke-20261013-145928/EXPERIMENT.md)；[27项单测日志](05_smoke_setup/pdip-source-line-smoke-20261013-145928/unit-tests.log)；[2/2统计验收](05_smoke_setup/pdip-source-line-smoke-20261013-145928/analysis/validation.json)。

#### 当前正式运行状态

实验目录：[`pdip-source-line-buf-v1-20261013-155021`](06_running/pdip-source-line-buf-v1-20261013-155021)。当前只运行 buffer-on，不启动第二个 T0 arm。

- 配置：FDIP+PDIP `unified-trigger`，PDIP 512 sets × 8 ways，10-bit tag，training probability 25%，primary BTB 8192；buf entries 6，PQ margin 10 cycles，`ignore_returns=true`；block/direct encoding；source-relative、timely-trigger、FEC-BTB、ideal FEC-BTB、victim-BTB、SQL 关闭。
- 输入：11 个冻结 quick SimPoint；10M warmup + 100M measurement；单任务 timeout 24000 s；jobs 16；wrapper wall timeout 604800 s。
- Binary SHA256：`d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`。已检查 27 个冻结 artifact hash 和 70 个外部 workload/checkpoint identity。
- 用户wrapper开始时间：`2026-10-13T16:03:18+08:00`。
- `2026-10-13T17:45:49+08:00` 检查时 wrapper 状态为 `running`，`9/11` 已完成，`failed=0`，剩余 `benchbase-smallbank` 和 `benchbase-sibench`；检查发现仍有实验相关进程，因此不能验收、归档或生成性能结论。以 wrapper 的最新状态为准。

固定范围：

| workload | SID | 17:45完成标记 |
| --- | ---: | --- |
| `verilator` | 0 | 有，最终验收待进行 |
| `kafka.final` | 2 | 有，最终验收待进行 |
| `benchbase-tpcc2.no_security_features` | 2 | 有，最终验收待进行 |
| `tomcat.dacapo-new` | 1 | 有，最终验收待进行 |
| `benchbase-ycsb` | 3 | 有，最终验收待进行 |
| `benchbase-twitter` | 3 | 有，最终验收待进行 |
| `benchbase-voter` | 3 | 有，最终验收待进行 |
| `benchbase-smallbank` | 1 | 未完成 |
| `benchbase-tatp` | 0 | 有，最终验收待进行 |
| `benchbase-sibench` | 0 | 未完成 |
| `benchbase-noop` | 0 | 有，最终验收待进行 |

[EXPERIMENT.md](06_running/pdip-source-line-buf-v1-20261013-155021/EXPERIMENT.md)、[provenance.json](06_running/pdip-source-line-buf-v1-20261013-155021/provenance.json)、[preflight-validation.json](06_running/pdip-source-line-buf-v1-20261013-155021/preflight-validation.json) 保留配置/命令、input identity及准备验收；wrapper的 `buffer-on/run-status.json`、`launcher.log`、`progress.log` 是动态进度来源。

#### 启动、监控和完成验收命令

如果运行仍在继续：

```bash
cd /data1/GB/gem5
util/prefetch_reproduction/run_experiment.sh status \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on \
  --follow
```

运行首次启动命令（仅供记录；当前实验已经启动，不要再次执行）：

```bash
cd /data1/GB/gem5
bash results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/launch-user.sh
```

完成后先确认 wrapper `state=complete`、`complete=11/11`、`failed=0`，再执行分析：

```bash
cd /data1/GB/gem5
python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py \
  --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/analysis
```

分析器会检查 11/11 的 `end of SimPoint interval`、exit status、actual config、10M/100M ROI、两个 stats block、FTQ/source/admission/selector/V2 闭合、二进制和输入 hash、无残留进程，然后生成：

- `analysis/per-workload.csv`
- `analysis/validation.json`
- `analysis/buffer-on.png`
- `analysis/buffer-on.pdf`

最终测量读取配置中的core1 `board.processor.cores1.core`；PDIP实例为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`。每条run须有warmup及measurement两stats块，性能和请求结果使用第二/final measurement块。

```text
IPC = commitStats0.numInsts / numCycles
accuracy = (V2 timely + V2 late) / V2 accepted
timelyRate = V2 timely / (V2 timely + V2 late)
source closure: observed = bound + sourceMissing + sourceMismatch
  observed = bufferedTriggerObserved
  bound = bufferedTriggerLookups
  sourceMissing = bufferedTriggerSourceLookupMissing
  sourceMismatch = bufferedTriggerSourceLookupMismatch
admission: seen = observed + ignored + rejected + duplicate
selection: selected = timelySelected + fallback = histogram samples = sum(numeric bins)
```

`bufferedTriggerLookups`在本版本计数redirect入队时绑定的源查询；旧版本计数首次后继FTQ绑定，不可跨版本直接比较。`bufferedTriggerNoSourceLookups`现在是“没有当前redirect仍执行的查询”，不是跳过的查询。

accuracy/timelyRate的零分母及pending/unknown须保持显式，不能填成0或100%。计数需要时相加；pooled比例用原始分子/分母相加后计算。`timelySelected`是训练源选择结果，与实际prefetch及时有用是不同事件和分母。binding现在与redirect admission同次通知发生，因此source闭合在warmup和measurement两块都应成立；历史entry可跨stats reset保留。

单臂只能报告原始 IPC、accuracy、timelyRate 和触发/训练计数，不能报告相对 baseline 的 IPC、speedup 或 GeoMean。若需要相对 IPC，必须用相同新 binary、相同 config/input/ROI 新跑 unified-trigger buffer-off/T0；不能混用旧 binary 或已 rejected 的结果。

#### 交接限制

- 当前只验证了 `unified-trigger`、block trigger、direct target encoding；context/source-relative/其他 profile 未验证。
- PQ 余量现在采用固定 `+10 cycles`，没有实现 cache-ready、per-miss candidate freeze 或动态 PQ 估计。
- mismatch 只表示没有匹配的真实源查询证据；当前未对每个 mismatch 做 BTB/FTQ 内部原因归因。
- smoke 的 147 次及时选择和 1,559 次源绑定不是正式 workload 的性能承诺；正式运行完成前不得发布 Kafka、IPC、accuracy/timelyRate 或 GeoMean 结论。
- 所有已有无关 source、configuration、results 和真实 index 暂存改动必须保留；本节新增内容不要 broad add 或 reset。

#### 下一位执行者的具体步骤

1. 先用status刷新运行状态，不重复launch、不停止有效组、不改冻结binary/input/config，不在运行中移动或重命名输出。
2. 全部完成后用上面的冻结分析器验收；若失败，先定位gate和原始证据。统计实现或配置失效需按AGENTS停止/作废，新ID重新build+smoke+正式测量，不能拼接旧新结果。
3. 验收通过后记录完成时间、11/11、失败/重试及无残留，更新两级EXPERIMENT.md和[统一结果日志](EXPERIMENT_RESULTS.md)，报告完整逐workload CSV/PNG/PDF。
4. 最后归档到 `results/prefetch_reproduction/03_diagnostics/pdip-source-line-buf-v1-20261013-155021` 并修正链接；保留原始执行命令路径。正式分析器要求新的--out，已有analysis时使用新的analysis-时间戳目录。
5. 本轮用户范围仅buf-trigger；若随后要求相对base的IPC，再准备同binary的T0预检和用户wrapper命令。当前既没有新T0测量也没有可发布的normalized IPC/GeoMean。
