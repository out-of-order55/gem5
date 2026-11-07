# PDIP / HBE 当前交接

更新时间：2026-11-07T20:33:27+08:00，Asia/Shanghai。仓库 `/data1/GB/gem5`，分支 `pdip`。
本文替换旧交接内容，仅保留当前接手所需状态。工作树有大量无关修改和未跟踪结果；禁止 reset/clean、广泛删除、覆盖结果或批量提交。

## 接手首先做什么

1. **198项容量扫描已由用户启动，正在运行，不要再次启动。** 先读取下文现有目录的 `run-status.json` 和任务 `exit-status.json`；需要解释失败时再读任务日志。
2. 五配置55/55已完成；下文百分比图使用历史FDIP、Base PDIP分母，二进制不同，仅为描述性比较，不是同binary受控提升。
3. 当前尚未解决 refill 与 metadata 的完整阵列仲裁、无confidence的新编码发射选择性、pending提交前local重查等问题。用户目前只要求容量扫描与交接，没有授权继续修改这些架构行为。
4. 正式实验由用户启动；测试/构建/只读检查可由代理执行。不要对当前扫描修改binary、参数或统计；修复后必须新ID重跑。

## 提交与二进制

交接前代码HEAD：`3e464c4a2e6b57d729c023c9edff54edfc6c17d0`。

| 提交 | 内容及验证范围 |
|---|---|
| `84dac77638` | L2 metadata 多事务、连续逐line发射、响应流水、同way普通请求优先 |
| `2392b9a2db` | YCSB 1M+10M计数分析与时序/仲裁限制记录；不代表全部时序已验证 |
| `685d8f376b` / `b69d44fe60` | 五配置封装及共享48任务池；dry-run与stub调度验证 |
| `3e464c4a2e` | 同一封装支持shared-base backing大小/way扫描；198条命令、18种geometry、48-worker stub验证通过；原55任务dry-run保持通过 |

五配置与当前容量扫描使用相同冻结二进制：

```text
SHA256 ebd7a52bbd01d1d1b719361fff917ec7d3a26b9d4f7ef1403fb183c91f7b64e5
06_running/pdip-pipeline-five-10m100m-20261107-163020-402919/binary/gem5.fast
06_running/pdip-shared-backing-10m100m-20261107-202947-433225/binary/gem5.fast
```

目录中的 `settings.json` 记录SHA、启动时HEAD、参数、workload/SimPoint；`launch-command.json`记录启动argv；每项保存command/config/log/stats/exit-status。当前封装未冻结完整源树或外部输入内容hash，不要将这些记录写成完整独立source/input snapshot。

## 当前实现：local、backing及pending

- 单上下文模型，metadataKey的addressSpace/context/secure固定零；没有多地址空间隔离保证。
- 64B line、canonical48 VA；local256/8-way，32sets，逻辑full tag37bit。驱逐以local行tag和set恢复source，再按backing自己的geometry重新索引。非canonical speculative来源被admission guard跳过；warn_once不是总事件计数。
- HBE encoded backing固定10B/row；valid由targetCount非零表示，记录内10-bit tag，invalid-first/NRU。没有backing per-row full-key/valid/age side array；short tag别名是模型语义。模拟器回调/测量map及队列仍存在，不能宣称全部无额外成本。
- `sets=floor(bytes/(10*ways))`，index=`(source>>6)%sets`，tag=`floor((source>>6)/sets)&1023`；capacityRecords=`sets*ways`。尾部不足整组不计容量。
- Raw fixed delta34 backing保持44KiB、11B/row、4096rows、逻辑512sets×8ways；命令中的backing-assoc16是该raw路径要求，不是raw逻辑表16-way。
- 层次策略仍是dirty local eviction写回；训练需要时装入local；backing lookup hit消费快照并发预取，**不自动提升到local**。
- local miss进入restore路径前会检查local、同key脏writeback bypass、negative cache。negative cache记住backing miss，最多256key、LRU；backing变化时保守清空，并用epoch避免旧响应重新缓存过时miss。
- frontend `metadataPending`最多64key，每key callback+lookup合计最多64；达到容量时lookup callback计入lookupDropped，训练update走延后/retry路径。direct/local0路径的容量判断还计入writeback占用。lookupDropped不是全部预取候选数。
- pending submission没有再次检查local是否已被其他路径装入；已有pending在等待期间变成local hit时，仍可能产生L2访问。不要宣称已经实现“出队重查local”。
- L2 metadataRequests排队最多64项；同backing set的RMW串行，跨set且不共享64B line的事务可以同时等待响应。line锁还保护跨组共享的物理行。
- **已改为流水发射**：每次service最多发一个64B数据阵列操作，可逐周期发下一line，无需等待上一line返回；读/写轮换优先。16-way组160B涉及3条line，理想issue为t/t+1/t+2，返回为各自issue+L；当前组所有读返回后才求tag命中并callback。
- 读事务callback可先于NRU维护写完成；callback后frontend pending释放，但L2事务锁要等维护写完成才释放。因此“发预取即可无条件释放整个backing事务”并非当前实现。
- 每line响应延迟为`(sequential_access ? lookupLatency+dataLatency : max(lookupLatency,dataLatency))+responseLatency`；回调不是零周期。精确t+11/12/13仍须issue/response trace验证，不能由总计数证明。
- 普通访问在`BaseCache::recvTimingReq()`记录hit/victim物理way的忙窗口；相同way阻止metadata发射，不同way允许并行，普通请求优先。
- **已知限制**：普通refill数据写未纳入上述way仲裁；sequential_access=false普通tag模型计全way数据访问，metadata仲裁却只使用返回blk的way；normalPriorityWaits按被检查的blocked candidate累加，不能当唯一blocked cycle。
- `pdipMetadata.bytes=64*(dataReadLines+dataWriteLines)`，是L2内部metadata数据阵列流量，不是DRAM带宽。旧`bytes=10*(reads+writes)`验收不再适用。

主要源码/工具：

```text
src/mem/cache/base.cc / base.hh
src/mem/cache/pdip_metadata.cc / pdip_metadata.hh
src/mem/cache/prefetch/pdip.cc / pdip_virtual.cc / pdip.hh
util/prefetch_reproduction/plots/03_diagnostics/run_pdip_pipeline_five.py
util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_backing_pipeline.py
util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py
```

YCSB验证证据：`06_running/pdip-metadata-pipeline-ycsb-1m10m-20261107-1558/analysis/validation.json`。
功能计数检查通过；10M ROI backing reads813212、hits15639、writes6、dataReadLines2439654、dataWriteLines6，negativeHits6443613（local miss的82.84%）、lookupDropped465、ROI末pending1。
该文件明确`timing_and_arbitration_validated=false`、`reusable_baseline_accepted=false`；原完整gem5.log未捕获、fingerprint为运行后记录，不要将其作为完整时序/冻结性能验收。旧交接引用的`/tmp/pdip-l2-scons-20261103/bin/scons`及旧build log当前已不存在，不能照抄其构建命令。

## 已完成五配置：55/55

结果：[五配置目录](06_running/pdip-pipeline-five-10m100m-20261107-163020-402919/)。
开始2026-11-07 16:30:20，完成19:39:42（+08:00）；55/55日志有end of SimPoint interval、stats非空、exit0/complete=true；failed_runs0，未在同目录重试；交接检查时该矩阵无runner/gem5残留。未请求SQL。

| 配置 | local | backing | 编码/训练 | extra |
|---|---|---|---|---|
| direct | 0 | 44KiB raw delta34 | event-trigger | 0 |
| hier | 256/8-way | 44KiB raw delta34 | event-trigger | 0 |
| hbe | 256/8-way | 40KiB/16-way | 旧编码、payload60、confidence2、max-confidence、buffer6/margin10 | 0 |
| hbe-extra-old | 同hbe | 同hbe | 同hbe | 64 original |
| hbe-extra-shared | 256/8-way | 40KiB/16-way | shared-base、payload60、confidence0、NRU、buffer6/margin10 | 64 original |

共同FDIP开启、训练25%、BTB8192、L2TLB1536/8cycles、PTW关闭、物理L2 1MiB/16-way LRU、10M warmup/100M ROI、48全局并行、单项24000s。
HBE旧/新并非单独codec消融：confidence、行替换、target准入/发射规则也随之改变。

基准与展示口径：

- FDIP分母：[latest-fdip-pdip/baseline-fdip.csv](01_baseline/latest-fdip-pdip/baseline-fdip.csv)，历史纯FDIP，binary `5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd`。
- Base PDIP：[latest-pdip/baseline-pdip.csv](01_baseline/latest-pdip/baseline-pdip.csv)，用户2026-10-28选定delta34/PTW-off，binary `e59280a8da4803b6aea975aaaa8dcbc7448e832fee88dca1aeae81c8e0422b8b`；该臂含FDIP+Base PDIP，不是PDIP-only。
- 11固定workload/SimPoint、10M/100M与PTW-off一致，但历史binary不同；只报告描述性比值，**不注册为本轮same-binary受控baseline**。新受控结论须重测同binary FDIP/Base。
- 从最后完整ROI stats block的`board.processor.cores1.core.ipc`取IPC，不取warmup或core0。
- 用户要求图和数值均用百分比：`100*(IPC/IPC_FDIP-1)`；GeoMean先对正IPC比值取几何平均，再减1乘100，不能对百分比直接取几何平均。
- [CSV](06_running/pdip-pipeline-five-10m100m-20261107-163020-402919/analysis-preview/speedup-vs-fdip.csv) **当前已是百分比，不是ratio**；包含11workload+GeoMean。不要再对这些数减1。PNG/PDF每根柱都标出具体百分比。
- [PNG](06_running/pdip-pipeline-five-10m100m-20261107-163020-402919/analysis-preview/speedup-vs-fdip.png) / [PDF](06_running/pdip-pipeline-five-10m100m-20261107-163020-402919/analysis-preview/speedup-vs-fdip.pdf)。图由本次交互内Python生成，尚无独立持久化plot脚本。

逐workload相对FDIP百分比（CSV快照）：

| Workload | Base PDIP | Direct | Hier | HBE旧编码 | HBE+extra旧编码 | HBE+extra新编码 |
|---|---:|---:|---:|---:|---:|---:|
| verilator | +1.59% | +0.22% | +0.33% | +1.19% | +1.24% | +1.62% |
| kafka.final | +5.65% | +4.16% | -4.26% | +6.64% | +6.90% | -4.30% |
| tpcc2 | +3.89% | +4.81% | +3.19% | +3.41% | +4.91% | +3.96% |
| tomcat.dacapo-new | +1.70% | +0.95% | +1.12% | +0.75% | +0.98% | +1.19% |
| ycsb | +3.11% | +2.47% | +3.41% | +3.02% | +3.08% | +3.25% |
| twitter | +4.00% | +2.47% | +3.52% | +3.27% | +3.11% | +3.72% |
| voter | +2.71% | +1.80% | +2.97% | +2.31% | +2.52% | +2.76% |
| smallbank | +12.03% | +4.64% | +6.96% | +11.33% | +11.35% | +12.97% |
| tatp | +8.05% | +4.19% | +6.08% | +8.09% | +8.22% | +9.00% |
| sibench | +6.76% | +4.28% | +0.94% | +7.05% | +7.42% | +8.03% |
| noop | +17.48% | +6.59% | +8.76% | +19.90% | +19.74% | +22.11% |
| GeoMean | +5.99% | +3.31% | +2.95% | +5.96% | +6.19% | +5.64% |

相对Base PDIP的五配置GeoMean百分比为direct-2.5264%、hier-2.8718%、HBE-0.0302%、old-extra+0.1896%、shared-extra-0.3296%（从最终ROI IPC重新计算）。当前55/55完成证据与图表已检查；封装只做completion检查，没有自动生成覆盖全部新统计/配置不变量的正式acceptance报告，勿把state=finished当作一切模型门禁通过。

Kafka当前诊断：shared IPC0.699062，旧extra0.780830，shared比旧extra低10.47%；PDIP发射1855628 vs955757，PFQ等待14911465311 vs7202444146ticks。源码shared强制confidence0并跳过confidence发射过滤、强制NRU；单凭这些总计数不能把退化归因于codec或证明DRAM带宽瓶颈。
`pfUnused`在MultiPrefetcher子项可能共享eviction通知，不能当作owner专属未用预取；优先使用prefetchMetricsV2，并检查对应对象、cohort及闭合。此前将该pfUnused变化当作PDIP专属污染证据不够严谨。

## 当前运行：HBE新编码 backing容量×way

现有目录：[198项容量扫描](06_running/pdip-shared-backing-10m100m-20261107-202947-433225/)。
2026-11-07 20:29:47 +08:00由用户启动；本次交接快照0/198完成，48个gem5活跃，尚无exit-status失败。状态是动态的，以现有文件为准，**不要因0/198认为没有启动**。

使用与五配置相同binary；只扫backing容量，不改变物理L2容量/way。固定shared-base、confidence0、NRU、local256/8-way、extra64 original、buffer6/margin10、训练25%、FDIP开启、PTW-off、10M/100M、jobs48、timeout24000s。

| Backing KiB | 4-way记录数 | 8-way记录数 | 16-way记录数 |
|---|---:|---:|---:|
| 4 | 408 | 408 | 400 |
| 8 | 816 | 816 | 816 |
| 16 | 1636 | 1632 | 1632 |
| 32 | 3276 | 3272 | 3264 |
| 40 | 4096 | 4096 | 4096 |
| 80 | 8192 | 8192 | 8192 |

当前已抽查实际config：新编码、local256/8、extra64、PTW关闭；198条argv完整dry-run验证及48-worker stub已通过。此为命令/调度验证，不是198项实验结果。

**原启动命令，仅用于复现记录；当前已运行，请勿重复执行：**

```bash
cd /data1/GB/gem5
python3 -u util/prefetch_reproduction/plots/03_diagnostics/run_pdip_pipeline_five.py \
  --binary results/prefetch_reproduction/06_running/pdip-pipeline-five-10m100m-20261107-163020-402919/binary/gem5.fast \
  --sizes-kib 4 8 16 32 40 80 \
  --ways 4 8 16 \
  --jobs 48 --timeout 24000 \
  --warmup-insts 10000000 --measurement-insts 100000000
```

重新执行会生成新timestamp目录并重复198项，不会接续当前目录。指定已有`--out`会报错；此封装没有resume。每项结果路径：`<root>/<workload>/l2-<KiB>k-w<way>/simpoint-<sid>/`，**没有额外results层**。

当前监控（只读）：

```bash
cd /data1/GB/gem5
cat results/prefetch_reproduction/06_running/pdip-shared-backing-10m100m-20261107-202947-433225/run-status.json
python3 - <<'CHECK'
from pathlib import Path
import collections, json
root = Path('results/prefetch_reproduction/06_running/pdip-shared-backing-10m100m-20261107-202947-433225')
counts = collections.Counter()
for f in root.glob('*/*/simpoint-*/exit-status.json'):
    status = json.loads(f.read_text())
    stats = f.parent / 'stats.txt'
    ok = (status.get('complete') and status.get('exit_code') == 0
          and 'end of SimPoint interval' in (f.parent/'gem5.log').read_text(errors='replace')
          and stats.is_file() and stats.stat().st_size > 0)
    counts['complete' if ok else 'failed'] += 1
print(dict(counts), 'expected=198')
CHECK
```

`run-status.json`运行中只记录总体running，不逐项刷新完成数；以上exit-status计数更直接。只有state=finished、failed_runs0、198/198完成标记/最后ROI/配置检查、无该root残留进程后，才联合分析18配置并报告GeoMean。当前没有自动analysis/plot或SQL，没有“等待自动生成容量图”的功能。

后续分析以40KiB/16-way为同binary geometry参照，仍应使用本次扫描的对应11项；历史五配置对应臂可以交叉核对，不默认字节相同。stats检查至少包括：

- intended core1每阶段指令数、PTW-off、各arm实际geometry和recordBytes10；reads=hits+misses。
- metadata bytes64B闭合；transaction跨reset和interval末inflight需要累计处理，不能无条件要求单interval started=completed。
- 任意way的数据读line数按组覆盖64B边界计算，不能一律套16-way的3line规则。
- FDIP/PDIP metricsV2生命周期闭合；有SQL时还需integrity；本轮未启SQL。
- 结果脚本放`util/prefetch_reproduction/plots/03_diagnostics/`；用户需要百分比与柱上数字、全11点和GeoMean。

**不要直接复用旧`run_pdip_l2_capacity.py`来验收/启动此轮**：它保留旧side-array时代的`bytes=10*(reads+writes)`、旧统计与source-record说明、旧reference和四例smoke证书依赖。该文件还有无关dirty修改，应保留，不覆盖、不纳入本次提交。

## 已按用户要求删除的数据

2026-11-07 16:39清理结束，用户明确授权“这些全部删除”；1197文件、416.66GiB。SQL及伴随文件351.72GiB、两轮functional checkpoint暂存34.45GiB、旧CRFT disk副本30.50GiB。未删除日志、stats、config、CSV、PNG/PDF、baseline或当前运行文件。不是整个实验目录都删掉。

已删除SQL/SQLite及WAL/SHM等的实验：

```text
03_diagnostics/fec-control-line-window-v2-20261002-222600
03_diagnostics/pdip-capacity-line-11point-1m10m-20261024-1418
06_running/ideal-fec-btb-bim-fix-v2-formal-20261007-1055
06_running/ideal-fec-btb-v1-20261004-174341
06_running/fec-btb-bim-diagnostic-v2-20261007-0905
06_running/fec-btb-bim-diagnostic-v3-20261007-0910
06_running/fec-btb-bim-diagnostic-v4-20261007-0930
06_running/fec-btb-bim-diagnostic-v5-20261007-0940
06_running/fec-btb-bim-diagnostic-v6-20261007-1005
06_running/pdip-hbe-extra-training-dist-20261029-231654
06_running/pdip-hbe-extra-training-dist-20261030-114440
06_running/pdip-hbe-extra-training-dist-20261030-130717
06_running/pdip-shared-base-noconf-retry3-10m100m-20261102-154605
```

另外删除`pdip-functional-seven-20261103-104729`和`pdip-functional-seven-24000s-20261103-141222`的`*/.paper-links/checkpoints`暂存子树（含指向输入的symlink，未跟随删除target），以及`crft-indexed-tpcc2-100k-20261008-2112/inputs/disk.img`。
旧CRFT manifest原始磁盘来源路径已失效；当前/data2同尺寸镜像未做内容hash等价验证，不能保证原输入重跑。

清理明细暂存于`/tmp/gem5-cleanup-delete-plan-20261107.json`（临时证据，可能日后消失）。没有迁移/备份已删除SQL；旧analysis integrity记录只能证明当时检查通过，原事件库已无法重查。不要运行会重新打开已删DB并创建空库的旧分析器；不要再次删仍有效的shared-base 8/11历史结果。

## 面积/评分仅作边界信息

保留[256核22nm面积模型](06_running/pdip-256core-mcpat22-20261106-2034/)及脚本`util/prefetch_reproduction/plots/03_diagnostics/model_pdip_256core_area.py`。
Base/HBE组件面积小计3990.8389702/3966.8826774mm²，整体低0.600282%；模型含256core、256私有L2、256MiB/256bank LLC及目录。不是256核gem5吞吐仿真或完整布局面积，extra64、训练/事务队列及控制未完整计面积。

用户评分原式只罚超预算：`100*(IPC/IPC0)/(max(1,A/Amax)*max(1,BW/BW0)*max(1,windowP99CPI/P990))`。旧窗口数据见`pdip-base-vs-hbe-extra-window-p99-100k-20261106-154113/analysis-recovered-v1/`；不能和当前新binary/面积直接合成正式得分。当前55任务/198任务没有新100K窗口P99，不能报告新版完整综合评分。

## 工作约束

- 不新增未请求的side array、replacement state、promotion、negative-cache机制或其他结构；确需变更时说明语义、容量、时序/面积影响。
- 不凭总计数认定causality；新/旧编码在同次实验中也不等于唯一变量消融。补诊断和修复须保留当前结果边界。
- 只提交已验证且属于当前任务的文件。当前修改交接文档只提交本文件，不提交旧dirty容量runner或大量结果。
- 修改统计后重建实际binary并先smoke检查对象、stats block、事件闭合；正式使用新目录重跑，不能混合旧新产物。
- 交接文档只保留本次内容；历史数据遵循保留规则。不要因存在旧交接快照便删除其所在有效实验数据。
