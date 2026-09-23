# 当前实验结果整理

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
