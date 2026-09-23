# PDIP 当前设计交接文档

更新时间：2026-09-21
仓库：`/data1/GB/gem5`

本文是当前 PDIP 单 Trigger 多 Target 设计的交接入口，记录当前代码、面积模型、实验结果、已知问题和可复现实验命令。功能模型、逻辑位宽和最终 RTL 版图面积必须区分。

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
