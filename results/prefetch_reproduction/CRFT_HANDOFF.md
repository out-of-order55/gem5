# CRFT / PDIP 当前交接文档

更新时间：2026-10-10（Asia/Shanghai）
仓库：`/data1/GB/gem5`  
分支：`pdip`  
当前性能基线：同一 binary、同一 workload/SimPoint、同一 warmup/measurement 的 `FDIP+PDIP T0` 对 `FDIP+CRFT`。

本文是当前 CRFT 性能、指标和实现状态的交接入口。正式性能结论以实验目录中的 `run-status.json`、逐 workload `gem5.log`/`stats.txt`、`analysis/validation.json` 和 CSV 为准。旧的 CRFT-only 或跨 binary 结果不能与当前结果混合。

## 1. 当前结论

正式矩阵已完成 `22/22`，wrapper `exit0`，失败 `0`，残留 runner/gem5 `0`，统计闭合和输入指纹检查通过。

- CRFT/PDIP IPC GeoMean：`0.998519x`，即 CRFT 相对 PDIP 为 `-0.1481%`。
- 11 个固定代表点中 CRFT 较快 `5/11`，较慢 `6/11`。
- child accuracy 算术平均：PDIP `67.01%`，CRFT `85.72%`。
- child strict timely rate 算术平均：PDIP `81.29%`，CRFT `95.05%`。
- child timely coverage 算术平均：PDIP `6.45%`，CRFT `15.32%`。
- admission duplicate drop rate 加权结果：PDIP `15.1988%`，CRFT `4.2209%`。

这些结果说明 CRFT child 的供给质量和及时性指标明显较高，但在当前架构中没有转化为正的总体 IPC GeoMean。该数据支持性能和统计观察，不单独证明某个微结构因素的因果关系。

## 2. 正式实验目录

唯一的当前同 binary 正式实验目录：

```text
results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/
```

关键产物：

- 原始运行：`formal/<workload>/{pdip,crft}/simpoint-<sid>/`
- child 原始指标：[analysis/metrics-v2.csv](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-v2.csv)
- IPC/speedup：[analysis/performance.csv](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/performance.csv)
- 汇总数据：[analysis/metrics-overview.csv](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-overview.csv)
- 总览图：[analysis/metrics-overview.png](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-overview.png)
- 总览图 PDF：[analysis/metrics-overview.pdf](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-overview.pdf)
- speedup 图：[analysis/speedup.png](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/speedup.png)
- child 指标图：[analysis/child-metrics.png](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/child-metrics.png)
- 验收证据：[analysis/validation.json](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/validation.json)

## 3. 冻结配置和输入

| 项目 | 当前值 |
| --- | --- |
| binary | `binary/gem5.fast` |
| binary SHA256 | `58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59` |
| workload 输入根目录 | `/data2/cpu_workload/gem5/server_workload` |
| warmup | core1 committed instructions `10,000,000` |
| measurement | core1 committed instructions `100,000,000` |
| SimPoint | 11 个固定点，见 `inputs/quick-points.csv` |
| core | `board.processor.cores1.core` |
| L1I | `board.cache_hierarchy.l1icaches1` |
| primary BTB | 8192 entries |
| SQL/source-relative/timely/FEC-BTB/ideal/victim | disabled |
| 并发 | 一个共享线程池，最多 16 个 job |
| 单 run timeout | 24000 秒 |

PDIP T0 使用 `unified-trigger`、512 sets x 8 ways、10-bit tag、25% training、物理 target encoding。CRFT 使用 512 sets x 8 ways、PFQ/TQ 40、request budget 4，并保留 virtual target translation 路径。两臂都包含相同的 FDIP child，当前报告的 child 表只提取 PDIP 或 CRFT child，未把 FDIP 数据混入 child 指标。

## 4. 每个 workload 的性能和 child 指标

下表比例均为该 workload 的 child 统计；`speedup = IPC(CRFT) / IPC(PDIP)`。百分比字段来自 `metrics-overview.csv`。

| Workload | PDIP IPC | CRFT IPC | Speedup | PDIP accuracy / timely / coverage / dup | CRFT accuracy / timely / coverage / dup |
| --- | ---: | ---: | ---: | --- | --- |
| benchbase-noop | 0.359289 | 0.354761 | 0.987396 | 65.83% / 75.38% / 9.94% / 16.27% | 76.72% / 91.04% / 14.91% / 4.58% |
| benchbase-sibench | 0.419597 | 0.411503 | 0.980708 | 66.43% / 78.36% / 8.96% / 15.02% | 83.16% / 95.55% / 17.38% / 4.61% |
| benchbase-smallbank | 0.364894 | 0.360531 | 0.988043 | 62.72% / 78.07% / 10.75% / 15.82% | 84.07% / 94.12% / 18.50% / 4.63% |
| benchbase-tatp | 0.392812 | 0.388333 | 0.988596 | 66.82% / 79.93% / 11.04% / 14.65% | 82.53% / 94.28% / 20.40% / 5.12% |
| benchbase-tpcc2 | 0.820038 | 0.802744 | 0.978911 | 37.74% / 88.02% / 4.82% / 5.56% | 77.01% / 93.50% / 7.23% / 5.54% |
| benchbase-twitter | 0.741421 | 0.745056 | 1.004902 | 86.91% / 83.13% / 5.51% / 17.11% | 91.50% / 96.75% / 13.94% / 3.32% |
| benchbase-voter | 0.604272 | 0.617654 | 1.022145 | 87.88% / 84.67% / 7.21% / 13.05% | 91.60% / 94.43% / 17.90% / 3.52% |
| benchbase-ycsb | 0.788377 | 0.814847 | 1.033574 | 87.07% / 75.21% / 3.96% / 22.39% | 93.15% / 95.58% / 15.47% / 2.48% |
| kafka.final | 0.730906 | 0.731739 | 1.001140 | 48.85% / 87.69% / 3.51% / 9.83% | 93.21% / 97.04% / 21.29% / 2.33% |
| tomcat.dacapo-new | 0.802586 | 0.800128 | 0.996937 | 58.08% / 86.37% / 4.49% / 8.25% | 89.79% / 95.96% / 21.07% / 1.36% |
| verilator | 0.962929 | 0.965618 | 1.002792 | 68.74% / 77.33% / 0.79% / 13.91% | 80.18% / 97.26% / 0.40% / 2.33% |
| **GeoMean** | **0.598592** | **0.597706** | **0.998519** | **65.15% / 81.16% / 5.34% / 12.99%** | **85.50% / 95.03% / 11.54% / 3.35%** |

GeoMean 对 11 个 workload 的每个正值比例独立取几何平均；原始计数不能取 GeoMean。性能报告同时保留 workload-level 数值和算术平均，避免把 GeoMean 误解为总体 workload 权重平均。

## 5. 指标定义和闭合关系

统计实现位于：

- `src/mem/cache/prefetch/metrics_v2.hh`
- `src/mem/cache/prefetch/metrics_v2_stats.cc`
- `src/mem/cache/prefetch/base.cc`
- `src/mem/cache/base.cc`

对每个 child 单独统计：

```text
lateUseful = lateMshr + lateReady
accuracy = (timelyUseful + lateUseful) / accepted
strict timelyRate = timelyUseful / (timelyUseful + lateUseful)
timelyYield = timelyUseful / accepted
timelyCoverage = timelyEpisodes / demandEpisodes
duplicateDropped = duplicateCache + duplicateMshr + duplicateWB
duplicateDropRate = duplicateDropped / dequeued
```

其中：

- `timelyUseful`：第一次 demand 到达时，预取数据已经可读。
- `lateUseful`：第一次 demand 使用了该预取供给，但 demand 到达时数据尚未 ready。
- `lateMshr`：第一次 demand 由预取 MSHR response 路径完成。
- `lateReady`：数据已 resident，但 `whenReady` 晚于 demand 到达。
- `timelyEpisodes`：该 child 及时供给的 demand episode 数。
- `demandEpisodes`：共享 cache 中的 first-demand episode 分母，不在 child 之间重复计数。
- `dequeued`：PFQ packet 已取出并到达 cache admission 检查点的数量，不是所有 predictor candidate 数量。
- `accepted`：通过 cache admission、实际进入 miss buffer 的请求数量。

必须满足的闭合关系：

```text
dequeued = accepted + duplicateDropped
duplicateDropped = duplicateCache + duplicateMshr + duplicateWB
accepted = timelyUseful + lateUseful + unused + otherClosed + unknown + pending
```

`duplicateDropRate` 只表示 cache admission 阶段的重复拒绝率，不是 accuracy 的反面、不是 `pfLate`、也不是所有候选请求的 duplicate rate。历史 `pfLate` 是 admission duplicate proxy，不能代替新的 child-level `lateUseful`/`strict timelyRate`。

## 6. CRFT 架构和生命周期

动态调用身份不再依赖独立的 `(FTQ ID, call PC)` pending map，而是复用 BPU speculative history：

```text
FTQ insert
  -> PredictorHistory.crftCall
  -> BAC/predecode
  -> DynInst.crftCall
  -> precise CPU commit
  -> CRFT committed owner stack
```

关键源码：

| 文件 | 作用 |
| --- | --- |
| `src/cpu/pred/crft_call.hh` | `CrftCallRecord`、取消原因、生命周期计数 |
| `src/cpu/pred/bpred_unit.hh/.cc` | history 保存、squash 和 target correction 取消 |
| `src/cpu/o3/bac.cc/.hh` | 把 history record 传到 DynInst |
| `src/cpu/o3/dyn_inst.hh` | 精确提交阶段携带 CRFT record |
| `src/mem/cache/prefetch/crft_call_tracker.hh` | recent trigger FIFO、committed owner stack、readyTick |
| `src/mem/cache/prefetch/call_region_prefetcher.cc/.hh` | observe、commit、训练、翻译、请求和 lifecycle |
| `src/mem/cache/prefetch/call_region_footprint_table.hh` | context、双 target link、conditional footprint |

生命周期闭合为：

```text
observed = committed + squashed + corrected + discarded + reset + pending
```

`squashed` 来自 BPU history squash，`corrected` 来自 target/direction correction，`reset` 来自 tracker epoch reset，`pending` 是当前尚未提交或取消的有效 record。重复 cancel 只计一次。recent FIFO 淘汰只删除候选，不取消仍可能提交的动态调用。

每个 CRFT context 最多保留两个独立 target link。link 保存 actual call target、call mask、call confidence、conditional confidence、footprint version 和 generation。两个 target 可以分别预测，但共享 CRFT budget、翻译队列、PFQ 和 request-owner merge。

已完成的 lifecycle smoke 只证明 record 生命周期和闭合关系，不能替代当前 22-run 性能矩阵。历史 lifecycle smoke binary `545509bd...` 与当前正式 binary `58984cfc...` 不得混合。

## 7. 及时性和性能解释边界

CRFT child 的 strict timely rate 在 11 个 workload 上都高于 PDIP，说明在已被接受且最终产生第一次 demand 的请求中，CRFT 更常在 demand 到达前准备好数据。但 timely coverage 仍是“CRFT 实际供给的共享 demand episode 比例”，不是相对于 FDIP-only 的增量 miss 消除率。

当前 IPC 近似中性，原因不能只由 accuracy/timely rate 推断。两臂仍存在 predictor 结构、target 表、地址翻译、PFQ 排队、请求量和 cache admission 流量差异；当前实验没有 FDIP-only counterfactual。因此下一步架构归因应分别检查：

1. CRFT/PDIP 的 accepted、PFQ wait、translation latency 和 request volume。
2. `timelyUseful` 增量是否发生在真正影响 core1 demand miss 的 episode 上。
3. duplicate drop、unused、pending 和 late wait 是否抵消了 child-level usefulness。
4. L1I miss、MSHR occupancy、cache stall 和 frontend delivery 是否发生相同方向变化。

## 8. 复现和验收命令

从 `/data1/GB/gem5` 执行：

```bash
# 已完成实验只做状态查看和验收，不重新启动旧目录
util/prefetch_reproduction/run_experiment.sh status \
  --out results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254

bash results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/check.sh

python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_crft_metrics_overview.py \
  --analysis results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis \
  --out results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis
```

绘图脚本会检查 11 个 workload 的 PDIP/CRFT child 行、`Q=A+D` 和 `D=C+M+W`，然后生成 `metrics-overview.csv/png/pdf`。任何源代码、binary、workload、SimPoint、统计定义或 measurement interval 变化，都必须创建新的 timestamped experiment directory，并重新通过 smoke 和完整矩阵验收。

## 9. 不能混用的旧结果

- `crft-only-11workloads-history-20261009-1128`：CRFT-only 及旧 binary，不能直接和当前同 binary PDIP 归一化。
- `crft-only-11workloads-indexed-20261008-221906`：未完成/旧统计实验，不发布 IPC、speedup 或 GeoMean。
- 2026-10-09 之前的跨 binary CRFT/FDIP/PDIP speedup：仅可作为历史参考，不能替代当前 T0 对照。
- 任何把 FDIP child 行混入 PDIP 或 CRFT 的 accuracy、timely rate、coverage 汇总：不再使用。

后续分析必须从当前正式目录的 `metrics-v2.csv`、`performance.csv` 和 `metrics-overview.csv` 重新读取，并保持 child、wrapper 和 shared-demand 三个统计层次分开。

## 10. 已加入的 CRFT 物理直发路径

为规避 CRFT 原有每个候选目标都进入 MMU `translateTiming()` 的前端竞争，已加入可选的 PDIP 风格物理请求模式：`--crft-physical-requests`。默认值为关闭，未改变原有虚拟翻译路径。

- 需求取指的 `VA line -> PA line + secure` 映射由 CRFT 在 L1I probe 中维护；候选地址有映射时直接构造带 `PAddr` 的 `HardPFReq`，跳过 CRFT MMU translation queue。
- 映射未命中的候选被丢弃并计入 `physicalMapMisses`，不会猜测物理地址，也不会调用 `translateTiming()`。
- 物理和虚拟路径共用 PFQ、cache snoop、物理行去重、owner merge、squash、fill 和 resident feedback 生命周期。
- 新增统计：`physicalMapHits`、`physicalMapMisses`、`physicalRequests`。配置入口位于 `gem5-configs/util/arguments.py`、`gem5-configs/util/cache_configs.py` 和 `gem5-configs/svr-simpoint-run-x86.py`。

实现验证使用 binary SHA256 `0e4ca836767ce9c49a692041a41846351f4c5d7794adfd6a5abb116dc2684f6c`。`/tmp/crft-physical-smoke-20261010` 中的虚拟、物理、FEC-BTB 和 Metrics V2 smoke 均通过；物理模式代表值为 `physicalMapHits=1463`、`physicalMapMisses=0`、`physicalRequests=1463`、`translationRequests=0`、`pfIssued=308`，CRFT 单元测试 `26/26`、Metrics V2 单元测试 `18/18` 通过。该证据只证明请求路径和统计生命周期闭合，不证明四个 workload 的 IPC 已改善。

正式性能验证仍需使用新的 timestamped `06_running` 目录，由用户通过 `run_experiment.sh` 启动同一 binary 的 `FDIP+CRFT` 与 `FDIP+CRFT --crft-physical-requests` 对照，重点读取 core1 的 `fetch.status::itlbWait`、`mmu.itb.exAccesses/exMisses`、CRFT translation/physical counters、IPC 和及时覆盖率。物理模式的 `physicalMapMisses`、映射覆盖范围和地址空间变化必须单独报告，不能把 smoke 的 `translationRequests=0` 外推为 workload 性能结论。
