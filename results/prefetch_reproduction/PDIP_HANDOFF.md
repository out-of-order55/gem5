# PDIP 容量实验当前交接

更新时间：2026-11-04，Asia/Shanghai。仓库 `/data1/GB/gem5`，分支 `pdip`。

本文替换本文件旧内容，只记录最新交接状态。保留历史实验原始数据；不要把历史交接、八 workload 的部分结果作为完整矩阵结论。其他主题及已有脏工作树不在本次修改范围。

## 1. 用户当前目标与接手顺序

用户研究 HBE + shared-base 新目标编码 + extra64 的 L2 虚拟化容量，在 IPC 损失受限时按 workload 分配 backing 容量和相联度。L1 本地表固定，不讨论动态调整 L1。

当前最优先任务：等待已经由用户启动的 69 组补跑完成，合并原矩阵有效结果，给出全部 11 workload 的各配置 IPC、speedup、每配置 GeoMean，以及每 workload 的容量×way 图。用户已经要求完整结果，数据完成后继续验收和分析，不要再次要求确认。

1. 先看补跑 `run-status.json`，不要再启动相同补跑。
2. 严格验收补跑与原结果，建立 264 个唯一 `(workload, backing bytes, ways, sid)` 的结果映射。
3. 优先使用通过验证的补跑结果；原始被取消/不完整结果不能进入汇总。
4. 全部 264 组通过后，输出 11 workload 的结果和 GeoMean。完整结果未齐时不得发布全矩阵 GeoMean。
5. 独立的 Base PDIP 容量实验已通过 44/44；不能和虚拟化矩阵混合归一化。

## 2. 仓库与已提交代码

- `8aa8b2395f`：封装 `retry_pdip_l2_capacity.py`，预览核验、成功/失败/超时清理/取消前停止检查通过；不是正式补跑验收结论。
- `e1ab48ec49`：Base PDIP 支持 128/256/384/512 sets；384 使用除法/取模索引，保留其他模式的限制；build、SE、FS smoke 已通过。
- 工作树有大量无关已修改、删除和未跟踪文件。禁止 reset/clean、覆盖结果或批量提交。此次交接只更新本文件。

## 3. L2 虚拟化原矩阵

目录：

```text
results/prefetch_reproduction/06_running/pdip-l2-capacity-20261104-103154/
```

冻结 binary：该目录 `binary/gem5.fast`。

```text
SHA256 8b08390c33f413df1594b5a8592bda93e3a0d9f9055f28c56196c8382668d068
```

不能换成当前 `build/X86/gem5.fast`；后者已为 Base PDIP 容量功能重新编译。

| 项目 | 固定值或范围 |
|---|---|
| workload | 11 个固定 SimPoint，准确名称/sid 以原 `commands.json` 为准 |
| backing | 4/8/16/24/32/40 KiB |
| backing associativity | 4/8/16/32 ways，共 24 配置/workload |
| 总运行数 | 264 |
| L1 本地预测表 | 512 entries / 8 ways |
| 主配置 | HBE、shared-base、新编码、confidence=0、extra64 original |
| trigger | buffered trigger training；不是 Base 的 event-trigger |
| 普通 private L2 | 1MiB / 16-way / 64B line |
| BTB / L2 TLB | 8192 entries；1536 entries / 8 cycles |
| PTW cache | disabled |
| 区间 | 10M warmup + 100M measurement，CPU1 总提交指令 |
| 并发 / 单组 timeout | 48 / 12000s |

实际容量按 `bytes // 10 // ways * ways` 向下取整，因此同样 4KiB：8-way 是 408 项，16-way 是 400 项。L1 和控制状态额外，不应把 backing KiB 当成全部硬件面积。ways 的电路时序/能耗未建模。

原 runner 状态为 failed，严格验收计数 195/264：

- TATP、TPCC2、Twitter、Voter、YCSB、Kafka、Tomcat、Verilator：各 24/24。
- Smallbank：3/24；还需 21 组。
- Sibench：0/24；还需 24 组。
- Noop：严格记录 0/24；还需 24 组。

有 196 组具有正常结束日志，但 Noop 4KiB/32-way 的退出记录仍标为未完成。旧八 workload 分析容许识别这一特殊正常结束；新补跑采用严格验收，故选 69 而非 68 组。不要修改原始退出记录使它看起来通过。

原先真正 timeout 是 Smallbank 4KiB/8-way，随后 runner 全局取消其他任务；Noop 的断言是之后出现，不能说它导致最初停止。

单独手工补跑：`pdip-l2-timeout-smallbank-4k-w8-20261104-175557/`。stats 有 10M/100M，IPC=0.495174，但未保存 gem5.log/exit-status，不能单凭 stats 当成完整验收结果。新 69 组补跑包含它。

## 4. 已启动的补跑：不要重复启动

```text
results/prefetch_reproduction/06_running/pdip-l2-missing-retry-20261104-221032/
```

启动时间：2026-11-04 22:10:57 +08:00。写本文时状态 running，0/69，失败 0；这只是状态文件快照，接手应刷新。

用户执行的命令：

```bash
cd /data1/GB/gem5
python3 -u util/prefetch_reproduction/plots/03_diagnostics/retry_pdip_l2_capacity.py \
  --jobs 48 \
  --timeout 12000
```

脚本能力：自动严格验收原矩阵、只选未接受任务、新时间戳目录、不覆盖原结果、复用原冻结 binary、输入身份和运行配置文件检查、单组失败不取消其他任务、timeout/用户中断清理进程组、每组保存命令/日志/退出状态、成功后调用原 `runner.check()`。

脚本使用当前 Python 验证器，运行行为仍来自冻结 binary 与已检查的 gem5-configs。脚本原结果扫描会更新既有验证器生成的检查产物，不能认为它完全只读。

监控命令：

```bash
cd /data1/GB/gem5
cat results/prefetch_reproduction/06_running/pdip-l2-missing-retry-20261104-221032/run-status.json
```

仅预览新补跑选择（不启动 gem5、不创建新实验目录）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/retry_pdip_l2_capacity.py \
  --dry-run --jobs 48 --timeout 12000
```

注意：此脚本只扫描 `--source` 原矩阵，不会自动识别其他补跑目录。完成后再次执行会重复选择原来的 69 组，不能把再次运行当作 resume。

## 5. 完整结果的验收与归一化

原始任务清单是完整键集合；补跑 `commands.json` 给出替代的实际输出路径。合并时验证 source、冻结 binary hash、原输入身份和实际 config，而不是按目录日期合并。

必须检查：退出码 0、无 timeout/cancel、唯一 `end of SimPoint interval`、无 fatal/panic、两个完整 stats block（10M/100M）、core1 正确、PTW off、backing 和 L1/codec/extra 配置一致、元数据 reads=hits+misses、bytes=10*(reads+writes)、extra 生命周期守恒。若产生数据库必须检查 integrity。最终 runner 和 gem5 子进程都应退出。

可复用 `run_pdip_l2_capacity.check(task, original_provenance)`；task 的 run 路径必须指向选定的实际结果。再调用 `normalized_configuration()` 检查各 workload 除允许的 backing 参数外配置一致。

归一化固定为：

```text
IPC = core1.thread_0.numInsts / core1.numCycles
speedup(w, size, ways) = IPC(w,size,ways) / IPC(w,40KiB,16-way)
GeoMean(size,ways) = exp(mean_w(log(speedup(w,size,ways))))
```

- 分母是同 workload、同 binary 的虚拟化 40KiB/16-way，既不是 Base PDIP，也不是 FDIP。
- 11 个代表点等权，不能把一个点的 SimPoint weight 当成多个 workload 的权重。
- 每个配置应恰有 11 个 ratio；原始事件/周期计数不做 GeoMean。
- 输出原 IPC、reference IPC、ratio 和百分比变化，避免 loss/speedup 符号混淆。
- 为 11 workload 各生成 6×4 配置图，另生成完整 GeoMean 图；CSV 必须覆盖 264 行。
- 最终报告完成时间、264/264、补跑成功/失败/重试数和残留进程。

现有 `run_pdip_l2_capacity.py analyze` 仅接受单目录完整状态，且会对大 trace 做 shadow replay；不能直接对原 failed 根目录运行它来分析合并结果。需要独立的合并结果分析入口。IPC 分析不需要重放几 GB 的 metadata trace。

旧 `plot_pdip_l2_partial_geomean.py` 硬编码仅八 workload，不要直接当完整分析器用。已有部分图/表在原矩阵：

```text
analysis-partial-eight/
analysis-per-workload-eight/per-workload.csv
analysis-per-workload-eight/workloads/
analysis-per-workload-eight/backing-occupancy-40k.csv
```

这些只覆盖八 workload，不得重新命名为全部结果。

## 6. 当前因果分析结论与限制

相同 8-way，40KiB→4KiB：TATP IPC −1.775%，TPCC2 +0.469%，Twitter +0.055%，Voter −0.517%，YCSB −0.130%，Kafka +1.513%，Tomcat +0.031%，Verilator −0.293%。这不是相对 40KiB/16-way 的最终表。

- 缩小 backing 释放普通 L2 空间：984KiB→1020KiB，增加 36KiB（3.66%）。实现按 `(way,set)` 排序预留，4KiB/40KiB 分别在前 64/640 个物理 set 各占一个 way，不是均匀容量折减。
- TPCC2 数据 demand miss −7.45%、数据 miss 累计延迟 −9.88%、PDIP accepted −48.61%、unused −51.84%；支持容量/预取干扰权衡，但无法分离贡献。
- Kafka +1.51% 对应 Rename blocked 少 3.069M 周期、FTQ locked 少 1.879M，I-cache wait 反而多 0.070M；总周期少 1.931M。流水线计数有重叠，不能相加做贡献分解；尚未证明“少预取→少 ROB 阻塞”的因果关系。
- Kafka 40KiB/8-way 用户指令 73.139M，4KiB/8-way 73.686M。不要用另一组 4KiB/16-way 用户指令 66.212M 来解释这 +1.51%。24 配置存在约 127–130M/140–141M 周期两群，动态路径变化已观察到，具体系统调用/调度/锁路径未定位。
- 全部 Java workload 都 taskset 到 CPU1，不是 Kafka 特例。BenchBase 是 Java21，Kafka/Tomcat 是 Java11，Verilator 也绑定 CPU1。taskset 不等于单线程，且不约束已独立运行的 MariaDB 服务。没有证据把本次 Kafka 归因为其他核心上的客户端。
- `normalPriorityWaits` 是元数据被普通 L2 流量阻挡，不是 CPU 被元数据阻挡的停顿周期。
- demandMisses::total 含预取请求；纯 demand 必须取 requestor 的 core1.inst/core1.data 项。
- 40KiB/16-way core1 ROI 末占用：TATP2380、TPCC4095、Twitter46、Voter1573、YCSB57、Kafka1959、Tomcat1495、Verilator1774/4096。占用包括冷记录，不等于有用工作集。4KiB 没有对应 trace/resident counter，不能冒充实测占用。

若继续归因，需要记录提交 PC/用户内核态、FTQ 锁定 PC/原因/持续时间、Rename 阻塞原因和 ROB 头指令。正式新实验由用户启动，不能自行跑。

## 7. 独立的 Base PDIP 容量实验

```text
results/prefetch_reproduction/06_running/base-pdip-capacity-128to512-20261104-192527/
```

最新状态：44/44，state complete，失败 0，重试 0，残留进程 []；结束于 2026-11-04 22:04:57 +08:00。`analysis/validation.json` 显示 passed=true。已有 `analysis/per-workload.csv`、`geomean.csv`、`base-capacity-ipc.png/pdf`，接手后可直接检查这些产物；不能称它还在运行。

配置：Base PDIP、8-way、sets=128/256/384/512；按每行88bit分别为11/22/33/44KiB；无虚拟化/shared-base/extra，event-trigger，PTW off，10M/100M。分母是同一新 binary 的 Base PDIP 512sets×8ways，不是上述虚拟化的40KiB/16-way。

runner：`util/prefetch_reproduction/plots/03_diagnostics/run_base_pdip_capacity.py`。

当前新 binary SHA256：`15e1eec9a2d86350928d221707c7f42af664c5379a4ff2cad65de711e3755b86`。以该实验 provenance 为最终依据。384 的除法/取模面积和时序未建模。

## 8. 后续工作纪律

用户要求命令时优先给已有脚本命令，不为给命令重复做全套审计或新建实验文档。默认10M/100M、timeout12000、最大48并发、PTW off。不要动 L1，不要混淆 Base 与虚拟化 binary。完整矩阵验收前保持输出在06_running；完成验收后才按分类迁移，并同步所有实际路径。未经用户请求不修改 memory。
