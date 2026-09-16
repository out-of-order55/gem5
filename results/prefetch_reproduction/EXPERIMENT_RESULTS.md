# 当前实验结果整理

更新时间：2026-09-16

本文仅整理 `results/prefetch_reproduction/` 中目前保留的结果。结论按证据状态分类：**已完成**表示全部 11 个 workload/SimPoint 的 `gem5.log` 均含 `end of SimPoint interval`；**进行中**不使用运行中生成的 `stats.txt` 下结论；**历史诊断**仅可用于定位问题，不能升级为最终性能或 FEC-line 结论。

## 统一实验口径

- workload/SimPoint 集合：`01_baseline/eval-pdip-baseline/quick-points.csv` 中的 11 项：noop、sibench、smallbank、tatp、tpcc2、twitter、voter、ycsb、kafka、tomcat、verilator。
- IPC 读取 `board.processor.cores1.core.ipc`，即运行目标 workload 的 core1。
- FEC monitor 读取 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`。
- 当前 tiered Bloom 为确认路径：L0 精确 FIFO（128 个 `(trigger,target)` correlation）加 3 个 counting-Bloom bank（各 16,384 个 `uint8_t` counter、8 hash）；bank 的 aging 周期依次为 16/64/256 FEC epoch。详细定义见 [PDIP_BLOOM_HANDOFF.md](PDIP_BLOOM_HANDOFF.md)。
- 本轮 instrumentation 已在提交 `148ad01542` 中固化。它增加 Bloom shadow、replacement shadow、line-event bucket，以及 FDIP 物理 FEC-line recurrence 统计；未包含用户工作区中已有的未提交 runner 修改。

## 已完成：容量与 Tiered Bloom 性能

原始结果：[`pdip-capacity-queue-v1/`](02_final_pdip_bloom/pdip-capacity-queue-v1/)、[`tiered-bloom-2048-8way-v1/`](02_final_pdip_bloom/tiered-bloom-2048-8way-v1/)、[`tiered-bloom-4096-8way-v1/`](02_final_pdip_bloom/tiered-bloom-4096-8way-v1/)。汇总数据与图：[`pdip-capacity-all-breakdown.csv`](02_final_pdip_bloom/pdip-capacity-all-breakdown.csv)、[`pdip-capacity-all-ipc.png`](02_final_pdip_bloom/pdip-capacity-all-ipc.png)、[`pdip-capacity-fec-breakdown.png`](02_final_pdip_bloom/pdip-capacity-fec-breakdown.png)。

下表为相对 4K PDIP baseline 的 11-workload IPC geomean。

| 配置 | 主表容量 | training | 相对 IPC geomean |
|---|---:|---:|---:|
| PDIP-512 | 64 x 8 = 512 | 25% | 0.982614 |
| PDIP-1024 | 128 x 8 = 1024 | 25% | 0.993445 |
| PDIP-2048 | 256 x 8 = 2048 | 25% | 0.994145 |
| Bloom-512 | 64 x 8 = 512 | 100% + confirmation | 0.980706 |
| Bloom-1024 | 128 x 8 = 1024 | 100% + confirmation | 0.990496 |
| TieredBloom-2048 | 256 x 8 = 2048 | 100% + confirmation | 0.999431 |
| TieredBloom-4096 | 512 x 8 = 4096 | 100% + confirmation | 1.005664 |

结论：在这组基准和配置下，4096-entry tiered Bloom 的 geomean 比 4K PDIP baseline 高 0.5664%；2048-entry tiered Bloom 接近 baseline（-0.0569%）。这是一组容量/配置联合比较，不能单独归因于 Bloom。

限制：`capacity-bloom-2048` 和 `tiered-bloom-2048` 的 runner 参数相同，因此不能把二者视为 plain Bloom 与 tiered Bloom 的独立对照。1536-entry 旧实验不完整，未进入最终汇总。

复现命令（在 `/data1/GB/gem5` 执行；先写入 `06_running/`，全量完成后再迁入 `02_final_pdip_bloom/`）：

```bash
python3 util/prefetch_reproduction/run_capacity_queue.py \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out-root results/prefetch_reproduction/06_running/pdip-capacity-queue-reproduction \
  --max-active 2 --jobs 8 --timeout 12000

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-2048 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/tiered-bloom-2048-reproduction

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-4096 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/tiered-bloom-4096-reproduction

find results/prefetch_reproduction/06_running/pdip-capacity-queue-reproduction \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/summarize_all_pdip_capacity.py
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_all_pdip_capacity_breakdown.py
```

## 已完成：Tiered Bloom 对单次 correlation 的抑制

原始结果与图：[`pdip-tiered-bloom-singleton-2048-v2/`](02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2/)、[`bloom-singleton-suppression.csv`](02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2/bloom-singleton-suppression.csv)、[`bloom-singleton-suppression.png`](02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2/bloom-singleton-suppression.png)。配置为 256 x 8 PDIP、100% training、当前 tiered Bloom confirmation path，11/11 完成。

- measurement window 内仅出现一次的 `(trigger,target)` correlation：34,892。
- 该唯一出现被确认路径抑制：34,701，比例 **99.4526%**。
- 被 victim Bloom 路径放行的单次 correlation：80，比例 0.2293%。

| workload | 单次 correlation | 被抑制 | 抑制比例 |
|---|---:|---:|---:|
| noop | 1,662 | 1,650 | 99.2780% |
| sibench | 830 | 824 | 99.2771% |
| smallbank | 2,324 | 2,314 | 99.5697% |
| tatp | 2,564 | 2,557 | 99.7270% |
| tpcc2 | 15,091 | 15,073 | 99.8807% |
| twitter | 562 | 536 | 95.3737% |
| voter | 3,777 | 3,743 | 99.0998% |
| ycsb | 477 | 452 | 94.7589% |
| kafka | 3,289 | 3,275 | 99.5743% |
| tomcat | 2,694 | 2,667 | 98.9978% |
| verilator | 1,622 | 1,610 | 99.2602% |

结论：当前确认路径会拒绝绝大多数 measurement-window 中只出现一次的 **correlation key**。该 key 是 `(trigger,target)`，不是 FEC physical line；此结果说明训练入口的选择性，**不单独证明 IPC 改善或预取有用性**。

复现命令（新运行完成后迁入 `02_final_pdip_bloom/`；后两条为已归档数据的汇总/绘图）：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-2048 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-tiered-bloom-singleton-2048-reproduction

find results/prefetch_reproduction/06_running/pdip-tiered-bloom-singleton-2048-reproduction \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/analyze_pdip_bloom_singletons.py
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_bloom_singleton_suppression.py
```

## 已完成：1024-entry replacement shadow 观察

原始结果：[`pdip-replacement-1024-v1/`](02_final_pdip_bloom/pdip-replacement-1024-v1/) 与 [`pdip-replacement-bloom-1024-v1/`](02_final_pdip_bloom/pdip-replacement-bloom-1024-v1/)，均 11/11 完成。聚合数据与逐 workload 图：[`pdip-replacement-1024-breakdown.csv`](02_final_pdip_bloom/pdip-replacement-1024-breakdown.csv)、[`pdip-replacement-1024-per-workload.csv`](02_final_pdip_bloom/pdip-replacement-1024-per-workload.csv)、[`pdip-replacement-1024-per-workload.png`](02_final_pdip_bloom/pdip-replacement-1024-per-workload.png)。

| 指标 | Bare PDIP 1024 | Bloom + PDIP 1024 |
|---|---:|---:|
| table insertion | 77,944 | 97,153 |
| table replacement | 75,502 | 94,682 |
| 1-4 event victim 占比 | 95.46% | 95.12% |
| victim 后续 reuse 率 | 80.98% | 84.28% |
| 1 epoch 内 reuse 率 | 0.41% | 1.25% |
| 4 epoch 内 reuse 率 | 1.09% | 3.14% |
| victim reinsert 率 | 87.81% | 95.38% |
| dead insertion 率 | 7.46% | 11.05% |
| inserted entry 后续被 lookup | 92.56% | 88.90% |

结论：约 95% 的被替换项生命周期 event count 为 1-4，但其后续 reuse 仍为 81%-84%，所以不能使用“低 event count 即无价值”的 replacement 规则。上述 useful/dead 仅表示 predictor lookup，尚未建立 issue-to-useful/late/unused 的预取归因，不能据此判断 net gain 或替换策略优劣。

复现命令（运行后将两个目录迁入 `02_final_pdip_bloom/`，再执行汇总/绘图）：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile capacity-1024 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-replacement-1024-reproduction

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile capacity-bloom-1024 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-replacement-bloom-1024-reproduction

find results/prefetch_reproduction/06_running/pdip-replacement-1024-reproduction \
  results/prefetch_reproduction/06_running/pdip-replacement-bloom-1024-reproduction \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_replacement_per_workload.py
```

## 进行中：FDIP 物理 FEC-line 相邻发生间隔

运行目录：[`fdip-fec-line-gap-v1/`](fdip-fec-line-gap-v1/)；因 runner 正在写入，该目录待结束后再迁入 `06_running/`。运行命令为：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/fdip-fec-line-gap-v1

find results/prefetch_reproduction/fdip-fec-line-gap-v1 -name gem5.log -print0 \
  | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l
```

本次检查时为 **7/11 完成**，仍不可对剩余 workload 缺失的部分形成全量比例或最终图。完成后将读取 core1 monitor 的 `fecLineRepeatPairs`、`fecLineRepeatEpochs`、`fecLineRepeatSameEpoch`、`fecLineRepeatAfter1Epoch`、`fecLineRepeatAfter2To3Epochs`、`fecLineRepeatAfter4To7Epochs`、`fecLineRepeatAfter8To15Epochs`、`fecLineRepeatAfter16PlusEpochs`，并按相邻两次同一物理 I-cache line 的 finalized FEC 事件 epoch 差值绘图。

这里刻意采用 FDIP `--fec-monitor`：统计点位于 PDIP training gate 之前，因而测的是原始 FEC line recurrence。`03_diagnostics/eval-pdip-compact-gap/` 的旧图是 PDIP exact-filter `(trigger,target)` confirmation gap，不能替代本项，也不能称为 FEC line recurrence。

## 已保留的历史诊断结果

以下目录保留用于追溯和调试，不纳入上面的最终容量、单例抑制或 replacement 结论：

| 主题 | 目录 | 可回答的问题 | 不能回答的问题 |
|---|---|---|---|
| PDIP compact/Bloom 试验链 | `03_diagnostics/eval-pdip-compact-*`、`03_diagnostics/eval-pdip-summary-*`、`05_smoke_setup/smoke-pdip-compact*` | 参数、Bloom shadow、confirmation 行为的演进 | 当前 tiered-Bloom 的独立性能结论 |
| PDIP correlation gap | `03_diagnostics/eval-pdip-compact-gap/` | `(trigger,target)` confirmation 的间隔诊断 | FEC physical-line recurrence |
| FEC event/candidate breakdown | `03_diagnostics/eval-fdip-fec/`、`03_diagnostics/fdip-quick-*`、`03_diagnostics/pdip-fec-cause-*` | FEC 事件来源与 event-count bucket 的诊断 | 新 FDIP 相邻 physical-line epoch-gap 的最终分布 |
| 动态 FEC 状态 | `03_diagnostics/dynamic-fec-state/` | FEC 状态机/候选路径调试 | Bloom 或 replacement 的性能归因 |

## 独立 BTB / FEC-BTB 探索

这些结果不与 PDIP Bloom 合并解释。入口汇总为 [`btb-configs-geomean.csv`](04_btb_fec_btb/btb-configs-geomean.csv) 和 [`btb-configs-geomean.png`](04_btb_fec_btb/btb-configs-geomean.png)，涉及 `04_btb_fec_btb/primary-btb-*`、`04_btb_fec_btb/fec-btb-*`、`04_btb_fec_btb/pdip-btb-*` 等目录。

其中 CSV 的 10-workload geomean speedup（相对 PDIP）为：primary BTB 8704 为 1.0023、primary BTB 16384 为 1.1104、victim BTB 512 为 1.0490、FEC-BTB 512 all-direct 为 1.0021。它们是独立 BTB 配置的快速对比；需要以各目录的完整性、配置一致性和基线匹配为前提复验，不能外推为 tiered Bloom 收益。

## 结果使用建议

1. 对外报告 Bloom 选择性时，使用“34,701 / 34,892 单次 `(trigger,target)` correlation 被抑制（99.4526%）”，并附带它不是 FEC-line 指标的说明。
2. 对外报告性能时，使用容量实验的 IPC geomean 表，并明确 4K PDIP baseline、11 workload、及 Bloom 与容量同时变化的限制。
3. 对 FEC line 两次出现间隔的结论，等待 `fdip-fec-line-gap-v1/` 全部完成并产出专用 CSV/PNG/PDF 后再写入；不要复用 PDIP compact-gap 图。
4. 对 replacement，只报告目前的 shadow 观察；在加入预取 outcome attribution 并完成 policy ablation 前，不主张新的 replacement policy。
