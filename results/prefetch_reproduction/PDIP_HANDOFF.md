# PDIP / HBE 当前交接

更新时间：2026-11-06，Asia/Shanghai。仓库 `/data1/GB/gem5`，分支 `pdip`。
本文替换本文件之前的交接内容，仅保留本次继续工作所需的信息。不要混入旧二进制的性能数据。工作树有大量无关修改与未跟踪结果，禁止 reset/clean、广泛删除或批量提交。

## 当前结论与优先事项

用户要求：删除 backing 的 full-key/valid/age side-array；L1 用完整 tag，驱逐时恢复 trigger，再按 L2 自身容量/way 重新索引。修改已完成，并修复正式实验暴露的非 canonical 地址 fatal。

接手顺序：

1. 使用下面的 **canonical48fix 新正式目录**，检查是否已由用户启动。未启动时只给命令，不代为启动正式实验。
2. 如已启动，优先读取 `run-status.json` / `runner.log`；只在失败时读具体任务日志。
3. 44/44 正式任务全部验收后才发布正式性能结论。短回归只证明功能/统计检查通过，不能作为 10M/100M 性能结果。
4. 256 核面积是 McPAT 面积复制/求和模型，不是 256 核 gem5 性能仿真，也不是完整布局面积。

最新代码提交：

- `6c1c73a870`：backing 记录内 tag/NRU、local full tag、四臂 runner；原 Kafka/SE smoke 通过。
- `d321276a0b`：256 核 22nm McPAT 面积模型脚本与 XML/求和验证。
- `92b946e33c`：非 canonical 来源 admission guard；11 workload × 4 臂共44组全系统短回归通过；runner 记录具体失败原因，provenance 纳入 `pdip.cc`。

## 当前架构语义

- 单上下文建模；`metadataKey()` 的 addressSpace/context/secure 固定零，不宣称支持多地址空间隔离。面积复制到256核不改变此语义。
- 64B line，canonical48 VA，L1 local 256 entries / 8-way = 32 sets。
- L1 logical full tag 为 `48-6-5=37 bit`；`localFullTag` 在 C++ 中用 uint64_t 存储，不能按 sizeof 作为硬件面积。
- 驱逐时：`source = sign_extend_48(((fullTag * localSets) + physicalLocalSet) << 6)`；set 来自被选中的本地行，不从 duplicate full-source directory 反推。
- 本地 `metadataKey` / trigger 等完整副本仍为模拟回调、测量和恢复断言服务；local 命中比较用 full tag。不能宣称所有 simulator map/queue 都已硬件化或免费。
- HBE backing：encoded row 固定10B，targetCount 非零表示占用，记录内10-bit tag 命中，invalid-first / NRU 替换。已删除 per-row `metadataKeys`、`metadataValid`、`metadataAges`。
- HBE backing `sets = floor(bytes/10/ways)`，index=`(source>>6)%sets`，tag=`floor((source>>6)/sets)&1023`；尾部放不下整组的空间不算容量。4KiB/8-way 实际408条，40KiB/16-way4096条，80KiB/16-way8192条。
- backing short tag 有意允许别名；不存在隐藏 full-key comparator。backing 写入重新生成其当前 geometry 的短 tag。
- Raw fixed delta34 backing 保留11B/row、44KiB/4096rows、固定512sets×8ways记录组织；`--pdip-backing-assoc 16` 是该 raw 模式现有配置要求，不代表其逻辑记录表是16-way。
- 层次策略仍为 dirty local eviction 写回；训练需要时装入 local；L2 lookup hit 消费快照，不自动提升到 L1。不是 exclusive victim cache，也未改为 lookup-hit promotion。
- backing 事务串行扫描当前组涉及的64B reserved data lines，每个读/改写行付数据阵列访问延迟。普通 L2 请求优先。
- `pdipMetadata.bytes = 64*(dataReadLines+dataWriteLines)`；这是 L2 metadata 数据阵列访问流量，**不是 DRAM 字节数**。不能再用旧版 `bytes=10*(reads+writes)` 检查。
- 单事务缓冲有界；read/write queues、residency/miss maps 等额外硬件预算尚未完整建模。

主要代码：

```text
src/mem/cache/pdip_metadata.hh
src/mem/cache/base.hh
src/mem/cache/pdip_metadata.cc
src/mem/cache/prefetch/pdip.hh
src/mem/cache/prefetch/pdip_virtual.cc
src/mem/cache/prefetch/pdip.cc
util/prefetch_reproduction/plots/03_diagnostics/run_pdip_inband_four_arm.py
util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_inband_backing.py
```

## 正式实验故障与修复

失败旧目录：`06_running/pdip-inband-four-arm-20261106-202222/`（本文件中 `06_running/` 均相对 `results/prefetch_reproduction/`）。

- 用户于20:23:02启动，20:23:42终止；0/44验收通过。
- 首错 `benchbase-ycsb/direct`：`metadataKey()` 对非 canonical 地址使用 fatal。
- 其余43组由 fail-fast runner 取消；`exit=-15` 是连带 SIGTERM，不是各自超时或独立硬件错误。
- 独立100K/400K诊断复现：source=`0x1357005100fc0`，截断恢复=`0x357005100fc0`。证据目录 `06_running/pdip-noncanonical-diagnostic-20261106-2039/`。
- FTQ查询可能携带未经合法性验证的预测地址；具体是哪次分支产生、是否最终squash，未做事件级追踪。不要把这个因果细节写成已证实事实。
- 修复：metadataKey 保留原地址，不做 fatal；在 issue/train/find/restore/fill 的虚拟化表 admission 前拒绝非canonical来源，避免截断别名。37-bit方案不变；Base非虚拟化语义未改变。
- 当前仅 warn_once 展示跳过地址，没有新增“跳过总次数”统计，不可由日志次数估算发生频率。
- 旧目录有 `rejected.json`，不得进入任何性能汇总，也不得在该目录恢复新二进制运行。

## 验证证据

最终回归目录：`06_running/pdip-canonical48-all11-smoke-20261106-2042/`。

- 11 workload × direct/hier/hbe/hbe-extra，44/44。
- 100,000 warmup + 400,000 ROI，16 jobs，单组 timeout300s。
- 开始20:42:24，完成20:44:29，失败0、重试0、residual_processes=[]。
- 每组 end of SimPoint interval、实际config/PTW-off、warmup/ROI指令数通过。
- reads=hits+misses、64B访问字节闭合、跨reset累计transaction closure通过。
- intended core1 的FDIP/PDIP生命周期闭合通过，见 `analysis/metrics-closure.json`。
- YCSB与Twitter四臂日志均触发跳过非canonical来源，且正常完成。
- ASAN/UBSAN提取生产backing方法单测通过，包含 canonical/fulltag roundtrip、非canonical反例、way变化、NRU、short-tag alias、重新tag及empty invalidation；`analysis/unit-validation.json`。
- 之前SE的direct/hier/hbe/hbe-extra及4KiB/8-way、80KiB/16-way验证：`06_running/pdip-inband-smoke-20261106-201508/`。该证据属于guard修复前的backing实现验证，不能当作修复后新二进制证据。
- build通过：`/tmp/pdip-canonical-fix-build.log`。

构建命令（系统SCons对Python3.12不兼容，复用以下环境）：

```bash
cd /data1/GB/gem5
PYTHONPATH=/tmp/pdip-l2-scons-20261103 \
python3.12 /tmp/pdip-l2-scons-20261103/bin/scons build/X86/gem5.fast -j16
```

## 新正式实验：已冻结，未由代理启动

```text
results/prefetch_reproduction/06_running/pdip-inband-four-arm-canonical48fix-20261106-2045/
```

冻结 binary SHA256：

```text
a0ba1552270c25e747c3320703c6ac8f52544d0cb3c69ef0e34e888bd28fa666
```

正式binary与上述44组短回归相同。已冻结 `commands.json`、`external-inputs.json`、`provenance.json`；`validation/`保存对应回归凭据。精确workload/sid与完整命令以commands为准。

| arm | local | backing | training / encoding | extra |
|---|---|---|---|---|
| direct | 0 | 44KiB fixed delta34，11B/row | event-trigger | 0 |
| hier | 256 / 8-way | 44KiB fixed delta34，11B/row | event-trigger | 0 |
| hbe | 256 / 8-way | 40KiB / 16-way，10B/row | buffered6 / margin10，shared-base payload60，confidence0 | 0 |
| hbe-extra | 256 / 8-way | 同hbe | 同hbe | 64 original |

共同：FDIP开启、BTB8192、L2TLB1536/8cycles、PTW cache关闭、L2 1MiB/16-way LRU、训练25%；10M warmup / 100M ROI；44任务、最多48并发、单组24000s。

用户启动命令（不要重复prepare已存在目录）：

```bash
cd /data1/GB/gem5
out="results/prefetch_reproduction/06_running/pdip-inband-four-arm-canonical48fix-20261106-2045"
nohup python3 util/prefetch_reproduction/plots/03_diagnostics/run_pdip_inband_four_arm.py \
  run --out "$out" --jobs 48 --timeout 24000 \
  > "$out/runner.log" 2>&1 &
```

状态与分析：

```bash
cat "$out/run-status.json"
tail -f "$out/runner.log"
# 全部完成后runner自动验收并生成analysis/per-workload.csv；手动重验：
python3 util/prefetch_reproduction/plots/03_diagnostics/run_pdip_inband_four_arm.py \
  analyze --out "$out"
```

runner拒绝覆盖已有results；失败后用新timestamp目录重新prepare，不替换旧binary或混用数据。当前analyze给raw IPC和metadata计数，没有speedup图；正式图/归一化分母尚待完整结果后按用户要求实现。四臂没有非虚拟化Base，不能自动用旧Base当受控分母。当前formal不收100K指令窗口P99；若需新版本评分必须新scope增加窗口统计并验证。

## 22nm、256核面积模型

用户明确指定：256个core、256个私有L2、1个共享LLC、256份预取器；LLC容量256MiB、256banks。

最终证据：`06_running/pdip-256core-mcpat22-20261106-2034/`；脚本 `util/prefetch_reproduction/plots/03_diagnostics/model_pdip_256core_area.py`。

- 2GHz、12-wide、ROB512；每核32KiB L1I、64KiB L1D、1MiB/16-way L2。
- local256 HBE主表计入37-bit full tag，总逻辑107bit/row；Base4096×88bit。
- 同一22nm CACTI，字节取整数据与tag分开建模。
- LLC目录采用每64B数据行256-bit sharer vector，额外128MiB目录位；是显式假设，不是实际设计已实现的目录。

| 组件 | PDIP mm² | HBE mm² |
|---|---:|---:|
| 256 core含L1 | 2816.3072 | 2816.3072 |
| 256 L2 | 596.51328 | 596.51328 |
| LLC含目录 | 550.748 | 550.748 |
| 256预取主表 | 27.2704902 | 3.3141974 |
| 合计 | 3990.8389702 | 3966.8826774 |

差23.9562928mm²，降0.600282%；整体逆面积比1.00603907。单预取主表Base0.1065253523mm²，HBE0.0129460835mm²，主表降87.85%并不等于整机降87.85%。HBE backing复用物理L2，不重复计SRAM。

**范围限制**：上述是组件面积小计、不是单片die布局面积；无NoC、I/O、memory controller、封装/chiplet开销；core用stock predictor、14级pipeline和scalar/FP近似，不是完整TAGE/vector/CC/L2TLB电路模型；预取extra64、训练/事务队列、map和控制逻辑尚未建模。必须保持两方案共同组件一致，不得把这个小计包装成完整预取器或完整机器面积。XML活动统计是模板占位值，不报告这些log中的power。

复现（输出必须新目录）：

```bash
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/03_diagnostics/model_pdip_256core_area.py \
  --out "results/prefetch_reproduction/06_running/pdip-256core-mcpat22-$(date +%Y%m%d-%H%M%S)" \
  --config results/prefetch_reproduction/06_running/pdip-inband-fs-smoke-20261106-2015/results/kafka.final/hbe/simpoint-2/config.json \
  --mcpat results/prefetch_reproduction/06_running/pdip-256core-mcpat22-20261106-2034/mcpat \
  --array-model results/prefetch_reproduction/06_running/pdip-256core-mcpat22-20261106-2034/array-model \
  --cores 256 --llc-mib 256 --llc-banks 256
```

产物 `area-summary.json`、`area-breakdown.csv`、PNG/PDF、3个XML和logs；`validation.json`证明XML关键参数、BTB8192、目录与求和一致、无model warning/error。无残留McPAT进程。其他2033/2031-final/2032目录已标superseded，不作最终结果。

## 评分定义与历史结果边界

用户最初公式：

```text
S = 100*(IPC/IPC0) /
    [max(1,A/Amax)*max(1,DRAM_BW/Base_DRAM_BW)*max(1,window_P99_CPI/Base_window_P99_CPI)]
```

用户此前选择Base为预算且两设计面积均未超预算。这个公式只罚超预算，不奖励低于预算，面积因子=1，Base分数100。窗口P99 CPI不是请求P99延迟；IPC也只是吞吐proxy。

历史已接受22组Base vs HBE+extra数据：

```text
06_running/pdip-base-vs-hbe-extra-window-p99-100k-20261106-154113/analysis-recovered-v1/
```

validation passed=true/total22，旧binary SHA `15e1eec9a2d86350928d221707c7f42af664c5379a4ff2cad65de711e3755b86`。这批runner原显示14/22，是零值隐藏计数解析失败；recovered analyzer已验收22/22，不能把原状态误写成8组模拟未完成。

- 原预算公式HBE+extra GeoMean94.3597487，Base100。
- 若**明确修改公式**为额外乘整体 `A_Base/A_HBE`，示例为94.9295941。
- 后一个数混用旧单核HBE+extra性能与当前HBE主表差分的面积小计，仅示意权重，**不是当前新HBE或256核机器的实测综合评分**。
- 每workload历史分数见256核结果目录 `historical-score-scenarios.csv`；原始预算分数见旧窗口comparison.csv。
- 不再引用“2560B对44KiB =>17.6倍”作为完整面积倍率；它遗漏完整tag、extra/control及共同CPU/cache。
- 新版完整性能及P99窗口尚无正式结果，因此当前不能给出新版HBE最终综合评分。
