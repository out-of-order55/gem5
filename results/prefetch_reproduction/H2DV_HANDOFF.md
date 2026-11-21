# H2DV ATD 六档实验：当前交接

更新：2026-11-21，Asia/Shanghai。本文替换旧交接，只保留当前任务所需内容。
唯一完整正文为本文件；lazy 工作树同名文件只作入口。其他主题的交接和历史实验原始数据均未清理。

## 1. 接手先做什么

**用户已启动六档正式实验。先监控现有运行，不要重复启动、修改运行输入或移动结果。**

```text
/data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-six-candidates-S512W6-hit124-100k-core1-10m100m-20261121-160018
```

本次只读快照：status 更新时间 `2026-11-21T16:00:18.666701+08:00`，完成 0/33、失败 0；检查时有 1 个 runner、32 个 gem5。
这是运行中快照，后续必须刷新，不能当作最终状态。`submitted` 包括排队任务。

下一步是完成后的验收与分析，特别关注 smallbank 是否再次失败、Kafka 是否仍退化、六档能否改善配置选择。
目前没有六档正式性能结论。代理仅执行过构建、单元测试、三项短测和正式命令 dry-run。

## 2. 工作树、提交和冻结二进制

| 项目 | 当前值 |
|---|---|
| 实现工作树 | `/data1/GB/gem5-h2dv-lazy` |
| 实现分支 | `h2dv-lazy-20261118` |
| 六档实现提交 | `9a2359c6ea3b34d87367195cd2371761bdcda932` |
| 分析器适配提交 | `82fc5f3292`：权重从 manifest 读取；失败矩阵只报逐点值，不算部分聚合 |
| 主工作树 | `/data1/GB/gem5`，分支 `pdip`；正文更新前 HEAD `98e1cde103` |
| 验证二进制 SHA256 | `e631e94004f5bb4348804796e47a3f9e068641d8e6dc1760e42b084288b4f1e1` |

冻结二进制：

```text
/data1/GB/gem5-h2dv-lazy/results/prefetch_reproduction/05_smoke_setup/h2dv-atd-six-candidates-hit124-validated-20261121-155700/binary/gem5.fast
```

正式根目录还有 runner 复制的 `binary/gem5.fast`。manifest 已记录相同 SHA256 和实现提交。
主工作树有大量不相关修改，禁止 reset/clean、批量 add 或覆盖；实现应继续放在 lazy 工作树。更新交接正文应仅提交本文件。

## 3. 用户确认的六档和运行范围

| 原15档 arm ID | 配置 | 保留依据：历史固定15档中的表现 |
|---:|---|---|
| 2 | S64W18 | verilator |
| 3 | S128W6 | tomcat |
| 5 | S128W18 | voter |
| 9 | S512W6 | noop、sibench、smallbank、tatp、Kafka；预热与启动配置 |
| 12 | S1024W6 | tpcc2、ycsb |
| 13 | S1024W12 | twitter |

依据是历史固定结果，不是六档在线收益证明。不要把31点固定网格中的W4/W8/W16自动加回。
`--atd-candidates` 只限制控制器可选择的动作；**15档影子模型、评分统计、SQLite的15行/窗口审计仍保留**。没有缩减ATD存储，也没有缩减统计向量。

- 权重：metadata命中分别加1、2、4；普通侧命中均加1。
- 11 workload：benchbase-noop、benchbase-sibench、benchbase-smallbank、benchbase-tatp、benchbase-tpcc2.no_security_features、benchbase-twitter、benchbase-voter、benchbase-ycsb、kafka.final、tomcat.dacapo-new、verilator。
- 原有代表性SimPoint输入，每workload一个；不是functional28矩阵。
- 共33任务，一个全局池，并行32；每项超时12000秒。
- core1预热10M、测量100M指令；仅core1启用PDIP，core0/core2仅FDIP。
- S512W6全局预热并启动；100K L2 demand-access窗口，切换后3K access预热。
- lazy claim、bit-reverse/shared-tail；本地表256entries/8ways；PTW cache关闭。
- CPU、BTB8192、L2 TLB1536entries/8cycle及输入继承已保存reference命令；实际config/argv为准。
- 在线IPC排除全局10M预热，包含ROI内切换和切换预热成本；去除这些区间的IPC必须另行命名。
- 无离线reward参考、无DUCB探索，禁止把`--reward-mode ipc`等旧策略参数加入本命令。

## 4. 已执行命令与监控

下面是当前已经运行的目录，**仅作复现记录，不要再次执行**。全量argv也在manifest/commands.json。

```bash
python3 /data1/GB/gem5-h2dv-lazy/util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py \
  --reference-commands /data1/GB/gem5/results/prefetch_reproduction/06_running/e2dv-bitreverse-20261113-131144/commands.json \
  --binary /data1/GB/gem5-h2dv-lazy/results/prefetch_reproduction/05_smoke_setup/h2dv-atd-six-candidates-hit124-validated-20261121-155700/binary/gem5.fast \
  --workload all --pdip-measurement-core-only --online-only --lazy-claim \
  --disable-ptw-cache --atd-weights 1 2 4 \
  --atd-candidates S64W18 S128W6 S128W18 S512W6 S1024W6 S1024W12 \
  --atd-seed 1 --step-accesses 100000 --switch-warmup-accesses 3000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --jobs 32 --timeout 12000 \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-six-candidates-S512W6-hit124-100k-core1-10m100m-20261121-160018
```

只读监控：

```bash
python3 - <<'PY_STATUS'
from pathlib import Path
from collections import Counter
import json, sys
sys.path.insert(0, '/data1/GB/gem5-h2dv-lazy/util/prefetch_reproduction/plots/03_diagnostics')
from analyze_h2dv_ducb import residual
root = Path('/data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-six-candidates-S512W6-hit124-100k-core1-10m100m-20261121-160018')
s = json.loads((root/'status.json').read_text())
print({k:s[k] for k in ('updated_at','completed','total','failed')})
print(Counter(s['arms'].values()))
print('runner/gem5 PIDs:', residual(root))
print('failed:', [k for k,v in s['arms'].items() if v in ('failed','skipped')])
PY_STATUS
```

先看状态，仅在失败或缺少进展时读单项log。完整run路径从commands.json读取，避免猜SimPoint ID。

## 5. ATD语义：不要退回误解的版本

### 普通侧

保持用户要求的修改前行为：core1 L1I/L1D **demand miss，以及demand命中预取行** 都进入普通ATD，计分并更新LRU。
不限制该预取原本来自L2、L3还是DRAM。预取请求/填充本身不是demand采样点。
用户曾要求忽略L1预取命中，后来明确纠正为“正常的ATD依旧保持之前的行为”；当前是恢复后的版本。
不要重新改成miss-only。普通ATD在触碰前查询深度，以候选占用物理way后剩余的数据路数判断命中。

### Metadata侧

- S64/128/256/512/1024各有独立采样bank，分别4/8/16/32/64组，共124组。
- 每组最多18个10bit hash tag；每tag携带6/12/18路三个存活位。
- 同一S共享有序MRU槽位，但候选成员由自己的存活位判断；“物理前6项/12项”不是候选内容。
- 预测命中：只给对应存活位为1的候选加权计分，tag连同原存活位移到MRU；不复活小容量已淘汰的成员。
- 预测缺失：不插入、不更新、不加分。影子表可以独立于实际活动表判断命中，不要求实际PDIP命中才计分。
- 训练：仅实际PDIP接受训练时调用；已有tag先排除，再逐候选清除自己的LRU存活位；删除全零项，MRU插入/更新并激活111。训练本身不加分。
- 不同S互不共享历史；无需最近访问时间戳，也没有target payload。
- 这是短tag LRU容量模型；真实metadata使用NRU。未模拟target正确性、预取时机和完整反事实执行。

计分：`score = data_hits + weight × meta_hits`，每个完整窗口重置计数，保留影子内容。
全局预热和切换排除期继续更新影子状态，但不计入窗口分数；窗口缺任一侧采样证据则保留当前配置。
选择只比较允许六档；平分保留incumbent，其他高分平分按原arm ID升序。没有主动逐档探索。
带宽仅记录实际流量，**当前ATD没有带宽扣分，也没有带宽加分**，不能把早期讨论当成已实现功能。
算分无新增模拟周期；现有resize/drain/lazy claim成本仍由模拟器承担。

### 已知建模限制与存储

- seed1的base逻辑组仍为1/17/37/63，对应普通侧物理采样全在上半区512..1023；本次未改变采样。
- 10bit tag可能别名；命中不代表返回target正确或实际有用。评分不是IPC oracle。
- Packed估算：metadata2232槽，每槽14bit（含valid/tag10/存活位3），共3906B；普通侧2048B，总数组5954B。
- 全15档score-only计数60B；host审计拆分data/meta计数120B，查询/语义诊断另计；C++容器实际占用不等于packed估算。
- 六档限制未改变上述数组/计数存储；新增候选列表用于限制决策，并记录到config和SQLite metadata。

## 6. 已完成验证与关键代码

验证根目录（lazy工作树内）：

```text
results/prefetch_reproduction/05_smoke_setup/h2dv-atd-six-candidates-hit124-validated-20261121-155700
```

- `scons build/X86/gem5.fast -j16`成功；构建日志`/tmp/h2dv-six-candidates-build-20261121.log`。
- standalone测试：30万混合事件对照15个独立短tag LRU；包含存活位回归和普通流行为。
- 六档选择测试：排除的arm即使最高分也不能赢；无证据保持、平分保持、非法候选拒绝均通过。
- runner测试23项通过；Python编译及git diff --check通过。
- benchbase-noop，100K预热/3M测量，权重1/2/4三项全部通过；每项6窗口、2次切换，最终arm5；不把短测IPC当正式性能。
- 完成于`2026-11-21T15:59:16.180720+08:00`，失败0、重试0、无残留。
- config、SQLite完整性/外键、六档逐窗口选择回放、所有15档评分闭合、ROI scored/excluded/tail闭合通过。
- 三项普通流统计均包含非零L1miss及L1prefetch-hit；训练/分配/预测缺失计数均非零。
- `validation.json`保存SHA256、验证提交和检查范围；`source-changes.patch`保存构建时相对父提交的改动。
- dry-run在同级`h2dv-atd-six-candidates-hit124-dryrun-20261121-155700`：确认33任务、全局32、六档参数、PTWoff、S512W6。
- 新validator已对上一轮15档noop回放通过，保留历史兼容。

关键文件相对lazy工作树：

| 文件 | 职责 |
|---|---|
| `src/mem/cache/prefetch/h2dv_atd.hh` | 独立S bank、存活位、普通侧计分、候选限制与选择 |
| `src/mem/cache/prefetch/h2dv_atd.test.cc` | 独立LRU oracle与候选限制测试 |
| `src/mem/cache/prefetch/h2dv_bandit.cc`、`H2dvBandit.py` | 接入候选参数，逐窗口选配，输出atd_allowed_arms |
| `src/mem/cache/base.cc` | L1 demand miss/prefetched-line demand-hit入口 |
| `src/mem/cache/prefetch/pdip.cc`、`pdip_stats.cc` | 预测与实际接受训练的metadata入口 |
| `gem5-configs/util/arguments.py`、`svr-simpoint-run-x86.py` | `--h2dv-atd-arms`参数，旧binary显式拒绝不支持的限制 |
| `util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py` | `--atd-candidates`标签转原arm ID，一个全局线程池 |
| `util/prefetch_reproduction/plots/05_smoke_setup/validate_h2dv_atd.py` | 15档审计、六档选择回放、事件和ROI闭合 |
| `util/prefetch_reproduction/plots/03_diagnostics/analyze_h2dv_atd.py` | 逐点IPC、历史固定查询、占用、分数边际及图 |

SQLite schema9、atd_stream_version4；主要表windows/atd_scores/atd_events/summary/metadata。
六档仍输出15条atd_scores/窗口；atd_allowed_arms和实际config是可选范围证据，不能用分数行数推断动作数。
summary.best_arm是期末选择，不是全程最优；窗口最后next_arm可能尚未运行一个完整窗口。

## 7. 上一轮15档结果：已结束但整矩阵未通过

```text
/data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-masks-v4-S512W6-hit124-100k-core1-10m100m-20261121-131217
```

最终status时间`2026-11-21T15:35:06.064518+08:00`；30/33通过，smallbank的1/2/4全失败，重试0，无残留。
30个完成点全部经过独立评分/决策回放、SQLite与ROI闭合校验。没有整体或剔除Kafka的GeoMean。
分析在`analysis-final-20261121/`：per-workload.csv、occupancy.csv、score-margins.csv、identical-decisions.csv、configuration-differences.json、validation.json、online-vs-base.png/pdf。
旧binary为`0008ce0075671507a54198dea9312165c5d7e4d366a72dbba3a3fae9d81d2f9a`，提交f168e75a4d。

在线IPC相对归档Base的变化（全局预热已去除，ROI切换仍计入；跨binary描述性）：

| Workload | hit1 | hit2 | hit4 | 期末配置，按1/2/4排列 |
|---|---:|---:|---:|---|
| noop | -1.137% | -0.988% | -0.988% | S256W18 / 同 / 同 |
| sibench | +0.067% | +0.067% | +0.067% | S64W18 / 同 / 同 |
| smallbank | 失败 | 失败 | 失败 | 不报告未完成IPC |
| tatp | -1.306% | -1.306% | -1.306% | S256W18 / 同 / 同 |
| tpcc2 | +0.272% | +0.315% | +0.315% | S512W18 / S512W12 / S512W12 |
| twitter | -0.695% | -0.695% | -0.695% | S64W12 / 同 / 同 |
| voter | -0.311% | -0.311% | -0.311% | S128W18 / 同 / 同 |
| ycsb | -0.137% | -0.137% | -0.137% | S64W6 / 同 / 同 |
| Kafka | -7.921% | -7.921% | -7.931% | S128W18 / 同 / 同 |
| tomcat | -0.287% | -0.462% | -0.765% | S128W18 / S128W18 / S64W18 |
| verilator | +0.061% | +0.046% | +0.046% | S128W18 / 同 / 同 |

观察而非因果证明：改变权重未普遍改善。sibench/tatp/twitter/voter/ycsb三档选择序列相同。
Kafka多数窗口停在S128W18，而历史固定该配置相对Base为-9.348%，S512W6为+1.502%；动机是缩减无竞争力候选，不是已经证明六档解决评分偏差。
voter最终S128W18没有执行一个完整窗口，主要配置S64W12占79/99窗口；不能把期末配置固定收益解释成在线全程收益。

smallbank失败证据：三档gem5退出码均0，但complete=false、没有end of SimPoint interval；104完整窗口后客户机kernel panic。
`board.workload.dmesg`：CPU0/PID1/systemd，`bpf_prog_calc_tag+0x76/0x172`，页错误地址`ffffc9000024b000`。
三个权重同位置失败；更早ATD v2也曾出现同函数/地址错误。尚未证明由ATD、lazy claim、checkpoint或其他机制引起，禁止直接归因。
失败不是超时，也不能靠退出码0或非空stats验收。保留失败证据；不要删除这次有效完成点和原始结果。

## 8. 分母与固定参考

主树默认注册：

```text
/data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/latest-pdip.json
/data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/latest-h2dv-fixed.json
```

归档目录`01_baseline/h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150`，固定31配置×11=341点及11个Base均已验收。
归档binary为`c976f7c4589a2f74f371e754aa7ee15cdde739a2a5457a1b0b32100f844fcf52`。
Base PDIP为core1 FDIP+Base PDIP，其余核FDIP；PTWoff、10M/100M。固定网格W4/6/8/12/16/18加L1-only。
当前在线binary不同，历史固定是eager、当前在线是lazy，预取组织亦有不同。分析器验证CPU、内存与输入argv并记录完整config差异，但**并非同binary受控比较**。
“选中配置对应固定IPC”是历史CSV查询，不能称本轮新测固定重放，也不能用两者IPC差直接估算纯切换损失。
Sibench S256W12异常仍保留在归档，不自行删除。默认注册不因本次运行而改变。

## 9. 完成后的验收和分析命令

待用户要求分析或现有任务结束后：确认33/33、failed0、各项exit-status、唯一完成标记、正确10M/100M统计块、config/PTW/core范围、SQLite、计数闭合、无残留。报告最终时间、失败/重试数。
若有失败，只输出逐workload已完成点，不算部分GeoMean，也不按10个工作负载重定义整矩阵通过。

使用lazy工作树的新版分析器，禁止误用主树旧版：

```bash
python3 /data1/GB/gem5-h2dv-lazy/util/prefetch_reproduction/plots/03_diagnostics/analyze_h2dv_atd.py \
  --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-six-candidates-S512W6-hit124-100k-core1-10m100m-20261121-160018 \
  --base-registry /data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
  --fixed-registry /data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/latest-h2dv-fixed.json \
  --out "/data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-six-candidates-S512W6-hit124-100k-core1-10m100m-20261121-160018/analysis-$(date +%Y%m%d-%H%M%S)"
```

仅在已经结束且有失败时加`--allow-incomplete`；此选项不计算聚合，生成validation.passed=false并列出每个已通过点。
不要对仍在运行的目录调用该分析器，它要求无残留进程。分析器自动生成CSV与PNG/PDF，无需重复绘图脚本。

分析六档与上一轮15档时：逐workload对齐同权重，分别报告在线IPC、变化、最终选择、主要驻留配置、窗口/切换数、历史固定查询；选中的固定配置和历史最优/次优区别说明。
SQLite全部窗口可用于输出逐窗口arm/next_arm；尾部partial单独处理，不能把next_arm当作已完成窗口。
若要证明IPC因果或同binary固定收益，需要另行设计并由用户启动匹配固定重放，不能从ATD分数推导。

## 10. 接手约束

正式实验由用户启动；代理可以只读监控、构建、单元测试、短测和离线分析。不得擅自扩大候选、改变采样seed/流、加入带宽扣分或修复无关smallbank问题。
现有进程仍使用lazy工作树的配置脚本，不要改其语义影响排队任务。若发现本轮统计错误，须停止旧任务、标无效、修复重建、短测并使用新目录，不能混合修复前后的产物。
用户提供的新AGENTS规则优先于lazy工作树陈旧条款：给命令不需要额外EXPERIMENT.md、preflight或强制wrapper；不主动维护EXPERIMENT_RESULTS.md。
任何实现变化先检查branch/HEAD/status，保留无关工作，验证后只提交相关路径。
交接正文更新采用替换，不追加历史轮次；原始结果、验证记录和其他主题资料遵守各自保留规则。
