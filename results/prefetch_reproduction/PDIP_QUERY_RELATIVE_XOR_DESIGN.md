# PDIP Query-relative XOR Target Encoding Design

更新时间：2026-09-20

## 1. 状态、范围与结论边界

本文描述当前已实现并完成 11-workload SimPoint 实验的 PDIP target
编码方案。它在保留裸 PDIP Trigger 表、10-bit Trigger tag 和连续 line mask
的前提下，以 EIP 风格的可变宽度 payload 提高**单 Trigger 对多个 Target**时
单行可保存的 Base Target 数。

本方案只解决行内的目标数扩展：

```text
一个 Trigger -> 多个 Target       已解决：同一 PDIP row 保存多个 XOR code
多个 Trigger -> 同一个 Target     未解决：Target 仍在各个 Trigger row 重复保存
```

因此，Target dictionary V1（`PDIP_TARGET_DICTIONARY_DESIGN.md`）是另一项
可选/未来的共享目标设计，不是本文方案的一部分；不能把二者的面积或实验结果混合。

当前代码入口为：

```text
src/mem/cache/prefetch/pdip.hh
src/mem/cache/prefetch/pdip.cc
src/mem/cache/prefetch/Prefetcher.py
```

配置开关为 `--pdip-source-relative-target-encoding`。代码中的旧名称
`source_relative_target_encoding` 保留以兼容配置；其当前语义是
**query-relative XOR virtual-target encoding**。

## 2. 要解决的问题

裸 PDIP 的每个 Trigger row 固定保存两个 Base Target，每个 Base Target 有一个
4-bit fall-through mask。当一个 Trigger 观察到三个或更多互不属于同一连续
4-line range 的 Target 时，第三个 Target 必须挤掉已有 Target，造成训练信息丢失。

本方案不扩大 Trigger 表行数，也不增加每行的固定 target slot；而是在固定长度的
payload 中保存较短的 target code。较近的相关 Target 与 Trigger 有较小的 XOR
差值，因而可以在同一 60-bit payload 中容纳更多 code。

## 3. 地址域与编码

训练和查表都在虚拟地址域进行。设 cache line 大小为 64 B，令：

```text
S = triggerVA >> 6       // Trigger virtual line
T = targetVA  >> 6       // Target virtual line
D = S XOR T              // target code
w = bit_width(D)         // D=0 时 w=0；否则最高有效 1 的位置加 1
```

训练时，row 中保存 `D[w-1:0]`，并把该 row 的公共编码宽度更新为所有已存
Target 的最大值：

```text
row.w = max(row.w, w)
```

同一 row 的 code 宽度扩展时，原 code 只是零扩展；因为它保存的是 XOR delta，
不需要历史 source VA 来重编码。当前实现中该逻辑位于
`PriorityDirectedPrefetcher::targetEncodingWidth()`、
`setTargetEncodingWidth()` 和 `train()`。

查表命中时，FTQ 提供当前 Trigger VA。因此无需在 PDIP row 保存 source VA：

```text
T_query = S_query XOR zero_extend(D)
targetVA = T_query << 6
```

这里必须保存 XOR delta，不能只保存 target VA 的低位；只有 XOR delta 才能在没有
历史 source VA 的条件下由当前 query 的 Trigger VA 恢复 target VA。

## 4. 主表结构和容量

当前参数为 512 sets x 8 ways，即 4096 个 Trigger row。9-bit set index 由 SRAM
寻址隐含，不重复计入 row。为与当前单 workload、单进程 gem5 实验一致，row 不存
ASID、ThreadID 或完整 VA line；地址空间切换时应清空 PDIP。通用 OS/SMT 实现必须
另行加入上下文隔离字段或等价的 flush 协议。

目标硬件的主 row 逻辑位宽如下：

| 字段 | 位数 | 说明 |
|---|---:|---|
| valid | 1 | row 有效位 |
| Trigger tag | 10 | 保持原 PDIP tag，不扩大 tag |
| NRU | 1 | 置换状态 |
| `w` | 6 | 48-bit VA、64 B line 时 line number 为 42 bit，6 bit 足够编码 `0..42` |
| target payload | 60 | 所有 target code、mask、confidence 的固定预算 |
| 合计 | 78 bit | 不含 set index |

```text
4096 rows x 78 bit = 319,488 bit = 39 KiB
```

60-bit payload 内，每个 Base Target 使用：

```text
w bit XOR code + 4 bit fall-through mask + 2 bit confidence = w + 6 bit
```

因此每行可保存的 Base Target 数为：

```text
capacity(w) = clamp(floor(60 / (w + 6)), 1, 4)
```

| 公共 code 宽度 `w` | 每 target 位数 | 一行 Base Target 数 |
|---:|---:|---:|
| 0-9 | 6-15 | 4 |
| 10-14 | 16-20 | 3 |
| 15-24 | 21-30 | 2 |
| 25-42 | 31-48 | 1 |

每个 Base Target 总会预取自身；4-bit mask 的 bit `n` 表示 `Base + (n+1)` 条
cache line。mask 扩展的是连续后继 line，不能替代多个离散 Base Target。

### 面积比较

此前“保存 source identity”的设计为了从保存的 source VA 重建 Target，需要在每行
加入 source prefix，预算为 103 bit/row：

```text
4096 x 103 bit = 51.5 KiB
```

当前设计删除该 25-bit source prefix 与独立 row utility：

```text
103 - 78 = 25 bit/row
4096 x 25 bit = 12.5 KiB
```

故 query-relative XOR 主表为 39 KiB，相对此前 source-identity 方案少 12.5 KiB。
此数字仅是主 SRAM 的逻辑容量，不包含 TQ/PFQ、iTLB、本地去重比较器、ECC/parity、
tag 比较器、译码逻辑或布线/端口开销。当前 gem5 `Entry` 使用 `Addr` 和 `vector`，
不等于上述固定 78-bit RTL row，也不能用 C++ `sizeof` 代替面积。

独立的 row utility 已删除。默认 `max-confidence` 策略在 set 满时由有效 Base Target
的 `max(confidence)` 推导 row 分数：分数最低者优先替换；分数相同则优先替换 `NRU=1`
的 row。`--pdip-row-replacement=nru` 提供原始 NRU-only 对照策略。

当前支持 `--pdip-row-replacement=sum-confidence`。它将 row 分数定义为：

```text
score = sum(confidence of every valid Base Target)
```

不按编码容量归一化，避免把 `[3]` 和 `[3,3,3,3]` 判为同等质量；每个已保存 target
的 coverage 都会增加 row 价值。score 相同则以 `NRU=1` 作为 tie-break。该策略不增加
SRAM 位数，只增加 set-full 训练路径上的至多四个 2-bit confidence 求和与小整数比较逻辑。

当前推荐策略为 `--pdip-row-replacement=max-confidence-coverage`。它采用分层评分：

```text
(max(target confidence), count(targets at max confidence), sum(target confidence), NRU)
```

按该元组升序选择 victim。这样先保证至少一个高质量 target，再在最高 confidence 相同
时保留更多同等可靠的 target，最后用 confidence 总和和 NRU 打破平局。该策略不改变 SRAM
字段，只在 set-full replacement 路径计算最多四个 target 的 max/count/sum。

## 5. 查表、发射和转换流程

```text
FTQ Trigger VA
    |
    v
512-set x 8-way PDIP Trigger table (10-bit tag)
    |
    +-- row.w + up to capacity(w) 个 {XOR code, confidence, 4-bit mask}
    |
    v
按 confidence 排序，最多选择两个 Base Target
    |
    v
当前 Trigger VA line XOR code -> target VA line
    |
    v
有界 TQ，异步 instruction TLB translation
    |
    +-- translation failure / TQ full / FTQ squash: 不发物理预取
    |
    v
target PA -> ICache/MSHR snoop -> HardPFReq
```

保留“最多两个 Base Target 发射”的限制，和裸 PDIP 的两个 target slot 对齐。编码
可以在 row 中保留三或四个候选以便后续训练，但每次 lookup 只选 confidence 最高的两个；
每个选中 Base 再根据自身 4-bit mask 展开后继 line。

Target VA 的转换是异步的。只有 iTLB 成功返回 PA 后，PDIP 才检查 ICache/MSHR 并构造
物理 `HardPFReq`。这避免 VA/PA 混合：相关性训练和 XOR 解码均使用 VA，而已发出、
填充、late/unused 的预取反馈按最终 PA line 追踪。

## 6. 训练、压缩和反馈

对确认的 `(triggerVA, targetVA)` correlation：

1. 查找或分配 Trigger row。
2. 对该 row 的已存 Base Target 先做精确匹配；命中则提高该 target confidence。
3. 若 target 在某 Base 后 1 至 4 条 line 内，则设置该 Base 的 mask bit 并提高 confidence。
4. 若 target 是新的离散 Base，计算 `D` 和 `w`；若公共宽度需要增长，零扩展已有 code。
5. 根据 `capacity(w)` 接纳 target；满时淘汰 confidence 最低的 Base Target。
6. useful/timely 反馈令对应 target confidence 加一；late/unused 令其减一；降至零时删除，
   并重新计算该 row 的公共 `w`。

confidence 是 per-target 的 2-bit 饱和计数，而不是只按“同 target 再次观察”累加的
静态计数。它用于行内淘汰和发射优先级。

## 7. 已完成的功能实验

当前 query-XOR 的完整实验目录为：

```text
results/prefetch_reproduction/06_running/pdip-query-xor-targets-v1/
```

11/11 个 workload 的 `gem5.log` 都含 `end of SimPoint interval`，相对 matched bare
PDIP baseline 的 IPC GeoMean 为 `1.011647x`（`+1.16%`）。关键机制计数为：

| 项目 | 数值 |
|---|---:|
| Target VA translation requests | 329,665,812 |
| translation success | 324,648,887 (98.478%) |
| translation failures | 5,016,921 |
| TQ full | 0 |
| PDIP issued physical prefetches | 17,180,862 |
| payload victim evictions | 34,086 |

逐 workload 数据、汇总、图和 PDF 分别见：

```text
results/prefetch_reproduction/06_running/pdip-query-xor-targets-v1/query-xor-targets-per-workload.csv
results/prefetch_reproduction/06_running/pdip-query-xor-targets-v1/query-xor-targets-summary.csv
results/prefetch_reproduction/06_running/pdip-query-xor-targets-v1/query-xor-targets.png
results/prefetch_reproduction/06_running/pdip-query-xor-targets-v1/query-xor-targets.pdf
```

## 8. 已知限制与下一步

1. 本设计不对跨 Trigger 的相同 Target 去重，故不能解决多 Trigger 单 Target 的存储重复。
2. 保留 10-bit Trigger tag 满足当前面积目标，但 alias 可使错误 row 使用当前 query VA
   解码，从而放大 target 候选和 TLB 请求。应先增加全 trigger 仅用于仿真的 alias 计数器，
   再决定是否需要 tag/索引调整。
3. 329.7M 次 VA translation 相对 17.2M 个最终物理 PDIP 发射偏高；TQ 未满并不表示
   转换流量可接受。下一轮应加入 minimum-confidence、每 trigger 发射预算和近期翻译失败
   抑制，并分别统计“每 predictor hit”和“每 useful prefetch”的 translation 数。
4. gem5 是功能与性能模型，尚未实现真正的 60-bit packed SRAM、bank/port 冲突、ECC 和
   固定译码时延。39 KiB 只能作为逻辑主表容量，不能作为最终版图面积结论。
5. 当前单上下文面积预算依赖地址空间切换时清空 PDIP；部署到多进程/SMT 系统时，必须增加
   ASID/thread 隔离或实现等价的 context-switch flush。
