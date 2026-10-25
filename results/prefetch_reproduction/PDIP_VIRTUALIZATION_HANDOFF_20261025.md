# PDIP 虚拟化交接：表项与普通 PDIP 一致，恢复 256×16 backing

> 记录时间：2026-10-25T20:31:23+08:00（Asia/Shanghai）。
> 本文按用户要求新增，作为当前任务交接入口。此前的 [2026-10-24 交接](PDIP_VIRTUALIZATION_HANDOFF_20261024.md) 和 [2026-10-22 交接](PDIP_VIRTUALIZATION_HANDOFF_20261022.md) 是历史快照，不能用其中的运行状态代替当前状态。
> 统一实验结果仍维护在 [EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md)。本文是实现问题和后续要求交接，没有新增性能测量。

## 1. 用户最新要求与本次边界

用户明确指出：

> “PDIP整个表项都没有这么大，并且需要还原256*16。”
> “要求和PDIP一致。”
> “先给出交接文档。”

接手后的首要任务是核对普通 PDIP 的真实表项定义和位预算，使关闭 target encoding 的虚拟化表项与普通 PDIP 一致，并把 L2 metadata backing 恢复为 **256 sets ×16 ways＝4096 entries**。不能继续默认使用当前的 20B/2048 entries，也不能以增加到 80KiB、减少 target 数或截断地址来代替这一要求。

本次只整理文档，未修改生产源码、未构建、未执行 smoke、未启动或停止任何正式实验。修复和重测尚未完成。不要把本文理解为已经实现容量恢复。

## 2. 工作区和已提交变更

- 仓库：`/data1/GB/gem5`；分支：`pdip`。
- 文档写入前 HEAD：`97aae9ee58314b836e089113d96375e5f8e127cf`。
- 相关提交：`2a2f8fd880`（raw VA off/off 实验准备与验证记录）、`97aae9ee58`（四组比较分析器）。
- 工作区有大量既有 staged、unstaged 和 untracked 修改，涉及 fetch、PDIP、L2 metadata、配置、统计和结果文件。禁止 reset、clean、全量暂存或覆盖。
- 当前生产实现依赖 dirty 工作区。仅从干净 HEAD 重建不等于获得正式实验所用源码；需要使用实验内的 source evidence、冻结配置和 binary hash。

## 3. 已确认的问题：20B 来自新增格式，而非关闭开关的必然要求

当前 `src/mem/cache/prefetch/pdip_virtual.cc::packMetadata()` 在 `source_relative_target_encoding=false` 时，采用以下布局：

| 字段 | 当前序列化位数 |
| --- | ---: |
| 头部区域 | 16 |
| 两个 target 地址 | 2×64 |
| 两个 target mask | 2×4 |
| 两个 target confidence | 2×2 |
| 总跨度 | 156 bit，向上取整20B |

头部实际写入 target count、NRU 和 tag；target 区从 bit16 开始。这是显式打包选择，不是 C++ struct padding。`unpackMetadata()` 对称读取64位地址。`src/mem/cache/pdip_metadata.hh` 显式定义 `PdipRawRecordBytes=20`。

编码模式则采用10B信封：60bit共享 target payload，另有 tag、NRU、编码宽度和计数字段。这里的60bit包含每个 target 的编码、mask和confidence。**这个编码格式不能未经核对就当作普通未编码 PDIP 的完整表项定义。**

`PdipRawRecordBits=152` 与序列化跨度156bit是不同口径；现有常量及注释不能替代普通 PDIP 的逐字段预算核对。尤其不能用 `PdipBaselineRecordBits=78` 的名字直接证明用户选定的 event-trigger/raw-VA 普通 PDIP 本来就是78bit。

先前解释的问题在于：把“当前实现选择20B”直接当作关闭 encoding 的合理默认成本，并据此接受 backing 容量减半。这不满足用户现在明确的对齐要求。

## 4. 三种表的容量必须分开

| 对象 | 当前含义 |
| --- | --- |
| 普通 PDIP 表 | `table_sets=512, table_assoc=8`，4096 entries |
| 虚拟化本地表 | `local_entries=512, local_assoc=8`，64 sets×8 ways，共512 entries |
| 虚拟化 L2 backing，on/on | 40KiB，10B/record，4096 entries，即256×16 |
| 虚拟化 L2 backing，off/off | 40KiB，20B/record，2048 entries，即128×16；这是待修复状态 |
| 用户要求的 L2 backing | 恢复256×16，同时表项内容和位预算与普通 PDIP 一致 |

源码依据：

- `src/mem/cache/prefetch/pdip.cc` 构造函数：虚拟化时 `tableSets=local_entries/local_assoc`、`tableAssoc=local_assoc`；`keyTableSets` 保留 `table_sets`。
- `src/mem/cache/base.hh::pdipMetadataRecordCapacity()`：`(bytes / metadataRecordBytes / 16) * 16`。
- `src/mem/cache/pdip_metadata.cc::servicePdipMetadata()`：`sets=slots/16`，以完整 metadata key 的 hash 选择 backing set。
- raw off/off 的 noop 正式 `stats.txt` 最后ROI确认为 `reservedBytes=40960`、`serializedRecordBytes=20`、`capacityRecords=2048`；on/on对应10B、4096。

恢复256×16不是恢复普通表的512×8组织，也不是增大本地表。两种4096-entry组织的hash、相联度和key比较方式仍不同。

## 5. 必须先核对的普通 PDIP 定义

现有源码可以确认：

- `src/mem/cache/prefetch/Prefetcher.py` 的 `target_address_bits` 默认34，描述为物理地址位数；`targets_per_entry=2`、`target_mask_bits=4`。
- 同文件 `virtual_targets=true` 的语义是保存完整虚拟 target line，再在发出前翻译。
- `src/mem/cache/prefetch/pdip.cc` 的训练地址范围检查受 `!virtualTargets` 限制；因此不能看到34bit参数便推断 raw VA 被限制为34bit。
- 当前 off/off 实际配置是 `virtual_targets=true`，raw backing打包也没有使用34bit参数。
- 普通 PDIP 的 `Target`、`Entry` 是仿真结构；`Addr` 的宿主宽度和 `sizeof(Entry)` 不能直接作为硬件表项预算。

接手时应逐字段整理以下对照后再确定修复布局：

1. 用户选定的普通 PDIP 归档配置、冻结源码和当前普通 PDIP 源码是否一致；区分历史物理target与当前raw VA版本。
2. 每个target实际需要的地址位、cache line低位、mask、confidence与有效性；每行的tag、替换状态、target数量。
3. 哪些地址位隐含在索引、source或地址空间上下文中，如何无损恢复；完整地址范围、高半区VA和别名不能静默出错。
4. 哪些字段属于表项，哪些属于仿真生命周期、generation、measurement或目录辅助信息；不能为压缩数据区把成本无说明地移到旁路数组。
5. 给出普通 PDIP、本地虚拟化表和L2序列化记录的字段映射、逻辑bit和实际byte，解释必要差异。

**目前尚未完成上述逐字段核对，所以不能在交接中承诺“正确raw布局一定是10B”，也不能再把20B、18B或14B当作已接受的修复方案。** 先前提出去低6位或限定48bitVA的方案只是讨论，没有实现、没有验证，也未获用户采纳。

40KiB与4096项要求平均每条数据记录不超过10B；若真实普通PDIP语义与这个预算存在冲突，应具体列出冲突字段及来源，不能暗自改成80KiB、2048项、少存target或丢地址高位。

## 6. 已有实验与证据位置

| 方案 | 目录 | 已有验收记录 |
| --- | --- | --- |
| FDIP和普通PDIP归档 | `01_baseline/latest-fdip-pdip/` | 默认参考，11固定点、10M+100M |
| 虚拟化on/on | `06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/` | 11/11；buf和encoding开启；10B/4096项 |
| 虚拟化off/off | `06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/` | 11/11；buf和encoding关闭；20B/2048项 |

这里的完成状态取自已有实验文档和验证记录，本次没有重跑完整验收或刷新进程状态。前一份2026-10-24交接中的“正在运行”已是历史状态。

off/off目录中主要文件：

- `EXPERIMENT.md`：冻结配置、binary SHA、smoke和正式完成记录、结果解释边界。
- `analysis/four-arm/performance.csv`：11个workload及GeoMean的四组IPC比较。
- `analysis/four-arm/outcomes.csv`、`tables.md`：逐点质量数据与口径。
- `analysis/four-arm/cache-metadata.csv`、`off-vs-on-details.csv`：缓存和metadata比较。
- `analysis/four-arm/validation.json`：已有四组分析验证。
- `analysis/accuracy-timeliness.csv`：off/off逐点准确率和及时率。
- `formal/<workload>/virtual-pdip/simpoint-<sid>/config.json`、`stats.txt`、`gem5.log`：原始配置和测量。

分析脚本：`util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_four_arm.py`。完整逐点数据以这些CSV为准，不在本文另建一份结果表。

## 7. 旧结果的解释限制

- 现有off/off结果测量的是20B/2048项实现，不是用户要求修复后的256×16方案；不能把旧IPC、准确率或及时率标为修复后的结果。
- on/on与off/off同时改变buffered/event训练、target表示和记录容量；现有结果不能分别证明buf或encoding必要。
- 默认普通PDIP归档和新虚拟化实验的binary、PTW配置存在差异，不能声称严格单因素比较。归档的PTW off与虚拟化的PTW32KiB需要披露。
- accepted口径准确率为 `(timelyUseful+lateUseful)/accepted`；及时率为 `timelyUseful/(timelyUseful+lateUseful)`。需求侧timely coverage有不同分母，不能混用。
- lookup迟到但未进入accepted的请求不一定体现在上述及时率中；若研究buf的必要性，需补需求侧证据。
- 旧实验原始数据可作为当前实现的审计证据保留；本次没有删除或覆盖。是否需要按无效配置流程拒收旧方案，后续应在统一日志明确处理，不能一边恢复容量一边继续把它当作等价消融组。

## 8. 后续修复与验收顺序

1. 检查branch、HEAD、完整git状态，保存本任务相关diff，保护既有dirty依赖。
2. 先完成第5节的普通PDIP字段/位预算核对，再实现一致的关闭encoding格式和256×16 backing。保持用户要求的LRU；不改TLB、walker或训练概率。
3. 同时检查 `packMetadata/unpackMetadata`、容量计算、逻辑bit统计、serialized bytes统计、bytes闭合、smoke fixture和分析器断言，避免数据格式与统计脱节。
4. 构建实际用于验证的binary。对普通表到backing再恢复的target地址、mask、confidence、数量和替换状态做往返检查；覆盖边界slot、跨cache line、相邻记录不被破坏、脏项写回和direct lookup路径。
5. 使用短测验证配置实例和统计：`capacityRecords=4096`、256sets×16ways、记录大小与普通PDIP预算一致、`reads=hits+misses`，metadata bytes与真实记录布局匹配；prefetch生命周期、direct和retry收支闭合。禁止仅硬编码容量统计为4096。
6. 保持lookup-only L2 hit直接发预取而不重新装回本地表的既有语义；训练restore与lookup-only路径分开验收。
7. 只暂存已验证的本任务文件并提交；源码修复、build/smoke通过和正式性能测量通过是三层验收，不能互相替代。
8. 正式重测必须新建timestamped `06_running` 目录和完整 `EXPERIMENT.md`，冻结binary/配置/输入/hash；由用户执行标准wrapper启动。不可复用旧目录或混用新旧格式数据。

当前没有准备新正式实验目录，也没有可直接启动的修复版命令。本交接不授权代理端启动正式测量。若需要同binary普通PDIP对照，应先明确新增实验范围，不能覆盖用户选定的历史FDIP/PDIP归档。

## 9. 接手时可直接执行的只读检查

以下命令从 `/data1/GB/gem5` 执行，不启动模拟器：

```bash
git branch --show-current
git rev-parse HEAD
git status --short
rg -n -e 'struct Target' -e 'struct Entry' src/mem/cache/prefetch/pdip.hh
rg -n -e 'target_address_bits' -e 'targets_per_entry' -e 'virtual_targets' src/mem/cache/prefetch/Prefetcher.py
rg -n -e 'packMetadata' -e 'unpackMetadata' -e 'putBits' src/mem/cache/prefetch/pdip_virtual.cc
rg -n -e 'PdipRawRecord' -e 'PdipMetadataRecordBytes' src/mem/cache/pdip_metadata.hh
rg -n -e 'pdipMetadataRecordCapacity' src/mem/cache/base.hh src/mem/cache/pdip_metadata.cc
cat results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/analysis/four-arm/validation.json
```

修复前的核心结论：**20B/2048项是当前实现事实，但不是已认可的设计；用户要求表项与普通PDIP一致，L2 backing恢复256×16。下一步先查清普通PDIP真实位预算，再修复并独立验证。**
