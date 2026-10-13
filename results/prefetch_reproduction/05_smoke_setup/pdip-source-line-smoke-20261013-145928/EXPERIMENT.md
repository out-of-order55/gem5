# PDIP redirect 源行及源 FTQ 查询时间修正

## Identity and timing

- Experiment ID: `pdip-source-line-smoke-20261013-145928`。
- Status: **accepted smoke**；源码、构建、短测试分别验收；没有新正式性能结果。
- Purpose: buf 训练 key 使用 redirect 源分支 PC 所在行，时间使用该动态指令自身源 FTQ 的实际查询时间；每个 FTQ 仍查询自己的 key。
- Hypothesis: `FTQ → DynInst → redirect record` 的动态快照可避免使用后继 FTQ 的 key/time；源 key 不匹配时保留未知时间，不借用目标查询时间。
- Start time: `2026-10-13T14:59:28.614988+08:00` (Asia/Shanghai)。
- Test execution: buffer-on `2026-10-13T15:10:20+08:00`–`2026-10-13T15:10:39+08:00`；buffer-off `2026-10-13T15:11:31+08:00`–`2026-10-13T15:11:50+08:00`。
- End/acceptance time: `2026-10-13T15:17:54.384373+08:00`。
- Invalid predecessor: `pdip-ftq-lookup-buf-v1-20261013-141022` 停止并 rejected，6/11 marker 仅为停止进度，全部测量排除；artifact 已按 AGENTS 删除。拒绝证据见 [rejected-formal.json](rejected-formal.json)。没有启动替代正式测量。

## Source and binary

- Branch: `pdip`；source base: `f4e1fab239d2e6a01c6b74930b589407b7a25725`。
- 实际构建含本次修正及已有 dirty 依赖；`pre-edit/` 保留修改前边界，`task.patch` 只含本次源码/脚本变化，`source-built.patch.gz` 保存实际工作树 tracked source diff。
- Frozen binary: `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/binary/gem5.fast`。
- SHA256: `d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`。
- 配置：FDIP+PDIP `unified-trigger`，512×8，10-bit tag，25% training，primary BTB8192；buffer-on 容量6，PQ margin10cycles，ignore_returns=true；block key、direct target encoding；source-relative、timely-trigger、FEC/ideal/victim-BTB 和 SQL 均关闭。
- 大文本 config/stats/build 和 source patch 在提交中用无损gzip归档，冻结configuration/runner用 `frozen-runtime.tar.gz`；本地原件保留。
- 实际 `config.json`、二进制及8个相关源码 hash 均核对；见 [acceptance-input-hashes.json](acceptance-input-hashes.json) 和 [configured-source-sha256.json](configured-source-sha256.json)。

## Scope and launch

- Workload: compression functional checkpoint，SID0；buffer-on/off 两个短测试，100K test instructions，无额外 warmup。
- Timeout: 每个测试120s；concurrency1，两臂顺序执行；build `-j16`。
- 测试 env/argv 原件：[smoke-commands.json](smoke-commands.json)；实际执行时位于 `06_running/pdip-source-line-smoke-20261013-145928`，验收后移至 `05_smoke_setup`，原 command.json/log 不改写。
- 本次为 smoke，可由 agent 执行；正式 matrix/wrapper/runner/gem5 必须由用户启动，本次没有启动正式测量。

构建、单测：

```bash
cd /data1/GB/gem5
scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16
build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt
```

重新执行短测试应使用新的输出目录；下面的固定目录须尚未存在：

```bash
cd /data1/GB/gem5
pdip_source_recheck=/tmp/pdip-source-line-recheck-20261013-new
test ! -e "$pdip_source_recheck"
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/configuration/svr-simpoint-run-x86.py python3 /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out "$pdip_source_recheck/buffer-on"
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/configuration/svr-simpoint-run-x86.py python3 /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out "$pdip_source_recheck/buffer-off"
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root "$pdip_source_recheck" --out "$pdip_source_recheck/analysis" --redirect-events --queue-margin 10 --ftq-lookup --source-lookup
```

## Statistics and source validation

目标 CPU=`board.processor.cores1.core`，PDIP=`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`；读取唯一/final short-test stats block，核对 actual config。Service core0/core2 没有 FTQ，仍可能有 redirect 通知。

| 改动或指标 | 源字段/实例 | 含义及门禁 |
| --- | --- | --- |
| `pdipLookupKey/Tick → pdipSourceLookupKey/Tick/FtqId → tableKey/lookupTick` | FTQInsert、Fetch、FetchRedirect | 真实源动态 FTQ 快照；query key=源分支key，queryTick≤redirectTick；后继行、未来时间和同PC另一动态实例不得替代 |
| `bufferedTriggerLookups` | 各 PDIP | 修改含义：redirect 入队时绑定源 FTQ 查询证据；与前版“首次后继 FTQ 绑定”分版本 |
| `bufferedTriggerSourceLookupMissing` | 各 PDIP | 新增：源 FTQ 快照缺失；不能提供选择时间 |
| `bufferedTriggerSourceLookupMismatch` | 各 PDIP | 新增：源 key 不匹配或时间无效；不能提供选择时间 |
| Source closure | 各 PDIP | observed=bound+missing+mismatch；buffer-off 全部专用计数0 |
| `bufferedRedirectSeen/Observed/Ignored/Rejected/Duplicate` | 各 PDIP | seen=observed+ignored+rejected+duplicate；admission、去重、Return 和 squash 规则不变 |
| `ftqInsertions/tableLookups/branchBlockLookups/nipLookups` | core1 PDIP | 插入项自身查询；tableLookups=ftqInsertions=branchBlockLookups+nipLookups |
| `bufferedTriggerSelected/TimelySelected/Fallback/LeadCycles` | core1 PDIP | 比较≤6条有效源查询时间；最近timely或最早pre-miss fallback；selected=timely+fallback=samples=sum bins |
| Timing rule | selector，以tick比较 | missTick−sourceLookupTick≥refillTick−missTick+cyclesToTicks(10)；边界、溢出、乱序源时间单测 |
| `bufferedTriggerNoSourceLookups/OriginalRedirect/NoSourceTraining` | core1 PDIP | 没有当前redirect仍查表；original fallback也要求源证据；无有效来源则跳过训练 |
| `prefetchMetricsV2` | core1 FDIP/PDIP/Multi/L1I | 原有请求、translation/PFQ/dequeue、outcome、共享demand/requestor lifecycle闭合均检查；定义不改 |
| SQL/DB | disabled | 不产生SQLite，完整性检查不适用 |

## Validation and evidence

- `gem5.fast` 构建通过：[build.log.gz](build.log.gz)；生产 helper 单测 **27/27**：[unit-tests.log](unit-tests.log)。新增用例覆盖源/后继 key、源查询晚于redirect、同PC不同动态事件、redirect顺序不同于query顺序；保留dedup/squash/边界/overflow测试。
- 两臂 **2/2**，exit0，恰好一个 `end of short instruction test`，非空且正确选择的stats/config文件，100K macro instructions，无timeout/cancel/fatal/panic/assert。
- [validation.json](analysis/validation.json) `valid=true`；FTQ查询、source绑定、admission、selector/histogram及V2闭合通过。
- 正式分析器新增 source closure helper 用真实烟测数据检查全部3个PDIP实例×2臂，并验证人为破坏计数会被拒绝：[analysis-helper-validation.json](analysis-helper-validation.json)。这不等于正式矩阵验收。
- Binary/source hash未变；目标组无runner/gem5残留：[residual-processes.json](residual-processes.json)。Failures0，retries0。

| compression SID0 | FTQ插入=查表 | observed | 源查询绑定 | missing | mismatch | selected | timely | fallback | trainingEvents |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| buffer-on | 117392 | 1641 | 1559 | 0 | 82 | 147 | 147 | 0 | 7 |
| buffer-off | 117401 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 7 |

buffer-on `redirectSeen1674=observed1641+ignored33`；无当前redirect仍查询1046次；`lastTakenTriggers=0`；noEligibleHistory2。82个mismatch仅证明缺少匹配源查询证据，未逐事件追踪具体原因，不据此归因BTB。Service core0 observed858=missing858，bound/FTQ查询/选择/训练全部0；core2为0。

## Completion checking, CSV and figure generation

下面只读取归档数据并写新的派生目录；同一命令完成验收、逐workload CSV和PNG/PDF：

```bash
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928 --out /tmp/pdip-source-line-analysis-recheck-20261013-new --redirect-events --queue-margin 10 --ftq-lookup --source-lookup
```

输出：[per-workload.csv](analysis/per-workload.csv)、[selection-smoke.png](analysis/selection-smoke.png)、[selection-smoke.pdf](analysis/selection-smoke.pdf)、validation.json。图已查看。计数不作GeoMean，没有IPC归一化/accuracy/timelyRate收益结论。

## Final result and limitations

- 完成：构建、27单测、2/2统计smoke；输出归档到 `05_smoke_setup`；原始preflight见 [EXPERIMENT.preflight.md](EXPERIMENT.preflight.md)。
- 训练 key 是源分支行，查询仍由每个 FTQ 插入项独立触发。FTQ 没有实际查询源分支行时不虚构时间，排除该条timing选择和original fallback。
- 仅验证unified-trigger/block/direct profile；context/source-relative尚未验证。仍为6条refill时历史选择、固定10cycles余量；没有候选冻结/cache-ready/动态PQ估计。
- 查询时刻可以早于redirect确定时刻；训练在FEC事后进行。smoke验证实现及统计语义，不能推断正式IPC或因果收益。
- 旧错误后继绑定正式组全部无效；新正式组须新ID、新预检、冻结新binary/config/input后由用户执行wrapper，性能对照baseline须同binary/范围重新测量。
