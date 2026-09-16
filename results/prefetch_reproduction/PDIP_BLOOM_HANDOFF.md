# PDIP Bloom / Replacement Experiment Handoff

更新时间：2026-09-16

## 目标与口径

本轮工作研究 PDIP 容量、FEC 全周期 event-count 分布，以及 1024-entry PDIP 的 replacement 收益和误判风险。

- 性能 IPC 固定读取 `board.processor.cores1.core.ipc`。core1 才是运行目标 workload 的核心。
- FEC monitor 固定读取 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`。
- FEC event-count 是一个 unique FEC line 在整个仿真周期内的累计 FEC 发生次数，不按 epoch 重置。
- 完成判据为对应 `gem5.log` 含 `end of SimPoint interval`。`stats.txt` 在运行中也可能出现，不能单独作为完成判据。
- 所有容量及 replacement 对比使用 `01_baseline/eval-pdip-baseline/quick-points.csv` 中的 11 个 workload/SimPoint。

## 当前 Bloom 实现

当前 `--pdip-fec-bloom-filter` 并非单层 Bloom，而是 tiered counting-Bloom confirmation path：

1. L0 exact FIFO candidate queue：128 个 `(trigger, target)` correlation。
2. 三个 counting-Bloom victim bank：每个 16384 个 `uint8_t` counter，8 hash。
3. L0 满时，最老 correlation 的 8 个 hash counter 加入 Bank 0。
4. FEC epoch aging：Bank 0 每 16 epoch promotion 到 Bank 1 并清空；Bank 1 每 64 epoch promotion 到 Bank 2 并清空；Bank 2 每 256 epoch 清空。
5. L0 exact hit 或任一 Bloom bank 的 8 个 counter 均非零时，confirmation 成功，允许训练 PDIP 主表。
6. `fecBloomShadowSeen`/`fecBloomShadowVectors` 是仅统计 TP/FP/hash collision 的 shadow，不参与 decision path。

关键实现：

- `src/mem/cache/prefetch/pdip.hh`
- `src/mem/cache/prefetch/pdip.cc`

结构图：

- `pdip-tiered-bloom-structure.png`
- `pdip-tiered-bloom-structure.pdf`
- 生成脚本：`util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_tiered_bloom_structure.py`

注意：`capacity-bloom-2048` 与 `tiered-bloom-2048` 的 runner 参数完全相同：`256 sets x 8 ways`、100% training、confirmation、Bloom。因此两者 IPC 一致不是随机实验现象，不能作为 plain Bloom 与 tiered Bloom 的对比。

## 容量实验

runner profile 位于：`util/prefetch_reproduction/run_prefetchers.py`。

| Profile | Main PDIP table | Training | Confirmation/Bloom |
|---|---:|---:|---|
| `capacity-512` | 64 x 8 = 512 | 25% | no |
| `capacity-1024` | 128 x 8 = 1024 | 25% | no |
| `capacity-1536` | 192 x 8 = 1536 | 25% | no |
| `capacity-2048` | 256 x 8 = 2048 | 25% | no |
| `capacity-bloom-{512,1024,1536,2048}` | corresponding 8-way size | 100% | yes |
| `tiered-bloom-2048` | 256 x 8 = 2048 | 100% | same current Bloom path |
| `tiered-bloom-4096` | 512 x 8 = 4096 | 100% | same current Bloom path |

有效容量 IPC geomean（相对 4K PDIP baseline）：

| Config | Relative IPC |
|---|---:|
| PDIP-512 | 0.982614 |
| PDIP-1024 | 0.993445 |
| PDIP-2048 | 0.994145 |
| Bloom-512 | 0.980706 |
| Bloom-1024 | 0.990496 |
| TieredBloom-2048 | 0.999431 |
| TieredBloom-4096 | 1.005664 |

结果：

- `pdip-capacity-all-breakdown.csv`
- `pdip-capacity-all-ipc.png` / `.pdf`
- `pdip-capacity-fec-breakdown.png` / `.pdf`
- 汇总脚本：`util/prefetch_reproduction/summarize_all_pdip_capacity.py`
- 绘图脚本：`util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_all_pdip_capacity_breakdown.py`

`1536` 旧实验不完整，不进入以上最终图和汇总。

## Replacement shadow instrumentation

为评估 replacement 本身而非修改 replacement 行为，已在 `PriorityDirectedPrefetcher` 加入只读 shadow 统计：

- 每次真实 table replacement 记录 victim 的 trigger、全生命周期 training `eventCount` 与 replacement epoch。
- 后续 trigger lookup 记录 victim 是否 reused，以及 1/4 FEC epoch 内是否 reused。
- 后续 train 同 trigger 记录 victim 是否 reinserted。
- 新 entry 插入后若在被替换前从未 lookup，记为 dead insertion。
- 新 entry 后续 lookup，记为 useful insertion。此处 useful 仅代表 predictor lookup，不代表 L1I prefetch useful。

新增 stats：

```text
replacementVictimsTotal
replacementVictimsOneToFourEvents
replacementVictimsFiveToSixteenEvents
replacementVictimsSeventeenPlusEvents
replacementVictimsReused
replacementVictimsReusedWithin1Epoch
replacementVictimsReusedWithin4Epochs
replacementVictimsReinserted
replacementDeadInsertions
replacementUsefulInsertions
```

对应实现文件：

- `src/mem/cache/prefetch/pdip.hh`
- `src/mem/cache/prefetch/pdip.cc`

构建已验证：

```bash
scons -j2 build/X86/gem5.fast
```

## 已完成的 1024-entry replacement 实验

裸 PDIP：

```text
results/prefetch_reproduction/02_final_pdip_bloom/pdip-replacement-1024-v1
128 sets x 8 ways, 25% training
```

Bloom + PDIP：

```text
results/prefetch_reproduction/02_final_pdip_bloom/pdip-replacement-bloom-1024-v1
128 sets x 8 ways, 100% training, confirmation + tiered 8-hash Bloom
```

两组均已完成 11/11 workload。`benchbase-smallbank` 因原 runner 默认 timeout 单独以 `--timeout 0` 补跑完成。

全 workload 汇总：`02_final_pdip_bloom/pdip-replacement-1024-breakdown.csv`

| Metric | Bare PDIP 1024 | Bloom + PDIP 1024 |
|---|---:|---:|
| Table insertions | 77,944 | 97,153 |
| Table replacements | 75,502 | 94,682 |
| 1-4 event victims | 95.46% | 95.12% |
| Victim reuse rate | 80.98% | 84.28% |
| Reused within 1 epoch | 0.41% | 1.25% |
| Reused within 4 epochs | 1.09% | 3.14% |
| Victim reinsert rate | 87.81% | 95.38% |
| Dead insertion rate | 7.46% | 11.05% |
| Inserted entry later lookup | 92.56% | 88.90% |

逐 workload 结果：

- `02_final_pdip_bloom/pdip-replacement-1024-per-workload.csv`
- `02_final_pdip_bloom/pdip-replacement-1024-per-workload.png` / `.pdf`
- 绘图脚本：`util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_replacement_per_workload.py`

## 解释与后续方向

当前 evidence 不支持简单规则“event count <= 4 就淘汰”：虽然约 95% replacement victim 属于 1-4 event，但其后续 reuse rate 为 81%-84%，说明低 event count 不等于无价值。

较可靠的下一步：

1. 保持当前 shadow instrumentation，添加 entry-level `lastLookupEpoch`、target count 与 prefetch outcome attribution。
2. 定义 replacement score，联合使用 recency、utility、event count、target count。
3. 先跑 replacement-policy 消融：NRU（当前）、utility replacement、entry aging、utility + aging。
4. 只有在建立 issue -> useful/late/unused attribution 后，才计算严格 replacement net gain。
5. 若要比较 plain Bloom 与 tiered Bloom，必须实现独立 plain-Bloom mode（例如单 bank、无 L0、无 promotion），当前 profile 名称不足以构成该比较。

## 常用命令

重新运行 1024 replacement instrumentation：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile capacity-1024 --fec-monitor --jobs 2 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/02_final_pdip_bloom/pdip-replacement-1024-v1

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile capacity-bloom-1024 --fec-monitor --jobs 2 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/02_final_pdip_bloom/pdip-replacement-bloom-1024-v1
```

重新生成图：

```bash
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_replacement_per_workload.py
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_tiered_bloom_structure.py
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_all_pdip_capacity_breakdown.py
```
