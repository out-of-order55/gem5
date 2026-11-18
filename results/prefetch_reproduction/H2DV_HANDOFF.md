# H2DV 当前交接

更新时间：2026-11-18，Asia/Shanghai。仓库 `/data1/GB/gem5`，分支 `pdip`。
交接更新前 HEAD：`1b76345d585f558e1f3f4c1da794da649d354a44`。
本文替换旧交接，只保留当前工作所需内容。禁止根据旧交接重新启动过期矩阵。

## 1. 当前最重要的任务：28 个 functional workload 的完整固定矩阵

**用户已经启动正式实验。接手先看状态，不要重复启动、改配置或移动结果目录。**

当前目录：

```text
results/prefetch_reproduction/06_running/h2dv-functional28-fixed31-fdip-pdip-core1-10m100m-20261118-131203
```

2026-11-18 只读检查快照：

- manifest 创建时间：`2026-11-18T13:12:52.773175+08:00`。
- status 更新时间：`2026-11-18T13:12:52.980065+08:00`，完成 **0/924**，失败 **0**。
- 根目录检测到 1 个 runner 和 32 个 gem5 进程；进度/PID会变化，接手刷新。
- `submitted` 924 项包括线程池排队，不是 924 个进程同时运行。
- 28 workload，每个 31 个固定配置、Base FDIP、Base PDIP，共 33 项，总计 924 项。
- 正式实验没有已验收的性能结果，不发布部分矩阵 GeoMean，不把短恢复测试当作正式结果。

### 1.1 已冻结的实验范围

| 项目 | 当前设置 |
|---|---|
| checkpoint 根目录 | `/data2/cpu_workload/gem5/server_workload/checkpoints/functional/amd64-java` |
| checkpoint 类型 | functional，恢复后开始10M预热/100M测量；不是之前代表性SimPoint区间 |
| 测量核 | core1 |
| H2DV几何 | sets 64/128/256/512/1024；ways 4/6/8/12/16/18，共30点 |
| 第31个固定配置 | L1-only，本地表保留、L2 backing为0 |
| 本地表 | 256 entries、8 ways |
| 映射 | bit-reverse，shared-tail开启 |
| 其他核 | core0/core2仅FDIP，不启用PDIP |
| Base FDIP | 同batch、同binary新测，所有核均无PDIP |
| Base PDIP | 同batch、同binary新测，仅core1为FDIP+Base PDIP；不是PDIP-only |
| PTW cache / DB | 全部关闭，不创建DUCB控制器及其数据库 |
| 预热 / 测量 | 10,000,000 / 100,000,000 core1指令 |
| 并行 / 单项超时 | 全局32个gem5 / 72000秒 |
| 二进制 | 从`01_baseline/latest-h2dv-fixed/binary/gem5.fast`复制并冻结 |
| SHA256 | `c976f7c4589a2f74f371e754aa7ee15cdde739a2a5457a1b0b32100f844fcf52` |
| source_commit | `1b76345d585f558e1f3f4c1da794da649d354a44` |

CPU、L2 TLB、BTB及预取定义继承已选归档命令：L2 TLB1536 entries/8-cycle、BTB8192、其他参数以生成argv和实际config.json为准。
本次没有在线MAB，不需要I5/I7、reward、epoch等参数。
Base PDIP继承注册定义：512 sets、8 ways、tag10、25% training、NRU、event-trigger、signed delta34；H2DV继承buffered training、shared-base编码、bit-reverse/shared-tail，不混用两套训练定义。

### 1.2 全部28个workload

名称为原生目录名，不使用历史论文别名；本范围没有Verilator。

| 类型 | 数量 | workload |
|---|---:|---|
| BenchBase | 18 | benchbase-auctionmark、benchbase-chbenchmark、benchbase-epinions、benchbase-hyadapt、benchbase-noop、benchbase-otmetrics、benchbase-resourcestresser、benchbase-seats、benchbase-sibench、benchbase-smallbank、benchbase-tatp、benchbase-templated、benchbase-tpcc、benchbase-tpch、benchbase-twitter、benchbase-voter、benchbase-wikipedia、benchbase-ycsb |
| DaCapo | 8 | dacapo-cassandra、dacapo-h2、dacapo-h2o、dacapo-kafka、dacapo-luindex、dacapo-lusearch、dacapo-spring、dacapo-tomcat |
| Renaissance | 2 | renaissance-chirper、renaissance-http |

### 1.3 启动记录：已在运行，不要再次执行

精确已执行argv在根目录`manifest.json`的`launch_argv`中；924条完整gem5 argv在`commands.json`中。
用户最终选择32并行，下面保留可复制命令仅用于记录或未来明确授权的新实验：

```bash
cd /data1/GB/gem5 &&
python3 util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py \
  --reference-commands results/prefetch_reproduction/01_baseline/latest-h2dv-fixed/commands.json \
  --binary results/prefetch_reproduction/01_baseline/latest-h2dv-fixed/binary/gem5.fast \
  --functional-checkpoint-root /data2/cpu_workload/gem5/server_workload/checkpoints/functional/amd64-java \
  --workload all \
  --fixed-only \
  --fixed-ways 4 6 8 12 16 18 \
  --include-l1-only \
  --base-pdip-registry results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
  --include-base-fdip \
  --pdip-measurement-core-only \
  --warmup-insts 10000000 \
  --measurement-insts 100000000 \
  --jobs 32 \
  --timeout 72000 \
  --out "results/prefetch_reproduction/06_running/h2dv-functional28-fixed31-fdip-pdip-core1-10m100m-$(date +%Y%m%d-%H%M%S)"
```

### 1.4 如何只读监视

```bash
cd /data1/GB/gem5 &&
python3 - <<'PY_MONITOR'
from pathlib import Path
from collections import Counter
import json
import sys
sys.path.insert(0, 'util/prefetch_reproduction/plots/03_diagnostics')
from analyze_h2dv_ducb import residual
root = Path('results/prefetch_reproduction/06_running/h2dv-functional28-fixed31-fdip-pdip-core1-10m100m-20261118-131203')
s = json.loads((root / 'status.json').read_text())
print({k: s[k] for k in ('updated_at', 'completed', 'total', 'failed')})
print('states:', dict(Counter(s['arms'].values())))
print('runner/gem5 PIDs:', residual(root))
print('failed:', [k for k, v in s['arms'].items() if v in ('failed', 'skipped')])
PY_MONITOR
```

先看总/每workload status，仅为解释失败或无进展再读对应日志。
run布局示例：

```text
<root>/<workload>/fixed-S256W12/<workload>/simpoint-0/
<root>/<workload>/fixed-L1-only/<workload>/simpoint-0/
<root>/<workload>/base-fdip/<workload>/simpoint-0/
<root>/<workload>/base-pdip/<workload>/simpoint-0/
```

`simpoint-0`仅为复用现有配置脚本的目录格式。`.functional-inputs/simpoints`的`0 0`/权重1是适配索引，不是SimPoint聚类结果；不能称为28个代表性SimPoint或全部程序执行。
`.functional-inputs/checkpoints/<workload>/cpt.SimPoint0`复制m5.cpt与磁盘COW，pmem链接原快照；遵循现有common.prepare_paper_inputs模式，不修改用户原checkpoint。
`inputs.json`保存路径、大小和mtime_ns，没有外部输入内容的完整哈希冻结。不要宣称所有输入内容均已哈希验证。

## 2. 新runner支持与已验证边界

提交`1b76345d58`，只修改以下两个文件，没有改gem5统计或C++，不需要重编译binary：

- `util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py`：新增`--functional-checkpoint-root`，枚举全部原生Java workload；新增`--include-base-fdip`，从新测Base PDIP命令派生FDIP-only。复用原固定矩阵与全局线程池。
- `util/prefetch_reproduction/plots/05_smoke_setup/test_h2dv_runner.py`：新增functional输入适配及33臂配置检查。

验证：Python编译、18项runner测试通过；完整dry-run确认28 workload、每项33臂、924唯一任务、PTW/DB均关闭。

- dry-run：`05_smoke_setup/h2dv-functional28-plan-20261118`，不stage checkpoint，不启动正式gem5。
- 短恢复：`05_smoke_setup/h2dv-functional-restore-20261118`，benchbase-noop、10K预热/10K测量、并行2；五种sets的W4、L1-only、Base PDIP、Base FDIP共8/8完成，完成时间2026-11-18 13:08:23 +08:00，失败0，无残留。
- 实际config证明固定/Base PDIP核间prefetcher个数为1/2/1、FDIP为1/1/1，固定容量正确、PTW/DB关闭、没有控制器、两段统计各10K。
- 短恢复只验证代表workload的恢复与配置，不证明其余27个workload全部能完成100M，也不是924项性能验收。

测试命令：

```bash
python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py &&
python3 util/prefetch_reproduction/plots/05_smoke_setup/test_h2dv_runner.py
```

## 3. 正式完成后的待办：分析器仍需适配

**不要直接调用旧`report_h2dv_fixed_core1.py`接受本次数据。** 它写死11 workload/352项，还从历史归档FDIP取分母。当前runner已经支持新矩阵，但没有完成924项专用验收/分析器。

后续授权分析时，在现有分析工具上适配：

1. 从manifest解析28 workload、33 arms及924项；先确认924/924、失败0、退出码、每项唯一`end of SimPoint interval`、正确10M/100M stats及无残留进程。
2. 每项核对实际config、共同binary、相同输入路径/readfile内容、CPU/非预取参数、PTW/DB关闭；Base FDIP必须所有核无PDIP，Base PDIP与固定点仅core1有PDIP。
3. 使用同batch新测Base FDIP/Base PDIP，逐workload计算31配置的IPC归一化与GeoMean；不读取旧11点baseline作新28点分母。
4. Base FDIP没有PDIP FEC计数器实例，旧`read_metrics()`假定core1存在第二个prefetcher，不能直接用于FDIP。需要从实际配置读取IPC/L2/流量；FEC若无合法计数器应标不可得，不能伪造0或偷换统计来源。
5. 检查metadata reads/hits/misses、bytes及DRAM burst计数闭合；单独检查L1-only backing为0，不把静态gauge当事件求和。
6. 输出每配置/每workload绝对IPC、相对两项baseline speedup、FEC/L2 MPKI（有合法来源时）、core1 L2–L3 payload带宽、系统DRAM读写burst带宽；逐workload选优和统一单几何选优分开。
7. 生成CSV、PNG/PDF热图与GeoMean；更新唯一`EXPERIMENT_RESULTS.md`。只有全矩阵验收通过后才考虑归档/注册，用户尚未要求将此functional矩阵设为默认baseline。

若有失败，不手工改status冒充完成。runner没有resume选项，不在原目录整批重跑；先诊断，再给用户新的限定重试命令。正式实验须用户启动。

## 4. 现行默认固定参考：旧11个SimPoint版本继续有效

当前functional结果未验收，不替换以下参考：

- 固定配置：`01_baseline/latest-h2dv-fixed/`，注册`01_baseline/registry/latest-h2dv-fixed.json`。
- 固定版本：`h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150`。
- Base PDIP：`01_baseline/latest-pdip/`，注册`01_baseline/registry/latest-pdip.json`；版本`pdip-base-event-delta34-core1only-ptwoff-10m100m-20261117-052150`。
- 原11 workload中341固定点和11 Base PDIP已352/352验收，同binary为`c976f7c4…`；core1-only、PTW/DB off、10M/100M。
- Sibench S256W12大幅下降原因未明，保留原点和异常标注，不能为了曲线漂亮删点。
- 历史纯FDIP在`01_baseline/latest-fdip-pdip/baseline-fdip.csv`，与该11点固定参考不是同binary，比较只能描述性；新functional实验会补齐同batch FDIP。
- 配置名SxWy表示H2DV backing几何，不是本地表；容量仅指L2 backing预留，本地表另计。

11点固定IPC逐workload最优（31配置中选）：

| Workload | 最优固定配置 | 相对Base PDIP |
|---|---|---:|
| Noop | S1024W4 | +5.638% |
| Sibench | S512W6 | +1.304% |
| Smallbank | S512W6 | +2.212% |
| TATP | S512W6 | +1.486% |
| TPCC2 | S1024W6 | +3.398% |
| Twitter | S1024W12 | -0.247% |
| Voter | S128W18 | -0.180% |
| YCSB | S128W4 | +0.218% |
| Kafka | S512W8 | +1.905% |
| Tomcat | S128W6 | -0.170% |
| Verilator | S512W8 | +0.522% |
| GeoMean | 逐workload选优 | +1.448% |

原15动作W6/W12/W18逐workload最优GeoMean +1.379%；31配置中统一单几何最高为S1024W6，+0.809%；S256W8为+0.612%。这些均指归档固定运行，不能当作在线MAB收益。

容量与性能图：`03_diagnostics/h2dv-workload-capacity-20261117-v2/`，含`best-capacity-and-speedup.png/pdf`、`per-workload-capacity-sensitivity.png/pdf`、341点和最优11点CSV、validation.json；脚本`plots/03_diagnostics/plot_h2dv_workload_capacity.py`，提交`6672a7bc83`。最优容量5.375–128KiB，只表示实测最优；不能证明最低容量需求或微小差距的统计显著性。

## 5. 近期在线MAB结果与解释边界

### 5.1 连续分层I5/I7：22/22验收

目录：`06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351`。
分析：`analysis-online-20261117/`，含per-workload.csv、geomean.csv、round-winners.csv、configuration-occupancy.csv、validation.json、图。
I5于2026-11-17 01:43:13、I7于04:33:17完成，失败0、重试0；2026-11-18重新校验22点stats/config哈希及独立轨迹重放，无残留。

- 动作为5 sets和W6/W12/W18，共15个；不因默认固定网格31点而自动扩在线动作空间。
- I5 gamma0.990/exploration0.010；I7 gamma0.995/exploration0.005；step50000、切换warmup1000 L2 demand accesses。
- 每轮校准3、sets15、ways9窗口，然后立即重新校准/搜索；没有稳定利用阶段，ways与下轮搜索会清空学习状态。
- 在线参考为当轮S256W12校准计数池化得到的IPC及两路带宽，不是离线Base PDIP；超105%任一路带宽触发一次0.05扣分。
- 相对归档Base PDIP在线IPC GeoMean：I5 **-2.256%**、I7 **-2.275%**；I5总3037窗口/106轮/1623次切换，I7为3078窗口/107轮/1584次切换。
- 在线binary `0be94e5c…`与归档Base PDIP不同，仅描述性对照，没有同binary固定对照。
- 连续分层没有最终锁定配置；只能报最后完整轮胜者/驻留占比，不能报“最终固定性能”。

### 5.2 稳定50/100后软重置：仅I5两组存在

目录：`06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253`。
分析：`analysis-20261118/`，含per-workload.csv、matched-100-vs-50.csv、local-refinement-windows.csv、stage-metrics.csv、validation.json、comparison及configuration-traces图。
脚本`plots/03_diagnostics/analyze_h2dv_softreset.py`，提交`2b99ccf9b9`。

I5-stable50 runner11/11，16:39完成；I5-stable100 runner状态9/11，但11/11原始点独立通过结束标记、ROI计数闭合、SQLite与状态机重放，最后产物更新2026-11-17 19:25。Smallbank/Verilator缺exit-status，不改写原记录；20个已有退出码均0，无相关残留。I7-stable50/100目录不存在，不能称44点已完成，也不能凭猜测解释未进入I7的原因。

| 指标 | I5-stable50 | I5-stable100 |
|---|---:|---:|
| 在线IPC相对归档Base PDIP GeoMean（跨binary描述性） | -0.995% | -0.838% |
| 期末incumbent查询归档固定结果的GeoMean | -0.252% | +0.112% |
| 累计切换 | 323 | 231 |

两组同binary `d7c2ce7b…`，100相对50在线IPC GeoMean **+0.158%**。期末配置查询不是同binary重新固定测量，不等于全程配置，也不能用在线减期末固定结果估算纯切换开销。

| Workload | 50期末incumbent | 100期末incumbent |
|---|---|---|
| Noop | S128W12 | S128W12 |
| Sibench | S64W12 | S128W12 |
| Smallbank | S128W6 | S128W12 |
| TATP | S64W12 | S256W6 |
| TPCC2 | S512W18 | S512W18 |
| Twitter | S64W6 | S64W12 |
| Voter | S128W12 | S128W12 |
| YCSB | S128W6 | S64W12 |
| Kafka | S256W12 | S512W12 |
| Tomcat | S256W12 | S256W12 |
| Verilator | S256W18 | S128W12 |

Twitter-50/Kafka-100在ROI结束时处于局部复测，incumbent不一定是最后实际活动arm；Kafka-100活动arm是S1024W12。

当前机制：初始3/15/9分层后保持胜者50/100个有效epoch；稳定阶段保留并更新DUCB历史；局部复测当前配置、相邻sets、相邻ways，最多5个候选，每个一个新epoch，用这次fresh reward选优，平分保留incumbent。不是每次全局重训；局部fresh reward数组是已披露的最多5槽实现。

观察：稳定阶段降低切换，但单窗口局部比较仍受阶段波动影响。Noop初始S64W12后长时间停留；Smallbank-50首次复测S128W6约0.5640、S512W6约0.5227，容易选错。Tomcat校准IPC0.472646，ways9窗口中7个reward饱和+1，局部5点中4点饱和；Kafka也有饱和。不能据聚合数据证明单一因果、不能用稳定阶段不同指令区间IPC直接推导性能收益。

### 5.3 原始15动作legacy I5/I7

历史目录`06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949`。已讨论I5在线相对Base PDIP GeoMean约-0.563%、期末配置归档固定查询约+0.546%。与分层/软重置区分，不把同名I5当成同一运行。
历史I7有启动失败记录；需按具体目录和exit/log核实，不自动重跑。

## 6. 后续接手约束

- 阅读根`AGENTS.md`和gem5-experiment-results技能；数学表达先读math-unicode技能。
- 工作树有大量不相关修改和未跟踪结果。修改前检查branch/HEAD/status，不reset/clean、不批量add，不覆盖原实验。
- 正式实验由用户启动；代理可做只读监控、构建、单元测试、短smoke、离线分析。
- 运行中冻结的binary和源配置脚本不得修改来“修复”已运行数据；统计错误需按AGENTS停止旧进程组、标无效、修复/重编译、重做smoke、新目录正式重跑。
- 成绩必须区分在线整段IPC、期末选择、归档固定查询、固定重放、每workload离线选优。所有GeoMean注明范围和分母；原始事件计数求和，不对它们取GeoMean。
- 当前924项的同batch新FDIP/PDIP有望消除此前跨binary归一化问题，但仍需完整验收，不预先宣布已解决。
- 默认baseline注册不变；除非用户要求，完成functional实验不自动覆盖latest指针。
- 只维护这一份最新H2DV交接；其他主题交接、历史实验数据和复现记录保留。
