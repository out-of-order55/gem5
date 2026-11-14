# H2DV DUCB 当前交接

更新时间：2026-11-14，Asia/Shanghai。仓库 `/data1/GB/gem5`，分支 `pdip`。
本文只保留本任务当前交接内容；以后更新本文时替换旧内容，不累计版本。
无其他 H2DV 专用旧交接文档需要删除；其他项目交接和原始结果不在本次清理范围。

## 1. 接手先做什么

**132 项正式调参已经由用户启动，正在运行。不要重复启动，不要更换运行中的冻结二进制或覆盖结果。**

当前正式目录：

```text
results/prefetch_reproduction/06_running/h2dv-p0p11-10m100m-20261114-144202
```

2026-11-14T14:45:11+08:00 只读检查快照：

- 启动时间：2026-11-14T14:42:02+08:00。
- 状态文件：完成 0/132，失败 0；状态文件按任务结束更新，不代表窗口无进展。
- 实际 gem5 并行：48；runner PID：1981857。PID 和进度可能很快变化，接手先刷新。
- 12 组参数、11 个 workload，每项 10M warmup + 100M ROI；单任务超时 72000 秒。
- 固定配置复用已有 165 条记录，不重跑固定 sweep；本次只运行 132 个在线任务。
- 目前没有本次正式矩阵的最佳参数结论。短验证成功不等于性能最优。

接手的下一步是监视、等待全部完成，再运行第 7 节验收分析。若用户询问状态，先看 status/monitor；只在需要解释失败时读个别日志。

## 2. 用户目标与约束

- 选择对象是 H2DV 的 sets/ways，源码沿用 E2DV 命名；不是调节预取 degree。
- 15 个动作：sets 为 64、128、256、512、1024；ways 为 6、12、18，按 sets 后 ways 递增排列。a0 为 S64W6，a14 为 S1024W18。
- 保持 bit-reverse 映射和 shared-tail 模式；所选 ways 都是完整六记录物理行的整数倍，因此本矩阵无不足六记录的 tail。
- sets 增加时保留共同完整 backing 物理行；不搬迁旧记录、不增加 full-source backing side array。旧桶中的部分记录可能暂时不符合新索引，靠后续训练和替换恢复，不能宣称扩容后全部旧记录仍可达。
- 切换保留 L1 local 预取表，不全清；negative/miss cache 等控制状态的清理不等于 local 表被清空。
- 扩大 metadata 保留区仍可能驱逐普通 L2 行并产生脏写回；drain 和切换成本继续模拟。
- 仅 measurement core 1 动态切换，其他 core 固定 S256W12；初始/reference 为 S256W12。
- 奖励指标仍为 FEC miss MPKI、L2 demand miss MPKI、L2–L3 bandwidth、DRAM bandwidth。IPC 记录并报告，不加入当前奖励。
- PTW cache 关闭，L2 TLB 1536 entries / 8-cycle lookup；其他 CPU、预取和 workload/SimPoint 参数继承已选 reference argv。
- 关键评价：把 DUCB 最终选中的几何配置在固定运行中的指标与固定最优比较。在线 ROI IPC 另报，不能把在线动态执行与固定最优的差异直接解释为选择质量。
- 不得修改或重跑固定测量来简化新矩阵；跨 binary 复用必须披露版本差异。
- 正式实验由用户启动；代理可运行构建、测试、smoke 和只读检查。工作树有大量无关修改和未跟踪数据，禁止 reset/clean、广泛删除、批量提交。

## 3. 实现与提交

代码 HEAD（交接文档提交前）：`b15c42d8a9c6daf83851b1b05d9c2d36d116f84b`。

| 提交 | 内容 |
|---|---|
| `1308ece248` | 可调四项奖励权重；复用 accepted fixed 数据；带宽/无带宽两组调度 |
| `01c6ba5340` | SQLite 记录每窗口和 15 个动作决策状态；仅 DUCB DB 模式；真实 paired smoke 重放通过 |
| `b15c42d8a9` | P0～P11 全部策略；一个全局线程池调度；监视/验收/热图；12 策略真实短验证通过 |

正式运行冻结二进制：

```text
06_running/h2dv-p0p11-10m100m-20261114-144202/binary/gem5.fast
SHA256 0b792961619f88a10a71835ba0d07c775305bfea649552bef7c94ab59f40e06c
```

路径相对 `results/prefetch_reproduction/`。每个 workload 的 binary 链接到总目录冻结副本。运行配置以该目录 manifest、commands 和实际 config.json 为准，不以将来变化的 build/X86/gem5.fast 为准。

主要源码与工具：

| 文件 | 作用 |
|---|---|
| `src/mem/cache/prefetch/h2dv_ducb.hh` | 15 动作 DUCB、奖励和权重检查 |
| `src/mem/cache/prefetch/h2dv_bandit.cc/.hh` | snapshot、drain/预热/测量窗口、切换、指标采集 |
| `src/mem/cache/prefetch/h2dv_trace.cc/.hh` | 单实例 SQLite、窗口/动作状态原子提交 |
| `src/mem/cache/pdip_metadata.hh/.cc` | bit-reverse 行映射及共同完整行保留 |
| `src/mem/cache/prefetch/pdip_virtual.cc` | 重配置提交、local 表保留 |
| `gem5-configs/svr-simpoint-run-x86.py`、`gem5-configs/util/arguments.py` | measurement core 1 控制器、CLI、其他 DB 冲突检查 |
| `util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py` | 参数矩阵、fixed 复用、冻结 binary、全局并行调度 |
| 同目录 `monitor_h2dv_ducb.py`、`h2dv_trace.py` | 实时进度、只读 SQLite；兼容历史 CSV |
| 同目录 `analyze_h2dv_ducb.py`、`h2dv_ducb_metrics.py` | 验收、共同目标排名、selected fixed 指标、热图 |
| `util/prefetch_reproduction/plots/05_smoke_setup/validate_h2dv_ducb.py` | 独立奖励/DUCB 重放、数据库和 ROI 闭合 |
| 同目录 `test_h2dv_runner.py`、`validate_h2dv_tuning.py` | stub 调度/报告测试、12 策略真实短验证 |

DUCB 算术和记录为宿主机零模拟周期操作；真实 metadata drain、普通行驱逐和切换保留其模拟成本。不能把本实现当作已评估硬件算术延迟、功耗或面积的控制器。

## 4. 窗口、奖励和选择语义

每个有效测量窗口只更新一次 DUCB：

```text
全部动作：nᵢ ← γ · nᵢ
当前动作 a：nₐ ← nₐ + 1
当前均值：rₐ ← rₐ + (R − rₐ) / nₐ
Pᵢ = rᵢ + c · √(ln(max(1, Σ nⱼ)) / max(10⁻¹², nᵢ))
```

先按动作编号探索所有未尝试动作，然后选最大 Pᵢ；相同分数保留较小编号。未选动作均值不变、有效次数折扣。无效窗口不折扣、不更新、保留当前动作。`best_arm` 按最终学得均值选，不按 UCB 分数或最后一个动作选。没有自动冻结为某个“稳态”的机制。

有切换时：等待切换 commit/drain 完成，然后跳过指定 warmup accesses，再测量本窗口余下 accesses。没有切换时整个 step 都测量，不重复跳过预热。被排除的指令、周期等仍记录，用于全 ROI 闭合和在线 IPC；排除评分不代表切换损失从整体性能中消失。最终未完成窗口只进入 summary，不训练。

FEC/L2 改善项：clip((reference MPKI − window MPKI)/scale, −1, 1)。scale 使用 reference 中 max(reference MPKI, 1)。带宽项：reference 大于零时 clip(1 − window bandwidth/reference bandwidth, −1, 1)，reference 为零时该软项为零。四项权重加和后限制在 −1 到 1。

本矩阵全部关闭超过参考带宽 105% 时强制 −1 的硬惩罚；P10/P11 保留软带宽项，其他组带宽权重为零。违规标志和流量仍然统计。

指标来源：

- FEC：core 1 PDIP 的 `finalizedFECs`，不是任意同名 FEC 计数器；按 committed instructions 归一成 MPKI。
- L2：core 1 L2 `demandMisses`，不是全部预取 miss。
- L2–L3：core 1 L2 mem_side 与 L3 cpu_side 的 crossbar `pktSize` payload bytes / elapsed ticks；不是 L2 内部 metadata 阵列 bytes。
- DRAM：系统所有 memory controller 的 issued read/write burst bytes / elapsed ticks，含其他 core 流量。
- IPC：该评分区间 committed instructions / core 1 CPU `.numCycles`，不是 instructions / elapsed ticks。

## 5. 完整参数表

每行是一个独立在线 policy，不是新的 H2DV 动作空间。窗口/预热单位均为 L2 demand access。奖励权重顺序：FEC、L2、L2–L3、DRAM。

| 参数组 | 窗口 | 切换预热 | γ | c | 四项权重 |
|---|---:|---:|---:|---:|---|
| P0 | 20000 | 1000 | 0.995 | 0.10 | 0.60 / 0.40 / 0 / 0 |
| P1 | 10000 | 1000 | 0.995 | 0.10 | 0.60 / 0.40 / 0 / 0 |
| P2 | 50000 | 1000 | 0.995 | 0.10 | 0.60 / 0.40 / 0 / 0 |
| P3 | 20000 | 1000 | 0.99 | 0.10 | 0.60 / 0.40 / 0 / 0 |
| P4 | 20000 | 1000 | 0.999 | 0.10 | 0.60 / 0.40 / 0 / 0 |
| P5 | 20000 | 1000 | 0.995 | 0.05 | 0.60 / 0.40 / 0 / 0 |
| P6 | 20000 | 1000 | 0.995 | 0.20 | 0.60 / 0.40 / 0 / 0 |
| P7 | 20000 | 3000 | 0.995 | 0.10 | 0.60 / 0.40 / 0 / 0 |
| P8 | 20000 | 1000 | 0.995 | 0.10 | 0.50 / 0.50 / 0 / 0 |
| P9 | 20000 | 1000 | 0.995 | 0.10 | 0.70 / 0.30 / 0 / 0 |
| P10 | 20000 | 1000 | 0.995 | 0.10 | 0.57 / 0.38 / 0.025 / 0.025 |
| P11 | 20000 | 1000 | 0.995 | 0.10 | 0.54 / 0.36 / 0.05 / 0.05 |

`--tuning-suite p0-p11` 自动定义上述全部参数，并禁止同时传单独窗口/gamma/c/权重覆盖，避免命令与参数组含义不一致。此前讨论的两个匹配历史衰减速度的联合配置不在此次范围中；本次是 132 项，不是 154 项。

workload：benchbase-noop、benchbase-sibench、benchbase-smallbank、benchbase-tatp、benchbase-tpcc2.no_security_features、benchbase-twitter、benchbase-voter、benchbase-ycsb、kafka.final、tomcat.dacapo-new、verilator。每个使用 reference commands 保存的一个 SimPoint，不是全部 SimPoint。

## 6. 已有数据和验证证据

复用 fixed 和 reference：

```text
results/prefetch_reproduction/06_running/h2dv-ducb-all-nobw-10m100m-20261113-225454
results/prefetch_reproduction/06_running/e2dv-bitreverse-20261113-131144/commands.json
```

旧完整运行含 11 个 workload，每项 15 fixed + 1 online，共 176 项，已经验收。本次只复用其中 165 fixed 及 S256W12 reference，不将旧在线结果作为 P0～P11 结果。旧目录名字 nobw 当时表示关闭硬惩罚，原四项软奖励仍含带宽，不可把历史结果标成纯无带宽 reward。

旧 fixed binary SHA256：`5c3509f5aa0e2b5dc523df97a5ff9232c4e472a74855da05bee070c131cd2b08`。与本次 binary 不同；manifest 的 `reused_fixed`、reference 的 `controller_binary_sha256` 和每 workload `reused-fixed-commands.json` 披露此差异。selected fixed 排名属于用户指定的跨版本数据复用，不能称同 binary 重测受控性能比较。

已通过：

- SQLite build：`/tmp/h2dv-sqlite-build-20261114-v2.log`；此轮参数矩阵仅修改 Python，无新 C++ 行为。
- 9 项调度/报告测试：`python3 util/prefetch_reproduction/plots/05_smoke_setup/test_h2dv_runner.py`；最后日志 `/tmp/h2dv-p0p11-tests-final-20261114.log`。含 132 task 全局池、不重跑 fixed、失败隔离、精确参数转发、共同固定目标和热图。
- Python 编译和任务文件 `git diff --check` 通过；不能声称整个脏工作树的 diff check 都干净。
- 12 policy 真实 verilator 短验证：100K warmup + 12M ROI，完成时间 2026-11-14T14:35:28+08:00；12/12、0 失败、0 重试、0 fixed runs、无残留进程。

短验证证据：

```text
results/prefetch_reproduction/05_smoke_setup/h2dv-p0p11-smoke-20261114-1423/validation.json
```

原 `06_running` 路径保留 symlink。窗口数依次 P0～P11：53、105、21、53、53、54、54、53、53、53、53、53。每组覆盖全部 15 arms；每窗口 15 条 arm_states。所有实际参数、奖励分解、前后次数/均值、初始化和 UCB 选择、IPC、数据库 integrity/foreign keys、计数器 measured/excluded/tail 闭合通过。该短验证只验证实现，不用于正式参数收益排名。

## 7. 当前运行的监视与最终验收

在新 shell 中先设置当前实际目录。不要执行新启动命令：

```bash
cd /data1/GB/gem5
run_root="results/prefetch_reproduction/06_running/h2dv-p0p11-10m100m-20261114-144202"

python3 util/prefetch_reproduction/plots/03_diagnostics/monitor_h2dv_ducb.py \
  --experiment "$run_root" --interval 10
```

总 `status.json` 保存 completed/total/failed；`commands.json` 保存 132 条具体 argv/run/workload/arm。`submitted` 包含线程池排队，实际并行看 monitor 的进程检查。每项 `exit-status.json` 和 `gem5.log` 是模拟完成证据。总日志是 `${run_root}.log`。

全部模拟结束后：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_h2dv_ducb.py \
  --experiment "$run_root" --out "$run_root/analysis"
```

该命令会按 12 个参数组、11 个 workload 独立验收，核对冻结 binary、实际 config、命令、统计块、完成标记、SQLite、重放和 ROI 闭合；未全完成或仍有进程时拒绝接受。所有组必须引用相同 fixed stats hashes。

主要分析产物：

```text
analysis/online-P0/<workload>/acceptance.json
analysis/online-P0/<workload>/metrics.csv
analysis/online-P0/<workload>/arm-learning.csv
... online-P1 到 online-P11 同结构 ...
analysis/selection-comparison.csv
analysis/selection-comparison.png
analysis/selection-comparison.pdf
```

最终共同目标始终是无硬带宽惩罚的 FEC 0.60 / L2 0.40 固定测量 reward。比较 selected fixed rank、距 fixed best 的分差、selected fixed 四项指标和 IPC；另报 online IPC、窗口数、切换/保留窗口。不要对每个候选改用自己的奖励权重重新定义“最优”。固定 reward best 也不必然等于 IPC best。

`selection-comparison` 两张热图在同一图中分别表示排名和分差；每个 workload 都有数值。正式验收前不发布部分总收益、GeoMean 或“最佳参数已经确定”。全部完成后报告完成时间、132/132、失败/重试和无残留检查，再考虑归档；运行中不得移动目录。

如果有失败，先诊断对应 exit-status/log；当前 runner 不提供 resume 参数，不能在原目录重跑整矩阵或手工改 status 伪装完成。需要重试时使用新的唯一目录并记录范围；未修复失败前不接受总矩阵。

## 8. SQLite 结构与查询

每个任务一个 DB，不是 132 个进程共写一个 DB。路径：

```text
<run_root>/<workload>/online-P<N>/<workload>/simpoint-<sid>/h2dv.sqlite
```

Runner 自动传 `--h2dv-ducb-only-db`，禁止其他 PDIP debug、MSHR、PHR、capacity 等事件 DB 同开。每次模拟只有 DUCB DB；gem5 的 config/stats/log/runner JSON 仍保留。新在线运行不生成 `h2dv-windows.csv` 或 `h2dv-summary.json`；验收后派生分析 CSV 是独立产物，不是在线窗口 CSV。

| 表/视图 | 含义 |
|---|---|
| `windows` | 42 列：完整窗口、有效测量区间 raw counters、IPC、四项指标、奖励分解、violation/hard_penalty、切换/预热/排除信息、next_arm |
| `arm_states` | 每窗口 15 行；更新前后次数/均值/样本数、total_count、探索 bonus、UCB、selected、best_mean |
| `decisions` | windows 加 selection_reason：initialization、ucb 或 invalid-retain |
| `metadata` | schema、参数、reference/scale/weights、完整统计来源路径和单位 |
| `summary` | ROI finish 后一个 JSON 行：最终 best_arm、全动作状态、excluded_delta、partial_delta、partial_phase |

一次窗口和全部动作状态在一个事务内提交，可运行中只读查询。DELETE journal 没有常驻 WAL/SHM，提交期间可能短暂出现 rollback journal；不要把它当成第二个数据库。记录和每窗口 commit 增加宿主写盘开销，不增加模拟周期。未试过的动作 UCB/bonus 为 SQL NULL，其选择来自初始化轮询。`before_*` 为本窗口观察更新之前，普通 mean/count 等为更新后、apply(next) 之前。

例：Noop 的 P0 最近窗口与最后一次完整决策：

```bash
db_path="$run_root/benchbase-noop/online-P0/benchbase-noop/simpoint-0/h2dv.sqlite"

sqlite3 -readonly -header -column "$db_path" "
SELECT window,sets,ways,fec_mpki,l2_mpki,
       l2_l3_bytes_per_tick,dram_bytes_per_tick,
       ipc,reward,next_arm,selection_reason
FROM decisions ORDER BY window DESC LIMIT 10;

SELECT arm,sets,ways,before_count,discounted_count,
       before_mean,mean,exploration_bonus,ucb,selected,best_mean
FROM arm_states
WHERE window=(SELECT MAX(window) FROM windows)
ORDER BY arm;
"
```

带宽字段单位是 bytes/tick；转 GB/s 使用该运行 stats 的 simFreq。不要把 bytes/tick 直接标为 GB/s。

## 9. 已有诊断结论及限制

旧分析位于复用数据目录的 `analysis/bandwidth-diagnosis-v2/`、`analysis/weight-search-20261114/`、`analysis/configuration-heatmaps/` 和 `analysis/best-comparison/`。这些是历史轨迹分析，不是本次矩阵结果。

- 关闭硬惩罚不代表去掉带宽软奖励。历史上带宽项会影响部分 workload 的最终选择，但不能解释全部选错。
- 短 demand-access 窗口与 whole-ROI reference 对比存在 phase/窗口时长偏差；FEC 和带宽项 clip 饱和会损失区分能力。
- L2–L3 与 DRAM 项可能强相关；系统 DRAM 还有其他 core 的噪声。
- 反事实只重算历史 CSV/DB 的权重，不会生成新策略下的访问和切换轨迹，不能作为新 rollout 结论。
- 未选动作均值可能陈旧；窗口变长也改变按访问次数衡量的遗忘速度。P0～P11 为有限单因素扫描，不是全部参数组合的穷举或泛化证明。
- 原有 `analyze_h2dv_bandwidth.py` 保留历史原权重分析语义，不应直接用它解释新的 12 组任意权重。当前正式入口使用 `analyze_h2dv_ducb.py`。

## 10. 启动命令复现记录（当前已经运行，勿重复执行）

仅供后续复现实验；若确实需要新实验，输出目录必须唯一。当前实际启动 argv 已保存于正式目录 manifest，132 条命令在 commands.json。

```bash
cd /data1/GB/gem5
run_root="results/prefetch_reproduction/06_running/h2dv-p0p11-10m100m-$(date +%Y%m%d-%H%M%S)"

nohup python3 util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py \
  --reference-commands results/prefetch_reproduction/06_running/e2dv-bitreverse-20261113-131144/commands.json \
  --reuse-fixed-experiment results/prefetch_reproduction/06_running/h2dv-ducb-all-nobw-10m100m-20261113-225454 \
  --workload all \
  --binary build/X86/gem5.fast \
  --out "$run_root" \
  --jobs 48 --timeout 72000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --tuning-suite p0-p11 --no-bandwidth-penalty \
  >"${run_root}.log" 2>&1 &

echo "$run_root"
```
