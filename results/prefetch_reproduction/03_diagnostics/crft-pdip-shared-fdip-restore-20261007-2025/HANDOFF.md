# CRFT 历史行为恢复与 PDIP 对照交接

交接日期：2026-10-07，时区 `Asia/Shanghai` / `+08:00`。
交接时工作目录：`/data1/GB/gem5`。本文按用户要求新增，实验正式记录仍以
[EXPERIMENT.md](EXPERIMENT.md) 和 [统一结果日志](../../EXPERIMENT_RESULTS.md) 为准。

## 1. 接手时先确认的结论

- 用户最后要求恢复此前 IPC 约 `0.51` 的行为，并说明 CRFT 如何与 PDIP 一样使用预取通路。
- 已恢复并重新验证：主 CRFT key 为 `(callPc, regionBase)`，不使用 PHR；主配置为 `MultiPrefetcher([CRFT, FDIP])`。
- 共享 FDIP 已恢复历史 CPU FTQ probe 重复注册行为。CRFT、PDIP 自身的 lookup/train/cache probe 仍保持一次注册；CRFT Hit useful 修复仍保留。
- TPCC2 SID2，1M warmup + 1M measurement，同一个重新构建的 binary：当前 CRFT IPC=`0.518642`，PDIP IPC=`0.529218`。
- 先前仅恢复 key 后得到 `0.387751`，已通过单变量消融定位为 FDIP listener guard 的行为差异，不能归因于旧 key 的架构退化。
- **实验组 `legacy-crft` 才对应当前主配置；实验组 `crft` 是 `[FDIP, CRFT]` 换序诊断，IPC=`0.360315`，不是当前默认。**
- 历史重复 FTQ 通知是软件注册缺陷，不是合理的硬件带宽模型。本轮是按用户要求恢复历史行为，两组共享此行为；不代表重复注册已成为正确硬件实现。
- 后续正式/非测试实验须遵守当前 [AGENTS.md](../../../../AGENTS.md)：先提供完整命令和范围，由用户运行。不得直接代用户启动 runner 或 gem5。

本交接阶段只核对已有证据并新增文档，没有启动新的 build、smoke 或正式仿真。

## 2. 源码、binary 与工作树边界

| 项目 | 交接时状态 |
| --- | --- |
| 分支 | `pdip` |
| 行为恢复提交 | `8c1efed4237db96c1c38354b6b54fed6f9e56dec` |
| 提交主题 | `Restore historical shared FDIP behavior validated on TPCC2 1M+1M` |
| 最新实验运行结束 | `2026-10-07T20:38:16+08:00` |
| binary/config 现场核对 | `2026-10-07T20:50:26+08:00` 附近 |
| 主 binary | `build/X86/gem5.fast` |
| 冻结 binary | [binary/gem5.fast](binary/gem5.fast) |
| binary SHA256 | `f62fcf7fe2c741f07d2ee4c9ee9c8db22fcaa405ff87c3c887f5b51711818f41` |
| 主配置 | [gem5-configs/util/cache_configs.py](../../../../gem5-configs/util/cache_configs.py) |
| 最终配置快照 | [configuration-legacy/util/cache_configs.py](configuration-legacy/util/cache_configs.py)，与主配置逐字节一致 |
| 换序诊断快照 | [configuration/util/cache_configs.py](configuration/util/cache_configs.py)，不能拿来替换最终主配置 |

主 binary 与冻结副本 hash 相同。实际构建输入包含原有 dirty source，**不能只 checkout 上述提交便声称复现了同一个 binary**。
构建时 tracked diff、源码状态及相关 checksum 保存在
[source-built.patch](source-built.patch)、[source-status.txt](source-status.txt)、[source-SHA256SUMS](source-SHA256SUMS)。
FDIP 恢复的最小差异保存在 [restored-fdip.patch](restored-fdip.patch)。

`source-SHA256SUMS` 记录的是构建时状态：其中六个 C++ 文件在交接时全部匹配，
`gem5-configs/util/cache_configs.py` 一项不匹配，原因是构建时保存了换序诊断配置，随后主配置恢复到历史顺序。
这是已记录的 Python 配置回退，不要因此覆盖主配置或修改旧 checksum；应分别核对 `configuration` 和 `configuration-legacy`。

工作树仍有其他任务的 cache/MMU/frontend/FEC 源码、实验文档和大量 untracked 结果。
本文不修改这些文件。禁止 `git reset`、`git clean`、全局删除或把全部 dirty 文件一起提交。
原始日志、binary、部分 source 快照尚未纳入 Git，跨机器交接需要保留目录实物，不能只依赖提交。

关键历史提交：

| 提交 | 用途 |
| --- | --- |
| `67620e0561` | CRFT 接线、Miss/Hit probe 和 accepted 统计修复 |
| `55fc082bc9`、`f5d78b6b9c` | 幂等注册及 PDIP cache probe 注册顺序修复 |
| `865167865d` | CRFT/PDIP probe 修复验证与分析器 |
| `3e1e8d78c3` | 曾加入 PHR key，已经回退，不是当前结构 |
| `d2e30da1f9` | 恢复 `(callPc, regionBase)` key |
| `61cbe222de` | FDIP guard 单变量消融证据 |
| `023b468946` | 新增用户自行运行正式实验命令的规则 |
| `8c1efed423` | 共享 FDIP 历史行为恢复及同 binary 三组验证 |

## 3. 当前结构与 key 的具体含义

CRFT 表定义见 [call_region_footprint_table.hh](../../../../src/mem/cache/prefetch/call_region_footprint_table.hh)，
lookup/train/index/tag 见 [call_region_footprint_table.cc](../../../../src/mem/cache/prefetch/call_region_footprint_table.cc)。

```text
key = (callPc, regionBase)
callPc = 调用指令的 PC
regionBase = callee & ~(1024 - 1)
hash = mix(callPc ^ (regionBase >> 10))
set = hash & (512 - 1)
tag = hash >> 9
命中还必须比较完整 callPc 和 regionBase，不只是 hash/tag。
```

它区分“哪个调用点进入哪个 1KiB callee 区域”，不区分同一对调用点/区域内的不同动态路径。
表项容量为 512 sets x 8 ways；每项定义 4 个 data slot，每 slot 最多 2 个 taken direct conditional 的行内 byte 位置。
slot 用 `segment` 区分 callee 所在区域及紧邻的下一个区域，`dataPos` 表示 64B 行位置；实际训练位置实现存在第 7 节的静态问题。

| 参数 | 当前值 |
| --- | --- |
| 区域 / cache line | 1024B / 64B |
| data / target prefetch limit | 2 / 2 |
| invocation 最大 request budget | 4，按 PFQ+TQ 压力降为 2/1/0 |
| high-cost 门槛 | `decodeStallCycles > 10` |
| PFQ / TQ | 40 / 40 |
| CRFT 自身 FEC-BTB | enabled |
| primary BTB | 8192 entries |
| 测量 CPU | `board.processor.cores1.core` |

CRFT 在 FTQ 插入时使用预测 call/target 做 lookup；miss 上下文优先匹配 `triggerCalls`，否则回退到 committed call stack，
之后在 commit 匹配时训练高代价 miss。**不使用 PHR 并不等于整个上下文路径已经改为 commit-only**：当前仍保留预测 FTQ call 上下文。
用户曾要求历史至少采用 commit 历史，之后决定先完全去掉 PHR；当前没有重新引入 speculative 或 commit PHR。
如继续研究 commit-only 上下文，应独立明确语义和消融范围。

## 4. 最新完成实验与性能差距

本目录实验 ID：`crft-pdip-shared-fdip-restore-20261007-2025`。
workload=`benchbase-tpcc2.no_security_features`，CLI workload=`benchbase-tpcc`，SID=`2`。
三组各 100K smoke，以及各 1,000,000 warmup + 1,000,000 measurement；concurrency=`1`，timeout=`24000s`。

**3/3 smoke、3/3 formal 全部通过，失败/重试为 0/0。**
各 formal exit status 为 0，均有 `end of SimPoint interval`；所需 config/stats/log/time 文件非空。
最终 stats 块、配置实例、requestor、FTQ、lookup、translation 和 Multi 闭合通过，FDIP 参数跨组相同。
无 SQLite；无需 DB integrity 检查。交接时未发现这些 CRFT 恢复/消融/旧 binary 实验的残留进程。

| TPCC2 SID2，1M+1M | 当前默认 `legacy-crft` | 同 binary `pdip` | 换序诊断 `crft` |
| --- | ---: | ---: | ---: |
| child 顺序 | CRFT, FDIP | FDIP, PDIP | FDIP, CRFT |
| IPC | **0.518642** | **0.529218** | 0.360315 |
| instructions | 1,000,001 | 1,000,000 | 1,000,001 |
| cycles | 1,928,116 | 1,889,580 | 2,775,352 |
| L1I demand misses | 22,723 | 19,239 | 15,998 |
| CRFT/PDIP accepted | 13,661 | 5,026 | 4,615 |
| CRFT/PDIP pfUseful | 2,083 | 2,772 | 421 |
| FDIP accepted | 99,991 | 97,097 | 66,515 |
| FDIP pfUseful | 46,758 | 48,100 | 23,198 |
| user instructions | 551,509 | 548,499 | 944,089 |
| user instruction share | 55.15% | 54.85% | 94.41% |

当前默认相对 PDIP 多 `38,536` cycles；PDIP IPC 比当前 CRFT 高约 `2.04%`，CRFT IPC 相对 PDIP 低约 `2.00%`。
这只是这一个完整测量点的观测差距，不是已注册可复用 baseline 的总体架构收益。

同一窗口内，CRFT 接受更多自身请求但 useful 更少；FDIP useful 也低于 PDIP 组。
这些数据提示候选质量、重叠供给、队列/翻译压力值得检查，但还没有把这 `38,536` cycles 分解到具体因果机制。
`pfUseful/accepted` 只能作为窗口辅助比例，不能据此直接宣布准确率或解释全部性能差。
换序组 demand misses 更少但 cycles 更多，且 user/kernel 指令构成大幅变化，说明 miss 总数不足以解释该短 FS ROI 的性能。

证据入口：

- [正式 CSV](analysis/comparison.csv)、[正式 validation](analysis/validation.json)、[图 PNG](analysis/comparison.png)、[图 PDF](analysis/comparison.pdf)。
- [smoke CSV](validation-smoke/comparison.csv)、[smoke validation](validation-smoke/validation.json)。
- [当前 CRFT 原始输出](formal/legacy-crft/benchbase-tpcc2.no_security_features/simpoint-2/)。
- [PDIP 原始输出](formal/pdip/benchbase-tpcc2.no_security_features/simpoint-2/)。
- [换序诊断原始输出](formal/crft/benchbase-tpcc2.no_security_features/simpoint-2/)。

## 5. 为什么只恢复 key 没有恢复 0.51

[FDIP listener 单变量消融](../crft-fdip-listener-ablation-20261007-1950/EXPERIMENT.md)
在隔离构建中只改变 `FetchDirectedPrefetcher::regProbeListeners()` 的 early-return guard。
两组功能配置完全相同，2/2 smoke 和 2/2 formal 通过。

| TPCC2 SID2，1M+1M | guard-on | guard-off |
| --- | ---: | ---: |
| IPC | 0.387751 | 0.518642 |
| cycles | 2,578,985 | 1,928,116 |
| CRFT accepted / useful | 4,697 / 441 | 13,661 / 2,083 |
| FDIP accepted / useful | 69,900 / 24,098 | 99,991 / 46,758 |
| user instructions | 944,740 | 551,509 |
| 复现对象 | key-only 回退版 | 历史 0.51 binary |

[比较证书](../crft-fdip-listener-ablation-20261007-1950/analysis/comparison/comparison-validation.json)
记录两对所有输出数值指标均无差异。这证明本范围内的大幅回退来自 FDIP probe 注册行为，而不是 key 回退本身。

历史冻结 binary SHA256 为
`504f1158f3136c014111c642bb0918152edb7caf0cf39d9d41cff33e5a167c38`，
位置为 [旧对照 binary](../crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/gem5.fast)。
[旧 binary 重跑](../crft-oldbinary-provenance-20261007-1905/EXPERIMENT.md) 同样复现 `0.518642`。
旧 provenance 声称源码 commit 为 `f5d78b6b9c`，但该提交有 FDIP guard，实际 binary 反汇编没有；源码记录与编译产物不一致已经确认，具体构建失配原因未证实。

此前“raw stats 和 CSV 不一致”的判断是读到了 warmup stats 块，已纠正；不能继续沿用该判断。
消融文档中“主源码仍保留 guard”的描述是当时状态，后续用户要求恢复旧行为，当前状态以本交接和 `8c1efed423` 为准。

## 6. PDIP 怎么使用预取，CRFT 是否一致、是否合理

共同通路为：候选生成 -> 各自队列 -> `readyTime` -> Multi 仲裁 -> `HardPFReq` -> cache 重复检查 -> MSHR 接受。
两组的共享 FDIP 类型、参数、MMU、请求标志、cache snoop 以及 Multi/cache admission 实现相同。

- [multi.cc](../../../../src/mem/cache/prefetch/multi.cc)：`regProbeListeners()` 遍历 child；`getPacket()` 每次轮转起始 child，不是固定优先级。初始 `lastChosenPf=0`，首次检查从 child1 开始。
- [fdp.cc](../../../../src/mem/cache/prefetch/fdp.cc)：FDIP 从 FTQ 产生虚拟 instruction line，使用 Execute 翻译，再创建 `HardPFReq`。
- [call_region_prefetcher.cc](../../../../src/mem/cache/prefetch/call_region_prefetcher.cc)：CRFT 重建虚拟 line/branch target，经过 Execute 翻译、cache snoop 和 PFQ，再参加同一仲裁。
- [pdip.cc](../../../../src/mem/cache/prefetch/pdip.cc)：当前 baseline target 为物理地址，直接入请求通路，绕过翻译。不能把 CRFT 的虚拟地址直接冒充物理地址。
- [base.cc](../../../../src/mem/cache/base.cc)：`getNextQueueEntry()` 检查 tags、MSHR 和 write buffer；重复请求通知 dropped，成功者累加 requestor `HardPFReq.mshrMisses`，通知 accepted 后分配 MSHR。

PDIP 使用共同 baseline `unified-trigger`：lookup/train 共用 FTQ insertion snapshot，512x8，10-bit tag，25% training，2 targets。
source-relative、timely-trigger、FEC-BTB、ideal-FEC-BTB、victim-BTB 关闭；CRFT 自己的 FEC-BTB 保持开启。
因此“共同发送通路”已经一致，但两套预测/训练结构、地址表达和 FEC 功能仍有差异，不能称为只替换 key 的消融。

历史 CRFT 顺序与 PDIP 顺序不同。换序会同时改变初始仲裁与 probe 注册/回调顺序，现有诊断只测得合并后的时序结果，
尚未分别隔离两者贡献。换序不是复用共同发送通路的必要条件，也未保留为当前主配置。

判断：共享 FDIP、发送与 cache 资源模型适合受控历史对照；重复 CPU FTQ 通知不合理，
因为同一插入事件被额外处理却没有相应硬件端口/带宽代价。恢复它是历史兼容要求，不能再无说明地加回 guard 或交换 child 顺序。

## 7. 已修复、保留缺陷及统计限制

**已修复并保留的 CRFT 问题：** 第二次 probe 注册被阻止；Miss 一对一；显式 Hit listener 驱动 useful；
`pfIssued` 在本 requestor cache accepted 时递增。当前 observed misses=`22,723` 等于 cache demand misses，`pfUseful=2,083`。
旧 `pfUseful=0` 曾是漏计，不是准确率为零。PDIP cache probe 和 FTQ lookup 也保持一次通知。

**FDIP 全宽地址去重缺陷，尚未修复：**
[fdp.hh](../../../../src/mem/cache/prefetch/fdp.hh) 的 `PrefetchRequest::operator==(const int &a)`
与 64-bit `addr` 比较；`fdp.cc` 的 PFQ/TQ `std::find(..., blk_addr)` 会将待比较地址窄化成 `int`。
对无法用 int 表达的 x86 地址可能去重失败。PDIP/CRFT 自己的队列使用全宽地址比较。
这是已定位的源码缺陷，但其性能贡献未做独立消融；保留是为了精确复现历史行为。

**本次文档核对新增的 CRFT 静态检查线索，尚未修复/运行验证：**
`call_region_footprint_table.cc` 的 `train()` 第 130 行用 `regionBase(data_line)`，即 1KiB 对齐，
随后用 `(distance % RegionBytes) / LineBytes` 计算 `dataPos`。两个 1KiB 对齐地址之差是 1024 的倍数，
因此通过范围检查的训练结果 `dataPos` 总为 0，区域内 64B 偏移被丢弃。
例如 callee region=`0x1000`、miss line=`0x1180`，预期位置 6，当前会保存位置 0 并重建成 `0x1000`。
`CallRegionPrefetcher::trainMiss()` 传入的是 `miss.vline`，不是预先编码好的 region ID。
这也值得检查条件分支 byte 位置是否被关联到错误的重建行。
本轮只确认静态表达式与调用关系，没有测量此问题的频率或修复收益；不得拿它解释已完成的 guard 消融。

**统计口径必须保持：**

- 选 measurement core1 的最后一个完整 stats 块，不能读 core0 或 warmup 块。
- 按实际 `config.json` 的类型和 `path` 找 child。当前 CRFT 是 `prefetchers0`，PDIP 是 `prefetchers1`；换序组 CRFT 是 `prefetchers1`。
- CRFT child `pfIssued` 是 cache accepted；FDIP、PDIP child 及 Multi `pfIssued` 是 queue dequeue。不要把它们直接相加比较。
- accepted 统一读 cache `HardPFReq.mshrMisses::<requestor>`；PDIP 另有 request identity 的 `pdipQueueIssued = pdipAccepted + pdipDropped`。
- Multi dequeue = accepted total + duplicate drops；generic `pfLate` 是命中 tags/MSHR/WB 的重复丢弃，不是 demand 早于 refill 的晚到。
- `pfUseful` 是窗口内 owned-prefetch 使用观测。跨 warmup/ROI 和期末在途请求使它不能直接成为严格准确率。
- `Multi::prefetchUnused()` 广播给 child，child `pfUnused` 不能用于按 requestor 计算 unused 率。
- FDIP `fdipInsertions` 仅声明但没有递增，不能当作可信 FTQ 通知次数。
- CRFT 尚无完整 accepted/fill/use 生命周期，严格 timely/late/unused 分类仍未知。

## 8. 后续工作优先级

1. 保留当前历史兼容配置与冻结 binary；先核对 hash、child 顺序、最终 stats 与证书。不要把重构后的结果继续命名为本次历史 0.51。
2. 给 footprint 训练增加有独立预期值的定向验证：同区域不同 64B line、下一 segment、越界、条件位置与重建行。先确认并修正行对齐问题，单独记录行为变化。
3. 独立验证并修复 FDIP full-width PFQ/TQ 去重；不要同时修改 listener guard、PHR 或 child 顺序。变化影响共享 FDIP，必须重建并在同 binary 上重新跑 PDIP 对照。
4. 分离历史兼容行为与合理单次 FTQ 通知模型。需要用户明确采用哪一种主行为；不得用幂等修复结果替代已要求的历史恢复结果。
5. 隔离 child 仲裁顺序与 callback 顺序；诊断 user/kernel ROI 差异及关键 stall/translation/queue/MSHR 事件。当前只有窗口总计，尚无完整性能差距分解。
6. 完善 CRFT request identity 生命周期并通过 smoke 闭合，再比较 timely/late/useful、重叠/新增覆盖与带宽成本；最后才考虑 PHR/context 架构实验。

每个源码、binary、输入、统计定义或测量范围变化，都需新 ID、新的 `06_running/<timestamp>/EXPERIMENT.md`、冻结输入和 binary、
build/static 与 smoke 门禁。正式运行先提供用户可复制的命令、输出目录、workload/SID、warmup/measurement、timeout/concurrency，
由用户执行；既有授权不允许忽略当前 user-run gate。全部完成后才归档，不混用旧 baseline，不发布部分汇总或 GeoMean。

## 9. 接手核对及分析命令

下面从 `/data1/GB/gem5` 执行，不启动 gem5。不要调用旧 `launch.sh` 当作检查命令。

```sh
cd /data1/GB/gem5
CRFT_HANDOFF_EXP=results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025
git branch --show-current
git log -1 --oneline
git status --short --untracked-files=no
sha256sum build/X86/gem5.fast "$CRFT_HANDOFF_EXP/binary/gem5.fast"
cmp gem5-configs/util/cache_configs.py "$CRFT_HANDOFF_EXP/configuration-legacy/util/cache_configs.py"
(cd "$CRFT_HANDOFF_EXP/binary" && sha256sum -c SHA256SUMS)
(cd "$CRFT_HANDOFF_EXP/configuration-legacy" && sha256sum -c SHA256SUMS)
(cd "$CRFT_HANDOFF_EXP/configuration" && sha256sum -c SHA256SUMS)
rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' "$CRFT_HANDOFF_EXP"/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log
rg -n 'Exit status:' "$CRFT_HANDOFF_EXP"/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/time.txt
sed -n '1,100p' "$CRFT_HANDOFF_EXP/analysis/validation.json"
sed -n '1,100p' "$CRFT_HANDOFF_EXP/validation-smoke/validation.json"
ps -eo pid,ppid,etime,args | awk '/crft-pdip-shared-fdip-restore|crft-fdip-listener-ablation|crft-oldbinary-provenance|gem5-old-source-reconstruct/ && !/awk/ && !/zsh/ {print}'
```

预期：两个 binary hash 为第 2 节的值；`cmp` 返回 0；三份快照 checksum 全部通过；
三个 formal 日志各一条 completion marker 且无 fatal/panic/Traceback，exit 均为 0，两个 validation 均 `passed`/`3/3`；无相关 runner/gem5/build 进程。
hash/cmp 失配时先查明漂移，不复用结果。

以下只做已有输出分析，会重新生成派生 CSV/JSON/PNG/PDF，不启动仿真；交接阶段未重新执行它们：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root "$CRFT_HANDOFF_EXP" --smoke
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root "$CRFT_HANDOFF_EXP"
```

主分析器 [analyze_crft_shared_fdip.py](../../../../util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py)
按类型发现 child、核对共同 FDIP 参数与接受/丢弃闭合，调用 CRFT/PDIP 分析器完成各自门禁。
正式命令同时生成 `analysis/comparison.csv`、`validation.json`、`comparison.png`、`comparison.pdf`。
闭合失败或缺 counter 必须报错，不能把缺字段补零。

## 10. 旧文档与禁止误用项

- [最初 HANDOFF](../../06_running/crft-fdip-tpcc2-1m1m-20261006-2236/HANDOFF.md) 是 10 月 6 日构建尚未完成时的快照，不能沿用其 PID、旧 hash、未验证状态或启动规则。
- 本目录 `configuration/` 是换序组；恢复主行为应核对 `configuration-legacy/`。
- 原始输出已经完成，旧 launcher 设有拒绝覆盖保护；不要删除输出后重用原 ID。
- 本次 PDIP 是相同恢复 binary 下的 TPCC2 对照，不是既有 77-run matrix 的可复用测量版本。共同 T0 定义保持，但测量版本不能跨 binary 混用。
- 保留 unrelated 进程与结果；清理只针对经确认属于本实验的进程组/无效产物，不能全局 `pkill gem5`。
- “修复已验证”“历史行为已恢复”“架构优劣已证明”是不同结论。本次完成前两项中的已列验证范围，尚无稳定的 CRFT 架构性能归因。
