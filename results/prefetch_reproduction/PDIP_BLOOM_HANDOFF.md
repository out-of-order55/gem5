# PDIP Bloom / Replacement Experiment Handoff

更新时间：2026-09-17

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

## 提案：两级历史与多级准入

当前设计将三种不同粒度混在了一起：

1. physical FEC line 由 `target` 唯一标识；
2. Bloom confirmation 使用 `(trigger,target)` correlation；
3. PDIP 主表按 `trigger` 查找和替换，一个 entry 最多保存两个 target。

因此，同一 physical target 可能由多个 trigger 到达；单纯按 target 确认会误放行不稳定的新 trigger，单纯按 `(trigger,target)` 确认又不能共享 target 本身的频次、间隔和 FEC 代价。提案保留两种信息，并将“确认过”与“允许替换主表”分开。

### ASCII 架构图

```text
 O3 FTQ / L1I miss / decode stall / commit
                    |
                    v
        +---------------------------+
        | FEC qualification         |
        | retired correct-path miss |
        | stall > 10, IQ-empty      |
        +-------------+-------------+
                      |
                      v
       FEC event {trigger, physical target, epoch, cost}
                      |
             +--------+--------+
             |                 |
             v                 v
 +----------------------+  +--------------------------+
 | FEC Line History     |  | Correlation Admission    |
 | Table (FLHT)         |  | Table (CAT)              |
 | key = target         |  | key = (trigger,target)   |
 | count / lastEpoch    |  | count / lastEpoch        |
 | gap / lineConfidence|  | gap / corrConfidence     |
 | stall cost           |  | exact fingerprint/tag    |
 +----------+-----------+  +------------+-------------+
            |                           |
            |                           v eviction
            |                +-------------------------+
            |                | Existing tiered Bloom   |
            |                | seen-before only        |
            |                | cannot authorize replace|
            |                +------------+------------+
            |                             |
            +--------------+--------------+
                           v
              +---------------------------+
              | Admission controller      |
              | trigger hit / invalid way |
              | candidate vs victim score |
              +-------------+-------------+
                            |
          +-----------------+---------------------+
          |                 |                     |
          v                 v                     v
       Reject           UpdateOnly          AllocateIfFree
   history only       existing entry       no victim replace
                                                |
                                                v
                                      set full -> bypass

                     ReplaceEligible
                            |
                            v
                  candidateScore > victimScore?
                         |              |
                        yes             no
                         |              |
                         v              v
                      replace         bypass
                         |
                         v
              +-------------------------+
 FTQ trigger->| PDIP trigger table      |-> target/mask -> PQ -> L1I
              | utility / last lookup   |
              | target outcome metadata |
              +------------+------------+
                           |
                 useful / late / unused
                           |
                           +----> utility and confidence feedback
```

FLHT 解答“这条 physical target line 是否频繁成为高代价 FEC”；CAT 解答“这个 `(trigger,target)` 关系是否稳定”。Bloom 仍可作为 CAT 被替换后的近似 seen-before backing store，但 Bloom hit 最多给出 `AllocateIfFree`，不能单独给出 `ReplaceEligible`，避免 false positive 直接驱逐有用 victim。

### 准入等级

`confirmTraining()` 建议从 `bool` 改为：

```cpp
enum class AdmissionClass : uint8_t {
    Reject,
    UpdateOnly,
    AllocateIfFree,
    ReplaceEligible
};
```

第一版规则用于消融，阈值不是已验证的最优参数：

| 条件 | 准入等级 |
|---|---|
| trigger 已命中、target 已存在 | `UpdateOnly` |
| correlation 第一次出现 | `Reject` |
| correlation 第二次、gap 0--3 epoch、line confidence 足够 | `ReplaceEligible` |
| correlation 第二次、gap 4--15 epoch | `AllocateIfFree` |
| correlation 第二次、gap 16+ epoch | `Reject`/继续观察 |
| correlation 第三次及以上、line confidence 足够 | `ReplaceEligible` |
| Bloom-only hit，无 CAT exact hit | 最高 `AllocateIfFree` |

当 set 已满时，仅在 `candidateScore > victimScore` 时替换；相等时保留旧 entry。第一版 score 只需要小整数分级，不需要乘法器：

```text
candidateScore = correlation confidence + line confidence
               + short-gap bonus + high-cost bonus - long-gap penalty

victimScore    = utility + recent lookup + useful-prefetch credit
               - age penalty - unused-prefetch penalty
```

已有 trigger entry 的更新和新 trigger entry 的分配必须分开；前者不产生 set-level replacement。现有 entry 内 target 满时也不应继续无条件删除 `targets.begin()`，而应比较 target-level confidence/usefulness。

### 分阶段实现

1. 先增加 observation-only FLHT/CAT oracle 和 replacement attribution，不改变当前预取行为。
2. 实现 `Reject/UpdateOnly/AllocateIfFree/ReplaceEligible` 以及 set-full bypass。
3. 加入 candidate/victim score 和 entry 内 target-slot score。
4. 只有在前三步证明准入/replacement 是主要问题后，才引入共享 Target Directory。Target Directory 需要 `{index,generation}` reference、`refCount` 和 stale-reference protection，不能只保存可重用的裸 index。

## 提案验证实验

实验分为不改变行为的 shadow 诊断和改变准入策略的 ablation 两阶段。第一阶段是实施新架构的前置条件。

### Phase A：observation-only admission shadow

保持当前 `tiered-bloom-2048` 预取决策完全不变，用 exact shadow maps 回答以下问题。

#### A1. 一个 target 是否对应多个 trigger

以 physical target line 为 key，记录 measurement window 内的 unique trigger set，输出：

```text
uniqueFecTargets
uniqueCorrelations
targetFanout1
targetFanout2
targetFanout3To4
targetFanout5To8
targetFanout9Plus
correlationsOnMultiTriggerTargets
```

同时记录主表内的动态重复：

```text
targetInsertionsAlreadyReferenced
liveTargetsWithMultipleTriggers
liveDuplicateTargetReferences
maxTriggersPerLiveTarget
```

`targetFanout*` 是 FEC event graph 的全周期特性；`liveDuplicate*` 是 PDIP 主表某一时刻的真实容量冗余，两者不能混用。

#### A2. 低频 line/correlation 的间隔

分别以 physical target 和 `(trigger,target)` 为 key，产生二维直方图：

```text
final event count: 1 | 2 | 3 | 4 | 5-16 | 17+
adjacent gap:      0 | 1 | 2-3 | 4-7 | 8-15 | 16-31 | 32-63 | 64+
```

统计必须在 warmup/measurement stats reset 时清空 observation-only history，不允许 warmup 内的首次事件污染 measurement 的 final-count bucket。

#### A3. confirmation 是否导致过早插入和替换

每个新 trigger entry 记录 confirmation epoch、insertion epoch、first lookup epoch 和 eviction epoch，输出：

```text
confirmedNewTriggerAllocations
confirmedExistingTriggerUpdates
allocatedIntoInvalidWay
allocationsCausingReplacement
evictedBeforeFirstLookup
confirmationToFirstLookupGap[0,1,2-3,4-7,8-15,16+]
insertionToEvictionGap[0,1,2-3,4-7,8-15,16+]
victimReuseGap[0,1,2-3,4-7,8-15,16+]
victimReinsertGap[0,1,2-3,4-7,8-15,16+]
```

这组指标才能直接检验“低频/长间隔 correlation 在首次有效 lookup 前被替换”，单看 physical FEC-line gap 不足以得出该结论。

#### A4. 预取 outcome attribution

将主表 entry/target 的 insertion generation 连接到：

```text
lookup -> issued -> fill -> useful / late / unused
```

并按 correlation final count、gap class 和 admission source（L0 exact/Bloom bank）分组。`lookup` 只表示 predictor entry 被查到，不能代替 L1I prefetch usefulness。

### Phase B：admission-policy ablation

在 Phase A 完成后，使用同一组 11 个 quick SimPoint、相同 2048-entry/8-way 主表和 100% candidate observation，比较：

| 配置 | 行为 |
|---|---|
| `current-tiered-bloom` | 当前第二次 confirmation 后可替换 |
| `bloom-fill-empty` | 弱 confirmation 只能填 invalid way |
| `gap-aware-admission` | 按 correlation count/gap 生成四级准入 |
| `gap-aware-victim` | 四级准入 + candidate/victim score |
| `gap-aware-target-score` | 再加 entry 内 target-slot score |

主指标为 IPC、`decodeStallEvents`、table insertion/replacement、`evictedBeforeFirstLookup`、victim reinsert/reuse gap，以及 `pfUseful/pfLate/pfUnused`。不得仅凭 replacement 减少宣称性能改进。

### 计划的运行与产物

Phase A instrumentation 已实现为无条件、只读的 shadow 统计，因此不需要新增
SimObject/runner 开关；它不会改变 `tiered-bloom-2048` 的预测、训练、确认或替换。
正式 11-workload 实验已于 2026-09-17 完成，11/11 日志含 SimPoint 完成标志；
结果归档在 `03_diagnostics/pdip-admission-shadow-2048-v1/`。复现启动命令为：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-2048 --fec-monitor \
  --jobs 16 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-admission-shadow-2048-v1

find results/prefetch_reproduction/06_running/pdip-admission-shadow-2048-v1 \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_admission_shadow.py \
  --root results/prefetch_reproduction/03_diagnostics/pdip-admission-shadow-2048-v1 \
  --expected-workloads 11 \
  --out-dir results/prefetch_reproduction/03_diagnostics/pdip-admission-shadow-2048-v1/analysis
```

计数器均位于 active core 的
`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`：

- target/fanout：`admissionUniqueTargets`、`admissionUniqueCorrelations`、
  `admissionTargetTriggerFanout::*`，以及 dump 时刻的
  `admissionUniqueLiveTargets`、`admissionLiveTargetsWithMultipleTriggers`、
  `admissionLiveDuplicateTargetReferences`；
- count x gap：`admissionFecLineCountGap::Count*_Gap*` 与
  `admissionCorrelationCountGap::Count*_Gap*`；
- confirmation/替换生命周期：`admissionConfirmed*`、
  `admissionEvictedBeforeFirstLookup`、
  `admissionConfirmationToFirstLookupGap::*`、
  `admissionInsertionToEvictionGap::*`、`admissionVictimReuseGap::*`、
  `admissionVictimReinsertGap::*`；
- outcome：`admissionTimelyUsefulPrefetches`、`admissionLatePrefetches`、
  `admissionUnusedPrefetches` 与
  `admissionOutcomesByCorrelationCount::Count*_*`。late 与之后的 timely useful
  可以同时发生；unused 与 timely useful 互斥。warmup 中产生、measurement 中结算且
  无 measurement correlation history 的事件单列为
  `admissionOutcomesWithoutMeasuredCorrelation`。

计划产物：

```text
target-trigger-fanout.csv/.png/.pdf
fec-line-count-gap.csv/.png/.pdf
correlation-count-gap.csv/.png/.pdf
admission-lifetime.csv/.png/.pdf
prefetch-outcome-by-admission.csv/.png/.pdf
```

完成标准仍是 11/11 `gem5.log` 含 `end of SimPoint interval`。Phase A 完成前不启动 Phase B；Phase B 未完成 IPC/FEC-stall/outcome 对照前，不将新准入策略称为性能修复。

### Phase A 实测结论

- workload-summed target/correlation 为 40,721/74,930；36.06% target 对应多个
  trigger。dump 时 15,401 个 live target reference 中有 2,511 个重复引用
  （16.30%）。因此 Bloom correlation key 能挡住首次关系，但不能消除同一 target
  经不同 trigger 确认后进入主表造成的冗余。
- confirmed new-trigger allocation 共 16,483 次，其中 74.03% 需要 replacement；
  643 次（3.90%）在首次 lookup 前淘汰。早淘汰确实存在，但不是全部新 entry 的主导结果。
- 最终只出现 2/3/4 次的 physical line，其 adjacent gap 落在 64+ epoch 的比例为
  72.59%/75.67%/77.11%；correlation 对应比例为 75.42%/87.26%/87.19%。
  因此不能把低 event count 当作“短期内会再次出现”，也不能仅靠很短的 victim 窗口。
- victim reuse 的 50.32%、reinsert 的 87.27% 在淘汰后 16+ epoch 才发生。
- useful/unused fill residency 为 15,149,160/9,873,508，即 60.54%/39.46%；
  另有 728,474 个 late event。late 可与后续 useful/unused 重叠。

详细逐 workload 数据、限制和图表见 `EXPERIMENT_RESULTS.md`；这些结果验证了冗余、
长间隔和替换压力，但 observation-only Phase A 没有实现新策略，不能声称 IPC 已改善。

## 当前建议架构：Trigger Table + Shared Target Table

### 设计决策

当前建议不实现独立的 Shared Association Table（SAT）。association 在语义上仍然
存在，但直接编码为 Trigger Table（TT）entry 内的 `target_ref` 槽：

```text
History Filter
    首次 observation / 长间隔 relation 的压缩历史
              |
              | repeat 或已有 shared target 出现新 trigger
              v
L0 Trigger Table (TT)
    trigger tag
    target_ref[0..N-1]
        {target_index, target_generation}
        relation state / confidence / lead class / anchor
              |
              | index + generation
              v
Shared Target Table (STT)
    physical target
    successor mask / issue mode
    target utility / age
    generation / saturating refCount
    FEC-BTB eligibility
```

因此，“trigger 与 target 分开、trigger 只保存 target index”与“需要 association”并不
矛盾：`target_ref` 本身就是 association，只是不再为它单独建立 SAT。该组织同时保留
现有 PDIP 一个 trigger 对应多个 target 的能力，并使多个 trigger 真正共享一份
target、mask 和 target-level feedback。

独立 SAT 只有在 trigger 的 target 数高度可变、固定 `target_ref[N]` 产生严重空槽浪费，
或需要在不改写 TT 的情况下频繁插入/删除 relation 时才可能更合理。它的代价是额外
tag/index、一次 association lookup、更多替换域和指针失效处理。在获得 trigger
out-degree 数据以前，不把 SAT 作为默认结构。

### 状态的归属

必须区分 relation 状态与 target 状态，避免共享 target 后把不同 trigger 的质量错误
合并：

| 位置 | 字段 | 含义 |
|---|---|---|
| TT entry | trigger tag、replacement state | trigger 查找与 TT 替换 |
| TT `target_ref` | target index、generation | 指向 STT，防止 replacement 后误引用 |
| TT `target_ref` | Candidate/Active/Cooling | 该 trigger-target relation 的生命周期 |
| TT `target_ref` | correlation confidence | 该 trigger 是否稳定指向该 target |
| TT `target_ref` | lead-distance class、anchor id | 该 trigger 是否足够早、来自哪个 anchor |
| STT entry | physical target、successor mask | 多 trigger 共享的发射 payload |
| STT entry | target utility、issue mode | target 本身和 successor 的收益/发射度 |
| STT entry | generation、refCount | 引用安全与回收 |
| STT entry | FEC-BTB eligibility | 是否值得占用预算内 FEC-BTB |

`late` 主要更新 TT relation 的 lead class/anchor 选择，因为它说明 target 可能正确、但
这个 trigger 太晚；`unused` 主要降低 STT target utility 或 issue degree；
`timely useful` 同时提高 relation confidence 和 target utility；wrong-path 单独作为
负反馈，不能与 late 混为一类。

### Admission、共享与回收流程

```text
新 target 的首次 correlation
  -> 只写 History Filter
  -> 不分配 TT/STT，不允许发射

同一 correlation 再次出现
  -> 分配或命中 STT target
  -> 在对应 TT entry 中分配 Candidate target_ref
  -> 达到 confidence/timeliness 门限后转 Active

STT 已存在的 target 出现新 trigger
  -> 不复制 target payload
  -> 只在新 trigger 的 TT entry 中增加 Candidate target_ref
  -> repeat 后转 Active

TT lookup 命中 Active reference
  -> 用 {target_index, generation} 读 STT
  -> generation 匹配才允许 issue

STT replacement
  -> generation 递增
  -> 旧 TT reference 在下次访问时惰性失效
```

这里 History Filter 只保存 observation/correlation signature，不保存完整 target payload，
也不能直接授权发射或驱逐 Active relation。TT 是 L0 Active 表，同时容纳 Candidate 和
Cooling reference；因此无需再复制一套 exact candidate/Active relation 表。

STT 使用小型饱和引用计数 `0/1/2/3+`。它用于优先回收无引用 target 和估计共享度，
但不能代替 generation：饱和计数、惰性失效和 replacement race 都会使精确 refCount
维护昂贵。generation 建议随 STT slot 每次重分配递增；位宽由 stale-reference
寿命统计决定，而不是事先假定永不回绕。

### 多 trigger 共享单 target 的行为

例如 `T0 -> X`、`T1 -> X`、`T2 -> X`：

```text
TT[T0].ref = {X_idx, X_gen, Active, conf0, lead0}
TT[T1].ref = {X_idx, X_gen, Active, conf1, lead1}
TT[T2].ref = {X_idx, X_gen, Candidate, conf2, lead2}

STT[X_idx] = {target=X, mask, target_utility, issue_mode, X_gen, refCount=3+}
```

三个 trigger 保留独立的相关性与提前量反馈，但 physical target、successor mask、
target utility 和 FEC-BTB eligibility 只存一份。这直接解决“多 trigger 共享单 target”
问题；如果把完整 target 继续放回 TT，虽然查找少一级，却无法消除当前已经观察到的
duplicate target references。

### 固定预算与容量决策

沿用两个 iso-bit 上限：

```text
主预算：    368,640 bit = 45 KiB
compact：   206,848 bit = 25.25 KiB
```

预算必须包含 TT、全部 `target_ref`、STT、History Filter、anchor/control 和 FEC-BTB。
FEC-BTB 不能作为额外容量；加入它必须同步减少 TT/STT/history 中至少相同 bit 数。
软件 shadow map、统计 counter 和日志不计入生产硬件，但任何参与预测的状态都必须计入。

不能依据累计 unique fanout 直接固定 TT/STT 容量。现有 Phase A 数据给出：

- measurement window 有 40,721 个 unique target、74,930 个 correlation，平均 fanout
  为 1.84；14,685 个 target（36.06%）由多个 trigger 指向；
- dump 时有 12,890 个 live target、15,401 个 live reference，平均 live fanout 只有
  1.195；其中 2,511 个是重复 target reference；
- 若粗略假设 reference 32 bit、STT target 48 bit、flat relation 64 bit，则拆分组织
  的平均成本为 `32 + 48/fanout`。break-even fanout 为 1.5；累计窗口看可省约
  9.24%，但当前 live dump 看反而可能增加约 12.77%。

因此共享 STT 的语义价值已经成立，但 live 硬件存储收益尚未成立。容量确定前必须补充：

1. trigger out-degree（每个 trigger 的 target 数为 1/2/3+）；
2. time-weighted live target fanout，而不只是终点 dump；
3. peak TT occupancy、STT occupancy 和 simultaneous reference 数；
4. 固定 `target_ref[N]` 的空槽比例；
5. generation mismatch/stale reference 率；
6. TT hit 后 STT 二级读取造成的额外 latency/timeliness 损失。

在同一总 bit 数下比较两种物理组织：

| 候选 | 组织 | 优点 | 风险 |
|---|---|---|---|
| A（默认） | 每个 TT entry 内嵌 2 个 `target_ref` + STT | 贴近现有 `targetsPerEntry=2`，一次 TT 命中得到所有 relation | 单 target trigger 可能浪费第二个槽 |
| B（对照） | 每项只保存一个 `(trigger,target_ref)` + STT | 无固定槽内部碎片，替换粒度细 | 重复 trigger tag，组冲突和多 target lookup 增加 |

只有当 trigger out-degree/空槽数据证明候选 A 浪费显著时，才进一步评估独立 SAT；
不能因为逻辑图上存在 association 就默认增加第三张物理表。

### 与其余优化方向的结合

1. **首次过滤与 Active/Cooling 管理**：History Filter 负责廉价首次 observation；TT
   内的 Candidate/Active/Cooling 是唯一 exact relation 状态，不再建立平行 Active 表。
2. **多锚点 trigger**：anchor id、lead class 和 correlation confidence 位于 TT
   reference；late 促使该 relation 尝试更早 anchor，不复制 STT target。
3. **Per-target feedback/选择性发射**：target utility、successor mask 和 issue mode
   位于 STT；每个 trigger 的正确性和提前量仍在 TT 独立学习。
4. **FEC-BTB**：只接收 STT 中高 utility、稳定 direct-control-flow target；其容量从
   同一总预算交换，必须同时报告被挤出的 TT/STT/history coverage。
5. **Cost/Cause/Phase 自适应**：仅使用固定 control budget 和已有 TT/STT 字段；若需
   新元数据，就减少 entry 数，不能把它作为免费 side table。

### 实施与验证顺序

```text
Stage 0: shadow instrumentation
  trigger out-degree + time-weighted/peak live occupancy + stale ref + 二级读取 latency

Stage 1: TT + STT functional prototype
  先关闭 multi-anchor/FEC-BTB/adaptive，仅验证共享、generation 和首次不发射

Stage 2: iso-bit organization comparison
  TT-two-ref + STT  vs.  one-relation-entry + STT

Stage 3: feedback and selective issue
  分离 relation confidence/lead 与 target utility/issue mode

Stage 4: budget exchange
  依次交换 FEC-BTB、multi-anchor/control 容量，不改变总 bit 数
```

所有性能实验保持 workload/SimPoint、warmup/measurement、primary BTB、cache 和 CPU
配置一致。完成条件仍是全部请求 workload 的 `gem5.log` 含
`end of SimPoint interval` 且 `stats.txt` 非空；部分 workload 不进入 geomean。主指标
至少包括 IPC、cycles、decode-stall、issued/timely/late/unused/squash、TT/STT hit 和
replacement、shared-target hit、stale reference、二级读取引起的 late，以及逐结构
logical bits。当前架构仍是待实现提案，不能提前宣称面积或 IPC 收益。

## 近期实施决策

当前 evidence 不支持简单规则“event count <= 4 就淘汰”：虽然约 95% replacement
victim 属于 1--4 event，但其后续 reuse rate 为 81%--84%，说明低 event count
不等于无价值。近期工作按 TT + STT 方案的 Stage 0/1 收敛：

1. 先补 trigger out-degree、time-weighted/peak live TT/STT/reference occupancy、固定
   reference 槽空置率、generation mismatch 和二级读取 lead-time shadow；
2. 用同一组 trace 同时估算“TT 内嵌 2 个 reference”和“每 relation 一项”所需 bit，
   在 45 KiB 与 25.25 KiB 两条预算下分别给出可容纳 entry 数；
3. 再实现 TT + STT 最小原型，不同时加入 multi-anchor、FEC-BTB 或 adaptive policy；
4. 首先验证首次 observation 不发射、多个 trigger 命中同一 STT entry、不同 relation
   feedback 互不覆盖，以及 STT replacement 后旧 generation 不会误发射；
5. 建立 issue -> timely/late/unused attribution 后，再评估 shared target、replacement、
   selective issue 和二级读取延迟的严格 net gain；
6. FEC-BTB、History Filter 变体和自适应策略只做 iso-bit 交换，不增加总预算。

plain Bloom 与 tiered Bloom 若仍需比较，必须在相同 History Filter bit 数、相同
TT/STT 总预算下实现独立 mode；不能继续用 profile 名称相同或总容量不同的结果代替
iso-bit 对照。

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
