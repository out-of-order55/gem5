# PDIP/FEC 实验交接文档

更新时间：2026-09-19

本文用于交接当前 PDIP/FEC 实验工作。内容只记录代码结构、运行入口、已有产物和后续操作；不包含单 Trigger 多 Target 的原因分析。

## 1. 工作目录和代码状态

仓库：

```text
/data1/GB/gem5
```

当前工作树包含多项实验性修改。不要使用 `git reset --hard` 或大范围 checkout 清理工作区。重点文件如下：

| 文件 | 作用 |
|---|---|
| `src/mem/cache/prefetch/pdip.cc` | PDIP 主逻辑、FEC 训练、Trigger/Target 关联、统计 |
| `src/mem/cache/prefetch/pdip.hh` | PDIP 数据结构和统计声明 |
| `src/mem/cache/prefetch/pdip_v1.cc` | Target dictionary V1 功能模型 |
| `src/mem/cache/prefetch/pdip_v1.hh` | Target dictionary V1 接口和结构 |
| `src/mem/cache/prefetch/Prefetcher.py` | SimObject 参数定义 |
| `gem5-configs/util/arguments.py` | 命令行参数定义 |
| `gem5-configs/util/cache_configs.py` | 将参数连接到 cache/prefetcher |
| `gem5-configs/svr-simpoint-run-x86.py` | SimPoint 运行配置 |
| `util/prefetch_reproduction/run_prefetchers.py` | workload/profile 批量运行入口 |
| `util/prefetch_reproduction/plots/` | 统计分析和绘图脚本 |

相关设计文档：

```text
results/prefetch_reproduction/PDIP_CONTEXT.md
results/prefetch_reproduction/PDIP_QUERY_RELATIVE_XOR_DESIGN.md
results/prefetch_reproduction/PDIP_TARGET_DICTIONARY_DESIGN.md
results/prefetch_reproduction/PDIP_BLOOM_HANDOFF.md
```

`PDIP_QUERY_RELATIVE_XOR_DESIGN.md` 是当前已实现的单 Trigger 多 Target 编码方案；
它不解决多 Trigger 单 Target。`PDIP_TARGET_DICTIONARY_DESIGN.md` 则描述共享 Target
dictionary V1，两者是替代性的 target layout，面积和实验结论不可混用。

## 2. 当前可用功能

### 2.1 原始 PDIP

关闭 `--pdip-v1` 时，保持原有 PDIP Target 地址存储和训练路径。原始模式用于 baseline 和与历史结果对比。

### 2.2 Target dictionary V1

启用 `--pdip-v1` 后，Target 地址从 Trigger entry 中分离到共享 dictionary：

```text
Trigger table: 512 sets x 8 ways
TargetRef per Trigger: 2
Target dictionary: 默认 2048 entries x 4 ways
TargetRef: TargetID + 4-bit fall-through mask
```

同一个 Target dictionary entry 可以被多个 TriggerRef 引用；mask 保存在 TargetRef 中。dictionary 使用 `TargetID={set,way}` 定位，发射阶段通过索引直接读取，不需要遍历整个 dictionary。

可选配置：

```text
--pdip-v1
--pdip-target-dictionary-entries N
--pdip-target-dictionary-assoc A
--pdip-target-dictionary-xor-index
--pdip-debug-sqlite PATH
```

运行 profile 已在 `run_prefetchers.py` 中定义：

```text
target-dictionary-v1
target-dictionary-xor-index
target-dictionary-8way
```

## 3. V1 运行时逻辑

训练一个已确认的 `(Trigger, Target)` correlation 时：

1. 查找或分配 Trigger entry。
2. 检查该 Trigger 的两个 TargetRef。
3. 若 Target 是现有 Base，更新 confidence；若位于 Base 后 1 至 4 行，更新 mask。
4. 若是新 Base，按 Target line 定位 dictionary set，并比较该 set 的所有 way。
5. dictionary hit 时复用已有 TargetID。
6. dictionary miss 时优先分配 invalid 或 `refCount == 0` 的 way。
7. 新 edge 增加 refCount；被替换或重基的旧 edge 减少 refCount。
8. 所有 way 都被引用时，本次 Target 准入失败并增加 set-full/drop 统计。

预取发射只读取当前 Trigger 的有效 TargetRef，再根据 mask 展开后续 line。dictionary 是按 `TargetID` 定点访问，不是发射时的全表搜索。

## 4. 调试数据库和统计

使用 `--pdip-debug-sqlite PATH` 时，每个 core/SimPoint 会生成 SQLite trace。典型文件名：

```text
pdip-debug.sqlite.core1
```

已有分析脚本：

```text
util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_debug_sqlite.py
util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_target_dictionary.py
util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_dictionary_indexing.py
```

重点检查的 stats 字段包括：

```text
targetDictionaryLookups
targetDictionaryHits
targetDictionaryMisses
targetDictionaryAllocations
targetDictionarySetFull
targetDictionaryRebases
targetDictionaryLiveEntries
targetDictionaryValidEntries
targetDictionaryPeakEntries
```

SQLite trace 适合确认单次插入、命中、释放、重基和替换的事件顺序；stats 适合 workload 汇总。二者不能互相替代。

## 5. 已有实验和产物

主要结果目录：

```text
results/prefetch_reproduction/01_baseline/
results/prefetch_reproduction/02_final_pdip_bloom/
results/prefetch_reproduction/03_diagnostics/
results/prefetch_reproduction/04_btb_fec_btb/
results/prefetch_reproduction/05_smoke_setup/
results/prefetch_reproduction/06_running/
```

Target dictionary 设计和 smoke 产物：

```text
results/prefetch_reproduction/05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/
```

该 smoke 曾验证 dictionary lookup、至少一次 hit、低地址重基、live/peak occupancy 和 set-full 路径；它不是完整性能实验。

既有容量/Bloom 汇总文档和结果见：

```text
results/prefetch_reproduction/PDIP_CONTEXT.md
results/prefetch_reproduction/EXPERIMENT_RESULTS.md
```

## 6. 标准运行流程

### 6.1 构建

使用仓库现有 gem5 构建流程构建 x86 binary。构建日志必须单独保存，构建成功只表示接口和语法通过，不表示 SimPoint 实验完成。

### 6.2 运行单个 profile

优先通过统一 runner 运行，不要手工拼接不同 workload 参数：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py --help
```

运行结果必须写入：

```text
results/prefetch_reproduction/06_running/<experiment-name>/
```

每个 workload/checkpoint 至少应保留：

```text
gem5.log
stats.txt
config.ini
command.sh
```

如果启用 SQLite，额外保留 `pdip-debug.sqlite.core*`。

### 6.3 完成判定

单个 checkpoint 只有同时满足以下条件才计入汇总：

```text
stats.txt 非空
gem5.log 包含 end of SimPoint interval
```

部分运行、超时或只有配置文件的目录不能进入 geomean。

## 7. 结果报告要求

每个实验必须给出：

- 逐 workload 表或图；
- overall/geomean；
- IPC、cycles 或 speedup 的归一化口径；
- FEC/Target/dictionary 关键计数器；
- 存储量估算及是否包含 metadata/Bloom/ECC；
- 缺失 checkpoint、超时和未验证项目。

普通 geomean 使用每个 workload 相对于对应 baseline 的比值：

```text
geomean = exp(mean(log(metric_workload / metric_baseline)))
```

跨 workload 计数器求和不能直接当作 IPC geomean。`count-weighted` 结果和普通 geomean 必须分开标注。

## 8. 当前未完成项目

以下项目不能在交接时视为已完成：

1. Target dictionary 1024/2048/4096 容量 sweep 的完整 SimPoint 性能比较。
2. 4-way 与 8-way dictionary 的逐 workload 对比。
3. XOR index 对 set-full、命中率和性能的影响。
4. dictionary bank conflict 和额外读取延迟的 timing model。
5. refCount histogram、共享度和长期 occupancy 的全 workload 汇总。
6. 新版 Bloom/三 bank Bloom 若继续修改后的重新运行和验证。

## 9. 继续工作的建议顺序

1. 先检查 `git status`，保留当前用户修改，不做广泛清理。
2. 编译确认 `pdip_v1.cc/.hh`、`Prefetcher.py` 和配置参数一致。
3. 用 500K smoke 验证命令行和输出目录。
4. 运行 baseline、`target-dictionary-v1`、`target-dictionary-8way`、`target-dictionary-xor-index` 的相同 quick checkpoints。
5. 用现有汇总脚本生成逐 workload CSV/图和 geomean。
6. 仅在所有 workload 完成且日志含 `end of SimPoint interval` 后比较性能结论。
7. 将新的命令、产物路径、失败 checkpoint 和结论追加到 `EXPERIMENT_RESULTS.md`。

## 10. 结论边界

当前代码已经具备 Target dictionary V1 的功能模型、配置入口、引用计数、基本 occupancy 统计和 SQLite 调试路径。已有 smoke 结果证明功能路径可执行；完整容量、相联度、XOR index 和 timing 结论仍需通过同一 workload/checkpoint 集合的完整实验确认。
