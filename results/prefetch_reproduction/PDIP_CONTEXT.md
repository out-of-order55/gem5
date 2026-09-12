# PDIP FEC 表缩减实验上下文

## 当前目标

评估 PDIP 主表缩减到 1K entries 后的性能影响，并区分容量影响与 FEC filter、aging、utility replacement 的影响。

所有 quick-checkpoint 实验使用同一文件：

```text
results/prefetch_reproduction/fec-btb-demand-touch-quick/quick-points.csv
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
053cb86c7f  Update frontend and cache instrumentation
021e941903  Add victim BTB configuration
```

其中 `021e941903` 还修复了 `fdp-hello.py` 中重复定义 `--victim-btb-entries` 的问题。

## 后续注意事项

- 新运行应使用 profile 名称 `compact-capacity-only`，并显式指定独立输出目录。
- 汇总命令中的 `--profile name=path` 允许使用展示别名，例如 `compact-capacity-only-25pct`；绘图脚本兼容正式名和该别名。
- 只有 `stats.txt` 非空且 `gem5.log` 含 `end of SimPoint interval` 的 checkpoint 才能进入最终汇总。
- 工作区中其他 PDF、日志、结果和实验脚本未纳入上述代码提交。
