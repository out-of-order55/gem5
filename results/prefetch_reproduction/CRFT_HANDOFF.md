# CRFT 当前交接文档

更新时间：2026-10-09 13:30（Asia/Shanghai）  
仓库：`/data1/GB/gem5`  
分支：`pdip`  
最近 CRFT 提交：`40108ce7c3` (`Carry CRFT calls through BPU history; validate lifecycle smoke`)

本文是 CRFT 当前实现、验证证据和正式实验的唯一交接入口。正式实验结果必须以实验目录中的 `run-status.json`、逐 workload `gem5.log`、`stats.txt` 和最终 analyzer 输出为准；本文中的运行状态是写作时快照。

## 当前结论

CRFT 已从独立的 `(FTQ ID, call PC)` pending map 改为复用 BPU speculative history 的动态调用身份：

```text
FTQ insert
  -> PredictorHistory.crftCall
  -> BAC predecode
  -> DynInst.crftCall
  -> precise CPU Commit 更新 owner stack
```

BPU history squash 会直接取消对应调用记录；预测 target 被纠正时会使旧记录失效，并创建新的提交身份。CRFT 不再注册独立的 ROB `Squash` listener，也不再按 FTQ 编号扫描 pending map。

该改动已经通过构建、26 项 C++ 测试、2 个 SE smoke、3 个 FS smoke 和 3 个 synthetic lifecycle case。它证明了生命周期闭合和 bounded smoke 行为，尚未证明 11-workload 正式矩阵的最终性能收益。

## 关键源码

| 文件 | 作用 |
| --- | --- |
| `src/cpu/pred/crft_call.hh` | `CrftCallRecord`、共享生命周期计数器、epoch invalidation |
| `src/cpu/pred/bpred_unit.hh` | `PredictorHistory.crftCall` 及 history 析构边界 |
| `src/cpu/pred/bpred_unit.cc` | history squash 和 target correction 的 CRFT cancel |
| `src/cpu/o3/bac.cc` / `bac.hh` | 将 history record 传给 `DynInst` |
| `src/cpu/o3/dyn_inst.hh` | 精确提交阶段保存共享 CRFT record |
| `src/mem/cache/prefetch/crft_call_tracker.hh` | recent trigger FIFO、committed owner stack、readyTick 选择 |
| `src/mem/cache/prefetch/call_region_prefetcher.cc` / `.hh` | FTQ observe、commit owner、训练、请求合并和 lifecycle stats |
| `src/mem/cache/prefetch/call_region_footprint_table.hh` | 使用公共 `CrftTriggerTag`，两 target link 和共享 cond footprint |
| `src/mem/cache/prefetch/call_region_footprint_table.test.cc` | 双 target、嵌套 owner、return、FIFO 淘汰、reset、纠错测试 |

## 生命周期语义

`CrftCallRecord` 是每次动态预测调用的独立身份，包含：

```text
id, triggerTag, ftqId, readyTick, committed, consumed
```

`CrftCallLifecycle` 保存线程级 lifetime 计数和 epoch：

```text
observed
committed
squashed
corrected
discarded
reset
pending
peak
```

完整闭合关系是：

```text
observed = committed + squashed + corrected + discarded + reset + pending
```

其中：

- `committed`：预测 record 在精确 CPU Commit 被正确消费。
- `squashed`：BPU history squash 取消，重复通知只计一次。
- `corrected`：target 或 taken 状态被纠正，旧 readyTick 不会被新 target 复用。
- `discarded`：record 生命周期结束时没有明确 commit/cancel；正式目标是零。
- `reset`：syscall/reset 通过 epoch 使仍被 history 或 DynInst 持有的旧 record 失效。
- `pending`：当前仍有效、未提交的预测 record 数量。

recent FIFO 只保存最多 6 个及时 trigger 候选，不拥有 record 的唯一生命周期。FIFO 淘汰不会取消仍可能提交的调用；因此被淘汰的 record 仍可通过 `DynInst.crftCall` 正确提交并保留原始 `readyTick`。committed owner stack 在 return 后保留外层 owner，后续 conditional FEC 不会写入已关闭的 owner。

## 双 target 结构

ContextTable 使用：

```text
triggerTag = trigger call PC + trigger callee entry
```

每个 context 最多两个独立 `TargetLink`，每个 link 保存：

```text
actualCallTarget
callMask
callConfidence
condConfidence[3]
footprintVersion
generation
```

Function footprint 按 `actualCallTarget` 共享三个 conditional footprint，不保存关系级 call confidence。预测时两个 link 独立判断，实际请求共享 CRFT budget、翻译队列、PFQ 和 request-owner merge。

## 已验证 smoke

验证目录：[`06_running/crft-history-smoke-20261009-1121`](06_running/crft-history-smoke-20261009-1121/EXPERIMENT.md)。

二进制 SHA256：

```text
545509bd56f78b8477c58d996ef717589614ce78a4ef74503b91f23a2b910e7d
```

### FS smoke

| workload | core1 指令 | core0 指令 | hostSeconds | wall 秒 | pending 当前/峰值 | observed | committed | squashed | corrected | CRFT accepted |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TPCC2 SID2 100K | 100003 | 271742 | 7.45 | 25.572 | 0/76 | 23660 | 1813 | 21812 | 35 | 99 |
| TPCC2 SID2 1M | 1000005 | 1917025 | 42.70 | 59.867 | 3/76 | 197297 | 22756 | 174444 | 94 | 4609 |
| Tomcat SID1 1M | 1000003 | 6172 | 9.70 | 27.614 | 3/76 | 78585 | 10144 | 67143 | 1295 | 0 |

三个 FS case 均满足 lifecycle 闭合，`pendingCallsPruned=0`、`pendingCallsReset=0`。Tomcat 的 CRFT requestor MSHR 行因 `pfIssued=0` 被 gem5 省略，validator 使用 emitted total/requestor sum 证明 accepted 为零。

### SE smoke

SE off/on 各有 601 条观察记录：

```text
601 = 301 committed + 299 corrected + 1 squashed + 0 pending
```

FEC-BTB off/on 的 `btbUpdates` 分别为 `0/4`，证明配置开关仍生效。

### Synthetic case

2K、20K、100K live histories 下取消 500 条记录的 measured time 为约 `4.078/5.190/4.798 us`。所有 record 释放后 pending 为零且 lifecycle 闭合。该测试测量直接 record cancel，不代表完整 workload speedup，也不能与旧版 FTQ 全表扫描数字直接比较。

验证产物：

```text
06_running/crft-history-smoke-20261009-1121/analysis/validation.json
06_running/crft-history-smoke-20261009-1121/analysis/lifecycle-smoke.csv
06_running/crft-history-smoke-20261009-1121/analysis/lifecycle-smoke.png
06_running/crft-history-smoke-20261009-1121/analysis/lifecycle-smoke.pdf
06_running/crft-history-smoke-20261009-1121/analysis-se/closure.json
06_running/crft-history-smoke-20261009-1121/tracker-scaling.csv
```

## 正式 11-workload 实验

唯一应继续使用的目录：

```text
results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128
```

配置：

- CRFT only，即 `FDIP + CRFT`，PDIP disabled。
- workload：`verilator`、`kafka.final`、`benchbase-tpcc2.no_security_features`、`tomcat.dacapo-new`、`benchbase-ycsb`、`benchbase-twitter`、`benchbase-voter`、`benchbase-smallbank`、`benchbase-tatp`、`benchbase-sibench`、`benchbase-noop`。
- SimPoint：`0,2,2,1,3,3,3,1,0,0,0`。
- warmup：10M committed core1 instructions。
- measurement：100M committed core1 instructions。
- timeout：每 workload 24000 秒，外层 wall timeout 604800 秒。
- concurrency：16；该 scope 实际 11 个 gem5 jobs。
- binary：目录内冻结的 `binary/gem5.fast`，SHA256 与上节一致。

用户已启动该正式实验。写本文时 `run-status.json` 快照为：

```text
state=running, discovered=11/11, complete=9/11, failed=0, pending=2
pending: benchbase-smallbank/simpoint-1, benchbase-sibench/simpoint-0
```

必须重新读取状态，不要把这个快照当成最终结果：

```bash
cd /data1/GB/gem5
util/prefetch_reproduction/run_experiment.sh status \
  --out results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128 \
  --follow
```

正式实验仍未完成前，不发布 IPC、MPKI、speedup、GeoMean 或因果结论。

## 完成后的验收和分析

所有 11 个 workload 必须同时满足：

1. `gem5.log` 恰好包含一次 `end of warmup, starting to simulate SimPoint`。
2. `gem5.log` 恰好包含一次 `end of SimPoint interval`。
3. `stats.txt`、`config.json`、`config.ini`、`time.txt`、`command.json`、`process.json`、`exit-status.json` 非空。
4. `exit-status.json` 为 `exit_code=0`、`complete=true`、未 timeout/cancelled。
5. 实际 `config.json` 确认 `MultiPrefetcher=[FetchDirectedPrefetcher, CallRegionPrefetcher]`，CRFT 连接 core1，CRFT 512x8、PFQ/TQ 40、request budget 4，FEC-BTB disabled。
6. CRFT lookup/training/request/translation/feedback/demand/accepted closure 通过。
7. lifecycle closure 在 warmup 和 measurement final block 均通过，`pendingCallsPruned=0`。
8. 无本实验 runner 或 gem5 残留进程；SQLite 若产生则 `PRAGMA integrity_check` 为 `ok`。

完成后执行：

```bash
cd /data1/GB/gem5
python3 results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/runtime/verify_inputs.py \
  --root results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128

python3 results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/runtime/analyze_crft_11workloads.py \
  --history \
  --root results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128 \
  --out results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/analysis
```

成功后重点查看：

```text
analysis/crft-per-workload.csv
analysis/validation.json
analysis/crft-summary.png
analysis/crft-summary.pdf
```

只有 `validation.json` 显示 `completed=11/11` 且所有 checks 通过，才可以整理正式结果。CRFT-only 原始 IPC 不应与旧 binary 的 FDIP/PDIP 结果直接归一化；要做性能对比，必须用同一 binary、同一输入、同一 warmup/measurement 和同一配置重跑对照臂。

## 工作树和提交边界

工作树仍包含大量与本任务无关的用户修改、暂存修改和未跟踪实验产物。后续操作必须：

- 不使用 `git reset --hard`、`git clean`、广泛 `checkout` 或 `git add -A`。
- 不覆盖、删除或移动正在运行目录中的正式产物。
- CRFT 本轮已提交为 `40108ce7c3`；不要把既有 PDIP、cache request indexing、TLB、实验脚本等 dirty 修改混入后续提交。
- 当前正式实验的 runner/gem5 必须由用户启动和停止；分析、状态检查和只读验证可由后续 agent 执行。
- 旧目录 `crft-only-11workloads-lifecycle-20261009-1036` 使用旧 binary，不得与本版正式结果混合。

## 未解决问题

1. 正式 11-workload 是否全部完成，以及完整矩阵上的 host time/IPC/MPKI 结果尚未形成最终报告。
2. 本次 smoke 证明了 lifecycle 计数闭合，但没有热点 profile；系统 `perf_event_paranoid=4` 和 Yama 限制了采样/调试器附加。
3. `pendingCallsPeak` 是 lifetime per-thread high-water sum，不是硬件容量；4096 只是 smoke/formal growth guard。
4. 双 target 是容量上限，不是路径判定器；两个 target 同时达到高 confidence 时仍可能增加预取流量。
5. FunctionFootprintTable 按 actual target 共享 cond footprint；不同路径污染问题尚未通过 path class 解决。

## 交接后第一步

先运行 `run_experiment.sh status --out ... --follow` 等待 11/11，然后按本文件的 `verify_inputs.py` 和 `analyze_crft_11workloads.py --history` 验收。未达到 11/11 前，只报告逐 workload 完成状态和失败证据，不生成 aggregate 或 GeoMean。
