# PDIP 虚拟化交接：LRU 单组 11 点，10M warmup +100M ROI

> 检查时间：**2026-10-24T21:23:45.458253+08:00**（Asia/Shanghai，UTC+08:00）。
> 当前交接入口；较早的[2026-10-22交接](PDIP_VIRTUALIZATION_HANDOFF_20261022.md)保留为实现演进记录，其“当前任务/运行状态”不再代表本轮。
> 本文按用户明确要求新增交接说明；统一实验结果仍只维护[EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md)。

## 1. 接手先看：用户当前要求

1. **只运行虚拟化PDIP，普通LRU；不要DRRIP。**
2. 11个固定workload/SimPoint，每任务**10M warmup +100M measurement**；当前只有11个任务，并行11。
3. 普通PDIP和FDIP已经有数据，**不重跑、不覆盖**。虚拟化配置内部仍包含常规FDIP，这是同一方案的组成部分，不是额外FDIP实验臂。
4. 用户随后要求交接；本次未改生产源码、未新启动正式任务、未停止或重启现有进程。
5. **当前实验已启动，不要再次执行launch。** 停止、重跑、扩大实验范围或重建binary均不属于本交接授权。

## 2. 实时状态与证据

- 仓库：`/data1/GB/gem5`；分支：`pdip`；交接前HEAD：`015cf42628c28cc4ce72f2994b8b6a86f7a0802e`。
- 输出：[`06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/`](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/)。
- 实际启动：**2026-10-24T21:19:13+08:00**（run-status记录UTC为`2026-10-24T13:19:13+00:00`）。
- 交接时wrapper状态：`running`；正式完成marker **0/11**；未发布性能aggregate或GeoMean。
- wrapper PID：`1344577`；runner PID/PGID：`1344580`。PID仅是此时快照，后续操作前需重新核对argv、进程组和启动时间。
- 当前11份正式actual config均已生成，**33个L2实例全部LRURP**；交接时未见正式日志fatal/panic/traceback/error。
- 冻结输入hash逐项复核：**0项不匹配**。进程、每workload marker、actual L2策略、时间和scope记录于[handoff-snapshot-20261024.json](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/validation/handoff-snapshot-20261024.json)。
- [`EXPERIMENT.md`](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/EXPERIMENT.md)和统一日志已更新为running；`validation/preflight.md`与准备时的`pre-launch-check.json`是历史准备证据，其中`formal_started=false`不能当作当前状态。

### 已知阻塞：wrapper把smoke日志算入正式scope

交接时wrapper报告：`complete=0, expected=11, discovered=12, incomplete=12, failed=0`。

实际为11份`formal/.../gem5.log`，加上1份`validation/lru-smoke/gem5.log`。后者是已完成的1M功能短测，仅有`end of short instruction test`，没有正式的`end of SimPoint interval`。

根因：`util/prefetch_reproduction/run_experiment.py::snapshot()`对整个输出目录执行`output.rglob("gem5.log")`。`final_state()`要求`incomplete==0`；因此**即便11份正式模拟全部成功，保留的短测日志仍可能让wrapper最终判为incomplete**。当前冻结`runtime/pdip_virtual_only_matrix.py::analyze()`又要求wrapper state=complete且discovered=11，会被此scope问题阻塞。

接手原则：

- 这是监控/验收范围问题，**不能据此说模拟器失败，也不能说11/11已验收成功**。
- 不要把expected-runs改为12；短测不会出现正式marker，且它本来就不是第12项正式测量。
- 不要删除/改名smoke证据、篡改marker或手工把run-status置为complete；不要因此重跑全部测量。
- 不移动或改名正在使用的输出目录，不修改冻结manifest/config/runtime，不因本问题杀掉正常运行的gem5。
- 等正式任务退出后，需使用**显式manifest/`formal/`范围的独立验收**重新核对11个exit、marker、完整ROI、配置、hash、闭合和残留进程；保留原wrapper记录。若修订wrapper或离线分析器，应版本化记录diff/hash，并保留全部原始门槛，不能仅绕过状态检查。
- 后续修复应把formal测量与validation日志分开扫描。这项修复**尚未实施**，当前现成analyze命令可能因上述问题拒绝执行。

## 3. 当前冻结配置

| 项目 | 当前值 |
|---|---|
| 实验臂 | 唯一`virtual-pdip` |
| L2替换 | `--l2-rp lru`，实际`LRURP`；不启用DRRIP |
| 物理L2 | 每核1MiB /16way /64B，1024sets |
| 本地PDIP | 512 entries /8way |
| L2 backing | 40KiB，10B/record，4096slots |
| 普通L2数据预留影响 | set0..639的way0被预留，普通数据剩15ways；其余384sets仍16ways |
| key/profile | unified-trigger；virtual使用buffered训练及source-relative编码 |
| 训练概率 | 25% |
| Buffered trigger | 开启，6项 |
| Target encoding | 开启，60bit payload +2bit confidence配置 |
| Usefulness feedback | 关闭 |
| Return / repeat filter | ignore_returns=true；repeat_trigger_filter=false |
| BTB | 8192项；FEC/ideal-FEC/victim-BTB关闭 |
| L2 TLB | 1536项，8cycles |
| PTW数据cache | 32KiB |
| 测量 | 10,000,000 warmup +100,000,000 ROI，target core1 |
| 并行/超时 | jobs11；24000秒/task；wrapper28800秒 |
| DB | 本轮不开capacity事件DB或PDIP指令DB |

冻结binary：`/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/binary/gem5.fast`。

SHA256：

```text
9cc0aedab12a8f23d8949f8cdda719b41eae7d9c311de313039c3a38d46d5f2b
```

此binary也包含DRRIP支持代码，**不等于本轮使用DRRIP**；选择由命令和actual config证明。binary及生产源证据来自上一轮冻结快照，带有已有dirty依赖，不可仅凭HEAD从干净checkout重建后混用结果。参见`source-evidence/`、`validation/input-sha256.json`、`validation/external-inputs.json`。

### Workload与CLI别名

逻辑标签用于结果目录和baseline CSV匹配；CLI别名可能不同，以冻结manifest和command.json为准，不按名称差异误判漏跑。

| 逻辑workload | 实际`--workload` | SID |
|---|---|---:|
| verilator | `verilator` | 0 |
| kafka.final | `dacapo-kafka` | 2 |
| benchbase-tpcc2.no_security_features | `benchbase-tpcc` | 2 |
| tomcat.dacapo-new | `dacapo-tomcat` | 1 |
| benchbase-ycsb | `benchbase-ycsb` | 3 |
| benchbase-twitter | `benchbase-twitter` | 3 |
| benchbase-voter | `benchbase-voter` | 3 |
| benchbase-smallbank | `benchbase-smallbank` | 1 |
| benchbase-tatp | `benchbase-tatp` | 0 |
| benchbase-sibench | `benchbase-sibench` | 0 |
| benchbase-noop | `benchbase-noop` | 0 |

## 4. 可复制命令

以下均在`/data1/GB/gem5`执行。

### 监控现有运行

```bash
cd /data1/GB/gem5
PDIP_RUN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302
bash util/prefetch_reproduction/run_experiment.sh status --out "$PDIP_RUN" --follow
```

该命令仍显示wrapper当前的全目录扫描口径；`discovered=12`不代表新开了一个实验臂。`pending`是wrapper按expected减complete/failed计算的值，也不表示这些任务尚未启动。

只读检查**正式11项**，避开smoke干扰：

```bash
cd /data1/GB/gem5
python3 - <<'CHECK'
from pathlib import Path
import json
r = Path('results/prefetch_reproduction/06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302')
m = json.loads((r / 'manifest.json').read_text())
for e in m['runs']:
    p = Path(e['run_output'])
    text = (p / 'gem5.log').read_text(errors='replace') if (p / 'gem5.log').exists() else ''
    exited = json.loads((p / 'exit.json').read_text()) if (p / 'exit.json').exists() else None
    print(e['workload'], 'SID', e['sid'], 'formal_marker', text.count('end of SimPoint interval'), 'exit', exited)
CHECK
```

### 启动命令仅作历史记录，当前禁止重复执行

完整wrapper argv已记录于`EXPERIMENT.md`；原准备脚本是：

```text
results/prefetch_reproduction/06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/start-virtual.sh
```

该脚本会启动11项，不是恢复或监控命令；已有运行时不要执行。wrapper的`launch-command.sh`仅保存内部runner argv，**不能拿它绕过标准wrapper重启实验**。

### 全部正式任务退出后

现成分析入口：

```bash
cd /data1/GB/gem5
PDIP_RUN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302
python3 "$PDIP_RUN/runtime/pdip_virtual_only_matrix.py" analyze --root "$PDIP_RUN"
```

**先处理第2节的scope验收阻塞。** 若原命令拒绝，不得直接删除gate。正确输出应为：

- `analysis/performance.csv`：11项IPC、cycles、L1I/L2指标、PDIP与全部预取outcomes。
- `analysis/metadata.csv`：每workload backing/direct/retry计数。
- `analysis/archived-comparison.csv`：11点与GeoMean，现有归档FDIP/PDIP作描述性分母。
- `analysis/validation.json`：全11项完整验收。
- `analysis/IPC.png/.pdf`与`analysis/archived-comparison.png/.pdf`。

只有11/11完成全部验收、无残留进程后，才更新统一结果日志并归档；仍在跑时不得移动目录。若需保留冻结绝对路径，完成后的归档可使用旧目录symlink，但仍需重新验证hash和路径解析。

## 5. 已有FDIP/PDIP数据怎么用

默认数据入口：[`01_baseline/latest-fdip-pdip/`](01_baseline/latest-fdip-pdip/)。

版本：`fdip-pdip-l2tlb1536-ptwoff-10m100m-20261015-215014`；`baseline-fdip.csv`和`baseline-pdip.csv`均为11固定点、10M+100M。registry为`01_baseline/registry/latest.json`。

本轮保留副本于[`baseline-reference/`](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/baseline-reference/)，包括registry、两份CSV和`limitations.json`。不重跑、不覆盖、不按日期自行换分母。

注意这是**跨版本描述性比较**：归档binary SHA=`5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd`，与本轮不同；归档PTW cache关闭，本轮32KiB；普通PDIP采用raw-VA/event-trigger、buf/encoding关闭，虚拟化训练/编码和表层次不同。后续允许按用户要求给已有数据的比值，但必须逐项披露差异，不能宣称是只改变虚拟化的一项受控因果效应。

## 6. 本轮已经验证什么

[LRU smoke](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/validation/lru-smoke.json)：TPCC2 SP2、虚拟化单组1M指令通过，3个L2均LRURP。

| 短测指标 | 值 |
|---|---:|
| metadata reads | 168966 |
| hits /misses | 1105 /167861 |
| writes | 195 |
| reservedBytes | 40960 |
| directHits /issued /squashed | 2164 /1343 /821 |
| directPackets /fills | 167 /99 |
| retry入/出/末尾 | 0 /0 /0 |

metadata、direct、retry、PDIP和MultiPrefetcher accepted生命周期闭合。Python编译、wrapper preflight、11命令dry-run、bash -n、冻结输入hash均通过；交接时还核对了11份正式actual config的全部33个L2。

**短测是功能验证，不是100M性能结果。** `validation/preparation-commit.json`记录提交`015cf42628`和无关index项保护。

## 7. 当前实现语义与计数解释

源码入口：`src/mem/cache/prefetch/pdip_virtual.cc`、`pdip.cc`、`src/mem/cache/pdip_metadata.cc`及`gem5-configs/util/cache_configs.py`。

- source从L1I逐出只结束residency；不自动把metadata写回。dirty本地metadata被替换时才写backing。
- 本地metadata miss后查询backing；命中的lookup-only记录直接解码进入现有instruction-prefetch路径，**不重新填回本地metadata表**。训练更新需要可写本地项，可能恢复/分配并retry。
- 此处“不回填本地表”指metadata；目标指令预取仍由L1I路径消费，不可误写为已实现独立L2 instruction-PQ或L2直接训练更新。
- 异步返回保留source/上下文，不要求原FTQ仍存在；squash或地址空间变化可以取消。
- 当前不是严格exclusive，不是本地/L2并行查找，也不是完整SHIFT硬件实现。记录存入真实预留L2 data blocks，但目录/完整key查找和服务事件属于gem5模型。
- `metadata.misses`是记录不存在，不是DRAM miss；negativeHits是被负缓存挡住的查询，不能又计作backing读取。
- `directIssued`是成功解码返回记录的回调次数，不是发包数；`directPackets`才是相关预取出队包，`directFills`也不自动等于有用。
- `normalPriorityWaits`是metadata让位于普通流量的仲裁延后次数，不是CPU停顿周期。
- `L2 demandMisses::total`包含上游预取以ReadReq进入的请求；CPU取指/数据分量应分别报告。
- PDIP单独timely下降可能包含归属转移，需同时看FDIP+PDIP总量和关键请求时机；不能只看来源标签或累计事件数给收益归因。
- 单个workload可以自然出现0 backing hit、0 direct packet；保留所有点。路径exercise应在smoke和完整套件层面验证，不能为了非零而剔除ycsb或填造统计。

## 8. 历史实验与已知边界

所有数值和逐workload表以[统一结果日志](EXPERIMENT_RESULTS.md)及各目录CSV为准，以下仅用于理解本轮为何运行。

| 历史工作 | 范围/状态 | 已有证据与边界 |
|---|---|---|
| [LRU普通PDIP vs虚拟化1M+10M](06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/analysis/speedup.csv) | 22/22 | virtual/ordinary IPC GeoMean约−0.815%；完整方案配置不同，不是单独虚拟化消融 |
| [容量逐行证据](03_diagnostics/pdip-capacity-line-11point-1m10m-20261024-1418/analysis/line-evidence-v1/per-workload.csv) | 22/22，真实FDIP+monitor-only PDIP，0/40KiB预留 | GeoMean−0.6899%；记录到逐出→同址重取→CPU等待→指令commit；ghost不是16way反事实必hit，等待不能直接当可恢复CPU周期 |
| [DRRIP普通/虚拟化1M+10M](03_diagnostics/pdip-drrip-vs-virtual-11point-1m10m-j22-20261024-202430/analysis/speedup.csv) | 22/22 | GeoMean−0.760764%，10降1升；仍有smallbank/noop L2 miss与服务时间增加，以及twitter/ycsb前端行为变化；不同binary/PDIP源版本不能单独归因为LRU→DRRIP |
| [当前LRU虚拟化10M+100M](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/EXPERIMENT.md) | 正在跑，仅11个virtual任务 | 尚无全套性能结果；不得使用旧DRRIP或1M+10M数据替代本轮 |

用户已明确不要继续DRRIP；**不要把此前建议的四组LRU/DRRIP控制矩阵当作当前待执行任务**。

此前误准备的`06_running/pdip-drrip-vs-virtual-11point-10m100m-j22-20261024-205726/`已标记`SUPERSEDED.json`、`launch-readiness.ready=false`，未启动任何正式测量。不要恢复或执行它；其冻结预检被有意失效，不能与当前数据混合。

## 9. 下一位接手者的顺序

1. 重新核对branch/HEAD/status与本轮run-status；根据manifest逐一检查11份正式日志。先监控，不重启。
2. 等11项正式任务全部退出；检查exit0、无timeout、每项唯一正式marker，最后完整core1 ROI为100M（容差100指令）。
3. 保留原始wrapper异常记录，解决smoke被混入scope的离线验收阻塞；不放松任何11项数据/统计门槛。
4. 检查binary、冻结输入和外部workload身份；actual LRU/PDIP/MMIO/BTB/TLB/PTW参数；metadata/direct/retry/prefetch生命周期闭合；DB完整性（预期无DB）；无残留runner/gem5。
5. 全11项通过后生成每workload CSV、图和合适的GeoMean；与已有FDIP/PDIP比较时标明跨binary/PTW/训练等差异。
6. 将真实完成时间、11/11、失败/重试、残留检查、分析命令和证据写回唯一`EXPERIMENT_RESULTS.md`；完成全部gate才归档。

工作区有大量staged/unstaged/untracked改动，禁止reset、clean、全量git add、覆盖无关结果。若后续修复分析器或wrapper，先看diff/index，只提交有验证的目标文件；构建、smoke、正式性能验收始终分开。分析/绘图工具放`util/prefetch_reproduction/plots/03_diagnostics/`，不要把代码写到数据文件或修改运行中的冻结runtime。

## 10. 主要文件索引

- [本轮EXPERIMENT](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/EXPERIMENT.md)
- [实时run-status](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/run-status.json)、[progress.log](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/progress.log)、[launcher.log](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/launcher.log)
- [manifest](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/manifest.json)、[scope](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/scope.json)
- [冻结input hashes](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/validation/input-sha256.json)、[外部inputs](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/validation/external-inputs.json)
- [交接时只读快照](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/validation/handoff-snapshot-20261024.json)
- [baseline副本/差异](06_running/pdip-virtual-only-lru-11point-10m100m-j11-20261024-211302/baseline-reference/limitations.json)
- [`pdip_virtual_only_matrix.py`](../../util/prefetch_reproduction/plots/03_diagnostics/pdip_virtual_only_matrix.py)：prepare/smoke/analyze；本轮运行依赖其冻结runtime副本。
- [`run_pdip_virtual_matrix.py`](../../util/prefetch_reproduction/plots/03_diagnostics/run_pdip_virtual_matrix.py)：manifest arms决定单组/双组scope。
- 提交：`3afbefbd6b`（DRRIP兼容实现/构建与短测）、`59b056b888`/`4731e6d08e`（离线验收修订）、`e038f6999c`（区间参数化）、`015cf42628`（LRU虚拟化单组/1M smoke/11命令预检）。这些提交不包含所有已存在dirty生产依赖。
