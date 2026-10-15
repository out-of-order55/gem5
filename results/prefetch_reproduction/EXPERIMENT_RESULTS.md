# 当前实验结果整理

<!-- pdip-buffered-historical:20261011:begin -->
## 用户请求比较：hist buffer PDIP 与原版 PDIP 的历史数据

- 分析完成；这是不同 binary 的历史观察比较，未启动新实验，不注册 reusable baseline、不发布受控总体 speedup/GeoMean。原版 V2 矩阵 22/22、本轮 buffered 11/11 均完成；选取原版 PDIP 的 11 个对应 SimPoint。
- 原版采用 [PDIP T0 / CRFT V2 矩阵](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/EXPERIMENT.md) 的 PDIP arm，冻结 binary SHA256 `58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59` 已重算；每个 workload 的原始 committed instructions/cycles 均精确等于 [2026-10-08 baseline](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/per-workload.csv)。
- Buffered binary 预检 SHA256 `509298471ebd5d3377b0d46e2e8fb216cc8299bfbf5c5f0db17f2dd8a7deb260`。两边 workload/SID、输入路径、10M/100M 区间、实际 FDIP 参数和除 buffer 外的 PDIP 参数一致；buffered 未冻结启动时输入，因此不声称外部输入内容逐字节相同。均使用默认 physical target encoding，source-relative/dictionary 关闭。
- 原始 stats 的 warmup/final V2、cache requestor 和 Multi/child 闭合复核通过；buffered 的 buffer/queue/refill/lookup gate 通过，无相关 runner/gem5 残留。IPC 统一用 final core1 committed instructions/cycles；下列差值为 `(buffered IPC / historical T0 IPC - 1) * 100%`。

| workload | SID | 原版 IPC | hist buf IPC | 历史 IPC 差值 |
| --- | ---: | ---: | ---: | ---: |
| benchbase-noop | 0 | 0.359289 | 0.359745 | +0.127% |
| benchbase-sibench | 0 | 0.419597 | 0.419436 | -0.038% |
| benchbase-smallbank | 1 | 0.364894 | 0.366533 | +0.449% |
| benchbase-tatp | 0 | 0.392812 | 0.398494 | +1.446% |
| benchbase-tpcc2.no_security_features | 2 | 0.820038 | 0.798959 | -2.570% |
| benchbase-twitter | 3 | 0.741421 | 0.750791 | +1.264% |
| benchbase-voter | 3 | 0.604272 | 0.612312 | +1.330% |
| benchbase-ycsb | 3 | 0.788377 | 0.813981 | +3.248% |
| kafka.final | 2 | 0.730906 | 0.731830 | +0.126% |
| tomcat.dacapo-new | 1 | 0.802586 | 0.802608 | +0.003% |
| verilator | 0 | 0.962929 | 0.959478 | -0.358% |

- 观察：8/11 IPC 上升、3/11 下降；YCSB +3.248%，TATP +1.446%，Voter +1.330%，Twitter +1.264%；TPCC2 -2.570%，Verilator -0.358%，Sibench -0.038%。Tomcat +0.003%，数值基本持平。这些差异尚未隔离 binary/source 的影响。

V2 逐 workload（原版 → hist buf，百分数；并非 legacy useful/issued）：

| workload | accuracy | timelyRate | timelyCoverage |
| --- | ---: | ---: | ---: |
| benchbase-noop | 65.83% → 66.75% | 75.38% → 75.53% | 9.94% → 10.36% |
| benchbase-sibench | 66.43% → 67.00% | 78.36% → 78.45% | 8.96% → 9.07% |
| benchbase-smallbank | 62.72% → 63.72% | 78.07% → 77.66% | 10.75% → 11.12% |
| benchbase-tatp | 66.82% → 67.24% | 79.93% → 79.96% | 11.04% → 11.19% |
| benchbase-tpcc2.no_security_features | 37.74% → 37.24% | 88.02% → 87.91% | 4.82% → 4.84% |
| benchbase-twitter | 86.91% → 88.42% | 83.13% → 81.84% | 5.51% → 5.76% |
| benchbase-voter | 87.88% → 86.89% | 84.67% → 82.91% | 7.21% → 6.98% |
| benchbase-ycsb | 87.07% → 84.71% | 75.21% → 74.97% | 3.96% → 4.01% |
| kafka.final | 48.85% → 47.31% | 87.69% → 82.75% | 3.51% → 4.13% |
| tomcat.dacapo-new | 58.08% → 52.09% | 86.37% → 84.42% | 4.49% → 3.98% |
| verilator | 68.74% → 69.21% | 77.33% → 74.09% | 0.79% → 0.77% |

按 raw counts 合并后的 V2 比率（不取 workload 算术平均）：

| 指标 | 原版 | hist buf | 差值（百分点） |
| --- | ---: | ---: | ---: |
| accuracy | 67.1935% | 67.4637% | +0.2702 |
| timelyRate | 79.1509% | 78.7554% | -0.3955 |
| timelyCoverage | 7.5562% | 7.7101% | +0.1539 |

- 定义：accuracy=(timelyUseful+lateUseful)/accepted；timelyRate=timelyUseful/(timelyUseful+lateUseful)；timelyCoverage=timelyEpisodes/shared demandEpisodes。原版 T/L/A=5,264,384/1,386,690/9,898,382，本轮=5,384,715/1,452,548/10,134,726；carry-in 仅在其独立 counters/coverage 中体现，不混入 accepted 的 accuracy。
- 解释：准确率和及时供给占比略升，但 pooled timelyRate 略降，不能称为全面改善预取及时性。buffer >=40-cycle 选择仅占 miss attachment 的10.2927%，不是最终 FEC 训练的及时率，也不能据此归因 IPC。受控结论需要同 binary、冻结输入、相同 ROI 的 buffer on/off 重新测量。
- 产物：[逐 workload CSV](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/per-workload.csv)、[summary](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/summary.json)、[validation](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/validation.json)、[IPC PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/ipc-comparison.png)、[V2 PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/v2-comparison.png)，图均有 PDF。只画 absolute IPC/实际 V2 比率；本轮未满足同 binary baseline 复用门槛，不画总体 normalized performance。
- 用户请求的逐 workload 变化图：[PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/metric-changes-20261011-verified/metric-changes.png)、[PDF](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/metric-changes-20261011-verified/metric-changes.pdf)。三栏分别为准确率变化（pp）、及时率变化（pp）和 IPC 相对变化（%）；绿色表示上升，红色表示下降。
- 变化图复核：`python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_buffered_historical_changes.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011 --out /tmp/pdip-buffered-metric-changes-recheck-20261011`。11 个 workload 的准确率/及时率从原始 V2 计数重算，IPC 从 instructions/cycles 重算，均与 accepted CSV 一致；中文字体和数值标签目视检查通过。不同 binary，仅画逐 workload 历史差值，不发布总体归一化性能。
- 用户要求的分组柱状图（含数值、GeoMean 和 IPC speedup）：[PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/metric-bars-speedup-geomean-20261011/metric-bars-speedup-geomean.png)、[PDF](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/metric-bars-speedup-geomean-20261011/metric-bars-speedup-geomean.pdf)、[CSV](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011/metric-bars-speedup-geomean-20261011/metric-bars-speedup-geomean.csv)。准确率 GeoMean 为 `65.147% -> 64.414%`，及时率 GeoMean 为 `81.157% -> 79.938%`，IPC GeoMean speedup 为 `+0.448%`；IPC 面板直接显示 speedup，不显示 `100%` 基准。
- 分组柱状图复核命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_buffered_historical_bars.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/historical-pdip-comparison-20261011 --out /tmp/pdip-buffered-metric-bars-speedup-recheck-20261011`；12 行 CSV、数值标签、speedup GeoMean、PNG/PDF 和 provenance hash 均已检查。
- launch：不适用，复用完成的 raw 进行历史分析；历史启动记录在各自 EXPERIMENT.md。completion check 由下述 analyzer 的 complete/scope/process/raw gates 完成。CSV/figure 复核命令（从 `/data1/GB/gem5` 执行，输出到临时目录以保留归档）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_buffered_historical.py \
  --original-root results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254 \
  --buffered-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105 \
  --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 \
  --out /tmp/pdip-buffered-historical-comparison-recheck-20261011
```
<!-- pdip-buffered-historical:20261011:end -->

<!-- pdip-buffered-trigger:pdip-buffered-trigger-training-formal-v1-20261010-2105:begin -->
## 已完成：PDIP 原始 trigger hist buffer（11 个固定代表点）

- 类别：03_diagnostics；用户执行 wrapper 后完成 11/11，失败/重试 0、exit0，无本次 wrapper/runner/gem5 残留；运行时间 2026-10-10T21:44:25+08:00 至 2026-10-11T00:13:35+08:00。所有日志各有唯一 `end of SimPoint interval`，final stats/config/command/status 非空，10M warmup、100M core1 measurement。
- 实际配置：FDIP+PDIP unified-trigger、512x8/tag10/train25%、BTB8192；buffer 6 个 FTQ 插入快照，service-latency deadline 40 cycles；source-relative/dictionary/timely-trigger/FEC-BTB/oracle/victim 关闭。原始 trigger 仍是 resteer/lastTaken，lookup/issue 不因 buffer 替换。
- 构建 binary SHA256 预检记录为 `509298471ebd5d3377b0d46e2e8fb216cc8299bfbf5c5f0db17f2dd8a7deb260`，分析时 current binary 重算相同。正式启动时未冻结 source/config/input/binary 快照或按进程记录 binary hash，不把本组注册为 reusable baseline。历史 baseline binary 不同，本轮没有同 binary 的 buffering-disabled T0 arm，不将历史差值作为本轮受控 speedup/GeoMean；用户请求的跨 binary 历史比较见前述比较记录。
- 验证通过：warmup/final metrics V2 生命周期闭合、独立 cache requestor accepted、Multi/child 求和与共享 demand denominator；IPC 从 final core1 committed instructions/cycles 重算。buffer `timely+fallback=selected=lead samples`，histogram >=40 bins 等于 timely。PDIP `queue=accepted+dropped`、`accepted=refills+inflight`、lookup hit/miss 闭合；sibench/tatp 各留 1 个 inflight，合计 2。
- Hist buffer 合计：observed 1,355,417,300 个 FTQ 插入快照；selected 17,374,647 次，timely 1,788,313（10.2927%）、fallback 15,586,334（89.7073%）、noEligible 1、squashed 345,852,400；criticalBlocks 1,497,863、trainingEvents 372,065。observed 包含重复 trigger 地址；selected 在 I-cache miss 到达时计数，早于 FEC 高成本/后端停顿筛选，不能解释为最终训练 FEC 的及时率。
- 实际 PDIP request metrics V2：Q=11,795,153，A=10,134,726，D=1,660,427；A=T 5,384,715 + L 1,452,548 + N 3,297,307 + P 156，O/X=0。pooled accuracy=(T+L)/A=67.4637%，timelyRate=T/(T+L)=78.7554%，timelyCoverage=timelyEpisodes/shared demandEpisodes=7.7101%。这些是实际 request/demand 供给比例，不能作为 hist buffer 的因果收益；legacy pfUnused 是共享计数，不单独归属 PDIP。

| workload | SID | core1 IPC | buffer >=40 / selected | trainingEvents | V2 accuracy | V2 timelyRate | V2 timelyCoverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| benchbase-noop | 0 | 0.359745 | 17.24% | 67,471 | 66.75% | 75.53% | 10.36% |
| benchbase-sibench | 0 | 0.419436 | 7.62% | 65,289 | 67.00% | 78.45% | 9.07% |
| benchbase-smallbank | 1 | 0.366533 | 7.92% | 86,550 | 63.72% | 77.66% | 11.12% |
| benchbase-tatp | 0 | 0.398494 | 8.83% | 64,378 | 67.24% | 79.96% | 11.19% |
| benchbase-tpcc2.no_security_features | 2 | 0.798959 | 22.82% | 13,192 | 37.24% | 87.91% | 4.84% |
| benchbase-twitter | 3 | 0.750791 | 3.96% | 16,176 | 88.42% | 81.84% | 5.76% |
| benchbase-voter | 3 | 0.612312 | 13.33% | 19,209 | 86.89% | 82.91% | 6.98% |
| benchbase-ycsb | 3 | 0.813981 | 1.07% | 17,522 | 84.71% | 74.97% | 4.01% |
| kafka.final | 2 | 0.731830 | 4.57% | 6,310 | 47.31% | 82.75% | 4.13% |
| tomcat.dacapo-new | 1 | 0.802608 | 2.01% | 3,984 | 52.09% | 84.42% | 3.98% |
| verilator | 0 | 0.959478 | 34.64% | 11,984 | 69.21% | 74.09% | 0.77% |

- 观察：多数 cache miss 对应选择使用 fallback；保留的 6 个 FTQ 快照在这些时刻通常未达到 40-cycle deadline。无最终 FEC 训练的 timely/fallback 统计，因此不进一步归因；后续测量 buffer 的 IPC 作用需要同 binary、同输入和同区间的 unbuffered T0 对照。
- 证据：[EXPERIMENT.md](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/EXPERIMENT.md)、[raw](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/formal/)、[逐 workload CSV](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/per-workload.csv)、[JSON](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/aggregate.json)、[buffer PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/buffered-trigger-selection.png)、[IPC PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/ipc-by-workload.png)、[request outcomes PNG](03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/analysis/pdip-request-outcomes.png)。各图均有 PDF。初版派生数据保留在 analysis-initial-20261011，accepted 定义以 analysis/ 为准。
- 启动：已完成的历史 wrapper 命令完整保留在 EXPERIMENT.md 和 launch-command.sh。重新运行必须新 ID/目录，不能覆盖本组。
- 完成检查、CSV、绘图复核（从 `/data1/GB/gem5` 运行；后两步为同一分析命令）：

```bash
python3 -m json.tool results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/run-status.json
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_trigger_formal.py --root results/prefetch_reproduction/03_diagnostics/pdip-buffered-trigger-training-formal-v1-20261010-2105/formal --out /tmp/pdip-buffered-trigger-analysis-recheck-20261011
```
<!-- pdip-buffered-trigger:pdip-buffered-trigger-training-formal-v1-20261010-2105:end -->

<!-- prefetch-metrics-v2:begin -->
## 已实施并通过短验证：各 child 独立 prefetchMetricsV2

- 公共 cache 观察点按真实 RequestPtr 归属 FDIP/PDIP/CRFT，保留 legacy 统计和 predictor feedback。`pfLate` 仍是历史 admission duplicate proxy；新 lateUseful 由实际 demand 等待定义，并拆成 lateMshr 与 lateReady。
- [最终预检与验证记录](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/EXPERIMENT.md)。`Q=A+D`、`A=T+L+N+O+X+P`；accuracy=(T+L)/A，timelyRate=T/(T+L)，timelyCoverage=child timely demand episodes/shared first-demand episodes。ROI accepted cohort 与 demand episode cohort 分开，warmup accepted 作为 carry-in；响应依据实际 extracted MSHR targets，timely 还检查 whenReady。
- gem5.fast 构建、18/18 lifecycle tests、6/6 workload path tests、6/6 SE、6/6 FS 全部通过；2026-10-09T22:32:17+08:00 完成，失败/重试/本轮残留进程为0。FDIP、PDIP T0、CRFT 的实际实例、cache requestor admission、所有 stats block 的事件闭合与公式一致性通过；reset carry-in、cache/MSHR/WB duplicate、lateReady、standalone均覆盖。冻结binary SHA256：`58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59`。
- data2 根目录已用于kernel/disk/checkpoint/SimPoint，amd64和amd64-java正式image均可恢复；11/11输入集合、33/33三臂dry-run已核对。路径提交 `0b5551881e`。旧2105/2201的初版metric验证已reject并删除raw metric与旧binary，由2227新binary完全重跑替代，不混用统计；其中独立输入迁移验证仍有效。
- bounded FS逐workload证据：Verilator PDIP A259=T141+L34+N84，CRFT A135=T92+L4+N39；TPCC2 PDIP A2421=T1195+L407+N813+P6，CRFT A4609=T3880+L108+N618+P3。所有FDIP/SE逐case数值和分母见[CSV](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/metrics-v2.csv)、[validation](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/validation.json)、[PNG](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/metrics-v2.png)、[PDF](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/metrics-v2.pdf)。需求包含speculative fetch；accuracy受pending截尾，coverage是实际供给贡献，不是增量miss消除率。
- 复验launch：`bash results/prefetch_reproduction/05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/launch-smoke.sh`（已完成目录拒绝覆盖，重跑须新ID）；completion/CSV/figure：`bash results/prefetch_reproduction/05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/check-smoke.sh`。尚未启动正式性能矩阵，不能用本轮短测试解释历史speedup；正式对照需同binary并由用户通过wrapper启动。实际dirty构建源码已冻结，不声明pristine HEAD独立构建通过。
<!-- prefetch-metrics-v2:end -->

<!-- crft-history-lifecycle:begin -->
## 已验证：CRFT 复用 BPU history 生命周期

- 调用记录挂入 BPU PredictorHistory，在 predecode 传到 DynInst，由精确 CPU commit 更新 owner。BPU history squash/target correction 直接取消共享记录；删除独立 pending map、FTQ 编号查找与 CRFT ROB squash listener。六项 recent FIFO 与 committed owner stack 保留；FIFO 淘汰只删除候选，不失效正常未提交调用。
- 验证：[EXPERIMENT.md](06_running/crft-history-smoke-20261009-1121/EXPERIMENT.md)，binary `545509bd56f78b8477c58d996ef717589614ce78a4ef74503b91f23a2b910e7d`。26/26 C++ tests、2/2 SE、3/3 FS、3/3 synthetic cases 完成，2026-10-09T11:27:00+08:00 无残留测试进程。
- 生命周期统计为 lifetime Value，跨 stats reset 保留：observed=committed+squashed+corrected+pruned+reset+pending。pruned 新定义为无明确消费/取消的丢弃，三个 FS 均为零，不能与旧版本 FTQ pruning 计数比较。

| Smoke | core1 指令 | core0 指令 | hostSeconds | wall 秒 | pending 当前/峰值 | observed | committed | squashed | corrected | CRFT accepted |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TPCC2 SID2 100K | 100003 | 271742 | 7.45 | 25.572 | 0/76 | 23660 | 1813 | 21812 | 35 | 99 |
| TPCC2 SID2 1M | 1000005 | 1917025 | 42.70 | 59.867 | 3/76 | 197297 | 22756 | 174444 | 94 | 4609 |
| Tomcat SID1 1M | 1000003 | 6172 | 9.70 | 27.614 | 3/76 | 78585 | 10144 | 67143 | 1295 | 0 |

- [CSV](06_running/crft-history-smoke-20261009-1121/analysis/lifecycle-smoke.csv)、[闭合验证](06_running/crft-history-smoke-20261009-1121/analysis/validation.json)、[PNG](06_running/crft-history-smoke-20261009-1121/analysis/lifecycle-smoke.png)、[PDF](06_running/crft-history-smoke-20261009-1121/analysis/lifecycle-smoke.pdf)。原有lookup/training/translation/feedback/demand/accepted闭合通过；Tomcat零accepted由省略的requestor行、已发出0和其余requestor总和确认。
- SE两次各601=301提交+299纠错+1 squash，pending0/peak2；FEC-BTB off/on更新0/4。500次直接取消在2K/20K/100K live history下耗时4.078/5.190/4.798微秒。此项与旧无关FTQ查找微基准不同，不构成workload speedup。
- 启动/完成检查/CSV/PNG/PDF复现命令完整保存在EXPERIMENT.md。Smoke不是110M正式结果，未发布IPC speedup、GeoMean或热点占比；旧FDIP/PDIP测量不跨binary归一化。
- 新正式目录：[crft-only-11workloads-history-20261009-1128](06_running/crft-only-11workloads-history-20261009-1128/EXPERIMENT.md)，已冻结70个外部输入，预检/脚本语法/11-command dry-run通过，formal0/11。保留CRFT-only、10M warmup+100M measurement、jobs16/实际11、timeout24000s；用户执行 `sh results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/launch.sh`。其wrapper先验证输入，全部完成后验收lifetime调用闭合与普通计数器跨reset的translation闭合并输出CSV/PNG/PDF。1036目录是旧binary候选，本版请使用1128目录。
<!-- crft-history-lifecycle:end -->

<!-- crft-lifecycle-fix:begin -->
## 已验证：CRFT 调用记录清理与长 smoke

- 修复提交：`d9f74e2489`；FTQ squash 改为按键定位，ROB squash 清理已消费的调用，提交新控制指令时删除旧FTQ未提交记录；仅调用和taken cond克隆PC。保留既有请求索引优化和其他dirty修改。
- 验证目录：[crft-lifecycle-smoke-20261009-1016](06_running/crft-lifecycle-smoke-20261009-1016/EXPERIMENT.md)；binary `0c54a890d6bf9380b802c23b02b95a1967cdba8e0836ed78c4db31c36e9b3390`；2026-10-09T10:16:00+08:00至10:33:00+08:00完成3/3 FS、2/2 SE、21/21 C++ unit tests、3/3 runner success/failure/timeout tests，无残留进程。新增current/peak/pruned/squashed统计按实际core1 CRFT实例验证，原有lookup/training/translation/feedback/demand/accepted闭合通过。

| Smoke | core1指令 | core0指令 | hostSeconds | 进程wall秒 | pending当前/峰值 | pruned | squashed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TPCC2 SID2 100K | 100003 | 271719 | 7.85 | 26.066 | 0/76 | 2939 | 18885 |
| TPCC2 SID2 5M | 5000004 | 115350759 | 732.74 | 750.407 | 19/82 | 136146 | 840029 |
| Tomcat SID1 5M | 5000001 | 8180 | 53.35 | 70.936 | 5/76 | 59105 | 248484 |

- [逐测试CSV](06_running/crft-lifecycle-smoke-20261009-1016/analysis/lifecycle-smoke.csv)、[统计闭合](06_running/crft-lifecycle-smoke-20261009-1016/analysis/validation.json)、[PNG](06_running/crft-lifecycle-smoke-20261009-1016/analysis/lifecycle-smoke.png)、[PDF](06_running/crft-lifecycle-smoke-20261009-1016/analysis/lifecycle-smoke.pdf)。SE peak2、pruned0/squashed3；FEC-BTB off/on更新0/4，验证预期zero/nonzero行为。
- 500次无关FTQ squash在2K/20K/100K pending下耗时约16.5/39.1/50.8微秒，旧100K扫描约0.847秒；retirement后pending全部释放。此为微基准，不是workload speedup。FS 100K到5M的pending峰值76到82，验证本轮生命周期增长被限制；无旧run现场map/profile，不能宣称确定其热点占比。
- TPCC2较长宿主耗时伴随其他核心大量执行；5M core1时core0已执行1.15亿指令。不能只按core1条数线性推算宿主耗时。perf_event_paranoid=4与Yama阻止采样/附加调试器，未修改系统策略；未验证110M正式完成，无硬件IPC/speedup/GeoMean结论。
- runner补齐command.json/time.txt/process.json/exit-status.json。首个100K准备缺少冻结runner的PDIP_REPO_ROOT，GNU time在gem5启动前失败；该目录排除，使用绝对路径和明确repo root的新retry通过。
- Smoke启动/检查/analysis/figure命令见上述EXPERIMENT.md；CSV/图复现：`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_lifecycle_smoke.py --root results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016 --out results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/analysis`。
- 新11-workload CRFT-only正式目录已准备：[预检](06_running/crft-only-11workloads-lifecycle-20261009-1036/EXPERIMENT.md)，10M+100M、jobs16/实际11、timeout24000s，binary/config/runtime固定、外部输入SHA256与size/mtime记录。正式0/11，须用户执行 `sh results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/launch.sh`；脚本先验输入，再经required wrapper启动，全部成功后自动验收/输出CSV与PNG/PDF。completion监控/analysis命令及全部闭合在预检中；旧FDIP/PDIP数据不跨binary归一化。
<!-- crft-lifecycle-fix:end -->

<!-- crft-two-level:begin -->
## Smoke 已完成：CRFT 两级表、单 trigger 双 target

- 实验 ID：crft-two-level-smoke-v3-20261008-180003；类别 05_smoke_setup；[最终目录](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003)。两组顺序 SE integration test，FEC-BTB off/on，concurrency1，timeout180s，300 次嵌套调用；无 SimPoint、无正式实验。2/2 完成，2026-10-08T18:00:03+08:00 至18:01:35+08:00；18:02:54+08:00 无本实验残留进程。
- 配置：ContextTable 和 FunctionFootprintTable 各16x4；精确 call PC+callee entry tag，两个关系 link，共享三个 cond footprint，五位64B mask；confidence2，service40 cycles。验证实例 `system.cpu.icache.prefetcher`，解析唯一完整 stats block。
- 命令及所有计数语义/非零门槛见 [EXPERIMENT.md](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/EXPERIMENT.md)；完成 marker 是 `CRFT smoke exit: exiting with last active thread context (code 0)`，miss/lookup/training/translation/accepted/unused-feedback 闭包全部通过。16/16 C++ 单元测试通过；SHA256 `4b316d498e7ff14a455e133a84841cb6817af34a7341862b28dd64ed59a476c4`。
- 拒绝记录：crft-two-level-smoke-20261008-173446（SHA256 735ef80821b7caad34297728e668333395da990746560f2ea0578ed343f6110b）因重复继承参数导致基类 on_inst=false，4215 demand misses 对应0 CRFT observations；crft-two-level-smoke-v2-20261008-175258（SHA256 3e7138f13402e94fd2364cc8f1ddf193b0fe15c6c98c45229f3de8d78e167dc1）因 unused 反馈依赖未填充的 eviction hwPrefetched 字段而未通过非零门槛。两轮均不纳入任何聚合，由 v3 替代，完成拒绝记录后删除旧 artifacts。
- 每个 test 均有 lookup601=hit600+miss1，training2410=call1205+cond1205，translation1461=success1461+failure0，L1I demand/CRFT observed3618/3618，accepted308，useful4，unused4=penalty4+stale0。FEC-BTB updates off/on 为0/4；其他计数逐 test 见 [CSV](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/smoke.csv)、[闭包 JSON](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/closure.json)、[PNG](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/smoke.png)、[PDF](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/smoke.pdf)。只验证功能与统计，不发布性能/因果/GeoMean。
- 复核/CSV/图命令：`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_two_level_smoke.py --run-dir results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/btb-off --run-dir results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/btb-on --out results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis`。launch 仅用于新目录，不覆盖现有数据；完整 copyable 两个 smoke 命令见实验记录。
<!-- crft-two-level:end -->

## 已拒绝：CRFT/PDIP probe guard 轮中的 PDIP formal（crft-vs-pdip-tpcc2-1m1m-probe-fix-20261007-084151）

- 状态：已拒绝，不纳入任何性能汇总。该轮使用二进制 `fa6d7503ee91ee4e787673ef2c8e0f6f00cf2a89e447e3d8ac4df6325ba37b65`；CRFT formal 可以闭合，但 PDIP 的 `instCacheMisses=0`、`trainingEvents=0`、`issued=0`，而同一 L1I 有 demand miss，说明幂等 guard 在 `MultiPrefetcher` 直接调用子类 C++ 注册后，阻止了后续 Python `registerCache` 路径补注册 PDIP 的自定义 Hit/Miss listener。
- 替代实验为 [`03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/`](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/)，修复后重新 build、smoke 和 formal；旧目录不作为结果来源。

## 已完成：PDIP cache probe listener ordering 修复后的 CRFT/PDIP TPCC2 1M+1M（crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924）

- 修复提交为 `f5d78b6b9c`：PDIP `PriorityDirectedPrefetcher::regProbeListeners()` 使用父 cache 的 `probeManager` 注册 Hit/Miss；该 manager 在 `setParentInfo` 阶段已存在，不依赖 Python `registerCache` 的时序。build 成功，binary SHA256 为 `504f1158f3136c014111c642bb0918152edb7caf0cf39d9d41cff33e5a167c38`。
- 100K smoke 通过：PDIP `instCacheMisses=3256` 等于 L1I demand miss `3256`，`missesMatchedFTQ=3201`，`trainingEvents=105`，`issued=292`，且 `pdipQueueIssued=292=pdipAccepted(226)+pdipDropped(66)`；无残留进程。
- 正式 CRFT 与 PDIP 均 `1M warmup + 1M measurement` 完成，2/2，退出状态 0，均有 `end of warmup, starting to simulate SimPoint` 和 `end of SimPoint interval`，stats/config/time 非空，无残留 gem5。CRFT+FDIP：`IPC=0.518642`、cycles `1,928,116`、L1I demand miss `22,723`；FDIP+PDIP：`IPC=0.529218`、cycles `1,889,580`、L1I demand miss `19,239`。PDIP 相对 CRFT 为 `+2.039%` IPC、`-1.999%` cycles、`-15.332%` L1I demand misses。
- CRFT 计数：accepted `13,661`、useful `2,083`、training `5,409`；PDIP 计数：queue-issued `6,162`、accepted `5,026`、dropped `1,136`、fills `5,026`、training `456`、timely useful `2,771`。修复后的 PDIP miss/FTQ 闭合为 `instCacheMisses=19,239=L1I demand miss`，`core.ftq.inserts=1,262,788=PDIP.ftqInsertions=tableLookups`。
- 解释限制：CRFT 开启 FEC-BTB、canonical PDIP 关闭 FEC-BTB，因此这里只能作为 bug 修复后的诊断比较，不能作为公平的 CRFT/PDIP 硬件收益结论；`pfUseful`/admission 统计是窗口局部值，ROI 边界在途请求保留为 `unknown_or_overlap`。原始结果、CSV 和图见 [实验记录](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/EXPERIMENT.md)、[CSV](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/analysis/crft-vs-pdip.csv)、[PNG](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/analysis/crft-vs-pdip.png)。

<!-- pdip-request-fix:pdip-physical-request-t0-fix-v1-20261005-124825:start -->
## 已完成修复验证：PDIP 物理请求与默认 T0（pdip-physical-request-t0-fix-v1-20261005-124825）

- 修复：direct 表训练保存物理目标，Request 使用物理构造函数，createPkt 在 fast 中也拒绝无 PAddr 请求；默认 key 为 unified-trigger（T0），lookup/training 使用同一 FTQ 插入 trigger。显式 baseline 仅供历史对照；T0 支持原有 relative 翻译分支。
- 验证：X86 fast 构建、六项单元测试和 3/3 个 500K 短指令运行通过。配置 jobs=16、workload timeout=1200、最多两个 runner；目标 core1 的统计与 DB 训练地址审计通过，9 个 SQLite 完整性通过，无本实验残留进程。
- [实验记录与全部复制命令](03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825/EXPERIMENT.md)、[逐 workload CSV](03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825/analysis/request-smoke-validation.csv)、[原始计数图 PNG](03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825/analysis/request-smoke-counters.png)、[PDF](03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825/analysis/request-smoke-counters.pdf)。

| 配置 | Workload | PDIP filled | Timely useful | Late | Unused |
| --- | --- | ---: | ---: | ---: | ---: |
| t0 | benchbase-noop | 616 | 306 | 68 | 306 |
| t0 | benchbase-sibench | 3204 | 1850 | 411 | 1342 |
| relative-t0 | benchbase-noop | 195 | 116 | 36 | 76 |

- 这些是 500K 修复验证的原始事件数，不作为性能结果或 GeoMean；late/unused 可重叠，generic useful 与 admission timely 不等价，FDIP overlap 仍需区分。旧七-key active speedup 结论已撤回，完整正式矩阵未重跑。
<!-- pdip-request-fix:pdip-physical-request-t0-fix-v1-20261005-124825:end -->

<!-- active-seven-key:insight1-trigger-active-seven-key-v1-20261004-161550:start -->
## 已拒绝：Active 七种 Trigger 收益验证（insight1-trigger-active-seven-key-v1-20261004-161550）

- 原先记录 88/88 完成，但完成标记和表统计闭合没有验证实际请求目标地址。地址审计确认：direct 训练错误保存虚拟 PC，且创建虚拟 Request 后没有翻译或设置 PAddr，Packet 地址保留默认 0；本矩阵全部 88 个运行受影响。
- 撤回此前 IPC aggregate、GeoMean、speedup 和 key 收益解释。旧图及 CSV 不可用于 PDIP 性能比较，useful/late=0 不可解释为预测准确率或及时率。
- [拒绝记录](03_diagnostics/insight1-trigger-active-seven-key-v1-20261004-161550/EXPERIMENT.md)及 INVALID.json 标记该矩阵不参与有效汇总。
- [修复短验证](03_diagnostics/pdip-physical-request-t0-fix-v1-20261005-124825/EXPERIMENT.md)：修复物理目标存储与请求构造，默认采用 T0 查询/训练一致的 trigger。完整正式矩阵需使用新 ID 重跑；目前尚未启动。正式替代矩阵记录后清理 rejected artifacts。
<!-- active-seven-key:insight1-trigger-active-seven-key-v1-20261004-161550:end -->

## 进行中：Insight 1 B1 被动观察与 B2 active 25% coverage

- 归档时间：2026-09-23（Asia/Shanghai）。两项均未完成，以下是盘点时的快照；进度会继续变化。
- B1：`run_insight1_matrix.py --batch B1 --jobs 11`，runner PID `540800`，子 runner PID `540802`；16 个 workload，FDIP + monitor-only PDIP，PDIP training/issue 关闭。输出位于 [`insight1-matrix-v1/B1/P-FREQ-TRIGGER/`](06_running/insight1-matrix-v1/B1/P-FREQ-TRIGGER/)。盘点时已有 12 个 `gem5.log`，6/12 有 `end of SimPoint interval`，12/12 `stats.txt` 非空；剩余 4 个 workload 尚未生成日志。各有效 SimPoint 的被动 SQLite 文件为 `pdip-debug.sqlite.core1`。
- B2：用户选择跳过 B1 门禁后，直接执行 `run_prefetchers.py --checkpoint-kind simpoint --config pdip --pdip-profile baseline --pdip-debug-db --jobs 11 --timeout 12000`，16 个 workload。runner PID `782216`；盘点时已启动 11 个 workload，均有 `gem5.log`、非空 `stats.txt` 和 active debug SQLite 文件，0/11 有 `end of SimPoint interval`。输出位于 [`insight1-matrix-v1/B2/A-25P-COVERAGE/`](06_running/insight1-matrix-v1/B2/A-25P-COVERAGE/)。余下 5 个 workload 由 runner 在活动任务释放 job slot 后继续调度。
- B2 active 命令完整 workload 列表为：`cassandra-new1`、`verilator`、`kafka.final`、`finagle-http`、`benchbase-tpcc2.no_security_features`、`xalan-final`、`tomcat.dacapo-new`、`dotty`、`speedometer2.0`、`benchbase-ycsb`、`benchbase-twitter`、`benchbase-voter`、`benchbase-smallbank`、`benchbase-tatp`、`benchbase-sibench`、`benchbase-noop`。配置继承 runner 的 512 x 8 PDIP、25% training、8192-entry BTB、10M warmup + 100M measurement；FDIP 基础流保留。
- 重要限制：B2 是在 B1 完成前独立启动的，因而不是按矩阵计划完成的 matched passive/active 分析。B2 可用于检查 active run 的 FEC、采样和训练事件；但在 B1 完成并生成 passive 结果前，不能声称已完成 passive/active 对照或 B1 到 B2 的逐频次 coverage 比较。直接 `run_prefetchers.py` 也不会自动运行 Insight 1 active analyzer。
- 完成判据：每个 workload 的 `gem5.log` 出现 `end of SimPoint interval` 且 `stats.txt` 非空；两组均完成后分别汇总。B1 被动分析入口：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_events.py --root results/prefetch_reproduction/06_running/insight1-matrix-v1/B1/P-FREQ-TRIGGER`。B2 active 分析入口：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_coverage.py --root results/prefetch_reproduction/06_running/insight1-matrix-v1/B2/A-25P-COVERAGE`。
- 运行中检查命令：

```bash
for batch in B1/P-FREQ-TRIGGER B2/A-25P-COVERAGE; do
  root="results/prefetch_reproduction/06_running/insight1-matrix-v1/$batch"
  printf '%s logs=' "$batch"
  find "$root" -name gem5.log | wc -l
  printf '%s completed=' "$batch"
  rg -l 'end of SimPoint interval' "$root" -g gem5.log | wc -l
  printf '%s nonempty_stats=' "$batch"
  find "$root" -name stats.txt -size +0c | wc -l
done
```

本快照不记录性能、FEC 频次或 training coverage 结果；当前 `stats.txt` 在仿真仍运行时可能是中间状态。

## 进行中：PDIP current usefulness feedback 100% training

实验名：`pdip-nru-usefulness-gated-100-v1`，目录：`06_running/pdip-nru-usefulness-gated-100-v1/`。配置为当前 `source-relative-targets`、NRU replacement、当前 usefulness feedback 和 100% training；对照为已完成的 25% training 版本。使用 11 个 quick SimPoint、10M warmup + 100M measurement、最多 16 并发。完成标准是每个 workload 的 `gem5.log` 含 `end of SimPoint interval`，且 `stats.txt` 非空。

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets-nru-usefulness-gated-100 \
  --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-nru-usefulness-gated-100-v1
```

更新时间：2026-09-23

本文仅整理 `results/prefetch_reproduction/` 中目前保留的结果。结论按证据状态分类：**已完成**表示全部 11 个 workload/SimPoint 的 `gem5.log` 均含 `end of SimPoint interval`；**进行中**不使用运行中生成的 `stats.txt` 下结论；**历史诊断**仅可用于定位问题，不能升级为最终性能或 FEC-line 结论。

## 已完成：NRU + usefulness-gated multi-target emission

- 配置：`source-relative-targets`，512 sets x 8 ways，60-bit payload，2-bit confidence，25% training，`--pdip-row-replacement nru`。timely/useful confidence `+1`、unused `-1`，late 只统计；发射时 confidence 排序后的前两个 target 默认发出，第三/第四个仅在 confidence 饱和为 3 时发出。
- 输出：[`pdip-nru-usefulness-gated-v1/`](06_running/pdip-nru-usefulness-gated-v1/)。11/11 workload 完成，11/11 `gem5.log` 含 `end of SimPoint interval`，未发现 fatal/panic/assert/timeout。
- 相对 matched bare PDIP：IPC GeoMean `1.011273x`，FEC `decodeStallEvents` GeoMean `1.164531x`；translation requests `353,775,765`，success `348,463,995`，failures `5,311,769`，payload victim evictions `35,217`。
- final live row breakdown 总计：1-target `185`、2-target `4,123`、3-target `2,592`、4-target `5,830`；target confidence histogram 见 [`target-confidence-breakdown.csv`](06_running/pdip-nru-usefulness-gated-v1/target-confidence-breakdown.csv) 和汇总 [`target-confidence-breakdown-summary.csv`](06_running/pdip-nru-usefulness-gated-v1/target-confidence-breakdown-summary.csv)。confidence=3 共 `10,442/15,723` 个 live target（66.4%）；这是最终 live-table 分布，不是全历史 target 事件分布。
- 逐 workload 性能和机制数据：[`nru-usefulness-gated-per-workload.csv`](06_running/pdip-nru-usefulness-gated-v1/nru-usefulness-gated-per-workload.csv)、[`nru-usefulness-gated-summary.csv`](06_running/pdip-nru-usefulness-gated-v1/nru-usefulness-gated-summary.csv)、[`nru-usefulness-gated.png`](06_running/pdip-nru-usefulness-gated-v1/nru-usefulness-gated.png)。

## 已完成：Query-XOR max-confidence-coverage row replacement

- 目的：在 row replacement 中优先保留最高 confidence，同时保留同等最高 confidence 的多-target coverage。victim 比较元组为 `(max confidence, count at max confidence, confidence sum, NRU)`，按升序选择。
- 配置：512 sets x 8 ways、10-bit tag、60-bit payload、2-bit target confidence、25% training，`--pdip-row-replacement max-confidence-coverage`。
- 输出：[`pdip-query-xor-max-confidence-coverage-v1/`](06_running/pdip-query-xor-max-confidence-coverage-v1/)，11/11 个 `gem5.log` 均含 `end of SimPoint interval`，未发现 fatal/panic/assert/timeout。
- 结果：IPC GeoMean `1.007037x`（`+0.70%`），FEC `decodeStallEvents` GeoMean `1.161019x`；tpcc2 IPC `1.037923x`，FEC ratio `0.930979`。相比 normalized-all-confidence 的 tpcc2 `1.004305x` 和 sum-confidence 的 `1.003497x`，该策略明显恢复了 tpcc2 性能，同时没有把单 target 与多 target 简单等权。
- 机制汇总：target translation requests `331,515,410`，success `326,993,089`（`98.635%`），failures `4,522,320`，payload victim evictions `35,532`。
- 逐 workload 数据和图表见 [`query-xor-max-confidence-coverage-per-workload.csv`](06_running/pdip-query-xor-max-confidence-coverage-v1/query-xor-max-confidence-coverage-per-workload.csv)、[`query-xor-max-confidence-coverage.png`](06_running/pdip-query-xor-max-confidence-coverage-v1/query-xor-max-confidence-coverage.png) 和 [PDF](06_running/pdip-query-xor-max-confidence-coverage-v1/query-xor-max-confidence-coverage.pdf)。

## 已完成：Query-XOR sum-confidence row replacement

- 目的：评估 Query-relative XOR PDIP 在 set-full 时，将该 row 的所有有效 Base Target
  confidence 直接求和的替换策略。直接使用 `sum(confidence)` 保留多-target coverage，
  避免把一个高置信度 target 与四个高置信度 target 判为同等质量；分数相同再以
  `NRU=1` 为 tie-break。
- 配置：512 sets x 8 ways、10-bit tag、60-bit payload、2-bit target confidence、25%
  training、`--pdip-row-replacement sum-confidence`。主表逻辑容量仍为 39 KiB。
- 范围与基线：先执行 `benchbase-noop/simpoint-0` 的 100K warmup + 500K measurement
  smoke；若完成标志和 config 参数正确，再运行与
  `01_baseline/eval-pdip-baseline/quick-points.csv` 对齐的 11-workload SimPoint，比较
  matched bare PDIP 的 IPC、FEC decode stall、issued/useful/unused 与 translation 计数。
- 输出：smoke 位于
  `05_smoke_setup/pdip-query-xor-sum-confidence-smoke-v1/`；完整实验位于
  `06_running/pdip-query-xor-sum-confidence-v1/`。全部 11 个 `gem5.log`
  含 `end of SimPoint interval` 时才计算 GeoMean。

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip \
  --pdip-profile source-relative-targets-sum-confidence \
  --workload benchbase-noop --jobs 1 --timeout 3600 \
  --warmup-insts 100000 --measurement-insts 500000 \
  --out results/prefetch_reproduction/05_smoke_setup/pdip-query-xor-sum-confidence-smoke-v1

PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip \
  --pdip-profile source-relative-targets-sum-confidence \
  --jobs 16 --timeout 12000 --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-query-xor-sum-confidence-v1
```

- 状态：11/11 个 `gem5.log` 均含 `end of SimPoint interval`，未发现 fatal/panic/assert/timeout。
  相对 matched bare PDIP，IPC GeoMean 为 `1.003965x`（`+0.40%`），FEC
  `decodeStallEvents` GeoMean 为 `1.172693x`。tpcc2 IPC 为 `1.003497x`，FEC ratio
  为 `1.039407`；相对归一化策略的 tpcc2 `1.004305x` 略低，仍低于此前
  max-confidence Query-XOR 的 `1.041334x`。
- 机制汇总：target translation requests `331,685,009`，success `327,146,126`
  （`98.631%`），failures `4,538,883`，TQ full 为 0；payload victim evictions
  `35,775`。
- 逐 workload CSV 和图表见 [`query-xor-sum-confidence-per-workload.csv`](06_running/pdip-query-xor-sum-confidence-v1/query-xor-sum-confidence-per-workload.csv)、
  [`query-xor-sum-confidence.png`](06_running/pdip-query-xor-sum-confidence-v1/query-xor-sum-confidence.png)
  和 [PDF](06_running/pdip-query-xor-sum-confidence-v1/query-xor-sum-confidence.pdf)。

## 已完成：当前五预取器 functional-checkpoint 重测

- 目的：以当前源码重新比较 `FDIP`、论文默认 `PDIP`、`UDP`、`EIP` 和 `D-JOLT` 的 IPC；不复用旧 functional 结果。
- 范围：`wkdir` 当前可用的 13 个 functional checkpoint：cassandra、verilator、kafka、finagle、tpcc2、tomcat、ycsb、twitter、voter、smallbank、tatp、sibench、noop。`xalan-final`、`dotty`、`speedometer2.0` 在该 checkpoint 根中不可用，故本次不是 16-workload 完整集合。
- 配置：`build/X86/gem5.fast`；10M warmup + 100M measurement；8192-entry primary BTB；L2 LRU；PDIP 为 512 sets x 8 ways、25% training。每个 workload/config 使用同一 functional checkpoint，共 65 个任务；每组最多 13 并发。
- 状态：65/65 个任务完成，每项 `gem5.log` 均含 `end of SimPoint interval`，`stats.txt` 均非空；后台编排正常退出。初始 FDIP 组在 12,000 秒上限下完成 12/13，`cassandra-new1/fdip` 正常进入 measurement 后超时、未见 fatal/error，单独以 30,000 秒上限补跑成功。其余配置按 `FDIP -> PDIP -> UDP -> EIP -> D-JOLT` 串行执行，每组最多 13 并发。完整结果已归档至 [`five-prefetchers-functional-current-v2/`](01_baseline/five-prefetchers-functional-current-v2/)。
- 结果：相对同 workload 的 FDIP IPC，13 workload 等权 GeoMean 为 PDIP `0.971426x`（-2.86%）、UDP `0.959211x`（-4.08%）、EIP `0.974374x`（-2.56%）、D-JOLT `1.022515x`（+2.25%）；FDIP 为 `1.000000x`。这是当前配置和当前 gem5 源码下的 functional-checkpoint 观测，不使用 SimPoint weight。各 workload 原始 IPC、归一化 speedup 见 CSV；图包含全部 13 workload 和 GeoMean。
- 配置补充：所有任务为 10M warmup + 100M measurement、8192-entry primary BTB、L2 LRU；PDIP 使用 512 sets x 8 ways、25% training。FDIP 的 cassandra 单任务 timeout 为 30,000 秒，其他初始 FDIP 任务为 12,000 秒；PDIP/UDP/EIP/D-JOLT 任务为 30,000 秒。
- 结果文件：[`functional-prefetcher-comparison.csv`](01_baseline/five-prefetchers-functional-current-v2/analysis/functional-prefetcher-comparison.csv)、[PNG](01_baseline/five-prefetchers-functional-current-v2/analysis/functional-prefetcher-comparison.png)、[PDF](01_baseline/five-prefetchers-functional-current-v2/analysis/functional-prefetcher-comparison.pdf)。
- 单 workload 图：[`cassandra-new1`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/cassandra-new1.png)、[`verilator`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/verilator.png)、[`kafka.final`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/kafka.final.png)、[`finagle-http`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/finagle-http.png)、[`benchbase-tpcc2`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-tpcc2.no_security_features.png)、[`tomcat`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/tomcat.dacapo-new.png)、[`ycsb`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-ycsb.png)、[`twitter`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-twitter.png)、[`voter`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-voter.png)、[`smallbank`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-smallbank.png)、[`tatp`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-tatp.png)、[`sibench`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-sibench.png)、[`noop`](01_baseline/five-prefetchers-functional-current-v2/analysis/per-workload/benchbase-noop.png)。各图另有同名 PDF。

```bash
python3 util/prefetch_reproduction/run_functional_prefetcher_groups.py \
  --out results/prefetch_reproduction/06_running/five-prefetchers-functional-current-v2 \
  --jobs 13 --timeout 12000 --warmup-insts 10000000 \
  --measurement-insts 100000000 --btb-entries 8192

find results/prefetch_reproduction/01_baseline/five-prefetchers-functional-current-v2 \
  -path '*/simpoint-0/gem5.log' -exec rg -l 'end of SimPoint interval' {} + | wc -l

python3 util/prefetch_reproduction/plots/01_baseline/analyze_functional_prefetcher_comparison.py \
  --root results/prefetch_reproduction/01_baseline/five-prefetchers-functional-current-v2 \
  --out results/prefetch_reproduction/01_baseline/five-prefetchers-functional-current-v2/analysis \
  --expected-workloads 13
```

## 待执行：裸 PDIP 动态 refill-latency timely trigger

- 目的：比较论文的 `resteer/lastTaken` trigger 与动态 trigger。后者对每个已确认 FEC 使用实际 `refillTick - missTick`，从同线程 FTQ history 中选择满足 `insertTick <= missTick - (refillTick - missTick)` 的最新 lookup key。
- 状态：此前启动的 `pdip-trigger-paper-v1/` 是冗余 quick-point 重跑，已按用户要求停止并保留在 `06_running/`，不用于结果；timely trigger 尚未启动。功能 checkpoint 的正式基线将使用论文 PDIP-AE 的完整 16-workload checkpoint 集合。

```bash
scons build/X86/gem5.fast -j16

# Functional-checkpoint launch is intentionally not recorded until the
# PDIP-AE `system.*` checkpoint layout is adapted for the current runner.
```

## 已完成：PDIP EIP式 VA source-relative target 编码

- 状态：旧 `pdip-source-relative-targets-v2/` 是 PA-source 的历史实验，不能用于本架构的性能结论。新 [`pdip-va-source-relative-targets-smoke-v1/`](05_smoke_setup/pdip-va-source-relative-targets-smoke-v1/) 已完成 `benchbase-noop/simpoint-0` 的 100K warmup + 500K measurement：`gem5.log` 含完成标志，active core1 最终 measurement 的 TLB 请求/成功/失败/满队列为 `45,657 / 45,322 / 335 / 0`，成功后 PDIP `pfIssued=1,366`。正式 `v3` 的 11/11 个 `gem5.log` 均含 `end of SimPoint interval`，未发现 fatal/panic/assert/timeout。
- 最终 IPC：相对相同 workload/SimPoint 的 bare PDIP，11-workload GeoMean 为 `1.005988x`（`+0.60%`）。7 个 workload 提升、4 个下降：voter `+4.01%`、tatp `+3.05%`、verilator `+1.46%`、tomcat `+1.17%`、sibench `+1.09%`、ycsb `+0.26%`、tpcc2 `+0.21%`；kafka `-0.23%`、smallbank `-0.60%`、twitter `-1.79%`、noop `-1.87%`。
- 最终 FEC/TLB：active core1 `decodeStallEvents` GeoMean 为 `1.170355x`（`+17.04%`），所以 IPC 的小幅正值没有伴随前端 FEC stall 改善。11 项合计产生 `328,138,603` 个 VA translation request，`323,444,974` 成功、`4,693,629` 失败，成功率 `98.570%`，TQ 满为零；最终 PDIP 共发出 `17,530,843` 个物理预取。失败翻译被正确抑制，但现有数据不能证明其翻译流量和额外发包已获得足够的前端收益。
- 最终产物：[`va-source-relative-targets-per-workload.csv`](06_running/pdip-va-source-relative-targets-v3/va-source-relative-targets-per-workload.csv)、[`va-source-relative-targets-summary.csv`](06_running/pdip-va-source-relative-targets-v3/va-source-relative-targets-summary.csv)、[`va-source-relative-targets.png`](06_running/pdip-va-source-relative-targets-v3/va-source-relative-targets.png) 及 [PDF](06_running/pdip-va-source-relative-targets-v3/va-source-relative-targets.pdf)。图上 GeoMean 是完整 11 workload。
- 设计：保留裸 PDIP 的 512 sets x 8 ways 主表、四位连续-line mask 与 virtual trigger lookup。训练对使用 `(state.trigger VA, miss.pc VA)`；Entry source 是 trigger VA line，payload 保存 target VA line 的 source-relative low-bit code。解码后 target VA 进入有界 `tqSize` 异步 instruction-TLB 队列，TLB 成功才以返回的 PA 作 ICache/MSHR snoop 并创建 `HardPFReq`。翻译失败、队列满、或 FTQ squash 都不发 PA 请求。
- 一致性：相关性与 confidence 回写保存 `(trigger VA, base-target VA)`，而发出/填充/late/unused 元数据按最终 PA line 检索，所以不会把 VA 与 PA XOR，也不再因为 `triggerPaddr` 未观察到而跳过训练。`targetTranslationRequests/Success/Failures/QueueFull` 是 smoke 的必要证据。
- smoke 命令（从 `/data1/GB/gem5`）：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets --workload benchbase-noop \
  --jobs 1 --timeout 3600 --warmup-insts 100000 --measurement-insts 500000 \
  --out results/prefetch_reproduction/05_smoke_setup/pdip-va-source-relative-targets-smoke-v1
```

- 正式实验命令（仅在 smoke 成功后执行）：

```bash
scons build/X86/gem5.fast -j16

PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets --jobs 16 --timeout 12000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-va-source-relative-targets-v3

# 全部 11 workload 完成后生成最终结果
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_source_relative_targets.py \
  --baseline-root results/prefetch_reproduction/01_baseline/eval-pdip-baseline \
  --candidate-root results/prefetch_reproduction/06_running/pdip-va-source-relative-targets-v3 \
  --output-prefix results/prefetch_reproduction/06_running/pdip-va-source-relative-targets-v3/va-source-relative-targets \
  --expected-workloads 11
```

## 已完成：PDIP V1 Target Dictionary XOR索引与8-way典型负载消融

- 状态：原4-way、XOR-4way、8-way三组均使用相同quick-point（smallbank sid=1、tpcc2 sid=2）、10M warmup + 100M measurement、FEC monitor和SQLite记录；新两组4/4个 `gem5.log` 均含 `end of SimPoint interval`。这是两个典型workload的机制实验，不代表11-workload总体性能。
- smallbank：原4-way set-full率76.25%；XOR为71.02%（相对下降6.86%），8-way为58.76%（相对下降22.94%）。IPC归一化分别为1.0000、1.0070、1.0064。
- tpcc2：原4-way set-full率74.67%；XOR为73.05%（相对下降2.17%），8-way为71.68%（相对下降4.00%）。IPC归一化分别为1.0000、0.9775、0.9799。
- 两workload IPC GeoMean：XOR-4way为0.9921，8-way为0.9930。观察上两种方案都降低set-full率，但没有转化为这两个workload的整体IPC收益；8-way对smallbank的局部冲突缓解最明显。不能据此断言11-workload性能，正式结论仍需完整套件。
- 产物：[`dictionary-indexing-comparison.csv`](06_running/pdip-target-dictionary-indexing-comparison/dictionary-indexing-comparison.csv)、[`dictionary-indexing-comparison.md`](06_running/pdip-target-dictionary-indexing-comparison/dictionary-indexing-comparison.md)、[`dictionary-indexing-comparison.png`](06_running/pdip-target-dictionary-indexing-comparison/dictionary-indexing-comparison.png)及PDF。

## 已完成：PDIP V1 Target Dictionary SQLite 生命周期诊断

- 状态：2/2 个典型 workload 完成；两个 `gem5.log` 均含 `end of SimPoint interval`，SQLite `PRAGMA integrity_check` 为 `ok`。这是 replacement/引用生命周期诊断，不是性能实验。
- 目的：定位 V1 新 Target 训练不进去和频繁 `set-full` 的原因。DB 记录 dictionary allocate/hit/set-full、每次事件的 4-way 状态、Trigger replacement，以及 Target retain/release/shared/rebase 生命周期。
- 结果：measurement 段 smallbank 为 30,886 次 lookup、711 allocate、6,623 hit、23,552 set-full，set-full rate 76.25%；tpcc2 为 13,885、1,811、1,706、10,368，rate 74.67%。两个 workload 的 top set 中，set-full 时四个 way 全部 `refCount > 0` 的比例均为 1.000；因此当前失败不是 NRU 选择错误，而是没有可替换的未引用 entry。该观察解释了训练无法插入，但不单独证明 IPC 影响。
- 逐 workload 汇总：[`pdip-debug-summary.csv`](06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis/pdip-debug-summary.csv)、[`pdip-debug-top-sets.csv`](06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis/pdip-debug-top-sets.csv)、[`pdip-debug-top-targets.csv`](06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis/pdip-debug-top-targets.csv)、[`pdip-debug-target-lifecycles.csv`](06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis/pdip-debug-target-lifecycles.csv)、[`pdip-debug-report.md`](06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis/pdip-debug-report.md)、[`pdip-debug-set-full.png`](06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis/pdip-debug-set-full.png)。该诊断不计算 GeoMean，因为指标是生命周期计数/比例而非归一化性能指标。

分析命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_debug_sqlite.py \
  --root results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-debug-sqlite-full \
  --out results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-debug-sqlite-full/analysis
```

## 已完成：FDIP FEC Trigger/Target 与四位 mask 分布

- 状态：11/11 完成；所有 `gem5.log` 均包含 `end of SimPoint interval`，没有发现 fatal/panic/assert/timeout/error。结果保留于 [`fdip-fec-target-mask-quick-v1/`](06_running/fdip-fec-target-mask-quick-v1/)。
- 目的：在 FDIP passive PDIP/FEC monitor 上统计每个 Trigger 对应的四位-mask压缩 Target 数量、每个 base Target 的动态频次、bit0..bit3 successor 动态事件数，以及 `0000` 到 `1111` 的 mask pattern 分布。
- 配置：基线 quick-point CSV 中的 11 个 workload/SimPoint，10M warmup + 100M measurement，8192-entry primary BTB，`fdip --fec-monitor`，16 并发，单任务 timeout 12000 秒；运行二进制为包含新计数器的 `build/X86/gem5.fast`。
- 数据源：FDIP monitor `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.{fecTargetsPerTrigger,fecTargetFrequency,fecMaskBitEvents,fecMaskPatterns}`。计数来自 measurement 区间内完整 PDIP-eligible FEC observation stream，不受 PDIP 25% training sampling 或主表容量影响。
- Overall 观测：32,601 个 Trigger、61,243 个压缩 Target，平均 1.8786 个 Target/Trigger；base Target 动态事件 2,891,074 次，mask successor 动态事件 646,938 次。分析器只读取每个 `stats.txt` 的最终 measurement statistics block，避免 sparse histogram 中 warmup-only bucket 遗留到最终结果。
- mask bit 动态事件：bit0（+1 line）303,506，bit1（+2 lines）168,124，bit2（+3 lines）108,914，bit3（+4 lines）66,394。四个位合计 646,938，与 `fecMaskBitEvents::total` 一致。
- mask pattern：`Mask0000` 48,563、`Mask0001` 6,253、`Mask0010` 1,676、`Mask0011` 1,042，其余 pattern 详见 CSV；16 种 pattern 合计 61,243，与压缩 Target 总数一致。
- 结果文件：[`fec-target-mask-summary.csv`](06_running/fdip-fec-target-mask-quick-v1/fec-target-mask-summary.csv)、[`fec-target-mask-distributions.csv`](06_running/fdip-fec-target-mask-quick-v1/fec-target-mask-distributions.csv)、[`fec-target-count-by-workload.csv`](06_running/fdip-fec-target-mask-quick-v1/fec-target-count-by-workload.csv)、[`fec-target-count-by-workload.png`](06_running/fdip-fec-target-mask-quick-v1/fec-target-count-by-workload.png)、[`fec-target-distributions.png`](06_running/fdip-fec-target-mask-quick-v1/fec-target-distributions.png)、[`fec-mask-breakdown.png`](06_running/fdip-fec-target-mask-quick-v1/fec-mask-breakdown.png)，以及对应 PDF。
- 限制：这些是每个 workload measurement 区间的 FDIP monitor 统计；`fecTargetsPerTrigger` 和 `fecTargetFrequency` 是分布统计，不输出原始地址键到 `stats.txt`。若需要逐个 Trigger/Target PC 的地址表，需要额外的 bounded trace/file instrumentation。

启动、完成检查与分析命令：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --fec-monitor --jobs 16 --timeout 12000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/fdip-fec-target-mask-quick-v1

find results/prefetch_reproduction/06_running/fdip-fec-target-mask-quick-v1 \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fdip_fec_target_masks.py \
  results/prefetch_reproduction/06_running/fdip-fec-target-mask-quick-v1 \
  --expected-workloads 11
```

## 已完成：FDIP 原始特征与论文 PDIP-4096 对照

- 状态：A、B 两组均 11/11 完成，每个 `gem5.log` 均含 `end of SimPoint interval`，且无 fatal/panic/timeout。A 归档于 [`fdip-passive-admission-characterization-v1/`](01_baseline/fdip-passive-admission-characterization-v1/)，B 复用并保留于 [`pdip-btb-target-fetch-quick/`](04_btb_fec_btb/pdip-btb-target-fetch-quick/)。A 首次以 8 并发误启动后按用户要求停止（0/11 完成、无残留进程），随后以 16 并发完整重跑；runner 和本地 experiment skill 的默认并发已改为 16。
- 目的：只保留两组。（A）`FDIP + passive PDIP/FEC monitor` 用于 target-trigger fanout、physical FEC-line count-gap、correlation count-gap 三张原始特征图；（B）论文 `PDIP-4096`（512 sets x 8 ways、25% training、无 confirmation/Bloom）用于 admission lifetime 与 prefetch outcome，同时作为论文架构基准。
- 被动性边界：FDIP monitor 在通过 PDIP high-cost/backend-stall/valid-trigger/address-range 条件后，只更新 observation shadow；不调用 `train()`，不分配 PDIP table，不执行 Bloom confirmation，不发 PDIP prefetch。physical FEC-line 仍按 correct-path retired L1I miss 且产生 decode stall 的原始 FEC 定义统计。
- smoke：`05_smoke_setup/fdip-passive-correlation-smoke-v1/`，100K warmup + 500K measurement，`gem5.log` 含完成标志；active-core measurement 最终 dump 得到 1281 unique targets、1571 unique correlations、590 个 correlation adjacent pairs，同时 `tableInsertions=0`、`trainingEvents=0`。三组 characterization CSV/PNG/PDF 已生成于其 `analysis/`，证明观察路径非零且保持被动。
- 共同配置：与现有诊断相同的 11 个 quick SimPoint、10M warmup + 100M measurement、8192-entry primary BTB。A 为 FDIP 加 passive monitor；B 为论文 PDIP-4096（512 sets x 8 ways、25% training、Bloom/confirmation off）。
- A 组原始特征：共有 39,103 个 physical target 和 77,748 个 `(trigger,target)` correlation；14,867 个 target（38.02%，逐 workload geomean 33.69%）对应多个 trigger。最终出现 2/3/4 次的 physical FEC-line adjacent pair 中，64+ epoch 比例为 77.93%/78.40%/78.63%；对应 correlation 为 86.18%/84.64%/83.80%。这些是 FDIP 行为下的原始观测，不受 PDIP 主表或 Bloom 准入反馈影响。
- B 组生命周期：12,808 次 new-trigger allocation 中，12,470 次到达首次 lookup，87 次（0.68%）在首次 lookup 前淘汰，251 次在 dump 时仍等待。首次 lookup、early eviction、victim reuse、victim reinsert 的 16+ epoch Overall 分别为 21.98%、100.00%、81.26%、97.22%。注意 100% early-eviction 表示 87 个早淘汰事件全部间隔 16+ epoch，不表示全部新 entry 都被淘汰。
- B 组 outcome：timely useful 17,129,834、late 828,185、unused 11,842,674；在互斥的 useful/unused fill 中，useful 为 59.12%、unused 为 40.88%，late/(useful+unused) 为 2.86%。late 仍可与后续 useful/unused 重叠。
- A 组产物：[`target-trigger-fanout-by-workload.png`](01_baseline/fdip-passive-admission-characterization-v1/analysis/target-trigger-fanout-by-workload.png)、[`fec-line-count-gap-by-workload.png`](01_baseline/fdip-passive-admission-characterization-v1/analysis/fec-line-count-gap-by-workload.png)、[`correlation-count-gap-by-workload.png`](01_baseline/fdip-passive-admission-characterization-v1/analysis/correlation-count-gap-by-workload.png)，以及对应 aggregate PNG/PDF/CSV。
- B 组产物：[`admission-lifetime-by-workload.png`](04_btb_fec_btb/pdip-btb-target-fetch-quick/analysis/admission-lifetime-by-workload.png)、[`prefetch-outcome-by-workload.png`](04_btb_fec_btb/pdip-btb-target-fetch-quick/analysis/prefetch-outcome-by-workload.png)，以及对应 aggregate PNG/PDF/CSV。若某类事件分母为零则显示 N/A，不解释为 0%。

计划正式命令：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --pdip-profile baseline --fec-monitor --jobs 16 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/fdip-passive-admission-characterization-v1

# B组已用下列等价命令完成，原运行目录现已归档：
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile baseline --fec-monitor --jobs 8 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-btb-target-fetch-quick

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_admission_shadow.py \
  --root results/prefetch_reproduction/01_baseline/fdip-passive-admission-characterization-v1 \
  --config-name fdip --plot-group characterization --expected-workloads 11

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_admission_shadow.py \
  --root results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-target-fetch-quick \
  --config-name pdip --plot-group admission --expected-workloads 11
```

## 已完成：PDIP admission shadow 验证

- 状态：11/11 个 quick SimPoint 完成，每个 `gem5.log` 均含 `end of SimPoint interval`，且无 fatal/timeout；完成结果已归档到 [`pdip-admission-shadow-2048-v1/`](03_diagnostics/pdip-admission-shadow-2048-v1/)。这是 observation-only 诊断，不改变 tiered-Bloom PDIP 的训练、预测、确认或替换决策。
- 目的：在不改变当前 tiered-Bloom PDIP 行为的前提下，验证（1）同一 physical target 是否对应多个 trigger；（2）最终只出现 2/3/4 次的 physical line 和 `(trigger,target)` 的相邻间隔；（3）confirmation 后新分配的 entry 是否在首次 lookup 前被替换；（4）victim 后续 reuse/reinsert 间隔；（5）各准入来源的 useful/late/unused 结果。
- 配置：11 个 quick SimPoint，10M warmup + 100M measurement，`tiered-bloom-2048`（256 sets x 8 ways）、100% training、当前 confirmation/replacement 行为不变，8192-entry primary BTB。
- 关键统计：target fanout buckets、live duplicate target references、final event-count x adjacent-gap 二维直方图、`evictedBeforeFirstLookup`、confirmation-to-first-lookup/insertion-to-eviction/victim-reuse/victim-reinsert gap，以及 issue-to-outcome attribution。
- 完成标准：11/11 `gem5.log` 含 `end of SimPoint interval`；在此之前不使用部分结果决定准入阈值。
- smoke：`05_smoke_setup/smoke-pdip-admission-shadow/benchbase-noop/pdip/simpoint-0/`，100K warmup + 500K measurement，`gem5.log` 含完成标志。active core 最终 dump 得到 1364 unique targets、1668 unique correlations、435 次 new-trigger allocation，证明计数路径非零；该短运行只验证 plumbing，不作为架构结论。五组 smoke 图表位于其 `analysis/`。
- 后续消融：`current-tiered-bloom`、`bloom-fill-empty`、`gap-aware-admission`、`gap-aware-victim`、`gap-aware-target-score`；所有组保持相同主表容量和 workload/SimPoint。

主要观察（下列 unique 数均为各 workload measurement 区间内 unique 数之和，不跨 workload 合并地址）：

- 共有 40,721 个 physical target、74,930 个 `(trigger,target)` correlation；14,685 个 target（36.06%）对应多个 trigger，48,894 个 correlation（65.25%）落在 multi-trigger target 上。
- dump 时共有 12,890 个 unique live target，其中 1,712 个（13.28%）被多个 trigger entry 引用；2,511 是超过“每个 target 一份”的重复引用，占全部 15,401 个 live target reference 的 16.30%。这证明主表存在可观的 target 冗余，但不能直接等价为可无损节省的容量。
- 16,483 次 confirmed new-trigger allocation 中，12,203 次（74.03%）需要 replacement；643 次（3.90%）在首次 lookup 前被淘汰，15,726 次（95.41%）到达首次 lookup，dump 时仍有 114 次（0.69%）待首次 lookup。643 次早淘汰中 548 次（85.23%）发生在分配后 16+ FEC epoch，而不是立即被挤出。
- victim 被淘汰后共有 11,147 次首次 reuse，其中 5,609 次（50.32%）间隔 16+ epoch；10,186 次 reinsert 中 8,889 次（87.27%）间隔 16+ epoch。因此 victim 的再次需求经常很远，简单扩大短期保护窗口未必覆盖主要部分。
- 最终出现 2/3/4 次的 physical FEC-line adjacent pair 中，gap 为 64+ epoch 的比例分别为 72.59%/75.67%/77.11%；对应 correlation 为 75.42%/87.26%/87.19%。这直接支持“小于 5 次不代表短期密集重复”，也是仅用短期 Bloom/最近性可能漏掉它们的证据。
- outcome event 为 timely useful 15,149,160、late 728,474、unused 9,873,508。仅在互斥的 useful/unused fill residency 中，useful 为 60.54%、unused 为 39.46%；late 是需求到达时预取仍在途的独立事件，可与后来 useful/unused 重叠，不能与二者相加后当作 unique prefetch 数。
- 8,820,652 个 outcome（全部 outcome event 的 34.25%）对应的 correlation 没在 measurement 区间再次被观察；这通常来自 warmup 已建立、measurement 仍可预测的 entry。因此 outcome-by-final-count 不能直接解释为“Bloom 在 measurement 放行了 singleton”。

逐 workload 图同时给出 `Overall` 与 `GeoMean`：`Overall` 是先合并事件再计算的 event-weighted 比例；`GeoMean` 是先计算每个 workload 的比例再做几何平均。原始 unique/event count 不做 geomean。若某 workload 对某指标没有事件、分母为 0，则显示 N/A，该项 geomean 只使用分母非零的 workload，CSV 中记录有效 workload 数。

| 逐 workload 指标 | Overall | GeoMean |
|---|---:|---:|
| multi-trigger physical target | 36.06% | 31.88%（11） |
| physical line count=2 的 64+ gap | 72.59% | 80.11%（11） |
| physical line count=3 的 64+ gap | 75.67% | 83.90%（11） |
| physical line count=4 的 64+ gap | 77.11% | 82.81%（11） |
| correlation count=2 的 64+ gap | 75.42% | 79.06%（11） |
| correlation count=3 的 64+ gap | 87.26% | 90.14%（11） |
| correlation count=4 的 64+ gap | 87.19% | 86.44%（11） |
| confirmation-to-first-lookup 的 16+ gap | 22.04% | 18.67%（11） |
| early-eviction 的 16+ gap | 85.23% | 90.36%（5） |
| victim-reuse 的 16+ gap | 50.32% | 36.11%（5） |
| victim-reinsert 的 16+ gap | 87.27% | 88.20%（5） |
| useful / (useful + unused) | 60.54% | 63.64%（11） |
| unused / (useful + unused) | 39.46% | 31.41%（11） |
| late / (useful + unused) | 2.91% | 2.05%（11） |

括号内为参与 geomean 的有效 workload 数。useful 与 unused 的 `Overall` 互补；分别计算的 geomean 不要求相加为 100%。late 是可与后续 useful/unused 重叠的独立事件率。

逐 workload 核心计数：

| workload | unique target | unique correlation | replacement allocation | 首次 lookup 前淘汰 | useful | late | unused |
|---|---:|---:|---:|---:|---:|---:|---:|
| noop | 3,668 | 7,651 | 6,903 | 393 | 1,487,392 | 132,024 | 1,369,314 |
| sibench | 1,496 | 2,924 | 207 | 12 | 3,159,456 | 131,267 | 1,921,600 |
| smallbank | 3,411 | 8,688 | 2,931 | 183 | 3,231,733 | 208,687 | 2,913,451 |
| tatp | 3,683 | 8,652 | 476 | 18 | 3,288,614 | 164,994 | 2,426,333 |
| tpcc2 | 12,854 | 24,756 | 1,686 | 37 | 156,041 | 3,579 | 222,490 |
| twitter | 722 | 1,084 | 0 | 0 | 925,271 | 31,268 | 176,773 |
| voter | 3,789 | 5,569 | 0 | 0 | 1,154,994 | 6,299 | 142,793 |
| ycsb | 758 | 1,014 | 0 | 0 | 809,541 | 21,576 | 222,030 |
| kafka | 3,554 | 5,668 | 0 | 0 | 347,855 | 10,467 | 212,145 |
| tomcat | 2,720 | 4,275 | 0 | 0 | 275,750 | 8,657 | 152,731 |
| verilator | 4,066 | 4,649 | 0 | 0 | 312,513 | 9,656 | 113,848 |

产物：[`admission-summary.csv`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/admission-summary.csv)、[`target-trigger-fanout.csv`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/target-trigger-fanout.csv)、[`fec-line-count-gap.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/fec-line-count-gap.png)、[`correlation-count-gap.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/correlation-count-gap.png)、[`admission-lifetime.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/admission-lifetime.png)、[`prefetch-outcome-by-admission.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/prefetch-outcome-by-admission.png)，以及对应 CSV/PDF。逐 workload 产物为 [`target-trigger-fanout-by-workload.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/target-trigger-fanout-by-workload.png)、[`fec-line-count-gap-by-workload.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/fec-line-count-gap-by-workload.png)、[`correlation-count-gap-by-workload.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/correlation-count-gap-by-workload.png)、[`admission-lifetime-by-workload.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/admission-lifetime-by-workload.png)、[`prefetch-outcome-by-workload.png`](03_diagnostics/pdip-admission-shadow-2048-v1/analysis/prefetch-outcome-by-workload.png)，并均提供 CSV/PDF。

正式实验启动命令：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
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

## 已完成：PDIP BTB miss 重定向目标取指延迟 quick 实验

- 目的：替代“下一次 FTQInsert”代理指标；从 strict taken BTB-target-miss 被 decode/execute 确认并触发重定向开始，到同线程、更新后动态序号且 PC 等于该分支实际跳转目标的第一条指令在 `Fetch` 探针出现为止，统计端到端前端恢复周期。
- 分组：互斥统计 PDIP 发现目标 line 已在 ICache、PDIP 实际预取并 fill 的 line，以及其他 line；分组仍依据发生 BTB miss 的分支所在物理 cache line residency。
- 审计：`btbTargetFetchDetected*` 记录 decode/execute 探针检测，`Starts*` 只记录 Fetch 阶段实际应用的 branch redirect，`Samples*`/`Cycles*` 记录成功目标匹配；检测但未应用计入 `DetectedNotApplied`，已应用但在取到目标前被后续 redirect 覆盖计入 `Superseded`，结束时未完成按检测/已重定向分别计入 pending。要求 `starts + detected-not-applied + pending-detected = detected` 且 `completed + superseded + pending-redirected = starts`，并单独报告 completed/starts。
- 完成状态：11/11 个 10M warmup + 100M measurement quick SimPoint 的 `gem5.log` 均含 `end of SimPoint interval`，无 fatal/assertion；最终目录为 [`pdip-btb-target-fetch-quick/`](04_btb_fec_btb/pdip-btb-target-fetch-quick/)。两级 accounting 均为 100%，最大同时 pending 深度为 4。
- 结果：event-weighted 平均延迟为其他 BTB miss `13.8161 cycles`、PDIP ICache-hit `10.4475 cycles`、PDIP-fill `12.8293 cycles`。两个 PDIP cohort 合并为 `(8,572,039 + 37,457,316) / (820,487 + 2,919,679) = 12.3068 cycles/完成重定向`。PDIP 检测事件 4,543,976 次，其中 4,182,467 次成为 Fetch 实际应用的 redirect，3,740,166 次在后续 redirect 覆盖前成功取到精确目标指令；即 applied-redirect completion 为 89.4249%，按全部检测事件计为 82.3104%。
- 限制：平均周期只针对实际应用且最终取到目标的 redirect；被更老/更新 redirect 覆盖的 speculative 事件不会伪造目标匹配。检测但未应用和已应用后被覆盖的数量在 CSV 中单独保留，因此该均值表示完成恢复路径的条件延迟，不应直接乘 miss 数解释为可回收 IPC 周期。
- 产物：[`pdip-btb-target-fetch.csv`](04_btb_fec_btb/pdip-btb-target-fetch-quick/pdip-btb-target-fetch.csv)、[`pdip-btb-target-fetch.png`](04_btb_fec_btb/pdip-btb-target-fetch-quick/pdip-btb-target-fetch.png) 及对应 PDF。

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile baseline --fec-monitor --jobs 8 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-btb-target-fetch-quick

find results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-target-fetch-quick \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/04_btb_fec_btb/analyze_pdip_btb_target_fetch.py \
  results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-target-fetch-quick \
  --out results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-target-fetch-quick/pdip-btb-target-fetch.csv
```

## 已完成：PDIP BTB miss 前端恢复周期 quick 实验

- 目的：统计 strict taken BTB-target-miss 从 decode/execute mispredict probe 确认，到同线程下一次正确重定向路径 `FTQInsert` 的周期数；分别归因于 PDIP ICache-hit、PDIP-fill 和其他 line。
- 完成状态：11/11；每个 `gem5.log` 均含 `end of SimPoint interval`，无 fatal/assertion。首版 `06_running/pdip-btb-recovery-quick/` 因单 pending timestamp 出现覆盖而主动停止，未进入结果；修正版结果位于 [`pdip-btb-recovery-quick/`](04_btb_fec_btb/pdip-btb-recovery-quick/)。配置为同一组 11 个 quick SimPoint、PDIP baseline、8192-entry BTB、10M warmup + 100M measurement。
- 指标：三类 `btbRecoverySamples*` 与 `btbRecoveryCycles*`，平均恢复周期为 cycles/samples；每线程 pending 队列保留同一 FTQ 恢复前的所有 miss，`btbRecoveryMaxPending` 记录最大未结算深度。
- 限制：这是 miss 被确认之后到重定向 FTQ 建立的前端恢复时间，不包括分支从首次取指到 decode/execute 发现错误前的时间，也不直接等同于 IPC 损失。
- 结果：raw event-weighted 平均恢复时间为其他 BTB miss `1.5184 cycles`、PDIP ICache-hit cohort `1.6373 cycles`、PDIP-fill cohort `1.6133 cycles`；两个 PDIP cohort 合并为 `(1,694,100 + 5,661,512) / (1,034,690 + 3,509,286) = 1.6188 cycles/miss`。PDIP 两组累计 `7,355,612` recovery cycles，占全部同口径 `25,728,860` recovery cycles 的 `28.5890%`；各 workload 的 PDIP cohort 平均约 1.33–2.16 cycles。三类 recovery samples 合计 16,644,138，与 strict BTB-target-miss 总数完全一致（100% coverage）；最大 pending 深度为 4。
- 产物：[`pdip-btb-recovery.csv`](04_btb_fec_btb/pdip-btb-recovery-quick/pdip-btb-recovery.csv)、[`pdip-btb-recovery.png`](04_btb_fec_btb/pdip-btb-recovery-quick/pdip-btb-recovery.png) 及对应 PDF。

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile baseline --fec-monitor --jobs 8 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-btb-recovery-quick-v2

find results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-recovery-quick \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/04_btb_fec_btb/analyze_pdip_btb_recovery.py \
  results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-recovery-quick \
  --out results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-recovery-quick/pdip-btb-recovery.csv
```

## 已完成：PDIP BTB cohort 分组 quick 实验

- 目的：分别统计 PDIP 发现目标已在 ICache（不进入 PQ）与 PDIP 实际发出并 fill 的 cache line，后续发生 BTB miss 的 unique line 比例及事件数。
- 完成状态：11/11；每个 `gem5.log` 均含 `end of SimPoint interval`。最终结果在 [`pdip-btb-cohort-quick/`](04_btb_fec_btb/pdip-btb-cohort-quick/)；首次 `gem5.opt` 运行因 `fetch.cc:1208` assertion 失败（0/11），失败证据保留于 `06_running/pdip-btb-cohort-quick/`，未进入汇总。
- 配置：11 个 quick SimPoint，`pdip` baseline（512 x 8，25% training），8192-entry BTB，`--fec-monitor`；成功运行使用当前源码重建的 `build/X86/gem5.fast`。
- 统计：`pdipIcacheHitLines` / `pdipIcacheHitLinesWithBtbMiss` / `btbMissesOnPdipIcacheHitLines`；`pdipPrefetchFilledLines` / `pdipPrefetchFilledLinesWithBtbMiss` / `btbMissesOnPrefetchedLines`。
- 汇总：ICache-hit cohort 为 `704,995 / 7,149,027 = 9.8614%`；PDIP-fill cohort 为 `2,389,037 / 28,973,022 = 8.2457%`；两组互斥合并为 `3,094,032 / 36,122,049 = 8.5655%`。跨 workload 比例 geomean 分别为 5.9276%、4.7899%、5.0178%。对应 BTB miss event/发生过 miss 的 line 为 1.4677、1.4689。
- 总 BTB miss 占比：使用相同 PDIP mispredict probe 定义的全部 strict taken BTB-target-miss 作为分母，即 `btbMissesOnKnownLines + btbMissesOnUnknownLines = 16,644,138`。ICache-hit cohort 为 `1,034,690 / 16,644,138 = 6.2165%`，PDIP-fill cohort 为 `3,509,286 / 16,644,138 = 21.0842%`，互斥合计为 `4,543,976 / 16,644,138 = 27.3008%`。不能用 `branchPred.btb.misses::total` 作此分母，因为它统计预测 lookup miss，与执行/解码重定向的 taken BTB-target-miss 不是同一事件流。
- 结果文件：[`pdip-btb-cohorts.csv`](04_btb_fec_btb/pdip-btb-cohort-quick/pdip-btb-cohorts.csv)、[`pdip-btb-cohorts.png`](04_btb_fec_btb/pdip-btb-cohort-quick/pdip-btb-cohorts.png)、[`pdip-btb-cohorts-event-coverage.png`](04_btb_fec_btb/pdip-btb-cohort-quick/pdip-btb-cohorts-event-coverage.png) 及对应 PDF。观察仅说明这些 PDIP-selected resident-line generations 后续暴露过 BTB miss，不等价于增加 BTB/FEC-BTB 后一定获得 IPC 提升。

启动命令：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile baseline --fec-monitor --jobs 8 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-btb-cohort-quick-fast

find results/prefetch_reproduction/06_running/pdip-btb-cohort-quick-fast \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/04_btb_fec_btb/analyze_pdip_btb_cohorts.py \
  results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-cohort-quick \
  --out results/prefetch_reproduction/04_btb_fec_btb/pdip-btb-cohort-quick/pdip-btb-cohorts.csv
```

## 统一实验口径

- workload/SimPoint 集合：`01_baseline/eval-pdip-baseline/quick-points.csv` 中的 11 项：noop、sibench、smallbank、tatp、tpcc2、twitter、voter、ycsb、kafka、tomcat、verilator。
- IPC 读取 `board.processor.cores1.core.ipc`，即运行目标 workload 的 core1。
- FEC monitor 读取 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`。
- 当前 tiered Bloom 为确认路径：L0 精确 FIFO（128 个 `(trigger,target)` correlation）加 3 个 counting-Bloom bank（各 16,384 个 `uint8_t` counter、8 hash）；bank 的 aging 周期依次为 16/64/256 FEC epoch。详细定义见 [PDIP_BLOOM_HANDOFF.md](PDIP_BLOOM_HANDOFF.md)。
- 本轮 instrumentation 已在提交 `148ad01542` 中固化。它增加 Bloom shadow、replacement shadow、line-event bucket，以及 FDIP 物理 FEC-line recurrence 统计；未包含用户工作区中已有的未提交 runner 修改。

## 已完成：容量与 Tiered Bloom 性能

原始结果：[`pdip-capacity-queue-v1/`](02_final_pdip_bloom/pdip-capacity-queue-v1/)、[`tiered-bloom-2048-8way-v1/`](02_final_pdip_bloom/tiered-bloom-2048-8way-v1/)、[`tiered-bloom-4096-8way-v1/`](02_final_pdip_bloom/tiered-bloom-4096-8way-v1/)。汇总数据与图：[`pdip-capacity-all-breakdown.csv`](02_final_pdip_bloom/pdip-capacity-all-breakdown.csv)、[`pdip-capacity-all-ipc.png`](02_final_pdip_bloom/pdip-capacity-all-ipc.png)、[`pdip-capacity-fec-breakdown.png`](02_final_pdip_bloom/pdip-capacity-fec-breakdown.png)。

下表为相对 4K PDIP baseline 的 11-workload IPC geomean。

| 配置 | 主表容量 | training | 相对 IPC geomean |
|---|---:|---:|---:|
| PDIP-512 | 64 x 8 = 512 | 25% | 0.982614 |
| PDIP-1024 | 128 x 8 = 1024 | 25% | 0.993445 |
| PDIP-2048 | 256 x 8 = 2048 | 25% | 0.994145 |
| Bloom-512 | 64 x 8 = 512 | 100% + confirmation | 0.980706 |
| Bloom-1024 | 128 x 8 = 1024 | 100% + confirmation | 0.990496 |
| TieredBloom-2048 | 256 x 8 = 2048 | 100% + confirmation | 0.999431 |
| TieredBloom-4096 | 512 x 8 = 4096 | 100% + confirmation | 1.005664 |

结论：在这组基准和配置下，4096-entry tiered Bloom 的 geomean 比 4K PDIP baseline 高 0.5664%；2048-entry tiered Bloom 接近 baseline（-0.0569%）。这是一组容量/配置联合比较，不能单独归因于 Bloom。

限制：`capacity-bloom-2048` 和 `tiered-bloom-2048` 的 runner 参数相同，因此不能把二者视为 plain Bloom 与 tiered Bloom 的独立对照。1536-entry 旧实验不完整，未进入最终汇总。

复现命令（在 `/data1/GB/gem5` 执行；先写入 `06_running/`，全量完成后再迁入 `02_final_pdip_bloom/`）：

```bash
python3 util/prefetch_reproduction/run_capacity_queue.py \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out-root results/prefetch_reproduction/06_running/pdip-capacity-queue-reproduction \
  --max-active 2 --jobs 8 --timeout 12000

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-2048 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/tiered-bloom-2048-reproduction

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-4096 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/tiered-bloom-4096-reproduction

find results/prefetch_reproduction/06_running/pdip-capacity-queue-reproduction \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/summarize_all_pdip_capacity.py
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_all_pdip_capacity_breakdown.py
```

## 已完成：Tiered Bloom 对单次 correlation 的抑制

原始结果与图：[`pdip-tiered-bloom-singleton-2048-v2/`](02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2/)、[`bloom-singleton-suppression.csv`](02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2/bloom-singleton-suppression.csv)、[`bloom-singleton-suppression.png`](02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2/bloom-singleton-suppression.png)。配置为 256 x 8 PDIP、100% training、当前 tiered Bloom confirmation path，11/11 完成。

- measurement window 内仅出现一次的 `(trigger,target)` correlation：34,892。
- 该唯一出现被确认路径抑制：34,701，比例 **99.4526%**。
- 被 victim Bloom 路径放行的单次 correlation：80，比例 0.2293%。

| workload | 单次 correlation | 被抑制 | 抑制比例 |
|---|---:|---:|---:|
| noop | 1,662 | 1,650 | 99.2780% |
| sibench | 830 | 824 | 99.2771% |
| smallbank | 2,324 | 2,314 | 99.5697% |
| tatp | 2,564 | 2,557 | 99.7270% |
| tpcc2 | 15,091 | 15,073 | 99.8807% |
| twitter | 562 | 536 | 95.3737% |
| voter | 3,777 | 3,743 | 99.0998% |
| ycsb | 477 | 452 | 94.7589% |
| kafka | 3,289 | 3,275 | 99.5743% |
| tomcat | 2,694 | 2,667 | 98.9978% |
| verilator | 1,622 | 1,610 | 99.2602% |

结论：当前确认路径会拒绝绝大多数 measurement-window 中只出现一次的 **correlation key**。该 key 是 `(trigger,target)`，不是 FEC physical line；此结果说明训练入口的选择性，**不单独证明 IPC 改善或预取有用性**。

复现命令（新运行完成后迁入 `02_final_pdip_bloom/`；后两条为已归档数据的汇总/绘图）：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile tiered-bloom-2048 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-tiered-bloom-singleton-2048-reproduction

find results/prefetch_reproduction/06_running/pdip-tiered-bloom-singleton-2048-reproduction \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/analyze_pdip_bloom_singletons.py
python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_bloom_singleton_suppression.py
```

## 已完成：1024-entry replacement shadow 观察

原始结果：[`pdip-replacement-1024-v1/`](02_final_pdip_bloom/pdip-replacement-1024-v1/) 与 [`pdip-replacement-bloom-1024-v1/`](02_final_pdip_bloom/pdip-replacement-bloom-1024-v1/)，均 11/11 完成。聚合数据与逐 workload 图：[`pdip-replacement-1024-breakdown.csv`](02_final_pdip_bloom/pdip-replacement-1024-breakdown.csv)、[`pdip-replacement-1024-per-workload.csv`](02_final_pdip_bloom/pdip-replacement-1024-per-workload.csv)、[`pdip-replacement-1024-per-workload.png`](02_final_pdip_bloom/pdip-replacement-1024-per-workload.png)。

| 指标 | Bare PDIP 1024 | Bloom + PDIP 1024 |
|---|---:|---:|
| table insertion | 77,944 | 97,153 |
| table replacement | 75,502 | 94,682 |
| 1-4 event victim 占比 | 95.46% | 95.12% |
| victim 后续 reuse 率 | 80.98% | 84.28% |
| 1 epoch 内 reuse 率 | 0.41% | 1.25% |
| 4 epoch 内 reuse 率 | 1.09% | 3.14% |
| victim reinsert 率 | 87.81% | 95.38% |
| dead insertion 率 | 7.46% | 11.05% |
| inserted entry 后续被 lookup | 92.56% | 88.90% |

结论：约 95% 的被替换项生命周期 event count 为 1-4，但其后续 reuse 仍为 81%-84%，所以不能使用“低 event count 即无价值”的 replacement 规则。上述 useful/dead 仅表示 predictor lookup，尚未建立 issue-to-useful/late/unused 的预取归因，不能据此判断 net gain 或替换策略优劣。

复现命令（运行后将两个目录迁入 `02_final_pdip_bloom/`，再执行汇总/绘图）：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile capacity-1024 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-replacement-1024-reproduction

python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile capacity-bloom-1024 --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-replacement-bloom-1024-reproduction

find results/prefetch_reproduction/06_running/pdip-replacement-1024-reproduction \
  results/prefetch_reproduction/06_running/pdip-replacement-bloom-1024-reproduction \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/02_final_pdip_bloom/plot_pdip_replacement_per_workload.py
```

## 进行中：FDIP 物理 FEC-line 相邻发生间隔

运行目录：[`fdip-fec-line-gap-v1/`](fdip-fec-line-gap-v1/)；因 runner 正在写入，该目录待结束后再迁入 `06_running/`。运行命令为：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/fdip-fec-line-gap-v1

find results/prefetch_reproduction/fdip-fec-line-gap-v1 -name gem5.log -print0 \
  | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l
```

本次检查时为 **10/11 完成**。`benchbase-smallbank` 在默认 7,200 秒 timeout 处被 runner 终止：日志只有 `end of warmup, starting to simulate SimPoint`，没有完成标记；其余 10 项均已完成。补跑仅针对该 workload，使用 `--timeout 0` 禁用 timeout，不重跑已有的 10 项：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --fec-monitor --jobs 1 --timeout 0 --workload benchbase-smallbank \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/fdip-fec-line-gap-v1
```

补跑完成并达到 11/11 后，读取 core1 monitor 的 `fecLineRepeatPairs`、`fecLineRepeatEpochs`、`fecLineRepeatSameEpoch`、`fecLineRepeatAfter1Epoch`、`fecLineRepeatAfter2To3Epochs`、`fecLineRepeatAfter4To7Epochs`、`fecLineRepeatAfter8To15Epochs`、`fecLineRepeatAfter16PlusEpochs`，并按相邻两次同一物理 I-cache line 的 finalized FEC 事件 epoch 差值绘图。

完成后的汇总与绘图命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fdip_fec_line_gaps.py \
  --root results/prefetch_reproduction/fdip-fec-line-gap-v1 \
  --expected-workloads 11
```

该命令生成 `fec-line-epoch-gap.csv`、`.png`、`.pdf`；在 11/11 前会失败，不会把部分结果写成最终图。

这里刻意采用 FDIP `--fec-monitor`：统计点位于 PDIP training gate 之前，因而测的是原始 FEC line recurrence。`03_diagnostics/eval-pdip-compact-gap/` 的旧图是 PDIP exact-filter `(trigger,target)` confirmation gap，不能替代本项，也不能称为 FEC line recurrence。

## 已保留的历史诊断结果

以下目录保留用于追溯和调试，不纳入上面的最终容量、单例抑制或 replacement 结论：

| 主题 | 目录 | 可回答的问题 | 不能回答的问题 |
|---|---|---|---|
| PDIP compact/Bloom 试验链 | `03_diagnostics/eval-pdip-compact-*`、`03_diagnostics/eval-pdip-summary-*`、`05_smoke_setup/smoke-pdip-compact*` | 参数、Bloom shadow、confirmation 行为的演进 | 当前 tiered-Bloom 的独立性能结论 |
| PDIP correlation gap | `03_diagnostics/eval-pdip-compact-gap/` | `(trigger,target)` confirmation 的间隔诊断 | FEC physical-line recurrence |
| FEC event/candidate breakdown | `03_diagnostics/eval-fdip-fec/`、`03_diagnostics/fdip-quick-*`、`03_diagnostics/pdip-fec-cause-*` | FEC 事件来源与 event-count bucket 的诊断 | 新 FDIP 相邻 physical-line epoch-gap 的最终分布 |
| 动态 FEC 状态 | `03_diagnostics/dynamic-fec-state/` | FEC 状态机/候选路径调试 | Bloom 或 replacement 的性能归因 |

## 独立 BTB / FEC-BTB 探索

这些结果不与 PDIP Bloom 合并解释。入口汇总为 [`btb-configs-geomean.csv`](04_btb_fec_btb/btb-configs-geomean.csv) 和 [`btb-configs-geomean.png`](04_btb_fec_btb/btb-configs-geomean.png)，涉及 `04_btb_fec_btb/primary-btb-*`、`04_btb_fec_btb/fec-btb-*`、`04_btb_fec_btb/pdip-btb-*` 等目录。

其中 CSV 的 10-workload geomean speedup（相对 PDIP）为：primary BTB 8704 为 1.0023、primary BTB 16384 为 1.1104、victim BTB 512 为 1.0490、FEC-BTB 512 all-direct 为 1.0021。它们是独立 BTB 配置的快速对比；需要以各目录的完整性、配置一致性和基线匹配为前提复验，不能外推为 tiered Bloom 收益。

## 结果使用建议

1. 对外报告 Bloom 选择性时，使用“34,701 / 34,892 单次 `(trigger,target)` correlation 被抑制（99.4526%）”，并附带它不是 FEC-line 指标的说明。
2. 对外报告性能时，使用容量实验的 IPC geomean 表，并明确 4K PDIP baseline、11 workload、及 Bloom 与容量同时变化的限制。
3. 对 FEC line 两次出现间隔的结论，等待 `fdip-fec-line-gap-v1/` 全部完成并产出专用 CSV/PNG/PDF 后再写入；不要复用 PDIP compact-gap 图。
4. 对 replacement，只报告目前的 shadow 观察；在加入预取 outcome attribution 并完成 policy ablation 前，不主张新的 replacement policy。
## 已完成：显式 branch position + 单 target PDIP

实验名：`pdip-position-explicit-1target-v1`。11/11 个 workload 均完成，每个 `gem5.log` 含 `end of SimPoint interval`，service 返回 0，未发现 fatal/panic/timeout；结果已归档至 [`03_diagnostics/pdip-position-explicit-1target-v1/`](03_diagnostics/pdip-position-explicit-1target-v1/)。目的：测试以 `{trigger 64B block, branchPC[5:0]}` 作为 predictor key，并将每个 entry 限制为 `1 target + 4-bit line mask`，是否能消除同一 cache line 内多个 branch 共用 block trigger 所造成的 target 混合。该配置保留 512 sets x 8 ways 与 25% training，因此是 **iso-entry 联合功能消融**；新增 6-bit position 且 target 数由 2 降为 1，不是等 bit 数量比较，也不能直接解释为面积收益。

实现采用显式 position 比较而非 `position XOR tag`：set/tag 仍由 trigger block 产生，entry 另存 `branchPC[5:0]`。resteer/last-taken 训练可提供完整 branch PC；FTQ 预测只有存在 exit branch 时使用完整 `endAddress()`。缺少 branch position 的 NIP 查询不回退到 block-only 匹配，而计入 `positionUnavailableLookups`，用于测量 pure explicit-position 方案的上限和覆盖损失。

运行目录：smoke 为 [`05_smoke_setup/smoke-pdip-position-explicit-1target/`](05_smoke_setup/smoke-pdip-position-explicit-1target/)，正式范围为 quick-points 定义的 11 个 workload，每项选择一个 SimPoint，10M warmup + 100M measurement。11 个 active core1 PDIP 均已核实为 512 x 8、25% training、`use_trigger_position=true`、`targets_per_entry=1`。

smoke 使用 `benchbase-noop/simpoint-0`、100K warmup + 500K measurement，`gem5.log` 含完成标志且无 fatal/panic。目标 core1 的 active PDIP 配置为 `use_trigger_position=true`、`targets_per_entry=1`、512 x 8；最终 measurement dump 为 `trainingEvents=525`、`tableLookups=498436`、`predictorHits=20999`、`pfIssued=994`、`positionUnavailableLookups=337246`。按 `tableLookups + positionUnavailableLookups` 作为 position lookup attempt，约 40.4% 进入表查询、59.6% 因没有 exit-branch position 被跳过；这是该 pure explicit-position 方案必须由正式实验量化的覆盖代价。

与 [`01_baseline/eval-pdip-baseline/`](01_baseline/eval-pdip-baseline/) 的相同 workload/SimPoint 比较结果如下。IPC 使用 `board.processor.cores1.core.ipc`；FEC stall 使用 active PDIP 的 `decodeStallEvents`；所有值均取最后一个完整 statistics block。

| 指标 | 结果 |
|---|---:|
| IPC geomean（candidate / baseline） | 0.976043 |
| IPC geomean 变化 | **-2.3957%** |
| FEC stall ratio geomean | 1.222164 |
| FEC stall 总量 | 136,095,129 -> 177,558,801（+30.47%） |
| position 可用率（event-weighted） | 69.2600% |
| position 不可用 lookup | 419,198,106 |
| table hit rate（event-weighted） | 29.6015% -> 18.8332% |
| PDIP issued 总量 | 33,857,125 -> 16,662,432（0.49214x） |

逐 workload 中 10/11 IPC 下降；仅 tomcat 为 +1.17%，noop/sibench/smallbank/kafka 分别为 -7.51%/-5.01%/-4.53%/-4.47%。11/11 的 FEC stall 均增加，范围为 +4.20% 到 +40.32%。因此当前配置没有改善 PDIP：缺少 position 的 lookup 被直接丢弃，同时更细的 key 和单 target 使 hit rate、issue coverage 均下降，最终增加 FEC stall 并降低 IPC。

该实验不能把退化单独归因于 position 或单 target，因为两者同时改变；也不能证明“显式 position 本身无效”。下一步最小必要消融是保持其他参数一致，分别运行 `position-explicit-2target` 和 `block-1target`，再决定是否需要 position-missing fallback。普通 MultiPrefetcher 子项 `pfUnused` 会共享 eviction 通知，且旧 baseline 没有新的 admission outcome 精确计数，因此本项不使用 `pfUnused` 或候选独有的 outcome counter 做跨版本有用性结论。

产物：[`position-explicit-1target-per-workload.csv`](03_diagnostics/pdip-position-explicit-1target-v1/position-explicit-1target-per-workload.csv)、[`position-explicit-1target-summary.csv`](03_diagnostics/pdip-position-explicit-1target-v1/position-explicit-1target-summary.csv)、[`position-explicit-1target.png`](03_diagnostics/pdip-position-explicit-1target-v1/position-explicit-1target.png)、[`position-explicit-1target.pdf`](03_diagnostics/pdip-position-explicit-1target-v1/position-explicit-1target.pdf)。分析脚本为 [`analyze_pdip_position_explicit.py`](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_position_explicit.py)。

执行命令（在 `/data1/GB/gem5`）：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile position-explicit-1target \
  --jobs 1 --workload benchbase-noop \
  --warmup-insts 100000 --measurement-insts 500000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/05_smoke_setup/smoke-pdip-position-explicit-1target

PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile position-explicit-1target \
  --fec-monitor --jobs 16 --timeout 12000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-position-explicit-1target-v1

find results/prefetch_reproduction/06_running/pdip-position-explicit-1target-v1 \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l

python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_position_explicit.py \
  --baseline-root results/prefetch_reproduction/01_baseline/eval-pdip-baseline \
  --candidate-root results/prefetch_reproduction/03_diagnostics/pdip-position-explicit-1target-v1 \
  --expected-workloads 11 \
  --output-prefix results/prefetch_reproduction/03_diagnostics/pdip-position-explicit-1target-v1/position-explicit-1target
```

## 已完成：PDIP V1 Target dictionary smoke

实验名：`pdip-target-dictionary-v1-smoke`。目的：验证独立
`pdip_v1.hh/.cc` 实现的 2048-entry、4-way共享 Target dictionary 能够在
PDIP 训练路径中分配/复用 TargetID，在预测路径中通过 TargetID 恢复 Base
Target，并在 Trigger/edge 淘汰时维护引用计数。该 smoke 只验证功能路径，不用于
IPC 或 FEC stall 性能结论。

最终验证目录：
[`05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/`](05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/)。
范围为 `verilator/simpoint-0`，1 条 warmup 指令加 500K measurement。进程返回
0，`gem5.log` 包含 `end of SimPoint interval`，没有 fatal/panic/assert/timeout。
`config.ini` 确认 active core1 PDIP 为 512 x 8、每 Trigger 两个 TargetRef，且
`target_dictionary=true`、2048 entries、4-way。

启动命令（在 `/data1/GB/gem5`）：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile target-dictionary-v1 \
  --jobs 16 --timeout 1200 --workload verilator --max-weight-only \
  --warmup-insts 1 --measurement-insts 500000 \
  --out results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-smoke-500k-v2
```

完成检查：

```bash
rg -l 'end of SimPoint interval' \
  results/prefetch_reproduction/05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/**/gem5.log
```

完成并停止所有子进程后归档：

```bash
mv results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-smoke-500k-v2 \
  results/prefetch_reproduction/05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2
```

分析、CSV 和绘图命令：

```bash
python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_target_dictionary_smoke.py \
  --root results/prefetch_reproduction/05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2
```

第一次 100K smoke 已完成并保留在
`05_smoke_setup/pdip-target-dictionary-v1-smoke/`；它覆盖 33 次 dictionary
allocation，但没有观察到 dictionary hit。为覆盖共享/复用路径，追加 500K
extended smoke。第一版 extended 输出保留在
`05_smoke_setup/pdip-target-dictionary-v1-smoke-500k/`：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile target-dictionary-v1 \
  --jobs 16 --timeout 1200 --workload verilator --max-weight-only \
  --warmup-insts 1 --measurement-insts 500000 \
  --out results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-smoke-500k
```

该次 extended smoke 覆盖了 1 次 dictionary hit 和 1 次低地址重基，但发现
`targetDictionaryPeakEntries` 在 `retain()` 之前采样，出现 current live 72、peak
71 的不一致。修正采样顺序后的验证输出使用
`05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/`，其余参数相同。

修正后 active core1 的最终 measurement 结果：

| 指标 | 计数 |
|---|---:|
| `targetDictionaryLookups` | 85 |
| `targetDictionaryHits` | 1 |
| `targetDictionaryMisses` / `Allocations` | 84 / 84 |
| `targetDictionaryRebases` | 1 |
| `targetDictionarySetFull` | 0 |
| live / valid / peak entries | 72 / 84 / 72 |
| training events | 93 |
| predictor hits | 8,133 |
| candidates / issued | 11,426 / 273 |

产物为
[`pdip-target-dictionary-smoke.csv`](05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/pdip-target-dictionary-smoke.csv)、
[`pdip-target-dictionary-smoke.png`](05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/pdip-target-dictionary-smoke.png)
和
[`pdip-target-dictionary-smoke.pdf`](05_smoke_setup/pdip-target-dictionary-v1-smoke-500k-v2/pdip-target-dictionary-smoke.pdf)。
这些结果证明 V1 allocation、TargetID 读取、共享 hit 和重基路径在短程运行中被
执行；单 workload smoke 不能用于判断容量充分性、IPC 收益或 FEC stall 改善。

### 已完成：V1 O(1) reference check 回归

V1 新 Target 插入时，`admissionTargetInsertionsAlreadyReferenced` 已改为直接读取
dictionary entry 的 `refCount`，不再为观察统计遍历整个 Trigger table。旧版
非 V1 地址直存模式仍保留原扫描。回归使用与上面 v2 相同的
`verilator/simpoint-0`、1 条 warmup 指令和 500K measurement；预期功能计数与
v2 一致。最终目录为
[`05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke/`](05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke/)。

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile target-dictionary-v1 \
  --jobs 16 --timeout 1200 --workload verilator --max-weight-only \
  --warmup-insts 1 --measurement-insts 500000 \
  --out results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-o1-refcount-smoke
```

完成检查和分析：

```bash
rg -l 'end of SimPoint interval' \
  results/prefetch_reproduction/05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke/**/gem5.log

python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_target_dictionary_smoke.py \
  --root results/prefetch_reproduction/05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke
```

该回归 1/1 完成，`gem5.log` 含 `end of SimPoint interval`，进程返回 0，未发现
fatal/panic/assert/timeout。回归 CSV 与修改前 v2 CSV 执行 `diff -u` 无差异：
lookup/hit/miss/allocation 为 `85/1/84/84`，live/valid/peak 为 `72/84/72`，
training events 为 93，predictor hits 为 8,133，candidates/issued 为
`11,426/273`。因此已验证功能计数保持一致；本项没有测量宿主模拟速度，不能据此
量化 O(1) 修改带来的运行时间收益。

产物：
[`pdip-target-dictionary-smoke.csv`](05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke/pdip-target-dictionary-smoke.csv)、
[`pdip-target-dictionary-smoke.png`](05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke/pdip-target-dictionary-smoke.png)、
[`pdip-target-dictionary-smoke.pdf`](05_smoke_setup/pdip-target-dictionary-v1-o1-refcount-smoke/pdip-target-dictionary-smoke.pdf)。

## 已完成：PDIP V1 Target dictionary quick 实验

实验名：`pdip-target-dictionary-v1-quick-v1`。目的：在与 4K PDIP baseline
相同的 11 个 quick SimPoint 上，评估 2048-entry、4-way Target dictionary 的
容量行为和性能影响。Trigger table 保持 512 sets x 8 ways、每 Trigger 两个
TargetRef、25% training；仅启用 `--pdip-v1` 及 Target dictionary。输出目录为
[`03_diagnostics/pdip-target-dictionary-v1-quick-v1/`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/)。

每个 workload 使用 10M warmup + 100M measurement，最多 16 并发。IPC 读取
`board.processor.cores1.core.ipc`；FEC stall 读取 active core1 PDIP
`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.decodeStallEvents`；
dictionary 指标读取同一实例的 `targetDictionary*`。baseline 为
`01_baseline/eval-pdip-baseline/`。完成判据为 11/11 个 `gem5.log` 均包含
`end of SimPoint interval`，且无 fatal/panic/assert/timeout。

启动命令（在 `/data1/GB/gem5`）：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile target-dictionary-v1 --fec-monitor \
  --jobs 16 --timeout 12000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-target-dictionary-v1-quick-v1
```

完成检查：

```bash
find results/prefetch_reproduction/03_diagnostics/pdip-target-dictionary-v1-quick-v1 \
  -name gem5.log -print0 | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l
```

完成后的汇总与绘图命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_target_dictionary.py \
  --baseline-root results/prefetch_reproduction/01_baseline/eval-pdip-baseline \
  --candidate-root results/prefetch_reproduction/03_diagnostics/pdip-target-dictionary-v1-quick-v1 \
  --expected-workloads 11
```

本轮 11/11 个 `gem5.log` 均包含 `end of SimPoint interval`，且未发现
fatal/panic/assert/timeout。相对同一 SimPoint 的 4K PDIP baseline，IPC 几何平均为
`0.994170`（`-0.583%`），FEC decode-stall 几何平均比为 `1.019490`
（增加 `1.949%`）；按所有 workload 的 stall 总数计算，比值为 `1.035114`
（`136,095,129` 增至 `140,873,965`）。因此本轮 V1 尚未表现出性能收益，且不能
将 dictionary hit 单独解释为性能提升。

Dictionary 总 lookup/hit/miss 为 `115,643/31,817/83,826`，hit rate `27.513%`；
allocation 为 `9,855`，set-full 拒绝 `73,971`，set-full rate `63.965%`；所有
workload 中最高峰值占用为 `1,934/2,048`（`94.434%`）。最终统计 dump 中跨
Trigger 的重复引用总数为 `4,580`，单个 resident target 最多被 `24` 个 Trigger
引用，说明共享确实发生，但当前容量/替换压力很高。

set-full 数值还暴露了当前实现的限制：dictionary set-full 时新 Trigger 可能已
覆盖旧 victim，随后插入失败会留下没有有效 Target 的 Trigger entry。因此本轮结果
是当前代码的诊断性 quick 实验，不能作为最终硬件方案的性能结论。逻辑存储估算为
至少 `30.5 KiB`，若加入可选元数据约 `33.5 KiB`，不是 C++ 对象 `sizeof`。

产物：
[`pdip-target-dictionary-summary.csv`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-summary.csv)、
[`pdip-target-dictionary-per-workload.csv`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-per-workload.csv)、
[`pdip-target-dictionary-per-workload.md`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-per-workload.md)、
[`pdip-target-dictionary-performance.png`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-performance.png)、
[`pdip-target-dictionary-per-workload.png`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-per-workload.png)、
[`pdip-target-dictionary-behavior.png`](03_diagnostics/pdip-target-dictionary-v1-quick-v1/pdip-target-dictionary-behavior.png)。

## 运行中：Query-relative XOR target 编码 smoke

实验名：`pdip-query-xor-targets-smoke`。目的：验证 source-relative PDIP 改为
运行时 trigger-VA XOR delta 解码后，可完成 VA target 的 iTLB 翻译和 SimPoint
运行。配置为 `verilator/simpoint-0`、512 sets x 8 ways、10b tag、60b payload、
2b target confidence，1M warmup + 1M measurement。输出目录为
[`05_smoke_setup/pdip-query-xor-targets-smoke/`](05_smoke_setup/pdip-query-xor-targets-smoke/)。

启动命令（在 `/data1/GB/gem5`）：

```bash
build/X86/gem5.fast \
  --outdir=results/prefetch_reproduction/05_smoke_setup/pdip-query-xor-targets-smoke/verilator/pdip/simpoint-0 \
  gem5-configs/svr-simpoint-run-x86.py \
  --workload verilator --sid 0 \
  --kernel /data1/GB/gem5-svr-bench/wkdir/amd64/kernel \
  --disk /data1/GB/gem5-svr-bench/wkdir/amd64/disk.img \
  --checkpoint-dir /data1/GB/gem5-svr-bench/results/amd64/simpoint-checkpoints \
  --simpoint-dir /data1/GB/gem5-svr-bench/results/amd64/simpoint-clusters \
  --pdip --pdip-source-relative-target-encoding \
  --pdip-table-sets 512 --pdip-table-assoc 8 \
  --pdip-target-encoding-payload-bits 60 \
  --pdip-target-encoding-confidence-bits 2 \
  --warmup-insts 1000000 --measurement-insts 1000000
```

完成判据：该目录的 `gem5.log` 包含 `end of SimPoint interval`，且无
fatal/panic/assert/timeout。此项是单 workload 功能 smoke，不用于 IPC/speedup 结论。

本次手工启动的 stdout 未重定向到 `gem5.log`，故不满足上述完整实验归档判据，保持
smoke 状态。其 `config.ini` 已确认编码开关和 `60b/2b` 参数生效；active core1 的
最后 stats dump 记录 `32,194` 次 target VA 翻译、`32,194` 次成功、0 failure、0
translation-queue-full，并出现 1/2/3/4-target mode。该观察仅证明新 XOR 解码与 iTLB
路径可运行，不构成性能或完整 SimPoint 结论。

## 运行中：PDIP Query-relative XOR target 编码

实验名：`pdip-query-xor-targets-v1`。目的：评估不存储 entry source VA、以运行时
trigger VA 解码 XOR-relative target 的 IPC、FEC decode stall、TLB 流量与 target mode。
范围为 `quick-points.csv` 的 11 个 workload/SimPoint，配置为 PDIP 512 sets x 8 ways、
10b tag、25% training、60b payload 与 2b target confidence；每项 10M warmup + 100M
measurement。输出目录为
[`06_running/pdip-query-xor-targets-v1/`](06_running/pdip-query-xor-targets-v1/)。

当前另有 5 个用户实验运行，故本实验以 11 并发启动，使总并发约为 16。IPC 读取
`board.processor.cores1.core.ipc`；FEC stall 与 target/TLB 统计读取
`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`。对照为
[`01_baseline/eval-pdip-baseline/`](01_baseline/eval-pdip-baseline/)。完成判据为 11/11
个 `gem5.log` 含 `end of SimPoint interval`，且无 fatal/panic/assert/timeout。

启动命令：

```bash
PDIP_GEM5_BIN=build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets --fec-monitor \
  --jobs 11 --timeout 12000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-query-xor-targets-v1
```

本轮已完成 `11/11`，每个 `gem5.log` 都含 `end of SimPoint interval`，未发现
fatal/panic/assert/timeout。相对相同 workload/SimPoint 的 bare PDIP，IPC GeoMean 为
`1.011647x`（`+1.16%`）；逐 workload 中 voter `+6.43%`、tpcc2 `+4.13%`、tatp
`+3.18%`、sibench `+2.54%`、verilator `+1.33%`，而 noop `-2.71%`、smallbank
`-0.90%`、twitter `-0.68%`。FEC `decodeStallEvents` GeoMean 为 `1.159578x`
（增加 `15.96%`），因此 IPC 提升不能解释为 FEC stall 降低。

active core1 合计发生 `329,665,812` 次 target VA translation，成功
`324,648,887`（`98.478%`）、失败 `5,016,921`、TQ full 为 0，物理 PDIP issued 为
`17,180,862`。最终编码 row 存在 1/2/3/4-target mode；训练期间共淘汰 `34,086` 个
payload slot。smallbank 虽完成且无错误，但 wall-clock 明显长于其余 workload，说明
query-relative tag alias 可能放大预取/翻译流量或 gem5 模型开销，需在下一轮以 alias
计数和 candidate gating 验证，不应仅以 GeoMean 判定方案成熟。

产物：[`query-xor-targets-per-workload.csv`](06_running/pdip-query-xor-targets-v1/query-xor-targets-per-workload.csv)、
[`query-xor-targets-summary.csv`](06_running/pdip-query-xor-targets-v1/query-xor-targets-summary.csv)、
[`query-xor-targets.png`](06_running/pdip-query-xor-targets-v1/query-xor-targets.png) 和
[PDF](06_running/pdip-query-xor-targets-v1/query-xor-targets.pdf)。
## 进行中：PDIP source-relative NRU old-confidence 100% training

实验名：`pdip-nru-old-confidence-100-v1`，目录：`06_running/pdip-nru-old-confidence-100-v1/`。目的：在保持 `source-relative-targets`、NRU replacement、old confidence 语义不变的条件下，将训练概率从 25% 提高到 100%，与既有 `pdip-nru-usefulness-gated-v1` 的 25% 配置比较。使用 11 个 quick SimPoint、10M warmup + 100M measurement、最多 16 并发。完成标准是每个 workload 的 `gem5.log` 含 `end of SimPoint interval`，且 `stats.txt` 非空。

启动命令：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets-nru-old-confidence-100 \
  --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-nru-old-confidence-100-v1
```

## fec-control-line-window-v2-20261002-222600：动态 cache-line 控制窗口修复版

本轮修复了旧版 target 重复计算和异步路径延续问题：控制事件保存执行后的 successor expectation，下一条正确路径宏指令验证动态 target continuity；中断、fault、syscall 或路径不连续时关闭旧窗口并记录 `association_unknown`。FEC miss/refill/stall 仍由真实 request 独立持有，控制流窗口只作动态路径关联。旧版 22/22 数据保留在 [v1 attempts](06_running/fec-control-line-window-v1-20261002-144930/attempts/formal-target-mismatch-v1/)，不与本轮混合。

实验配置：binary `build/X86/gem5.fast` 快照 SHA256 `5a465e0e1320adfb2511bb8365f4f9f6db76642def85f6bbcd54dd580c628e23`，quick SimPoint 11 workload，BTB=8192，formal warmup=10M、measurement=100M，timeout=24000 秒，passive/active 同时运行且各 jobs=16。schema v4 增加 `line_window_discontinuities`、`line_window_cross_line_sources`、observed target 字段。

修复后门禁已通过：smoke passive/active=2/2；microbench ordinary/stress × passive/active=4/4；动态 target continuity mismatch=0。普通 microbench 跨行来源=200、shared fill=261/458、cross-page call=600；stress retry=566376 cycles。普通模式各有 1 个初始 association_unknown FEC，单独保留。

formal 原始启动命令（执行时位于 06_running，完成后归档）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/run_fec_control_line_window.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-control-line-window-v2-20261002-222600 --quick-points /data1/GB/gem5/results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-control-line-window-v2-20261002-222600/binary-gem5.fast --jobs 16
```

完成门禁为 22/22 日志包含 `end of SimPoint interval`、stats 非空、66 个 core DB integrity=ok、request-level FEC/stall 闭合、target continuity mismatch=0、无残留进程。主 Aggregate 按 stall cycles 加总，GeoMean 独立报告；控制窗口关联不直接等价于根因。

分析门禁补充：SQLite 中只有 `-1` 是地址缺失标记，负数的内核地址同样校验；`association_known` 同时控制 FEC 分子和 line-visit/request/reuse-miss 分母的分组。跨行来源须满足宏指令起点对应第一条 line、第二条虚拟 line 相邻、两个真实 request ID 不同。分析修复前的脚本快照与 SHA256 保存在实验目录，原始 binary 和 trace 未变。

完成检查、CSV 和绘图命令（分析脚本同时输出 PNG/PDF）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv --check-only
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv
```

已完成的正式输出：

- [实验记录及门禁](03_diagnostics/fec-control-line-window-v2-20261002-222600/EXPERIMENT.md)、[verification CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-verification.csv)
- [逐 workload CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-by-workload.csv)、[位置 CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-by-position.csv)、[GeoMean CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-geomean.csv)
- [证据 CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-by-evidence.csv)、[复用距离 CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-by-reuse-distance.csv)、[物理 line CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-physical-lines.csv)、[窗口关闭/截断 CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-window-truncation.csv)
- N=1 [PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n1.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n1.pdf)；N=2 [PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n2.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n2.pdf)
- N=4 [PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n4.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n4.pdf)；N=8 [PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n8.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n8.pdf)
- N=16 [PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n16.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n16.pdf)；N=32 [PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n32.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-breakdown-n32.pdf)
- [N 覆盖曲线 PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-n-coverage.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-n-coverage.pdf)、[GeoMean PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-geomean.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-geomean.pdf)
- [位置 miss-rate PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-position-miss-rate.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-position-miss-rate.pdf)、[位置 stall/visit PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-position-stall-cycles-per-line-visit.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-position-stall-cycles-per-line-visit.pdf)
- [淘汰后的复用距离 PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-evicted-reuse-distance-fec-rate.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-evicted-reuse-distance-fec-rate.pdf)、[淘汰前使用次数 PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-evicted-resident-demand-uses-fec-rate.png) / [PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-evicted-resident-demand-uses-fec-rate.pdf)

口径：global 为已执行 call/return 后的动态 target 窗口；local 为已执行局部 taken branch 或方向恢复后的动态 target 窗口。第一条实际正确路径 line 记为 1，同 line 连续执行不重复，离开后回访产生新 segment。request retry 不产生新访问，共享 refill 不合并不同 demand request。global/local 重叠仅计一次，位置图里的两个 scope 属于独立条件统计。unknown association 与 legacy `unknown_or_overlap` 是不同证据维度，均保留。命中率分母为实际 L1-I demand request；buffer reuse 计入动态 line visits。淘汰、低使用次数、ITLB miss 和 refill 只作为证据或条件，不能凭窗口相关性直接声称某条分支造成 FEC。

<!-- fec-control-line-window-v2-20261002-222600:status-start -->

状态 `2026-10-03T04:58:26.246038+08:00`：**完成：22/22，已归档 03_diagnostics**。

两组各 11/11 workload 完成；全部日志有 `end of SimPoint interval`，22 个目标 core DB 的 event/cycle 和请求分母闭合，66 个 core DB integrity 均为 ok。

以下主表展示 N=8；N=1/2/4/8/16/32 全部保留在 CSV 和图中。N=8 是展示位置，不是因果阈值。

| workload | passive FEC stall cycles | passive 窗口覆盖 | active FEC stall cycles | active 窗口覆盖 |
|---|---:|---:|---:|---:|
| verilator | 5,906,571 | 49.336% | 6,138,689 | 49.483% |
| kafka.final | 2,950,389 | 99.753% | 3,045,467 | 99.791% |
| benchbase-tpcc2.no_security_features | 3,346,235 | 99.676% | 3,472,063 | 99.751% |
| tomcat.dacapo-new | 2,065,981 | 100.000% | 2,094,084 | 100.000% |
| benchbase-ycsb | 7,178,791 | 100.000% | 6,721,019 | 100.000% |
| benchbase-twitter | 7,590,474 | 100.000% | 7,920,875 | 100.000% |
| benchbase-voter | 9,471,717 | 99.998% | 9,381,504 | 99.997% |
| benchbase-smallbank | 31,108,419 | 99.992% | 31,236,995 | 99.992% |
| benchbase-tatp | 25,801,136 | 99.984% | 25,488,409 | 99.987% |
| benchbase-sibench | 23,727,753 | 99.988% | 23,455,038 | 99.987% |
| benchbase-noop | 29,349,938 | 100.000% | 29,433,619 | 100.000% |
| Aggregate | 148,497,404 | 97.966% | 148,387,762 | 97.894% |
| GeoMean（逐 workload 比例） | — | 93.727% | — | 93.762% |

Aggregate 按 stall cycles 加总后求比例。GeoMean 独立输出，不堆叠归一化。
全局与局部窗口重叠的周期只计一次；窗口覆盖表示路径关联，不能单独证明控制流造成 stall。
复用距离基于所有实际 L1-I demand 请求，包含投机请求；不将无历史视为严格 cold miss。
active 的预取状态使用 issue/arrival/use/eviction 链核验；passive 不把机会解释为覆盖。

<!-- fec-control-line-window-v2-20261002-222600:status-end -->

编译、原始 smoke 命令及归档后的短测试验收：

```bash
scons build/X86/gem5.fast -j16
PDIP_GEM5_BIN=build/X86/gem5.fast /usr/bin/python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind simpoint --config pdip-monitor --pdip-profile baseline --pdip-debug-db --jobs 1 --timeout 24000 --btb-entries 8192 --warmup-insts 100000 --measurement-insts 500000 --workload benchbase-noop --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-control-line-window-v2-20261002-222600/smoke/passive
PDIP_GEM5_BIN=build/X86/gem5.fast /usr/bin/python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind simpoint --config pdip --pdip-profile baseline --pdip-debug-db --jobs 1 --timeout 24000 --btb-entries 8192 --warmup-insts 100000 --measurement-insts 500000 --workload benchbase-noop --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-control-line-window-v2-20261002-222600/smoke/active
python3 util/prefetch_reproduction/plots/03_diagnostics/validate_fec_control_microbench.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600/microbench
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600/smoke --smoke --check-only
```

正式解释（2026-10-03 完成后复核）：

本轮总 population 为 passive `11,150,374 events / 148,497,404 stall cycles`、active `11,091,481 events / 148,387,762 stall cycles`。request-owned lifetime 修复后的分母与旧实验不同，不将旧约 71% 直接迁移到新分母。所有 22 个日志完成，66 个 DB integrity=ok，target continuity 和跨行来源异常均为 0，旧 runner/pipeline/gem5 均已退出；本轮没有失败或重试 workload。

| target 后动态 line segment 数 N | passive Aggregate | active Aggregate | passive GeoMean | active GeoMean |
|---:|---:|---:|---:|---:|
| 1 | 63.927% | 63.725% | 58.195% | 57.902% |
| 2 | 93.735% | 93.673% | 87.736% | 87.774% |
| 4 | 97.221% | 97.131% | 92.006% | 92.060% |
| 8 | 97.966% | 97.894% | 93.727% | 93.762% |
| 16 | 98.278% | 98.235% | 94.972% | 95.067% |
| 32 | 98.583% | 98.585% | 96.074% | 96.265% |

N=8 的互斥 breakdown（占各 arm 全部 FEC stall cycles）：

| 类别 | passive cycles | passive 占比 | active cycles | active 占比 |
|---|---:|---:|---:|---:|
| 仅全局窗口 | 74,468,416 | 50.148% | 74,242,735 | 50.033% |
| 仅局部窗口 | 7,422,772 | 4.999% | 7,760,394 | 5.230% |
| 全局与局部重叠，计一次 | 63,585,888 | 42.820% | 63,259,317 | 42.631% |
| 两个窗口之外 | 3,020,328 | 2.034% | 3,125,316 | 2.106% |
| 路径关联未知 | 0 | 0.000% | 0 | 0.000% |

旧约 `70.952%/71.205%` 的 G 是 **call 提交后 0–100 条 inclusive 提交指令到首次 stall**，L 是 **已确认的两模式 redirect→精确目标→miss/stall/refill 链**；本轮 G 包含 call 和 return，L 包含正常预测成功的局部 taken control 与方向恢复，窗口按实际正确路径动态 line segments 计数。两组布尔定义和 FEC population 都已改变，因此新结果是窗口覆盖的描述性指标，不能解释为旧 71% 的因果比例被提高到了 98%。

N=8 同时覆盖绝大多数正确路径 demand 请求。以下对照保留全部 11 workload；GeoMean 两列各自计算：

| workload | passive 窗口内 stall 周期占比 | passive 窗口内 request 占比 | active 窗口内 stall 周期占比 | active 窗口内 request 占比 |
|---|---:|---:|---:|---:|
| verilator | 49.336% | 78.616% | 49.483% | 78.620% |
| kafka.final | 99.753% | 99.684% | 99.791% | 99.564% |
| benchbase-tpcc2.no_security_features | 99.676% | 99.905% | 99.751% | 99.897% |
| tomcat.dacapo-new | 100.000% | 99.998% | 100.000% | 99.997% |
| benchbase-ycsb | 100.000% | 100.000% | 100.000% | 100.000% |
| benchbase-twitter | 100.000% | 100.000% | 100.000% | 100.000% |
| benchbase-voter | 99.998% | 99.986% | 99.997% | 99.985% |
| benchbase-smallbank | 99.992% | 99.992% | 99.992% | 99.992% |
| benchbase-tatp | 99.984% | 99.993% | 99.987% | 99.993% |
| benchbase-sibench | 99.988% | 99.996% | 99.987% | 99.996% |
| benchbase-noop | 100.000% | 100.000% | 100.000% | 100.000% |
| Aggregate | 97.966% | 98.426% | 97.894% | 98.418% |
| GeoMean | 93.727% | 97.797% | 93.762% | 97.786% |

Aggregate 的窗口内/外 miss rate 为 passive `6.718% / 10.667%`、active `6.678% / 10.622%`；窗口内 stall 周期份额 / request 份额为 `0.9953 / 0.9947`，接近 1。因此高覆盖率主要伴随窗口覆盖了大量正常执行，不能仅凭覆盖率判断窗口内 stall 风险更高。分组间 workload 混合不同，这也不单独证明窗口具有保护作用。位置图保留逐 workload 分母；如 Aggregate call 后第 1 行 miss rate 为 `12.671% / 12.394%`，return 后第 1 行为 `3.102% / 3.058%`，local 第 1 行为 `5.626% / 5.658%`，三个条件 scope 的周期不能相加。

N=8 之外仍有 `3,020,328 / 3,125,316 cycles`，占全部 `2.034% / 2.106%`；其中 `99.079% / 99.225%` 来自 verilator。剩余周期的 `99.954% / 99.974%` 带明确目标淘汰历史，`97.568% / 97.705%` 对应 demand 请求间至少 2048 条不同物理 line，`88.725% / 89.226%` 对应上一次驻留只有 1 次实际 demand 使用（包含投机请求）。这支持低驻留使用次数和较长物理 line 复用距离与剩余 stall 相关的机制线索；仍不能从这些条件单独证明淘汰的上游根因。active 剩余周期 `81.238%` 带已核验 prefetch_late、`8.662%` 带 prefetched_line_evicted，`10.070%` 预取状态未知；这些是条件维度，不能与控制窗口 breakdown 并列相加。

正式 `association_unknown=0` 仅表示 FEC 请求可关联到所记录的动态正确路径，不等于每个 FEC 根因都已确定。legacy `unknown_or_overlap` 仍保存在 by-workload 的 `legacy_coarse_unknown_stall_cycles` 和原始事件中。

新增请求分母对照：[CSV](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-window-population.csv)、[PNG](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-window-population-n8.png)、[PDF](03_diagnostics/fec-control-line-window-v2-20261002-222600/fec-control-line-window-population-n8.pdf)。由已通过验收的派生 CSV 再汇总，不启动新仿真，不修改原始 trace 或窗口定义：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/summarize_fec_control_line_window.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --n 8
```

## fec-global-local-line-analysis-v1-20261003-125850：分别分析全局 call/return 与局部控制流

状态：**完成，离线分析；passive/active 各 11/11 输入，22/22**。开始 `2026-10-03T12:58:50.955763+08:00`，完成 `2026-10-03T13:13:55.309412+08:00`。分类 `03_diagnostics`，输入为 [已完成的 v2 实验](03_diagnostics/fec-control-line-window-v2-20261002-222600/EXPERIMENT.md)，输出为 [fec-global-local-line-analysis-v1-20261003-125850](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/EXPERIMENT.md)。本轮补齐 G、call、return、L 的独立分析、交集、各 target line 位置的 miss/stall 和请求分母；不再只报告 G/L 并集。

配置继承父实验：11 个 quick SimPoint workload，BTB=8192，warmup=10M、measurement=100M，timeout=24000 秒，两个 arm 各 jobs=16；实际 binary 为父实验冻结的 `gem5.fast`，SHA256 `5a465e0e1320adfb2511bb8365f4f9f6db76642def85f6bbcd54dd580c628e23`。分析开始时分支 `pdip`、source commit `92795b90f00c117200da8904f76b6a4b41288527`。没有新仿真、build 或 instrumentation 变更，故新 simulation/smoke 命令不适用。使用父实验已完成的 22 条日志、66 个 DB integrity 检查、request-owned event/cycle 闭合及 target continuity 门禁。

全局 G 定义为最新实际执行的 call/return 到 target 后前 N 个动态 cache-line segments，分成互斥的 call 与 return；新 call/return 替换旧 G anchor。局部 L 定义为最新实际执行的非 call/return taken control 或方向恢复到 target 后前 N 个 segments；后续 local control 替换旧 L，call/return 关闭旧 L。正常预测成功的跳转也计入。target 第一段是 1，连续同一 line 不重复，A→B→A 算三个动态 segments；retry 不产生新请求。这里的单位是动态 64-byte line segment，不是提交指令，也不是 N 个去重物理 line 或编译器 basic block。

G 与 L 可以重叠：独立 scope 的周期不可相加；只有 `G+L−交集` 是去重并集。miss rate 分母是唯一、确认在正确路径使用的实际 L1-I demand 请求；stall/visit 分母还包含 buffer reuse 对应的动态 line visits。所有表和 CSV 的 share 是 0–1 的比例，图中转换为百分比。

### 逐 workload：N=8 的 G / call / return / L / 交集

以下均占相应 workload 全部 FEC stall cycles。Aggregate 先加总原始计数再求比例；GeoMean 对每列独立取全部 11 workload 的几何平均，计数留空，不归一化成 100%。

**passive**

| workload | 全局 G | call | return | 局部 L | G∩L |
|---|---:|---:|---:|---:|---:|
| verilator | 16.385% | 11.801% | 4.584% | 40.884% | 7.932% |
| kafka.final | 94.519% | 52.822% | 41.697% | 48.400% | 43.166% |
| benchbase-tpcc2.no_security_features | 86.957% | 61.436% | 25.522% | 51.410% | 38.692% |
| tomcat.dacapo-new | 97.187% | 48.565% | 48.622% | 49.337% | 46.525% |
| benchbase-ycsb | 96.944% | 54.877% | 42.067% | 53.933% | 50.878% |
| benchbase-twitter | 97.610% | 60.345% | 37.265% | 47.758% | 45.368% |
| benchbase-voter | 96.493% | 66.108% | 30.386% | 53.687% | 50.182% |
| benchbase-smallbank | 94.321% | 61.599% | 32.722% | 48.685% | 43.014% |
| benchbase-tatp | 96.763% | 62.671% | 34.092% | 48.026% | 44.805% |
| benchbase-sibench | 97.789% | 58.684% | 39.105% | 47.543% | 45.344% |
| benchbase-noop | 96.632% | 68.051% | 28.581% | 44.385% | 41.017% |
| Aggregate | 92.967% | 60.153% | 32.814% | 47.818% | 42.820% |
| GeoMean | 81.336% | 51.155% | 29.381% | 48.413% | 38.243% |

**active**

| workload | 全局 G | call | return | 局部 L | G∩L |
|---|---:|---:|---:|---:|---:|
| verilator | 16.176% | 11.629% | 4.548% | 41.396% | 8.090% |
| kafka.final | 95.484% | 52.026% | 43.458% | 47.342% | 43.035% |
| benchbase-tpcc2.no_security_features | 86.491% | 60.698% | 25.793% | 51.998% | 38.738% |
| tomcat.dacapo-new | 95.383% | 51.658% | 43.725% | 51.633% | 47.016% |
| benchbase-ycsb | 96.755% | 52.081% | 44.674% | 53.929% | 50.684% |
| benchbase-twitter | 97.637% | 61.191% | 36.446% | 47.854% | 45.491% |
| benchbase-voter | 96.299% | 68.922% | 27.377% | 55.485% | 51.787% |
| benchbase-smallbank | 94.227% | 61.461% | 32.766% | 48.537% | 42.772% |
| benchbase-tatp | 96.739% | 62.734% | 34.005% | 48.360% | 45.112% |
| benchbase-sibench | 97.452% | 58.502% | 38.950% | 47.526% | 44.991% |
| benchbase-noop | 96.425% | 68.265% | 28.159% | 43.810% | 40.235% |
| Aggregate | 92.664% | 60.183% | 32.481% | 47.861% | 42.631% |
| GeoMean | 81.061% | 51.257% | 28.987% | 48.733% | 38.357% |

passive 原始周期：G `138,054,304`，其中 call `89,325,976`、return `48,728,328`；L `71,008,660`、交集 `63,585,888`。去重后仍保留仅全局 `74,468,416`、仅局部 `7,422,772`、交集 `63,585,888`、窗口外 `3,020,328`、关联未知 `0`，合计全部 `148,497,404`。

active 原始周期：G `137,502,052`，其中 call `89,303,947`、return `48,198,105`；L `71,019,711`、交集 `63,259,317`。仅全局 `74,242,735`、仅局部 `7,760,394`、交集 `63,259,317`、窗口外 `3,125,316`、关联未知 `0`，合计 `148,387,762`。FEC event 总数仍为 passive `11,150,374`、active `11,091,481`。

逐 workload 的主要区别：verilator 的 G 只有约 16%，L 约 41%，明显不同于其余 workload 的 G≈87–98%。Tomcat 的 passive call/return 份额基本相同；其他 workload 的 call 多于 return。noop/voter 的 call 份额较高。Aggregate 被 smallbank、tatp、sibench、noop 的大量 stall 周期主导，因而不能替代 GeoMean 或逐 workload 结果。

### Target 第 1 行的 miss rate

| workload | passive call | passive return | passive local | active call | active return | active local |
|---|---:|---:|---:|---:|---:|---:|
| verilator | 8.580% | 4.247% | 1.447% | 8.617% | 4.344% | 1.489% |
| kafka.final | 3.165% | 1.039% | 1.331% | 3.520% | 1.105% | 1.454% |
| benchbase-tpcc2.no_security_features | 4.419% | 0.251% | 0.980% | 4.537% | 0.260% | 1.026% |
| tomcat.dacapo-new | 2.805% | 0.867% | 1.105% | 2.397% | 0.784% | 1.018% |
| benchbase-ycsb | 6.483% | 2.362% | 4.689% | 5.202% | 2.318% | 4.299% |
| benchbase-twitter | 8.233% | 2.026% | 4.440% | 8.139% | 2.000% | 4.598% |
| benchbase-voter | 10.212% | 2.337% | 4.752% | 9.709% | 2.142% | 5.217% |
| benchbase-smallbank | 20.009% | 4.379% | 12.977% | 19.990% | 4.467% | 13.023% |
| benchbase-tatp | 19.457% | 4.845% | 12.162% | 18.967% | 4.745% | 12.392% |
| benchbase-sibench | 17.321% | 5.282% | 11.416% | 16.949% | 5.137% | 11.142% |
| benchbase-noop | 16.863% | 2.888% | 7.465% | 17.036% | 2.888% | 7.472% |
| Aggregate | 12.671% | 3.102% | 5.626% | 12.394% | 3.058% | 5.658% |
| GeoMean | 8.672% | 2.099% | 3.853% | 8.408% | 2.074% | 3.895% |

两个 arm 均为 11/11 workload 的 call target 第 1 行 miss rate 高于 return。passive Aggregate 为 `12.671% / 3.102%`，约 4.1 倍，独立 GeoMean 为 `8.672% / 2.099%`；active 是 `12.394% / 3.058%`。这支持 call target 首行比 return target 首行更容易发生 demand miss 的观测结论。callee 与 caller 的驻留/复用差异是可检查的机制线索，仅凭该表不能证明其上游原因。

### 按位置与窗口长度分析

以下 Aggregate miss rate 和 stall cost 均带各自位置分母，原始 visits/requests/misses/events/cycles 和逐 workload 第 1–32 行全部在位置 CSV。较深位置可能请求很少；位置 cost 高点不等价于主要总周期来源，要结合 position-stall-share 图检查权重。

| arm | scope | 第1行 miss rate | 第2行 miss rate | 第1行 stall/visit | 第2行 stall/visit | 第1行占 scope 前8行 stall | 前2行占 scope 前8行 stall |
|---|---|---:|---:|---:|---:|---:|---:|
| passive | global_call | 12.671% | 8.772% | 1.7932 | 0.6416 | 50.502% | 64.897% |
| passive | global_return | 3.102% | 5.211% | 0.5054 | 0.7450 | 26.192% | 54.260% |
| passive | local | 5.626% | 7.368% | 0.4600 | 0.9312 | 52.184% | 94.173% |
| active | global_call | 12.394% | 8.708% | 1.7859 | 0.6349 | 50.267% | 64.530% |
| active | global_return | 3.058% | 5.209% | 0.5043 | 0.7379 | 26.400% | 54.482% |
| active | local | 5.658% | 7.383% | 0.4582 | 0.9369 | 52.020% | 94.265% |

Call 的第 1 行占其前 8 行 stall 约 50.5%，而只占约 38.7% 的请求、31.3% 的 line visits，首行存在额外 stall 集中；return 第 1 行约 26.2% 的 stall 对应约 40.1% 的请求、35.4% 的 visits，且其第 2 行 miss rate/cost 都高于第 1 行。

Local 前 2 行占其前 8 行 stall `94.173% / 94.265%`（passive/active）；同时占请求 `91.433% / 91.501%`、line visits `94.058% / 94.076%`。所以局部 stall 大多在前 2 行，与大多数动态 visits 也处于前 2 行这一事实相伴，符合频繁局部 anchor 重置的统计结构，不能只凭 94% 声称首两行导致异常风险。局部第 2 行 Aggregate miss rate `7.368% / 7.383%` 高于第 1 行 `5.626% / 5.658%`，stall/visit 约是第 1 行两倍，具体以每 workload 分母和位置图比较。

| N | passive G | passive call | passive return | passive L | active G | active call | active return | active L |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 38.973% | 30.378% | 8.595% | 24.954% | 38.827% | 30.252% | 8.575% | 24.897% |
| 2 | 56.842% | 39.037% | 17.805% | 45.032% | 56.533% | 38.836% | 17.697% | 45.116% |
| 4 | 81.470% | 53.532% | 27.938% | 47.275% | 80.992% | 53.465% | 27.527% | 47.347% |
| 8 | 92.967% | 60.153% | 32.814% | 47.818% | 92.664% | 60.183% | 32.481% | 47.861% |
| 16 | 95.738% | 61.691% | 34.047% | 48.126% | 95.533% | 61.814% | 33.719% | 48.198% |
| 32 | 96.741% | 62.196% | 34.546% | 48.417% | 96.638% | 62.408% | 34.230% | 48.534% |

G 从 N=2 的约 57% 到 N=8 的约 93% 仍有明显增量；L 从 N=2 的约 45% 到 N=8 的约 48% 已接近平台。两个 scope 的窗口增长形状明显不同，不能用单一控制流并集曲线代替。N=1/2/4/8/16/32 的逐 workload 和独立 GeoMean 全保留。

### 对照请求分母：覆盖率不等于条件风险

| arm | scope | N8 stall 周期份额 | N8 请求份额 | 周期份额/请求份额 | miss rate | stall/line visit |
|---|---|---:|---:|---:|---:|---:|
| passive | global | 92.967% | 77.719% | 1.1962 | 8.083% | 0.9106 |
| passive | global_call | 60.153% | 39.414% | 1.5262 | 10.952% | 1.1129 |
| passive | global_return | 32.814% | 38.305% | 0.8567 | 5.131% | 0.6830 |
| passive | local | 47.818% | 53.910% | 0.8870 | 6.289% | 0.5933 |
| active | global | 92.664% | 77.700% | 1.1926 | 8.015% | 0.9071 |
| active | global_call | 60.183% | 39.442% | 1.5259 | 10.802% | 1.1122 |
| active | global_return | 32.481% | 38.258% | 0.8490 | 5.142% | 0.6761 |
| active | local | 47.861% | 53.911% | 0.8878 | 6.312% | 0.5931 |

Call 窗口的 stall 份额/请求份额约 `1.53`（独立 GeoMean passive `1.5335`、active `1.5349`），说明其 stall 相对于请求更集中；return 约 `0.85–0.86`、local 约 `0.89`。这些是给定 workload/population 的关联统计，不是具有相同其他条件的反事实比较。主动 arm 的空间形状与被动 arm 相近；call target 首行 miss rate 有小幅变化，但本轮数据不支持把 active 覆盖标签直接当成显著整体 stall 消除。

### 生命周期与预测标签：分别对 G / L 看证据

以下分母是各 scope 前8行的 stall cycles，不是全部 FEC，也不是各预测类别的全部请求。

| scope evidence | passive G | passive L | active G | active L |
|---|---:|---:|---:|---:|
| 目标有明确淘汰历史 | 99.836% | 99.857% | 99.837% | 99.856% |
| 复用距离 2048+ | 51.397% | 54.971% | 51.432% | 55.117% |
| 上一驻留仅 1 次 demand 使用 | 34.652% | 38.435% | 35.059% | 39.036% |
| 实际 prefetch late | —（monitor-only） | —（monitor-only） | 33.673% | 44.596% |
| 实际预取行已被淘汰 | —（monitor-only） | —（monitor-only） | 33.577% | 25.299% |
| prefetch lifecycle 未知 | 100.000% | 100.000% | 30.542% | 29.569% |

G/L 窗口内几乎所有 stall 周期都有明确 line 淘汰历史。这能把目标不驻留的直接条件与上游控制窗口关联起来；较长 reuse distance 与低驻留 demand uses 提供机制线索，但分开的 marginals 不能证明“低频→淘汰→分支切换→stall”的完整联合因果链。resident uses/reuse distance 使用所有真实物理 line demand，包含投机请求，且使用次数不是时间归一化的全局使用频率。

G 窗口中 anchor 的 `correct_successor` 标签占周期 `37.574% / 37.685%`；方向差异占 `38.543% / 38.757%`，目标差异占 `23.884% / 23.558%`。L 窗口中对应标签是 `58.543% / 57.829%`、`39.072% / 39.748%`、`2.385% / 2.424%`。因此大量窗口关联发生在正常预测成功的控制事件后，“控制流发生改变”与“预测错误”必须区分。派生证据 CSV 没有各预测类型请求分母，不能据这些周期份额推导每类型的 miss 风险。

active 的 late/evicted 只来自父分析已核验的真实 issue/arrival/use/eviction 链；未知仍单独保留。monitor-only 的 opportunity 不作为实际预取 coverage。本轮只凭派生 CSV 无法将生命周期证据再拆成 call 与 return，故不伪造这个拆分。`association_unknown=0` 仅代表动态路径关联完整，legacy `unknown_or_overlap` 根因不确定性仍在父 CSV/trace 中；窗口关联不替代 coarse root-cause 标签。旧约71%的指令窗口/strict redirect结果与本轮定义和分母不同，不能直接混用。

### 验证、命令与输出

新脚本通过 Python 编译检查，父派生验收、全部 counter 的 call+return=G、G=仅G+交集、L=仅L+交集、G+L−交集=并集、所有位置/N/evidence 闭合，以及 Aggregate=11 workload 加总均通过。四个 CSV 分别为 624、3328、936、38688 行；所有 GeoMean 使用完整 11 workload、保留零值、无分母处留空，未做额外归一化。输入 SHA256 分析前后相同；10 个 PNG 成功解码、10 个 PDF 签名有效，coverage 与位置 cost 图已目视检查。检查完毕后才归档到 `03_diagnostics`。

离线完成检查、分析/CSV 与绘图命令（后者一并生成 PNG/PDF；不用重新运行 gem5）：

```bash
python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_line.py
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_line.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out results/prefetch_reproduction/03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850 --n 8 --check-only
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_line.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out results/prefetch_reproduction/03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850 --n 8
```

- [实验记录](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/EXPERIMENT.md)
- [完整校验及输入 hashes](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-validation.json)
- [G/call/return/L：workload、N、Aggregate、GeoMean](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-by-workload.csv)
- [第1–32行：原始计数及位置 miss/stall](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-by-position.csv)
- [独占、交集、窗口外、未知和去重并集](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-overlap.csv)
- [G/L 及各关系的生命周期/预测证据](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-evidence.csv)

图表（每图都包含 11 workload、Aggregate、独立 GeoMean）：

- G/L/交集及 call/return breakdown：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-coverage-n8.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/scope-coverage-n8.pdf)
- Target 第1行 miss rate：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/target-first-line-miss-rate.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/target-first-line-miss-rate.pdf)
- passive：各位置 miss rate：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-miss-rate-passive.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-miss-rate-passive.pdf)
- passive：各位置 stall/line visit：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-cost-passive.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-cost-passive.pdf)
- passive：各位置占全部 stall 周期份额：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-share-passive.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-share-passive.pdf)
- passive：G/call/return/L 累积 N 曲线：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/n-coverage-passive.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/n-coverage-passive.pdf)
- active：各位置 miss rate：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-miss-rate-active.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-miss-rate-active.pdf)
- active：各位置 stall/line visit：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-cost-active.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-cost-active.pdf)
- active：各位置占全部 stall 周期份额：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-share-active.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/position-stall-share-active.pdf)
- active：G/call/return/L 累积 N 曲线：[PNG](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/n-coverage-active.png) / [PDF](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/n-coverage-active.pdf)

## fec-global-local-n248-20261003-133845：N=2/4/8 数据图与 FEC 原因证据

状态：**完成，离线分析，passive/active 各 11/11 输入**；开始 `2026-10-03T13:38:45+08:00`，完成 `2026-10-03T13:48:43.867641+08:00`。输出 [实验记录](03_diagnostics/fec-global-local-n248-20261003-133845/EXPERIMENT.md)，分类 `03_diagnostics`。复用已完成的 [v2 trace](03_diagnostics/fec-control-line-window-v2-20261002-222600/EXPERIMENT.md) 与 [G/L 分析](03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850/EXPERIMENT.md)，不重新模拟、不修改 instrumentation。父配置为 quick SimPoint 11 workload、BTB=8192、warmup=10M、measurement=100M、timeout=24000 秒、两个 arm 各 jobs=16；冻结 gem5.fast SHA256 `5a465e0e1320adfb2511bb8365f4f9f6db76642def85f6bbcd54dd580c628e23`。

### N=2、4、8 数据图与口径

每张图都包含 11 workload、按计数加总的 Aggregate、独立 GeoMean；上行为 passive，下行为 active，左列为 G/L/交集，右列为 call/return/local。统一纵坐标是占该 workload 全部 FEC stall cycles 的份额，N 是 target 后前 N 个动态 64-byte line segments。G 是最新执行的 call/return，L 是最新非 call/return taken control 或方向恢复，正常预测成功也计入；A→B→A 计三段，request retry 不重复。G 与 L 重叠，不能直接相加；GeoMean 分别计算每个比例，不做额外归一化。

- N=2：[PNG](03_diagnostics/fec-global-local-n248-20261003-133845/scope-coverage-n2.png) / [PDF](03_diagnostics/fec-global-local-n248-20261003-133845/scope-coverage-n2.pdf)
- N=4：[PNG](03_diagnostics/fec-global-local-n248-20261003-133845/scope-coverage-n4.png) / [PDF](03_diagnostics/fec-global-local-n248-20261003-133845/scope-coverage-n4.pdf)
- N=8：[PNG](03_diagnostics/fec-global-local-n248-20261003-133845/scope-coverage-n8.png) / [PDF](03_diagnostics/fec-global-local-n248-20261003-133845/scope-coverage-n8.pdf)

Aggregate 以下所有份额均按 stall 周期加总；call+return=G，G+L−交集=去重并集。

| arm | N | 全局 G | call | return | 局部 L | G∩L | 去重并集 |
|---|---:|---:|---:|---:|---:|---:|---:|
| passive | 2 | 56.842% | 39.037% | 17.805% | 45.032% | 8.139% | 93.735% |
| passive | 4 | 81.470% | 53.532% | 27.938% | 47.275% | 31.524% | 97.221% |
| passive | 8 | 92.967% | 60.153% | 32.814% | 47.818% | 42.820% | 97.966% |
| active | 2 | 56.533% | 38.836% | 17.697% | 45.116% | 7.976% | 93.673% |
| active | 4 | 80.992% | 53.465% | 27.527% | 47.347% | 31.208% | 97.131% |
| active | 8 | 92.664% | 60.183% | 32.481% | 47.861% | 42.631% | 97.894% |

**N=2 逐 workload**

| workload | passive G | passive L | passive G∩L | active G | active L | active G∩L |
|---|---:|---:|---:|---:|---:|---:|
| verilator | 9.390% | 30.421% | 1.510% | 9.040% | 30.227% | 1.499% |
| kafka.final | 59.499% | 47.370% | 11.151% | 60.482% | 46.402% | 10.741% |
| benchbase-tpcc2.no_security_features | 56.523% | 49.190% | 10.068% | 55.893% | 49.597% | 10.042% |
| tomcat.dacapo-new | 63.060% | 48.838% | 14.390% | 59.642% | 51.202% | 13.268% |
| benchbase-ycsb | 50.348% | 50.750% | 7.130% | 50.685% | 50.706% | 7.290% |
| benchbase-twitter | 56.321% | 44.829% | 6.372% | 55.934% | 44.922% | 6.824% |
| benchbase-voter | 49.683% | 44.553% | 5.922% | 48.635% | 48.452% | 6.413% |
| benchbase-smallbank | 57.978% | 46.510% | 7.690% | 57.780% | 46.288% | 7.441% |
| benchbase-tatp | 59.638% | 46.225% | 8.896% | 58.946% | 46.505% | 8.576% |
| benchbase-sibench | 59.251% | 45.599% | 8.174% | 59.296% | 45.365% | 8.093% |
| benchbase-noop | 64.149% | 42.730% | 9.712% | 64.281% | 42.195% | 9.338% |
| Aggregate | 56.842% | 45.032% | 8.139% | 56.533% | 45.116% | 7.976% |
| GeoMean | 48.740% | 44.830% | 7.385% | 48.201% | 45.228% | 7.334% |

**N=4 逐 workload**

| workload | passive G | passive L | passive G∩L | active G | active L | active G∩L |
|---|---:|---:|---:|---:|---:|---:|
| verilator | 12.634% | 35.258% | 4.303% | 12.359% | 35.269% | 4.390% |
| kafka.final | 83.134% | 48.076% | 33.538% | 83.567% | 46.943% | 31.681% |
| benchbase-tpcc2.no_security_features | 75.943% | 50.886% | 27.816% | 75.270% | 51.396% | 27.684% |
| tomcat.dacapo-new | 86.818% | 49.286% | 37.074% | 83.659% | 51.590% | 36.144% |
| benchbase-ycsb | 85.882% | 53.855% | 39.834% | 87.456% | 53.906% | 41.781% |
| benchbase-twitter | 89.159% | 47.518% | 36.960% | 88.581% | 47.523% | 36.502% |
| benchbase-voter | 82.501% | 51.421% | 36.255% | 81.818% | 54.185% | 37.415% |
| benchbase-smallbank | 81.543% | 48.412% | 30.464% | 81.440% | 48.263% | 30.303% |
| benchbase-tatp | 83.722% | 47.876% | 31.863% | 83.962% | 48.225% | 32.458% |
| benchbase-sibench | 85.823% | 47.310% | 33.682% | 84.390% | 47.290% | 32.383% |
| benchbase-noop | 86.435% | 44.286% | 30.949% | 85.987% | 43.718% | 29.940% |
| Aggregate | 81.470% | 47.275% | 31.524% | 80.992% | 47.347% | 31.208% |
| GeoMean | 70.727% | 47.405% | 27.921% | 70.216% | 47.735% | 27.770% |

**N=8 逐 workload**

| workload | passive G | passive L | passive G∩L | active G | active L | active G∩L |
|---|---:|---:|---:|---:|---:|---:|
| verilator | 16.385% | 40.884% | 7.932% | 16.176% | 41.396% | 8.090% |
| kafka.final | 94.519% | 48.400% | 43.166% | 95.484% | 47.342% | 43.035% |
| benchbase-tpcc2.no_security_features | 86.957% | 51.410% | 38.692% | 86.491% | 51.998% | 38.738% |
| tomcat.dacapo-new | 97.187% | 49.337% | 46.525% | 95.383% | 51.633% | 47.016% |
| benchbase-ycsb | 96.944% | 53.933% | 50.878% | 96.755% | 53.929% | 50.684% |
| benchbase-twitter | 97.610% | 47.758% | 45.368% | 97.637% | 47.854% | 45.491% |
| benchbase-voter | 96.493% | 53.687% | 50.182% | 96.299% | 55.485% | 51.787% |
| benchbase-smallbank | 94.321% | 48.685% | 43.014% | 94.227% | 48.537% | 42.772% |
| benchbase-tatp | 96.763% | 48.026% | 44.805% | 96.739% | 48.360% | 45.112% |
| benchbase-sibench | 97.789% | 47.543% | 45.344% | 97.452% | 47.526% | 44.991% |
| benchbase-noop | 96.632% | 44.385% | 41.017% | 96.425% | 43.810% | 40.235% |
| Aggregate | 92.967% | 47.818% | 42.820% | 92.664% | 47.861% | 42.631% |
| GeoMean | 81.336% | 48.413% | 38.243% | 81.061% | 48.733% | 38.357% |

窗口扩展的解释：passive 的 G 从 N2 `56.842%` 到 N8 `92.967%`，增加约 36.125 个百分点；L 从 `45.032%` 到 `47.818%`，只增加约 2.786 个百分点。交集从 `8.139%` 到 `42.820%`，增长约 34.681 个百分点；仅 G 约从 `48.703%` 到 `50.148%`，仅 L 从 `36.893%` 降到 `4.999%`。所以 G 的主要增量把原先更接近局部 target、离全局 target 稍远的同一批 stall 纳入两者重叠；窗口长度改变了关联类别，FEC 本身没有增加，也不能据此改变其根因。active 呈相同结构。verilator 的 G/L 比例仍不同于其他 workload，须保留逐 workload 结果。

### 当前能否得出 FEC stall 原因

**可以较明确描述直接取指阻塞条件及事件链；尚不能完成所有 FEC 的上游根因归因。** 本结论针对本实验捕获的 FEC：确认在正确路径使用并退休的 demand L1-I miss，同时存在 decode 缺少输入且 fetch 等待该取指响应的周期。并不涵盖所有可能的前端 bubble。

源语义复核：`src/cpu/o3/decode.cc` 在 decode Running/Idle、输入队列空且存在 `icacheStallRequest(tid)` 时通知请求级 probe；`FecLineMonitor::stall` 只计真实 observed miss；`retire` 要求请求 confirmed、无重复，并检查独立观察到的周期与 canonical miss 完全相同。父实验 22/22 request lifetime / FEC event/cycle 门禁均通过。当前数据能支持“取指 miss 的数据供给尚未完成时 decode 无输入”的已观测阻塞过程，而 G/L 只给出实际路径窗口关联。

全部 FEC stall 周期中，passive `99.828%`、active `99.829%` 的目标 line 有明确先前淘汰历史；对应 `148,241,966 / 148,133,497` 周期。它说明目标不驻留的直接条件主要伴随已发生的淘汰，不是将首次观测误称为 cold miss；它仍不说明淘汰本身的上游原因是 capacity、conflict、预取污染还是其他访问压力。

这次进一步使用父 `fec-control-line-by-reuse-distance.csv` 的联合维度，直接统计同一条 FEC/request 的 residency、reuse distance 和 resident uses；没有将三个边际概率相乘。严格机制模式为：**目标明确已淘汰 ∧ 两次真实 demand 之间经过至少 2048 条不同物理 line ∧ 上次驻留 demand 使用为 0 或 1 次**。后两项包含真实投机 demand，使用次数不是按时间归一化的执行频率。2048+ 是测得的复用足迹，不直接证明容量/冲突淘汰。

该联合模式占全部 stall 周期 passive `24.252%`（`36,013,815 cycles`）、active `24.541%`（`36,415,337 cycles`），独立 GeoMean 为 `7.324% / 7.351%`。其逐 workload 差异很大，不能将全部 FEC 统一归于“低频使用”。这也不表示其他周期都与使用频率无关：这里采用了明确的 ≤1 使用次数和 2048+ 距离阈值，其他使用/距离组合单独保留。

| workload | passive 明确淘汰周期份额 | active 明确淘汰周期份额 | passive 联合模式周期份额 | active 联合模式周期份额 |
|---|---:|---:|---:|---:|
| verilator | 99.954% | 99.953% | 67.308% | 68.564% |
| kafka.final | 98.826% | 98.853% | 6.992% | 6.873% |
| benchbase-tpcc2.no_security_features | 97.018% | 97.153% | 17.888% | 18.597% |
| tomcat.dacapo-new | 99.276% | 99.281% | 3.391% | 3.363% |
| benchbase-ycsb | 99.938% | 99.932% | 0.409% | 0.423% |
| benchbase-twitter | 99.950% | 99.940% | 0.418% | 0.388% |
| benchbase-voter | 99.141% | 99.146% | 1.041% | 1.059% |
| benchbase-smallbank | 99.970% | 99.972% | 27.445% | 27.429% |
| benchbase-tatp | 99.989% | 99.988% | 28.305% | 28.106% |
| benchbase-sibench | 99.997% | 99.997% | 31.168% | 31.877% |
| benchbase-noop | 99.997% | 99.997% | 26.465% | 26.887% |
| Aggregate | 99.828% | 99.829% | 24.252% | 24.541% |
| GeoMean | 99.456% | 99.470% | 7.324% | 7.351% |

其他联合类别也全部保留并闭合到原始 FEC/miss population。例如 passive 已淘汰且 reuse 2048+、驻留使用多于 1 次的周期占 `28.725%`；已淘汰、reuse 小于 2048 且使用 ≤1 占 `17.533%`；较短 reuse 且使用 >1 占 `29.272%`；淘汰但 reuse 未观测占 `0.045%`；无明确淘汰/其他历史占 `0.172%`。这些是生命周期/复用证据类别，不是六种根因。

N8 窗口外剩余 `2.034% / 2.106%` 的 stall 中，严格联合模式覆盖 `88.934% / 89.478%`，比全体高得多；这说明该模式尤其集中于窗口外的剩余部分，不应为了提升控制流 coverage 而排除它。全部 FEC 的联合物理 line 分布在 N2/N4/N8 下计数完全相同，只是 G/L 关联分组变动。

当前可以表述的结论：这些 FEC 与正确路径取指 miss、decode 缺输入、目标已被淘汰的证据链相关；绝大多数与靠近全局或局部控制 target 的动态路径窗口相关，call target 首行的 demand miss 更集中；部分 stall 同时具有长复用距离与低驻留使用次数。尚不能表述为“约98%的 FEC 根因是控制流”或“约100%的 FEC 根因是低频使用”。没有将 G/L 关联、ITLB miss、memory service、淘汰或 prefetch lifecycle 标签强行改成上游根因；父 trace 中 legacy unknown_or_overlap 仍保留。

若要进一步区分上游原因，需要逐 line 串联最后使用/填充、导致替换的访问或预取、实际控制 target、miss、refill 与 stall；分别识别容量压力、同 set 冲突和预取占用。对于已在请求级记录的链可继续离线核查；缺少替换来源或频率分母的部分，仍应保持未知，而不是据窗口覆盖率补全因果。

### 门禁、命令和产物

父实验 22/22 完成、66 个 DB integrity、目标 continuity 和独立 request counter 闭合均沿用已验收结果。新增 Python 编译检查、全部 scope/relation 与原始计数、Aggregate=sum11、独立 GeoMean、联合 evidence misses/events/cycles 闭合，以及跨 N 的全体联合 population 不变门禁均通过；3 PNG 解码和 3 PDF 签名检查通过，三张图全部目视检查。分析前后输入 hashes 未变。CSV 为 scope=312 行、overlap=468 行、joint evidence=2340 行。

不启动新 gem5，build/smoke 不适用。可复现离线检查、CSV 与图生成命令：

```bash
python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/plot_fec_global_local_n.py
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_fec_global_local_n.py --root results/prefetch_reproduction/03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850 --out results/prefetch_reproduction/03_diagnostics/fec-global-local-n248-20261003-133845 --n 2 4 8 --check-only
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_fec_global_local_n.py --root results/prefetch_reproduction/03_diagnostics/fec-global-local-line-analysis-v1-20261003-125850 --out results/prefetch_reproduction/03_diagnostics/fec-global-local-n248-20261003-133845 --n 2 4 8
```

- [实验配置与定义](03_diagnostics/fec-global-local-n248-20261003-133845/EXPERIMENT.md)
- [闭合及输入 hashes](03_diagnostics/fec-global-local-n248-20261003-133845/validation.json)
- [G/call/return/L 原始数及比例](03_diagnostics/fec-global-local-n248-20261003-133845/scope-by-workload-n248.csv)
- [独占/交集/窗口外/未知/并集](03_diagnostics/fec-global-local-n248-20261003-133845/scope-overlap-n248.csv)
- [逐 workload 联合生命周期 evidence](03_diagnostics/fec-global-local-n248-20261003-133845/scope-joint-evidence.csv)


<!-- active-seven-key:pdip-trigger-online-two-batch-v1-20261005-133958:start -->
## 已拒绝：pdip-trigger-online-two-batch-v1-20261005-133958

- 原因：FDIP 对象无 enabled 参数，首轮 config validator 错误要求该字段，导致 noop 完成后验证拒绝并停止其余配置；Sibench 被停止，formal 未启动。非性能结果，全部旧输出排除。
- 拒绝时间：2026-10-05T13:59:10.453354+08:00；相关 runner/gem5 进程已清零。按项目规范删除本 rejected 实验全部 artifacts。
- 修复：按实际 FetchDirectedPrefetcher 类型与配置验证；请求跟踪加地址索引避免逐访问扫描全部生命周期。替代实验：`pdip-trigger-online-two-batch-v1-20261005-135910`，重新 build/freeze/8次 smoke 后才允许 formal。
<!-- active-seven-key:pdip-trigger-online-two-batch-v1-20261005-133958:end -->


<!-- active-seven-key:pdip-trigger-online-two-batch-v1-20261005-135910:start -->
## 已暂停：统一 baseline 与两批 trigger 在线测试（pdip-trigger-online-two-batch-v1-20261005-135910）

- 状态：paused_by_user；新 binary SHA256 `b83c1b8612a987f77c9156bb98f6799fa4e4c1bb19d4a6cb24d90b6114841ac4`；先验回归通过，替代已拒绝的首轮验证。代码提交 `3beeeb18b1`，8/8 smoke及11项回归通过；正式后台启动baseline/T0C，不发布部分speedup/GeoMean。
- baseline=T0/unified-trigger，FDIP+PDIP512x8/tag10/train25%/BTB8192，四项扩展关闭；七配置77 runs，顺序baseline+T0C、T1a+T1b、T1+T2、T3，--jobs16/配置，timeout24000，10M+100M，原11点清单冻结。
- [实验记录](06_running/pdip-trigger-online-two-batch-v1-20261005-135910/EXPERIMENT.md)、[输入清单](06_running/pdip-trigger-online-two-batch-v1-20261005-135910/quick-points.csv)、[provenance](06_running/pdip-trigger-online-two-batch-v1-20261005-135910/provenance.json)。指标来自measurement-core PDIP以及core1的最后stats block；请求/window闭合及真实config必须全部通过。
- 后台smoke：`sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-batch-v1-20261005-135910/launch-smoke.sh`；后台formal：`sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-batch-v1-20261005-135910/launch-formal.sh`；各自重定向独立launch.log并记录PID。完成检查、CSV及PNG/PDF：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-batch-v1-20261005-135910/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_intervention.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-batch-v1-20261005-135910/formal --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-batch-v1-20261005-135910/analysis --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-trigger-online-two-batch-v1-20261005-135910/quick-points.csv`。
- 第一批44 runs结束只报告进度和逐workload原始数据；77/77含完成marker、stats/config/command非空、统计闭合及无runner/gem5残留后自动归档03_diagnostics、更新本条并登记可复用baseline版本。

- 用户停止（2026-10-05T15:26:26.582214+08:00）：要求总共两轮。已停止此实验所有调度器/runner/gem5，残留0；完成标记16/77，全部已有输出保留，不发布部分归一化结果，未登记可复用baseline。无自动重启。
<!-- active-seven-key:pdip-trigger-online-two-batch-v1-20261005-135910:end -->


<!-- active-seven-key:pdip-trigger-online-two-rounds-v2-20261005-154535:start -->
## 已完成：统一 baseline 与两批 trigger 在线测试（pdip-trigger-online-two-rounds-v2-20261005-154535）

- 结束时间：2026-10-05T20:33:20.414080+08:00；formal **77/77**、smoke **8/8**；所有 marker、实际配置、measurement block、统计闭合及无残留进程验收通过。失败/重试：0/0。
- baseline = FDIP+PDIP `unified-trigger`（T0），定义版本 `fdip-pdip-unified-trigger-v1`；历史旧 baseline 未混入。[baseline 版本登记](01_baseline/registry/pdip-trigger-online-two-rounds-v2-20261005-154535.json)。
- [实验记录](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/EXPERIMENT.md)、[逐 workload 指标](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-per-workload.csv)、[speedup CSV](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-comparison.csv)、[准确率/及时率/未决比例](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-outcomes.csv)、[table pressure](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-table-pressure.csv)、[原始计数总和](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-counter-totals.csv)。
- 图：[speedup](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-speedup.png)、[准确率/及时率](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-accuracy-timeliness.png)、[FEC stall](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-fec-stall.png)、[table pressure](03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/analysis/active-seven-key-table-pressure.png)；全部另存 PDF。
- 准确率=(timely+late)/accepted 属于窗口内观测，与期末未决比例一起读；分母为零为 N/A。pfUseful/pfIssued 是辅助指标。其他关闭只允许明确的 invalidation 或 no-allocation 原因。context 标签与计数变化不能独立证明因果。
- speedup=(IPC配置/IPCbaseline−1)×100%；GeoMean 从未舍入指令数/cycle ratio 计算；原始事件/cycle 仅加总。

| workload | baseline IPC | T0C speedup % | T1a % | T1b % | T1 % | T2 % | T3 % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 0.962929 | -0.149 | -0.087 | 0.053 | 0.055 | 0.145 | 0.074 |
| kafka.final | 0.730906 | -4.408 | -4.312 | -4.385 | 1.671 | -2.258 | 0.043 |
| benchbase-tpcc2.no_security_features | 0.820038 | -2.840 | 0.039 | -1.028 | -1.364 | 3.112 | -2.005 |
| tomcat.dacapo-new | 0.802586 | -0.432 | 0.195 | -0.830 | -0.350 | -1.107 | -0.389 |
| benchbase-ycsb | 0.788377 | 1.297 | 3.051 | 2.320 | 2.762 | -0.418 | 3.236 |
| benchbase-twitter | 0.741421 | 1.283 | -0.960 | -0.920 | 0.317 | 0.810 | -0.243 |
| benchbase-voter | 0.604272 | 1.601 | 2.496 | 2.720 | 0.895 | 0.941 | 2.962 |
| benchbase-smallbank | 0.364894 | 0.236 | 0.031 | -0.819 | -1.352 | -2.257 | -2.211 |
| benchbase-tatp | 0.392812 | 0.988 | 0.779 | 1.237 | 0.713 | -0.480 | -0.337 |
| benchbase-sibench | 0.419597 | -0.975 | -1.241 | -1.530 | -2.292 | -3.633 | -0.875 |
| benchbase-noop | 0.359289 | -0.077 | 0.217 | -0.652 | -0.398 | -2.782 | -2.692 |
| GeoMean | — | -0.332 | 0.002 | -0.366 | 0.050 | -0.738 | -0.238 |

<!-- active-seven-key:pdip-trigger-online-two-rounds-v2-20261005-154535:end -->

<!-- fec-btb-bim:fec-btb-bim-setup-v1-20261006-224833:begin -->
## 已完成：FEC 行 BTB+BIM 设置（fec-btb-bim-setup-v1-20261006-224833）

- 范围：TAGE/TAGE_SC_L fallback、真实主 BTB 优先级、metadata 回归、unsupported 拒绝及 benchbase-noop SID0 短 FS smoke（100K/500K，jobs1，timeout3600）。6/6 模拟器验证、19/19 验收测试通过。正式 11-workload 矩阵未启动。
- 结构：FEC base/mask 行包含分支 metadata 和 cond BIM 索引及 prediction/hysteresis 位；无别名 2-bit 侧表由已提交实际方向在线训练。BIM 输入接入 TAGE/alternate/SC/loop 完整流程；正常 BTB 命中不消费侧 BIM，正常 BIM 存储不被预热写入覆盖。
- 输出：[EXPERIMENT.md](06_running/fec-btb-bim-setup-v1-20261006-224833/EXPERIMENT.md)，[validation JSON](06_running/fec-btb-bim-setup-v1-20261006-224833/validation-summary.json)，[BTB+BIM bundles CSV](06_running/fec-btb-bim-setup-v1-20261006-224833/fec-btb-bim-bundles.csv)，[状态 CSV](06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status.csv)，[状态 PNG](06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status.png)，[状态 PDF](06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status.pdf)。
- 验收：FS 标记 end of SimPoint interval，提交指令500002；实际实例 board.processor.cores1.core.branchPred.idealFecBtb；schema3、SQLite integrity、全部 metadata/BIM 闭合及配置检查通过；metadataMismatch=0、bimUnsupported=0、unresolvedMetadataHits=0，无 owned 进程。结束时间：2026-10-06T23:19:10+08:00。

| Workload | BIM snapshot | BIM consumed | Cold | Trained | BIM taken | BIM NT | Commit updates | Final != BIM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| benchbase-noop SID0 smoke | 275746 | 21346 | 2800 | 18546 | 1076 | 20270 | 209384 | 1460 |

- 解释：证明在线 FEC 行 BTB+BIM 数据及训练/消费链路有效；最终预测器可选择不同于 BIM 的方向。1474 条最新 selection snapshot 可审查，其中844条 cond；后续 commit 状态看 training/consumption 表。此为设置验收，无 IPC 增长、speedup、GeoMean 或因果性能结论。
- 失败/重试：build 初次冲突及 source snapshot 缺 util 已在 build 前修复；tick0 无统计只算功能诊断；验收测试复制 DB 漏 WAL 改用 SQLite backup。正式仿真代码/统计未在 smoke 后更改。

```sh
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/validate_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/benchbase-noop/pdip/simpoint-0 --output /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/benchbase-noop/pdip/simpoint-0/bim-validation.json
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/export_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/benchbase-noop/pdip/simpoint-0 --csv /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fec-btb-bim-bundles.csv --latest
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/plot_fec_btb_bim_validation.py --summary /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-summary.json --csv /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status.csv --figure /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status
```

- Launch 命令为原始记录；已完成目录不得重复启动，应使用新实验 ID。性能分析暂不适用，图为设置验收状态图。保留原始路径以保持冻结 binary/config/argv 可解析。
<!-- fec-btb-bim:fec-btb-bim-setup-v1-20261006-224833:end -->

<!-- fec-btb-bim-formal:ideal-fec-btb-bim-v1-20261006-233111:begin -->
## 运行中：FEC BTB+BIM 正式11-workload组（ideal-fec-btb-bim-v1-20261006-233111）

- 类别：04_btb_fec_btb；运行输出：[EXPERIMENT.md](06_running/ideal-fec-btb-bim-v1-20261006-233111/EXPERIMENT.md)。
- 用户已授权仅新 ideal BTB+BIM 一组；11个固定workload/SimPoint，10M warmup/100M measurement，jobs11，timeout86400秒，admission_scope=experiment，不等待其他实验。
- 配置：FDIP+PDIP unified-trigger512x8/tag10/train25%，BTB8192，2bases/4mask；两个ideal开关；TAGE_SC_L_64KB。
- Binary SHA256：05593d3e681fa7b0560ac85998c212254e989ce900e70a77503969caebc753a9；冻结独立build，same-binary BIM smoke1/1、directed6/6、acceptance19/19已通过。
- 指标：实际生成core/PDIP实例的cycles、IPC、FEC stall cycles、L1-I demand misses；全部metadata/BIM stats与schema3 SQL闭合。
- 启动：2026-10-06T23:39:57+08:00，runner PID 1080508；当前0/11完成；完成需11/11 end of SimPoint interval、完整stats/实际配置/SQLite闭合及无owned进程。失败停止本组并保留证据。
- 大体积原始任务数据放在/home/gb515897968/gem5-experiment-artifacts/ideal-fec-btb-bim-v1-20261006-233111，从标准实验路径的workload symlink访问；manifest/命令使用原输出路径。
- Launch：nohup bash /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/launch.sh > /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/runner.log 2>&1 &；check/CSV/plot：frozen runner的validate/raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111；完整命令和source fields见EXPERIMENT。
- 当前baseline binary不同，不发布对旧baseline的speedup/IPC增幅/GeoMean；本组测实际原始性能，不重跑baseline。
- 启动核对：2026-10-06T23:41:20+08:00，11/11任务活跃、queued0、completed0/11；实际配置INI+JSON全部通过，两个ideal开关均在目标core开启，无启动fatal。证据：[launch-validation.json](06_running/ideal-fec-btb-bim-v1-20261006-233111/launch-validation.json)。
<!-- fec-btb-bim-formal:ideal-fec-btb-bim-v1-20261006-233111:end -->

<!-- crft-oldbinary:crft-oldbinary-provenance-20261007-1905:begin -->
## 已完成：CRFT 旧 0.51 binary 复现（crft-oldbinary-provenance-20261007-1905）

- 类别：03_diagnostics；1/1 TPCC2 SID2，1M warmup + 1M measurement；使用保存 binary SHA256 `504f1158f3136c014111c642bb0918152edb7caf0cf39d9d41cff33e5a167c38`，不重建主工作区。
- 结果：IPC=0.518642，instructions=1,000,001，cycles=1,928,116，L1I demand misses=22,723；CRFT accepted/useful=13,661/2,083，FDIP accepted/useful=99,991/46,758。与历史原始测量块和 CSV 精确一致；此前认为 raw stats/CSV 不一致是误选 warmup 块，已纠正。
- 门禁：exit0，两项 completion marker、实际 core1 配置、CRFT miss/lookup/translation/request/wrapper closures 全部通过；无 SQLite，无 owned 残留进程。结束时间 2026-10-07T19:13:59+08:00。
- Binary 反汇编显示实际没有 FDIP/UDP 重复注册 guard，而 provenance commit 包含这些 guard；历史源码记录不能代表实际编译内容。该结果是旧 binary 复现，不是修复后 CRFT-vs-PDIP 的归一化基准。
- 证据：[EXPERIMENT.md](03_diagnostics/crft-oldbinary-provenance-20261007-1905/EXPERIMENT.md)、[CSV](03_diagnostics/crft-oldbinary-provenance-20261007-1905/analysis/crft-fdip.csv)、[PNG](03_diagnostics/crft-oldbinary-provenance-20261007-1905/analysis/crft-fdip.png)、[validation](03_diagnostics/crft-oldbinary-provenance-20261007-1905/analysis/validation.json)。launch 完整命令、completion、CSV/figure 命令保存在 EXPERIMENT.md；单一 workload，concurrency1，不适用矩阵 jobs16。
<!-- crft-oldbinary:crft-oldbinary-provenance-20261007-1905:end -->

<!-- crft-listener:crft-fdip-listener-ablation-20261007-1950:begin -->
## 已完成：FDIP listener guard 单变量对照（crft-fdip-listener-ablation-20261007-1950）

- 目的：判断当前恢复旧 CRFT key 后的 IPC=0.387751 与旧 IPC=0.518642 差异是否由 FDIP 注册行为引起；主源码不作回退。
- 隔离 f5d78b6b9c+冻结 source patch 构建；guard-on SHA256 `0a6e73682829a2998036a0f7ba1f3eba918dc5945d834f9d7228742a4e2266b0`；guard-off SHA256 `f8ec8dd0589e3a85a67a4936677a60fa5b3b52521fb8a1aa30ef3803cdcd72ad`，只撤掉 FDIP `regProbeListeners()` 的早退保护。两 arm 使用同一份冻结外部 config、workload/checkpoint；CRFT key=(callPc,regionBase)，PHR 不参与。
- 100K smoke 2/2 通过；正式 1M+1M 2/2 通过，exit0，两个 `end of SimPoint interval`，实际 config 功能字段一致，analyzer closures 通过，无残留 owned 进程。无 SQLite，不复用旧 PDIP baseline，不发布 aggregate/GeoMean。
- Guard-on 精确匹配回退版：IPC=0.387751，cycles=2,578,985，L1I misses=15,737，CRFT accepted/useful=4,697/441，FDIP accepted/useful=69,900/24,098，user instructions=944,740（94.47%）。Guard-off 精确匹配历史 0.51：IPC=0.518642，cycles=1,928,116，L1I misses=22,723，CRFT accepted/useful=13,661/2,083，FDIP accepted/useful=99,991/46,758，user instructions=551,509（55.15%）。comparison analyzer 两组 numeric metrics 均 zero differences。
- 解释边界：仅撤掉 FDIP `regProbeListeners()` guard 就能恢复历史 binary 的全部测量数据，说明性能差距来自重复 FTQ listener 注册造成的额外 FDIP 回调/供给及后续时序变化；它是旧 binary 的注册 bug 行为，不是 CRFT `(callPc,regionBase)` key 的架构退化。当前 canonical 源码保留幂等保护；旧行为只在隔离 binary 中复现。
- 记录：[EXPERIMENT.md](03_diagnostics/crft-fdip-listener-ablation-20261007-1950/EXPERIMENT.md)；comparison：[CSV](03_diagnostics/crft-fdip-listener-ablation-20261007-1950/analysis/comparison/comparison.csv)、[PNG](03_diagnostics/crft-fdip-listener-ablation-20261007-1950/analysis/comparison/comparison.png)、[validation](03_diagnostics/crft-fdip-listener-ablation-20261007-1950/analysis/comparison/comparison-validation.json)；launch/completion/analyzer/figure 完整命令在记录中。
<!-- crft-listener:crft-fdip-listener-ablation-20261007-1950:end -->

<!-- crft-shared-fdip:crft-pdip-shared-fdip-restore-20261007-2025:begin -->
## 已完成：恢复历史 FDIP 行为并核对 PDIP 使用方式（crft-pdip-shared-fdip-restore-20261007-2025）

- 用户授权恢复旧行为，并要求 CRFT 与 PDIP 一致使用预取；共享 FDIP 恢复历史 FTQ probe 重复注册，Base cache probes、PDIP/CRFT 状态回调仍各注册一次。最终主配置保留历史 `[CRFT,FDIP]` 以精确恢复0.51；`[FDIP,CRFT]` 换序只作为诊断arm，不能混同为历史恢复。
- 主 binary 重建通过并冻结，SHA256 `f62fcf7fe2c741f07d2ee4c9ee9c8db22fcaa405ff87c3c887f5b51711818f41`；同 binary 三 arm：历史 `[CRFT,FDIP]` 复现、对齐 `[FDIP,CRFT]`、canonical `[FDIP,PDIP]`。TPCC2 SID2，每 arm 100K smoke 和1M+1M，concurrency1，timeout24000。
- 3/3 smoke和3/3 formal通过，均exit0/end of SimPoint interval，最终stats/config非空，CRFT miss/lookup/translation、PDIP FTQ一对一/request identity、cache requestor和Multi闭合通过。FDIP功能参数跨arm一致，无SQLite，无owned残留进程，无旧baseline混用。结束时间2026-10-07T20:38:16+08:00。
- TPCC2 SID2 per-arm：恢复旧CRFT IPC=0.518642/cycles=1,928,116/CRFT accepted,useful=13,661,2,083/FDIP accepted,useful=99,991,46,758/user instructions=551,509；canonical PDIP IPC=0.529218/cycles=1,889,580/PDIP accepted,useful=5,026,2,772/FDIP accepted,useful=97,097,48,100/user instructions=548,499；换序诊断CRFT IPC=0.360315/cycles=2,775,352/CRFT accepted,useful=4,615,421/FDIP accepted,useful=66,515,23,198/user instructions=944,089。旧CRFT和PDIP均在新同binary上精确复现；短全系统窗口指令构成依赖时序，不解释为稳定架构speedup，不注册baseline版本或GeoMean。
- 记录：[EXPERIMENT.md](03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/EXPERIMENT.md)、[CSV](03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/analysis/comparison.csv)、[PNG](03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/analysis/comparison.png)、[validation](03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/analysis/validation.json)。launch：`for arm in legacy-crft crft pdip; do bash results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/launch.sh "$arm" formal || exit; done`（归档结果脚本拒绝覆盖，重新启动必须新ID/目录）；completion：`rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log`；CSV/PNG/PDF：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025`。
- 合理性边界：与PDIP保持相同FDIP路径、参数、Multi仲裁和cache/MSHR接收通路合理；轮询起点和probe回调顺序作为额外变量保留历史配置。初始化造成重复FTQ回调只是历史兼容行为，不是两个硬件请求端口或有效吞吐模型。另记录已有 `fdp.hh operator==(const int&)` 地址窄化问题，未在本次恢复中修改或作性能归因。
<!-- crft-shared-fdip:crft-pdip-shared-fdip-restore-20261007-2025:end -->

<!-- pdip-buffered-refill-final-smoke-20261011-2256:begin -->
## 已完成：PDIP buf trigger 按本次 refill latency 选择（实现验证）

- 类别：05_smoke_setup；[EXPERIMENT.md](05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/EXPERIMENT.md)。正式矩阵未启动，本条只报告短测试。
- 选择时机：`notifyFill()` 关联当前 demand miss 后，以 `refillTick - missTick` 作为本次需要的 lead；选择最新的 timely snapshot，无 timely 时选择最早的 pre-miss snapshot。兼容的固定 service-latency 参数不参与算法。同一 miss 只执行一次选择。
- Build/静态检查通过；实际 binary SHA256 `5661bb6e6a688ae10ba9368f809ead32ba8d51d2ee9dce80647fee35c2aec757`。选择 helper 的 9/9 边界测试通过，覆盖不同 refill latency 选择不同 trigger、exact boundary、fallback、无证据、候选过滤及 Tick 边界。
- functional compression 10K 指令，buffer-on/off 两臂，jobs1，timeout120，2/2 exit0、唯一 `end of short instruction test`、失败/重试0、owned残留进程0。配置及统计实例为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`，unified-trigger、512x8/tag10/train25%/BTB8192，inactive-core计数0。

| workload / arm | observed | selected | timely | fallback | no eligible | squashed | lead samples |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| compression / buffer-on | 17497 | 14 | 14 | 0 | 4 | 4086 | 14 |
| compression / buffer-off | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

- `timely + fallback = selected = histogram samples = numeric bin sum` 闭合。开启时13个 timely 选择的 lead 小于40 cycles，故不可用固定40-cycle阈值重算当前及时率。当前smoke的fallback为0，fallback正确性由同一个helper的单元测试覆盖。候选范围是refill回调时仍在有界history中的记录。
- [逐arm CSV](05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/analysis/per-workload.csv)、[validation.json](05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/analysis/validation.json)、[PNG](05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/analysis/selection-smoke.png)、[PDF](05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/analysis/selection-smoke.pdf)。仅报告counter/wiring，无IPC speedup、GeoMean、coverage或因果收益结论。
- 正式analyzer默认按measured-refill读运行时timely计数；历史数据显式使用`--trigger-latency-mode historical-fixed-40`，不能从兼容config字段推断算法。历史11/11只读复核通过，原产物保持不变。

从仓库根目录运行；重跑smoke应另选新的06_running ID/目录，下面两条保留原始启动argv：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-final-smoke-20261011-2256/buffer-on --force
python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-final-smoke-20261011-2256/buffer-off --force
rg -n 'end of short instruction test|fatal:|panic:|Traceback' results/prefetch_reproduction/05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/buffer-*/compression/pdip/simpoint-0/gem5.log
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root results/prefetch_reproduction/05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256 --out /tmp/pdip-buffered-refill-final-smoke-recheck-20261011
```

最后一条同时生成验证JSON、CSV与PNG/PDF；输出目录已存在时另选路径。正式实验由用户执行wrapper，须同binary重测既定T0与buffer-on，不复用旧binary的baseline。
<!-- pdip-buffered-refill-final-smoke-20261011-2256:end -->


<!-- pdip-buffered-refill-pair-v1-20261011-233254:start -->
### 已完成：PDIP 按本次 refill latency 的 buffer-on 与 baseline T0 对照

- 类别：03_diagnostics；[完整实验目录](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/)。两臂 22/22 任务 exit0、唯一 warmup/SimPoint 完成标记、实际 config、10M/100M ROI、V2 请求生命周期、requestor/Multi/children、queue/refill/inflight/lookup 和 buffer histogram 闭合通过；无 SQL 输出，无 owned launcher/runner/gem5 残留；失败0、重试0。T0 用户启动于 `2026-10-12T09:10:25+08:00`，最后任务结束 `11:40:15+08:00`；buffer-on 用户启动于 `12:33:31+08:00`，wrapper 正常结束于 `15:03:42+08:00`。
- 对照：T0 为 FDIP+PDIP unified-trigger、512 sets × 8 ways、10-bit tag、25% training、BTB8192，关闭 buf trigger；buffer-on 只开启6-entry history training，按每个 miss 的实际 `refillTick-missTick` 选择。完整config除buffer开关和readfile输出路径一致，readfile内容一致；source-relative、dictionary、timely-trigger、FEC-BTB/oracle/victim-BTB均关闭。相同binary SHA256 `5661bb6e6a688ae10ba9368f809ead32ba8d51d2ee9dce80647fee35c2aec757`，相同冻结配置、runner、11个quick workload/SID及70个外部输入身份。
- 分析版本：`pdip-buffered-refill-pair-analysis-v2-20261012-1600`，新分析定义单独输出至 `analysis-v2-20261012-1600`，原冻结分析器与旧输出保留。原门禁中的两项改为有证据的恢复规则：T0 supervisor仍为orphaned，exit_code/ended_at缺失；不伪造wrapper exit0，使用全部11项per-task退出、标记、scope和统计证据恢复测量完成。跨cohort legacy fills=acceptedRefills等式改为同cohort `pdipAcceptedRefills=prefetchMetricsV2.fillSamples`；legacy差值须在warmup末inflight范围内。Sibench T0差值2与warmup末inflight2一致，其余21项差值0。该修改不改变simulator/statistic/binary/measurement，不将本次数据登记为reusable baseline。
- 验证：新版脚本py_compile通过，22/22全数据验收通过；缺失任务、失败supervisor、buffer-on未完成3个反例均拒绝且不创建比较输出；归档后22/22重跑验收通过，三个CSV与归档前逐字节相同；[搬迁验证](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/archived-path-validation.json)。逐项与文件hash证据见[validation.json](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/validation.json)、[完成恢复依据](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/completion-reconciliation.json)、[反例验收](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/negative-gate-validation.json)。

**结果：IPC GeoMean −0.1554%；6/11 workload提升，5/11下降。准确率7/11上升、4/11下降；及时率2/11上升、9/11下降。此次未观察到整体性能收益。**

指标仅使用 measurement core1 PDIP实例 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` 的最终measurement block。Accuracy=`(timelyUseful+lateUseful)/accepted`；timelyRate=`timelyUseful/(timelyUseful+lateUseful)`；IPC=`core1 commitStats0.numInsts/numCycles`。及时率分母为有用预取，不能替代及时有用数量或trigger选择timely比例。

| workload / SID | accuracy T0 → on | Δ accuracy (pp) | timely T0 → on | Δ timely (pp) | IPC T0 → on | IPC变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator / 0 | 68.741% → 69.336% | +0.595 | 77.329% → 75.196% | -2.133 | 0.962929 → 0.961146 | -0.185% |
| kafka / 2 | 48.852% → 39.179% | -9.673 | 87.694% → 88.216% | +0.521 | 0.730906 → 0.700038 | -4.223% |
| tpcc2 / 2 | 37.743% → 37.355% | -0.388 | 88.023% → 87.047% | -0.976 | 0.820038 → 0.799698 | -2.480% |
| tomcat / 1 | 58.081% → 50.013% | -8.068 | 86.374% → 83.194% | -3.180 | 0.802586 → 0.796133 | -0.804% |
| ycsb / 3 | 87.067% → 87.484% | +0.417 | 75.210% → 74.546% | -0.665 | 0.788377 → 0.805261 | +2.142% |
| twitter / 3 | 86.906% → 85.727% | -1.178 | 83.130% → 82.085% | -1.044 | 0.741421 → 0.746696 | +0.711% |
| voter / 3 | 87.881% → 88.408% | +0.527 | 84.671% → 80.804% | -3.867 | 0.604272 → 0.608984 | +0.780% |
| smallbank / 1 | 62.717% → 63.340% | +0.623 | 78.069% → 77.359% | -0.710 | 0.364894 → 0.366017 | +0.308% |
| tatp / 0 | 66.818% → 67.238% | +0.420 | 79.932% → 79.221% | -0.711 | 0.392812 → 0.398145 | +1.358% |
| sibench / 0 | 66.430% → 67.127% | +0.698 | 78.355% → 79.059% | +0.704 | 0.419597 → 0.424585 | +1.189% |
| noop / 0 | 65.829% → 66.384% | +0.555 | 75.378% → 74.898% | -0.480 | 0.359289 → 0.358094 | -0.333% |
| GeoMean | — | — | — | — | normalized ratio 0.998446 | -0.1554% |

按raw请求计数求和后计算（不是workload百分比平均，也不是GeoMean）：

| metric | T0 | buffer-on |
| --- | ---: | ---: |
| accepted | 9,898,382 | 9,983,270 |
| timelyUseful | 5,264,384 | 5,247,289 |
| lateUseful | 1,386,690 | 1,436,263 |
| unused | 3,247,141 | 3,299,538 |
| otherClosed | 0 | 0 |
| unknown | 0 | 0 |
| pending | 167 | 180 |
| trainingEvents | 397,281 | 392,464 |
| accuracy_pct | 67.193547% | 66.947523% |
| timely_rate_pct | 79.150886% | 78.510484% |

汇总accuracy 67.193547% → 66.947523%（−0.246024pp）；timelyRate 79.150886% → 78.510484%（−0.640402pp）。Unknown=0；pending分别167和180，仍保留在accepted分母内。所有逐workload原始计数及生命周期分母见[raw-counts.csv](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/raw-counts.csv)。

Kafka IPC−4.223%、accuracy−9.673pp，同时accepted 206934→284102、unused 105825→172772；有用请求增加幅度小于请求规模增加。Tomcat accuracy−8.068pp，unused 59855→84706。YCSB IPC+2.142%、TATP+1.358%、Sibench+1.189%。这些是关联观测；不能仅据这些计数把IPC变化归因于污染、带宽、分支行为或某个trigger样本，尚缺事件级因果证据。

buffer选择本身：按raw事件求和，selected=7,719,001、timely=5,924,967、fallback=1,794,034，timely/selected=76.7582%。NoEligibleHistory=5,656,472，占已计数的selected+noEligible事件42.2899%；它说明许多选择事件没有可用候选。此比例不代表所有refill或最终训练；selected发生在refill、trainingEvents另有correct-path/FEC/cost/probability等筛选。候选受refill时仍保留的6项history约束，不能把该策略理解成能访问已淘汰的过去trigger。

| workload / SID | selected | timely | fallback | noEligible | timely/selected | noEligible/(selected+noEligible) | trainingEvents |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator / 0 | 471,592 | 410,119 | 61,473 | 86,625 | 86.965% | 15.518% | 12,495 |
| kafka / 2 | 222,853 | 160,324 | 62,529 | 158,267 | 71.942% | 41.527% | 6,038 |
| tpcc2 / 2 | 175,133 | 138,034 | 37,099 | 125,516 | 78.817% | 41.748% | 13,338 |
| tomcat / 1 | 129,910 | 91,289 | 38,621 | 107,604 | 70.271% | 45.304% | 4,241 |
| ycsb / 3 | 532,216 | 413,701 | 118,515 | 362,210 | 77.732% | 40.496% | 21,824 |
| twitter / 3 | 510,961 | 398,496 | 112,465 | 361,500 | 77.990% | 41.435% | 18,752 |
| voter / 3 | 628,188 | 493,557 | 134,631 | 334,639 | 78.568% | 34.756% | 17,528 |
| smallbank / 1 | 1,428,738 | 1,066,720 | 362,018 | 1,237,767 | 74.662% | 46.419% | 90,611 |
| tatp / 0 | 1,326,559 | 1,010,722 | 315,837 | 1,048,481 | 76.191% | 44.146% | 68,478 |
| sibench / 0 | 1,451,125 | 1,112,070 | 339,055 | 1,106,275 | 76.635% | 43.258% | 69,367 |
| noop / 0 | 841,726 | 629,935 | 211,791 | 727,588 | 74.838% | 46.363% | 69,792 |

[逐workload比较CSV](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/per-workload.csv)、[buffer事件CSV](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/buffer-selection.csv)、[比较图PNG](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/pdip-comparison.png)、[PDF](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600/pdip-comparison.pdf)。只有IPC normalized ratios用GeoMean。范围为11个选定SimPoint，每workload一个代表点，未做多seed重复或全SimPoint加权；不代表online77矩阵或所有负载的结论。

命令从 `/data1/GB/gem5` 执行。实际用户启动wrapper命令保留于归档目录的两臂 `launch-command.sh` 和 `EXPERIMENT.md`，其中06_running路径是实际运行时原路径，属于历史记录。不要向现有结果目录重新发起run。SQL关闭，SQLite integrity不适用。

```bash
PDIP_RUN=results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254
util/prefetch_reproduction/run_experiment.sh status --out "$PDIP_RUN/t0"
util/prefetch_reproduction/run_experiment.sh status --out "$PDIP_RUN/buffer-on"
# 完成检查、分析CSV、图PNG/PDF和恢复依据一次生成；每次使用新输出目录
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_refill_pair_v2.py \
  --root "$PDIP_RUN" --out /tmp/pdip-buffered-refill-pair-analysis-v2-recheck-20261012 \
  --analysis-id pdip-buffered-refill-pair-analysis-v2-recheck-20261012
```


**架构与数据诊断（2026-10-12，本次22/22既有数据，不新增模拟）：**

冻结source commit `cb16ed33417ddac06c6c26e6a60bbefa27df58fd` 加 `source/working-source.patch` 已重构检查；当前相同行号的pdip selector/train/issue逻辑一致。本诊断不改模拟器。buf是在refill后改将来训练key，不是当前miss的即时加速：FTQ插入写入snapshot并query；demand miss记录missTick；refill记录refillTick并选择；commit确认correct-path/FEC，decode stall>highCostCycles、backend empty gate和25%采样后训练；未来FTQ query发出target。

1. **候选保留不足是明确架构限制。** `notifyFTQInsert` 每次push一次，超过6项pop_front，readyTick为FTQ插入时间，而不是6个不同branch。refill才选择且不保留miss时的候选集。若L=refill−miss、trigger<=miss−L，那么refill−trigger>=2L；至少保留2L时间跨度才可能找到timely。后续FTQ可在miss→refill间挤掉候选；同一lastTaken在多个snapshot重复还会占位。miss100/refill130时须trigger<=70；早期68被挤出后无法恢复。6项覆盖的是事件数，不能保证时间跨度；需新事件证据区分历史淘汰、squash、无有效源。
2. **fallback训练会保留不能满足latency条件的样本。** selector没有timely时取最早eligible；没有eligible时MissState无bufferedTrigger，finalizeFEC继续使用state.trigger。本次timely_trigger局部bool表示“有buffer snapshot”，fallback也为true，且不门控train；不能按此bool统计训练及时率。实际训练未分timely/fallback/original，selection不能直接替代final training cohort。
3. **历史timing没有编码到未来lookup条件。** unified-trigger的predictorKey只保留trigger地址（本配置为cache-line），忽略snapshot里的pathHash/cfi/successor。training使用selected.trigger，未来query仍使用FTQ自己的state.trigger；没有保存selected动态FTQ序号/lead/latency并要求未来同一位置出现。相同地址的较早snapshot可产生相同key，改变timestamp不一定提前未来issue；改成更早的不同trigger又可能降低target路径条件性。上述precision/同key比例是架构风险，现无事件字段验证贡献。
4. **选中不等于accepted，不等于ready。** 判定用miss−snapshot>=refill−miss，只用当次demand refill callback latency；下次预取还经历latency1cycle、PFQ、多prefetcher仲裁、MSHR admission、memory fill和cache whenReady。fill callback≠whenReady。若demand合并已有prefetch，miss→refill只是剩余latency，未必能估计从trigger新发一次的完整service时间。历史条件无queue/whenReady margin，也无未来路径/服务延迟保证。
5. **本次direct layout没有confidence issue gate与unused负反馈。** issueTargets只有sourceRelativeTargetEncoding=true分支才按confidence筛target，本次false；updateTargetConfidence在false时直接return。每row2targets和4bit masks可覆盖更多lines，提早/弱相关target可在频繁trigger处重复issue，错误流量不会因为unused反馈被自动压低。row replacement会使用confidence，但不等价于按confidence过滤issue。

选择闭合：buffer-on `refillProbeMatchedMisses=13,375,473=timely5,924,967+fallback1,794,034+noEligible5,656,472`，三类占44.2973%/13.4129%/42.2899%；这是全部matched refill cohort，不是final训练比例。timely/selected=76.7582%只条件于selected。训练总量397281→392464（−1.2125%）、eligible criticalBlocks1596721→1577845（−1.1822%），没有形成更多训练。必须新增final train按选择类型及key identity的事件关联，才能知道实际训练受影响比例。

及时性分解：timelyUseful5,264,384→5,247,289（−0.3247%）；lateUseful1,386,690→1,436,263（+3.5749%）；lateMshr1,169,939→1,213,217、lateReady216,751→223,046。大部分迟到增量是demand先到、prefetch仍在MSHR，lateWait均值19.2596→19.2548cycles，说明迟到发生得更多，不是每次迟到都明显更久。accepted均值fill21.0384→21.1231cycles、PFQwait10.3418→11.0933cycles；prefetch延迟cohort与selection对应的demand refill不同，不能逐事件混比。

| workload | accepted变化 | timelyUseful变化 | lateUseful变化 | unused变化 | PFQ wait cycles T0→on | fill cycles T0→on | PDIP row replacements T0→on |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | -0.548% | -2.454% | +9.751% | -2.439% | 12.644→12.714 | 34.108→33.235 | 0→0 |
| kafka | +37.291% | +10.760% | +5.442% | +63.262% | 5.252→4.019 | 18.135→16.961 | 7→10 |
| tpcc2 | +10.003% | +7.665% | +17.744% | +10.687% | 16.272→17.540 | 23.114→23.386 | 2941→3321 |
| tomcat | +18.670% | -1.577% | +26.035% | +41.519% | 4.471→4.433 | 16.805→16.578 | 0→0 |
| ycsb | -1.900% | -2.301% | +1.213% | -5.076% | 6.743→6.301 | 16.472→16.074 | 0→0 |
| twitter | +6.927% | +4.152% | +12.007% | +16.548% | 5.106→7.547 | 15.972→15.790 | 0→0 |
| voter | -9.167% | -12.795% | +14.430% | -13.135% | 9.640→22.594 | 16.515→16.250 | 2→7 |
| smallbank | +1.245% | +1.322% | +5.561% | -0.446% | 11.129→10.589 | 20.590→20.831 | 57→58 |
| tatp | -0.700% | -0.966% | +3.465% | -1.955% | 9.964→10.818 | 17.573→17.550 | 148→114 |
| sibench | -1.490% | +0.439% | -3.694% | -3.540% | 11.446→12.093 | 16.562→16.361 | 0→0 |
| noop | +0.338% | +0.541% | +3.155% | -1.292% | 11.171→10.710 | 39.892→41.036 | 309→487 |

Kafka accepted+37.29%、unused+63.26%，有用增幅较小；accuracy下降但timelyRate反而上升，故Kafka IPC−4.223%不能用“及时率下降”解释。Icache fetch stall+7.185%、commit branch mispredict+8.607%、L1I replacement+15.742%，均为相关变化，没有事件因果归因。下层prefetchfill18.136→16.961cycles、PFQ5.252→4.019cycles反而缩短，不能归因为普遍service变慢。Tomcat timely−1.577%、late+26.035%、unused+41.519%，fill及PFQ均未变慢，较符合发出位置/关联质量改变。

Voter PFQ9.640→22.594cycles、timely−12.797%、late+14.428%，fill16.514→16.250cycles。PDIP queue压力是强相关线索；仍需按request事件的lookup/queue/accept/demand/ready关联验证，不能宣称已确定因果。Twitter queue5.106→7.547cycles同样上升。

不能把table容量不足当作统一主因：Kafka row replacement7→10、Tomcat0→0、Voter2→7、YCSB0→0，损失可在基本没有row replacement时出现；TPCC2 2941→3321、Noop309→487则存在capacity压力线索。也不能把PDIP指标直接等价于整个frontend：FDIP同享cache/MSHR/Multi仲裁；例如YCSB PDIP及时下降但IPC+2.142%、FDIPtimely3,773,454→3,793,442，fetchIcacheStall几乎不变；Voter PDIPtimely下降但IPC+0.780%。未对性能瓶颈作排他因果归因。

最优先的实现候选（尚未修改/验证）：miss时保留候选snapshot并在对应refill以实际latency选择，防止历史在等待期丢失；buffer容量基于时间跨度而非“6项等价6branches”；区分final training timely/fallback/original及same-key/moved-key；将PFQ及whenReady考虑到可达提前量；对提早trigger的路径准确性和unused设置独立质量约束。不能承诺仅增加entries就提升IPC，应先补最终训练来源/同key比例/lead余量/请求结果关联，再做受控消融。

[全11-workload诊断CSV](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/diagnosis-20261012-1635/diagnostic-comparison.csv)、[原始诊断计数](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/diagnosis-20261012-1635/diagnostic-raw.csv)、[验证与计数定义](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/diagnosis-20261012-1635/diagnostic-validation.json)、[请求结果与队列图](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/diagnosis-20261012-1635/diagnostic-outcomes.png)、[PDF](03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/diagnosis-20261012-1635/diagnostic-outcomes.pdf)。py_compile、22/22 rawhash核验、matched-refill/histogram闭合、图像检查通过。

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/diagnose_pdip_buffered_refill_pair.py \
  --root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 \
  --accepted-analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600 \
  --out /tmp/pdip-buffered-refill-diagnosis-recheck-20261012 \
  --analysis-id pdip-buffered-refill-diagnosis-recheck-20261012
```
<!-- pdip-buffered-refill-pair-v1-20261011-233254:end -->


## pdip-redirect-margin-final-smoke-20261012-183023：实际重定向 buf 与固定 +10 cycles

- 状态：**complete，2/2 implementation smoke passed**；分类：`05_smoke_setup`。源码实现/build/短测试已验收；正式实验和性能验收是后续独立步骤。
- 修改：实际应用的动态分支重定向只入队一次，首次FTQ lookup绑定时间；buffer-on lookup/train不使用last-taken。buf容量6，选择满足本次 `miss→refill + 10cycles` 的最近有效trigger，无timely时取最早有效pre-miss记录，无history时仅允许该miss原有有效redirect，否则跳过训练。+10是固定PQ余量。
- 配置/输入：FDIP+PDIP unified-trigger，512×8，tag10，train25%，BTB8192，direct encoding，functional compression sid0，100K短测试；两臂顺序jobs1、timeout120s（为短测试限资源）。二进制SHA256 `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`；源commit `07e311bfc5ae1ce3a530061b102703d86ed760c2` 加本次task patch及保留的既有dirty修改。
- 执行：buffer-on `2026-10-12T18:36:53+08:00`–`18:37:13+08:00`；buffer-off `18:37:39+08:00`–`18:37:59+08:00`。两项exit0，各唯一 `end of short instruction test`；无超时或重试，无本实验残留进程。
- 构建及20/20 C++单测通过。实际config.json/topology、core1统计block、redirect admission、selection/histogram、Metrics V2闭合通过；归档后重跑验收通过。
- 原始数据、配置、build/test日志及完整复制命令：[EXPERIMENT.md](05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/EXPERIMENT.md)。[逐workload CSV](05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/analysis/per-workload.csv)、[验收JSON](05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/analysis/validation.json)、[图PNG](05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/analysis/selection-smoke.png)、[PDF](05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023/analysis/selection-smoke.pdf)。

| workload | arm | admitted redirects | first lookup | selected | timely | fallback | lastTaken training | issued resteer targets |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| compression | buffer-on | 1641 | 1637 | 149 | 147 | 2 | 0 | 0 |
| compression | buffer-off | 0 | 0 | 0 | 0 | 0 | 0 | 1 |

计数取自 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` 的唯一/final短测试统计块。buffer-on：`1674 seen = 1641 admitted + 33 ignored + 0 rejected + 0 duplicate`；`149 selected = 147 timely + 2 fallback = histogram samples = sum(bins)`；noEligibleHistory=1，squashed=123，FTQ insertions=117401。buffer-off所有buf专用计数为0；core0/core2可观测自身redirect，但lookup/selection/train必须为0，已核对。

本次验证动态入队、选择和统计集成。buffer-on短测试的issued PDIP resteer targets为0，尚未验证buffer-on请求发出/使用收益或性能。边界/去重/容量/失效由20项C++单测覆盖。+10不能表示所有PQ拥塞或已经在途预取的完整service时间。没有GeoMean或性能比较；没有复用旧binary的T0数据，也未登记reusable baseline。

以下均从 `/data1/GB/gem5` 执行。复现启动使用新时间戳目录并按本实验EXPERIMENT.md完成预检，避免覆盖已验收结果；短测试不使用正式实验wrapper。

```bash
PDIP_EVIDENCE="$PWD/results/prefetch_reproduction/05_smoke_setup/pdip-redirect-margin-final-smoke-20261012-183023"
PDIP_SMOKE_OUT="$PWD/results/prefetch_reproduction/06_running/pdip-redirect-margin-smoke-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$PDIP_SMOKE_OUT"
cp "$PDIP_EVIDENCE/EXPERIMENT.md" "$PDIP_SMOKE_OUT/EXPERIMENT.md"
# 启动前更新复制文档的ID、时间、输出目录与源码信息；binary使用本条冻结版本。
PDIP_GEM5_BIN="$PDIP_EVIDENCE/binary/gem5.fast" PDIP_GEM5_CONFIG="$PDIP_EVIDENCE/configuration/svr-simpoint-run-x86.py" python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out "$PDIP_SMOKE_OUT/buffer-on"
PDIP_GEM5_BIN="$PDIP_EVIDENCE/binary/gem5.fast" PDIP_GEM5_CONFIG="$PDIP_EVIDENCE/configuration/svr-simpoint-run-x86.py" python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out "$PDIP_SMOKE_OUT/buffer-off"
# 既有归档数据的只读完成检查、CSV/验收及PNG/PDF生成：
rg -n 'end of short instruction test|fatal:|panic:|Traceback' "$PDIP_EVIDENCE"/buffer-*/compression/pdip/simpoint-0/gem5.log
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root "$PDIP_EVIDENCE" --out /tmp/pdip-redirect-margin-archive-recheck --redirect-events --queue-margin 10
```


## pdip-redirect-margin-buf-v1-20261012-191723：buf trigger +10 cycles，11/11验收完成

- 状态：**complete，11/11**；归档`03_diagnostics`。执行`2026-10-12T19:25:08+08:00`–`21:55:37+08:00`；wrapper complete/exit0，11项各unique warmup/`end of SimPoint interval`，两块正确ROI统计；0失败、0重试、无超时/cancel和残留进程。
- 范围：仅buffer-on，11workload各1固定SimPoint，10Mwarmup+100Mmeasurement，jobs16、timeout24000；unified-trigger，512×8/tag10/train25%，BTB8192，buf6项、margin10cycles。无SQL/source-relative/timely-trigger/FEC/victim-BTB。Binary SHA256 `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`与accepted smoke一致，currenttask commit24f07a2797；[source/input provenance](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/provenance.json)。
- 门禁：全部冻结文件hash/70外部input identities、actual config/core1 topology/ROI、FDIP/PDIP/Multi V2生命周期/共享分母/requestor、PDIP queue/accepted/refill/lookup、redirect admission和selector histogram闭合通过。core0/core2无lookup/selection/train；core1 lastTakenTriggers在所有warmup/final块为0。
- 分析版本：`buffer-only-v2-numeric-histogram-labels`。冻结原分析器只接受纯数字bucket，漏掉Tomcat final `::1.08308e+06`的1个样本，得到250176而selected250177。源端SparseHist使用double和stringstream输出，因此大lead可能用科学计数法。新parser计入全部numeric labels后严格闭合250177=249672+505=samples=sum(bins)，没有放宽容差；坏bucket/非法count/故意损坏closure均拒绝。[parser验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/parser-validation.json)。原分析器/provenance及所有raw数据、simulator/stat/binary/config/ROI不变，新分析ID/目录独立保存；无需模拟重跑。
- [EXPERIMENT.md](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/EXPERIMENT.md)、[验收JSON](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/validation.json)、[完成与逐run记录](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/completion.json)、[逐workload全量CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/per-workload.csv)、[pooled raw totals](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/totals.json)、[图PNG](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/buffer-on.png)、[PDF](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/buffer-on.pdf)。全数据验收、parser回归、图像检查通过；搬迁后重新验收和CSV一致性验证见[archive验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721/archive-validation.json)。

测量取 `board.processor.cores1.core` committed inst/cycles及`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` final/secondstats块。accuracy=(timelyUseful+lateUseful)/accepted；timely/useful=timelyUseful/(timelyUseful+lateUseful)，二者分母不同。Pending保留在accepted分母内。

| workload | IPC | PDIP accuracy | timely/useful | accepted | timely useful | late useful | unused | pending |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 0.967056 | 83.504% | 92.864% | 167,000 | 129,500 | 9,951 | 27,549 | 0 |
| kafka | 0.700054 | 58.534% | 98.656% | 115,012 | 66,416 | 905 | 47,684 | 7 |
| tpcc2 | 0.819477 | 43.455% | 95.362% | 114,961 | 47,639 | 2,317 | 64,999 | 6 |
| tomcat | 0.801175 | 72.780% | 98.095% | 73,916 | 52,771 | 1,025 | 20,112 | 8 |
| ycsb | 0.791188 | 91.706% | 95.284% | 301,005 | 263,023 | 13,017 | 24,961 | 4 |
| twitter | 0.752079 | 93.921% | 94.859% | 334,811 | 298,294 | 16,165 | 20,350 | 2 |
| voter | 0.621014 | 93.713% | 97.961% | 351,789 | 322,950 | 6,721 | 22,116 | 2 |
| smallbank | 0.373601 | 86.101% | 92.762% | 2,140,226 | 1,709,389 | 133,372 | 297,457 | 8 |
| tatp | 0.410188 | 86.866% | 94.249% | 1,531,855 | 1,254,125 | 76,532 | 201,183 | 15 |
| sibench | 0.415620 | 90.054% | 95.057% | 1,569,216 | 1,343,282 | 69,853 | 156,077 | 4 |
| noop | 0.377296 | 87.290% | 90.285% | 1,271,625 | 1,002,162 | 107,842 | 161,617 | 4 |

合并原始请求计数：accepted=7,971,416；timelyUseful=6,489,551，lateUseful=437,700，unused=1,044,105，pending=60，unknown=otherClosed=0；sum严格等于accepted。Pooled accuracy=86.901135%，timely/useful=93.681476%；由raw counts计算，不对workload百分比做平均。TPCC2和Kafka accuracy较低，对应unused占比高；其timely/useful较高只反映有用请求的到达时机，不能说明所有发出的请求质量高。

| workload | admitted redirects | first lookup | selected | timely selected | fallback | timely/selected | no history | no-source train |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 4,533,224 | 4,393,481 | 508,554 | 505,744 | 2,810 | 99.4475% | 17 | 0 |
| kafka | 975,856 | 931,465 | 369,493 | 368,309 | 1,184 | 99.6796% | 141 | 20 |
| tpcc2 | 1,184,223 | 1,140,226 | 276,609 | 273,840 | 2,769 | 98.9989% | 123 | 9 |
| tomcat | 692,901 | 661,529 | 250,177 | 249,672 | 505 | 99.7981% | 107 | 7 |
| ycsb | 934,105 | 894,922 | 824,716 | 824,671 | 45 | 99.9945% | 12 | 0 |
| twitter | 991,794 | 957,217 | 834,483 | 834,442 | 41 | 99.9951% | 6 | 0 |
| voter | 1,043,692 | 1,001,284 | 981,534 | 980,873 | 661 | 99.9327% | 145 | 12 |
| smallbank | 4,645,760 | 4,408,939 | 2,367,298 | 2,357,046 | 10,252 | 99.5669% | 3,317 | 241 |
| tatp | 3,624,616 | 3,418,906 | 1,885,488 | 1,882,131 | 3,357 | 99.8220% | 905 | 203 |
| sibench | 3,391,858 | 3,207,167 | 2,306,126 | 2,305,692 | 434 | 99.9812% | 402 | 40 |
| noop | 3,411,511 | 3,235,253 | 1,324,478 | 1,306,563 | 17,915 | 98.6474% | 1,844 | 27 |

共admitted redirects=25,429,540，firstlookup=24,250,389；selected=11,928,956=11,888,983timely+39,973fallback，timely/selected=99.664908%。NoEligibleHistory=7,019（占selected+noHistory的0.058805%），noSourceTraining=559；originalRedirect训练桶全0。Selection在refill处计数，最终FEC eligible/sample训练另有过滤，不能把selected当成训练数或prefetch请求数。高selector timely占比也不是实际prefetch timelyRate；相应分母和所有raw字段在CSV中保留。

本次只运行用户要求的buftrigger单臂，IPC是原始值；没有同binary的新T0，所以不报告speedup/GeoMean，也无法据此证明性能改善或+10cycles独立作用。旧测量未混入，不登记reusablebaseline、不宣称77矩阵完成。一workload仅一个选择点，无multiseed/所有SimPoint加权。大lead的科学计数法bucket标签受gem5打印精度限制，计数闭合精确，不能恢复该样本精确cycle值。

以下只读取归档数据并写独立派生目录，完成检查、CSV和PNG/PDF一并生成，不启动gem5：

```bash
cd /data1/GB/gem5
PDIP_RUN=results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py \
  --root "$PDIP_RUN" --out /tmp/pdip-redirect-margin-buf-recheck-new
```

启动仅历史记录：原用户`launch-user.sh`通过wrapper运行buffer-on，jobs16、timeout24000；exact argv保留于`buffer-on/launch-command.sh`与各run command.json。归档不能直接重跑覆盖；新增measurement须新timestamped06_running目录及预检。


<!-- pdip-redirect-margin-ipc-historical-comparison:begin -->
### buf +10 cycles 与登记 baseline 的 IPC 历史比较（2026-10-12）

用户要求分析 baseline IPC，追加只读对照；没有启动新模拟。本次 buf 11/11 与登记 FDIP+PDIP unified-trigger T0 baseline 的 PDIP 11/11 均已完成。baseline 版本为 `fdip-pdip-unified-nosql-11workload-20261008-160802`，不是 FDIP-only。其 raw instructions/cycles 重算的 IPC 在全部 11 workload 上与 `pdip-buffered-refill-pair-v1-20261011-233254` 的 accepted T0 完全一致。

两组均取 core1、最终/第二个完整 stats block，10M warmup、100M measurement、相同 11 workload/SID。70 个外部输入的归档内容 SHA256 多重集合相同（路径迁移到 data2 不改变内容）；本次不重新读取大输入计算 hash。实际 `config.json` 验证统一表定义、512×8/tag10/train25%/BTB8192 和 disabled FEC/victim；buf 配置另有 6 history entries、queue margin10。原 stats/config/log 的 hash 与 accepted evidence 相符，实际冻结 binary hash 已重新计算。

**这是不同 binary 的逐 workload 历史比较。** baseline SHA256 `1e179dae77ea62eb1144fa5ed01235f738875dbdf175bb8d6a81c7d8fe598503`；buf SHA256 `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`。差异=(IPC_buf/IPC_baseline−1)×100%，从未舍入的指令数/周期数计算。没有同 binary 的新 T0，不发布受控总体 speedup/GeoMean，不用于 reusable baseline，不将差异直接归因于 trigger 或 +10 cycles。

| workload | SID | baseline IPC | buf +10 IPC | 历史差异 |
| --- | ---: | ---: | ---: | ---: |
| verilator | 0 | 0.962929 | 0.967056 | +0.429% |
| kafka | 2 | 0.730906 | 0.700054 | -4.221% |
| tpcc2 | 2 | 0.820038 | 0.819477 | -0.068% |
| tomcat | 1 | 0.802586 | 0.801175 | -0.176% |
| ycsb | 3 | 0.788377 | 0.791188 | +0.357% |
| twitter | 3 | 0.741421 | 0.752079 | +1.437% |
| voter | 3 | 0.604272 | 0.621014 | +2.770% |
| smallbank | 1 | 0.364894 | 0.373601 | +2.386% |
| tatp | 0 | 0.392812 | 0.410188 | +4.423% |
| sibench | 0 | 0.419597 | 0.415620 | -0.948% |
| noop | 0 | 0.359289 | 0.377296 | +5.012% |

7 项上升、4 项下降。最大上升为 noop(+5.012%)、tatp(+4.423%)、voter(+2.770%)；最大下降为 Kafka(−4.221%)，其次 sibench(−0.948%)。TPCC2(−0.068%)、Tomcat(−0.176%)的差异较小。当前只能确认测量值的涨跌，单次/单 SimPoint 无误差区间，不能将小差异判断为统计上稳定的改善或退化，也不能从预取准确率/及时率直接推出 IPC 原因。

产物：[完整精度 CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/per-workload.csv)、[原始文件/配置/ROI 验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/validation.json)、[最近 T0 交叉验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/cross-check.json)、[absolute IPC PNG](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/ipc-comparison.png)、[PDF](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/ipc-comparison.pdf)。图包含全部 11 workload 的原始 IPC；不同 binary 限制下没有总体归一化性能行或 GeoMean。PNG 标签和所有数值已检查。

复核/CSV/绘图命令（从 `/data1/GB/gem5` 执行，使用新的输出目录）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_redirect_margin_ipc.py --registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 --buf-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --buf-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --out /tmp/pdip-redirect-margin-ipc-baseline-recheck-new
```

同一命令验证全部 22 个用于比较的 raw stats/config/log，生成 CSV/validation 及 PNG/PDF。正式 launch 不适用于本次只读分析；两组原 launch 命令仍保存在各自 `EXPERIMENT.md`，不重跑或覆盖原结果。
<!-- pdip-redirect-margin-ipc-historical-comparison:end -->


<!-- pdip-redirect-margin-geomean-20261013:begin -->
### 用户要求的完整 IPC / GeoMean 图（2026-10-13）

按用户明确请求，在上述已验收历史 IPC 对照上追加全部 11 workload + GeoMean 图；两组均全量完成，未启动模拟。上栏为 baseline / buf 的原始 IPC（含各组 IPC 的几何均值），下栏为逐 workload 相对变化，所有柱标注数值。GeoMean 以每 workload 等权计算 `exp(sum(log(IPC_buf/IPC_baseline))/11)`，从精确 committed instructions/cycles 得到比值，不能对百分比直接取几何平均。

| 统计 | baseline | buf +10 cycles |
| --- | ---: | ---: |
| IPC GeoMean | 0.598592209455 | 0.604614234253 |
| IPC 比值 GeoMean | 1.000000× | **1.010060312684×** |
| GeoMean 相对变化 | 0% | **+1.006031268435%** |

这是用户要求的不同 binary 历史数学汇总：不代表同 binary 受控因果收益，未改变 baseline 注册或原测量。各 workload 等权，未按完整 workload / 多 SimPoint 权重加权。所有单项变化沿用上一表；原始事件/cycle 计数没有采用 GeoMean。

图与完整数值：[PNG](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/geomean-20261013-110058/ipc-geomean.png)、[PDF](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/geomean-20261013-110058/ipc-geomean.pdf)、[12 行 CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/geomean-20261013-110058/ipc-geomean.csv)、[provenance](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/geomean-20261013-110058/provenance.json)、[独立核验](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345/geomean-20261013-110058/plot-validation.json)。输入的 22 个 run × stats/config/log 共 66 个 raw hash 均匹配此前 accepted evidence；11 项 IPC 从未舍入的指令数/周期数重算；12 行输出和 GeoMean ratio 通过独立 64 位十进制精度计算校验。PNG 中文、数值与布局已目视检查。

绘图/CSV/核验命令（从 `/data1/GB/gem5` 执行，另选新输出目录）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_redirect_margin_geomean.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345 --out /tmp/pdip-redirect-margin-geomean-recheck-new
```

该命令只读既有数据并生成 PNG/PDF/CSV/provenance；正式 launch 不适用于本次绘图。
<!-- pdip-redirect-margin-geomean-20261013:end -->


<!-- pdip-redirect-margin-metrics-comparison-20261013:begin -->
### buf +10 相对 baseline：准确率、及时率、IPC 完整对照（2026-10-13）

按用户请求追加三项共同口径对照，全 11 workload + GeoMean，未启动 gem5。PDIP 指标来自 core1 子对象 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.prefetchMetricsV2`，不是 FDIP/PDIP wrapper 合并值。

登记的 2026-10-08 baseline 没有 V2 逐请求 timelyUseful/lateUseful 计数，旧 `pfUseful/pfIssued` 不与新 V2 accuracy 混算。因此采用最近已验收 `pdip-buffered-refill-pair-v1-20261011-233254` 的 buffer-off T0 作为三项指标共同基准；它仍是固定 FDIP+PDIP unified-trigger baseline 定义，不是该轮旧 buffer-on。其 11 项 IPC 全部与登记 baseline raw instructions/cycles 及此前历史 IPC 对照精确一致。

T0 binary SHA256 `5661bb6e6a688ae10ba9368f809ead32ba8d51d2ee9dce80647fee35c2aec757`，新 buf `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`，两者不同。T0 原 supervisor 状态仍为 orphaned，依原 accepted v2 的 11 项子任务 exit0/unique markers/config/ROI/closure 恢复验收，不补造 supervisor exit；本次重新校验全部用于比较的 22 个 raw run。保持不同 binary 历史比较，不登记 reusable baseline 或声称受控因果收益。

两组实际配置均验证 unified-trigger、512×8/tag10/train25%/BTB8192，core1 和固定 11 workload/SID、10M warmup/100M measurement 匹配；70 个外部内容指纹匹配。T0/新 buf 采用同一冻结 V2 validator（SHA256 `952707b5892ac59576146d45b96f20274ac86fda993dfaf039166dedc6cfd807`）；二进制及 stats/config/log/command/exit 的 accepted hash 重新验证，所有 FDIP/PDIP/Multi 两块 V2/requestor/shared-demand/lifecycle 闭合通过。

准确率=(timelyUseful+lateUseful)/accepted，pending 保留在分母；及时率=timelyUseful/(timelyUseful+lateUseful)，只描述有用请求。IPC=final core1 committed instructions/numCycles。pp 为百分点差，IPC 相对变化=(buf/base−1)×100%。

| workload | baseline → buf 准确率 | Δaccuracy (pp) | baseline → buf 及时率 | Δtimely (pp) | IPC 相对变化 |
| --- | ---: | ---: | ---: | ---: | ---: |
| verilator | 68.741% → 83.504% | +14.763 | 77.329% → 92.864% | +15.535 | +0.429% |
| kafka | 48.852% → 58.534% | +9.682 | 87.694% → 98.656% | +10.961 | -4.221% |
| tpcc2 | 37.743% → 43.455% | +5.712 | 88.023% → 95.362% | +7.339 | -0.068% |
| tomcat | 58.081% → 72.780% | +14.699 | 86.374% → 98.095% | +11.721 | -0.176% |
| ycsb | 87.067% → 91.706% | +4.639 | 75.210% → 95.284% | +20.074 | +0.357% |
| twitter | 86.906% → 93.921% | +7.016 | 83.130% → 94.859% | +11.730 | +1.437% |
| voter | 87.881% → 93.713% | +5.832 | 84.671% → 97.961% | +13.290 | +2.770% |
| smallbank | 62.717% → 86.101% | +23.384 | 78.069% → 92.762% | +14.693 | +2.386% |
| tatp | 66.818% → 86.866% | +20.048 | 79.932% → 94.249% | +14.317 | +4.423% |
| sibench | 66.430% → 90.054% | +23.624 | 78.355% → 95.057% | +16.702 | -0.948% |
| noop | 65.829% → 87.290% | +21.461 | 75.378% → 90.285% | +14.907 | +5.012% |
| GeoMean | 65.147% → 78.860% | +13.714 | 81.157% → 95.009% | +13.852 | +1.006% |

11 项 accuracy/timely 都上升，IPC 为 7 上升、4 下降。Kafka 的 accuracy +9.682pp、timely +10.961pp 而 IPC −4.221%；sibench accuracy +23.624pp、timely +16.702pp 而 IPC −0.948%。说明更高 accuracy/timely 与本次 IPC 变化并非一致，当前不能直接用它们作 IPC 因果归因。

GeoMean 按每 workload 等权：accuracy 65.146774% → 78.860364%，相对变化 +21.050299%；timely 81.156815% → 95.008576%，相对变化 +17.067896%；IPC ratio 1.010060313×（+1.006031%）。Rate GeoMean 是 workload 描述性摘要，非按 raw 请求数合并后的 pooled rate；无全 workload/多 SimPoint 权重。所有 raw counts 仅在各 workload 原样保存，不对事件数取 GeoMean。

产物：[准确率/及时率与 IPC 对照 PNG](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/metrics-comparison.png)、[PDF](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/metrics-comparison.pdf)、[三项相对变化 PNG](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/relative-changes.png)、[PDF](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/relative-changes.pdf)、[完整 12 行 CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/per-workload.csv)、[22 行 raw counts](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/raw-counts.csv)、[accepted hash/闭合验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/validation.json)、[独立64位精度验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/metrics-baseline-comparison-20261013-113433/independent-validation.json)。图像数值/布局目视检查通过；所有 rate/IPC/比例与独立 Decimal 计算一致。

复核/CSV/绘图命令（从 `/data1/GB/gem5` 执行，使用新的输出目录）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_redirect_margin_metrics.py --t0-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 --t0-analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600 --buf-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --buf-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --ipc-comparison results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345 --out /tmp/pdip-redirect-margin-metrics-baseline-recheck-new
```

同一命令生成两组 PNG/PDF、CSV、raw counts 和 validation；正式 launch 不适用于本次只读历史分析。
<!-- pdip-redirect-margin-metrics-comparison-20261013:end -->


<!-- pdip-kafka-ipc-diagnosis-20261013:begin -->
### Kafka 的 buf IPC 下降诊断（2026-10-13）

状态：既有完整实验的只读单 workload 诊断，未启动模拟、未修改模拟器或统计实现。输入为 `pdip-buffered-refill-pair-v1-20261011-233254` accepted 22/22 中的 T0/old buffer-on，以及 `pdip-redirect-margin-buf-v1-20261012-191723` accepted 11/11 中的 new buffer-on；Kafka SID=2、core1、第二个/最终完整 stats block、10M warmup/100M measurement。原全 workload/GeoMean 图仍在上节，本诊断不形成新的 workload 总体汇总。

三个任务均有唯一 warmup/end-of-SimPoint marker、exit0、有效两块 ROI、正确配置及两块 FDIP/PDIP/Multi V2/requestor/shared-demand 闭合。24 个 accepted 原文件 hash、两份冻结 binary hash、同一冻结 V2 validator 重新验证；70 个外部输入归档内容指纹相同，大外部输入不重新读取。三个 guest readfile 的内容 SHA256 相同：`d89f2d4e9b6789964b7b5f491f6cf244981ada399d9996e3c772559400ebc85f`；启动内容为 DaCapo Java11 `taskset --cpu-list 1 java -XX:UseAVX=0 -jar dacapo.jar kafka -n 5`。T0/old buf 同 binary `5661bb6e6a688ae10ba9368f809ead32ba8d51d2ee9dce80647fee35c2aec757`，new buf 为 `83a9c86802184c5aa0b6b1cbcc8a2e6b0550c51257bd2320ac2ca398bbfa5717`。原 T0 supervisor orphaned 状态与先前 task-level 恢复验收策略保持不变。

| Kafka SID2 指标 | T0 | 上一版 buf | 新 buf +10 |
| --- | ---: | ---: | ---: |
| committed macro instructions | 100,000,000 | 100,000,000 | 100,000,000 |
| cycles | 136,816,481 | 142,849,341 | 142,846,026 |
| 精确计数重算 IPC | 0.730906096028 | 0.700038231188 | 0.700054476839 |
| 相对 T0 IPC 变化 | 0% | −4.223233% | −4.221010% |
| 用户态指令 | 69,381,096 | 65,210,302 | 65,055,965 |
| 非用户态指令 | 30,618,904 | 34,789,698 | 34,944,035 |
| committed Return | 1,752,894 | 1,937,191 | 1,941,055 |
| Return misprediction | 1,713,036 | 1,896,164 | 1,899,361 |
| 全部 committed 分支错误 | 2,299,760 | 2,484,354 | 2,484,061 |
| Return 错误率 | 97.726160% | 97.882140% | 97.851993% |
| DirectCond 分支错误 | 497,643 | 487,643 | 484,002 |
| commitSquashedInsts | 77,323,126 | 84,210,932 | 85,639,142 |
| fetchStats0.icacheStallCycles | 35,406,485 | 37,950,511 | 37,760,074 |
| rename.status::SerializeStall | 15,680,461 | 18,081,202 | 17,993,077 |

**约 4.22% 下降在上一版 buf 就已存在。** 新 buf 相对 T0 多 6,029,545 cycles（+4.407%），但相对 old buf 少 3,315 cycles，IPC +0.002321%。这是两个 buf 版本的历史近似相等结果，不能据此测出 +10 的独立影响；尤其不能把全部 −4.22% 归因于新增 queue margin。

**动态指令构成变化是最强诊断线索。** 固定 100M 是 core1 全系统 macro instructions，并非固定 100M Kafka 用户工作量。new buf 比 T0 的用户态少 4,325,131，非用户态相应增加；Return 多 188,161（+10.734%）。新增 committed 分支错误为 184,301，其中 Return 错误增加 186,325，其他分支错误净减少 2,024；条件分支错误也下降。Return 错误率本来接近 98%，变化只有 +0.125833pp。将 Return 错误增量作计数恒等式拆分：`baseline_error_rate * delta_return_count + new_return_count * delta_error_rate` = 183,882.52 + 2,442.48，约 98.69% 来自执行的 Return 数量增加，而非错误率恶化。此为事件数算术分解，不是 cycle 因果分解，也不证明 buf 损坏 RAS/TAGE。更多非用户态指令也可能是变慢后定时中断/调度时序变化的结果；现有汇总计数不能判定此处的因果方向。

上述变化伴随 squashed instructions +8,316,016、fetch instructions +11,978,338、I-cache stall +2,353,589 cycles、SerializeStall +2,312,616 cycles。该方向与更多重定向/错误路径/执行开销一致，但不同流水级停顿重叠，不能相加来分摊多出的 6.03M CPU cycles。现有统计无法定位线程调度、GC、系统调用或具体控制流变化；不得把其中任意一个假设当成已验证根因。

| PDIP / 预取指标 | T0 | 上一版 buf | 新 buf +10 |
| --- | ---: | ---: | ---: |
| PDIP accepted | 206,934 | 284,102 | 115,012 |
| PDIP timelyUseful | 88,652 | 98,191 | 66,416 |
| PDIP lateUseful | 12,440 | 13,117 | 905 |
| PDIP unused | 105,825 | 172,772 | 47,684 |
| PDIP accuracy | 48.852291% | 39.178886% | 58.533892% |
| PDIP timelyRate | 87.694377% | 88.215582% | 98.655694% |
| PDIP timelyCoverage | 3.513813% | 3.320531% | 2.442244% |
| PDIP mean PQ wait (cycles) | 5.252456 | 4.019073 | 3.718394 |
| PDIP mean acceptance→fill (cycles) | 18.135247 | 16.961323 | 20.523248 |
| FDIP accepted | 3,525,615 | 4,048,552 | 3,677,347 |
| FDIP timelyUseful | 1,867,819 | 2,256,991 | 2,051,737 |
| Multi timelyCoverage | 77.545586% | 79.642656% | 77.886766% |

accuracy=(timelyUseful+lateUseful)/accepted；timelyRate=timelyUseful/(timelyUseful+lateUseful)；timelyCoverage=timelyEpisodes/demandEpisodes，episode 分子含 carry-in。mean PQ wait=`pfqWaitTicks/pfqDequeued/500`，只统计 dequeue cohort；acceptance→fill=`acceptToFillTicks/fillSamples/500`，不同请求 cohort，不等同于 trigger 的 miss→refill interval。

**新 buf 的 PDIP 质量提高，但帮助的请求量减少。** 相对 T0，PDIP accepted −44.42%、timelyUseful −25.08%、全部 useful 从 101,092 减至 67,321；及时覆盖 3.514%→2.442%。不能用 accuracy/timelyRate 上升推导 IPC 上升。FDIP timelyUseful 却增加，总 Multi timelyCoverage 77.546%→77.887%，所以不能声称 FDIP+PDIP 总及时覆盖下降。old buf 的 timelyUseful 比 T0 更多，但 IPC 同样下降约 4.22%，说明新 buf 的收缩不足以独占解释整段降幅。

源码存在明确 lookup 收缩路径：`src/mem/cache/prefetch/pdip.cc:4066` 的 `ignoreReturns && inst->isReturn()` 增加 ignored 并清空 `currentRedirectTriggers[tid]`；`pdip.cc:2650` 在 buffer-on 且没有 current trigger 时增加 noSourceLookups 并返回。本轮 Kafka：redirectSeen=3,039,028、ignored=2,048,462（67.405%）、rejected=13,434、duplicate=1,276、admitted=975,856；FTQ insertions=95,574,546、noSourceLookups=72,178,526（75.521%）、tableLookups=23,396,020，对照 T0 tableLookups=89,197,675。新 trainingEvents=6,927（T0=6,242），noEligibleHistory=141、noSourceTraining=20，因此主要门控收缩在 lookup 范围，不能误诊为大量训练无历史而丢失。Return 多的执行流更容易遇到此门控，关键 miss 上的作用仍缺事件级证据。

**不支持平均 PQ 更拥堵或 I-cache refill 普遍变慢的解释。** PDIP PQ wait 5.252→3.718 cycles，FDIP 为 9.635→10.181；均值无法排除尾部/关键请求。L1I demand miss 数 469,241→493,197，但访问 29,945,875→31,888,088，miss rate 1.566964%→1.546650%，平均 demand miss 17.798→17.716 cycles，平均 demand MSHR miss 29.032→28.990。L1D demand misses 1,620,424→1,793,501（+10.681%），平均 demand miss 84.752→97.749 cycles；true demand MSHR misses 719,272→721,537、其平均服务 83.819→88.493 cycles。数据侧也有额外开销，受变化的执行内容影响，不能直接认定为 PDIP 引起的 cache pollution。

计数语义核对：`commit.cc:1351` 按 `cpu->inUserMode(tid)` 区分用户态 macro instructions；`bpred_unit.cc:565` 按 committed branch type 累计 mispredicted，`condIncorrect` 在所有类型 mispredict 时增加，不应解读为纯条件分支错误；`metrics_v2.hh:104` 的 PQ wait 只含成功 dequeued stage。当前这些定义与归档旧版源一致；新 pdip/fetch/dyn_inst 源 hash 与归档 configured source 一致。本诊断不修 RAS、不更改 ignore_returns，也不调整 margin；下一步定位应优先获得执行流变化和 no-source 关键 miss 的证据，而非仅按这 4.22% 回退 +10。

产物：[诊断 PNG](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/kafka-diagnosis.png)、[PDF](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/kafka-diagnosis.pdf)、[三臂完整 CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/kafka-metrics.csv)、[107 项差异 CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/kafka-comparison.csv)、[250 个原始计数/路径](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/selected-raw-stats.csv)、[配置/hash/闭合验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/validation.json)、[独立64位 Decimal 验证](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/independent-validation.json)。PNG 数字与布局目视检查通过，250 个原计数及所有派生 rate/latency/IPC 重新从 raw text 独立核验。

复核完成门槛、生成 CSV/PNG/PDF 的同一只读命令（从 `/data1/GB/gem5` 执行，另选新输出目录）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/diagnose_pdip_kafka_ipc.py --old-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 --old-analysis results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254/analysis-v2-20261012-1600 --new-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --new-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --out /tmp/pdip-kafka-diagnosis-recheck-new
```

正式 launch 不适用于既有数据诊断；原 launch 命令保留于两实验的 `EXPERIMENT.md`。不同 binary 的新 buf 历史比较、单次/单 SimPoint、变化的动态执行流限制了因果解释；不登记 reusable baseline、不发布各因素的 cycle 贡献比例。
<!-- pdip-kafka-ipc-diagnosis-20261013:end -->


<!-- pdip-ftq-lookup-fix-20261013:begin -->
### PDIP FTQ 查表修正：buf 只决定训练及时性（2026-10-13）

用户澄清“查表应使用 FTQ 插入项，buf trigger 只是为了及时性”后修正源码。此前 redirect-margin buf 把当前 redirect 地址作为查询 key，并在没有 redirect source 时跳过 FTQ 查询，偏离此要求。旧 accepted 原始测量和诊断仍描述旧代码行为，不能用于修正后性能结论；新 shared T0/buf 的 lookup/训练地址语义需要同 binary 新测量，不复用旧 IPC。

实现：`unified-trigger` 在每次 `notifyFTQInsert()` 使用当前 FTQ 的 lookup（分支所在块或无分支 FTQ 起始块）作为 table key；无 redirect 时继续查询。每个动态 redirect 仍只入 buf 一次，但其首次关联 FTQ 插入同时绑定实际查询 `tableKey` 与 `lookupTick`，后续 FTQ 不覆盖。refill 仍用 `miss-refill+10cycles` 所需提前量选择历史候选，训练使用候选绑定的 `tableKey`。buffer-off unified-trigger 训练使用本 FTQ 保存的查询 key，保持查表/训练的地址表示一致。未增加 confidence、扩表或修改 Return 覆盖规则。

状态：**代码/构建/单测/短测试通过**；无正式模拟。证据目录：[pdip-ftq-lookup-fix-smoke-20261013-132600](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/EXPERIMENT.md)。branch `pdip`，source base `96b810374fd0cad0edc7fe5fc533f7adf10b11d4` plus task patch and preserved unrelated dirty source；configured source hashes、pre-edit bytes 与 task-only patch 保留。构建实际 `build/X86/gem5.fast`，冻结 binary SHA256 `0bbef5aeb75e2299bc48165718390dd7cca6e549c81bff5682dbfaacec96e047`。21/21生产helper单测通过：首次实际 key/time 一致绑定、不能被后续 FTQ 覆盖、与 redirect PC 区分、缺失时间/key、容量/动态去重/共享 squash 及 +10 精确边界。

compression functional SID0，两臂100K短测试、jobs1、timeout120秒，无单独warmup。core1，唯一完整stats block；config统一512×8/tag10/train25%/BTB8192、direct/noSQL、buf6/margin10/ignore_returns=true。两臂exit0/唯一short-test marker/ROI/config通过，FDIP/PDIP/Multi V2 stage/outcome/shared-demand/requestor闭合通过，无本实验runner/gem5残留。

| compression arm | FTQ插入 | 实际查表 | 无redirect仍查询 | Return ignored | admitted redirects | 首次key/time绑定 | selected | timely | fallback | trainingEvents | PDIP accepted |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| buffer-on | 117,392 | 117,392 | 1,046 | 33 | 1,641 | 1,637 | 148 | 146 | 2 | 7 | 1 |
| buffer-off | 117,401 | 117,401 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 0 |

buffer-on `branchBlockLookups+nipLookups=91406+25986=117392`，buffer-off `91415+25986=117401`。redirect closure `1674=1641+33+0+0`；selection `148=146+2=histogramSamples=sumBins`。buffer-on noEligibleHistory1、noSourceTraining0、lastTakenTriggers0。`bufferedTriggerNoSourceLookups` **含义已变更**为无当前redirect但仍执行查询的数量；旧版该名字表示被跳过的查询，必须按binary区分，不能混合aggregate。短测试中的accepted1是请求路径验证，不是usefulness/IPC证据。

实际开始/结束：buffer-on2026-10-13T13:42:55+08:00到13:43:16+08:00，buffer-off13:44:07+08:00到13:44:26+08:00。2/2完成，失败/重试0，归档前残留检查通过。输出：[CSV](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/analysis/per-workload.csv)、[统计验证](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/analysis/validation.json)、[PNG](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/analysis/selection-smoke.png)、[PDF](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/analysis/selection-smoke.pdf)、[raw hashes](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/acceptance-input-hashes.json)、[unit log](05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/unit-tests.log)。图目视检查通过。

复制命令（从 `/data1/GB/gem5`；新测试必须使用全新的timestamped输出目录并记录预检，不覆盖归档）：

```bash
scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16
build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /tmp/pdip-ftq-lookup-smoke-recheck-new/buffer-on
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /tmp/pdip-ftq-lookup-smoke-recheck-new/buffer-off
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root results/prefetch_reproduction/05_smoke_setup/pdip-ftq-lookup-fix-smoke-20261013-132600 --out /tmp/pdip-ftq-lookup-analysis-recheck-new --redirect-events --queue-margin 10 --ftq-lookup
```

完成检查、CSV/PNG/PDF生成使用最后一条命令。正式launch不适用于这次源码修正/短测试，未启动Kafka或11-workload矩阵；没有新IPC/GeoMean。Context/source-relative arms未验证；仍仅6条事件refill时选取、固定+10余量，不引入候选冻结/cache-ready/adaptive PQ。全部未关联源改动和用户index保持。
<!-- pdip-ftq-lookup-fix-20261013:end -->


<!-- pdip-ftq-lookup-buf-v1-20261013-141022:begin -->
### FTQ 自身查询修正后的 buf-trigger 正式运行准备（2026-10-13）

- 状态：planned，尚未启动，0/11；用户延续仅运行 buf-trigger 的范围。
- 目的：测量修正代码的逐workload原始IPC、PDIP accuracy/timelyRate 和trigger选择；没有本轮T0，旧binary结果不作为共同baseline。
- 输出：[pdip-ftq-lookup-buf-v1-20261013-141022](06_running/pdip-ftq-lookup-buf-v1-20261013-141022/EXPERIMENT.md)，验收后归类03_diagnostics。
- source：e0967b28fe及保留的dirty依赖；冻结smoke验证binary SHA256 `0bbef5aeb75e2299bc48165718390dd7cca6e549c81bff5682dbfaacec96e047`，无需重建。
- 配置：FDIP+PDIP unified-trigger，512×8，tag10，training25%，BTB8192；buf6，PQ margin10cycles，ignore_returns=true；direct encoding，source-relative/timely-trigger/FEC/victim/SQL关闭。
- 范围：11固定quick SimPoint，10M warmup+100M measurement，jobs16，上限16，单任务timeout24000s，wrapper wall604800s。
- 指标来源：core1 `commitStats0.numInsts/numCycles` 的IPC；`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.prefetchMetricsV2` 的请求结果，accuracy=(timely+late)/accepted，timelyRate=timely/(timely+late)；最终measurement stats块。
- 本轮修改统计含义：bufferedTriggerNoSourceLookups 是无redirect仍执行的FTQ查询；新分析gate检查 `tableLookups=ftqInsertions=branchBlockLookups+nipLookups`。与旧同名计数分版本。
- 已检查：两份preflight、11dry-run命令、27冻结artifact hashes、70外部identity、Python/shell语法；accepted2/2smoke重解析、查询闭合和损坏计数拒绝；21/21生产helper单测沿用同binary证据。
- 正式门禁：用户执行wrapper；11/11独有completion marker、exit0、actual config/ROI、两stats块、redirect/selector/histogram/V2闭合、输入hash及无残留进程。全部通过后输出逐workload CSV及PNG/PDF；单臂没有speedup/GeoMean或因果归因。

启动（wrapper完整参数见EXPERIMENT.md；该脚本exec同一wrapper）：

```bash
cd /data1/GB/gem5
bash results/prefetch_reproduction/06_running/pdip-ftq-lookup-buf-v1-20261013-141022/launch-user.sh
```

监控、完整验收/CSV/绘图：

```bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-ftq-lookup-buf-v1-20261013-141022/buffer-on --follow
python3 results/prefetch_reproduction/06_running/pdip-ftq-lookup-buf-v1-20261013-141022/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root results/prefetch_reproduction/06_running/pdip-ftq-lookup-buf-v1-20261013-141022 --out results/prefetch_reproduction/06_running/pdip-ftq-lookup-buf-v1-20261013-141022/analysis
```

预期输出：analysis/per-workload.csv、validation.json、buffer-on.png/.pdf。未产生正式测量或性能结论。
<!-- pdip-ftq-lookup-buf-v1-20261013-141022:end -->


<!-- pdip-source-line-fix-20261013:rejection -->
### 拒绝 FTQ 后继行绑定实验（2026-10-13）

`pdip-ftq-lookup-buf-v1-20261013-141022` 使用 e0967b28fe 的错误训练key/time：把redirect源分支记录绑定到redirect后的首个FTQ，而不是源分支PC所在行及源查询时间。用户澄清后，该正式组在2026-10-13T15:01:41.470757+08:00停止，停止时6/11有completion marker，wrapper stopped，已核对无该组runner/gem5残留。整组 rejected，全部原始/派生值排除任何aggregate/IPC/accuracy结论；按AGENTS无效代码规则删除该组artifact，拒绝原因及终止证据保留于新[source-line smoke](05_smoke_setup/pdip-source-line-smoke-20261013-145928/rejected-formal.json)。替代修正验证目录：`pdip-source-line-smoke-20261013-145928`；尚未启动替代正式测量。先前e0967短测试仅验证当时后继绑定的内部闭合，其“源行绑定正确”的解释撤回。


<!-- pdip-source-line-fix-20261013:accepted -->
### PDIP buf 源分支行及源 FTQ 查询时间修正（2026-10-13）

状态：源码/构建/统计smoke accepted；27/27生产helper单测、compression SID0两臂各100K短测试2/2通过。开始2026-10-13T14:59:28.614988+08:00，结束验收2026-10-13T15:17:54.384373+08:00；失败0、重试0、目标组无残留。旧后继绑定正式组rejected，未启动新正式测量。

修正：每个FTQ仍以其插入项自身key查表；该实际key/tick经源FTQ→动态指令传递到redirect。buf训练key固定为redirect源分支PC所在行，时间仅允许绑定匹配的源查询，禁止借用后继/target FTQ。源证据missing/mismatch不参与timing选择。比较所有最多6条源时间，选最近timely，否则最早有效pre-miss fallback；`miss−sourceLookup >= refill−miss+10cycles` 保留。

配置：FDIP+PDIP unified-trigger，512×8、tag10、training25%、BTB8192；buffer6、margin10、ignore_returns=true；block/direct，source-relative/timely/FEC/victim/SQL关闭。Binary SHA256 `d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`。Source base f4e1fab239加本次patch及已保留dirty依赖，actual source/binary/config hash均有记录。

| workload/arm | FTQ插入=查询 | observed | 源绑定 | missing | mismatch | selected | timely | fallback | trainingEvents |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| compression/buffer-on | 117392 | 1641 | 1559 | 0 | 82 | 147 | 147 | 0 | 7 |
| compression/buffer-off | 117401 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 7 |

指标来自core1 PDIP `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` 唯一/final短测试stats块，actual config已核对。源绑定闭合1641=1559+0+82；admission1674=1641+ignored33；selector147=147+0=histogram samples=sum bins；FTQ查询、全部PDIP实例source closure及V2生命周期闭合通过。没有当前redirect仍查询1046次，lastTakenTriggers0；服务core0缺失源查询858且不查询/选择/训练，core2为0。

82个mismatch表示缺少匹配的真实源查询证据，不能为它填后继时间；具体触发原因未逐事件追踪。只有27单测和短测试证据，不能推出IPC收益，context/source-relative未验证。计数不作GeoMean；没有新正式IPC/accuracy/timelyRate对照。

证据/完整重跑命令：[EXPERIMENT.md](05_smoke_setup/pdip-source-line-smoke-20261013-145928/EXPERIMENT.md)；原始两臂目录：[buffer-on](05_smoke_setup/pdip-source-line-smoke-20261013-145928/buffer-on)、[buffer-off](05_smoke_setup/pdip-source-line-smoke-20261013-145928/buffer-off)；[逐workload CSV](05_smoke_setup/pdip-source-line-smoke-20261013-145928/analysis/per-workload.csv)；[PNG](05_smoke_setup/pdip-source-line-smoke-20261013-145928/analysis/selection-smoke.png)、[PDF](05_smoke_setup/pdip-source-line-smoke-20261013-145928/analysis/selection-smoke.pdf)。短测试launch使用冻结runner/binary和新的输出目录，完整命令见EXPERIMENT.md；正式launch不适用本次smoke。

完成检查、分析/CSV及绘图使用同一条只读命令：

```bash
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928 --out /tmp/pdip-source-line-analysis-recheck-20261013-new --redirect-events --queue-margin 10 --ftq-lookup --source-lookup
```
<!-- pdip-source-line-fix-20261013:end -->


<!-- pdip-source-line-buf-v1-20261013-155021:begin -->
### 源分支行/源FTQ时间修正后的 buf-trigger 正式运行准备（2026-10-13）

状态：running；用户wrapper于2026-10-13T16:03:18+08:00启动。2026-10-13T17:45:49+08:00检查为9/11完成标记、failed0，Smallbank/Sibench仍未完成，存在实验进程，尚未最终验收；prepare时间2026-10-13T15:50:21.888535+08:00。只运行buf-trigger；新源行修正ccda745ce2，固定miss-refill+10cycles。新目录：[EXPERIMENT.md](06_running/pdip-source-line-buf-v1-20261013-155021/EXPERIMENT.md)，全部完成验收后归类03_diagnostics。

配置：FDIP+PDIP unified-trigger，512×8、tag10、training25%、BTB8192；buffer6、margin10cycles、ignore_returns=true；block/direct，source-relative/timely/FEC/ideal/victim/SQL关闭。Frozen binary SHA256 d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30，与accepted源行smoke一致；actual8相关source hash未变。源key/time只来自该动态分支自身源FTQ，missing/mismatch不借用后继时间；每个FTQ仍查询自身key。

范围：11固定quick SimPoint，10M warmup＋100M measurement，jobs16上限16，单任务timeout24000s，wrapper wall604800s。具体workload/SID冻结在inputs/quick-points.csv；其中历史IPC列仅为选择来源，不作当前baseline。

指标：core1 commitStats0.numInsts/numCycles的原始IPC；core1 PDIP board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 的V2请求结果accuracy=(timely+late)/accepted、timelyRate=timely/(timely+late)；最终measurement块。新增sourceMissing/Mismatch及changed bound counter检查observed=bound+missing+mismatch，两stats块、所有PDIP实例均检查；同时FTQ 1:1、admission、selector/histogram和V2闭合。

已准备并验证：两份完整preflight、19Python语法、shell语法、11dry-run实际argv、27冻结hash、70外部input identity，accepted源行27/27单测及2/2短测试重解析和source/FTQ闭合损坏拒绝；没有启动gem5。Formal gate：用户wrapper启动、11/11独有SimPoint marker、exit0、实际config/10M+100M ROI、2stats块、hash/closure检查及无残留，然后生成逐workload CSV与PNG/PDF。单臂没有相对baseline IPC/GeoMean或因果结论。

用户启动命令（launch-user.sh exec同一完整wrapper，确切argv见EXPERIMENT.md）：

~~~bash
cd /data1/GB/gem5
bash results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/launch-user.sh
~~~

监控及全部完成后的验收/CSV/绘图：

~~~bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on --follow
python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/analysis
~~~

预期输出analysis/per-workload.csv、validation.json、buffer-on.png/.pdf。未产生本轮正式性能数据；旧错误后继绑定组rejected，不重启。

交接状态（2026-10-13T17:45:49+08:00）：新binary hash及8个相关source hash未变；wrapper进度与逐run marker一致。代码修正和27/27单测、2/2统计smoke已验收；正式单臂尚未验收，不发布partial aggregate。下一步只刷新状态，11/11且runner/gem5退出后运行上面的冻结分析器，更新完成记录并归档03_diagnostics。最新实现/源时间示例、剩余任务及复制命令集中于[PDIP_HANDOFF.md 14.11](PDIP_HANDOFF.md#pdip-source-line-current-handoff)。

<!-- pdip-source-line-buf-v1-20261013-155021:end -->


## 2026-10-15：可选 L1I MSHR provenance SQLite，实现与短验证完成

- 实验：`mshr-provenance-db-20261014-232238`；用途为诊断代码验收，类别05_smoke_setup。输出暂保留[06_running原路径](06_running/mshr-provenance-db-20261014-232238/EXPERIMENT.md)以保留精确命令；状态complete，4/4最终源码smoke完成，无正式矩阵启动。开始2026-10-14T23:22:38+08:00，完成2026-10-15T00:08:38+08:00。
- 编译独立binary SHA256 `408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e`。保留已有dirty修改，不修改正在运行实验的冻结binary。默认DB关闭；标准runner新`--mshr-trace-db`按workload/arm/SimPoint/core隔离文件。
- `requests`记录请求origin/requestor/core/tid/FTQ/trigger/VA/PA/创建和翻译时刻；`allocations`保存不变owner和(slot,generation)；`events`区分translation_snoop/admission及cache_hit/mshr_hit/merge/retire；`mshr_hits`可直接查询原始创建者与命中前demand合并。缺失FTQ为NULL，不按tick猜测。
- 最终smoke：SE嵌套调用+显式ROI reset和Twitter SimPoint3/1M指令，分别DB on/off。全部exit0，Twitter日志含`end of short instruction test`。SE/FS生命周期闭合3986=3985retired+1pending、84195=84193+2pending；7/16个slot复用；1个MSHR跨reset关联通过。SQLite完整性/FK/FTQ/地址/生命周期检查全通过，无残留进程。DB on/off分别1068/1098项相关仿真计数相同。未使用IPC归一化/GeoMean。

| workload（短验证） | PDIP MSHR阶段 | demand创建 | FDIP创建 | PDIP创建 | 合计 |
| --- | --- | ---: | ---: | ---: | ---: |
| nested-calls SE | translation_snoop | 0 | 0 | 0 | 0 |
| nested-calls SE | admission | 0 | 0 | 0 | 0 |
| Twitter SP3/1M | translation_snoop | 107 | 108 | 104 | 319 |
| Twitter SP3/1M | admission | 464 | 101 | 121 | 686 |

- Twitter admission686与core1 PDIP `prefetchMetricsV2.duplicateMshr`相等；accepted677、duplicateCache35也相等。SE主要覆盖FDIP命中；Twitter覆盖PDIP全部三种owner。仅为统计代码验证，不代表之前11 workload完整baseline的归因比例或因果结论。Legacy physical_snoop已接入但未做动态覆盖声明。
- 证据：[SE验证CSV](06_running/mshr-provenance-db-20261014-232238/se-final-validation/hits.csv)、[SE图](06_running/mshr-provenance-db-20261014-232238/se-final-validation/hits.png)、[Twitter验证CSV](06_running/mshr-provenance-db-20261014-232238/twitter-final-validation/hits.csv)、[Twitter图PNG](06_running/mshr-provenance-db-20261014-232238/twitter-final-validation/hits.png)、[PDF](06_running/mshr-provenance-db-20261014-232238/twitter-final-validation/hits.pdf)、[validation JSON](06_running/mshr-provenance-db-20261014-232238/twitter-final-validation/validation.json)。详细DB约252MiB/1M Twitter；默认关闭适合有界诊断。已有FecLineEvidence和FecTranslationEvidence为当前工作区依赖，未混入本次提交。
- 启动复现：EXPERIMENT.md中保留4条精确短测试命令和最终binary路径；正式测量不适用本次验收。完成检查：日志marker+validation.json ready+无残留进程；分析/CSV/图由同一validator生成：

```bash
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_mshr_trace.py --db results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on.core1.sqlite --stats results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on/stats.txt --prefix board.cache_hierarchy.l1icaches1 --control-stats results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-off/stats.txt --require-all-origins --out results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-validation
```


## 2026-10-15：PDIP PTW8 Twitter SP3 MSHR DB诊断启动包（待用户执行）

- 实验：`pdip-mshr-db-ptw8-twitter-20261015-140459`；类别03_diagnostics；状态planned，0/1，agent未启动正式实验。冻结经过4/4 smoke验证的binary SHA256 `408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e`及对应配置、runner、validator。详情：[EXPERIMENT.md](06_running/pdip-mshr-db-ptw8-twitter-20261015-140459/EXPERIMENT.md)。
- 范围：仅Twitter SimPoint3，warmup1M、measurement1M；FDIP+PDIP raw-VA unified-trigger，512x8/tag10/train25%，BTB8192，PTW8KiB，buf/encode/feedback/timely/FEC/ideal/victim关闭，打开MSHR来源DB。此有界8KiB诊断不替代32KiB标准baseline；与旧binary/100M结果不作性能归一化。jobs16上限，实际单任务，单点7200s、wrapper7800s。
- 验证：binary hash、外部输入identity、preflight、Python/shell语法、runner dry-run通过；未执行新的8KiB测量。已有统计短验证为PTW32KiB；新的实际config、ROI和DB闭合待正式输出验收。
- 预期指标：core1 DB中MSHR原始创建者demand/FDIP/PDIP及FTQ，按translation_snoop/admission拆分。最后epoch admission计数与core1 FDIP/PDIP V2计数闭合；SQLite完整性/外键/地址/生命周期、1/1 marker及无残留进程为完成门槛。默认hits.csv包括warmup；ROI-only查询在EXPERIMENT.md，勿混合口径。
- 启动（仅用户执行，内部使用标准wrapper）：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-20261015-140459/launch.sh`。
- 监控：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-20261015-140459/monitor.sh`。
- 完成验收、CSV和PNG/PDF：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-20261015-140459/analyze.sh`。预期输出analysis/hits.csv、hits.png、hits.pdf、validation.json；未运行前没有结果或因果结论。


## 2026-10-15：Twitter SP3 PTW8 MSHR DB，1M+10M（用户明确授权直接运行）

- 实验：`pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631`；类别03_diagnostics；状态planned，0/1；范围TwitterSP3 warmup1M+measurement10M，rawVA FDIP+PDIP512x8/tag10/train25%、BTB8192、PTW8KiB，buf/encoding/feedback/timely/FEC/ideal/victim关闭，MSHR DB开启。binary SHA256408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e。启动前hash、input identity、preflight及dry-run通过。
- 最新用户明确授权agent直接启动本范围；通过标准wrapper，jobs16上限（实际1），单点timeout7200s、wrapper7800s。
- 启动：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/launch.sh`；监控：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/monitor.sh`；完成检查及基础CSV/图：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analyze.sh`。
- 门槛1/1 end of SimPoint interval、core1最终10M stats、实际config、SQLite完整性/FK/FTQ/地址/生命周期和DB/V2闭合、无实验残留进程。分析必须使用最终epoch，不能把warmup混入ROI；本实验不作旧binary/100M的归一化性能比较。
- 文档：[EXPERIMENT.md](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/EXPERIMENT.md)。完成数和来源分布待验收更新。


## 2026-10-15：Twitter SP3 PTW8 MSHR DB，1M+10M验收完成

- 实验`pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631`；类别03_diagnostics；保留原始路径以维持冻结绝对命令。开始2026-10-15T14:36:46+08:00，结束14:43:16+08:00，1/1，0失败/0重试，无残留。用户明确授权agent启动，标准wrapper执行，binary SHA256408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e。实际配置PTW8KiB、rawVA512x8/tag10/train25%、BTB8192，buf/encode/feedback全关。
- 所有3core DB integrity/FK/exit通过，core1FTQ/地址/生命周期/slot复用/owner及ROI DB/V2闭合通过。最终epoch2（排除warmup）；basicvalidation/hits.csv的全epoch值不可代替本表。实际10,000,001instructions，13,568,912cycles，IPC0.736978838；没有同范围control，不报告speedup/GeoMean。

| workload/SP | stage | ICache hit | MSHR hit | demand创建 | FDIP创建 | PDIP创建 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Twitter/3（最终10M ROI） | translation_snoop | 228671 | 4095 | 1764 | 993 | 1338 |
| Twitter/3（最终10M ROI） | admission | 114 | 10026 | 5832 | 1774 | 2420 |

- PDIP出队20610=10470准入+10026MSHR重复+114cache重复，MSHR重复48.646%。admissionMSHR最初创建者demand58.169%、FDIP17.694%、PDIP24.137%。demand创建中4962与当前预取同core/tid/FTQ，870不同；FDIP为1485同/289不同，PDIP2420均不同。每个hit保留当前FTQ及原始ownerFTQ；SQL缺失身份显式unknown，不按tick猜测。
- 更早翻译后已有228671次cache_hit，说明大量翻译后的目标当时已在ICache。translation_snoop和admission分开报告；不可合并成一条共同命中率或把它们当成DRAM流量。准入10470=及时有用8135+迟到有用1639+未用驱逐696，未用比例6.648%；这些不证明污染或IPC损失。
- [文档](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/EXPERIMENT.md)、[逐workloadCSV](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/per-workload.csv)、[ROI来源CSV](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/roi/pdip-owners-roi.csv)、[FTQ示例CSV](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/roi/pdip-ftq-examples-roi.csv)、[PNG](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/roi/pdip-owners-roi.png)、[PDF](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/roi/pdip-owners-roi.pdf)、[完整验收JSON](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/validation.json)。
- 启动/完成检查/基础CSV图命令见前述planned条目和EXPERIMENT.md；ROI-onlyCSV/图：`python3 /data1/GB/gem5/util/prefetch_reproduction/plots/03_diagnostics/analyze_mshr_provenance_roi.py --job /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal/benchbase-twitter/pdip/simpoint-3 --validation /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/validation.json --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/roi`。


## 2026-10-15：Smallbank SP1 PTW8 MSHR DB短验证完成

- 实验`pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915`；类别05_smoke_setup，2/2 bounded1M指令DB on/off，均exit0和short-test marker，无正式ROI；all3DB完整性/FK/exit、实际PTW8KiB配置及core1生命周期/V2闭合通过，1107相关仿真计数on/off一致，无残留。开始14:30:17+08:00，完成14:32:26+08:00。
- PDIP admission2969：demand1217、FDIP625、PDIP1127；translation_snoop2564：demand1008、FDIP447、PDIP1109。不是旧100Mbaseline归因比例，也不与Twitter做性能比较。文档和复现命令：[EXPERIMENT.md](06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/EXPERIMENT.md)；[CSV](06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/analysis/roi/pdip-owners-roi.csv)、[PNG](06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/analysis/roi/pdip-owners-roi.png)、[验收JSON](06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/analysis/validation.json)。
