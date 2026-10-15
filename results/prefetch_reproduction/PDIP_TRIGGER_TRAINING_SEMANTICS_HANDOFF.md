# PDIP Trigger/Training 语义交接文档

更新时间：2026-10-15（Asia/Shanghai）
仓库：`/data1/GB/gem5`

本文冻结当前 PDIP lookup 和 training 的实际语义，记录与目标语义的差异。本文只用于代码和实验交接，不代表已经完成修复，也不授权启动新的正式实验。

## 1. 目标语义

```text
Lookup：使用当前 FTQ 的地址；不使用 FTQ predicted target。
Training：建立 trigger -> target 的关联。
```

如果 trigger 指控制流事件，则包括 `last-taken branch` 和 `redirect/resteer branch` 地址。

## 2. 当前 lookup

`notifyFTQInsert()` 的 lookup 来源是：

```cpp
const Addr lookup = useTriggerPosition ?
    ft->endAddress() :
    blockAddress(branch_lookup ? ft->endAddress()
                               : ft->startAddress());
```

源码：`src/mem/cache/prefetch/pdip.cc:2585-2587`。

`pdip_key_mode=unified-trigger` 时，`lookupKey()` 返回这个 `baselineLookup`，源码：`src/mem/cache/prefetch/pdip.cc:1435-1444`。随后调用 `issueTargets(table_lookup_key, ...)`，源码：`src/mem/cache/prefetch/pdip.cc:2690-2692`。

因此当前 lookup 是当前 FTQ 的 `startAddress/endAddress`（按 cache-line 对齐，或在 `use_trigger_position` 下保留字节位置）。`ft->readPredTarg()` 只保存为 `predictedSuccessor` 上下文，不是 lookup key。Lookup 这一点符合“使用当前 FTQ 地址，不使用 FTQ target”的要求。

## 3. 普通 PDIP 的训练

普通 baseline 的训练 key 由以下代码决定：

```cpp
Addr training_trigger = buffered_trigger ? buffered_trigger->tableKey :
    (bufferedTriggerTraining ? MaxAddr :
     pdipKeyMode == "unified-trigger" ? state.tableLookupKey :
                                       state.trigger);
```

源码：`src/mem/cache/prefetch/pdip.cc:3088-3091`。

普通 baseline 使用 `bufferedTriggerTraining=false` 和 `pdipKeyMode=unified-trigger`，所以实际是：

```text
training key = state.tableLookupKey = 当前 FTQ start/end lookup key
```

raw-VA baseline 的 target 来自 `blockAddress(miss.pc)`，源码：`src/mem/cache/prefetch/pdip.cc:3125-3136`。

因此普通 PDIP 实际学习的是：

```text
当前 FTQ lookup key -> target
```

不是：

```text
last-taken branch -> target
redirect branch -> target
```

所以，如果目标语义是控制流事件 trigger 到 target 的关联，普通 PDIP 的训练目前不符合语义。

## 4. `state.trigger`

`state.trigger` 确实来自 redirect/resteer 或 last-taken：

```cpp
if (bufferedTriggerTraining) {
    trigger = redirect_trigger->trigger;
} else if (resteerWindows[tid] != 0) {
    trigger = resteerTriggers[tid];
} else {
    trigger = lastTakenBranches[tid];
}
```

源码：`src/mem/cache/prefetch/pdip.cc:2561-2583`。

但普通 `unified-trigger` training 使用 `state.tableLookupKey`，没有使用这个 `state.trigger`。当前代码保存了事件 trigger，但普通 PDIP 没有把它作为训练 key。

## 5. PDIP-OPT 的特殊情况

PDIP-OPT 开启 `buffered_trigger_training` 和 source-relative encoding，仍使用 `pdip_key_mode=unified-trigger`。

redirect 进入 buffer 时：

```cpp
event->trigger = redirect branch address;
event->tableKey = event->trigger;
```

源码：`src/mem/cache/prefetch/pdip.cc:4109-4116`。

成功选择 buffered redirect 的 FEC 使用 `buffered_trigger->tableKey` 训练，`trainingKey()` 对 buffered trigger 直接返回该 key，源码：`src/mem/cache/prefetch/pdip.cc:1447-1453`。因此该子路径确实是：

```text
redirect branch address -> target
```

但是 PDIP-OPT 的 lookup 仍是当前 FTQ 地址，所以它存在两个 key 域：lookup 使用 FTQ 地址，buffered training 使用 redirect 地址。没有有效 buffered redirect 的 FEC 通常不会退回普通 last-taken training，而会跳过训练。

## 6. 数据库字段

预取请求写入：

```cpp
i->trigger = _trigger;
```

`_trigger` 来自 `issueTargets(table_lookup_key, ...)`，源码：`src/mem/cache/prefetch/pdip.cc:2428-2429`、`2512-2523`、`4625-4629`。

所以当前 MSHR provenance DB 的 `trigger` 实际表示发出预取时使用的 **lookup key**，通常是当前 FTQ start/end 地址，不是独立记录的 last-taken/redirect 事件地址。

因此历史的 `target - DB.trigger = -1 cache line` 只能解释为 target 相对 FTQ lookup key 的距离，不能解释为 target 相对 redirect/last-taken branch 的距离。

## 7. 结论表

| 项目 | 当前实现 | 结论 |
|---|---|---|
| Lookup 使用当前 FTQ 地址 | 是 | 符合 |
| Lookup 使用 FTQ predicted target | 否 | 符合 |
| 普通 PDIP training 使用 event trigger | 否，使用 FTQ lookup key | 不符合 |
| PDIP-OPT buffered training 使用 redirect trigger | 成功选择的 FEC 是 | 部分符合 |
| PDIP-OPT lookup/training 使用同一 key | 否 | 不符合统一 key 语义 |
| MSHR DB 单独保存 event trigger | 否 | 不能做可靠事件距离分析 |

## 8. 后续实现选择

### 方案 A：同一事件 key

Lookup 和 training 都使用当前 FTQ 对应的 event trigger 地址；要求 FTQ 插入时能确定对应的 last-taken/redirect 事件，并让 `lookupKey()` 与 `trainingKey()` 使用同一地址域。

### 方案 B：显式分离 key

Lookup 继续使用当前 FTQ start/end 地址，training 使用 last-taken/redirect trigger。此时必须增加 trigger-to-FTQ 绑定或索引转换，否则训练写入的 row 无法被 lookup 稳定找到。仅将 training key 改为 `state.trigger` 不足以完成该方案。

无论采用哪种方案，不能继续把 provenance DB 的单一 `trigger` 字段同时解释成 lookup key 和控制流事件 trigger。

## 9. 下一版 instrumentation

至少记录 `event_trigger`、`table_lookup_key`、`training_key`、`ftq_start`、`ftq_end`、`training_target`、`trigger_cause` 和 `trigger_valid`。需要验证 DB 的预取 key 等于实际 `issueTargets` key，DB training key 等于 `train()` 第一个参数，并分别计算 target 相对 event trigger、lookup key、training key、FTQ start 和 FTQ end 的距离。

## 10. 重新实验门槛

1. 修改 source，使 lookup/training 语义与选定方案一致。
2. 重新构建实际运行的 `build/X86/gem5.fast`。
3. 用短 Twitter smoke 验证字段非空、key 域一致、训练和 lookup 闭合。
4. 创建新的时间戳实验目录和完整 `EXPERIMENT.md`。
5. 由用户通过 `util/prefetch_reproduction/run_experiment.sh run` 启动正式实验。
6. 旧实验与修正后的实验分开保存，不混合 IPC、MSHR 或距离统计。

相关历史结果：

```text
results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/
results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/
```

这些结果可用于说明当前实现行为，但不能证明“last-taken/redirect trigger -> target”语义已经实现。
