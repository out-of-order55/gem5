# PDIP FEC 表缩减实验上下文

## 当前目标

评估 PDIP 主表缩减到 1K entries 后的性能影响，并区分容量影响与 FEC filter、aging、utility replacement 的影响。

所有 quick-checkpoint 实验使用同一文件：

```text
results/prefetch_reproduction/04_btb_fec_btb/fec-btb-demand-touch-quick/quick-points.csv
```

默认 warmup/measurement 为 `10M/100M` instructions，并使用 `--jobs 16 --timeout 12000`。性能统计使用 core1：

```text
board.processor.cores1.core.thread_0.numInsts
board.processor.cores1.core.numCycles
```

## Profile

| Profile | 表配置 | 训练概率 | Filter | Aging | Utility replacement |
|---|---:|---:|---|---|---|
| baseline | 512 x 8 | 25% | off | off | off |
| deterministic | 512 x 8 | 100% | off | off | off |
| confirmed | 512 x 8 | 100% | on | on | on |
| compact | 256 x 4 | 100% | on | on | on |
| compact-no-aging | 256 x 4 | 100% | on | off | on |
| compact-capacity-only | 256 x 4 | 25% | off | off | off |
| compact-bloom | 256 x 4 | 100% | counting Bloom confirmation | off | off |

`compact-capacity-only` 是当前用于隔离容量影响的正式 profile：只改变表容量，保留 baseline 的 25% training probability。关闭新增机制不等于没有 PDIP 基础逻辑；表满时仍使用原有 NRU 替换、目标去重和预取发射逻辑。

## 当前实验产物

25% 纯容量实验：

```text
results/prefetch_reproduction/eval-pdip-compact-capacity-only-25pct
```

汇总和图：

```text
results/prefetch_reproduction/eval-pdip-summary-capacity-only-25pct/per-workload.csv
results/prefetch_reproduction/eval-pdip-summary-capacity-only-25pct/count-weighted.csv
results/prefetch_reproduction/eval-pdip-summary-capacity-only-25pct/per-workload-ipc.png
results/prefetch_reproduction/eval-pdip-summary-capacity-only-25pct/pdip-fec-eval.png
```

该实验已完成全部 11 个 quick checkpoints。

Counting Bloom confirmation 实验：

```text
results/prefetch_reproduction/eval-pdip-compact-bloom
results/prefetch_reproduction/eval-pdip-summary-bloom/per-workload.csv
results/prefetch_reproduction/eval-pdip-summary-bloom/count-weighted.csv
results/prefetch_reproduction/eval-pdip-summary-bloom/per-workload-ipc.png
results/prefetch_reproduction/eval-pdip-summary-bloom/pdip-fec-eval.png
```

该实验同样完成全部 11 个 quick checkpoints，但它使用的是第一版 counting
Bloom 实现。源码现已改为第二版 victim-Bloom 设计：64-entry exact L0 候选表；
L0 victim 写入四个 4096-bit 的 rotating L1 Bloom generation。L1 每 256 epoch
切换一次，最多保留约 1024 epoch；它是 bit Bloom，hit 后不再递减共享状态。
第二版尚未运行，因此上述既有 Bloom 数值不能用于评价新实现。Bloom false positive
仍需通过 shadow exact history 单独量化。

### 第二版 victim-Bloom 运行结果

第二版实验已经使用同一 quick-points 文件完成 11/11 个 workload：

```text
results/prefetch_reproduction/eval-pdip-victim-bloom
results/prefetch_reproduction/eval-pdip-summary-victim-bloom/per-workload.csv
results/prefetch_reproduction/eval-pdip-summary-victim-bloom/count-weighted.csv
results/prefetch_reproduction/eval-pdip-summary-victim-bloom/per-workload-ipc.png
results/prefetch_reproduction/eval-pdip-summary-victim-bloom/pdip-fec-eval.png
```

第二版为 64-entry exact L0 + 4 x 4096-bit rotating L1 Bloom。L0 满时才将
victim 写入当前 Bloom generation；L1 hit 直接确认训练，不修改共享计数器。
整体结果（相对于 baseline 的普通几何平均）为：

```text
IPC / baseline    = 0.983329
cycles / baseline = 1.016954
```

作为对照，1K/25% 纯容量 profile 为 `0.987504 / 1.012654`。因此当前
victim-Bloom 版本相对纯容量 profile 没有恢复性能，IPC 低约 0.426 个百分点，
cycles 高约 0.425 个百分点；不能据此宣称 Bloom 优于容量-only。

逐 workload 的 IPC / cycles（相对 baseline）为：

```text
verilator             1.001161 / 0.998841
kafka.final            0.957547 / 1.044336
benchbase-tpcc2        0.945718 / 1.057397
tomcat.dacapo-new      1.000148 / 0.999852
benchbase-ycsb         0.996849 / 1.003161
benchbase-twitter      1.002946 / 0.997062
benchbase-voter        0.995874 / 1.004143
benchbase-smallbank    0.978574 / 1.021895
benchbase-tatp         0.990888 / 1.009196
benchbase-sibench      0.988406 / 1.011730
benchbase-noop         0.960574 / 1.041045
```

count-weighted counters：`fecFilterAllocations=134535`、
`fecFilterConfirmations=142856`、`fecFilterDrops=134535`，
`bloomVictimPromotions` 等 Bloom 专属统计已经写入各 checkpoint 的
`stats.txt`。确认数可以超过 allocation，因为 victim promotion 后的 Bloom
命中不再对应一次新的 L0 allocation。

面积口径需要特别区分：汇总 CSV 中的 `estimated_storage_bits=92160`
只代表 256 x 4 主表，未计入 Bloom。L1 Bloom 本身为 16384 bits（2 KiB），
所以不计 L0 元数据时总量至少为 108544 bits，相对 baseline 的 368640 bits
约为 70.56% reduction，而不是 75%。L0 exact FIFO 的 tag/target/状态位还需
按实际硬件编码另行计入。

## 数据口径

`ipc_geomean_vs_baseline` 和 `cycles_geomean_vs_baseline` 是对 11 个 workload 的相对值做普通几何平均：

```text
exp(mean(log(metric_workload / metric_baseline)))
```

`count-weighted.csv` 中的原始 counters 是跨 workload 求和；总 IPC 则为 `sum(insts) / sum(cycles)`。因此不能把 `replacement_rate` 或总计数误读成 IPC geomean。

当前 `compact-capacity-only-25pct` 的关键 geomean：

```text
IPC / baseline    = 0.987504
cycles / baseline = 1.012654
storage reduction = 75%
```

其中 `replacement_rate = 0.973590`，它不是 IPC geomean。

`compact-bloom` 对比相同 1K/25% 的纯容量 profile：

```text
IPC / baseline                  = 0.990792
cycles / baseline               = 1.009293
IPC improvement vs capacity-only = 0.333%
replacement rate: 0.973590 -> 0.930261
filter confirmations / allocations = 141094 / 146680 = 96.192%
storage reduction (PDIP table)  = 75%
```

它恢复了 Kafka、Twitter、Sibench 等 workload 的大部分容量退化，但 Voter 和
YCSB 相对纯容量 profile 退化；因此当前结果证明该近似 confirmation 值得继续
研究，不足以声称 Bloom false positive 或硬件面积已被验证。

## TPCC2 记录

在 25% 纯容量实验中：

```text
IPC / baseline    = 0.999010
cycles / baseline = 1.000991
```

因此 TPCC2 基本持平。此前 100% training 的旧实验曾显示较高收益，但不能用于隔离纯容量效果；旧产物保留在：

```text
results/prefetch_reproduction/eval-pdip-compact-capacity-only
```

## 代码提交

```text
f26706b20b  Evaluate compact PDIP capacity profile
 b0fc690ea1  Add optional counting Bloom filter for PDIP
053cb86c7f  Update frontend and cache instrumentation
021e941903  Add victim BTB configuration
```

其中 `021e941903` 还修复了 `fdp-hello.py` 中重复定义 `--victim-btb-entries` 的问题。

## 后续注意事项

- 新运行应使用 profile 名称 `compact-capacity-only`，并显式指定独立输出目录。
- 汇总命令中的 `--profile name=path` 允许使用展示别名，例如 `compact-capacity-only-25pct`；绘图脚本兼容正式名和该别名。
- 只有 `stats.txt` 非空且 `gem5.log` 含 `end of SimPoint interval` 的 checkpoint 才能进入最终汇总。
- 工作区中其他 PDF、日志、结果和实验脚本未纳入上述代码提交。

## 三 bank counting-Bloom 实现

源码已进一步切换为三个等宽的 2-bit counting-Bloom bank，主表仍为
`256 x 4`：

```text
B0: 16K counters，16 epoch 到期后 promotion 到 B1
B1: 16K counters，64 epoch 到期后 promotion 到 B2
B2: 16K counters，256 epoch 到期后清除
```

Bloom 总存储为 `3 x 16K x 2 bit = 12 KiB`。三个 bank 必须等宽，因为纯
Bloom 只保存 hash counter，不保存原始 correlation；不同宽度无法在 victim
promotion 时重新计算目标 hash。promotion 采用逐 counter 的饱和计数合并。

当前 `eval-pdip-victim-bloom` 结果属于上一版 `L0 + rotating bit Bloom`，
不能用于评价该三 bank 实现。新实现需要使用独立输出目录重新运行。

### 三 bank counting-Bloom 结果

三 bank 版本已使用与其他 profile 相同的 11 个 quick checkpoint 完成：

```text
results/prefetch_reproduction/eval-pdip-compact-bloom-tiered
results/prefetch_reproduction/03_diagnostics/eval-pdip-summary-tiered-bloom/per-workload.csv
results/prefetch_reproduction/03_diagnostics/eval-pdip-summary-tiered-bloom/count-weighted.csv
results/prefetch_reproduction/03_diagnostics/eval-pdip-summary-tiered-bloom/per-workload-ipc.png
results/prefetch_reproduction/03_diagnostics/eval-pdip-summary-tiered-bloom/pdip-fec-eval.png
```

相对 512 x 8 / 25% baseline 的普通逐 workload IPC 几何平均：

```text
profile                       IPC       cycles
1K capacity-only / 25%     0.987504   1.012654
1K + tiered counting-Bloom 0.991550   1.008522
```

因此该 Bloom 实现相对纯 1K 容量缩减恢复约 0.410% IPC，仍比 baseline
低约 0.845%。它将 count-weighted 主表替换数从 88400 降为 15494，但会
抑制训练：issued 从 26462440 降至 19648730。最明显的改善是 TPCC2
(`1.023343`) 和 Kafka (`0.998612`)；Noop (`0.960833`)、Sibench
(`0.976017`) 与 Smallbank (`0.973742`) 仍然低于 baseline。

面积按逻辑硬件位数计：主表为 `256 x 4 x 90 = 92160 bits`（11.25 KiB）；
三组 Bloom counter 为 `3 x 16384 x 2 = 98304 bits`（12 KiB）；128-entry
L0 按两条 64-bit 地址计为 16384 bits（2 KiB，不含 FIFO 指针）。总计
206848 bits（25.25 KiB），相对于 baseline 的 368640-bit（45 KiB）主表
减少 43.88%。汇总脚本现将主表和 confirmation filter 存储分别写入
`main_table_storage_bits` 与 `confirmation_storage_bits`，不再把 Bloom
profile 错标为 0% storage reduction。
