# PDIP Target Dictionary Hardware Design

更新时间：2026-09-18

## 1. 状态与目标

本文给出一种将 PDIP Target 地址从 Trigger entry 中分离出来的硬件方案，用于同时支持：

- 单个 Trigger 对应多个 Target；
- 多个 Trigger 共享同一个 Target；
- 每个 `(Trigger, Base Target)` 独立保存 4-bit fall-through mask；
- 通过 Target 地址去重降低总存储量。

该方案已经作为可选的 PDIP V1 功能模型实现：

- `src/mem/cache/prefetch/pdip_v1.hh/.cc`：4-way set-associative Target dictionary；
- `src/mem/cache/prefetch/pdip.hh/.cc`：Trigger edge、训练、发射、重基和引用释放；
- `--pdip-v1`：启用 V1；关闭时保留原 PDIP 地址直存行为；
- `--pdip-target-dictionary-entries/assoc`：设置 dictionary 容量和相联度。

原模式仍在每个 Trigger entry 的 `std::vector<Target>` 中直接使用 Target 地址和 mask：

```cpp
struct Target {
    Addr address;
    uint64_t mask;
};

struct Entry {
    // Trigger metadata...
    std::vector<Target> targets;
};
```

当前默认配置为 512-set、8-way Trigger table，每个 Trigger 最多保存两个 Base Target，每个 Base Target 带 4-bit mask，Target 地址按 34 bit 计。

V1 的 C++ 功能模型在 dictionary entry 中使用宿主 `Addr` 保存完整 line address，
以保证 gem5 行为正确；第 9 节的 bit 数是目标硬件编码估算，不是 C++ 对象的
`sizeof`。bank conflict 和额外 SRAM 读取延迟尚未进入 timing model。

## 2. 建议的总体架构

建议保留当前 4096-entry Trigger table，并新增一个 2048-entry、4-way Target dictionary：

```text
                         512-set x 8-way Trigger table
Trigger PC -----------> +------------------------------------+
                        | Trigger tag / NRU / utility        |
                        | TargetRef[0] = ID / mask / conf    |----+
                        | TargetRef[1] = ID / mask / conf    |--+ |
                        +------------------------------------+  | |
                                                                v v
                                      512-set x 4-way Target dictionary
                                     +--------------------------------+
                                     | targetTag / refCount / NRU     |
                                     +--------------------------------+
```

Trigger table 不再重复保存完整 Target 地址，而是保存 Target dictionary 的物理索引 `TargetID`。一个 Trigger entry 保存两个 `TargetRef`，因此仍然支持单 Trigger、多 Target。不同 Trigger 的 `TargetRef` 可以保存相同的 `TargetID`，因此支持多 Trigger、单 Target。

4-bit mask 必须保存在 `TargetRef` 中，而不能放在共享的 Target dictionary entry 中。不同 Trigger 即使指向同一个 Base Target，也可能观察到不同的 fall-through 路径。

## 3. 参数和地址编码

本方案采用以下具体参数：

| 参数 | 数值 |
|---|---:|
| 物理地址宽度 | 34 bit |
| Cache line | 64 B |
| Trigger table | 512 sets x 8 ways = 4096 entries |
| 每个 Trigger 的 TargetRef | 2 |
| 每个 TargetRef 的 mask | 4 bit |
| Target dictionary | 512 sets x 4 ways = 2048 entries |

Target 按 64B cache line 对齐，因此 34-bit byte address 转换为 28-bit line number：

```text
targetLine = targetAddress[33:6]          // 28 bit
targetSet  = targetLine[8:0]              // 9 bit
targetTag  = targetLine[27:9]             // 19 bit
targetWay                                      2 bit
TargetID   = {targetSet, targetWay}        // 11 bit
```

这里采用低位 set index，以便读取 dictionary 后直接通过 `{targetTag, targetSet, 6'b0}` 重建完整 Target 地址。如果后续改用不可逆 hash，dictionary entry 就必须保存完整 28-bit line number，而不能只保存 19-bit tag。

## 4. 表项结构

### 4.1 Trigger table

```cpp
struct TargetRef {
    bool valid;             // 1 bit
    uint11_t targetId;      // 11 bit: 9-bit set + 2-bit way
    uint4_t mask;           // 4 bit: Base之后的第1至第4条line
    uint2_t confidence;     // 可选，2-bit饱和置信度
};

struct TriggerEntry {
    bool valid;             // 1 bit
    uint10_t tag;           // 10 bit
    bool nru;               // 1 bit
    uint2_t utility;        // 可选
    TargetRef targets[2];
};
```

`TargetRef[0]` 和 `TargetRef[1]` 是当前 Trigger 的两个独立 Base Target。mask 的定义是：

| 位 | 含义 |
|---|---|
| `mask[0]` | Base + 1 cache line |
| `mask[1]` | Base + 2 cache lines |
| `mask[2]` | Base + 3 cache lines |
| `mask[3]` | Base + 4 cache lines |

Base Target 总是候选地址，因此不占用 mask bit。

### 4.2 Target dictionary

```cpp
struct TargetDictEntry {
    bool valid;             // 1 bit
    uint19_t targetTag;     // 19 bit
    uint13_t refCount;      // 13 bit, 范围0至4096
    bool nru;               // 1 bit
};
```

同一个 Trigger 不应出现两个相同的 TargetID，所以一个 dictionary entry 最多被 4096 个 Trigger entry 引用。表示 `0..4096` 需要 13 bit。

## 5. 预测和预取发射

### 5.1 逻辑行为

Trigger table 命中后，只遍历该 Trigger 自己的两个 `TargetRef`，不会遍历整个 Target dictionary：

```cpp
for (const TargetRef &ref : trigger->targets) {
    if (!ref.valid)
        continue;

    unsigned set = ref.targetId >> 2;
    unsigned way = ref.targetId & 0x3;
    const TargetDictEntry &target = targetTable[set][way];

    assert(target.valid);
    Addr base = rebuildAddress(target.targetTag, set);
    enqueue(base);

    for (unsigned bit = 0; bit < 4; ++bit) {
        if (ref.mask & (1U << bit))
            enqueue(base + (bit + 1) * blockSize);
    }
}
```

`targetTable[set][way]` 是按 `TargetID` 定点读取，不是关联搜索。关联 tag 比较只发生在训练一个新 Target 地址时。

例如 `base=0x8000`、`blockSize=64`、`mask=0101`，发出的候选地址为：

```text
0x8000    Base
0x8040    mask[0] = 1
0x80c0    mask[2] = 1
```

### 5.2 建议流水线

```text
Cycle N:     读取Trigger table的一个8-way set
Cycle N+1:   比较Trigger tag，得到最多两个TargetID
Cycle N+2:   根据TargetID读取Target dictionary
Cycle N+3:   重建Base地址，展开mask并送入预取请求队列
```

Target dictionary 可以做成两个单读端口 bank。两个 TargetID 落在不同 bank 时并行读取；落在同一 bank 时，第二个 Target 延迟一个周期。这样无需双读端口 SRAM，但可能增加一次 bank-conflict 延迟。

## 6. 训练和插入

输入为一个确认后的 `(triggerPC, targetPC)` correlation：

```text
1. 将triggerPC和targetPC按cache line对齐。
2. 查询或分配Trigger entry。
3. 读取该Trigger现有的最多两个TargetRef及其Base地址。
4. 判断target是否等于已有Base，或位于已有Base之后1至4条line。
5. 若属于已有Base范围，只更新对应edge的confidence或mask。
6. 若是独立Base，按targetLine索引Target dictionary并并行比较4个way。
7. dictionary hit时复用已有TargetID；miss时分配invalid或refCount==0的way。
8. 在当前Trigger中分配或替换一个TargetRef。
9. 新TargetID的refCount加一；被替换TargetID的refCount减一。
```

关键伪代码：

```cpp
TriggerEntry *trigger = findOrAllocateTrigger(triggerPC);

for (TargetRef &ref : trigger->targets) {
    Addr base = readTargetAddress(ref.targetId);

    if (targetLine == base) {
        incrementSaturating(ref.confidence);
        return;
    }

    if (targetLine > base) {
        unsigned distance = (targetLine - base) / blockSize;
        if (distance >= 1 && distance <= 4) {
            ref.mask |= 1U << (distance - 1);
            incrementSaturating(ref.confidence);
            return;
        }
    }
}

TargetID newId = findOrAllocateTarget(targetLine);
if (newId == InvalidTargetID)
    return; // 目标set没有可回收way，本次不准入

TargetRef &victim = selectTargetRef(*trigger);
if (victim.valid)
    targetTable[victim.targetId].refCount--;

victim = {.valid = true, .targetId = newId, .mask = 0,
          .confidence = 1};
targetTable[newId].refCount++;
```

当两个 `TargetRef` 都有效时，建议根据低 confidence、低 utility 或年龄选择 edge victim，而不是固定 FIFO。具体策略需要通过性能实验决定。

## 7. 低地址重基

当前 PDIP 支持后来观察到的较低地址成为 compact range 的新 Base。使用共享 dictionary 后，不能直接修改原 dictionary entry 的 Target 地址，因为它可能同时被其他 Trigger 引用。

正确操作为：

```text
1. 为新低地址查询或分配新的TargetID。
2. 仅迁移当前Trigger的TargetRef。
3. 旧TargetID的refCount减一。
4. 新TargetID的refCount加一。
5. 重算当前edge的mask。
```

假设旧 Base 与新 Base 相差 `shift` 条 cache line，重基后必须把旧 Base 作为 successor 写入 mask：

```cpp
uint4_t newMask = ((oldMask << shift) |
                   (1U << (shift - 1))) & 0xF;
```

当前 `pdip.cc` 的低地址重基只执行 `oldMask << shift` 后修改 Base 地址，没有设置旧 Base 对应的 successor bit。正式实现 dictionary 前应单独修正并测试这个行为，否则旧 Base 可能从预取集合中消失。

## 8. 引用计数和替换

每新增一条 `(Trigger, TargetID)` edge：

```text
target.refCount++
```

删除 Trigger entry、替换 TargetRef 或执行低地址重基时：

```text
oldTarget.refCount--
```

Target dictionary 的替换候选必须满足：

```text
valid == false
或者
refCount == 0
```

`refCount > 0` 的 entry 不能被直接覆盖，否则已有 Trigger 保存的 TargetID 会错误指向新 Target。若目标 set 的四个 way 全部满足 `refCount > 0`，第一版设计直接拒绝新 Target 准入，并增加 `targetDictionarySetFull` 计数器。

另一种方案是维护反向引用链，并在 dictionary replacement 时删除所有引用 edge，但反向链会增加存储、端口和控制复杂度，不建议用于第一版。

## 9. 存储量

### 9.1 最小硬件口径

最小口径不包含可选的 2-bit Trigger utility 和每条 edge 的 2-bit confidence。

Trigger entry：

```text
valid/tag/NRU                         = 1 + 10 + 1 = 12 bit
每个TargetRef                         = 1 + 11 + 4 = 16 bit
每个Trigger entry                     = 12 + 2 x 16 = 44 bit
Trigger table                         = 4096 x 44
                                      = 180224 bit = 22 KiB
```

Target dictionary：

```text
每个entry                             = 1 + 19 + 13 + 1 = 34 bit
Target dictionary                     = 2048 x 34
                                      = 69632 bit = 8.5 KiB
```

总计：

```text
180224 + 69632 = 249856 bit
                = 31232 Byte
                = 30.5 KiB
```

按相同最小口径，直接在 Trigger entry 中保存两个 Target 地址需要：

```text
每个Trigger entry = 12 + 2 x (1 + 34 + 4) = 90 bit
总计              = 4096 x 90 = 368640 bit = 45 KiB
```

因此最小 dictionary 方案节省：

```text
45 KiB - 30.5 KiB = 14.5 KiB
storage reduction = 32.22%
```

### 9.2 带 utility 和 confidence 的口径

增加 2-bit Trigger utility 和每个 TargetRef 的 2-bit confidence：

```text
每个TargetRef       = 1 + 11 + 4 + 2 = 18 bit
每个Trigger entry   = 1 + 10 + 1 + 2 + 2 x 18 = 50 bit
Trigger table       = 4096 x 50 = 25 KiB
Target dictionary   = 8.5 KiB
总计                = 33.5 KiB
```

相同增强字段下的直接地址方案为 48 KiB，因此仍节省 14.5 KiB，比例为 30.21%。

这些数字是逻辑有效位，不包含 ECC、SRAM 宏行宽取整、bank decoder、tag comparator、队列、线网和多端口面积。

### 9.3 Dictionary 容量敏感性

下表使用带 utility/confidence 的口径：

| Dictionary配置 | TargetID | Target tag | Trigger table | Dictionary | 总计 |
|---|---:|---:|---:|---:|---:|
| 1024 entries, 4-way | 10 bit | 20 bit | 24 KiB | 4.375 KiB | 28.375 KiB |
| **2048 entries, 4-way** | **11 bit** | **19 bit** | **25 KiB** | **8.5 KiB** | **33.5 KiB** |
| 4096 entries, 4-way | 12 bit | 18 bit | 26 KiB | 16.5 KiB | 42.5 KiB |
| 8192 entries, 4-way | 13 bit | 17 bit | 27 KiB | 32 KiB | 59 KiB |

8192-entry dictionary 已经大于直接地址方案。因此该设计成立的前提是运行时 Target 共享足够高，使较小 dictionary 的 set-full/容量 miss 可以接受。

## 10. 必须补充的验证计数器

现有 `fecTargetsPerTrigger`、`fecTargetFrequency`、`fecMaskBitEvents` 和 `fecMaskPatterns` 描述整个 measurement stream 中的 Target/mask 行为，但不能直接回答某一时刻需要多少 dictionary entry。

当前 V1 已提供 `targetDictionaryLookups/Hits/Misses/Allocations/SetFull/Rebases`、
`targetDictionaryLiveEntries`、`targetDictionaryValidEntries` 和
`targetDictionaryPeakEntries`。在确定 1024、2048 或 4096 entries 之前，仍需
补充或扩展以下统计：

```text
liveTargetEdges                  当前有效Trigger-Target edge数
liveUniqueTargets                当前活跃唯一Base Target数
peakLiveUniqueTargets            活跃唯一Target峰值
targetDictionaryHits             已实现：地址去重命中
targetDictionaryMisses           已实现：新唯一Target
targetDictionarySetFull          已实现：4个way均被引用导致的准入失败
targetDictionaryAllocationDrops  dictionary容量导致的Target丢弃
targetDictionaryRefCountHist     一个Target被多少Trigger共享
targetDictionaryBankConflicts    两个TargetID读取同bank
```

同时建议用相同输入事件离线模拟 1024/2048/4096-entry、4-way dictionary，比较：

- set-full rate；
- 被拒绝 edge 数量；
- predictor hit、prefetch useful/late 和 IPC；
- 实际逻辑存储量与 SRAM 宏映射面积。

只有完成上述动态占用实验后，才能确认 2048-entry 是实际可接受容量；本文的 `30.5 KiB/33.5 KiB` 是明确参数下的架构估算，不是已经验证的最优点。

## 11. 实现状态与下一步

| 阶段 | 状态 |
|---|---|
| 独立 `pdip_v1.hh/.cc` Target dictionary | 已实现 |
| `TargetID={set,way}` 与两个 Trigger TargetRef | 已实现 |
| dictionary hit/miss、4-way allocation 和 set-full drop | 已实现 |
| refCount、Trigger eviction、aging 和 edge replacement 释放 | 已实现 |
| 共享 TargetID 和每条 edge 独立 mask | 已实现 |
| 低地址重基及旧 Base successor bit | 已实现，短程 smoke 已覆盖一次 |
| active/valid/peak occupancy 统计 | 已实现 |
| V1 插入时通过 dictionary refCount 做 O(1) 共享检查 | 已实现 |
| dictionary bank conflict 与额外读取延迟 | 未实现 |
| refCount histogram 和容量 sweep | 未实现 |
| 全套 SimPoint IPC/FEC stall 对比 | 未运行 |

修正后的 500K smoke 位于
`05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/`，覆盖 85 次
dictionary lookup、1 次 dictionary hit、1 次低地址重基，且
`liveEntries=peakEntries=72`、`setFull=0`。这只证明功能路径被执行，不证明
2048-entry 容量充分或性能优于基线。

下一步应运行相同 SimPoint 的 baseline/V1 容量 sweep，比较 dictionary
set-full、predictor hit、prefetch useful/late、FEC stall、IPC 和存储量。

构建通过只能说明接口和语法正确。实验完成仍以对应 `gem5.log` 包含 `end of SimPoint interval` 为准。

## 12. ResteerContext 上下文管理方案

### 12.1 目的

当前实现将一次 resteer 的状态分散在多个数组中：

```cpp
resteerTriggers[tid]
resteerCauses[tid]
resteerFtqDistances[tid]
resteerWindows[tid]
```

建议将它们组合为每个线程一个 `ResteerContext`，用于明确表示当前正在传播的 resteer 事件。该结构用于归因和生命周期管理，不改变 Target dictionary 的索引方式。

```cpp
struct ResteerContext {
    Addr trigger;              // 当前 resteer 的 Trigger 地址
    TriggerCause cause;        // resteer 原因，例如 BTB miss/方向错误
    uint32_t generation;       // 本次 resteer 的唯一代数
    uint8_t remainingFtqs;     // 仍可继承该 Trigger 的 FTQ 数
    bool active;                // 当前上下文是否有效
};
```

### 12.2 生命周期

发生新的 resteer 时，创建或覆盖当前线程的上下文：

```text
ctx.trigger          = resteer Trigger
ctx.cause            = resteer cause
ctx.generation       = nextGeneration++
ctx.remainingFtqs    = resteerWindow       // 初始可设为24
ctx.active           = true
```

创建 FTQ 时，如果 `active` 且 `remainingFtqs != 0`，该 FTQ 继承当前上下文的 Trigger，并将计数减一。计数归零后，新的 FTQ 改用 `lastTaken` Trigger：

```cpp
if (ctx.active && ctx.remainingFtqs != 0) {
    state.trigger = ctx.trigger;
    state.cause = ctx.cause;
    state.resteerGeneration = ctx.generation;
    state.resteerPath = true;
    --ctx.remainingFtqs;
    if (ctx.remainingFtqs == 0)
        ctx.active = false;
} else {
    state.trigger = lastTakenBranches[tid];
    state.cause = TriggerCause::LastTaken;
    state.resteerGeneration = 0;
    state.resteerPath = false;
}
```

### 12.3 FTQ 快照和再次 resteer

`ResteerContext` 只表示当前全局上下文；FTQ 建立时必须把以下字段复制到自己的 `FTQState`：

```cpp
state.trigger;
state.cause;
state.resteerGeneration;
state.resteerFtqDistance;
state.resteerPath;
```

因此，再次 resteer 时可以覆盖全局 `ResteerContext`：

```text
旧上下文: R1, generation=10
新上下文: R2, generation=11
```

已经创建的旧 FTQ 仍使用自己的快照训练，不会被错误改写为 R2。这样可以区分：

```text
同一次 resteer: R1 -> FEC1, FEC2
下一次 resteer: R2 -> FEC3
```

### 12.4 FEC 建立时不清除上下文

FEC 建立或训练完成时，不应立即清除 `ResteerContext`。一次恢复路径中可能出现多个真实的 FEC，论文语义允许形成：

```text
R1 -> FEC1
R1 -> FEC2
R1 -> FEC3
```

立即清除会漏掉同一路径后续的 FEC。上下文应在以下情况结束：

1. `remainingFtqs` 归零；
2. 发生新的 resteer 并开始新的 generation；
3. 线程或流水线重置。

因此，`ResteerContext` 解决的是事件边界和 FEC 归因问题，而不是通过“第一个 FEC 后清除 Trigger”来限制 fanout。若要减少单 Trigger 多 Target，应单独评估 `resteerWindow`（例如4/8/24）和 TargetRef utility/replacement 策略。

### 12.5 建议新增统计字段

为验证 resteer window 是否造成单 Trigger 多 Target，建议在 FEC/Target trace 中增加：

```text
trigger_cause
resteer_generation
resteer_ftq_distance
resteer_path
```

离线统计时同时报告每个 Trigger 的 distinct Target 数，以及每个 generation 内的 distinct Target 数。前者反映长期 fanout，后者可以判断 fanout 是同一次 resteer 路径造成，还是多次 resteer 实例长期累积造成。
