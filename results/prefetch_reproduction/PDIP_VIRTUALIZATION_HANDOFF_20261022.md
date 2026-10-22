# PDIP L2 虚拟化交接：当前实现、SHIFT 对照与待决设计

更新时间：2026-10-22 23:29 +08:00。本文基于交接时的工作区源码和现存日志。

## 1. 接手时先读

**当前任务处于设计讨论阶段。用户明确要求先不要实现，先解释索引、记录格式和 way 分配。最新请求是生成交接文档，不代表批准继续修改实现。**

用户目标：保留 buf trigger、target encode 和 confidence feedback，在 L1 附近仅保留小型 PDIP 快表，把大表存储虚拟化到 L2，目标规模约 40KiB。表项要符合所讨论的 baseline PDIP 编码行，不能因为序列化信封无故膨胀成 32B。用户用 SHIFT 论文质疑现有实现，希望先明确硬件映射。

当前实现有真实 L2 数据块预留，但查找依赖独立软件 hash/完整 key 数组，时序也使用额外事件模型；不能称为已验证的 SHIFT 实现。最新 10B 格式也未获得用户认可。

本文仅新增交接文档，不修复源码，不启动构建、smoke 或正式实验。原有结果目录和已有交接文档保持原样。

## 2. 工作区和授权边界

- 仓库：`/data1/GB/gem5`。
- 分支：`pdip`。
- 交接前 HEAD：`9e826c240a12574dbacd70acfc1e353738f5105a`。该 commit 不包含全部工作区实现。
- 工作区大量脏改动，涉及 prefetch、FTQ、TLB、统计和结果；部分文件同时存在 staged/unstaged 版本。禁止 reset、clean、整体暂存、覆盖或提交无关改动。
- 适用约束：仓库根 `AGENTS.md`；本次未在目标文档目录发现额外的有效子目录规则。
- 接手必须重新检查 branch/HEAD/status，分别查看 `git diff` 与 `git diff --cached`。本文描述工作区版本，不是仅描述 index 版本。
- 正式实验由用户通过 `util/prefetch_reproduction/run_experiment.sh run` 启动；agent 只能先准备完整 preflight 和精确命令。不得把本次讨论当作正式实验授权。
- 不要覆盖实验共同 baseline。根 AGENTS 中默认对比数据是 `01_baseline/latest-fdip-pdip/`；编码行设计与默认 event-trigger/raw-VA 测量配置必须区分。

## 3. 当前配置与文件入口

| 项目 | 当前源码默认值/事实 |
| --- | --- |
| source virtualization | 默认关闭，需显式启用 |
| L1 附近 PDIP 快表 | 64 entries，8-way，即 8 sets |
| PDIP 大表几何参数 | `table_sets=512`、`table_assoc=8`、10-bit tag；当前 backing 不按此几何查找 |
| L2 backing 大小 | 40KiB |
| 当前数据记录 | 80 bit / 10B |
| 当前 backing 查找 | 独立 16-way hash 表，40KiB 时为 256 sets |
| 主配置物理 L2 | 每核 1MiB、16-way、64B line，1024 sets |
| smoke 物理 L2 | 128KiB、16-way、64B line，128 sets |

原始计划中的 L1 512 entries 和 backing 64KiB 已不等于当前默认值，不要从早期计划推断现状。

主要文件（均相对仓库根）：

| 文件 | 作用 |
| --- | --- |
| `src/mem/cache/pdip_metadata.hh` | key、hash、10B record 和 source-address Request extension |
| `src/mem/cache/pdip_metadata.cc` | 物理 block 预留、hash backing、记录读写和事件时序 |
| `src/mem/cache/base.hh` | metadata 队列、block 指针、key/valid/age 数组 |
| `src/mem/cache/base.cc` | 普通流量延后 metadata 的标记、容量统计 |
| `src/mem/cache/prefetch/pdip_virtual.cc` | 本地表迁移、pack/unpack、pending、writeback、MMIO 状态机 |
| `src/mem/cache/prefetch/pdip.hh`、`pdip.cc` | FTQ lookup、训练、反馈、generation、source 驻留路径 |
| `src/mem/cache/prefetch/pdip_target_encoding.hh` | target 编码容量，上限 4 targets |
| `src/mem/cache/prefetch/pdip_metadata_control.{cc,hh}` | PIO 设备读写转发 |
| `src/mem/cache/tags/base.cc` | 普通查找排除 metadata block |
| `src/mem/cache/tags/base_set_assoc.hh` | 普通 victim 选择排除 metadata block |
| `src/mem/cache/cache_blk.hh` | `pdipMetadata` 标记 |
| `src/mem/cache/prefetch/Prefetcher.py` | 参数默认值和控制设备声明 |
| `gem5-configs/util/cache_configs.py` | 主 L2 几何、PDIP/L2 注册、每核 MMIO 连接 |
| `gem5-configs/util/arguments.py`、`util/prefetch_reproduction/run_prefetchers.py` | 参数与 profile 接线 |
| `util/prefetch_reproduction/plots/05_smoke_setup/pdip_source_virtualization_smoke.py` | SE smoke；未实例化 MMIO 控制设备 |

不存在独立的 `pdip_virtual.hh`；声明在 `pdip.hh`。`pdip_metadata.cc` 在 `src/mem/cache/`，不是其 `prefetch/` 子目录。

## 4. 当前索引究竟怎样工作

### 4.1 key 与本地快表

```text
key = {source VA line, addressSpace, context, secure}
source = trigger & ~63
local_sets = local_entries / local_assoc
local_set = (source >> 6) & (local_sets - 1)
```

本地表使用完整 `metadataKey` 比较。`metadataKey()` 当前从 ISA 取得地址空间标识，把 contextId 转为 uint16，并固定 secure=false。X86 的地址空间标识为清除 bit 63 后的 CR3，不只是一个 PCID。

### 4.2 L2 backing 的软件 hash 表

```cpp
uint64_t x = (source >> 6) ^ addressSpace ^
             (uint64_t(context) << 32) ^ (uint64_t(secure) << 63);
x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
x ^= x >> 27; x *= 0x94d049bb133111ebULL;
hash = x ^ (x >> 31);

slots = backing_bytes / 10;
sets = slots / 16;
first_slot = (hash % sets) * 16;
```

乘法按 uint64 溢出语义计算。只搜索 `first_slot` 到 `first_slot+15`：

```cpp
metadataValid[i] && metadataKeys[i] == request.key
```

hash 只选软件 set，不选 way。读 miss 返回空结果；写 hit 更新原 slot；写 miss 选择该 set 中 age 最小的 slot。未使用 slot 的 age 初始为 0，因此通常先使用空 slot；有效项被替换后直接丢弃。

完整 key 比较可以防止 hash 冲突造成 key 误命中，前提是 key 构造本身可靠；它不等于已验证数据编解码、异步排序和 baseline 别名行为。

### 4.3 从软件 slot 到真实 L2 数据位置

```text
byte_offset = slot * 10
block_index = byte_offset / 64
byte_in_block = byte_offset % 64
data = metadataBlocks[block_index]->data
```

读写按 bit 循环访问，允许一条记录跨两个预留 block。`metadataBlocks` 是指向真实 CacheBlk 的软件指针数组，不是 metadata 物理地址。当前路径没有构造 HBBase 地址，也没有调用正常 L2 物理 tag lookup 查找 metadata。

### 4.4 完整数字例子

假设 key 如下，不代表某个实测进程：

```text
trigger       = 0x40001234
source        = 0x40001200
addressSpace  = 0x12345000
context       = 7
secure        = false
backing       = 40KiB
```

计算得到：

```text
local_set = (source >> 6) & 7 = 0
hash = 0xd30b47c89d6a285a
backing slots = 4096
backing sets = 256
software set = hash % 256 = 90
candidate slots = 1440 ... 1455
```

slot 是全局编号，software way 是 set 内编号：`slot=90*16+way`。

假设此 key 此前位于 software way 10（由历史插入/替换决定，不能用 hash 推算）：

```text
slot = 1450
byte_offset = 14500
block_index = 226
byte_in_block = 36
```

读取 `metadataBlocks[226]` 的 byte 36..45。完整 key 不匹配就不能使用这个 slot 的 payload。

## 5. 当前怎样选物理 L2 way

`resizePdipMetadata()` 收集全部 CacheBlk，按 `(way,set)` 升序排列，取前 `backing_bytes/64` 个。不存在 way-select 参数或寄存器，也不由 trigger/hash 选择预留 way。

对于规则的 S-set L2：

```text
metadataBlocks[j] -> physical way=floor(j/S), physical set=j%S
```

| 物理 L2 | 一整个 way | 40KiB 的实际预留 |
| --- | --- | --- |
| 主配置 1MiB / 16-way / 1024 sets | 64KiB | way 0 的 set 0..639 |
| smoke 128KiB / 16-way / 128 sets | 8KiB | way 0..4 的全部 sets |

因此上例 `metadataBlocks[226]` 在主配置为 way 0/set 226，在 smoke 几何为 way 1/set 98。软件 set 90 与这些物理 set/way 没有相等关系。

预留时原普通有效 block 被正常驱逐，dirty 数据排队写回，随后标记 `pdipMetadata=true`。普通查找和 victim 选择过滤该标记。主配置中 set 0..639 因而剩余 15 个普通 ways，set 640..1023 仍有 16 个；容量减少真实存在，但分布不均匀。

实现还会拒绝进入最后一个物理 way 的预留，意图至少保留一个普通 way。重配置会等待队列并清空关联；不是在线保留原 metadata 内容的扩缩容。

## 6. 10B、78 bit 和容量口径

本讨论的编码 PDIP 行预算：

| 字段 | bit |
| --- | --- |
| valid | 1 |
| tag | 10 |
| NRU | 1 |
| code width | 6 |
| target payload（含每个 target 的 mask/confidence） | 60 |
| 合计 | 78 |

当前序列化却是 80 bit：bit 0 valid、bit 1 NRU、bits 2..11 tag、bits 12..17 width、bits 18..77 payload、bits 78..79 target_count。generation 不存入该记录，恢复到本地时重新分配。

关键容量结论：

```text
512 * 8 = 4096 rows
4096 * 78 / 8 = 39936 B = 39KiB
ceil(4096 * 78 / 512) = 624 cache lines
6 * 78 = 468 bit；7 * 78 = 546 bit > 512 bit
```

- 全局 78-bit 紧凑打包可在 39KiB 内存完 4096 行，但有跨 line 项。
- 当前 80-bit 打包恰好是 `4096*10B=40KiB`；这不能证明格式正确，也不包括 key/age/valid 数组成本。
- 若完整 78-bit 行不跨 line、每条 line 放 6 行，需要 683 lines，即 42.6875KiB。
- 若每个 PDIP set 固定独占两条 line 来容纳 8 行，则需要 64KiB。
- 原先 `40KiB/32B=1280` 只是旧信封格式的结果，不能用于解释 baseline 为什么需要 128KiB。旧说法应废弃。
- 即使当前有 4096 slots，256x16 的 hash 冲突和完整 key 行为也不同于 baseline 512x8/10-bit tag；不能声称完整保留其行为。

## 7. SHIFT 论文实际做法

论文：`/data1/GB/gem5/shift_micro13.pdf`，重点读 Section 4.2 和 Figure 5。现有临时提取文本 `/tmp/shift_micro13.txt`，可能随系统清理丢失；需要时从 PDF 重新提取。

```text
普通 instruction block 请求到 LLC
  -> 正常物理 set/tag lookup
  -> instruction tag 旁附加的 history pointer
  -> pointer 对应的 history record/block 位置
  -> HBBase 对应保留物理区内的 LLC 数据块请求
  -> 返回 history block，填入每核 stream address buffer
```

SHIFT 的 history 是循环记录流，不是 PDIP 512x8 关联表。训练侧用 cache-block buffer 合并记录写入，同时对 trigger instruction block 的 LLC tag pointer 进行更新；论文描述该 instruction block 在 LLC 中找到时才更新 pointer。重放时可读取后续连续记录。

- record 为 34-bit trigger block address + 7-bit spatial vector = 41 bit。一个 64B line 放 12 条。
- 32K records 需要 2731 cache lines，约 171KiB LLC 数据容量。
- LLC tag 额外添加 15-bit history pointer；8MiB LLC 的 pointer 开销为 240KiB，论文明确计入，不能当作免费。
- HBBase 是对 OS 隐藏的预留物理地址区。记录编号需要换算为 block 和块内位置，不能把任意 record index 直接当字节偏移相加。
- history blocks 不可被普通请求驱逐，或由 cache partition 保证驻留；物理分布可跨 sets/banks。
- LLC instruction tag 被替换时，其 pointer 索引关系也不能假定永久存在。

**当前与 SHIFT 的区别**：当前软件 key 数组负责目录、指针数组负责定位真实数据，未实现 tag-side history pointer + HBBase 的正常 cache 访问。

**不要再过度推论**：virtualization 不强制要求 SHIFT 的 pointer 结构。确定性地址映射、直接预留 way 等也可能是有效设计；关键是定义可实现的索引硬件、计入全部元数据、真实容量/端口/流量/时延，并验证行为。PDIP 不能因为想参考 SHIFT 就自动引入额外 pointer directory。

## 8. MMIO 当前实现

每核基址为 `base + core_id*0x1000`；主配置启用 virtualization 时要求显式 `--pdip-mmio-base`。

| 偏移 | 名称 | 当前实现 |
| --- | --- | --- |
| 0x00 | CTRL | bit0 enable，写 bit1 提交；读取只返回 enable |
| 0x08 | SIZE_BYTES | pending 配置值 |
| 0x10 | ACTIVE_SIZE | 当前已生效容量；写入被报配置错误 |
| 0x18 | STATUS | bit0 reconfiguring，bit1 configError；写入被报配置错误 |

当前支持 0 或 4KiB..256KiB、512B 整数倍，且小于 L2 总容量；还受物理 way 保留条件限制。40KiB 合法。早期计划写的“只支持 2 次幂”不等于当前源码。

提交后暂停新 PDIP 操作，排空 pending/writeback、L2 metadata 请求、prefetch/translation 队列，再调整 block 预留并清空两层关联。具体行为需后续 directed test。

PIO 设备支持在 8B 对齐偏移上的 32/64-bit 访问。主配置检查基址对齐、溢出和与 board memory ranges 重叠；不能据此宣称已检测所有 I/O 设备和 bridge 冲突。smoke 脚本没有实例化该控制设备，因此不能用其证明 MMIO 重配置成功。

## 9. 已确认问题和需验证的风险

### 已从代码确认

1. **四 target 被写成零**：`encodedTargetCapacity()` 允许最多 4；pack 用 2 bit 保存 `entry.targets.size()`，4 被截成 0，unpack 会得到空 target 列表。`target_count>3` 检查无法发现这个错误，因为从 2 bit 读取的值本来就不会大于 3。不要把当前格式描述为正确支持最多四 target。
2. **免费目录开销**：`metadataKeys` 每项保存 64-bit source、64-bit addressSpace、16-bit context、secure，另有 valid/64-bit age。40KiB 只是数据部分；key/valid/age 的硬件位预算明显额外，不能忽略。host struct 大小也不等于合理硬件成本。
3. **baseline 行为改变**：256x16 hash + 完整 source/context 比较改变了 baseline 的 set 冲突和短 tag 别名行为。
4. **容量尾部未用**：实际搜索容量为 `16*floor(floor(bytes/10)/16)`；统计却报告 `floor(bytes/10)`。例如 4KiB 报 409 个 slots，实际上只有 400 个参与查找。40KiB 恰好整除，没有这一尾部问题。
5. **时序为额外事件模型**：metadata 数据在 service 阶段直接读写，回调按 L2 配置 latency 延后，每周期可收一个；普通访问通过 metadataNormalUntil/isBlocked 影响准入。未走正常 metadata Packet 的完整 tag/data/xbar 路径。
6. **流量口径不足**：bytes 每次统一加 10，读 miss 也加；跨两个 64B blocks 未按两个 line 访问计费。不能把它当作真实 L2 line traffic。
7. **key 域限制**：context 被转为 uint16、secure 固定 false。是否满足目标 workload 需明确，不能概括为跨所有上下文绝不串项。CR3/ASID 重用、页表变更时的失效协议也未证实。

### 需定向验证，尚未证明有错或正确

- pending restore/training/writeback 按 key 合并和版本旁路；旧 read/write 回调与新本地更新的交错。
- generation 每次本地恢复重分配；能拒绝旧反馈，但也可能把同一逻辑项迁移前的合法延迟反馈丢掉，需要先定义语义。
- 队列满、local allocation 失败、训练重放及回压是否会空指针/丢更新。
- MSHR 合并的多个 VA/context 是否完整保留，source eviction 是否恰当处理别名。
- dirty 普通 block 被预留时的 writeback、扩缩容排空、禁用/零容量及共享 L2 多实例所有权。
- 78-bit 格式如何表示 target 有效性/数量。不能未经论证增加字段，也不能为保持 78 bit 擅自改变 baseline confidence 编码。

## 10. 验证证据：不要沿用旧的“完成”结论

历史目录：

```text
results/prefetch_reproduction/06_running/
  pdip-source-virtualization-implementation-20261022-193700/
```

本次只读核实发现其证据互相不能闭合：

| 证据 | 实际内容 | 意义 |
| --- | --- | --- |
| `build.log` | `pdip.cc:2657: entry was not declared`，scons Error 1 | 该日志不是成功构建证据；不据此断言当前源码仍有同一错误 |
| `smoke.log` | 历史 gem5 code 0；编译时间 19:16:52，运行 19:36:11 | 仅证明某个旧 binary 完成该次 SE 程序 |
| `smoke-stats.txt` | reservedBytes=4096 | 与文档声称的 40KiB 不一致 |
| 同上 | reads=5558，writes=157，bytes=182880 | `(5558+157)*32=182880`，符合旧 32B 计数口径，非当前 10B |
| 同上 | hits=0，misses=5558，restores=0 | 没有覆盖 backing 命中恢复 |
| 同上 | earlyHits=33640，但 restores=0 | earlyHits 不能直接解释为提前恢复成功，需审计语义 |
| 同上 | 无当前 logicalRecordBits/serializedRecordBytes/capacityRecords 字段 | 不能据旧 stats 确认这些后来添加的统计 |
| `EXPERIMENT.md` | 仍描述 32B/1280 项，并声称 build/smoke passed | 作为历史说明保留，不能当作当前实现验收 |

前序上下文曾提到后续构建成功/再次构建被中断；本次没有取得足够对应的 source snapshot、完整成功日志、binary SHA 和新 smoke 链条，因此当前状态必须写为：**源码实现未验收，10B 版本 build/smoke 未确认，MMIO/恢复/反馈/性能均未完成验证**。

不要重用旧目录的占位正式命令；其参数也与当前默认不同，并非可执行的已批准实验范围。

## 11. 尚未决策的下一版方案

用户尚未批准以下任何一种，下一位 agent 应先提供映射和成本分析：

1. **直接把 baseline 的 set/way 行阵列放到 metadata 物理区**：按 trigger 计算 baseline set，读取其候选行并比较 tag；读取前不知道命中 way，不能先假定已知 way 再只读一个 row。确定性地址映射可避免额外全 key directory，但必须处理跨 line、替换元数据和本地 dirty copy 的一致性。
2. **SHIFT 式 tag-side pointer + 保留物理 region**：触发块普通 cache tag 命中取得 pointer，再读 history/PDIP 数据。需要定义 VA/PA、context、指令 tag 被驱逐、共享等行为，计入新增 tag 位；该方式不自动等价于 baseline 512x8。
3. **显式预留物理 ways 或部分 ways，直接做 PDIP 比较逻辑**：可作为自定义硬件模型，但要定义 trigger bits 如何映射物理 set、每条 line 容纳哪些行、目录放哪里、容量与 associativity 是否改变；不要求机械复用 SHIFT pointer。

先完成具体 trigger -> 候选条目 -> 比较 -> line/bit offset -> 回填 的推导，再选择方案。40KiB 是数据预算还是全部新增 SRAM/metadata 预算，也要在设计中写清。

## 12. 后续实施与验收顺序

1. 先确认设计，当前仅允许继续分析。不要把本文的建议段落当作用户批准。
2. 获取实施授权后，保护脏工作区，只修改对应文件。保留原 buf trigger/target encode/feedback 语义。
3. 写清逻辑几何、source/context 标识、全部位预算、物理 way/set 分布、缩容策略和实际计时路径。
4. 定向验证 pack/unpack（0..4 targets、宽度极值）、所有行偏移和跨 line；验证 key 冲突/替换，普通请求隔离、dirty 驱逐、异步版本排序和反馈跨代。
5. 验证 MMIO startup、enable、零容量、非法值、重复提交、扩缩容排空、ACTIVE_SIZE/STATUS 和普通容量扣减。当前 smoke 未覆盖 MMIO。
6. 完成构建并在新 smoke 目录保存源码证据、完整日志、实际 binary SHA、config 和 stats。新 smoke 必须包含非零 backing hits/restores，不能只检查退出 code 0。
7. 核对统计对象/块选择及队列闭合；metadata line traffic/争用必须与实现访问粒度一致。
8. 仅在验证通过后提交相应实现；不能因旧文档写 passed 就提交未验证源码。
9. 正式实验只准备完整 preflight 和精确 wrapper 命令，用户启动。比较同一 buf trigger/encoding 下单层表与虚拟化表；baseline 归一化数据另按根规则核验。

## 13. 快速只读复核命令

在 `/data1/GB/gem5` 执行：

```sh
git branch --show-current
git rev-parse HEAD
git status --short --untracked-files=no
git diff -- src/mem/cache/pdip_metadata.hh src/mem/cache/pdip_metadata.cc src/mem/cache/prefetch/pdip_virtual.cc
git diff --cached -- src/mem/cache/pdip_metadata.hh src/mem/cache/pdip_metadata.cc src/mem/cache/prefetch/pdip_virtual.cc
nl -ba src/mem/cache/pdip_metadata.cc
nl -ba src/mem/cache/pdip_metadata.hh
nl -ba src/mem/cache/prefetch/pdip_virtual.cc
rg -n 'class L2Cache|pdip_local_entries|pdip_backing_size|pdip_mmio_base' gem5-configs/util/cache_configs.py
rg -n 'encodedTargetCapacity|putBits\(78|target_count' src/mem/cache/prefetch/pdip_target_encoding.hh src/mem/cache/prefetch/pdip_virtual.cc
```

如临时论文文本已丢失，可用 `pdftotext -layout shift_micro13.pdf /tmp/shift_micro13.txt` 重新提取。

接手时应先向用户解释当前机制和待决设计，等待其明确实现方向；不要自动修复本交接列出的问题。
