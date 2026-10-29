# PDIP / HBE / extra 当前交接

更新时间：2026-10-29，Asia/Shanghai。仓库 `/data1/GB/gem5`，分支 `pdip`。

本文替换此前 PDIP 设计、trigger-training 和各日期虚拟化交接，作为这些主题的当前交接入口。实验原始数据、历史配置和源码快照仍保留在各自实验目录；CRFT、Bloom 是其他主题，不在此次合并范围内。

## 1. 接手先看

- 最近功能提交：`cb63ea1a5812c4caf096fd2a103ea73fdc108dd6`，增加 `original/useful2` extra 策略开关，**默认 original**。
- 只改变 extra 的替换、touch 与 useful 策略，保留现有请求归因/生命周期框架；不是回退整个仓库或历史二进制。
- `overflow_extra_entries` 默认仍为 0；要启用 extra64，需传 `--pdip-overflow-extra-entries 64`。容量是 **64 个 trigger-target pair**，不是 64 个 trigger。
- 最近一次完整性能数据来自切换开关之前的 useful2 版本；开关版只完成 build/unit/SE/FS 验证，**尚未运行新的正式 11 点性能对比**。
- 当前历史数据中，最初 extra 的整体 IPC 收益高于 useful2；历史二进制不同，不能据此单独归因于 useful 位或 LRU。下一步应使用开关版同一二进制做两臂对比。
- 工作树存在大量用户已有修改和未跟踪实验。不要 reset/clean，不要覆盖旧结果，不要将无关修改提交。

## 2. 当前策略定义

所有生产配置和 runner 支持：

```text
--pdip-overflow-extra-policy original   # 默认；最初 extra 替换策略
--pdip-overflow-extra-policy useful2    # 当前 useful2 策略
```

`run_pdip_extra_useful.py` 与 `run_pdip_extra_quick_compare.py` 也接受 `--extra-policy` 别名。准备和运行同一目录时必须传相同策略，runner 会检查 provenance。

| 项目 | original（默认） | useful2 |
|---|---|---|
| 新 pair | 插入 MRU；不使用 useful credit | 插入 MRU；cnt=2，2-bit 饱和上限 3 |
| 重复训练同一 pair | touch 到 MRU | 不 touch，不重置、不增加 cnt |
| lookup | 所有匹配 pair 都 touch，保持匹配相对顺序；包括超过实际 target 发射上限的项 | lookup 不改变顺序或 cnt |
| cache 接受 extra 预取、分配新 MSHR | 不额外 touch | 仅 touch 对应且 generation 仍有效的 pair |
| cnt 加一 | 禁用 | 必须是该 extra 发出的、及时到达的预取，首次被 Fetch 实际使用；owner/pair/generation 必须匹配；饱和到 3 |
| 不奖励的事件 | 无 cnt | 训练、命中、生成候选、仅排队、late、其他预取来源、已替换的旧 generation、重复使用 |
| 满表 | 无条件淘汰 LRU | 从 LRU 向 MRU 仅扫描一轮；遇 cnt=0 才替换；cnt>0 减一并跳过；全被保护则 Deferred |

`generation` 在候选形成时捕获，防止旧请求给被替换后重新插入的同一地址 pair 加分。useful2 的 reward 自身也不 touch LRU。

### 关键统计和守恒

实际配置应读取 `config.json` 中的 `overflow_extra_policy`，不能只看目录名。

- `overflowExtraReplacementVersion=1`：useful2，`overflowExtraInitialUseful=2`。
- `overflowExtraReplacementVersion=2`：此次可选择的 original，InitialUseful=0；Aged/Deferred/useful feedback/acceptance touch 均为 0。
- `overflowExtraFeedbackVersion=2` 表示请求归因统计版本；**original 也输出该版本号，不表示 original 启用了 useful 位**。
- 历史最初 extra 没有上述全部字段；分析器保留兼容分支，不能拿新版本 version=2 的断言硬套旧二进制。
- `targetAddressOverflowsVaSelected = Accepted + Updated + Evicted + Deferred`（启用 extra 时）。
- useful2：`UsefulAtDump = UsefulAtReset + 2*(Accepted+Evicted) + UsefulIncrements - Aged`。
- useful2：`FetchMatches = UsefulIncrements + UsefulSaturated + UsefulStale`；`IssuedRequests = SelectedTouches + IssuedStale`。

**overflow 不是 extra 表满或替换次数。** 它首先记录主 HBE payload 无法保存目标的事件；只有抽样训练选中的事件才尝试 extra admission。重复 pair 可以只 Updated，空位可 Accepted；满表才可能 Evicted/Deferred。应分别看容量、驻留项数、pair 重复性、替换、发射、及时有用与 IPC，不能用 overflow 总数直接断言 64 项不足。

## 3. 源码与已验证状态

| 文件 | 作用 |
|---|---|
| `src/mem/cache/prefetch/pdip_overflow_extra_table.hh` | pair、generation、两套替换/touch/reward |
| `src/mem/cache/prefetch/pdip_overflow_extra_table.test.cc` | 原始策略参考模型与 useful2 单测 |
| `src/mem/cache/prefetch/pdip.cc` | 构造策略、训练 admission、候选、cache 接受 touch、Fetch reward |
| `src/mem/cache/prefetch/Prefetcher.py` | SimObject 参数默认 original |
| `src/mem/cache/prefetch/pdip_stats.cc` | 策略版本、计数与描述 |
| `gem5-configs/util/arguments.py`、`gem5-configs/util/cache_configs.py`、`gem5-configs/svr-simpoint-run-x86.py` | 生产 FS 配置链路 |
| `util/prefetch_reproduction/run_prefetchers.py` | 通用 runner 转发策略 |
| `util/prefetch_reproduction/plots/03_diagnostics/run_pdip_extra_useful.py` | 复用已知 11 点命令，冻结 binary/config/input |
| `util/prefetch_reproduction/plots/03_diagnostics/run_pdip_extra_quick_compare.py` | HBE/extra 两臂短测入口 |
| `util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_extra_useful.py` | 实例、stats block、useful/admission、SQLite 守恒校验 |

开关版本验证目录：[pdip-extra-policy-switch-smoke-20261029-163203](06_running/pdip-extra-policy-switch-smoke-20261029-163203/)。

- 完成时间 **2026-10-29 16:40:40 +08:00**。
- X86 `gem5.fast` 与 extra gtest 构建通过；**17/17 unit、12/12 SE、2/2 FS** 全部通过。
- 原始策略与独立 MRU/LRU pair 参考模型，在容量 0/1/4/64 下各 4000 次训练/查询操作匹配。
- 两种策略各覆盖容量关闭/1/64、stats reset、FDIP+PDIP；FS 使用 noop、1M 指令、PTW off，核对生产实例和实际配置。
- useful2 的 6 个 SE 测试，其 extra admission/replacement/useful 统计记录与修改前完全相同。
- 历史 11 点 pair 比较器和 Base/HBE 完整分析器回归通过。失败 0、重试 0；验证结束时残留 gem5 进程 0。
- 验证不代表新版本正式性能结果；测试的短指令区间不能替代 10M+100M。
- Binary SHA256：`b1a9258e27dce7cf0566c47d65dc22c48cab8377513dce0b54090afb052f53bc`。`build/X86/gem5.fast` 是可变路径，后续应重查或使用 runner 冻结副本。

证据：[validation.json](06_running/pdip-extra-policy-switch-smoke-20261029-163203/validation.json)、[unit-tests.log](06_running/pdip-extra-policy-switch-smoke-20261029-163203/unit-tests.log)、[SE validation](06_running/pdip-extra-policy-switch-smoke-20261029-163203/se/validation.json)、[FS validation](06_running/pdip-extra-policy-switch-smoke-20261029-163203/fs-validation.json)、[useful2 regression](06_running/pdip-extra-policy-switch-smoke-20261029-163203/useful2-regression.json)。

复现构建与 SE 验证（不启动正式 workload）：

```bash
cd /data1/GB/gem5
scons build/X86/gem5.fast \
  build/X86/mem/cache/prefetch/pdip_overflow_extra_table.test.opt \
  -j16 PYTHON_CONFIG=/usr/bin/python3.12-config
build/X86/mem/cache/prefetch/pdip_overflow_extra_table.test.opt
python3 util/prefetch_reproduction/plots/05_smoke_setup/run_pdip_extra_attributed_smoke.py \
  --out "results/prefetch_reproduction/06_running/pdip-extra-policy-se-smoke-$(date +%Y%m%d-%H%M%S)" \
  --workload-binary results/prefetch_reproduction/06_running/pdip-extra-policy-switch-smoke-20261029-163203/se/binary/nested-calls
```

FS 的两条已执行完整命令、日志、配置、退出状态和校验分别保存在上述验证目录的 `fs-noop-1m-original/` 与 `fs-noop-1m-useful2/`，`command.json` 可直接作为复现记录。

## 4. 当前性能数据与结论边界

### 数据来源

| 数据 | 目录（相对本文目录） | 说明 |
|---|---|---|
| 最初 extra64 | `06_running/pdip-hbe-overflow-extra-11pt-10m100m-20261028-141905` | 无 useful cnt，最初 LRU；11/11，10M+100M，PTW off |
| 最近 useful2 extra64 | `06_running/pdip-extra64-init2-issuedtouch-all11-10m100m-20261029-123727` | 初始 2、接受预取才 touch；11/11，10M+100M，PTW off |
| 同一组历史 Base/HBE | `06_running/pdip-delta34-ptwoff-four-pdip-20261027-203800` | 44/44 已验收；`base` 和 `hier_buffer_encode` 两个 arm |

最近 useful2 于 **2026-10-29 15:39:09 +08:00** 完成，失败 0、重试 0，完整验收记录残留进程 0，无 debug SQLite。最初 extra 状态记录于 **2026-10-28 17:28:55 +08:00** 完成。

三类历史 binary SHA256：

- Base/HBE：`e59280a8da4803b6aea975aaaa8dcbc7448e832fee88dca1aeae81c8e0422b8b`。
- 最初 extra：`7b6b5267f6b08d25c64f742cb54dbcbc813968a6da8701f2a4d54db4ba21c457`（历史 provenance 记录；其原 binary 指向可变 build 路径，不代表该路径现在仍是旧 binary）。
- 最近 useful2：`f2be052ef5bf720af7dffca2d3acd6bae73fc1e68dee1172c4a9a70b3bac826e`。

| 完整 11 点 IPC 比值 GeoMean | 最初 extra | 最近 useful2 |
|---|---:|---:|
| 相对历史 Base（FDIP + Base PDIP） | +0.344807% | +0.009568% |
| 相对历史 HBE（无 extra） | +0.459334% | +0.123712% |
| useful2 相对最初 extra | — | −0.334087% |

所有比较都是历史跨 binary 的描述性结果，无重复试验。**不能把差异全部归因于 replacement/useful，也不能将小幅变化当作已证实的稳定收益。** Base 不是纯 FDIP；extra 增量主要看相对 HBE。

### 逐 workload

| Workload | 最初 extra IPC | useful2 IPC | 最初相对 HBE | useful2 相对 HBE | useful2 相对最初 |
|---|---:|---:|---:|---:|---:|
| verilator | 1.013707 | 1.010328 | +0.371% | +0.036% | -0.333% |
| Kafka | 0.786739 | 0.761852 | +3.412% | +0.141% | -3.163% |
| TPCC2 | 0.904043 | 0.904358 | +0.064% | +0.099% | +0.035% |
| Tomcat | 0.801529 | 0.799401 | +0.822% | +0.554% | -0.265% |
| ycsb | 0.855504 | 0.856445 | +0.451% | +0.561% | +0.110% |
| twitter | 0.851089 | 0.850228 | -0.147% | -0.248% | -0.101% |
| voter | 0.825944 | 0.826071 | +0.064% | +0.079% | +0.015% |
| smallbank | 0.509414 | 0.507954 | +0.078% | -0.209% | -0.287% |
| tatp | 0.574138 | 0.572769 | +0.232% | -0.007% | -0.238% |
| sibench | 0.576664 | 0.577878 | -0.102% | +0.108% | +0.210% |
| noop | 0.554287 | 0.556449 | -0.141% | +0.249% | +0.390% |
| IPC 比值 GeoMean | — | — | +0.459% | +0.124% | −0.334% |

Kafka 是主要差异之一：替换 **673→259**，IPC **0.786739→0.761852**（−3.163%）；相对 HBE 收益由 +3.412% 降至约 +0.141%。这说明少替换本身不保证高 IPC；是否错误保护旧 pair、改变候选顺序或错过新 pair，仍需同 binary 实验与事件证据确认。Smallbank 的替换 **3487→2567**，IPC 同样下降约 0.287%。

不要把“最初 HBE 相对历史纯 FDIP 的约 6% 收益”与“extra 相对 HBE 的约 0.46% 增量”混为一谈；编码/PTW/binary/分母均有区别。这里未重新核验早期纯 FDIP/HBE 数值，应回到相应历史证据再引用。

数据：[initial-benefit.csv](06_running/pdip-extra64-init2-issuedtouch-all11-10m100m-20261029-123727/analysis-vs-initial-extra/initial-benefit.csv)、[initial-benefit.json](06_running/pdip-extra64-init2-issuedtouch-all11-10m100m-20261029-123727/analysis-vs-initial-extra/initial-benefit.json)、[Base/HBE CSV](06_running/pdip-extra64-init2-issuedtouch-all11-10m100m-20261029-123727/analysis-vs-base-hbe-complete/per-workload.csv)、[完整验收](06_running/pdip-extra64-init2-issuedtouch-all11-10m100m-20261029-123727/analysis-vs-base-hbe-complete/acceptance.json)、[IPC 图](06_running/pdip-extra64-init2-issuedtouch-all11-10m100m-20261029-123727/analysis-vs-base-hbe-complete/ipc-comparison.png)。

## 5. Baseline 与配置纪律

- 默认 PDIP 性能参考：[`01_baseline/latest-pdip/`](01_baseline/latest-pdip/)，注册 [`registry/latest-pdip.json`](01_baseline/registry/latest-pdip.json)，版本 `pdip-base-event-delta34-ptwoff-10m100m-20261028-0033`。
- 该 Base 是共享 **FDIP + Base PDIP**；11 固定点，10M+100M，signed delta34 v6，PTW **off**。与新 binary 不匹配时只作历史描述，不声称受控因果。
- PTW32 数据是独立历史版本，不能替代当前默认 PTW-off 分母。历史纯 FDIP 在 `01_baseline/latest-fdip-pdip/baseline-fdip.csv`，也不能冒充同 binary 分母。
- Base：512 sets ×8 ways、10-bit tag、25% training、BTB8192、unified-trigger；fixed signed delta34 两 target，单 row 88 bits，4096 row 为 44KiB。
- HBE+extra 本轮 runner：buffered-trigger training（buffer=6），signed displacement variable encoding、payload=60、confidence=2、local 512/8、40KiB backing、max-confidence row replacement。这与 Base event-trigger/fixed-delta 表布局不同，不能强行把 Base 参数覆盖到 HBE。
- target 全部是 VA；`delta=(targetVA>>6)-(triggerVA>>6)`，符号扩展后加当前 source line，再正常 VA 翻译；不使用 XOR，不按绝对 VA34 过滤。保留原有 Return/TLB/filter 策略。
- 运行规范以仓库 `AGENTS.md` 为准：正式实验由用户启动；默认每 workload 超时 12000s、jobs16、warmup10M、measurement100M；**每个 arm 都 PTW off**。复用固定 CPU、workload、SimPoint 与外部输入。

## 6. 下一步：同 binary 双策略正式对比（尚未执行）

下面是供用户执行的完整命令；两臂都采用 HBE+extra64，仅改变 extra policy，每臂 11 点。先冻结两份 binary 并逐字节比较，再顺序运行两臂，每臂并发 16，避免两臂同时占用 32 个 workload 进程。

外层 runner 没有 `--disable-ptw-cache` 选项；它复用下述历史 reference 中的逐 workload 命令，**每条实际 gem5 命令已显式携带 `--disable-ptw-cache`**，prepare 内也强制检查不含 `--ptw-cache-size`。不要向外层附加不支持的参数。

```bash
cd /data1/GB/gem5
bash <<'BASH'
set -euo pipefail
runner=util/prefetch_reproduction/plots/03_diagnostics/run_pdip_extra_useful.py
reference=results/prefetch_reproduction/06_running/pdip-hbe-overflow-extra-11pt-10m100m-20261028-141905
run_root="results/prefetch_reproduction/06_running/pdip-extra-policy-ab-11pt-10m100m-$(date +%Y%m%d-%H%M%S)"
mkdir "$run_root"
for policy in original useful2; do
  python3 "$runner" prepare \
    --out "$run_root/$policy" --reference "$reference" \
    --pdip-overflow-extra-policy "$policy" \
    --jobs 16 --timeout 12000 \
    --warmup-insts 10000000 --measurement-insts 100000000
done
cmp "$run_root/original/binary/gem5.fast" "$run_root/useful2/binary/gem5.fast"
printf 'Output: %s\n' "$run_root"
for policy in original useful2; do
  python3 "$runner" run \
    --out "$run_root/$policy" --reference "$reference" \
    --pdip-overflow-extra-policy "$policy" \
    --jobs 16 --timeout 12000 \
    --warmup-insts 10000000 --measurement-insts 100000000
done
BASH
```

固定 scope：

| Workload | SimPoint |
|---|---:|
| `verilator` | 0 |
| `kafka.final` | 2 |
| `benchbase-tpcc2.no_security_features` | 2 |
| `tomcat.dacapo-new` | 1 |
| `benchbase-ycsb` | 3 |
| `benchbase-twitter` | 3 |
| `benchbase-voter` | 3 |
| `benchbase-smallbank` | 1 |
| `benchbase-tatp` | 0 |
| `benchbase-sibench` | 0 |
| `benchbase-noop` | 0 |

运行过程中优先看各臂 `run-status.json`，再定位失败 workload 的 `gem5.log`；全部必须出现 `end of SimPoint interval`、exit=0、非空且选对 ROI stats block、统计守恒通过，最终检查无 runner/gem5 残留。IPC 使用实际配置中 workload core（此组常为 cores1），不要默认 core0。未完成全组前只报逐 workload 数据，不报部分 GeoMean。

### 分析入口与待做

- `snapshot_pdip_extra_vs_base_hbe.py`：完整结果对历史 Base/HBE，支持两种新策略，输出策略列；仍须披露历史 binary 不同。
- `compare_pdip_extra_versions.py`：已支持显式 policy 选项/配置差异，并保留其他 CPU/prefetch 参数匹配检查；**现有 --old 输入仍按历史 root 的 `inputs/external-inputs.json` 布局读取**。上面的新双臂都是新 runner 的 `external-inputs.json` 布局，因此后续需要小幅适配分析入口后，才能直接用它比较这两个新目录；不要为适配脚本修改原始数据或伪造目录。
- 同 binary 受控结论尚待正式两臂全 22/22 完成。先比较 IPC/overflow/admission/eviction/Deferred/Aged、extra 发射和及时有用，再选变化大的 workload 做事件级分析。
- 若要判断 extra 的净增量，还需同 binary 的 HBE 无 extra arm；原始/useful2 双臂只回答两种 extra 策略差异，不能替代 HBE 对照。
- 下一次修改源码、统计或配置后，重新 build/smoke，使用新输出目录；旧结果不覆盖。统计有问题时按 AGENTS.md 的失效、停止、修复、重新验证流程处理。
