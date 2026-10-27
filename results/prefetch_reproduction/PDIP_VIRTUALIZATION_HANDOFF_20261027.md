# PDIP 位移编码与四配置重测交接

更新时间：2026-10-27，Asia/Shanghai。本文按用户要求建立交接入口；实验结果继续统一记录在 [EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md)。

## 1. 接手时先看这里

当前有效版本是 **`fdip-pdip-event-trigger-delta34-44k-4096-v6`**。所有模式，包括 target encode，都保存 **有符号 cache-line 位移**。绝对 VA34（v4）及 line XOR（v5）均为历史版本，不能用于解释或替代本轮性能数据。

用户已启动四配置正式实验，**不要再次执行同目录 launch.sh**。2026-10-27T15:39:24+08:00 的 wrapper 快照：

| 项目 | 状态 |
|---|---|
| 实验目录 | `06_running/pdip-delta34-four-arm-20261027-152820/` |
| 正式启动时间 | 2026-10-27T15:38:24+08:00 |
| wrapper 状态 | running |
| 已发现／完成／失败 | 44／0／0，共44任务 |
| 日志独立检查 | 四组各11份日志，0份完成，无 fatal/panic/Traceback |
| 进程独立检查 | 1个wrapper、1个runner、44个实际gem5进程 |
| 并行／单任务超时 | 44／12000秒 |

这是启动初期的时间点快照，后续状态必须重新查询。`incomplete=44` 表示尚未满足完成标记，不等于44个任务失败。预检和静态验证文件中的“formal_not_started”描述的是启动前状态，不代表当前状态。

下一步是监控本轮、完成44/44验收并分析；当前没有正式性能结论。

## 2. 用户已确认的目标语义

64B cache line 下：

```text
训练：delta = (targetVA >> 6) - (sourceVA >> 6)
预测：targetVA = ((currentSourceVA >> 6) + signExtend(delta)) << 6
```

- source 是对应训练/查找的 trigger/source VA line，不应笼统替换为任意指令PC。
- 默认固定34位二补码，**包含符号位**，范围为 `[-2^33, 2^33-1]` 行，即 `[-512GiB, +512GiB-64B]`。
- target 本身超过34位不构成拒绝；只有相对位移装不下才拒绝并计数，禁止截断。
- 位移按完整 unsigned64 VA 的行号作差；不去掉 canonical 高位，也不把用户/内核的大距离环绕成小距离。
- delta=0 用作空槽，同source/target行不训练。
- target encode 也保存位移，以包含符号位的最小有符号宽度放入原有payload。metadata读取必须符号扩展，resize/rebase/prune必须保持负数。
- 全部解码为完整VA后走原指令MMU：L1 ITLB → shared L2 TLB → walker → PA → I-cache；没有活动PA/full-raw64域选择器。

源码入口：

| 文件 | 作用 |
|---|---|
| [pdip_target_encoding.hh](../../src/mem/cache/prefetch/pdip_target_encoding.hh) | 位移计算、signed width、符号扩展、解码及payload容量 |
| [pdip.cc](../../src/mem/cache/prefetch/pdip.cc) | 训练、预测、拒绝计数、overflow DB、翻译 |
| [pdip_virtual.cc](../../src/mem/cache/prefetch/pdip_virtual.cc) | 本地表与backing记录的pack/unpack |
| [pdip_metadata.cc](../../src/mem/cache/pdip_metadata.cc) | 实际backing槽位、跨line读写及替换 |
| [pdip_baseline.py](../../util/prefetch_reproduction/pdip_baseline.py) | runner/analyzer公共配置定义 |
| [run_pdip_delta_four_arm.py](../../util/prefetch_reproduction/plots/03_diagnostics/run_pdip_delta_four_arm.py) | 本轮44任务、冻结校验及完整验收分析 |

## 3. 四组实际配置及存储口径

本轮只跑以下四组；各组都含公共FDIP，不另跑FDIP-only。

| arm | 主表／本地表 | backing | 训练与目标格式 | 替换 |
|---|---|---|---|---|
| `base` | 主表4096项，512sets×8ways | 无 | event-trigger，25%，固定signed34，无confidence | NRU |
| `direct` | 本地0项 | 44KiB，4096项 | event-trigger，25%，固定signed34，无confidence | NRU |
| `hier` | 本地512项，8ways | 44KiB，4096项 | event-trigger，25%，固定signed34，无confidence | NRU |
| `hier_buffer_encode` | 本地512项，8ways | 40KiB，4096项 | buffered-trigger，25%，buffer6/margin10cycles；variable signed payload60/confidence2，event-trigger OFF | max-confidence |

默认固定记录：`valid1 + tag10 + NRU1 + 2*(delta34 + mask4) = 88bit = 11B`；4096项正好 **44KiB**。base主表和direct/hier backing都按此口径。

hier本地512项的行数据另有至少5.5KiB，控制/context等状态另计，不能把整体称作总面积44KiB。第四组保留可变payload布局：78bit有效记录、10B stride、4096槽=40KiB backing；另有本地表及控制状态。它与前三组不是等总面积或单变量对照。

共同参数：BTB8192，忽略Return，repeat filter OFF，target feedback OFF，L1 ITLB/DTLB各64项，共享L2 TLB1536项/8cycles，PTW data cache32KiB，L2 1MiB/16ways/LRU。实际 `config.json` 才是配置证据。

## 4. 已验证的真实地址例子

以下来自v6短测DB/CSV，不是本轮正式结果：

| source VA | target VA | 位移（行） | signed bits | 结果 |
|---|---|---:|---:|---|
| `0xffffffffc0` | `0x10000000000` | +1 | 2 | 接受；跨1TiB边界仍是近目标 |
| `0x10000010040` | `0xffffff0080` | -2047 | 12 | 接受；负位移正确恢复 |
| `0xffffffff81a00180` | `0x7f16314a58c0` | -288228192785880739 | 59 | 拒绝；固定34位装不下，可变模式59+mask4+conf2=65也超过60bit |

证据：[address-examples.csv](06_running/pdip-delta34-44k-verified-20261027-151215/analysis/address-examples.csv)。前两类成功例子已覆盖base/direct/hier。不能把第三类拒绝解释为“所有高VA拒绝”，也不能凭短测推算全部11点的发生比例。

## 5. 代码、binary与冻结边界

- 分支：`pdip`。
- 当前HEAD／runner提交：`23cd23b4b0ec62c841dd7e433e2687abef54706d`。
- signed codec及测试提交：`4b09c885d42a5dbf2675e2ee225da00857c28a96`。
- 实际binary：`06_running/pdip-delta34-four-arm-20261027-152820/binary/gem5.fast`。
- SHA256：`e59280a8da4803b6aea975aaaa8dcbc7448e832fee88dca1aeae81c8e0422b8b`。
- 完整集成依赖已有dirty工作树；不能仅checkout上述独立提交就声称复现完整binary。已有暂存/未暂存/未跟踪改动均需保留。
- 本轮有冻结的 `runtime/`、`configuration/`、`inputs/quick-points.csv`、44条 `dry-run-commands.json`、binary及 `source-evidence/`。`provenance.json` 校验119项冻结文件和72项外部输入身份，其中小输入另校验SHA256。
- 正式运行和分析使用本轮冻结runtime/config/binary；不要用工作树脚本代替，也不要修改冻结文件使其“适配”已有结果。

主要记录：[EXPERIMENT.md](06_running/pdip-delta34-four-arm-20261027-152820/EXPERIMENT.md)、[provenance.json](06_running/pdip-delta34-four-arm-20261027-152820/provenance.json)、[runner-commit.json](06_running/pdip-delta34-four-arm-20261027-152820/source-evidence/runner-commit.json)。

## 6. 验证已完成到哪一步

| 层次 | 已有证据 | 限制 |
|---|---|---|
| 构建与单测 | v6构建、12项C++测试、两类ASan/UBSan fixture通过 | 不是正式性能测量 |
| 固定backing fixture | 4096槽、640次跨line记录、NRU、160次正负payload往返 | 无额外目录假装表容量 |
| 可变payload fixture | 165次往返、164次拒绝、4096槽、6项反馈检查 | 验证有符号宽度和存取 |
| SE/FS短测 | SE14/14、Twitter SP3/1M FS6/6，SQLite26/26 | v6原验证集，含非本轮arm组合 |
| 第四组补充FS短测 | 训练640，buffer选择12734，翻译179072，payload拒绝108，固定宽拒绝0；SQLite3/3 | 专门覆盖buffer+encode实际组合 |
| 正式前检查 | 12项静态gate、44并行dry-run、shell/Python语法、jobs45拒绝、五类错误配置拒绝 | 只验证准备和检查器，不代表44个正式任务完成 |

所有配置core的翻译、预取生命周期、FTQ、TLB/PTW、metadata关系已在短测检查。第四组的实际DB `delta_lines/delta_width` 与完整VA作差及计数一致。

证据：

- [原v6验收](06_running/pdip-delta34-44k-verified-20261027-151215/validation.json)、[逐短测CSV](06_running/pdip-delta34-44k-verified-20261027-151215/analysis/per-run.csv)、[复核命令](06_running/pdip-delta34-44k-verified-20261027-151215/validation-commands.sh)。
- [第四组补充短测](06_running/pdip-delta34-four-arm-20261027-152820/smoke/validation.json)、[静态检查](06_running/pdip-delta34-four-arm-20261027-152820/validation/static-checks.json)。

## 7. 正式输入与命令

每任务core1 warmup10M、ROI100M；以下11点各跑四组，共44任务：

| workload | SimPoint |
|---|---:|
| verilator | 0 |
| kafka.final | 2 |
| benchbase-tpcc2.no_security_features | 2 |
| tomcat.dacapo-new | 1 |
| benchbase-ycsb | 3 |
| benchbase-twitter | 3 |
| benchbase-voter | 3 |
| benchbase-smallbank | 1 |
| benchbase-tatp | 0 |
| benchbase-sibench | 0 |
| benchbase-noop | 0 |

并行44由用户明确指定，覆盖本次skill默认16。单任务12000秒已写入根AGENTS.md，本轮wrapper全局wall-timeout86400秒。二者分别限制单任务和整个实验。

当前已经运行，下列启动命令仅用于复现记录，**不要对本目录重复执行**：

```bash
cd /data1/GB/gem5
EXP="$PWD/results/prefetch_reproduction/06_running/pdip-delta34-four-arm-20261027-152820"
bash util/prefetch_reproduction/run_experiment.sh run \
  --out "$EXP/formal" \
  --expected-runs 44 --jobs 44 --interval 30 --wall-timeout 86400 -- \
  python3 "$EXP/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_delta_four_arm.py" \
  --root "$EXP" --action formal --jobs 44 --timeout 12000
```

当前应执行的监控命令：

```bash
cd /data1/GB/gem5
EXP="$PWD/results/prefetch_reproduction/06_running/pdip-delta34-four-arm-20261027-152820"
bash util/prefetch_reproduction/run_experiment.sh status --out "$EXP/formal" --follow
# 等价：bash "$EXP/monitor.sh"
```

全部完成且wrapper退出后，验收、CSV及PNG/PDF同一命令生成：

```bash
cd /data1/GB/gem5
EXP="$PWD/results/prefetch_reproduction/06_running/pdip-delta34-four-arm-20261027-152820"
bash "$EXP/analyze.sh"
```

分析输出目录须尚不存在；如需重复分析，给冻结runner的 `--action analyze --out` 指定新的输出目录，避免覆盖。

## 8. 完成验收、指标与后续任务

必须全部满足才能发布整体性能、coverage或GeoMean：

1. 恰好44个任务，每项exit0、无timeout/cancelled，日志唯一 `end of SimPoint interval` 及warmup边界；空stats或只有stats都不算完成。
2. `command.json` 与冻结argv一致；实际config通过各arm检查；两个stats块分别10M/100M，允许指令边界最多+12；报告最终ROI/core1。
3. 位宽/拒绝直方图、翻译、FTQ、预取生命周期、TLB/PTW、backing几何和流量均满足预检关系。formal DB OFF，若出现意外DB则验收失败。
4. 无该目录所属的wrapper、runner或gem5残留进程。不要在运行中移动/重命名目录。
5. 在EXPERIMENT.md及统一EXPERIMENT_RESULTS.md补实际完成时间、44/44、失败/重试和残留检查，全部通过后才考虑分类归档。

主要指标：core1 `numCycles/commitStats0.numInsts/ipc`；PDIP `criticalBlocks/trainingEvents`、`targetAddressOverflowsVaWidth/VaPayload`、`targetTranslationRequests`；实际L2的 `pdipMetadata.reads/writes`；PDIP及Multi的 `prefetchMetricsV2` 各生命周期字段。实例从config确认，不能把PDIP侧 `virtualMetadata` 请求统计当作L2实际存取计数。

计数名含VaWidth/RawVaWidths仍沿用历史命名，v6含义是**有符号line位移所需位宽**。overflow DB表 `pdip_target_overflow_events` 的字段为 `delta_lines/delta_width`，reason为 `va_delta34_width` 或 `va_delta_payload`；不可与v4/v5计数混合。

预期输出：`analysis/per-workload.csv`（44行）、`validation.json`、`ipc-ratios.png/pdf`。归一化仅以本轮新测、同binary的base为分母；11点归一化比值才计算GeoMean，原始计数求和，不作整程序加权解释。

用户要求最终给五配置数据：本轮四组来自新测；FDIP使用用户指定 `01_baseline/latest-fdip-pdip/baseline-fdip.csv` 历史参考。必须逐workload标明FDIP与本轮binary/PTW配置不同；本轮PTW32KiB、该历史FDIP为PTW off，不把历史FDIP冒充同版本受控分母。旧absolute-VA34或XOR的PDIP结果不能补本轮缺项。

若任务失败，先保存对应 `gem5.log/stats.txt/exit-status.json` 并区分12000s超时、进程异常与配置问题。不要直接覆盖原输出或复用同目录启动。若涉及统计/代码修复，按根AGENTS.md停止旧组、标记无效、重建实际binary、新建时间戳目录、重新短测并全量重测；不得混用修复前后数据。formal及重跑都须准备精确预检和命令，由用户执行wrapper。

## 9. 旧文档边界

[20261026交接](PDIP_VIRTUALIZATION_HANDOFF_20261026.md)保留了VA域、overflow诊断及v4/v5/v6演变，其早期章节、旧33任务命令及“正式未启动”状态不适用于本轮。当前语义和44任务入口以本文、根AGENTS.md与本轮冻结证据为准。不要清理既有dirty工作树、改写旧结果或更新记忆目录。
