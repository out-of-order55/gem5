# 当前实验结果整理

<!-- h2dv-lazy-claim-20261118:begin -->
## 2026-11-18：H2DV按首次metadata写入接管普通L2行，构建和短验证通过

隔离worktree `/data1/GB/gem5-h2dv-lazy`，分支`h2dv-lazy-20261118`。原仓库正在运行的924项functional实验使用原归档binary和配置脚本，本次没有修改其源脚本/输出或重启进程。新功能默认关闭；参数`--pdip-e2dv-lazy-claim`（配置脚本）/`--lazy-claim`（runner）。当前core1-only范围在线表现最佳的是原始15动作legacy I5（gamma0.990、c0.010、step50000、switchwarmup1000、IPC reward、任一路带宽超105%扣0.05），不把早期多核背景I4/I7的描述性排名当作受控依据。

行为：扩容更新目标分区，新增位置保留普通有效/脏数据和普通读写命中；普通victim选择排除目标分区全部位置，防止新普通分配。复用既有逐行pdipMetadata类型位，目标分区通过geometry计算的模拟器callback给出，不新增逐行分区bitmap、full-source副本或隐藏metadata缓存。查询先进行类型检查，未接管行返回空记录、不读数据阵列；首次有实际payload的metadata插入才处理目标64B物理行。脏普通数据先被evictBlock复制到一致性writeback包并交给writebuffer，随后SRAM才能清零、置metadata并写入；冲突MSHR、不可读/未ready行、写buffer满时延迟重试。每个已有metadata事务额外增加一个retryEvaluation瞬态布尔标志。缩容对未接管普通数据不清零，对释放的metadata行正常释放；保留原兼容full-line保留规则，无额外记录迁移。

时序选择：先type tag后metadata数据的保守串行模型，type检查支付现有L2 lookupLatency（正式配置10cycle）；已接管行额外经过dataLatency。每cycle至多一个metadata行操作，普通请求优先占用模拟tag issue预算，同way普通数据仲裁继续保留。未接管行跳过data-array读取；首次接管写回继续走真实缓存writebuffer及下级协议，不等于免费写回。本实现是体系结构时序模型，不提供RTL面积/能耗/精确SRAM端口证明。控制器算术延续零模拟周期模型。

新增计数在实际L2对象`pdipMetadata`下：typeChecks、unclaimedLineReads、lazyClaims、lazyClaimWritebacks、lazyClaimWaits、retainedOrdinaryHits；新增dump gauge claimedBytes/retainedOrdinaryBytes。reservedBytes保留“目标分区字节”含义，claimedBytes才是实际metadata占有，不能混用。其他核/普通Base PDIP的新增计数为0。计数闭合：reads=hits+misses；bytes=64*(dataReadLines+dataWriteLines)；lazy时typeChecks=dataReadLines+unclaimedLineReads；最终SE事务started=completed。实时阶段可有响应tail，不能把尚未完成的事务当丢失。

验收：`scons build/X86/gem5.fast -j8`通过；19项runner回归和Python编译通过；5组SE（新/旧W12及新W4/W8/W16 shared-tail）全部正常guest退出并完成已知数据逐项校验，响应tail完成后事务闭合；6项FS（新/旧各S256W12参考、在线I5、Base PDIP）全部正确100K/2M双统计块、完成标记和exit0，新在线192窗口覆盖15动作，旧在线也覆盖15动作，两组均通过独立UCB/reward/SQLite/state/ROI measured-excluded-tail闭合及core1-only/PTW-off校验，所有短测无残留。没有启动正式性能实验，不发布IPC/GeoMean收益。

定向W12短测：新机制0→S64→S128查询阶段实际占用均0，扩容后16384B普通数据保留；训练后按需占用3328B（52行），产生52次脏普通写回，扩容写回0；缩回S64后实际占用1536B，旧数据核对仍正确。旧机制S64/S128实际预留并清空8192/16384B，累计扩容脏写回124/248次。这里只证明机制和计数差异，不外推正式程序性能。

证据：[验证JSON](05_smoke_setup/h2dv-lazy-validated-20261118/validation.json)、[阶段计数CSV](05_smoke_setup/h2dv-lazy-validated-20261118/phase-counters.csv)、[PNG](05_smoke_setup/h2dv-lazy-validated-20261118/claim-phases.png)、[PDF](05_smoke_setup/h2dv-lazy-validated-20261118/claim-phases.pdf)。图已目视检查。最终可运行binary冻结在`05_smoke_setup/h2dv-lazy-validated-20261118/binary/gem5.fast`，SHA256 `3c0a7024c5e9280c395bf7e4e585eb66c2a1877aad83586e6a3fb377522b3737`。raw SE为`05_smoke_setup/h2dv-{lazy,eager}-se-drained-W12-20261118`及lazy W4/W8/W16，raw FS为`h2dv-{lazy,eager}-fs-I5-20261118`。早期未等待reconfiguration/response tail的harness运行不纳入验证，最终以drained cases为准。

验证复现（在隔离worktree中执行，全部是短测试/离线检查）：

```sh
python3 util/prefetch_reproduction/plots/05_smoke_setup/generate_h2dv_lazy_workload.py --out /tmp/h2dv-lazy-workload-new
# SE示例；换--ways为4/8/16或去掉--lazy测试旧路径，各用新outdir。
build/X86/gem5.fast --outdir=/tmp/h2dv-lazy-se-new \
  util/prefetch_reproduction/plots/05_smoke_setup/h2dv_lazy_claim_smoke.py \
  --binary /tmp/h2dv-lazy-workload-new/workload --lazy --ways 12
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_h2dv_lazy_claim.py \
  --smoke-root results/prefetch_reproduction/05_smoke_setup \
  --out "results/prefetch_reproduction/05_smoke_setup/h2dv-lazy-check-$(date +%Y%m%d-%H%M%S)"
```

正式对照命令待用户执行：11个原SimPoint workload，每种机制新测11个S256W12参考、11个I5在线、11个Base PDIP，33项一组，两组合计66项。`--online-only`是本次增加的runner选择，避免重跑165点固定sweep；禁止新机制复用旧固定reference。Base PDIP参数从registry继承、测量重新进行且使用同binary，不复用旧IPC。其他固定几何最优重放不属于这次66项范围。两组reference各自校准，因此比较是新机制的整体在线策略效果，不是固定调度下仅隔离写回开销的实验。

```bash
cd /data1/GB/gem5-h2dv-lazy &&
h2dv_out_root="/data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-lazy-vs-eager-I5-core1-10m100m-$(date +%Y%m%d-%H%M%S)" &&
for h2dv_mechanism in eager lazy; do
  h2dv_options=()
  if [ "$h2dv_mechanism" = lazy ]; then h2dv_options+=(--lazy-claim); fi
  python3 util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py \
    --reference-commands /data1/GB/gem5/results/prefetch_reproduction/06_running/e2dv-bitreverse-20261113-131144/commands.json \
    --binary results/prefetch_reproduction/05_smoke_setup/h2dv-lazy-validated-20261118/binary/gem5.fast \
    --workload all --pdip-measurement-core-only --online-only \
    --base-pdip-registry /data1/GB/gem5/results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
    --selection-modes legacy --reward-mode ipc \
    --step-accesses 50000 --switch-warmup-accesses 1000 \
    --gamma 0.990 --exploration 0.010 --ipc-bandwidth-penalty 0.05 \
    --warmup-insts 10000000 --measurement-insts 100000000 \
    --jobs 32 --timeout 72000 "${h2dv_options[@]}" \
    --out "$h2dv_out_root/$h2dv_mechanism" || break
done
```

新runner明确选择隔离worktree的配置脚本，不会回落到reference argv里的原仓库配置脚本。当前分析器默认假定15点固定sweep，正式结果分析需按online-only的三臂范围读取并沿用单run独立验证，不要直接套用旧完整矩阵analyzer。正式性能结果仍待用户运行及完整22在线/22参考/22Base全部验收。
<!-- h2dv-lazy-claim-20261118:end -->

<!-- h2dv-mab-ranking-20261118:begin -->
## 2026-11-18：46组完整历史MAB统一固定归档选优排名

离线分析，无新gem5运行；46个完整11-workload profile，共506个profile-workload点。复用原acceptance及recent独立验收，排除失败/缺失I7、smoke和当前运行的924项functional矩阵。所有选中geometry统一查询当前latest-h2dv-fixed的同binary core1-only固定归档，以latest-pdip为分母；不是把各历史fixed测量混成一个矩阵，也不是新固定重放。continuous仅最后完整轮次胜者作为诊断，不解释为锁定配置。

按选中配置归档固定IPC GeoMean排名：I4(15arm)+0.709%、I5(15arm)+0.697%、I7(15arm)+0.655%；对应历史在线IPC相对当前Base PDIP分别-0.137%、-0.447%、-0.132%。三者均来自20261115 IPC suite，原143/143已完成且验收，全部核PDIP背景（core0/core2固定S256W12），binary642a294e…，与当前core1-only Base PDIP binary c976f7c4…有差异。因此在线百分比只能描述性历史对照，不能作为同配置受控收益；统一查询固定归档则只评价这些geometry在当前固定网格的表现，不能证明当前core1-only在线仍会选出它们。

| Workload | I4配置 | 固定变化 | 在线变化 | I5配置 | 固定变化 | 在线变化 | I7配置 | 固定变化 | 在线变化 |
|---|---|---:|---:|---|---:|---:|---|---:|---:|
| noop | S256W6 | +3.513% | +1.791% | S256W6 | +3.513% | +1.369% | S512W6 | +5.312% | +3.063% |
| sibench | S64W18 | +0.983% | +0.128% | S64W18 | +0.983% | +0.207% | S64W18 | +0.983% | +0.859% |
| smallbank | S256W6 | +1.575% | +0.330% | S256W6 | +1.575% | -1.174% | S64W18 | -0.696% | -1.952% |
| tatp | S512W6 | +1.486% | +0.639% | S256W12 | +1.460% | -1.020% | S256W12 | +1.460% | +0.747% |
| tpcc2 | S256W6 | +0.899% | +0.447% | S128W18 | +0.861% | +0.190% | S256W6 | +0.899% | +0.314% |
| twitter | S128W6 | -0.710% | -1.081% | S64W18 | -0.888% | -1.282% | S64W12 | -1.019% | -1.386% |
| voter | S128W12 | -0.486% | -1.103% | S256W18 | -0.246% | -0.792% | S256W12 | -0.530% | -0.937% |
| ycsb | S512W6 | +0.032% | -0.264% | S64W6 | +0.007% | -0.090% | S64W6 | +0.007% | -0.019% |
| kafka | S512W6 | +1.502% | -0.886% | S512W6 | +1.502% | -0.886% | S512W6 | +1.502% | -0.783% |
| tomcat | S1024W6 | -0.992% | -1.102% | S1024W6 | -0.992% | -0.859% | S1024W6 | -0.992% | -1.119% |
| verilator | S128W6 | +0.083% | -0.360% | S128W12 | -0.024% | -0.546% | S64W12 | +0.440% | -0.145% |
| GeoMean | — | +0.709% | -0.137% | — | +0.697% | -0.447% | — | +0.655% | -0.132% |

共同参数：IPC reward，双带宽105%阈值、违规扣0.05，step50000 L2 demand accesses、15动作W6/W12/W18、legacy，无retest/nearby/hierarchy；I4 gamma0.995/c0.010/switchwarmup3000；I5 gamma0.990/c0.010/switchwarmup1000；I7 gamma0.995/c0.005/switchwarmup1000。compatibility reward_weights字段在IPC模式不参与奖励，不把它解读为FEC/L2权重。

若按在线IPC单独排名，前三运行是I7(15arm)-0.132%、I4(15arm)-0.137%、I4(16arm)-0.250%，均是历史多核PDIP背景。当前core1-only已完成范围前三为legacy I5（固定查询+0.546%、在线-0.563%）、I5-stable100（+0.112%、-0.838%）、I5-stable50（-0.252%、-0.995%）。softreset与baseline不同binary，保持描述性含义。没有同一受控矩阵证明某一组正在线总体增益；I4/I5固定排名差只有0.012个百分点，无重复试验，不宣称显著最优。

验证：当前固定/PDIP CSV哈希及352点归档验收核对通过，前三固定与前三在线合计四个不同profile的44点raw stats/config哈希、正确10M/100M ROI、结束标记、退出码、SQLite、metadata/DRAM闭合重新检查通过，所选固定点stats/config哈希检查通过；非获胜profile复用已有完整验收，不声称本次全部506点重新重放。所有纳入profile对应runner/gem5残留0。Python编译、完整离线运行及PNG目视检查通过。源实验完成时间、失败/重试记录保存在逐profile原acceptance；未启动/重试模拟器。

产物：[46组排名](03_diagnostics/h2dv-mab-ranking-20261118/all-profile-ranking.csv)、[506点完整数据含绝对IPC和参数](03_diagnostics/h2dv-mab-ranking-20261118/all-profile-workloads.csv)、[前三33点数据](03_diagnostics/h2dv-mab-ranking-20261118/top3-selected-fixed.csv)、[校验/源证据哈希](03_diagnostics/h2dv-mab-ranking-20261118/validation.json)、[PNG](03_diagnostics/h2dv-mab-ranking-20261118/top3.png)、[PDF](03_diagnostics/h2dv-mab-ranking-20261118/top3.pdf)。

离线复现（在/data1/GB/gem5执行，输出新目录）：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/rank_h2dv_mab_results.py \
  --running-root results/prefetch_reproduction/06_running \
  --fixed-registry results/prefetch_reproduction/01_baseline/registry/latest-h2dv-fixed.json \
  --base-registry results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
  --out "results/prefetch_reproduction/03_diagnostics/h2dv-mab-ranking-$(date +%Y%m%d-%H%M%S)"
```

<!-- h2dv-mab-ranking-20261118:end -->

<!-- h2dv-softreset-results-20261118:begin -->
## 2026-11-18：I5软重置50/100完整数据独立验收，I7尚未生成

类别03_diagnostics；原始结果和分析保留06_running，因为用户请求的四组矩阵尚未完成。I5-stable50为11/11，runner完成于2026-11-17 16:39:18 +08:00；I5-stable100的11/11原始点均有SimPoint结束标记、两段正确10M/100M统计和完整SQLite，最后产物更新于19:25:20 +08:00。后者runner状态停在9/11、Smallbank/Verilator缺少exit-status；保留原记录，通过独立状态机重放、ROI measured/excluded/tail闭合、SQLite integrity/foreign_key、core1-only配置、binary/config/stats哈希复核接受其数据。22/22独立验收通过，统计失败0；已有20个runner退出码均为0；目录内未发现重试记录，本次没有启动/重试实验。根目录对应runner/gem5残留进程0。I7-stable50/100目录都不存在，未启动的原因不能由现有产物确定，不给出44点矩阵整体结果。

两组I5同binary d7c2ce7bc5149e24fbb6b71162b7f0a404b32061fe42fe84d004f14e8cb995e6，初始搜索和首轮稳定阶段对应窗口一致；100相对50的完整11点IPC GeoMean为+0.158%。下表是整段100M ROI IPC，包含初始搜索、切换和局部复测，排除全局10M预热。配置列为最终incumbent，ROI可在局部复测中结束，不能等同最后实际活动配置。

| Workload | IPC50 | IPC100 | 100比50 | 最终incumbent50 | 最终incumbent100 | 切换50/100 | 完成复测50/100 |
|---|---:|---:|---:|---|---|---:|---:|
| noop | 0.509934 | 0.507192 | -0.538% | S128W12 | S128W12 | 38/24 | 6/3 |
| sibench | 0.576452 | 0.576594 | +0.025% | S64W12 | S128W12 | 40/24 | 8/4 |
| smallbank | 0.499022 | 0.505500 | +1.298% | S128W6 | S128W12 | 47/26 | 9/4 |
| tatp | 0.565110 | 0.570348 | +0.927% | S64W12 | S256W6 | 51/27 | 9/4 |
| tpcc2 | 0.914253 | 0.915038 | +0.086% | S512W18 | S512W18 | 19/15 | 1/0 |
| twitter | 0.849444 | 0.849456 | +0.001% | S64W6 | S64W12 | 21/17 | 2/1 |
| voter | 0.825533 | 0.825484 | -0.006% | S128W12 | S128W12 | 30/20 | 3/1 |
| ycsb | 0.854305 | 0.856780 | +0.290% | S128W6 | S64W12 | 27/20 | 3/1 |
| kafka | 0.763597 | 0.760190 | -0.446% | S256W12 | S512W12 | 15/12 | 1/0 |
| tomcat | 0.798264 | 0.797531 | -0.092% | S256W12 | S256W12 | 14/9 | 1/0 |
| verilator | 1.012639 | 1.014736 | +0.207% | S256W18 | S128W12 | 21/17 | 2/1 |
| GeoMean | — | — | +0.158% | — | — | — | — |

稳定阶段已形成，但选优仍不可靠：Noop初选S64W12，100组到第339窗口才改成S128W12；局部各候选只测一次，50组Smallbank在第79窗口S128W6得到IPC约0.5640，而第80窗口S512W6约0.5227，因此迁向小配置，未消除程序阶段和切换后状态差异。Tomcat校准IPC0.472646，ways阶段7/9窗口reward为+1，50组局部复测4/5窗口为+1，饱和令高IPC候选和带宽扣分难以区分；Kafka校准0.451688、ways末尾2窗口饱和，100组仅有100个稳定窗口，在ROI结束前未完成局部复测。100比50的Smallbank/TATP提升约1.298%/0.927%，不能全归因于直接切换耗时：已记录drain/warmup仅分别从0.302%/0.304% ROI周期降至0.166%/0.194%；还改变了驻留配置、程序阶段对应关系和后续表状态，尚无分离因果证据。

默认归档Base PDIP的binary是c976f7c4…，与本次不同；CSV中相对它的百分比仅作逐workload跨binary描述性参考，不据此发布受控speedup或归一化GeoMean，也不把归档固定点当作本次同binary重放。两组同binary比较仍缺少外部workload文件内容哈希冻结和重复试验；细小差异不保证统计显著。按stage筛选IPC覆盖不同指令区间，不能直接计算稳定阶段的性能收益。

证据：[验收JSON](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/validation.json)、[逐workload全部指标](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/per-workload.csv)、[100/50比较](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/matched-100-vs-50.csv)、[阶段指标](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/stage-metrics.csv)、[全部局部复测窗口](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/local-refinement-windows.csv)、[性能/切换/复测PNG](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/comparison.png)、[PDF](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/comparison.pdf)、[逐workload配置轨迹PNG](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/configuration-traces.png)、[PDF](06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-20261118/configuration-traces.pdf)。编译、完整离线运行、22点独立验收通过，两张PNG目视检查通过。

复核、分析、CSV与绘图（在/data1/GB/gem5执行；仅离线读取，输出新目录）：

```sh
python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/analyze_h2dv_softreset.py &&
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_h2dv_softreset.py \
  --experiment results/prefetch_reproduction/06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253 \
  --base-registry results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
  --out "results/prefetch_reproduction/06_running/h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253/analysis-$(date +%Y%m%d-%H%M%S)"
```

正式启动命令已由原始每组manifest.launch_argv、commands.json保留，本次只分析，不重新启动。
<!-- h2dv-softreset-results-20261118:end -->

<!-- h2dv-workload-capacity-20261117:begin -->
## 2026-11-17：H2DV逐workload最优固定容量与性能图

状态：离线绘图完成，未启动gem5；类别03_diagnostics。输入为默认latest-h2dv-fixed与latest-pdip注册版本，352/352源点已通过归档验收；本次核对341固定点、11 Base PDIP、CSV哈希、同binary和归一化闭合，无失败或重试。离线输出时间2026-11-17 21:21 +08:00；没有启动模拟器进程，源实验残留进程检查沿用归档验收。

31配置中按每workload最高IPC选优，GeoMean相对Base PDIP为+1.448%。最佳L2 backing预留容量为5.375–128 KiB，各点和容量见[11点CSV](03_diagnostics/h2dv-workload-capacity-20261117-v2/best-per-workload.csv)；[341点CSV](03_diagnostics/h2dv-workload-capacity-20261117-v2/all-fixed-points.csv)、[数据校验](03_diagnostics/h2dv-workload-capacity-20261117-v2/validation.json)。[汇总PNG](03_diagnostics/h2dv-workload-capacity-20261117-v2/best-capacity-and-speedup.png)及[PDF](03_diagnostics/h2dv-workload-capacity-20261117-v2/best-capacity-and-speedup.pdf)展示11点最优容量与IPC提升，包含GeoMean；[逐workload敏感性PNG](03_diagnostics/h2dv-workload-capacity-20261117-v2/per-workload-capacity-sensitivity.png)及[PDF](03_diagnostics/h2dv-workload-capacity-20261117-v2/per-workload-capacity-sensitivity.pdf)展示全部31配置。Python编译、完整离线读取和两张图目视检查通过。

观察支持不同workload的最优容量与组织不同、增大容量不保证IPC提高。容量仅含L2 backing，不含共同的256 entries/8 ways本地表；同容量不同sets/ways仍可有不同结果。仅单SimPoint且无重复，微小差距无显著性保证；最优点不等于最低容量需求。Twitter/Voter/Tomcat最优点仍弱于Base PDIP。保留Sibench S256W12异常和未明原因标注。

复核、CSV与绘图命令（在/data1/GB/gem5执行；输出目录必须不存在）：

```sh
python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/plot_h2dv_workload_capacity.py &&
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_h2dv_workload_capacity.py \
  --fixed-registry results/prefetch_reproduction/01_baseline/registry/latest-h2dv-fixed.json \
  --base-registry results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
  --out "results/prefetch_reproduction/03_diagnostics/h2dv-workload-capacity-$(date +%Y%m%d-%H%M%S)"
```

正式实验启动/终止检查不适用：复用已验收归档，不重新测量。
<!-- h2dv-workload-capacity-20261117:end -->

<!-- h2dv-I5-vs-S256W8-20261117:begin -->
## 2026-11-17：I5在线与归档固定S256W8的性能和带宽对照

复用完整I5验收及默认31配置归档，不启动gem5。11/11归档S256W8重新核对stats/config哈希、完成标记、10M/100M统计、core1指标和带宽闭合；同binary。在线IPC GeoMean相对S256W8为-1.168%，8/11点下降；外部输入内容哈希未由在线runner冻结的限制沿用。S256W8是比较对象，未加入在线15动作。带宽为core1 L2→L3 payload和系统DRAM读写burst，取整段ROI平均。

| Workload | S256W8 IPC | I5 IPC | IPC变化 | L2-L3带宽变化 | DRAM带宽变化 |
|---|---:|---:|---:|---:|---:|
| noop | 0.561109 | 0.546464 | -2.610% | +4.576% | +4.663% |
| sibench | 0.580097 | 0.575099 | -0.861% | +17.274% | +0.760% |
| smallbank | 0.515238 | 0.497705 | -3.403% | +15.525% | +4.780% |
| tatp | 0.576877 | 0.563540 | -2.312% | +13.377% | +5.259% |
| tpcc2 | 0.903374 | 0.909038 | +0.627% | -2.446% | -3.569% |
| twitter | 0.849576 | 0.845232 | -0.511% | +0.185% | +0.257% |
| voter | 0.827139 | 0.824319 | -0.341% | +2.257% | +2.269% |
| ycsb | 0.852831 | 0.854424 | +0.187% | +1.017% | +0.985% |
| kafka | 0.786211 | 0.764873 | -2.714% | -2.682% | +0.198% |
| tomcat | 0.797977 | 0.798813 | +0.105% | +1.932% | +1.213% |
| verilator | 1.018094 | 1.008751 | -0.918% | +7.009% | +7.052% |
| GeoMean | — | — | -1.168% | — | — |

产物：[逐workload绝对值与变化CSV](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-vs-S256W8-20261117/per-workload.csv)、[验收](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-vs-S256W8-20261117/validation.json)、[PNG](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-vs-S256W8-20261117/comparison.png)、[PDF](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-vs-S256W8-20261117/comparison.pdf)。图已目视检查；带宽不合并不同workload的GB/s。Python编译和完整11点离线读取通过。

复核、CSV和绘图命令（新输出目录）：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/report_h2dv_geometry_comparison.py \
  --online-analysis results/prefetch_reproduction/06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2 \
  --fixed-registry results/prefetch_reproduction/01_baseline/registry/latest-h2dv-fixed.json \
  --geometry S256W8 \
  --out "results/prefetch_reproduction/06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-S256W8-recheck-$(date +%Y%m%d-%H%M%S)"
```
<!-- h2dv-I5-vs-S256W8-20261117:end -->

<!-- h2dv-legacy-I5I7-20261117:begin -->
## 2026-11-17：core1 原始15动作 DUCB：I5完整验收，I7资源路径失败

- I5于2026-11-17 18:26:38（北京时间）完成176/176：165固定点、11在线点；失败0、重试0，无相关runner/gem5残留。I7于18:26:38启动，11个S256W12参考任务均因/data2/cpu_workload下SimPoint路径不存在而退出1，其余165项跳过（包括全部11在线点），0/176成功，无残留。status.failed=176包含skipped，实际进程失败11次。不能称两组实验全部成功；不计算I7或两组合并聚合，整轮仍留06_running。
- 本次命令未指定reuse-fixed-experiment，所以重新运行固定矩阵，并以每个workload新测S256W12作为在线IPC和双带宽参考；归档Base PDIP只用于结果对照。I5参数gamma0.990/exploration0.010、step50000、switch-warmup1000、超105%扣0.05一次、10M/100M、jobs48、timeout72000。原15动作，core1 PDIP，其他核FDIP；bit-reverse/shared-tail，PTW-off，全量预取DB关闭，仅控制器SQLite。
- 已通过每点exit/精确argv/唯一SimPoint标记/两块warmup和ROI统计/SQLite完整性与外键/core1隔离/PTW-off/metadata和DRAM闭合；11在线轨迹独立逐窗口reward、Q/count/sample、UCB决策及measured/excluded/tail闭合。165新固定点IPC与所选归档逐点完全一致，实际配置仅readfile路径不同且内容哈希一致。binary与归档Base PDIP/fixed相同：c976f7c4589a2f74f371e754aa7ee15cdde739a2a5457a1b0b32100f844fcf52。CPU/缓存/翻译配置匹配，保留H2DV所需prefetch/MMIO控制节点差异。
- 外部kernel/disk/checkpoint/SimPoint启动路径及sid与归档命令一致，但runner未冻结外部文件内容哈希；目前/data2/cpu_workload不存在，因此无法补做输入内容校验。不把本轮注册为新的可复用baseline。

下表IPC百分比均相对当前归档Base PDIP；“选中固定”是最终最高Q配置的独立固定测量，并非在线运行IPC。

| Workload | 在线IPC | 在线变化 | 最终选中 | 选中固定变化 | 15动作固定IPC最优 | 最优固定变化 |
|---|---:|---:|---|---:|---|---:|
| noop | 0.546464 | +1.433% | S256W6 | +3.513% | S512W6 | +5.312% |
| sibench | 0.575099 | +0.065% | S128W12 | +0.681% | S512W6 | +1.304% |
| smallbank | 0.497705 | -2.083% | S128W18 | +0.761% | S512W6 | +2.212% |
| tatp | 0.563540 | -1.223% | S256W12 | +1.460% | S512W6 | +1.486% |
| tpcc2 | 0.909038 | +0.118% | S1024W18 | +0.311% | S1024W6 | +3.398% |
| twitter | 0.845232 | -1.282% | S64W18 | -0.888% | S1024W12 | -0.247% |
| voter | 0.824319 | -0.792% | S256W18 | -0.246% | S128W18 | -0.180% |
| ycsb | 0.854424 | -0.090% | S64W6 | +0.007% | S1024W6 | +0.202% |
| kafka | 0.764873 | -0.886% | S512W6 | +1.502% | S512W6 | +1.502% |
| tomcat | 0.798813 | -0.859% | S1024W6 | -0.992% | S128W6 | -0.170% |
| verilator | 1.008751 | -0.546% | S128W12 | -0.024% | S64W18 | +0.499% |
| GeoMean（仅完整I5） | — | -0.563% | — | +0.546% | — | +1.379% |

- 观察：最终配置固定收益为正但在线损失，提示最终选择质量与整段动态执行要分开。Kafka最终选中固定IPC第1的S512W6（+1.502%），在线却-0.886%，有效窗口中该配置占周期71.69%；其余阶段与表状态动态均可能影响，不把差额全算作切换开销。TATP最终S256W12固定+1.460%，在线-1.223%，实际占有效测量周期最多的是S64W12（50.00%）。Smallbank最终S128W18固定+0.761%，在线-2.083%，该配置占有效窗口周期80.69%。
- 选择质量：Noop选中IPC第4、Smallbank第6、TPCC2第9、Twitter第12、Verilator第9，仍有固定最优差距。Kafka纯IPC最优S512W6在固定reward仅第9：相对S256W12双带宽超限后的reward为-0.019824，而S64W12为+0.028686，说明当前带宽惩罚目标不等于纯IPC目标。
- 动态行为：全11点3084有效窗口、781次切换；逐workload的次数和驻留比例见CSV。Voter199窗口/123切换、Twitter183/101、Tomcat119/68；不能只由这些计数推断性能损失因果。Sibench S256W12异常IPC0.350209仍保留，全部505在线窗口相对该参考带宽超限；在线相对Base PDIP只有+0.065%，不能把相对异常S256W12的大reward解释为实际大提升。
- 指标：在线FEC MPKI、L2 demand MPKI、L2-L3 payload和DRAM burst带宽逐workload绝对值、Base值及归一化比率均在per-workload.csv，所有176点的绝对值在all-metrics.csv。miss和带宽是观测，不单独证明污染、预取无用或切换的因果。

产物：[逐workload](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/per-workload.csv)、[176点原始指标](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/all-metrics.csv)、[固定点重现](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/fixed-repeat-vs-archive.csv)、[驻留与Q](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/configuration-occupancy.csv)、[验收和I7失败明细](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/validation.json)、[IPC图PNG](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/ipc-vs-base-pdip.png)、[PDF](06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-20261117-v2/ipc-vs-base-pdip.pdf)。PNG已目视检查。

复核完成状态、验收、CSV与绘图使用同一离线命令（输出目录必须新建，不启动gem5）：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/report_h2dv_legacy.py \
  --experiment results/prefetch_reproduction/06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949 \
  --profile I5 \
  --base-registry results/prefetch_reproduction/01_baseline/registry/latest-pdip.json \
  --fixed-registry results/prefetch_reproduction/01_baseline/registry/latest-h2dv-fixed.json \
  --out "results/prefetch_reproduction/06_running/h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949/analysis-I5-recheck-$(date +%Y%m%d-%H%M%S)"
```

启动命令保留在I5/I7 manifest.launch_argv和commands.json；本次只做离线分析，未启动或重试正式实验。分析脚本Python编译及完整176点验收通过。
<!-- h2dv-legacy-I5I7-20261117:end -->

<!-- h2dv-soft-reset-20261117:begin -->
## 2026-11-17：分层 DUCB 稳定阶段与 50/100 epoch 局部复测（短测验收通过）

- 新增可选 `--hierarchical-ucb --hierarchical-soft-reset`，默认稳定100个有效epoch，`--soft-reset-epochs 50`可缩短为50。初次在线校准、sets和ways搜索后进入稳定阶段；进入ways保留既有DUCB历史，稳定阶段继续更新和折扣，不清空Q/count/samples。
- 到期后先重新测当前配置，再测相邻sets和相邻ways，最多4个邻居；每项1个有效epoch，以本轮新reward选胜者，同分保留当前配置，随后重新计时稳定。候选仍为原15动作，不含对角线或索引绕回。初始在线校准参考在ROI内冻结；不与旧continuous全局重搜模式同时启用。
- 实现选择：额外保存最多5项临时新reward，不新增第二张历史Q表。控制器计算仍为零模拟周期模型；沿用已有重配置、排空及切换预热路径，未实现物理低功耗计数器。PDIP表重配置语义不变，不能把保留控制器历史解释为任何几何切换均完整保留所有表项。
- 验证：`scons build/X86/gem5.fast -j16`通过；C++独立测试覆盖全部15几何的二维邻居、精确50/100周期、历史保留、新观测迁移、同分保留及旧模式；Python编译、旧continuous轨迹回归、逐窗口独立Q/count/sample/reward/决策回放、ROI闭合、core1-only PDIP、PTW-off、SQLite integrity/foreign keys均通过。binary SHA256 `d7c2ce7bc5149e24fbb6b71162b7f0a404b32061fe42fe84d004f14e8cb995e6`。

| 短测workload | 稳定周期 | Warmup / ROI指令 | 总有效窗口 | 稳定窗口 | 局部复测窗口 | 完整复测轮数 | 完成时间（北京时间） |
|---|---:|---:|---:|---:|---:|---:|---|
| Verilator | 50 | 100k / 10M | 93 | 79 | 5 | 1 | 2026-11-17 13:26:43 |
| Verilator | 100 | 100k / 3M | 275 | 258 | 8 | 2 | 2026-11-17 13:26:03 |

- 两点均采用缩短的校准/sets/ways预算1/5/3；50周期使用step10000/switch1000，100周期使用step1000/switch100。因此只验收状态机，不比较两点性能。2/2完成、失败0、重试0，无本短测runner/gem5残留；不影响其他正在运行的正式实验。先前3M/step10000短测只产生28窗口，未达到50周期，仅作为初始阶段验证，不计入上述完整复测验收。
- 正式11-workload矩阵尚未启动，未发布性能、speedup或GeoMean。
- 证据：[验收JSON](05_smoke_setup/h2dv-soft-reset-validation-20261117-1330/validation.json)、[阶段CSV](05_smoke_setup/h2dv-soft-reset-validation-20261117-1330/stage-coverage.csv)、[复测胜者CSV](05_smoke_setup/h2dv-soft-reset-validation-20261117-1330/refinement-winners.csv)、[阶段覆盖PNG](05_smoke_setup/h2dv-soft-reset-validation-20261117-1330/stage-coverage.png)、[PDF](05_smoke_setup/h2dv-soft-reset-validation-20261117-1330/stage-coverage.pdf)。PNG已目视检查；原始commands/manifest/status、冻结binary和SQLite保留在对应smoke目录。
<!-- h2dv-soft-reset-20261117:end -->

<!-- h2dv-continuous-i5i7-20261117:begin -->
## 2026-11-17：I5/I7 15 动作 core1 连续分层搜索（22/22 验收通过）

- I5 于 01:43:13、I7 于 04:33:17（北京时间）完成，各 11/11；失败 0、重试 0，无相关 runner/gem5 残留。每点唯一 SimPoint 完成标记、正确 10M/100M stats、SQLite integrity/foreign key、在线 pooled calibration、逐窗口 UCB 状态与决策、reward/双带宽阈值和 measured/excluded/tail ROI 闭合均通过。
- 仅 core1 开启 PDIP；其他核仅 FDIP；PTW cache 关闭，仅控制器 h2dv.sqlite，未启用全量预取 DB。候选为 5 种 sets、W6/W12/W18 共 15 动作；校准3、选sets15、选ways9个有效epoch，每轮结束立即重启，无锁定停留阶段。I5 gamma0.990/exploration0.010，I7 gamma0.995/exploration0.005；step50000、切换预热1000 demand accesses；带宽超参考105%时 reward 扣0.05，两路同时检查。
- 在线运行 binary SHA256 `0be94e5cb29c665bb34d2188e66eaeb83485faf534e6226d47c0392e85158b22`；新归档 fixed/Base PDIP binary 为 `c976f7c4589a2f74f371e754aa7ee15cdde739a2a5457a1b0b32100f844fcf52`。下表对照用户指定新 baseline，属于跨二进制描述性比较；本实验没有同 binary 静态对照，不能据此隔离控制器的因果收益。两在线 profile 的同 workload 配置仅 gamma/exploration/readfile 路径不同，readfile 内容相同。

| Workload | Base PDIP IPC | I5 在线 IPC | I5 相对 Base | I7 在线 IPC | I7 相对 Base |
|---|---:|---:|---:|---:|---:|
| noop | 0.538741 | 0.490586 | -8.938% | 0.487982 | -9.422% |
| sibench | 0.574724 | 0.572875 | -0.322% | 0.572304 | -0.421% |
| smallbank | 0.508293 | 0.481204 | -5.329% | 0.480901 | -5.389% |
| tatp | 0.570519 | 0.544561 | -4.550% | 0.555360 | -2.657% |
| tpcc2 | 0.907969 | 0.910039 | +0.228% | 0.909843 | +0.206% |
| twitter | 0.856210 | 0.847960 | -0.964% | 0.847232 | -1.049% |
| voter | 0.830903 | 0.823078 | -0.942% | 0.823214 | -0.925% |
| ycsb | 0.855195 | 0.854156 | -0.121% | 0.852932 | -0.265% |
| kafka | 0.771710 | 0.762636 | -1.176% | 0.754260 | -2.261% |
| tomcat | 0.805735 | 0.795144 | -1.314% | 0.794885 | -1.347% |
| verilator | 1.014286 | 1.004506 | -0.964% | 1.003418 | -1.072% |
| GeoMean | — | — | -2.256% | — | -2.275% |

| Workload | I5 完整搜索轮数 / 切换次数 | I7 完整搜索轮数 / 切换次数 |
|---|---:|---:|
| noop | 14 / 188 | 14 / 187 |
| sibench | 18 / 267 | 19 / 269 |
| smallbank | 19 / 255 | 19 / 265 |
| tatp | 18 / 261 | 18 / 272 |
| tpcc2 | 3 / 60 | 3 / 58 |
| twitter | 6 / 107 | 6 / 96 |
| voter | 7 / 115 | 7 / 105 |
| ycsb | 7 / 132 | 7 / 114 |
| kafka | 4 / 78 | 4 / 79 |
| tomcat | 4 / 71 | 4 / 53 |
| verilator | 6 / 89 | 6 / 86 |

- I5 总计3037有效窗口、106完整轮次、1623次切换；I7为3078窗口、107轮、1584次切换。持续搜索每27个有效窗口清空阶段学习状态并重新校准，没有独立利用阶段。每轮固定3个校准窗口，sets初始化5次、ways初始化3次，短期初始化反复发生；不能把所有剩余窗口都视为对胜出完整配置的利用。
- Noop、Smallbank、TATP下降较大。Noop在有效测量窗口中占CPU周期最多的是S64W12，I5占26.7%、I7占36.6%；相同15动作的归档固定IPC最高为S512W6。这里提示小表驻留和反复搜索值得排查，不能证明某个单独机制导致下降。
- 排除在reward窗口之外的ROI周期占比逐workload约1.18%–2.02%，完整ROI IPC仍包含这些周期。该占比是切换/排空/预热等统计区间占比，不是相对不切换反事实的净开销；缓存、表状态扰动的后续影响也不能由此单独量化。
- Sibench归档S256W12异常点保留；不把受此点影响的相对单一S256W12聚合提升当成控制器改进证据。没有固定胜者重跑；最后一轮胜者、当前阶段和有效窗口驻留占比均在CSV中明确区分。

产物：[逐workload在线指标及配置](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/per-workload.csv)、[GeoMean](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/geomean.csv)、[逐轮胜者](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/round-winners.csv)、[15动作窗口驻留](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/configuration-occupancy.csv)、[验收](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/validation.json)、[配置差异](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/baseline-config-differences.json)、[IPC PNG](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/online-ipc-vs-base-pdip.png)、[PDF](06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351/analysis-online-20261117/online-ipc-vs-base-pdip.pdf)。

启动记录：本次为完成结果的离线验收，未启动gem5。用户原始启动参数保存在I5/I7各自manifest.json的launch_argv，11条精确argv各在commands.json；不重新执行正式启动。完成检查、CSV与图表重建（输出须为新目录）：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/report_h2dv_continuous.py   --experiment results/prefetch_reproduction/06_running/h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351   --base-registry results/prefetch_reproduction/01_baseline/registry/pdip-base-event-delta34-core1only-ptwoff-10m100m-20261117-052150.json   --fixed-registry results/prefetch_reproduction/01_baseline/registry/h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150.json   --out "results/prefetch_reproduction/06_running/h2dv-continuous-analysis-replay-$(date +%Y%m%d-%H%M%S)"
```

<!-- h2dv-continuous-i5i7-20261117:end -->

<!-- h2dv-core1-default-baselines-20261117:begin -->
## 当前默认固定配置与 PDIP baseline（用户指定，2026-11-17）

默认归档为 [h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150](01_baseline/h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150/README.md)。固定配置入口 [latest-h2dv-fixed](01_baseline/latest-h2dv-fixed/)，PDIP 分母入口 [latest-pdip](01_baseline/latest-pdip/)，对应 [固定配置 registry](01_baseline/registry/latest-h2dv-fixed.json) 和 [PDIP registry](01_baseline/registry/latest-pdip.json)。本次为离线归档，未启动新的 gem5 运行。

- 原实验于 2026-11-17 05:21:50（北京时间）完成；固定配置 341/341、同批 Base PDIP 11/11，合计 352/352，失败 0、重试 0，无相关残留进程。归档复核通过 4 311 个文件哈希及逐点 stats/config/完成标记/IPC；DB 关闭，无 SQLite 待检。
- 全部 arm 仅 core1 开启 PDIP，core0/core2 仅 FDIP；PTW cache 关闭，10M 预热、100M ROI。固定表 sets 64/128/256/512/1024、ways 4/6/8/12/16/18，加 L1-only；local256/8，bit-reverse、shared-tail。Base PDIP 为同 binary 的 event-trigger signed delta34、512 sets / 8 ways、tag10、25% training。
- [固定配置逐点 CSV](01_baseline/latest-h2dv-fixed/fixed-configurations.csv)、[Base PDIP CSV](01_baseline/latest-pdip/baseline-pdip.csv)、[PDIP speedup 矩阵（含 GeoMean）](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/speedup-vs-pdip-matrix.csv)、[FDIP speedup 矩阵（含 GeoMean）](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/speedup-vs-fdip-matrix.csv)、[GeoMean CSV](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/geomean.csv)。图：[相对 PDIP PNG](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/speedup-vs-pdip.png)、[PDF](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/speedup-vs-pdip.pdf)，以及 [相对历史 FDIP PNG](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/speedup-vs-fdip.png)、[PDF](01_baseline/latest-h2dv-fixed/analysis/fdip-pdip-speedup/speedup-vs-fdip.pdf)。
- Sibench S256W12 相对同批 Base PDIP IPC 下降约 39.06%；完成、配置和 ROI 检查通过，原因尚未定位，保留此点及其聚合贡献。单 workload 单 SimPoint、无重复试验；数据集默认选择不指定单一最优 geometry，也不改变在线动作空间。
- 原始实验、旧固定配置和旧 PDIP 版本保留；历史 FDIP registry 与数据未切换。原始 command/log/config 保留，归档内 binary 链接已改为内部链接，每个 run 的 command.json 供 runner 复用。

归档已执行，目标必须不存在，不要覆盖重跑：

```sh
python3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_core1_baselines.py \
  --source results/prefetch_reproduction/06_running/h2dv-fixed31-base-core1only-10m100m-20261116-202250 \
  --out results/prefetch_reproduction/01_baseline/h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150 \
  --pdip-version pdip-base-event-delta34-core1only-ptwoff-10m100m-20261117-052150
```

归档完成检查（可重复执行）：

```sh
python3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_core1_baselines.py \
  --verify-only --out results/prefetch_reproduction/01_baseline/latest-h2dv-fixed
```

分析、逐点 CSV 与图表离线重建，输出须为新目录；原始启动 argv 保存在归档 commands.json，本次不需要新实验启动命令：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/report_h2dv_fixed_core1.py \
  --experiment results/prefetch_reproduction/06_running/h2dv-fixed31-base-core1only-10m100m-20261116-202250 \
  --fdip-registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-l2tlb1536-ptwoff-10m100m-20261015-215014.json \
  --out "results/prefetch_reproduction/06_running/h2dv-fixed-core1-analysis-replay-$(date +%Y%m%d-%H%M%S)"
```

- 复用要求binary SHA256、实际配置、输入指纹、workload/SimPoint和测量区间全部匹配；源码、结构、binary或scope变化后需新版本。
- 历史FDIP仍取[latest-fdip-pdip](01_baseline/latest-fdip-pdip/)的`baseline-fdip.csv`，其binary不同且PTW关闭，仅作描述性参考，不作为受控配对数据。

<!-- h2dv-core1-default-baselines-20261117:end -->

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

<!-- pdip-crft-v2-parallel:begin -->
## 已完成：PDIP T0 / CRFT 并行正式对照

- 用户执行脚本后，正式矩阵 [EXPERIMENT.md](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/EXPERIMENT.md)、[原始结果](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/formal/)、[验收脚本](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/check.sh)已完成。22/22、exit0、失败0、无残留进程；`check.sh` 复验通过。
- 11个固定workload/SimPoint，每个跑FDIP+PDIP T0和FDIP+CRFT，共22个；同一已验证binary `58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59`、同一冻结config、data2输入。PDIP unified-trigger/512x8/tag10/train25%，CRFT512x8；BTB8192，SQL/source-relative/timely/FEC-BTB/ideal/victim关闭。
- 共用一个16-job线程池，总并发最多16，10M warmup+100M measurement，单run timeout24000s，wrapper wall-timeout604800s。输出分别在formal/<workload>/{pdip,crft}/simpoint-<sid>；无需启动两套各16-job的runner。
- 指标采用实际core1和L1I child路径：IPC、accuracy、严格timelyRate、timelyCoverage及duplicateDropRate；全部22/22完成、唯一ROI markers、同配置与统计闭合、输入指纹、无残留进程后才输出逐workload CSV及CRFT/PDIP speedup PNG/PDF（含GeoMean）。覆盖率为实际供给贡献；无FDIP-only增量覆盖率对照。
- 启动：`bash results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/launch.sh`；监控：`util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254 --follow`；完成检查/CSV/绘图：`bash results/prefetch_reproduction/06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/check.sh`。既有输出拒绝覆盖，重测需要新ID。
- 结果：[逐 workload IPC/speedup CSV](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/performance.csv)、[child 指标 CSV](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-v2.csv)、[speedup 图](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/speedup.png)、[child metrics 图](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/child-metrics.png)、[11-workload 总览图 PNG](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-overview.png)、[总览图 PDF](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-overview.pdf)、[总览图数据 CSV](06_running/pdip-crft-metrics-v2-11workloads-20261009-2254/analysis/metrics-overview.csv)。CRFT/PDIP IPC GeoMean=0.998519；CRFT 较快5/11、较慢6/11。固定11个代表点算术均值：PDIP/CRFT accuracy=67.01%/85.72%，strict timelyRate=81.29%/95.05%，timelyCoverage=6.45%/15.32%。
- speedup 定义为 `IPC(CRFT arm) / IPC(PDIP T0 arm)`；CRFT 相对 PDIP 的逐 workload speedup 为：noop 0.9874、sibench 0.9807、smallbank 0.9880、tatp 0.9886、TPCC2 0.9789、twitter 1.0049、voter 1.0221、ycsb 1.0336、kafka 1.0011、tomcat 0.9969、verilator 1.0028。该结果是固定代表点的 unweighted GeoMean，不是完整 workload 权重估计。
<!-- pdip-crft-v2-parallel:end -->

<!-- prefetch-metrics-v2:begin -->
## 已实施并通过短验证：各 child 独立 prefetchMetricsV2

- 公共 cache 观察点按真实 RequestPtr 归属 FDIP/PDIP/CRFT，保留 legacy 统计和 predictor feedback。`pfLate` 仍是历史 admission duplicate proxy；新 lateUseful 由实际 demand 等待定义，并拆成 lateMshr 与 lateReady。
- [最终预检与验证记录](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/EXPERIMENT.md)。`Q=A+D`、`A=T+L+N+O+X+P`；accuracy=(T+L)/A，timelyRate=T/(T+L)，timelyCoverage=child timely demand episodes/shared first-demand episodes。ROI accepted cohort 与 demand episode cohort 分开，warmup accepted 作为 carry-in；响应依据实际 extracted MSHR targets，timely 还检查 whenReady。
- gem5.fast 构建、18/18 lifecycle tests、6/6 workload path tests、6/6 SE、6/6 FS 全部通过；2026-10-09T22:32:17+08:00 完成，失败/重试/本轮残留进程为0。FDIP、PDIP T0、CRFT 的实际实例、cache requestor admission、所有 stats block 的事件闭合与公式一致性通过；reset carry-in、cache/MSHR/WB duplicate、lateReady、standalone均覆盖。冻结binary SHA256：`58984cfc851a89d55650c460d2c03464b46b8e42675355c2d144d412c104df59`。
- data2 根目录已用于kernel/disk/checkpoint/SimPoint，amd64和amd64-java正式image均可恢复；11/11输入集合、33/33三臂dry-run已核对。路径提交 `0b5551881e`。旧2105/2201的初版metric验证已reject并删除raw metric与旧binary，由2227新binary完全重跑替代，不混用统计；其中独立输入迁移验证仍有效。
- bounded FS逐workload证据：Verilator PDIP A259=T141+L34+N84，CRFT A135=T92+L4+N39；TPCC2 PDIP A2421=T1195+L407+N813+P6，CRFT A4609=T3880+L108+N618+P3。所有FDIP/SE逐case数值和分母见[CSV](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/metrics-v2.csv)、[validation](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/validation.json)、[PNG](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/metrics-v2.png)、[PDF](05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/analysis/metrics-v2.pdf)。需求包含speculative fetch；accuracy受pending截尾，coverage是实际供给贡献，不是增量miss消除率。
- 复验launch：`bash results/prefetch_reproduction/05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/launch-smoke.sh`（已完成目录拒绝覆盖，重跑须新ID）；completion/CSV/figure：`bash results/prefetch_reproduction/05_smoke_setup/prefetch-metrics-v2-final-smoke-20261009-2227/check-smoke.sh`。尚未启动正式性能矩阵，不能用本轮短测试解释历史speedup；正式对照需同binary并由用户通过wrapper启动。实际dirty构建源码已冻结，不声明pristine HEAD独立构建通过。
<!-- prefetch-metrics-v2:end -->

<!-- crft-speedup-reference-20261009:begin -->
## 已完成绘图：CRFT 对历史 FDIP/PDIP 的 IPC speedup 参考

- 2026-10-09T15:52:00+08:00 复核：CRFT history 正式组 11/11 完成，FDIP/PDIP baseline 22/22 完成；wrapper complete/exit0/failed0。逐 CRFT workload 的唯一完成 marker、最终 measurement block、100M 指令数、实际配置、request 与 lifetime closure 通过；登记的 baseline 原始文件哈希、两个 binary 哈希及 70 个冻结输入指纹匹配检查通过。
- 数据：[CRFT 原始结果](06_running/crft-only-11workloads-history-20261009-1128/formal/)、[FDIP/PDIP 原始结果](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/)。测量对象为 core1，10M warmup + 100M measurement；IPC 从最后完整 stats block 的 `thread_0.numInsts / numCycles` 计算，speedup 为 `IPC(CRFT)/IPC(baseline)`，百分比为 `(speedup-1)*100`。
- 本图是用户要求的跨 binary 历史参考：CRFT SHA256 `545509bd56f78b8477c58d996ef717589614ce78a4ef74503b91f23a2b910e7d`，FDIP/PDIP SHA256 `1e179dae77ea62eb1144fa5ed01235f738875dbdf175bb8d6a81c7d8fe598503`。11 个比值的未加权 GeoMean 相对 FDIP 为 1.010759x（+1.075900%），相对 FDIP+PDIP T0 为 0.998519x（-0.148079%）；不注册为同 binary 归一化结果，不据此隔离 CRFT 因果收益。
- [逐 workload CSV](06_running/crft-only-11workloads-history-20261009-1128/analysis-speedup-reference-20261009-1552/crft-speedup-reference.csv)、[PNG](06_running/crft-only-11workloads-history-20261009-1128/analysis-speedup-reference-20261009-1552/crft-speedup-reference.png)、[PDF](06_running/crft-only-11workloads-history-20261009-1128/analysis-speedup-reference-20261009-1552/crft-speedup-reference.pdf)、[来源与哈希](06_running/crft-only-11workloads-history-20261009-1128/analysis-speedup-reference-20261009-1552/provenance.json)。图包含 11 个 workload、GeoMean 和 binary 差异说明。
- 本次只分析/绘图，没有启动实验；历史 launch 命令保留在各自 EXPERIMENT.md，不应重新执行已完成目录的 launch。绘图脚本语法检查、实际数据生成、数值复核及 PNG 目视检查通过。结果目录保留原位。

从 `/data1/GB/gem5` 执行；最后一个命令用于新输出目录，不覆盖既有图：

```bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128
python3 results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/runtime/verify_inputs.py --root results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_crft_speedup_reference.py --crft-root results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128 --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 --baseline-registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json --out results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/analysis-speedup-reference-recheck
```
<!-- crft-speedup-reference-20261009:end -->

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

<!-- crft-only-11workload:begin -->
## 未完成：CRFT-only 11-workload 全部超时

- 实验 ID：`crft-only-11workloads-indexed-20261008-221906`；目录：[06_running/crft-only-11workloads-indexed-20261008-221906](06_running/crft-only-11workloads-indexed-20261008-221906/EXPERIMENT.md)。本轮只运行 `FDIP+CRFT` 的 11 个 workload、共 11 jobs；已有 FDIP/PDIP 结果不重跑。
- Binary SHA256：`ece43a2afc61d793b1215bf80aeae98d9de50b1bb35b0e45d08527a36300b531`。CRFT 仍通过 `--fdp --crft` 启用 FDIP companion；优化后的 indexed request bookkeeping 已通过 TPCC2 100K 三臂 smoke。
- Scope：10M warmup + 100M measurement，SimPoint SID 固定为 `0,2,2,1,3,3,3,1,0,0,0`，并发 11，单任务 timeout 24000s，正式 wrapper `expected-runs=11`。
- 旧的 33-run 三臂目录 `fdip-pdip-crft-11workloads-indexed-20261008-220110` 保留为未启动草稿；不作为本轮 launch 目录。
- 完成门槛：11/11 `end of SimPoint interval`、stats/config/time/command/exit 文件非空、CRFT/L1I/request/training/translation/feedback 闭合、无残留进程；分析命令输出逐 workload CRFT CSV 和 PNG/PDF。正式启动命令及限制见 [EXPERIMENT.md](06_running/crft-only-11workloads-indexed-20261008-221906/EXPERIMENT.md)。
- 实际运行：2026-10-08T22:42:48+08:00 至 2026-10-09T05:23:18+08:00；wrapper incomplete、runner exit1，0/11 完成，11/11 单任务24000s超时，0次重试；2026-10-09T09:55:15+08:00 复核无本实验残留 runner/gem5。`failed=0`只表示日志未识别fatal等标记，不能解释为11个任务成功。
- 三个非空 stats 均只有 warmup block：Verilator/Tomcat/TPCC2 的10M core1 warmup耗时1401.33/20403.14/22124.02s；其余8个没有warmup完成标记且stats为空。逐workload状态见 [CSV](06_running/crft-only-11workloads-indexed-20261008-221906/analysis-status-20261009-1000/workload-status.csv)、[审计JSON](06_running/crft-only-11workloads-indexed-20261008-221906/analysis-status-20261009-1000/audit.json)、[PNG](06_running/crft-only-11workloads-indexed-20261008-221906/analysis-status-20261009-1000/workload-status.png)、[PDF](06_running/crft-only-11workloads-indexed-20261008-221906/analysis-status-20261009-1000/workload-status.pdf)。不发布本轮IPC/MPKI/speedup/GeoMean；保留在06_running。
- 11个实际config已核验；三个warmup CRFT lookup/training/translation/negative-feedback/miss/accepted闭合通过。历史FDIP同workload/SID的warmup耗时Verilator199.28s、Tomcat130.52s、TPCC2205.12s，仅作宿主运行速度诊断；binary和启动时刻不同，不能构造严格性能对比。[历史逐workload宿主耗时](06_running/crft-only-11workloads-indexed-20261008-221906/analysis-status-20261009-1000/historical-warmup.csv)。
- 优先排查 `CrftCallTracker::pending` 生命周期：FIFO有6项上限，pending无上限；每个FTQ squash全表扫描，已消费FTQ中的wrong-path调用可能缺少清理。小型测试证实FIFO淘汰后未提交调用仍被pending保留，2K/20K/100K项的500次扫描约0.007/0.165/0.847s；尚无本轮运行期map大小/profile，不能宣称已证明主因。100K smoke不能排除长跑增长问题，29.47s总耗时也不能简单乘1100推算正式耗时。
- 冻结runner未实现`time.txt/command.json/exit-status.json`落盘，导致无法核查本轮CPU利用率与timeout时最终进度；child `pfUnused`为Multi广播，不能解释成CRFT专属unused。完整诊断限制、测试和复现命令见实验记录；正式性能analysis因0/11完成而不适用。
- 状态审计/CSV/PNG/PDF命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_run_progress.py --root results/prefetch_reproduction/06_running/crft-only-11workloads-indexed-20261008-221906 --historical-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 --out results/prefetch_reproduction/06_running/crft-only-11workloads-indexed-20261008-221906/analysis-status-20261009-1000`。输出目录为新目录时运行，保留已有分析artifact；launch/completion命令见上方实验记录。
<!-- crft-only-11workload:end -->

<!-- tpcc2-three-arm-two-target:begin -->
## 已准备待用户启动：FDIP / FDIP+PDIP T0 / FDIP+CRFT TPCC2 1M+1M

- 实验 ID：fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200；最终类别 03_diagnostics；当前 [预检与冻结输入](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200/EXPERIMENT.md)。目的：同二进制、同 checkpoint 的 TPCC2 SID2 三臂性能比较，正式每臂1M warmup+1M measurement，并发3，单臂timeout24000s、wrapper25200s；正式0/3，尚未启动。
- 固定源码 HEAD fbaa681d7ab1f092ee4dc61e77bd24226872e9e8 加既有 dirty build dependencies；binary SHA256 `4b316d498e7ff14a455e133a84841cb6817af34a7341862b28dd64ed59a476c4`。新两级 CRFT 与当前 PDIP T0 使用同一 frozen binary；kernel/disk/SID2 checkpoint/SimPoint/config/runner 全部复制并记录 SHA256，启动前后核验。实际 key `benchbase-tpcc` 对应结果标签 `benchbase-tpcc2.no_security_features`。
- 配置：core1 Golden-Cove-like O3/2GHz/FTQ24，主BTB8192。三臂 FDIP 在 MultiPrefetcher 首位且参数相同；PDIP 统一 baseline T0 unified-trigger/512x8/tag10/25% training；CRFT 512x8 context/function tables、两个 target link、三个共享 cond footprint、五位64B mask、budget4。三臂 FEC-BTB/ideal/victim 全关，SQL off。
- Smoke：独立 [三臂100K目录](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200-smoke-v2/EXPERIMENT.md)，2026-10-08T18:55:09+08:00 至18:56:39+08:00 3/3 exit0完成，实际config、CPU/BPU/FDIP参数一致、PDIP T0与CRFT listener、lookup/training/translation/feedback/requestor/wrapper闭包全部通过，无残留进程，输入hash复核通过。先前16/16 C++ tests 和 SE CRFT off/on smoke 也已通过；smoke不作为性能结果。
- Smoke逐臂计数：FDIP accepted22905、demand miss4573；PDIP臂 FDIP accepted22782、PDIP accepted48、PDIP training167、demand miss4559；CRFT臂 FDIP accepted22881、CRFT accepted81/useful52、demand miss4526、lookup23724=hit7420+miss16304、training1041=call785+cond256、translation1026=success1026+failure0、unused7=penalty7+stale0、BTB updates0。原始计数见 [CSV](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200-smoke-v2/analysis/comparison.csv)、[闭包](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200-smoke-v2/analysis/validation.json)、[PNG](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200-smoke-v2/analysis/comparison.png)、[PDF](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200-smoke-v2/analysis/comparison.pdf)。pfUseful是窗口局部观测，不计算严格accuracy。
- 拒绝记录：首轮 `fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200-smoke` 传入当前FS配置不支持的 `--victim-btb-entries 0`，三臂都在argparse退出2，未进入模拟、没有stats，排除所有分析；runner去掉参数后在新目录 `-smoke-v2` 重跑通过。拒绝证据摘要保留在本条，旧参数失败artifact按仓库规则清理。
- 指标来源：实际 `board.processor.cores1.core` 的 committed instructions/cycles/IPC、commit.branchMispredicts、fetchStats0.icacheStallCycles、decode.status::Idle/Blocked；实际 core1 L1I demandMisses 与 child requestor accepted/pfUseful；新 CRFT 统计按 `prefetchers1` 读取。parser 为 `util/prefetch_reproduction/plots/03_diagnostics/analyze_tpcc2_three_arm.py`，先验实际类型/路径再解析最后 complete measurement block。
- 完成门槛：formal3/3 marker `end of SimPoint interval`、exit0、1M measurement 数量范围、config与baseline/closure核验、SQLite integrity（若有）、无本实验残留 runner/gem5、frozen hash复核。未达全部门槛前不发布 speedup 或聚合；仅一个 SID2，不报告 whole-TPCC2 weighted result 或多workload GeoMean，不注册为77-run baseline。
- Launch、监控、analysis/CSV/PNG/PDF 的完整 copyable 命令及限制均在 [EXPERIMENT.md](06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200/EXPERIMENT.md)；正式须用户执行外层 wrapper，agent 只执行测试。用户运行 `sh results/prefetch_reproduction/06_running/fdip-pdip-crft-two-target-tpcc2-1m1m-20261008-183200/launch.sh`，脚本以required wrapper启动三个formal臂，全部完成后自动验收并分析。
<!-- tpcc2-three-arm-two-target:end -->

<!-- crft-two-level:begin -->
## Smoke 已完成：CRFT 两级表、单 trigger 双 target

- 实验 ID：crft-two-level-smoke-v3-20261008-180003；类别 05_smoke_setup；[最终目录](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003)。两组顺序 SE integration test，FEC-BTB off/on，concurrency1，timeout180s，300 次嵌套调用；无 SimPoint、无正式实验。2/2 完成，2026-10-08T18:00:03+08:00 至18:01:35+08:00；18:02:54+08:00 无本实验残留进程。
- 配置：ContextTable 和 FunctionFootprintTable 各16x4；精确 call PC+callee entry tag，两个关系 link，共享三个 cond footprint，五位64B mask；confidence2，service40 cycles。验证实例 `system.cpu.icache.prefetcher`，解析唯一完整 stats block。
- 命令及所有计数语义/非零门槛见 [EXPERIMENT.md](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/EXPERIMENT.md)；完成 marker 是 `CRFT smoke exit: exiting with last active thread context (code 0)`，miss/lookup/training/translation/accepted/unused-feedback 闭包全部通过。16/16 C++ 单元测试通过；SHA256 `4b316d498e7ff14a455e133a84841cb6817af34a7341862b28dd64ed59a476c4`。
- 拒绝记录：crft-two-level-smoke-20261008-173446（SHA256 735ef80821b7caad34297728e668333395da990746560f2ea0578ed343f6110b）因重复继承参数导致基类 on_inst=false，4215 demand misses 对应0 CRFT observations；crft-two-level-smoke-v2-20261008-175258（SHA256 3e7138f13402e94fd2364cc8f1ddf193b0fe15c6c98c45229f3de8d78e167dc1）因 unused 反馈依赖未填充的 eviction hwPrefetched 字段而未通过非零门槛。两轮均不纳入任何聚合，由 v3 替代，完成拒绝记录后删除旧 artifacts。
- 每个 test 均有 lookup601=hit600+miss1，training2410=call1205+cond1205，translation1461=success1461+failure0，L1I demand/CRFT observed3618/3618，accepted308，useful4，unused4=penalty4+stale0。FEC-BTB updates off/on 为0/4；其他计数逐 test 见 [CSV](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/smoke.csv)、[闭包 JSON](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/closure.json)、[PNG](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/smoke.png)、[PDF](05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis/smoke.pdf)。只验证功能与统计，不发布性能/因果/GeoMean。
- 复核/CSV/图命令：`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_two_level_smoke.py --run-dir results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/btb-off --run-dir results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/btb-on --out results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/analysis`。launch 仅用于新目录，不覆盖现有数据；完整 copyable 两个 smoke 命令见实验记录。
<!-- crft-two-level:end -->

<!-- pdip-sql-modes:pdip-sql-modes-smoke-v2-20261007-230549:begin -->
## Smoke 已完成：PDIP SQL 表按用途裁剪（pdip-sql-modes-smoke-v2-20261007-230549）

- 配置：formal 保持 SQL-off，不传 `--pdip-debug-db`。短测可用 `--pdip-debug-db --pdip-debug-mode branch-events`，仅创建 `pdip_prefetch_branch_events`；`full` 保留现有完整诊断 schema。旧 DB 保留，现有 dictionary/FEC/lifecycle/line-window/call-cond 分析器使用的表仍可按需启用。
- 状态：benchbase-noop SID0，100K warmup + 500K measurement，三臂顺序 smoke，concurrency1、timeout3600；3/3 各有唯一 `end of SimPoint interval`，stats/config 非空，六个 SQL-on core DB 完整性检查通过，无本实验残留 runner/gem5。最后模拟器于 2026-10-07T23:09:37+08:00 完成，23:16:44+08:00 复核；formal 11-workload 未启动。
- 二进制：三臂共用冻结 SHA256 `95d39620f0bbf0a645d92cbf086ca30f61fd1a7c361b031ea3bacaab4f95f054`；`scons build/X86/gem5.fast -j 16`、Python 编译和 diff 检查通过。实际 PDIP 实例为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`，T0 unified-trigger、512x8/tag10/train25%/mask4、BTB8192，source-relative、timely、FEC-BTB、ideal FEC-BTB/BIM、victim-BTB 均关闭。
- 验证：base/mask 真实 fill 均非零；correct+mispredict=commits；offset/type/cause 分项与标量闭合；SQL count/grouped mispredict 与 stats 相等，`(tid,seq_num)` 唯一，residency ID 正值、offset 在 0..4、fill/fetch/mispredict/commit tick 顺序合法；PDIP mispred 不超过 core1 commit.branchMispredicts。branch-events 与 off 的报告计数完全一致。
- 限制：full 的计数与另两臂不同；本轮只确认完整 schema 兼容和逐臂闭环，不解释差异的因果，不发布性能差值或 GeoMean。SQL 事件检查 residency ID 和 tick 合法性，不替代独立 refill 事件关联验证；原计划完整 11-workload gate 尚未通过。
- 证据：[实验记录与 SQL 表用途清单](06_running/pdip-sql-modes-smoke-v2-20261007-230549/EXPERIMENT.md)、[逐模式 CSV](06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/sql-mode-summary.csv)、[PNG](06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/sql-mode-summary.png)、[PDF](06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/sql-mode-summary.pdf)、[SQL 闭环](06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/sql-mode-closure.json)、[分支明细 CSV](06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/branch/pdip-prefetch-branch-mispredict.csv)。

| Workload / SID | SQL mode | Base fill | Mask fill | Branch commits | Correct | Mispredict | 每 core DB 表数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| benchbase-noop / 0 | branch-events | 558 | 19 | 1675 | 1112 | 563 | 1 |
| benchbase-noop / 0 | full | 693 | 56 | 2656 | 1788 | 868 | 16 |
| benchbase-noop / 0 | off | 558 | 19 | 1675 | 1112 | 563 | 0 |

复核命令从 `/data1/GB/gem5` 执行；完成与 CSV/图生成命令不启动模拟器。已完成目录的 launcher 拒绝覆盖；重新 smoke 需新 ID、目录和 preflight。

```bash
sh results/prefetch_reproduction/06_running/pdip-sql-modes-smoke-v2-20261007-230549/launch-smoke.sh
rg -l 'end of SimPoint interval' results/prefetch_reproduction/06_running/pdip-sql-modes-smoke-v2-20261007-230549/*/benchbase-noop/pdip/simpoint-0/gem5.log
python3 util/prefetch_reproduction/plots/03_diagnostics/validate_pdip_sql_modes_smoke.py --root results/prefetch_reproduction/06_running/pdip-sql-modes-smoke-v2-20261007-230549 --out results/prefetch_reproduction/06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/sql-mode-closure.json
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_prefetch_branch_mispredict.py --root results/prefetch_reproduction/06_running/pdip-sql-modes-smoke-v2-20261007-230549 --out results/prefetch_reproduction/06_running/pdip-sql-modes-smoke-v2-20261007-230549/analysis/branch
```
<!-- pdip-sql-modes:pdip-sql-modes-smoke-v2-20261007-230549:end -->

## 已完成：CRFT base-key rollback TPCC2 1M+1M（crft-basekey-tpcc2-1m1m-20261007-1745）

- 状态：源码回退、重编译、100K smoke 和正式 1M warmup + 1M measurement 均通过，1/1 workload 完成；输出目录为 [`06_running/crft-basekey-tpcc2-1m1m-20261007-1745/`](06_running/crft-basekey-tpcc2-1m1m-20261007-1745/)。
- 目的：将 CRFT 从 `(callPc, regionBase, PHR)` 恢复为上一版 `(callPc, regionBase)` key，验证实际配置、lookup/train closure 和后续 1M warmup + 1M measurement 可复现性。
- 源码：HEAD `3e1e8d78c3` 上应用 `source-revert.patch`；该 patch 仅反向撤销 PHR key 提交，其他 dirty worktree 变更不纳入。binary SHA256 为 `19598209b51452e330c054ebaeaffc77da329a8f22399539835e1e54942fd1ad`。实际配置不含 `use_phr_context`。
- 配置/范围：TPCC2 SimPoint 2，core1 `MultiPrefetcher([CRFT, FDIP])`，CRFT 512×8、1 KiB region、4 slots、request budget 4、BTB 8192；正式范围为 1M warmup + 1M measurement，smoke 为 100K。
- 启动命令：`sh 06_running/crft-basekey-tpcc2-1m1m-20261007-1745/launch.sh smoke`；smoke 通过后运行 `sh 06_running/crft-basekey-tpcc2-1m1m-20261007-1745/launch.sh formal`。完成标准是正式日志包含 `end of SimPoint interval`，stats/config 非空、闭合检查通过、无残留进程。
- 分析命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir 06_running/crft-basekey-tpcc2-1m1m-20261007-1745/formal/benchbase-tpcc2.no_security_features/simpoint-2 --out 06_running/crft-basekey-tpcc2-1m1m-20261007-1745/analysis`。
- 正式结果：core1 IPC `0.387751`，cycles `2,578,985`，L1I demand misses `15,737`；CRFT lookup/hit/miss `173,808/69,887/103,921`，training `2,651/2,651`，accepted/useful `4,697/441`；FDIP accepted/useful `69,900/24,098`。所有 lookup、request、translation、single-miss、accepted-requestor 和 wrapper closure 通过；结果仅确认 base-key arm，不与不同 binary 的旧 PHR 结果直接计算 speedup。

## 已完成：CRFT PHR context key TPCC2 1M+1M（crft-phr-context-tpcc2-1m1m-20261007-1205）

- 状态：1/1 workload 完成，100K smoke 与正式 1M warmup + 1M measurement 均通过；输出目录为 [`06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/`](06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/)。正式 `gem5.log` 同时包含 warmup reset 和 `end of SimPoint interval`，exit status 0，无本实验残留进程。
- 配置：`benchbase-tpcc2.no_security_features`、SimPoint `sid=2`、`--crft --fdp --crft-phr-context`，主 BTB 8192，CRFT 512×8；实际 CRFT 实例为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0`，FDIP 为 `prefetchers1`。binary SHA256 为 `f98e33c71335b7037771506966392e703cfd92bf264166c695ad7b166b99996b`。
- 正式 measurement：core1 IPC `0.427698`，cycles `2,338,100`，L1I demand misses `12,726`（12.726 MPKI）。CRFT lookups/hits/misses `148,077/11,518/136,559`，trainEvents/trainAccepted `1,911/1,911`，PHR snapshots/trainings `148,077/1,911`，PHR lookup hit rate `7.78%`；CRFT data/target prefetches `11,840/1`，accepted/useful `1,294/115`，translation `11,841=11,841 success + 0 failure`。FDIP accepted/useful `91,832/18,962`。
- 所有 closure 通过：lookup、PHR snapshot、request、translation、single-miss observation、CRFT accepted、requestor accepted、wrapper dequeue/drop。原始统计、CSV 和图见 [`EXPERIMENT.md`](06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/EXPERIMENT.md)、[`CSV`](06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/analysis/crft-fdip.csv)、[`PNG`](06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/analysis/crft-fdip.png)、[`PDF`](06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/analysis/crft-fdip.pdf)。
- 解释边界：这是单 arm 的 PHR-key 诊断结果，不能报告相对无 PHR CRFT 的 speedup。精确 `(call PC, region base, PHR)` key 的表项碎片化风险需要同 binary、同 workload、仅去掉 `--crft-phr-context` 的对照运行才能量化。
- 可复制命令：`sh 06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/launch.sh smoke`；`sh 06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/launch.sh formal`；`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir 06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/formal/benchbase-tpcc2.no_security_features/simpoint-2 --out 06_running/crft-phr-context-tpcc2-1m1m-20261007-1205/analysis`。

## 已拒绝：CRFT/PDIP probe guard 轮中的 PDIP formal（crft-vs-pdip-tpcc2-1m1m-probe-fix-20261007-084151）

- 状态：已拒绝，不纳入任何性能汇总。该轮使用二进制 `fa6d7503ee91ee4e787673ef2c8e0f6f00cf2a89e447e3d8ac4df6325ba37b65`；CRFT formal 可以闭合，但 PDIP 的 `instCacheMisses=0`、`trainingEvents=0`、`issued=0`，而同一 L1I 有 demand miss，说明幂等 guard 在 `MultiPrefetcher` 直接调用子类 C++ 注册后，阻止了后续 Python `registerCache` 路径补注册 PDIP 的自定义 Hit/Miss listener。
- 替代实验为 [`03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/`](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/)，修复后重新 build、smoke 和 formal；旧目录不作为结果来源。

## 已完成：PDIP cache probe listener ordering 修复后的 CRFT/PDIP TPCC2 1M+1M（crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924）

- 修复提交为 `f5d78b6b9c`：PDIP `PriorityDirectedPrefetcher::regProbeListeners()` 使用父 cache 的 `probeManager` 注册 Hit/Miss；该 manager 在 `setParentInfo` 阶段已存在，不依赖 Python `registerCache` 的时序。build 成功，binary SHA256 为 `504f1158f3136c014111c642bb0918152edb7caf0cf39d9d41cff33e5a167c38`。
- 100K smoke 通过：PDIP `instCacheMisses=3256` 等于 L1I demand miss `3256`，`missesMatchedFTQ=3201`，`trainingEvents=105`，`issued=292`，且 `pdipQueueIssued=292=pdipAccepted(226)+pdipDropped(66)`；无残留进程。
- 正式 CRFT 与 PDIP 均 `1M warmup + 1M measurement` 完成，2/2，退出状态 0，均有 `end of warmup, starting to simulate SimPoint` 和 `end of SimPoint interval`，stats/config/time 非空，无残留 gem5。CRFT+FDIP：`IPC=0.518642`、cycles `1,928,116`、L1I demand miss `22,723`；FDIP+PDIP：`IPC=0.529218`、cycles `1,889,580`、L1I demand miss `19,239`。PDIP 相对 CRFT 为 `+2.039%` IPC、`-1.999%` cycles、`-15.332%` L1I demand misses。
- CRFT 计数：accepted `13,661`、useful `2,083`、training `5,409`；PDIP 计数：queue-issued `6,162`、accepted `5,026`、dropped `1,136`、fills `5,026`、training `456`、timely useful `2,771`。修复后的 PDIP miss/FTQ 闭合为 `instCacheMisses=19,239=L1I demand miss`，`core.ftq.inserts=1,262,788=PDIP.ftqInsertions=tableLookups`。
- 解释限制：CRFT 开启 FEC-BTB、canonical PDIP 关闭 FEC-BTB，因此这里只能作为 bug 修复后的诊断比较，不能作为公平的 CRFT/PDIP 硬件收益结论；`pfUseful`/admission 统计是窗口局部值，ROI 边界在途请求保留为 `unknown_or_overlap`。原始结果、CSV 和图见 [实验记录](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/EXPERIMENT.md)、[CSV](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/analysis/crft-vs-pdip.csv)、[PNG](03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/analysis/crft-vs-pdip.png)。

## 已拒绝：独立 CRFT 与 PDIP 的 TPCC2 1M+1M 初始运行（crft-vs-pdip-tpcc2-1m1m-20261006-2015）

- 状态：CRFT 与 PDIP 两组 100K 配置 smoke 均通过；CRFT 正式运行约 47 分钟仍未完成，原因是旧实现的 per-commit pending-miss 全表扫描和三个核心重复接收 CRFT probes。实验目录为 [`06_running/crft-vs-pdip-tpcc2-1m1m-20261006-2015/`](06_running/crft-vs-pdip-tpcc2-1m1m-20261006-2015/)，该轮不纳入性能结果；替代轮为 20261006-2120。
- 范围为现有 `benchbase-tpcc2.no_security_features` SimPoint `sid=2`；CRFT 是独立、直接挂到 L1I 的 `CallRegionPrefetcher`，PDIP 对照采用 FDIP+PDIP 的 `unified-trigger`（T0），两者不同时启用。测量统计通过 warmup 结束时的 `m5.stats.dump/reset` 单独计数。
- 预期报告目标 core1 的 IPC、committed instructions、cycles、L1I demand misses，以及各自预取器的发起/训练/translation/FEC stall 计数。smoke 配置已分别确认 CRFT 与 PDIP 实例正确，lookup 和 translation 计数闭合；短测 IPC 不作为结果。
- 完成标准：两个正式 `gem5.log` 都包含 `end of SimPoint interval`，stats/config 非空，检查无 fatal/panic/assert/timeout 和残留 gem5 进程。该单 workload 结果只作 TPCC2 比较，没有 GeoMean；CRFT 启用 FEC-BTB、PDIP baseline 不启用，硬件 metadata 配置差异会在解释中保留。

## 已完成：CRFT 与 PDIP TPCC2 1M+1M（crft-vs-pdip-tpcc2-1m1m-20261006-2120）

- 前一轮 2015 运行暴露了 CRFT 的实现开销：`commit()` 对每条提交指令线性扫描 `pendingMisses`，且 CRFT 被错误地实例化在 checkpoint 的三个 O3 核心上；该轮在约 47 分钟仍未完成，已拒绝且不纳入统计。修复为按 cacheline 建索引，并只在 measurement core1 挂 CRFT。
- 新轮两组均通过 1M warmup + 1M measurement：CRFT `IPC=0.538615`、cycles `1,856,616`、L1I demand misses `60,056`；PDIP `IPC=0.526913`、cycles `1,897,850`、L1I demand misses `18,857`。CRFT/PDIP IPC ratio `1.022209`（`+2.221%`）。
- CRFT 正式计数为 `156,427` lookups、`27,097` training、`152,276` data prefetch requests、`4` target requests、`4` BTB updates；translation `152,280` requests / `149,811` success / `2,469` failure。PDIP 为 `2,537,000` table lookups、`557` training、`7,070` issued、`118,688` FEC decode-stall cycles。
- 解释限制：CRFT 当前 generic `pfIssued/pfUseful` 尚未完整接通，且本轮 CRFT 开启 FEC-BTB、PDIP 未开启，因此这是单 TPCC2 诊断结果，不是最终公平硬件对比。原始统计、CSV、图和可复制命令见 [实验记录](06_running/crft-vs-pdip-tpcc2-1m1m-20261006-2120/EXPERIMENT.md)、[CSV](06_running/crft-vs-pdip-tpcc2-1m1m-20261006-2120/analysis/crft-vs-pdip.csv)、[PNG](06_running/crft-vs-pdip-tpcc2-1m1m-20261006-2120/analysis/crft-vs-pdip.png)。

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


## 进行中：Insight1 active trigger-key intervention v4 screening (`insight1-trigger-active-intervention-v4-20261004-125704`)

- 状态：screening 已完成，下一步只对筛选出的 workload 做 100M confirmation；目标为 3 个 active arm × 11 个 workload，A0 `baseline`、A1 `unified-trigger`、A2 `t1-context`。
- 目的：在相同 512 sets × 8 ways、25% training、8192-entry BTB、10M warmup + 100M measurement 配置下，测试统一 trigger key 和在线 T1 context 对 IPC、FEC stall、usefulness、replacement 和 live duplicate reference 的影响。
- replacement 原因：`insight1-trigger-active-intervention-v1-20261003-234055` 使用 24000 秒 timeout，最终仅 22/33 个 `gem5.log` 含 `end of SimPoint interval`；A0 剩余 3 个、A1 剩余 4 个、A2 剩余 4 个由 runner timeout 终止，部分结果不纳入聚合。
- 新输出目录：[`06_running/insight1-trigger-active-intervention-v4-20261004-125704/`](06_running/insight1-trigger-active-intervention-v4-20261004-125704/)。formal 不启用 `--pdip-debug-db`，并采用 1M warmup + 10M measurement 筛选区间；生命周期只使用已有 500K diagnostic DB。命令、统计闭合和分析命令见目录内 `EXPERIMENT.md`。
- 完成标准：33/33 screening marker、33 个非空 `stats.txt`、无 runner/gem5 残留；筛选结果只用于选择后续 100M confirmation workload。

v4 screening 结果（1M warmup + 10M measurement、无 SQLite）如下；完整 33 行在 [per-workload CSV](06_running/insight1-trigger-active-intervention-v4-20261004-125704/analysis/active-intervention-per-workload.csv)，图在 [IPC PNG](06_running/insight1-trigger-active-intervention-v4-20261004-125704/analysis/active-intervention-ipc.png)、[IPC PDF](06_running/insight1-trigger-active-intervention-v4-20261004-125704/analysis/active-intervention-ipc.pdf)。

| workload | A1 IPC vs A0 | A2 IPC vs A0 | A1 FEC stall x A0 | A2 FEC stall x A0 |
|---|---:|---:|---:|---:|
| verilator | -0.052% | +0.011% | 0.997 | 0.995 |
| kafka.final | -0.161% | -0.124% | 0.990 | 0.995 |
| benchbase-tpcc2.no_security_features | -36.920% | -0.105% | 2.289 | 1.023 |
| tomcat.dacapo-new | -0.115% | -0.178% | 1.124 | 1.056 |
| benchbase-ycsb | +0.796% | +2.642% | 1.007 | 0.986 |
| benchbase-twitter | -0.839% | +0.849% | 1.000 | 0.983 |
| benchbase-voter | +0.118% | +1.289% | 0.998 | 0.986 |
| benchbase-smallbank | -0.592% | +0.365% | 1.017 | 1.001 |
| benchbase-tatp | +0.638% | -0.149% | 1.010 | 1.025 |
| benchbase-sibench | +2.534% | +3.556% | 0.938 | 0.948 |
| benchbase-noop | -1.019% | -0.775% | 1.004 | 1.005 |
| **GeoMean IPC ratio** | **-3.992%** | **+0.663%** | — | — |

解释边界：A2 的方向比 A1 稳定，但 screening interval 不能替代 100M confirmation；TPCC 的 A1 异常回退和 YCSB/Sibench 的 A2 增益是下一轮最小确认集。

## Reject/incomplete：Insight1 active trigger-key intervention v3 (`insight1-trigger-active-intervention-v3-20261004-102939`)

- v3 关闭 SQLite 后仍使用 10M warmup + 100M measurement，完成 `15/33` 后手动停止；剩余 Java workload 仍在长时间 measurement/warmup，未形成完整比较。
- v3 不纳入 aggregate；3/3 no-DB 500K smoke 复用为 v4 的 smoke 证据。

## Reject/incomplete：Insight1 active trigger-key intervention v2 (`insight1-trigger-active-intervention-v2-20261004-064723`)

- v2 启用 `--pdip-debug-db` 进行 100M formal，完成 `12/33` 后手动停止。每条 active lifecycle event 都执行 SQLite insert，并扫描整张 table 计算 live reference，三个 arm 输出约 170 GB，运行速度显著低于普通 PDIP。
- v2 不纳入 aggregate；500K smoke DB 保留为 lifecycle schema/action 诊断。replacement 为 v3 的无 SQLite formal。

## Reject/incomplete：Insight1 active trigger-key intervention v1 (`insight1-trigger-active-intervention-v1-20261003-234055`)

- 该目录保留作失败证据，不纳入任何 aggregate。三个 arm 分别完成 A0 `8/11`、A1 `7/11`、A2 `7/11`，总计 `22/33`；runner 日志明确记录 tomcat、voter、smallbank、sibench 等 workload 的 `TIMEOUT; terminating process group`。
- 失败原因是 per-workload timeout `24000` 秒，不是统计闭合或 gem5 fatal；replacement 为上面的 v2，使用相同 binary/configuration 和 `48000` 秒 timeout。

## 已完成：FEC 粗粒度根因归因 fec-coarse-cause-v1-20261001-215503

- 实验目录：[`06_running/fec-coarse-cause-v1-20261001-215503/`](06_running/fec-coarse-cause-v1-20261001-215503/)。本条是唯一实验报告；保留计划指定路径。
- 原始 v1 目的：将每个确认 FEC 归入唯一一级类别 `control_flow`、`l1i_residency`、`prefetch`、`itlb_residency`、`unknown_or_overlap`。阻塞条件、服务过程、控制区域是辅助维度，不另计一级事件。
- 正式 matched arms：`passive/` 为 FDIP + monitor-only PDIP；`active/` 为 FDIP + baseline PDIP。两组使用相同 quick SimPoint 和 instrumentation；统计/workload 层面对比，不能逐 event 配对。
- Binary：`build/X86/gem5.fast`；BTB `8192` entries；PDIP baseline 为 `512 sets × 8 ways`、`25%` training。正式 warmup `10,000,000`、measurement `100,000,000` instructions。每 workload timeout **24000 秒**；每组 `--jobs 16`，两组并行执行（用户明确指定各组并行度 16；当前各 11 个 workload，合计最多 22 个 workload 同时运行）。[`run-status.json`](06_running/fec-coarse-cause-v1-20261001-215503/run-status.json) 记录二进制和输入 SHA256、实际命令、PID、时间和门禁状态，每 60 秒刷新完成数；[`parallel-pipeline.log`](06_running/fec-coarse-cause-v1-20261001-215503/parallel-pipeline.log) 保存并行进度与验证证据；每个 workload 的 `command.sh` 保存 checkpoint/kernel/disk/SimPoint 路径。
- 输入：[`quick-points.csv`](01_baseline/eval-pdip-baseline/quick-points.csv)，11 个 workload/SID：`verilator/0`、`kafka.final/2`、`benchbase-tpcc2.no_security_features/2`、`tomcat.dacapo-new/1`、`benchbase-ycsb/3`、`benchbase-twitter/3`、`benchbase-voter/3`、`benchbase-smallbank/1`、`benchbase-tatp/0`、`benchbase-sibench/0`、`benchbase-noop/0`。
- 统计实例由 `config.json` 核实为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`，对应 `board.processor.cores1.core`。核心门禁是 `COUNT(passive_fec_events)=finalizedFECs`、`SUM(stall_cycles)=fecDecodeStallCycles=decodeStallCyclesByCause::total`。原始 event/cycle 加总；只有比例增加 GeoMean，不对原始计数取几何平均。

<!-- fec-coarse-cause-v1-20261001-215503:upstream-v2-start -->
当前归因修订 v2（2026-10-02，用户确认）：**L1-I 淘汰是目标行不在 cache 的直接条件；根因分类追踪有证据的上游需求路径与预取/translation 链。**低使用频率作为待验证机制，不能从淘汰状态直接推断。

当前采用以下规则，原始 SQLite 和 v1 `coarse_cause` 保留，派生字段为 `upstream_cause`：

1. 缺少 miss→stall→refill 公共链：`unknown_or_overlap`。
2. 有完整实际 redirect→精确目标→miss/stall/refill 链：优先 `control_flow`；L1-I 淘汰、prefetch、ITLB 仍保留为直接条件或次级证据。
3. 无上述控制流链时，实际 late/使用前淘汰链为 prefetch 候选，ITLB entry replacement+translation decode 饥饿链为 ITLB 候选；两者同时成立仍为 `unknown_or_overlap`，仅一个成立则分别归 `prefetch` 或 `itlb_residency`。
4. 只有 L1-I fill→eviction/invalidate→miss 历史、没有上游链：`unknown_or_overlap`，理由为 `upstream_mechanism_unobserved`；不再把它称为独立根因。

因此当前一级域为 `control_flow`、`prefetch`、`itlb_residency`、`unknown_or_overlap`；`l1i_state` 是直接条件。v2 的 control-flow 优先级是用户确认的层次归因规则，保留实际时间链，不等于通过反事实实验排除了其他机制。后面的 v1 独占分类作为历史对照。

| arm | v2 upstream cause | FEC events | stall cycles | event share | stall-cycle share |
|---|---|---:|---:|---:|---:|
| passive | control_flow | 1,945,560 | 38,140,521 | 25.290% | 39.506% |
| passive | prefetch | 0 | 0 | 0.000% | 0.000% |
| passive | itlb_residency | 466,732 | 2,383,495 | 6.067% | 2.469% |
| passive | unknown_or_overlap | 5,280,662 | 56,020,181 | 68.643% | 58.025% |
| active | control_flow | 1,937,093 | 38,129,813 | 25.130% | 39.573% |
| active | prefetch | 3,250,493 | 25,788,100 | 42.169% | 26.764% |
| active | itlb_residency | 407,675 | 2,067,850 | 5.289% | 2.146% |
| active | unknown_or_overlap | 2,113,043 | 30,368,329 | 27.413% | 31.517% |

control_flow 的 cycle share 由 v1 独占口径的 `0.105% / 0.090%` 变为 **39.506% / 39.573%**。重新归因来自原 overlap 样本，并非新增 FEC 或性能变化：passive 原 unknown 中 `1,943,482 events / 38,039,088 cycles`、active 原 unknown 中 `1,935,458 / 38,042,797` 转入 control_flow。原独占 L1-I 类分别 `4,512,868 / 48,450,749`、`1,291,982 / 22,430,100` 转为上游机制未观测，而不删除这些事件。

active 的 prefetch cycle share 变为 26.764%，其中原 `l1i_residency+prefetch` 的 `3,172,481 events / 24,240,709 cycles` 归 prefetch，L1-I removal 留在直接条件。此类代表当前 FEC 上的实际预取链，最新来源记录主要为 FDIP；不是 PDIP 单独贡献或总体预取 coverage。passive 的 prefetch 零值仍由 monitor-only 口径决定，不能解释为 FDIP 无实际覆盖。

按 workload 的 v2 cycle share（全部 11 个保留；GeoMean 对比例计算，原始 event/cycle 只加总）：

| workload | passive control_flow | active control_flow | active prefetch | passive unknown | active unknown |
|---|---:|---:|---:|---:|---:|
| verilator | 32.455% | 31.931% | 43.478% | 67.072% | 24.031% |
| kafka.final | 31.612% | 30.558% | 31.222% | 68.045% | 37.911% |
| benchbase-tpcc2.no_security_features | 45.504% | 46.541% | 22.269% | 50.577% | 28.023% |
| tomcat.dacapo-new | 30.600% | 31.545% | 28.002% | 69.285% | 40.358% |
| benchbase-ycsb | 35.395% | 34.806% | 28.118% | 64.071% | 36.541% |
| benchbase-twitter | 36.466% | 35.214% | 29.961% | 61.987% | 33.305% |
| benchbase-voter | 27.444% | 27.190% | 26.242% | 69.889% | 44.506% |
| benchbase-smallbank | 42.559% | 43.237% | 26.549% | 55.629% | 28.577% |
| benchbase-tatp | 38.912% | 39.377% | 25.784% | 57.609% | 31.825% |
| benchbase-sibench | 36.625% | 37.062% | 25.746% | 60.202% | 34.472% |
| benchbase-noop | 47.540% | 47.291% | 24.584% | 49.521% | 25.544% |
| GeoMean | 36.339% | 36.260% | 27.942% | 60.858% | 32.633% |

进一步检查用户提出的先后关系：以下分母为该 arm 的 **v2 control_flow events/cycles**，不含其他 root。`before_or_at` 包含同一 tick，不能据此进一步判断同 tick 内顺序。

| arm | 目标 physical line 的时间关系 | FEC events | stall cycles | control_flow event share | control_flow cycle share |
|---|---|---:|---:|---:|---:|
| passive | evicted_before_or_at_redirect | 1,943,177 | 38,036,032 | 99.87752% | 99.72604% |
| passive | evicted_after_redirect_before_miss | 53 | 859 | 0.00272% | 0.00225% |
| passive | other_l1i_state | 2,330 | 103,630 | 0.11976% | 0.27171% |
| active | evicted_before_or_at_redirect | 1,934,696 | 38,021,033 | 99.87626% | 99.71471% |
| active | evicted_after_redirect_before_miss | 34 | 774 | 0.00176% | 0.00203% |
| active | other_l1i_state | 2,363 | 108,006 | 0.12199% | 0.28326% |

这直接支持“在这批有完整控制流链的 FEC 中，需求转回目标时，该行通常已经被替换”的观测描述。两组约 99.88% 的 control_flow events、99.73% / 99.71% 的 control_flow cycles 对应目标在 redirect 前或同 tick 已淘汰。旧的独占规则把这类样本当作 control-flow 与 residency 的两个并列候选，几乎都推入 overlap；v2 将两者作为上下游关系，保留目标不驻留的事实。

“低使用频率导致被替换”仍待验证。当前 L1-I 为 32 KiB、8-way、LRU；replacement 比较候选的 `lastTouchTick`，实际命运取决于访问次序、同组压力及插入。FEC DB 不含每条行的完整 demand hit/use 历史、last demand use 或同组 reuse distance，无法证明低频，也无法区分 capacity、conflict 或 prefetch pollution。

可测的是最后一次 eviction→当前 demand miss 的不驻留间隔，按每个 run 的实际 CPU clock（500 ticks/cycle）换算。下表分母为 **l1i_state=evicted 且有有效 fill/removal 链的 FEC events**；不是所有指令访问，也不是访问频率分布。

| eviction→当前 miss 间隔（cycles） | passive event share | active event share |
|---|---:|---:|
| 0-1K | 2.109% | 2.306% |
| 1K-10K | 11.171% | 11.057% |
| 10K-100K | 40.003% | 40.439% |
| 100K-1M | 37.658% | 37.152% |
| >1M | 9.059% | 9.047% |

约 **86.72% / 86.64%** 的这类 FEC 在淘汰后超过 10K cycles 才发生当前 miss，与较长不驻留间隔后再次需求的场景一致；它不等于低使用频率已得到证明。区间端点分别为 `<=1K`、`(1K,10K]`、`(10K,100K]`、`(100K,1M]`、`>1M`。

v2 unknown 的 cycle share 为 `58.025% / 31.517%`。其中公共链缺失为 `7.798% / 7.872%`，上游机制未观测为 `50.227% / 23.308%`；active 另有 `0.337%` 为无控制流链时 prefetch 与 ITLB 同时成立。unknown 保留在总数和分母中。没有 redirect 证据不等于没有正常控制流切换：当前记录仍只捕捉两类误预测 redirect 后首个 FTQ 的精确目标行，不能把所有普通分支、call/return 跳转重新标为 control_flow。

本轮只读重分析已完成的 22 个 DB；两组 event/cycle 总量分别仍为 `7,692,954 / 96,544,197`、`7,708,304 / 96,354,092`。22/22 v2 与原 stats/原五类计数闭合；控制流新类与完整链覆盖严格相等；7 项规则案例、全部 11 workload、原始加总、share GeoMean、各条件组闭合及 PNG/PDF 均已核对。原始 DB 和 v1 产物保留，无新增仿真。

v2 产物：

- [根因加总](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-summary.csv)
- [全部 workload 根因](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-workload.csv)
- [v1→v2 迁移](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-original-cause.csv)
- [直接 L1-I 条件](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-proximate-condition.csv)
- [阻塞条件](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-blocking-condition.csv)
- [服务路径](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-service-path.csv)
- [控制区域](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-control-region.csv)
- [控制流模式](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-control-flow-mode.csv)
- [预取状态](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-prefetch-state.csv)
- [归因依据和 unknown 原因](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-attribution-basis.csv)
- [不驻留间隔分桶](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-by-eviction-to-miss-interval.csv)
- [间隔统计](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-eviction-return-interval.csv)
- [eviction/redirect 时间顺序](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-control-flow-eviction-timeline.csv)
- [v2 闭合校验](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-verification.csv)
- [规则和来源](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/analysis-metadata.json)
- [时序验证日志](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/control-eviction-timeline.log)
- [v2 PNG](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-stall-cycles.png)、[PDF](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/fec-upstream-cause-stall-cycles.pdf)。各条件 CSV 的 cause share 以条件组为分母，另存 group share；汇总/workload 的分母为全部 FEC。
- [重新归因脚本](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_upstream_cause.py)、[重新归因日志](06_running/fec-coarse-cause-v1-20261001-215503/upstream-re-attribution.log)。

复现命令（从 `/data1/GB/gem5` 执行；分析命令同时生成 CSV/PNG/PDF 和时序校验，复用既有数据）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_upstream_cause.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/upstream-re-attribution.log

# 已完成 v2 主分析时，仅追加 eviction/redirect 顺序；不重算主表。
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_upstream_cause.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 --timeline-only \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/control-eviction-timeline.log
```
<!-- fec-coarse-cause-v1-20261001-215503:upstream-v2-end -->

<!-- fec-coarse-cause-v1-20261001-215503:global-local-start -->
**当前主汇总口径：按 stall 周期加总的 Aggregate（2026-10-02，用户最终指定）**

汇总占比采用 `Σ各 workload 该类 stall cycles / Σ各 workload 全部 FEC stall cycles`。当前主图保留全部 11 个 workload 与 Aggregate，四个互斥分类合计为 100%。

| arm | 全局或局部标签相关 stall cycles | 全部 FEC stall cycles | Aggregate 合并覆盖率 |
|---|---:|---:|---:|
| passive | 68,499,565 | 96,544,197 | **70.952%** |
| active | 68,608,862 | 96,354,092 | **71.205%** |

当前主产物：[Aggregate PNG](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-breakdown-aggregate.png)、[PDF](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-breakdown-aggregate.pdf)、[全部 workload + Aggregate CSV](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-breakdown-aggregate.csv)、[数值验证](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/aggregate-breakdown-verification.log)。24 行覆盖两组各 11 workload 与 Aggregate；独立核对原始计数加总、所有 Aggregate 比例的分子/分母和四类 100% 闭合；已生成并查看 PNG/PDF。

复现当前主图（从 `/data1/GB/gem5` 执行；复用已验证的 scope CSV）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_control.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  --call-window 100 --aggregate-only \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/global-local-aggregate-plot.log
```

下方保留此前交叉定义、逐 workload 明细和 GeoMean 作为统计对照。曾生成的等权 Mean 图留作历史辅助产物；当前约 71% 的结论和主图采用 Aggregate。相关覆盖率的因果限制仍适用。

**全局窗口 × 局部控制流交叉分析（2026-10-02，call 后 100 条口径已由用户确认）**

将此前 call/return 上下文与当前 v2 控制流链在同一批 DB 的同一 FEC 上交叉，仍只做两个 arm 的统计层面对比。定义如下：

- 全局切换窗口 G：`control_region=call_to_return` 且 `0<=call_to_stall_instructions<=100`。距离为当前动态 call frame 的 call 提交到该 FEC 首次 decode stall 的 inclusive 提交指令距离；不是 call 之前的指令，也不是 exclusive 函数体指令数。按照首次 stall 的位置给整个事件及其全部 stall cycles 贴标签。
- 局部控制流链 L：沿用 v2 的完整两模式 redirect→精确目标→translation→miss→stall/refill 时间链，即 `temporal AND cf`。这仍是误预测 redirect 后首目标行的观测范围；redirect 类型也可能包含 call/return 误预测，不能将全部 L 严格解释成函数内普通分支。
- G 与 L 可以同时成立；用 `global_and_local`、`global_only`、`local_only`、`neither_recorded` 四组互斥覆盖全部 FEC。四组是控制上下文/机制交叉维度，保留 v2 `upstream_cause`。`global_only` 只表示处于窗口且没有已确认局部链；`neither_recorded` 不表示程序没有控制流变化。

加总结果；event/cycle share 和最后一列均以各 arm **全部 FEC** 为分母，最后一列是该 scope 内 unknown cycles 对全部 FEC cycles 的贡献：

| arm | 互斥控制组 | FEC events | stall cycles | event share | stall-cycle share | unknown cycle share of all FEC |
|---|---|---:|---:|---:|---:|---:|
| passive | 全局窗口 + 局部链 | 793,994 | 15,735,658 | 10.321% | 16.299% | 0.000% |
| passive | 仅全局窗口 | 3,162,399 | 30,359,044 | 41.108% | 31.446% | 29.343% |
| passive | 仅局部链 | 1,151,566 | 22,404,863 | 14.969% | 23.207% | 0.000% |
| passive | 两类标签均未记录 | 2,584,995 | 28,044,632 | 33.602% | 29.048% | 28.682% |
| active | 全局窗口 + 局部链 | 794,615 | 15,831,594 | 10.309% | 16.431% | 0.000% |
| active | 仅全局窗口 | 3,175,600 | 30,479,049 | 41.197% | 31.632% | 15.805% |
| active | 仅局部链 | 1,142,478 | 22,298,219 | 14.821% | 23.142% | 0.000% |
| active | 两类标签均未记录 | 2,595,611 | 27,745,230 | 33.673% | 28.795% | 15.712% |

全局窗口覆盖 passive/active 的 **47.745% / 48.063%** FEC stall cycles；局部链覆盖 **39.506% / 39.573%**，两者重叠 **16.299% / 16.431%**。并集应按 G+L−交集计算，为 **70.952% / 71.205%**，对应 `5,107,959 / 5,112,693 events`、`68,499,565 / 68,608,862 cycles`。这回答了扩展控制流标签后的关联覆盖规模，不是已证明由控制流单独造成的比例。

此前 passive 的 call 后 0–100 条记录为 `46,094,702 cycles`，以 `call_to_return` 的 `94,222,974 cycles` 为分母得到 **48.921%**；本轮全局窗口得到相同原始周期数，以全部 FEC 的 `96,544,197 cycles` 为分母得到 **47.745%**。此前 97.596% 的完整 call-to-return 区域覆盖不能全部视为 call 入口切换窗口。

原 v2 unknown 可以进一步描述为：

| arm | unknown total events | unknown total cycles | 位于全局窗口的 unknown events | 位于全局窗口的 unknown cycles | 窗口内 / unknown events | 窗口内 / unknown cycles |
|---|---:|---:|---:|---:|---:|---:|
| passive | 5,280,662 | 56,020,181 | 2,761,914 | 28,329,156 | 52.302% | 50.570% |
| active | 2,113,043 | 30,368,329 | 1,068,464 | 15,228,783 | 50.565% | 50.147% |

因此 passive/active 原 unknown 的 **50.570% / 50.147% stall cycles** 与 call 入口附近上下文相关；分别贡献全部 FEC cycles 的 **29.343% / 15.805%**。剩余 unknown 分别贡献 **28.682% / 15.712%**。有 call 上下文不等于已经补齐 call→目标→miss 因果链，所以 v2 unknown 总占比仍为 **58.025% / 31.517%**，只增加上下文细分，不将近 call 事件自动改写成已证实根因。

active 的“仅全局窗口”内有 `13,480,367 cycles` 保留 prefetch 上游类、`1,769,899` 保留 ITLB 上游类、`15,228,783` 保留 unknown；passive 对应 `2,029,888` 为 ITLB、`28,329,156` 为 unknown。全局入口上下文可与预取或翻译证据共存，不能把整组全部转入单一 control_flow。

逐 workload 的四组 stall-cycle share（全部 FEC 为分母；原始 event/cycle 和 event share 见 workload CSV）：

按用户要求补充逐 workload breakdown 图及合并覆盖率（2026-10-02）：G 为全局 call 窗口，L 为完整局部 redirect 链；合并覆盖率为 G∪L，等于前三组之和。

passive：

| workload | G∩L | 仅 G | 仅 L | 两类均未记录 | G∪L 合并覆盖率 |
|---|---:|---:|---:|---:|---:|
| verilator | 4.687% | 3.935% | 27.767% | 63.610% | 36.390% |
| kafka.final | 10.966% | 33.844% | 20.647% | 34.544% | 65.456% |
| benchbase-tpcc2.no_security_features | 23.787% | 27.373% | 21.717% | 27.124% | 72.876% |
| tomcat.dacapo-new | 10.107% | 32.098% | 20.493% | 37.302% | 62.698% |
| benchbase-ycsb | 11.173% | 33.773% | 24.223% | 30.831% | 69.169% |
| benchbase-twitter | 10.335% | 35.338% | 26.132% | 28.195% | 71.805% |
| benchbase-voter | 11.792% | 46.009% | 15.652% | 26.546% | 73.454% |
| benchbase-smallbank | 17.665% | 29.681% | 24.894% | 27.760% | 72.240% |
| benchbase-tatp | 14.523% | 32.958% | 24.389% | 28.131% | 71.869% |
| benchbase-sibench | 12.962% | 32.165% | 23.663% | 31.210% | 68.790% |
| benchbase-noop | 26.468% | 29.535% | 21.072% | 22.925% | 77.075% |
| Aggregate | 16.299% | 31.446% | 23.207% | 29.048% | 70.952% |
| GeoMean | 12.776% | 27.176% | 22.546% | 31.342% | 66.327% |

active：

| workload | G∩L | 仅 G | 仅 L | 两类均未记录 | G∪L 合并覆盖率 |
|---|---:|---:|---:|---:|---:|
| verilator | 4.503% | 4.109% | 27.428% | 63.961% | 36.039% |
| kafka.final | 9.656% | 30.227% | 20.903% | 39.215% | 60.785% |
| benchbase-tpcc2.no_security_features | 25.006% | 27.703% | 21.536% | 25.756% | 74.244% |
| tomcat.dacapo-new | 8.393% | 34.908% | 23.152% | 33.547% | 66.453% |
| benchbase-ycsb | 11.581% | 34.898% | 23.225% | 30.296% | 69.704% |
| benchbase-twitter | 10.941% | 35.488% | 24.274% | 29.298% | 70.702% |
| benchbase-voter | 11.520% | 45.658% | 15.670% | 27.152% | 72.848% |
| benchbase-smallbank | 18.045% | 29.101% | 25.193% | 27.661% | 72.339% |
| benchbase-tatp | 14.792% | 33.283% | 24.585% | 27.340% | 72.660% |
| benchbase-sibench | 13.159% | 32.804% | 23.904% | 30.133% | 69.867% |
| benchbase-noop | 26.445% | 30.062% | 20.847% | 22.647% | 77.353% |
| Aggregate | 16.431% | 31.632% | 23.142% | 28.795% | 71.205% |
| GeoMean | 12.569% | 27.382% | 22.584% | 31.167% | 66.378% |

合并覆盖率的 Aggregate 为 **70.952% / 71.205%**，按各 workload 原始 cycles 加总后计算；GeoMean 为 **66.327% / 66.378%**，先逐 workload 计算 G∪L 比例，再对 11 个比例取几何平均。GeoMean 各列独立计算，不能将前三列的 GeoMean 相加得到合并覆盖率，也不能要求四个 GeoMean 分量合计为 100%。图将全部 workload 的互斥堆叠与 GeoMean 的独立柱分开展示。

逐 workload 的 unknown 内全局窗口占比（各 workload **unknown** 为分母）：

| workload | passive event share within unknown | active event share within unknown | passive cycle share within unknown | active cycle share within unknown |
|---|---:|---:|---:|---:|
| verilator | 4.894% | 10.028% | 5.623% | 11.167% |
| kafka.final | 49.535% | 46.356% | 49.339% | 46.852% |
| benchbase-tpcc2.no_security_features | 47.143% | 52.239% | 48.210% | 50.742% |
| tomcat.dacapo-new | 40.549% | 53.124% | 46.178% | 57.681% |
| benchbase-ycsb | 52.019% | 51.119% | 51.879% | 54.249% |
| benchbase-twitter | 56.079% | 51.992% | 54.515% | 49.841% |
| benchbase-voter | 57.467% | 63.399% | 62.066% | 66.956% |
| benchbase-smallbank | 55.397% | 48.614% | 50.496% | 46.884% |
| benchbase-tatp | 55.322% | 53.832% | 52.076% | 52.743% |
| benchbase-sibench | 52.910% | 48.859% | 49.363% | 47.663% |
| benchbase-noop | 55.192% | 47.338% | 54.476% | 48.295% |
| Aggregate | 52.302% | 50.565% | 50.570% | 50.147% |
| GeoMean | 41.881% | 44.381% | 42.254% | 45.120% |

GeoMean 对每个 share 分别计算，四个 GeoMean 分量无需闭合到 100%；原始计数只用 Aggregate 加总。条件组为空时，组内比例及其 GeoMean 留空，不把未定义比例当成零。

workload 差异显著：passive verilator 的仅全局窗口占比为 3.935%，unknown 内窗口周期占比为 5.623%；voter 对应 46.009% 和 62.066%。不能用加总约一半 unknown 处于 call 窗口的结果代替每个程序。

当前窗口只覆盖 call 入口，不构造 return 后 100 条窗口。`return_to_next_call` 区域的 passive/active FEC cycles 为 `1,108,740 / 955,971`，其中有局部链的为 `445,030 / 430,552`；嵌套 return 会恢复父 frame，往往仍处于 call_to_return。active 的完整 call frame 记录受 monitor-only 写入限制，无法对两组都建立可靠 return 后指令距离。区域交叉表保留全部 return 和 unknown 区域。

因果限制：这批样本支持“多数 FEC stall 周期与 call 入口附近或已记录 redirect 链相关”的描述；不能证明 call 指令本身导致 miss、低使用频率导致淘汰，或 call 窗口内的风险高于窗口外。后者还需要所有窗口内/外的指令执行与 cache 访问暴露量作为分母；当前比例条件在 FEC 上。call 标签在提交时建立，也不能覆盖全部提交前的推测取指路径。

验证：复用原始完成门禁及 DB integrity 记录；本轮 22/22 四组 events/cycles 闭合、各 v2 upstream cause 与既有 v2 表严格相同、局部两组加总与 v2 control_flow 严格相同、全局窗口 frame/tick/提交距离一致性异常为零。另以独立只读 SQL 逐 run 核对全局窗口计数，核对 root/区域分组闭合、全部 11 workload、share-only GeoMean（含空条件组）、原始计数加总和 PNG/PDF；已查看图。复用表达式前后的两组 v2 SQL SHA256 完全相同；四个 scope 布尔组合通过。未启动新仿真，原始 DB 和 v1/v2 结果保留。

交叉分析产物：

- [四组加总](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-summary.csv)
- [全部 workload 四组](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-by-workload.csv)
- [scope × v2 upstream cause](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-by-upstream-cause.csv)
- [call/return 区域 × scope × upstream cause](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-by-control-region.csv)
- [unknown 内全局窗口](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-unknown.csv)
- [22-run 闭合校验](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-verification.csv)
- [口径和来源](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/analysis-metadata.json)
- [独立验证日志](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/independent-verification.log)
- [PNG 图](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-control.png)
- [PDF 图](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-control.pdf)
- [含合并覆盖率的逐 workload breakdown CSV](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-breakdown-by-workload.csv)
- [逐 workload + 独立 GeoMean breakdown PNG](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-breakdown.png)
- [breakdown PDF](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/fec-global-local-breakdown.pdf)
- [breakdown 数值验证](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/breakdown-verification.log)
- [分析脚本](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_control.py)、[执行日志](06_running/fec-coarse-cause-v1-20261001-215503/global-local-analysis.log)。

复现命令（从 `/data1/GB/gem5` 执行；本轮无新启动/编译阶段，分析命令内检查既有完成门禁及交叉闭合，并同时生成全部 CSV/PNG/PDF）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_control.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  --call-window 100 \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/global-local-analysis.log
```
只从已验证的 scope CSV 重新生成 breakdown 图和合并覆盖率 CSV（无需重新扫描原始 DB）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_global_local_control.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  --call-window 100 --plot-only \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/global-local-breakdown-plot.log
```

历史辅助验证：含 Mean 的 breakdown CSV 共 28 行，两组全部 11 workload、Aggregate、Mean、GeoMean；各 scope 原始数值和 share 与既有 CSV 相同，四组闭合，Mean 为等权算术平均，每列 GeoMean 为几何平均；Mean/GeoMean 的原始计数留空。当前主图与主 CSV 采用上方指定的 Aggregate 口径。

<!-- fec-coarse-cause-v1-20261001-215503:remaining-scope-start -->
**剩余部分单独 breakdown（2026-10-02）：全局窗口和局部链之外还有什么 FEC stall**

本轮 population 严格采用原图灰色 `neither_recorded`：不在 call 提交后 0–100 条窗口，且没有通过现有两模式门禁的完整 redirect→目标→miss/stall/refill 链。passive 为 `2,584,995 events / 28,044,632 cycles`，占全部 FEC cycles **29.048%**；active 为 `2,595,611 / 27,745,230`，占 **28.795%**。保持 v2 归因和原始 DB 不变，只拆分这一残余 population。

下表中“剩余内占比”的分母为各 arm 灰色部分，“占全部”的分母为各 arm 全部 FEC cycles；每组主分类互斥、合计闭合到灰色总量。L1-I removal 只保留为直接条件，不提升为上游根因。

| 证据/缺口类别 | passive cycles | passive 剩余内占比 | passive 占全部 | active cycles | active 剩余内占比 | active 占全部 |
|---|---:|---:|---:|---:|---:|---:|
| 实际预取过晚链 | 0 | 0.000% | 0.000% | 11,618,233 | 41.875% | 12.058% |
| 实际预取使用前被淘汰链 | 0 | 0.000% | 0.000% | 689,500 | 2.485% | 0.716% |
| ITLB 替换链 | 353,607 | 1.261% | 0.366% | 297,951 | 1.074% | 0.309% |
| 目标已淘汰，但上游链未观测 | 23,957,981 | 85.428% | 24.816% | 11,195,985 | 40.353% | 11.620% |
| 其他驻留状态，上游链未观测 | 18,777 | 0.067% | 0.019% | 11,910 | 0.043% | 0.012% |
| miss/stall/refill 公共链缺失 | 3,714,267 | 13.244% | 3.847% | 3,875,398 | 13.968% | 4.022% |
| prefetch 与 ITLB 链重叠 | 0 | 0.000% | 0.000% | 56,253 | 0.203% | 0.058% |

active 灰色部分中，实际 prefetch 链合计 `12,307,733 cycles`，占剩余 **44.360%**、占全部 FEC **12.773%**；ITLB 替换链 `297,951 cycles`，对应 **1.074% / 0.309%**。两类合计可按 v2 识别 **45.434%** 的剩余周期，即全部 FEC 的 **13.083%**。其余 unknown 为 `15,139,546 cycles`，占剩余 **54.566%**、占全部 **15.712%**。prefetch 数值包含真实 accepted issue/arrival/use 或使用前 eviction 证据，是当前 FEC 的链关联，不能解释成 PDIP 单独贡献或节省的周期。

passive 的 prefetch 主分类为零由 monitor-only 归因口径决定，不能解释成 FDIP 未实际预取。其 unknown 对应 `27,691,025 cycles`，占剩余 **98.739%**；ITLB 链对应 **1.261%**。

unknown 的主要细分：

- active `11,195,985 cycles`（剩余 **40.353%**、全部 **11.620%**）有有效 fill→eviction→miss 历史和公共链，但没有当前规则能区分的上游链。属于“目标已不驻留，需求再次到达”的直接条件；缺 last demand use、同组 reuse distance、完整正常分支路径，不能继续判成低频、capacity/conflict 或 pollution。
- active `3,875,398 cycles`（剩余 **13.968%**、全部 **4.022%**）缺公共链，其中 `3,874,804` 是 refill 未匹配/未观测，另 `594` 为 refill 先于首次 stall。它是观测缺口，不能直接称 memory service 根因，也不能把缺少日志当作硬件没有 refill。
- active `56,253 cycles`（剩余 **0.203%**、全部 **0.058%**）为没有当前局部控制流链时 prefetch 与 ITLB 两条链同时成立，按 v2 保留 unknown；其他驻留状态的上游未知为 `11,910 cycles`。

更细的生命周期描述：上游链未观测的 active 样本中，`5,350,981 cycles`（剩余 **19.286%**、全部 **5.553%**）有已验证的 prefetched_line_evicted 生命周期；因为没有成为 unused-prefetch 候选且公共链完整，记录表明它先前到达并被 demand fetch 消耗，随后淘汰，再发生当前 miss。此项是上述已淘汰未知类的子集，不能另加到主分类总和。另有 `5,628,115 cycles` 为 prefetch_state_unknown、`228,799` 为观测内 no_prefetch。

跨所有残余类别的目标 eviction 历史覆盖 passive/active **99.928% / 99.931%** 剩余 cycles。这种条件与 prefetch、ITLB 和未知类别重叠，不能作为额外可相加根因。first_fill 仍只是观测首次，不是严格 cold。

为何这些样本仍可能有未覆盖的控制变化：passive/active 剩余 cycles 的 **95.077% / 95.687%** 仍在 call_to_return，均超过当前 100 条入口窗口；约 **13.765% / 14.208%** 有 redirect 记录，但 mode 不在两种已追踪模式内，另 **3.102% / 3.284%** 有两模式 redirect 证据却缺公共链。源码只将 redirect 证据绑定到首次 FTQ 和精确目标行。这些上下文不改写本轮主分类，也不能直接加到此前 71% 的关联覆盖率。

逐 workload 数值；prefetch/ITLB/unknown 三列以各 workload 的剩余 cycles 为分母，“剩余占全部”以全部 FEC cycles 为分母。Aggregate 按原始周期加总，GeoMean 只对逐 workload 比例计算：

passive：

| workload | 剩余占全部 | prefetch 占剩余 | ITLB 占剩余 | unknown 占剩余 |
|---|---:|---:|---:|---:|
| verilator | 63.610% | 0.000% | 0.485% | 99.515% |
| kafka.final | 34.544% | 0.000% | 0.206% | 99.794% |
| benchbase-tpcc2.no_security_features | 27.124% | 0.000% | 3.428% | 96.572% |
| tomcat.dacapo-new | 37.302% | 0.000% | 0.030% | 99.970% |
| benchbase-ycsb | 30.831% | 0.000% | 0.000% | 100.000% |
| benchbase-twitter | 28.195% | 0.000% | 0.003% | 99.997% |
| benchbase-voter | 26.546% | 0.000% | 0.130% | 99.870% |
| benchbase-smallbank | 27.760% | 0.000% | 0.798% | 99.202% |
| benchbase-tatp | 28.131% | 0.000% | 1.855% | 98.145% |
| benchbase-sibench | 31.210% | 0.000% | 2.324% | 97.676% |
| benchbase-noop | 22.925% | 0.000% | 1.664% | 98.336% |
| Aggregate | 29.048% | 0.000% | 1.261% | 98.739% |
| GeoMean | 31.342% | 0.000% | 0.177% | 99.001% |

active：

| workload | 剩余占全部 | prefetch 占剩余 | ITLB 占剩余 | unknown 占剩余 |
|---|---:|---:|---:|---:|
| verilator | 63.961% | 66.032% | 0.593% | 33.376% |
| kafka.final | 39.215% | 48.401% | 0.218% | 51.382% |
| benchbase-tpcc2.no_security_features | 25.756% | 43.669% | 2.737% | 53.594% |
| tomcat.dacapo-new | 33.547% | 49.042% | 0.048% | 50.910% |
| benchbase-ycsb | 30.296% | 44.817% | 0.000% | 55.183% |
| benchbase-twitter | 29.298% | 42.978% | 0.003% | 57.019% |
| benchbase-voter | 27.152% | 45.747% | 0.090% | 54.163% |
| benchbase-smallbank | 27.661% | 44.400% | 0.725% | 54.875% |
| benchbase-tatp | 27.340% | 43.212% | 1.778% | 55.010% |
| benchbase-sibench | 30.133% | 38.260% | 1.868% | 59.872% |
| benchbase-noop | 22.647% | 40.329% | 1.352% | 58.319% |
| Aggregate | 28.795% | 44.360% | 1.074% | 54.566% |
| GeoMean | 31.167% | 45.630% | 0.167% | 52.531% |

验证：22/22 原始剩余总量和原 v2 各 upstream cause 计数完全相同；每个证据维度的 event/cycle/unknown 计数闭合。独立验证全部 11 workload、Aggregate 原始加总与分母、share-only GeoMean、PNG/PDF；已查看图。无新仿真。

产物：

- [剩余逐类别 CSV](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/fec-remaining-cause-by-workload.csv)
- [全部证据与全部 workload CSV](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/fec-remaining-evidence-by-workload.csv)
- [Aggregate 全证据摘要](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/fec-remaining-summary.csv)
- [22-run 闭合校验](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/fec-remaining-verification.csv)
- [独立验证](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/independent-verification.log)
- [口径元数据](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/analysis-metadata.json)
- [剩余 breakdown PNG](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/fec-remaining-scope-breakdown.png)
- [PDF](06_running/fec-coarse-cause-v1-20261001-215503/re-attribution-v2/global-local-control/remaining-scope/fec-remaining-scope-breakdown.pdf)
- [分析脚本](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_remaining_scope.py)、[执行日志](06_running/fec-coarse-cause-v1-20261001-215503/remaining-scope-analysis.log)。

复现命令（同时检查剩余 population/原 v2 闭合并生成全部 CSV/PNG/PDF）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_remaining_scope.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/remaining-scope-analysis.log
```
<!-- fec-coarse-cause-v1-20261001-215503:remaining-scope-end -->

<!-- fec-coarse-cause-v1-20261001-215503:global-local-end -->


下面保留 v1 的原始独占分类和此前分析，作为历史对照。

<!-- fec-coarse-cause-v1-20261001-215503:status-start -->
状态更新 `2026-10-02T01:43:25.036021+08:00`：**正式完成，两组均 11/11，全部门禁通过**。

两组各 `11/11` 完成；22 个目标 core DB 的归因 event/cycle 闭合，全部 66 个 core DB `integrity_check=ok`。

| arm | coarse cause | FEC events | stall cycles | event share | stall-cycle share |
|---|---|---:|---:|---:|---:|
| passive | control_flow | 2,078 | 101,433 | 0.03% | 0.11% |
| passive | l1i_residency | 4,512,868 | 48,450,749 | 58.66% | 50.19% |
| passive | prefetch | 0 | 0 | 0.00% | 0.00% |
| passive | itlb_residency | 123 | 321 | 0.0016% | 0.0003% |
| passive | unknown_or_overlap | 3,177,885 | 47,991,694 | 41.31% | 49.71% |
| active | control_flow | 1,635 | 87,016 | 0.02% | 0.09% |
| active | l1i_residency | 1,291,982 | 22,430,100 | 16.76% | 23.28% |
| active | prefetch | 78,012 | 1,547,391 | 1.01% | 1.61% |
| active | itlb_residency | 114 | 330 | 0.0015% | 0.0003% |
| active | unknown_or_overlap | 6,336,561 | 72,289,255 | 82.20% | 75.02% |

| workload | passive FEC events | passive stall cycles | passive unknown stall-cycle share | active FEC events | active stall cycles | active unknown stall-cycle share |
|---|---:|---:|---:|---:|---:|---:|
| verilator | 260,073 | 3,131,564 | 45.34% | 262,613 | 3,182,311 | 89.62% |
| kafka.final | 163,615 | 2,092,664 | 40.40% | 189,271 | 2,376,397 | 67.34% |
| benchbase-tpcc2.no_security_features | 142,853 | 2,167,053 | 53.09% | 134,980 | 2,072,257 | 73.50% |
| tomcat.dacapo-new | 131,976 | 1,453,873 | 40.76% | 128,310 | 1,409,751 | 69.69% |
| benchbase-ycsb | 481,792 | 4,638,961 | 48.27% | 470,213 | 4,548,257 | 75.78% |
| benchbase-twitter | 529,590 | 5,396,773 | 48.02% | 549,043 | 5,347,753 | 76.06% |
| benchbase-voter | 611,941 | 6,146,696 | 43.40% | 660,184 | 6,498,667 | 67.42% |
| benchbase-smallbank | 1,552,779 | 20,400,350 | 50.74% | 1,552,097 | 20,138,950 | 76.40% |
| benchbase-tatp | 1,447,788 | 17,186,771 | 49.51% | 1,444,634 | 17,051,220 | 74.26% |
| benchbase-sibench | 1,488,335 | 16,170,721 | 47.26% | 1,426,071 | 15,908,954 | 71.18% |
| benchbase-noop | 882,212 | 17,758,771 | 56.20% | 890,888 | 17,819,575 | 78.93% |
| GeoMean | — | — | 47.32% | — | — | 74.33% |

按全部 FEC stall cycles 加总，passive 的 50.19% 与独立 L1-I 驻留证据链相关；active 对应为 23.28%，另有 1.61% 与独立 prefetch 证据链相关。unknown/overlap 分别为 49.71% 和 75.02%；在这些未知类别的 stall cycles 内，多证据重叠占 passive 84.23%、active 89.47%。

active 记录 3,454,145 个 `prefetch_late` FEC event （event share 44.81%，stall-cycle share 30.20%），均有同 physical line 的实际 issue→arrival→use 证据。另外 316,279 个 miss 时的在途标签缺少完整 arrival/use 链，在分析的 `prefetch_state` 中计为 `prefetch_state_unknown`，原始标签保留在 `prefetch_state_observed`；一级归因和总 event/cycle 不变。late 状态可同时伴随驻留、redirect 或 ITLB 证据，一级根因按独占门禁保留重叠。`prefetched_line_evicted` 状态还包含使用后再淘汰的行；只有无先前 use 的生命周期链才构成 unused prefetch 候选。各 workload 的状态和置信度见 `fec-coarse-evidence-by-workload.csv`。

这些比例只表述为与对应证据链相关。active/passive 不能逐 event 配对，归因构成变化不能直接解释为 IPC 收益或节省的 stall cycles。未知/重叠保留在分母中。
`itlb_residency` 需要同一 fetch 请求的明确 capacity replacement 与 ITLB 阶段 decode 饥饿证据；本实验仍不覆盖没有 L1-I demand miss 的纯 ITLB FEC。
<!-- fec-coarse-cause-v1-20261001-215503:status-end -->

<!-- fec-coarse-cause-v1-20261001-215503:requirements-start -->
按原方案重新组织归因分析（2026-10-02）：**实验主要回答 FEC 与控制流变化、L1-I 驻留、实际预取生命周期、ITLB 驻留中的哪些证据链相关，以及每类的 event/cycle 规模。**前表是唯一一级分类；下面分别检查证据链及计划覆盖。IPC、PDIP 请求过滤率作为后面的辅助比较，不能替代归因结论。

原方案与实际覆盖：

| 原方案问题 | 当前能回答的部分 | 未回答或必须保留的限制 |
|---|---|---|
| 每个 FEC 唯一归入五类，报告 events、cycles、两种 share、unknown/overlap | 两组 11/11；前表五类计数闭合到 `finalizedFECs` 和 `fecDecodeStallCycles`；全部逐 workload 数值在原归因 CSV/图中 | passive 49.710%、active 75.025% cycles 仍无法唯一归因，运行完成不等于根因全部可识别 |
| 控制流是否形成 redirect→目标→miss→refill/stall 链，分 direct direction / indirect target | 新增完整时间链 × 两种模式 × ITLB 阻塞 × 一级类别的逐 workload 分解 | 不把 trigger branch 或调用区域当根因；ITLB miss 不自动改写控制流根因；未保存实际 translation page size，不能仅据地址跨区间证明实际跨 page |
| L1-I miss 的目标 physical line 是否曾 fill 后被 eviction/invalidate | 四种 `l1i_state` 有明确历史记录；完整时间链候选与仅有历史的状态分开 | `first_fill` 是观测首次，checkpoint 之前未知，不是严格 cold；历史被淘汰不等于已确定唯一主因 |
| active 实际预取是否覆盖、太晚、目标错误或使用前被淘汰 | 可分析 accepted issue→arrival→use 的 late，以及使用前/后 eviction；`no_prefetch` 只表示无观测内 accepted history | **及时覆盖率、wrong-target 比例未被当前 FEC 样本回答**。被及时预取避免的 miss 不进入样本；源码没有建立 wrong-target 使用链。不能将两种状态的零记录当作结果 |
| ITLB miss 是否来自 entry 替换，以及是否实际造成 translation 阶段 decode 饥饿 | 同请求记录 miss/page walk、capacity replacement、translation decode stall；候选与独占归因分开 | **纯 ITLB stall 没有进入当前 population**；关联 FEC cycles 不是 ITLB 等待周期，不能从极小的独占类推断 ITLB 不重要 |
| 阻塞条件、服务路径及 unknown 是否单独报告 | 已有原始三个维度 CSV；下方明确其分布与意义 | `page_walk`、refill、decode 空转是条件/服务/结果，不新增一级根因；refill 未匹配者保留为证据不足 |

一级归因需要完整链且只有一个可区分候选，因此与某类证据链相关的样本可能远多于其独占类别。下面将重叠样本也计入各候选的证据覆盖；**各候选 share 不互斥，不能相加为根因占比**。分母为该 arm 全部确认 FEC，unknown 保留。

| arm | 完整时间链候选 | FEC events | stall cycles | event share | stall-cycle share | 其中独占一级类 cycle share |
|---|---|---:|---:|---:|---:|---:|
| passive | control_flow | 1,945,560 | 38,140,521 | 25.290% | 39.506% | 0.105% |
| passive | l1i_residency | 6,922,711 | 88,870,925 | 89.988% | 92.052% | 50.185% |
| passive | prefetch | — | — | — | — | — |
| passive | itlb_residency | 699,825 | 4,098,074 | 9.097% | 4.245% | 0.000332% |
| active | control_flow | 1,937,093 | 38,129,813 | 25.130% | 39.573% | 0.090% |
| active | l1i_residency | 6,748,406 | 85,129,562 | 87.547% | 88.351% | 23.279% |
| active | prefetch | 3,636,373 | 32,588,830 | 47.175% | 33.822% | 1.606% |
| active | itlb_residency | 688,288 | 4,096,496 | 8.929% | 4.252% | 0.000342% |

passive 的 prefetch 项留空，因为 monitor-only opportunity 不是实际预取证据。unused-prefetch removal 在现有规则中作为一条 prefetch 生命周期链，避免同时作为独立 L1-I 候选重复判定；除此之外，相互独立的 late、redirect、line removal 和 ITLB replacement 证据仍保留 overlap。

控制流两种模式只统计通过完整门禁的样本，而不直接使用 miss 快照里的模式标签：

| arm | 完整控制流模式 | FEC events | stall cycles | event share | stall-cycle share |
|---|---|---:|---:|---:|---:|
| passive | direct_direction_change | 1,328,372 | 28,237,863 | 17.267% | 29.249% |
| passive | indirect_target_change | 617,188 | 9,902,658 | 8.023% | 10.257% |
| active | direct_direction_change | 1,330,482 | 28,354,026 | 17.260% | 29.427% |
| active | indirect_target_change | 606,611 | 9,775,787 | 7.870% | 10.146% |

因此两组约 39.5% 的 FEC cycles 有控制流完整链，其中 direct direction 链约 29.3%、indirect target 链约 10.2%；绝大部分同时存在其他候选，不能强行选控制流为唯一主因。控制流链同时遇到 ITLB miss 的 event 中，passive `662 events / 10,602 cycles`、active `561 events / 7,695 cycles` 仍归为独占 `control_flow`；其他分别 `235,928 / 236,059 events` 保留 overlap。ITLB miss 是同请求的阻塞条件，既不排除控制流根因，也不单独构成 ITLB residency 根因。

L1-I 历史状态分布如下，包含没有完整公共时间链的样本，与上面的候选覆盖分开：

| 状态 | passive events / cycles | passive event / cycle share | active events / cycles | active event / cycle share |
|---|---:|---:|---:|---:|
| first_fill | 3,357 / 125,025 | 0.0436% / 0.1295% | 3,378 / 126,756 | 0.0438% / 0.1316% |
| evicted | 7,689,128 / 96,395,811 | 99.9503% / 99.8463% | 7,704,470 / 96,202,897 | 99.9503% / 99.8431% |
| invalidated | 18 / 506 | 0.000234% / 0.000524% | 16 / 350 | 0.000208% / 0.000363% |
| resident_unknown | 451 / 22,855 | 0.0059% / 0.0237% | 440 / 24,089 | 0.0057% / 0.0250% |

这支持“样本中曾 fill 后淘汰的目标行普遍存在，invalidate 与观测首次 fill 很少”。它不支持“99.85% 的 FEC 唯一由 eviction 导致”；加上公共 miss/stall/refill 门禁并保留其他证据后，才能得到前表的一级分类和候选覆盖。

active 的预取状态覆盖全部剩余 FEC：

| verified 状态 | FEC events | stall cycles | event share | stall-cycle share |
|---|---:|---:|---:|---:|
| no_prefetch | 101,179 | 2,041,983 | 1.313% | 2.119% |
| prefetch_late | 3,454,145 | 29,099,291 | 44.811% | 30.200% |
| prefetched_line_evicted | 1,921,702 | 32,439,223 | 24.930% | 33.667% |
| prefetch_state_unknown | 2,231,278 | 32,773,595 | 28.946% | 34.014% |
| prefetch_ready | 未覆盖实际及时命中 population | — | — | — |
| prefetch_wrong_target | 缺少目标使用链 | — | — | — |

late 与使用前/后 eviction 的实际 issue/arrival/use 解释沿用后面的完整生命周期表；其中使用前淘汰 `193,092 events / 3,603,229 cycles`，使用后淘汰 `1,728,610 / 28,835,994`。当前可回答“剩余 FEC 中预取太晚或被淘汰的证据有多少”，**不能回答总体 coverage、accuracy 或所有预取的有效率**。

ITLB 阻塞条件与服务路径分别报告，均不改变一级归因：

| 辅助维度 | passive events / cycles | passive event / cycle share | active events / cycles | active event / cycle share |
|---|---:|---:|---:|---:|
| blocking: l1i_miss | 6,985,709 / 92,374,503 | 90.807% / 95.681% | 7,014,211 / 92,190,081 | 90.996% / 95.678% |
| blocking: l1i_miss+itlb_miss | 707,245 / 4,169,694 | 9.193% / 4.319% | 694,093 / 4,164,011 | 9.004% / 4.322% |
| service: l1i_refill | 6,221,160 / 84,850,388 | 80.868% / 87.888% | 6,242,201 / 84,607,128 | 80.980% / 87.809% |
| service: page_walk_then_l1i_refill | 705,983 / 4,167,104 | 9.177% / 4.316% | 693,989 / 4,163,587 | 9.003% / 4.321% |
| service: refill_unobserved | 765,811 / 7,526,705 | 9.955% / 7.796% | 772,114 / 7,583,377 | 10.017% / 7.870% |

这批 FEC 的 ITLB miss 状态均记录为 `page_walk`，其余为 `itlb_hit`。含完整 entry replacement 与 translation decode 饥饿链的候选覆盖约 4.25% 当前 FEC cycles；它们大部分与 L1-I/控制流证据重叠，所以独占 ITLB 类极小。不能把 page walk 本身称为根因，也不能用这些周期计算总 ITLB 等待占比。

unknown 必须继续分解：passive `overlap 41.869% + insufficient 7.840% = 49.710%` cycles；active `67.123% + 7.902% = 75.025%`。`refill_unobserved` 分别覆盖证据不足 cycles 的 99.44% / 99.60%，主要是没有记录到与该 demand 匹配的 refill，时间链因此无法闭合；这部分是观测缺口，不能删掉或归为硬件根因。重叠部分保留前后表的候选组合，不人为指定优先级。

按原问题可得的结论是：**L1-I 驻留与控制流完整证据链在两组都普遍出现；active 还有大量实际 late/使用前淘汰证据，常与前两类重叠。**当前独占门禁能区分 passive 50.290%、active 24.975% cycles，其余无法唯一确定；及时 prefetch coverage、wrong-target 和纯 ITLB stall 仍未被当前数据回答。研究问题不能仅凭运行门禁通过就宣称全部完成。

补充产物：[`非互斥证据覆盖 CSV`](06_running/fec-coarse-cause-v1-20261001-215503/fec-cause-evidence-coverage.csv)、[`PNG`](06_running/fec-coarse-cause-v1-20261001-215503/fec-cause-evidence-coverage.png)、[`PDF`](06_running/fec-coarse-cause-v1-20261001-215503/fec-cause-evidence-coverage.pdf)、[`控制流完整链交叉 CSV`](06_running/fec-coarse-cause-v1-20261001-215503/fec-cause-control-flow-chains.csv)、[`原问题分析脚本`](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_cause_requirements.py)、[`验证日志`](06_running/fec-coarse-cause-v1-20261001-215503/cause-requirements-analysis.log)。两张表保留全部 11 workload、Aggregate 和 share-only GeoMean；控制流交叉从 22 个原始 DB 只读提取，逐 workload 与原候选时间链计数闭合。
<!-- fec-coarse-cause-v1-20261001-215503:requirements-end -->

<!-- fec-coarse-cause-v1-20261001-215503:comparison-start -->
辅助性能与请求量比较（2026-10-02）：复用上述全部完成的 22 个正式运行，没有启动新仿真。这些指标提供归因分析的背景，不替代前面的根因、阻塞条件和服务路径分析。baseline PDIP 在本轮样本中 IPC 总体接近持平；PDIP 出队候选大部分被 cache 去重过滤，实际接受请求占比很低。

性能比较取 `config.json` 指定的 `board.processor.cores1.core`，读取 `stats.txt` 最后一个统计块的 `.ipc`、`.numCycles` 和 `.commitStats0.numInsts`，并核对 IPC 与 instructions/cycles 一致。下表变化均为 `active/passive − 1`；FEC cycles 是本实验确认的 L1-I FEC stall cycles。

| workload | passive IPC | active IPC | IPC 变化 | FEC event 变化 | FEC stall-cycle 变化 |
|---|---:|---:|---:|---:|---:|
| verilator | 0.957214 | 0.956003 | −0.127% | +0.977% | +1.621% |
| kafka.final | 0.731389 | 0.698650 | −4.476% | +15.681% | +13.558% |
| benchbase-tpcc2.no_security_features | 0.816990 | 0.830109 | +1.606% | −5.511% | −4.374% |
| tomcat.dacapo-new | 0.802975 | 0.799235 | −0.466% | −2.778% | −3.035% |
| benchbase-ycsb | 0.798501 | 0.815254 | +2.098% | −2.403% | −1.955% |
| benchbase-twitter | 0.740198 | 0.731379 | −1.191% | +3.673% | −0.908% |
| benchbase-voter | 0.603863 | 0.604747 | +0.146% | +7.884% | +5.726% |
| benchbase-smallbank | 0.353101 | 0.352546 | −0.157% | −0.044% | −1.281% |
| benchbase-tatp | 0.385989 | 0.394276 | +2.147% | −0.218% | −0.789% |
| benchbase-sibench | 0.402272 | 0.408097 | +1.448% | −4.183% | −1.619% |
| benchbase-noop | 0.344038 | 0.342916 | −0.326% | +0.983% | +0.342% |
| GeoMean | — | — | **+0.047%** | +1.121% | **+0.554%** |
| 原始计数加总后比较 | — | — | — | +0.200% | −0.197% |

原始计数加总为 passive `7,692,954 events / 96,544,197 cycles`、active `7,708,304 events / 96,354,092 cycles`。原始 cycle 加总略降，而各 workload 等权的 ratio GeoMean 略升，两种统计回答不同问题：smallbank/tatp/sibench/noop 占 passive cycle 加总的 74.08%，加总受它们影响较大。不能把加总的 −0.197% 当作典型 workload 收益，也不对原始计数或跨 workload IPC 取几何平均。

Kafka 是最值得优先复查的退化样本：IPC −4.476%，FEC events +15.681%，FEC cycles +13.558%；单次平均 FEC 从 `12.790` 降到 `12.556 cycles/event`。当前观测变化主要是 FEC 频率上升，不能表述成每次 FEC 更长。FEC cycles 与 IPC 也不是一一对应：tomcat/twitter/smallbank 的 FEC cycles 下降，但 IPC 仍下降；voter 的 FEC cycles 上升，但 IPC 略升。

unknown/overlap 分解使用与原一级归因一致的时间链门禁，重建每个 event 的候选集合，逐 DB 核对一级类别、confidence 和 event/cycle 闭合。以下是主要候选组合，分母均为该 arm **全部 FEC stall cycles**，包含 unknown；表内组合保留精确集合，不把带额外候选的 event 合并进来。

| 证据集合或 confidence | passive cycle share | active cycle share |
|---|---:|---:|
| `control_flow+l1i_residency`，完整时间链 | 37.625% | 31.345% |
| `l1i_residency+prefetch`，完整时间链 | 0.000% | 25.158% |
| `control_flow+l1i_residency+prefetch`，完整时间链 | 0.000% | 4.519% |
| `l1i_residency+itlb_residency`，完整时间链 | 2.468% | 2.146% |
| 全部 `overlap` | 41.869% | 67.123% |
| 全部 `insufficient_evidence` | 7.840% | 7.902% |
| 全部 `unknown_or_overlap` | 49.710% | 75.025% |

unknown 上升主要来自多证据重叠，证据不足占比几乎不变。所有 `l1i_state=evicted` 的 event 覆盖 passive/active 约 `99.846% / 99.843%` 的 FEC cycles，驻留历史证据在两组都很普遍；独占 L1-I 类从 50.19% 降到 23.28% 不能解释为 eviction 问题被解决。独占 control-flow 类很小，也不能解释为控制流不重要，许多控制流时间链落在 overlap。`first_fill` 对应 `0.130% / 0.132%` cycles，仅为观测首次 fill，不能称严格 cold miss。`page_walk` 上下文对应约 `4.319% / 4.322%` 的当前 L1-I FEC cycles，不等于 ITLB 自身等待周期占比。`call_to_return` 区域包含 `97.596% / 97.816%` cycles，只说明所在函数调用区域，不能归因给 call 指令。

active 的完整预取生命周期分解如下。event/cycle share 分母仍为 active **全部 FEC**；这些行属于最终发生 FEC 的样本，不涵盖被及时预取避免的 FEC。

| verified 生命周期状态 | FEC events | stall cycles | event share | stall-cycle share |
|---|---:|---:|---:|---:|
| `prefetch_late`：实际 issue→arrival→use | 3,454,145 | 29,099,291 | 44.811% | 30.200% |
| `prefetched_line_evicted`：使用前淘汰 | 193,092 | 3,603,229 | 2.505% | 3.740% |
| `prefetched_line_evicted`：已使用后淘汰 | 1,728,610 | 28,835,994 | 22.425% | 29.927% |

late 有完整链的 event 中，只有 `441 events / 10,805 cycles` 进入一级独占 prefetch，其余保留在 unknown/overlap；因此一级 prefetch 的 1.606% cycle share 不代表 late 发生率。一级 prefetch 的另外 `77,571 events / 1,536,586 cycles` 来自使用前淘汰，占该一级类 cycles 的 99.30%。全部 prefetched-line eviction event 中有 89.95% 已经使用过，不能全部视作预取浪费。

上述完整生命周期的最新 `prefetch_source` 均为 FDIP。这只描述剩余 FEC 上保存的最新物理行历史：后续 FDIP issue 可以覆盖旧的 PDIP 历史；它既不证明 PDIP 没发出预取，也不能证明 PDIP 所有预取都及时。316,279 个缺少 arrival/use 的原始在途标签沿用上面的 unknown 降级规则；不修改原始 DB 或一级归因。

实际预取接收量从 cache 的 `HardPFReq.mshrMisses::<requestor>` 读取；FDIP/PDIP 分项之和逐 workload 等于 `HardPFReq.mshrMisses::total`。源码 [`BaseCache::getNextQueueEntry`](../../src/mem/cache/base.cc) 在 cache/MSHR/write-buffer 去重之后才增加这一计数并调用 `notifyPrefetchIssued`；[`PDIP::getPacket`](../../src/mem/cache/prefetch/pdip.cc) 的 `pfIssued` 在候选出队时增加，两者口径不同。

| arm / source | 出队候选 `pfIssued` | L1-I 实际接受 | 被过滤 | 接收率：accepted/dequeued |
|---|---:|---:|---:|---:|
| passive / FDIP | 132,873,588 | 100,592,830 | 32,280,758 | 75.7057% |
| passive / PDIP monitor | 0 | 0 | 0 | — |
| active / FDIP | 133,990,391 | 101,736,063 | 32,254,328 | 75.9279% |
| active / PDIP | **422,814,030** | **252,167** | **422,561,863** | **0.05964%** |

active PDIP 出队候选约 99.9404% 被过滤，只占该 arm 全部 cache-accepted prefetch 的 **0.24725%**。PDIP 接收率的 workload GeoMean 为 `0.06031%`，accepted 份额 GeoMean 为 `0.24766%`。因此本轮应优先排查 PDIP 候选冗余、与已有 cache/MSHR 项的重叠及 issue 时机；当前计数没有分解已有项由 demand、FDIP 还是先前 PDIP 产生。接收率不是 accuracy/usefulness，不能将它直接解释为性能损失，也不能据此把 Kafka 的退化归因给 PDIP 去重。完整 late 链与 FDIP 提前量有关，eviction 历史与驻留有关，两者均需后续受控比较才能判断改善空间。

本轮每 workload 仅一个 quick SimPoint、每 arm 一次运行，没有重复实验置信区间；当前数据支持样本中的观测差异与证据链关联，不能宣称稳定收益或已证明反事实根因。纯 ITLB stall 和被及时预取避免的 FEC 不在当前 population。后续建议以 Kafka 和 PDIP 候选过滤为优先排查对象，本轮只分析既有数据。

新增分析已核对 22/22 完成门禁、目标 core/monitor、原一级归因重建、event/cycle 闭合、全 11 workload 覆盖、GeoMean、accepted+filtered=dequeued 及全部 PNG/PDF 非空；继承原实验 66 个 core DB integrity 与 10 项测试通过记录。新增四个 CSV 和三套图见下方链接。
<!-- fec-coarse-cause-v1-20261001-215503:comparison-end -->

归因字段及因果限制：

| 字段 | 定义与限制 |
|---|---|
| `coarse_cause` | 每 event 唯一类别；有时间链且只有一个可区分候选时才归因，多候选或证据不足均为 `unknown_or_overlap`。 |
| `control_flow_mode` | 仅 `direct_direction_change`、`indirect_target_change`。要求实际应用 redirect、第一次后续 FTQ、精确目标 virtual line、translation/demand miss、refill 与 decode stall 的时间链；普通 trigger/last-taken 上下文不能替代这些证据。跨 page 控制流保留 `control_flow`，同时记录 ITLB 阻塞上下文；若另有独立 residency/lateness 证据，则保留 overlap。 |
| `l1i_state` | `first_fill` 是观测中尚无 fill/驻留历史的首次 demand miss，不是严格 cold miss；`evicted` 和 `invalidated` 必须有实际 fill→removal→miss；其他情况 `resident_unknown`。显式 replacement/eviction 与 snoop/invalidate 分开。历史跨 warmup 保留，checkpoint 之前历史未知。 |
| `prefetch_state` | SQLite 保存 miss 时的观察标签，并在匹配 refill 时补充 arrival/use。分析 CSV 的 `prefetch_state` 对 late 要求同 physical line 的真实 issue→arrival→use，对 eviction 要求真实 issue→arrival→removal 及有效 use 状态；缺链计为 `prefetch_state_unknown`。SQLite 原始标签在 CSV 的 `prefetch_state_observed` 保留，不删除 event 或改变一级归因。issue 必须经过 cache duplicate filters；`no_prefetch` 仅表示观测历史内无接受记录。unused prefetched line 被 eviction 是一条 prefetch 生命周期链。monitor-only 一律 `prefetch_state_unknown`，另存 `prefetch_opportunity`，不能解释为实际覆盖。 |
| `itlb_state` | `itlb_hit`、`itlb_miss`、`page_walk`、`instruction_page_fault`、`itlb_state_unknown`。miss/page walk 本身不构成一级根因；`itlb_residency` 还要求同 page/PCID 的明确 capacity replacement，以及同 fetch request 在 translation 阶段造成 decode 饥饿。flush/demap 清除 replacement tombstone，避免误归因。 |
| `blocking_condition` | `l1i_miss` 或 `l1i_miss+itlb_miss`；后者表示同请求在 translation 阶段遇到 ITLB miss，不声称两种阻塞同时发生。`itlb_decode_stall_cycles` 单独保存，不加入当前 L1-I FEC stall cycles。 |
| `service_path` | `l1i_refill`、`page_walk_then_l1i_refill` 或 `refill_unobserved`。通过 MSHR serviceable target 精确匹配 demand 请求；不通过 latency 猜测 memory/L2/L3 命中层级。`memory_service`、page walk 和 refill 是服务过程，不是一级根因。 |
| `cause_confidence` | `temporal_chain`、`overlap`、`insufficient_evidence`。时间链仍是观测关联，不等同于反事实因果证明。 |

FEC 定义沿用“correct-path L1-I demand miss + decode starvation + 同行指令退休”。因此没有 L1-I demand miss 的纯 ITLB 阻塞、instruction page fault 不会进入当前 FEC population。`prefetch_ready` 不会造成当前 demand miss；`prefetch_wrong_target` 需要另外的目标使用链，不能把无关 issue 当作错误目标。本实验保留这两个状态名称但不强行制造 event；其零计数不能解释为不存在 ready coverage 或错误目标。active 的实际及时覆盖不能仅用剩余 FEC population 计算；两组构成差异不直接等于节省的 stall cycles 或 IPC 提升。

Smoke：`benchbase-noop/SID 0`，100K warmup + 500K measurement。passive/active 的 FEC event/stall cycles 分别为 `3,954/85,715`、`3,957/86,208`，各自与 stats 闭合；callEntries=`13,461`、returnEntries=`13,483` 均非零；2 个完成标志、6 个 core DB integrity check 均通过，无 fatal/panic/assert/timeout。初步 instrumentation smoke 保留在 `smoke/pre-itlb-passive/`，需求合并 use 修复前数据保留在 `pre-demand-use-fix/` 与 `smoke/pre-demand-use-*/`；正式 gate 使用最终二进制重跑的 `smoke/passive/` 与 `smoke/active/`。10 项 synthetic 测试覆盖独占/重叠、精确 redirect 目标、cold/residency 边界、真实 prefetch issue、ITLB 替换+decode 饥饿、零比例 GeoMean、merged demand 的实际 use、缺少 arrival 的在途状态降为 unknown 并保留原标签，以及 incomplete gate。active smoke 中 `1,297` 个 late event 保存匹配的 issue/arrival/use，另有 `1,172` 个已使用后再淘汰的 prefetched-line event，不能作为 unused prefetch 归因。Smoke 数字只用于验证，不形成正式比例结论。

最后两个 smallbank 在运行期间各通过一次 `SIGUSR1` 导出统计快照，没有执行统计重置；最终指标取 `stats.txt` 的最后一个统计块。

产物（正式文件在两组全部 11/11 验收后生成）：

- [`fec-coarse-cause-summary.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-summary.csv)
- [`fec-coarse-cause-by-workload.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-by-workload.csv)
- [`fec-coarse-cause-by-control-region.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-by-control-region.csv)
- [`fec-coarse-cause-by-blocking-condition.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-by-blocking-condition.csv)
- [`fec-coarse-cause-by-service-path.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-by-service-path.csv)
- [`fec-coarse-cause-stall-cycles.png`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-stall-cycles.png)、[`PDF`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-stall-cycles.pdf)
- [`verification.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-cause-verification.csv)、[`evidence-by-workload.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-evidence-by-workload.csv)
- [`smoke CSV/PNG/PDF 与原始数据`](06_running/fec-coarse-cause-v1-20261001-215503/smoke/)、[`smoke verification`](06_running/fec-coarse-cause-v1-20261001-215503/smoke/fec-coarse-cause-verification.csv)
- 脚本：[`analyze_fec_coarse_cause.py`](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_coarse_cause.py)、[`run_fec_coarse_cause.py`](../../util/prefetch_reproduction/plots/03_diagnostics/run_fec_coarse_cause.py)、[`tests`](../../util/prefetch_reproduction/plots/03_diagnostics/test_fec_coarse_cause.py)。
- 性能对比：[`fec-coarse-matched-comparison.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-matched-comparison.csv)、[`PNG`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-matched-comparison.png)、[`PDF`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-matched-comparison.pdf)。
- 重叠证据：[`fec-coarse-overlap-by-workload.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-overlap-by-workload.csv)、[`PNG`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-overlap-evidence.png)、[`PDF`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-overlap-evidence.pdf)。
- 完整生命周期：[`fec-coarse-prefetch-lifecycle-by-workload.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-prefetch-lifecycle-by-workload.csv)。
- 预取实际接收：[`fec-coarse-prefetch-issue-by-workload.csv`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-prefetch-issue-by-workload.csv)、[`PNG`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-prefetch-issue.png)、[`PDF`](06_running/fec-coarse-cause-v1-20261001-215503/fec-coarse-prefetch-issue.pdf)。
- 深入分析脚本：[`analyze_fec_coarse_comparison.py`](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_coarse_comparison.py)、[`comparison-analysis.log`](06_running/fec-coarse-cause-v1-20261001-215503/comparison-analysis.log)。四张新增表均覆盖全部 11 workload，比例增加 GeoMean，原始计数只加总；overlap/lifecycle share 的分母为该 workload 全部 FEC，issue rate 的分母为出队请求或全部实际接受预取请求。

所有结果表保留 unknown/overlap，并报告 FEC events、stall cycles、event share、stall-cycle share 和 unknown/overlap share。各 dimension 的 cause share 使用该 group 的总数作分母，另存 group share；正式 workload 表按每组全部 11 workload 输出并增加 GeoMean；summary 作原始加总，dimension 表另有 Aggregate/GeoMean。缺失 group 的原始计数为 0、分母为 0 时比例留空。GeoMean 包括 0 比例；任一 workload 的 group 分母为 0 时 GeoMean 留空，不偷偷删除 workload。GeoMean 各 cause 柱段之和不必为 100%。

以下命令从 `/data1/GB/gem5` 执行：

```bash
scons build/X86/gem5.fast -j16
python3 util/prefetch_reproduction/plots/03_diagnostics/test_fec_coarse_cause.py

# Smoke passive；active 使用下一条命令。
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip-monitor --pdip-profile baseline \
  --pdip-debug-db --jobs 1 --timeout 24000 \
  --warmup-insts 100000 --measurement-insts 500000 --workload benchbase-noop \
  --out results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/smoke/passive
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip --pdip-profile baseline \
  --pdip-debug-db --jobs 1 --timeout 24000 \
  --warmup-insts 100000 --measurement-insts 500000 --workload benchbase-noop \
  --out results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/smoke/active
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_coarse_cause.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/smoke --smoke

# 正式两组并行执行，每组 --jobs 16，每 workload timeout 24000 秒。
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip-monitor --pdip-profile baseline \
  --pdip-debug-db --jobs 16 --timeout 24000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/passive &
fec_passive_pid=$!
PDIP_GEM5_BIN=build/X86/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip --pdip-profile baseline \
  --pdip-debug-db --jobs 16 --timeout 24000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/active &
fec_active_pid=$!
wait "$fec_passive_pid" "$fec_active_pid"

# 可选：自动并行执行上述正式命令、逐组门禁、分析、绘图与本条状态更新。
python3 util/prefetch_reproduction/plots/03_diagnostics/run_fec_coarse_cause.py \
  --out results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv --jobs 16

# 完成门禁：marker、非空 stats、无 fatal/panic/assert/timeout、所有 core DB integrity、
# call/return smoke gate、字段与时间链、event/cycle 闭合；必须各 11/11。
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_coarse_cause.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 --check-only

# 分析/CSV/PNG/PDF 是同一命令，正式门禁失败则不生成 aggregate/GeoMean。
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_coarse_cause.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv

# 深入性能/overlap/生命周期/实际接收分析：只读取既有运行，生成四张 CSV 和三套 PNG/PDF。
# 内含完成门禁、目标 core/monitor、时间链归因和计数闭合核对；不启动新仿真。
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_coarse_comparison.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/comparison-analysis.log

# 按原问题检查独占分类与非互斥证据覆盖，提取 direct/indirect × ITLB 条件 × 一级类。
# 只读已有 CSV/22 个正式 DB，生成两张 CSV 和证据覆盖 PNG/PDF；不启动新仿真。
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_cause_requirements.py \
  --root results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503 \
  > results/prefetch_reproduction/06_running/fec-coarse-cause-v1-20261001-215503/cause-requirements-analysis.log
```

## 已完成 smoke：FEC stall attribution instrumentation v1

- 目的：在不改变 FDIP/PDIP 行为的前提下，为每个 passive FEC event 保存触发分支类型、BTB 上下文、实际 demand miss refill 延迟和物理行首次/重复观测状态，并提供按 stall cycle 的分类汇总。
- 代码：[`src/mem/cache/prefetch/pdip.hh`](../../src/mem/cache/prefetch/pdip.hh)、[`src/mem/cache/prefetch/pdip.cc`](../../src/mem/cache/prefetch/pdip.cc)、[`analyze_insight1_trigger_events.py`](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_events.py)。新增 stats 包括 `fecEventsByTriggerBranchType`、`decodeStallCyclesByTriggerBranchType`、`decodeStallCyclesByCauseAndBranchType`、`decodeStallCyclesByRefillLatency`、`fecEventsByLineHistory` 和 `decodeStallCyclesByLineHistory`；SQLite 表 `passive_fec_events` 新增对应字段。
- smoke 输出：[`06_running/fec-attribution-instrumentation-smoke-v2/`](06_running/fec-attribution-instrumentation-smoke-v2/)，`benchbase-noop`、500K test instructions，完成标志为 `end of short instruction test`，数据库事件数 `4152`，stall cycles `98416`。
- smoke 分类结果：`CallDirect` `42706` cycles (`43.39%`)，`DirectCond` `32549` (`33.07%`)，`DirectUncond` `11869` (`12.06%`)，`CallIndirect` `4244` (`4.31%`)，`IndirectUncond` `4483` (`4.56%`)，`NoBranch` `2565` (`2.61%`)；refill `101+` cycles `59164` (`60.12%`)，`11-20` cycles `19211` (`19.52%`)，无 refill evidence `4646` (`4.72%`)；首次观测物理行 `56398` (`57.31%`)，重复行 `42018` (`42.69%`)。
- 产物：`analysis/trigger-branch-type-summary.csv`、`analysis/trigger-cause-branch-type-summary.csv`、`analysis/refill-latency-summary.csv`、`analysis/fec-line-history-summary.csv`，以及相应 stall-cycle PNG/PDF。
- 限制：`first` 是仿真观测窗口内该物理行第一次成为 FEC，不等于严格的 L1-I cold miss；`trigger_branch_type` 是触发上下文，不等于证明该分支直接造成 cache miss；当前 monitor-only 运行不能证明 PDIP prefetch 是否及时覆盖该 miss。要得到正式比例，必须用重编译后的 `build/X86/gem5.fast` 重跑 11 workload/SimPoint 矩阵。

## 已完成观测：Insight 1 trigger aggregation v1（11.6）

- 目的：区分 `trigger/context` 不足与多个合法 trigger 汇聚到同一程序 target；本轮不改变 predictor 行为，也不把 confidence、replacement policy、动态 table 或 target dictionary 作为主实验。
- 正式输出目录：[`06_running/insight1-trigger-aggregation-v1-rerun-24000/`](06_running/insight1-trigger-aggregation-v1-rerun-24000/)。先前 `insight1-trigger-aggregation-v1/` 保留为 partial 历史。B1 passive 与 B2 active 并行、独立运行；均为 512 sets x 8 ways、25% training、8192-entry BTB、10M warmup + 100M measurement，workload 固定为 11 个 quick SimPoint。
- active debug DB 新增 `active_lifecycle_events`，记录 `train_candidate`、`train_accept`、`row_allocate`、`target_insert/update`、`lookup`、`replacement`、`evicted_before_lookup`、`reuse`、`reinsert`、`outcome`，并保存 relation/target frequency、首次 lookup、live target 和 duplicate reference 快照。passive `passive_fec_events` 增加 FTQ 插入时可见的 `cfi_type`、`predicted_successor`、前序 CFI 和 `path_hash`；`target_pc` 只作为离线 oracle label。
- 离线 replay 使用每个 workload 事件时间前 70% train、后 30% test。K0/K1/K2 分别为 trigger、trigger+CFI/predicted successor、再加前序两个 CFI；`path_hash` 仅保留为观测字段，不进入 K2 key，避免滚动 hash 让 held-out key 几乎全部唯一。`target_pc` 仅为离线 label。输出 [`trigger-context-summary.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER/analysis/trigger-context-summary.csv)、[`trigger-context-coverage.png`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER/analysis/trigger-context-coverage.png)、[`trigger-context-lead-time.png`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER/analysis/trigger-context-lead-time.png) 和 [`trigger-aggregation-classification.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER/analysis/trigger-aggregation-classification.csv)。PNG 均有同名 PDF。
- active 生命周期输出为 [`active-lifecycle-events.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE/analysis/active-lifecycle-events.csv)、[`active-residency-summary.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE/analysis/active-residency-summary.csv)、[`active-low-relation-chain.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE/analysis/active-low-relation-chain.csv) 和 [`active-low-relation-admission.png`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE/analysis/active-low-relation-admission.png)。最终频率阈值以 active FEC trace 的完整窗口计数为准；`active-residency-summary.csv` 中旧 `low_frequency_*` 字段是事件发生时的滚动频率，不用于最终低频结论。
- 代码入口：`util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_context.py`、`analyze_insight1_active_lifecycle.py`、`analyze_insight1_relation_chain.py`、`analyze_insight1_target_sharing_bound.py` 和 `plot_insight1_context_coverage.py`；4 个 synthetic replay、measurement boundary 和 row attribution 测试均已通过。

2026-09-29 验收：B1/B2 各 `11/11` 个 `gem5.log` 含 `end of SimPoint interval`，各有 `11/11` 个非空 `stats.txt` 和 core1 SQLite；22 个 DB 的 `PRAGMA integrity_check` 均为 `ok`，日志无 fatal/panic/assert/timeout。B1 有 `10,087,868` 个 FEC event，B2 有 `10,103,648` 个 FEC event。原始 B2 lifecycle DB 含 warmup，分析器以第一段 stats 的 `finalTick` 过滤后剩 `6,786,051` 条 measurement lifecycle event；其中 `train_candidate/train_accept/row_allocate/target_insert/target_update` 分别为 `4,489,282/1,114,700/12,499/115,565/999,135`，replacement、lookup 前淘汰、reuse、reinsert 分别为 `2,569/144/1,860/916`。两组不能逐事件配对。以下不含 IPC 或 prefetch 收益结论。

```bash
nohup setsid python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip-monitor --pdip-profile baseline \
  --jobs 11 --timeout 24000 \
  --out results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER \
  --workload verilator --workload kafka.final \
  --workload benchbase-tpcc2.no_security_features \
  --workload tomcat.dacapo-new --workload benchbase-ycsb \
  --workload benchbase-twitter --workload benchbase-voter \
  --workload benchbase-smallbank --workload benchbase-tatp \
  --workload benchbase-sibench --workload benchbase-noop \
  --pdip-debug-db --warmup-insts 10000000 --measurement-insts 100000000 \
  </dev/null > results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000/b1-run.log 2>&1 &
nohup setsid python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip --pdip-profile baseline \
  --jobs 11 --timeout 24000 \
  --out results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE \
  --workload verilator --workload kafka.final \
  --workload benchbase-tpcc2.no_security_features \
  --workload tomcat.dacapo-new --workload benchbase-ycsb \
  --workload benchbase-twitter --workload benchbase-voter \
  --workload benchbase-smallbank --workload benchbase-tatp \
  --workload benchbase-sibench --workload benchbase-noop \
  --pdip-debug-db --warmup-insts 10000000 --measurement-insts 100000000 \
  </dev/null > results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000/b2-run.log 2>&1 &
```

短测命令（已通过 100K 和 500K completion）:

```bash
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B0 --workload benchbase-noop --test-insts 100000 --jobs 1 \
  --out results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B0 --workload benchbase-noop --test-insts 500000 --jobs 1 \
  --out results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-smoke-500k
```

500K active smoke 的 `PRAGMA integrity_check` 为 `ok`；action 已覆盖候选、准入、row/target 更新、lookup 和 outcome。由于短窗口未触发 replacement/reinsert，不能把 smoke 当作完整 replacement 结论。

修复 lifecycle 缺失分支与 warmup 清理后，使用新编译的 `gem5.fast` 做了独立的
[`benchbase-noop` 100K warmup + 500K measurement smoke](05_smoke_setup/insight1-lifecycle-reset-rebase-smoke-v2/benchbase-noop/pdip/simpoint-0/)：
`gem5.log` 含完成标志，core1 SQLite `integrity_check=ok`；measurement 的
`finalizedFECs=3,957` 等于数据库 FEC 行数，`trainingEvents=512` 等于 FEC
`trained`、lifecycle `train_accept` 以及 `435 target_insert + 77 target_update`。
最早 lifecycle tick 晚于 warmup 的 `finalTick`。该短测验证了计数闭合和 reset
边界；完整 11-workload 数据仍来自修复前的行为相同二进制，缺失的 debug action
按同一份 B2 FEC trace 恢复，未重新运行仿真。

正式完成检查与分析命令（从 `/data1/GB/gem5` 执行）：

```bash
root=results/prefetch_reproduction/06_running/insight1-trigger-aggregation-v1-rerun-24000
for batch in B1/P-FREQ-TRIGGER B2/A-25P-COVERAGE; do
  rg -l 'end of SimPoint interval' "$root/$batch" -g gem5.log | wc -l
  find "$root/$batch" -name stats.txt -type f -size +0c | wc -l
done
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_context.py \
  --root "$root/B1/P-FREQ-TRIGGER" --out "$root/B1/P-FREQ-TRIGGER/analysis"
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_lifecycle.py \
  --root "$root/B2/A-25P-COVERAGE" --out "$root/B2/A-25P-COVERAGE/analysis"
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_coverage.py \
  --root "$root/B2/A-25P-COVERAGE" --out "$root/B2/A-25P-COVERAGE/analysis"
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_relation_chain.py \
  --fec-events "$root/B2/A-25P-COVERAGE/analysis/active-fec-events.csv" \
  --lifecycle-events "$root/B2/A-25P-COVERAGE/analysis/active-lifecycle-events.csv" \
  --out "$root/B2/A-25P-COVERAGE/analysis"
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_insight1_context_coverage.py \
  --summary "$root/B1/P-FREQ-TRIGGER/analysis/trigger-context-summary.csv" \
  --out "$root/B1/P-FREQ-TRIGGER/analysis"
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_target_sharing_bound.py \
  --lifecycle-events "$root/B2/A-25P-COVERAGE/analysis/active-lifecycle-events.csv" \
  --out "$root/B2/A-25P-COVERAGE/analysis"
```

以下两个表均为逐 workload 观测；百分比的分母为该 workload 后 30% 的**全部** held-out FEC event。`correct` 表示 Top-1 目标正确；`timely` 还要求观测到的 FTQ 提前量不小于 demand miss 到 refill 的延迟。条件准确率、Top-2、entropy、no-prediction、lead-time 和 stall-weighted 数值见 [`trigger-context-coverage-summary.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B1/P-FREQ-TRIGGER/analysis/trigger-context-coverage-summary.csv) 及原始 summary。

| Workload | K0 correct | K1 correct | K2 correct | K0 timely | K1 timely | K2 timely |
|---|---:|---:|---:|---:|---:|---:|
| benchbase-noop | 29.1% | 40.6% | 43.3% | 11.8% | 19.3% | 20.9% |
| benchbase-sibench | 18.9% | 30.2% | 29.7% | 9.2% | 16.6% | 17.4% |
| benchbase-smallbank | 22.3% | 34.1% | 36.1% | 7.6% | 15.5% | 17.3% |
| benchbase-tatp | 20.5% | 30.9% | 31.0% | 9.8% | 17.2% | 18.1% |
| benchbase-tpcc2.no_security_features | 12.0% | 22.3% | 11.6% | 4.6% | 10.9% | 7.1% |
| benchbase-twitter | 20.1% | 32.1% | 33.7% | 9.0% | 18.4% | 19.8% |
| benchbase-voter | 21.0% | 30.9% | 33.1% | 6.3% | 12.5% | 14.7% |
| benchbase-ycsb | 19.5% | 31.6% | 31.5% | 9.9% | 19.1% | 19.9% |
| kafka.final | 6.8% | 12.1% | 10.7% | 1.2% | 5.5% | 5.0% |
| tomcat.dacapo-new | 2.3% | 5.4% | 4.1% | 0.2% | 2.8% | 2.4% |
| verilator | 35.2% | 40.1% | 41.7% | 10.3% | 13.7% | 14.4% |

11 workload 合并后 `3,026,365` 个 test event 的 K0/K1/K2 预测覆盖率分别为 `40.36% / 38.71% / 36.27%`，有预测时 Top-1 accuracy 为 `51.87% / 82.06% / 89.94%`，全事件 Top-1 正确覆盖为 `20.93% / 31.77% / 32.62%`，全事件 timely Top-1 为 `8.61% / 16.17% / 17.37%`。这些是按事件合并的描述性比率，不使用 GeoMean。

| Workload | Low relations | Trained | Inserted | Row allocated | Evicted before lookup | Replaced after lookup |
|---|---:|---:|---:|---:|---:|---:|
| benchbase-noop | 1929 | 459 | 329 | 115 | 0 | 13 |
| benchbase-sibench | 768 | 172 | 129 | 65 | 0 | 0 |
| benchbase-smallbank | 3025 | 728 | 536 | 189 | 1 | 11 |
| benchbase-tatp | 2975 | 702 | 548 | 262 | 0 | 10 |
| benchbase-tpcc2.no_security_features | 5842 | 1121 | 978 | 497 | 2 | 34 |
| benchbase-twitter | 1882 | 429 | 314 | 141 | 0 | 3 |
| benchbase-voter | 1470 | 296 | 241 | 116 | 0 | 1 |
| benchbase-ycsb | 1773 | 434 | 308 | 107 | 0 | 1 |
| kafka.final | 3807 | 1010 | 907 | 418 | 6 | 215 |
| tomcat.dacapo-new | 1351 | 238 | 210 | 132 | 0 | 2 |
| verilator | 852 | 165 | 115 | 64 | 0 | 0 |

B2 合计 `25,674` 个最终频率满足 `relation<=16、target physical line>=17` 的 relation，`5,754` 个在 measurement 中被训练、`4,615` 个有 target insertion、`2,106` 个作为 row allocation 来源。由这些 row allocation 追踪到 `9` 次 lookup 前淘汰和 `290` 次 lookup 后行替换。原始二进制在 target range 向前 rebase 的成功训练分支漏写 lifecycle `target_update/train_accept`：11-workload measurement 中共 `4,963` 次，其中低频集合为 `242` 次；正式 trained 数采用 B2 FEC trace，且低频 `9,132 trained events = 5,276 insert + 3,614 logged update + 242 unlogged rebase`。源码已补齐该分支 debug 事件，并在 reset 时清空 warmup lifecycle；当前完整 11-workload DB 的分析通过时间过滤与 FEC trace 恢复这部分观测，不宣称它们来自原始 lifecycle action。`lookup` debug action 对每个 trigger 仅记首次，表中的“lookup 后替换”利用 `evicted_before_lookup` 的行生命周期标志判别，不表示低频 target 引用在替换时仍存活。

三种 target 表示的乐观 payload 比较见 [`target-sharing-bound.csv`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE/analysis/target-sharing-bound.csv) 和 [`target-sharing-bound.png`](06_running/insight1-trigger-aggregation-v1-rerun-24000/B2/A-25P-COVERAGE/analysis/target-sharing-bound.png)（同名 PDF）：原始 trigger-centric 行内地址、oracle 免费共享地址、4096-entry 在线字典加 12-bit 引用。按 active `Target.address` 的实际 64-bit `Addr`、mask 4 bit、confidence 2 bit 建模；配置中的 `target_address_bits=34` 只约束 admission 的物理地址，并不截短 `miss.pc` 写入的地址。11 个 workload 的最大同时存活唯一地址为 `3,695`。不计字典 tag/valid/refcount、set conflict 和访问延迟时，固定 8192 target-slot payload 从 `573,440` 到 `409,600` bit，乐观节省 `28.57%`；按各 workload 峰值已占用 payload，在线字典在 Verilator 反而比原始表示大 `8.0%`。该表示保留 512x8 trigger 行，row pressure 和 replacement 次数按结构不变，timely coverage 没有实测；这是容量筛选上界，不是硬件开销或性能结果。

结论：K1 在 11/11 workload 提高全事件 Top-1 正确覆盖，支持当前 trigger/context 不足；K2 的附加历史只带来有限合并收益，并在 TPCC、Kafka、Tomcat 降低全事件及时覆盖。B1 的 `34,101` 个低频 relation 中，`33,984` 个只能确认多个 trigger 汇入同一 physical line，`117` 个是 context 变化候选；没有 CFG predecessor/path 合法性证据，不能把前者命名为已验证的 `program_aggregation_point`。B2 证实部分低频 relation 被训练并占用行，但 replacement 事件缺少被淘汰行的 target 列表，故仍不能完成“低频 target 引用导致 displacement”的严格链路。在线 target-sharing 表示没有 replacement 改善证据，也没有及时覆盖与完整存储开销实测，未达到实现门槛；此轮不据此修改 predictor。FEC stall 和离线 lead-time 只作需求/成本标签，不是 frontend stall 或预取收益的因果证明。

### Trigger 定义诊断（2026-09-30）

当前 baseline 的 trigger 定义**有问题，但问题是语义和上下文不足，不是 trigger 完全无效**：

1. **实现语义存在身份错位。** `use_trigger_position=false`、`timely_trigger=false`；FTQ 插入时，`state.trigger` 取 resteer 窗口中的分支，或最近一次 `lastTakenBranches`，resteer 窗口保留 24 个 FTQ。与此同时，当前 FTQ 的 `lookup` 单独由 exit-branch/end 或 start block 计算；发射调用 `issueTargets(lookup)`，训练却使用 `training_trigger=state.trigger`。因此当前表项不是“当前选择的 CFI successor”这个单一事件的直接表示，而是时间邻近的 last-taken/resteer 代理。对应实现位于 `src/mem/cache/prefetch/pdip.cc` 的 `notifyFTQInsert()`、`selectTimelyTrigger()` 和 `finalizeFEC()`。
2. **被动 trace 证明 K0 上下文不够。** B1 的 `10,087,868` 个 FEC event 全部带 valid trigger，但 cause 分布为 `btb_target_miss 57.75%`、`last_taken 26.53%`、`resteer 8.54%`、`direction_mispredict 7.18%`；这说明“有 trigger”不等于“同一类控制流语义”。11 workload held-out replay 中，K0/K1/K2 的预测覆盖率为 `40.36%/38.71%/36.27%`，有预测时 Top-1 为 `51.87%/82.06%/89.94%`，全事件正确覆盖为 `20.93%/31.77%/32.62%`，事件加权 `H(target|key)` 约为 `0.650/0.246/0.135` bit，及时 Top-1 为 `8.61%/16.17%/17.37%`。K1 在 11/11 workload 改善，直接支持“当前 trigger 缺少在线 CFI context”。
3. **短历史不是无条件收益。** K2 降低覆盖率，并在 `benchbase-tpcc2.no_security_features`、`kafka.final`、`tomcat.dacapo-new` 降低 timely coverage；因此不能把更长 path hash 直接作为 key。当前最小可行方向应是有限、可复用的 CFI successor/context，而不是完整滚动 hash。
4. **程序聚合点尚未被证明。** 低频 relation `relation<=16、target line>=17` 共 `34,101` 个，其中 `33,984` 个只能证明 structural fan-in，`117` 个是 context 变化候选；没有 CFG predecessor/path trace，不能称为合法程序 aggregation point。active 侧有 `25,674` 个低频 relation，`5,754` 个训练、`4,615` 个 target insertion、`2,106` 个 row allocation，但只有 `9` 次 lookup 前淘汰和 `290` 次 lookup 后行替换；被淘汰行没有 target 列表，不能证明低频 target 造成 displacement。
5. **仅增加 branch position 不是已证实修复。** 已完成的 `position-explicit-1target` 联合消融虽然 11/11 完成，但 position 可用率只有 `69.26%`，table hit rate 从 `29.60%` 降到 `18.83%`，issued 变为 `0.492x`，IPC GeoMean 为 `0.976043x`；该实验同时把 targets/entry 从 2 改为 1，不能把退化单独归因于 position。

判定：当前 trigger 可以保留为 PDIP baseline，但不应作为新 predictor 的冻结定义。现有证据优先支持“last-taken/resteer 代理缺少 CFI/path context，并且训练 key 与当前 lookup 的时间身份不完全一致”；不支持“已经证明多个合法 trigger 汇聚到同一程序 target”，也不支持立即实现 target sharing。下一步应在同一动态 path trace 中比较当前代理、`CFI successor + bounded context` 和 oracle，并用真实首次可用时间、服务延迟和 target displacement 作为门槛。

### 已完成：七种 trigger-key 消融 replay（2026-10-03）

- 实验目录：[`insight1-trigger-key-ablation-v1-20261003-202503`](06_running/insight1-trigger-key-ablation-v1-20261003-202503/)，状态 `complete`，复用已完成 B1 passive 的 11 个 SQLite，不重新启动 gem5。
- 七种 key：`T0=trigger`、`T0C=trigger+cause`、`T1a=trigger+cfi_type`、`T1b=trigger+predicted_successor`、`T1=T1a+predicted_successor`、`T2=T1+previous_cfi1`、`T3=T2+previous_cfi2`。所有 variant 使用每个 workload 按 event time 前 70% train、后 30% held-out test；`target_pc` 只作 label，不进入 key。
- 门禁：11/11 输入 DB 读取成功，`PRAGMA integrity_check=ok`；输出 `77` 条 workload×key summary、`70,615,076` 条 replay 行、`308` 条 cause 分层行、`77` 条 information 行；所有 variant 满足 `train+test=input events` 和 `predicted+no_prediction=test events`。
- 11-workload 合并结果如下；`coverage` 是 held-out 可预测事件比例，`conditional Top-1` 只在有预测事件上计算，`all-event Top-1` 和 `timely Top-1` 的分母是全部 held-out event，`Hmodel` 是训练 key 分布的事件加权 `H(target|key)`。这些是离线 replay/proxy-timely 指标，不是 active IPC 或真实预取到达率。

| Key | Coverage | Conditional Top-1 | All-event Top-1 | Timely Top-1 | Stall-weighted timely | Hmodel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| T0 | 40.36% | 51.87% | 20.93% | 8.61% | 3.56% | 0.650 bit |
| T0C | 39.18% | 56.49% | 22.14% | 9.08% | 3.72% | 0.580 bit |
| T1a | 39.83% | 61.56% | 24.52% | 11.01% | 4.94% | 0.507 bit |
| T1b | 38.72% | 81.99% | 31.75% | 16.15% | 8.06% | 0.246 bit |
| T1 | 38.71% | 82.06% | 31.77% | 16.17% | 8.07% | 0.246 bit |
| T2 | 37.18% | 89.81% | 33.39% | 17.76% | 8.97% | 0.140 bit |
| T3 | 36.27% | 89.94% | 32.62% | 17.37% | 8.77% | 0.135 bit |

`all-event Top-1/timely Top-1` 的逐 workload 值（百分比）为：

| Workload | T0 | T0C | T1a | T1b | T1 | T2 | T3 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| benchbase-noop | 29.1/11.8 | 30.9/12.5 | 33.3/14.3 | 40.5/19.2 | 40.6/19.3 | 43.6/21.1 | 43.3/20.9 |
| benchbase-sibench | 18.9/9.2 | 19.7/9.4 | 22.3/11.0 | 30.2/16.6 | 30.2/16.6 | 30.9/18.0 | 29.7/17.4 |
| benchbase-smallbank | 22.3/7.6 | 23.7/8.1 | 26.5/10.2 | 34.1/15.5 | 34.1/15.5 | 36.7/17.5 | 36.1/17.3 |
| benchbase-tatp | 20.5/9.8 | 21.6/10.1 | 23.5/12.0 | 30.9/17.2 | 30.9/17.2 | 32.0/18.6 | 31.0/18.1 |
| benchbase-tpcc2.no_security_features | 12.0/4.6 | 12.9/5.1 | 12.0/4.8 | 22.4/10.9 | 22.3/10.9 | 16.3/9.4 | 11.6/7.1 |
| benchbase-twitter | 20.1/9.0 | 21.7/9.7 | 24.5/12.6 | 32.1/18.4 | 32.1/18.4 | 34.1/19.9 | 33.7/19.8 |
| benchbase-voter | 21.0/6.3 | 21.9/6.6 | 24.4/8.3 | 30.9/12.5 | 30.9/12.5 | 33.2/14.7 | 33.1/14.7 |
| benchbase-ycsb | 19.5/9.9 | 20.7/10.6 | 23.7/13.2 | 31.5/19.0 | 31.6/19.1 | 33.0/20.7 | 31.5/19.9 |
| kafka.final | 6.8/1.2 | 7.2/1.3 | 7.6/1.7 | 12.1/5.5 | 12.1/5.5 | 11.3/5.3 | 10.7/5.0 |
| tomcat.dacapo-new | 2.3/0.2 | 2.7/0.2 | 2.5/0.4 | 5.4/2.8 | 5.4/2.8 | 4.7/2.6 | 4.1/2.4 |
| verilator | 35.2/10.3 | 36.9/11.2 | 37.4/11.8 | 40.2/13.7 | 40.1/13.7 | 41.9/14.4 | 41.7/14.4 |

- 字段消融结论：`T0C` 只有小幅收益；`T1b` 几乎解释 `T1` 的全部收益，说明主要附加信息是当前 predicted successor，而不是 cause；`T1a` 仍有独立但较小的贡献。`T2` 相对 `T1` 继续提高全事件 Top-1 `31.77% -> 33.39%` 和 proxy-timely `16.17% -> 17.76%`；`T3` 虽略降 entropy，却回落到 `32.62%/17.37%`，不支持继续增加第二个历史 CFI。
- cause 分层显示 T1/T2 的改善主要在 `btb_target_miss` 和 `last_taken`，而 `resteer`/`direction_mispredict` 的覆盖率明显更低；因此后续 active 不能只看总体平均，必须保留 cause 分层。
- 当前决策：离线结果已经足以把 `T1` 和 `T2` 提升为 active intervention 候选，`T3` 暂不进入 active；但仍不能声称在线 IPC、真实 prefetch arrival 或 frontend-stall 因果已被证明。下一步 active 至少比较 baseline、统一 trigger key 和 T1，并在相同表容量/训练/issue 规则下测真实 useful/late/unused、timely、replacement、FEC stall 和 IPC。
- 原始逐事件 replay、summary、cause、information 及 PNG/PDF 见 [`analysis-formal/`](06_running/insight1-trigger-key-ablation-v1-20261003-202503/analysis-formal/)，实验记录见 [`EXPERIMENT.md`](06_running/insight1-trigger-key-ablation-v1-20261003-202503/EXPERIMENT.md)。

## 已完成：Insight 1 B1 被动观察与 B2 active 25% coverage

- 归档时间：2026-09-24（Asia/Shanghai）。正式 workload 集合为 `01_baseline/eval-pdip-baseline/quick-points.csv` 中的 11 个，B1、B2 均 `11/11` 完成；每个正式 workload 的 `gem5.log` 含 `end of SimPoint interval`，且 `stats.txt` 非空。已有目录中的 `finagle-http` 是额外辅助运行，不进入正式聚合。
- 正式 workload 为：`verilator`、`kafka.final`、`benchbase-tpcc2.no_security_features`、`tomcat.dacapo-new`、`benchbase-ycsb`、`benchbase-twitter`、`benchbase-voter`、`benchbase-smallbank`、`benchbase-tatp`、`benchbase-sibench`、`benchbase-noop`。
- 配置：B1 为 FDIP + monitor-only PDIP，B2 为 FDIP + baseline PDIP；两组均为 512 sets x 8 ways、25% training、8192-entry BTB、10M warmup + 100M measurement。B2 在 B1 门禁完成前独立启动，因此只能作 workload 级机制背景对照，不能逐事件配对。
- B1 measurement 结果：`10,087,868` FEC events、`62,409` physical lines、`125,163,164` decode-stall cycles。B2：`10,103,648` FEC events、`57,017` physical lines、`124,933,558` decode-stall cycles；`4,659,120` eligible、`1,162,178` sampled、`1,119,663` trained。
- B2 采样率为 `24.94%`，trained/sampled 为 `96.34%`，trained/eligible 为 `24.03%`。因此当前没有证据表明 25% sampling 是主要损失点。
- 逐事件分析入口：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_events.py --root results/prefetch_reproduction/06_running/insight1-matrix-v1/B1/P-FREQ-TRIGGER`；`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_coverage.py --root results/prefetch_reproduction/06_running/insight1-matrix-v1/B2/A-25P-COVERAGE`。
- 分析器已修正为读取 `stats.txt` 最后的 measurement block，并按正式 11-workload 白名单过滤；此前读取首个 warmup block及混入 `finagle-http` 的汇总已作废。最终逐事件 CSV 分别约 `1009` 万和 `1010` 万行，已与正式 workload 的 `finalizedFECs` 对齐。
- 产物：B1 的 [`fec-events.csv`](06_running/insight1-matrix-v1/B1/P-FREQ-TRIGGER/analysis/fec-events.csv)、[`trigger-cause-summary.csv`](06_running/insight1-matrix-v1/B1/P-FREQ-TRIGGER/analysis/trigger-cause-summary.csv)、[`fec-frequency-stall-summary.csv`](06_running/insight1-matrix-v1/B1/P-FREQ-TRIGGER/analysis/fec-frequency-stall-summary.csv)；B2 的 [`active-fec-events.csv`](06_running/insight1-matrix-v1/B2/A-25P-COVERAGE/analysis/active-fec-events.csv)、[`active-frequency-coverage-summary.csv`](06_running/insight1-matrix-v1/B2/A-25P-COVERAGE/analysis/active-frequency-coverage-summary.csv)、[`figure5-active-training-coverage.png`](06_running/insight1-matrix-v1/B2/A-25P-COVERAGE/analysis/figure5-active-training-coverage.png)。
- 完成检查命令：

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

本实验没有 IPC 性能结论；FEC 与 coverage 只作为 11-workload trigger 研究的描述性基线。

## 已完成：Insight 1 E0.2 trigger timing/accuracy instrumentation 重跑

- 新输出目录：`06_running/insight1-matrix-v2/`；不覆盖已完成的 `insight1-matrix-v1/`。
- 目的：在同一 passive monitor run 中记录 FTQ insert、demand miss、refill 时间，并用截至当前事件已观测到的 exact-trigger target history 生成 top-1/top-2 shadow prediction，支持 trigger 的 prediction coverage、accuracy 和 timeliness 分析。
- 行为边界：shadow prediction 只写 SQLite，不参与 PDIP lookup、训练、发射或 replacement；它是可在线实现的 historical baseline，不是 FPST 因果证明。
- 短 smoke：`05_smoke_setup/insight1-matrix-smoke-v1/` 的 `benchbase-noop` 已通过 passive/active completion、非空 stats 和新 SQLite 字段检查；passive analyzer 已生成 frequency/cause/relation/prediction CSV 及 accuracy/timeliness 图。
- 正式 11-workload B1 命令：

```bash
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B1 --jobs 11 \
  --out results/prefetch_reproduction/06_running/insight1-matrix-v2
```

- 短 smoke 命令：

```bash
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B0 --workload benchbase-noop --jobs 1 \
  --warmup-insts 100000 --measurement-insts 1000000 \
  --out results/prefetch_reproduction/05_smoke_setup/insight1-matrix-smoke-v1
```

- 分析命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_events.py \
  --root results/prefetch_reproduction/06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER \
  --out results/prefetch_reproduction/06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis
```

- 完成标准：11 个正式 workload 的 `gem5.log` 均包含 `end of SimPoint interval`，`stats.txt` 非空，passive event DB 非空，且 analysis 输出覆盖全部 11 个 workload。该标准已满足；`tomcat.dacapo-new` 和 `benchbase-smallbank` 采用单独并行补跑完成，原 9-workload 阶段性分析保留在 `analysis-completed-9/`。

### v2 完整 11-workload 结果

- B1 v2 共记录 `10,087,868` 个 FEC event、`62,409` 个 physical FEC line、`125,163,164` 个 decode-stall cycles；完整结果位于 [`analysis-completed-11/`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/)。
- exact-trigger shadow prediction coverage 为 `99.42%`；Top-1 accuracy 为 `55.33%`，Top-1-or-Top-2 accuracy 为 `76.14%`。这些 accuracy 的分母都是 predicted events，不是全部 FEC events。
- v2 的历史 proxy timing 字段覆盖 `47.99%` 的 predicted events；该段旧结果仅用于说明 refill probe 修复前的观测缺口。最终修复版结果见下方主图和新口径汇总。
- `17+` 次复现的 physical line 为 `21,047/62,409 = 33.72%`，贡献 `98.42%` 的 event 和 `97.47%` 的 stall；one-shot line 只贡献 `0.30%` 的 stall。
- 最终低频 relation 口径为 relation frequency `<=16`，并检查其 target physical line frequency 是否为 `>=17`：共 `125,944` 条低频 relation，其中 `59,753` 条落在 `17+` target 上，pooled `All` 比例为 `47.44%`，11-workload `GeoMean` 为 `50.30%`。这说明低频 relation 中有相当部分可能是高频 target 的 trigger split 候选，但不能单独证明控制流上下文是因果根因。
- 当前 cause 分类为：`btb_target_miss` `62.60%`、`last_taken` `22.92%`、`resteer` `8.07%`、`direction_mispredict` `6.41%`；该分类仍是 monitor 规则，不是 dynamic-path causality。
- 所有 Insight1 图的纵轴均改为百分比；CSV 同时保留原始计数和 fraction 字段。主要图的分母分别是：frequency 图按全部 physical line/event/stall，cause 图按全部 FEC event/stall，fan-in/fan-out 图按全部 target line/trigger key，low-relation 图按对应 target recurrence 桶内的 relation/event/stall，并额外给出占全部 FEC stall 的比例。
- 分析产物包括 [`trigger-prediction-summary.csv`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-prediction-summary.csv)、[`low-relation-target-frequency-summary.csv`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/low-relation-target-frequency-summary.csv)、[`trigger-fan-in-fan-out-summary.csv`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-fan-in-fan-out-summary.csv)、[`trigger-prediction-quality.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-prediction-quality.png)、[`trigger-prediction-breakdown.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-prediction-breakdown.png)、[`fec-line-frequency-breakdown.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/fec-line-frequency-breakdown.png)、[`trigger-cause-events.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-cause-events.png)、[`trigger-cause-stall-cycles.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-cause-stall-cycles.png)、[`trigger-fan-in-fan-out.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/trigger-fan-in-fan-out.png) 和 [`low-relation-target-frequency.png`](06_running/insight1-matrix-v2/B1/P-FREQ-TRIGGER/analysis-completed-11/low-relation-target-frequency.png)。该 v2 段仅保留作历史背景，最终两张主图以修复版 v1 结果为准。

### 已完成：Insight 1 E0.2 refill probe 修复重跑

- 目的：修复 Fill probe 只使用单个 response request 导致的 `refill_tick` 覆盖不足。Fill probe 现在携带 MSHR，并遍历当前 response 实际服务的 demand targets；新增 `refillProbe*` 统计用于核验匹配覆盖。
- 输出目录：`06_running/insight1-refill-probe-fix-v1/`；不覆盖 v2 结果。
- 命令：

```bash
PDIP_GEM5_BIN=/data1/GB/gem5/build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B1 --jobs 11 --timeout 7200 \
  --out results/prefetch_reproduction/06_running/insight1-refill-probe-fix-v1
```

- 首轮 9/11 完成；`tomcat.dacapo-new` 和 `benchbase-smallbank` 在 7200 秒超时，无断言。随后使用相同输出目录、完整 workload 名单和 18000 秒单 workload 超时补跑，最终 11/11 完成。

```bash
PDIP_GEM5_BIN=/data1/GB/gem5/build/X86/gem5.fast \
python3 util/prefetch_reproduction/run_insight1_matrix.py \
  --batch B1 --jobs 2 --timeout 18000 \
  --out results/prefetch_reproduction/06_running/insight1-refill-probe-fix-v1
```

- 完成标准已满足：11 个 workload 的 `gem5.log` 均包含 `end of SimPoint interval`，`stats.txt` 非空，passive event DB 非空。完整分析位于 [`analysis/`](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/)。

```bash
root=results/prefetch_reproduction/06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER
printf 'completed='; rg -l 'end of SimPoint interval' "$root" -g gem5.log | wc -l
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_events.py \
  --root "$root" --out "$root/analysis"
```

- 完整结果记录 `10,087,868` 个 FEC event、`62,409` 个 physical FEC line 和 `125,163,164` 个 decode-stall cycles。修复前后对比如下；accuracy 不变，证明修复只修正 refill 观测链路：

| metric | v2 原始实现 | refill probe 修复 | 分母 |
|---|---:|---:|---|
| exact-trigger prediction coverage | 99.42% | 99.42% | valid-trigger events |
| Top-1 accuracy | 55.33% | 55.33% | predicted events |
| Top-1-or-Top-2 accuracy | 76.14% | 76.14% | predicted events |
| proxy timing coverage | 47.99% | 91.05% | predicted events |
| Top-1 timely / Top-1 correct | N/A* | 28.28% | Top-1 correct events |
| Top-1-or-Top-2 timely / Top-1-or-Top-2 correct | N/A* | 37.16% | Top-1-or-Top-2 correct events |
| Overall timely / all predicted, correctness ignored | N/A* | 45.02% | predicted events |
| Overall timely / timing available, correctness ignored | N/A* | 49.44% | timing-available events |
| end-to-end proxy timely Top-1 | 7.35% | 15.65% | predicted events |
| proxy timely stall coverage | 3.89% | 6.93% | all FEC stall cycles |

`*` v2 没有按修复版的 timely 分母重新导出，因此不填入不可比的旧值；旧 v2 的 timing 条目只保留其原始分母含义。
- 修复版 timing 的定义是：`lead = miss_tick - ftq_insert_tick`，`service = refill_tick - miss_tick`，要求 `lead >= service`。`ftq_insert_tick` 和 `miss_tick` 在 11 个 workload 的 predicted events 中均可用；剩余 `8.95%` 的 timing 缺失全部表现为没有匹配到 demand refill，而不是时间戳顺序非法。该部分只能标记为“timing unavailable”，不能直接判定为 trigger 不及时。Overall timely 不检查预测是否正确；Top-1 和 Top-1-or-Top-2 timely 则分别在对应正确事件上统计。
- 修复核验统计为：`refillProbeDemandTargets=26,270,018`、`refillProbeMatchedMisses=18,815,191`、`refillProbeUnmatchedTargets=7,454,827`、`refillProbeMissingMetadata=0`、`refillProbeFallbackPackets=0`。这些数值是 11 个 workload 各自最终 measurement block 的加总；其中 unmatched target 包含没有对应 pending FEC 的普通 demand fill，不能直接等同于 8.95% 的预测事件失败。
- 两张主图为：[`trigger-timeliness.png`](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/trigger-timeliness.png) 和 [`low-frequency-relation-on-recurrent-target.png`](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/low-frequency-relation-on-recurrent-target.png)。前者按每个 workload 和 `GeoMean` 给出 Top-1/Top-1-or-Top-2 accuracy、对应正确基础上的 timely rate，以及不检查正确性的 overall timely rate；后者按每个 workload 和 `GeoMean` 给出 `relation <=16` 中 target line `>=17` 的比例。原始数据见 [`trigger-prediction-summary.csv`](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/trigger-prediction-summary.csv) 和 [`low-frequency-relation-recurrent-target-summary.csv`](06_running/insight1-refill-probe-fix-v1/B1/P-FREQ-TRIGGER/analysis/low-frequency-relation-recurrent-target-summary.csv)。

### 结果判断

- B1 的 `17+` 次复现 physical line 只有 `21,047/62,409 = 33.72%`，却贡献 `98.42%` 的 event 和 `97.47%` 的 stall。B2 对应为 `36.31%`、`98.64%`、`97.79%`。当前主要成本集中在少量 recurrent physical line，而不是 one-shot line。
- B1 的 stall 归因按当前实现 cause 为：`btb_target_miss` `62.60%`、`last_taken` `22.92%`、`resteer` `8.07%`、`direction_mispredict` `6.41%`。这只是当前 monitor 规则的分类，不是动态路径因果证明。
- B1 低频 `trigger-target` relation（relation frequency `<=16`）共 `125,944` 条；其中 `59,753` 条的 target physical line frequency 为 `>=17`，pooled `All` 为 `47.44%`，11-workload `GeoMean` 为 `50.30%`。这个现象支持继续研究 trigger/key 粒度，但不能直接命名为 trigger 误归因。
- B2 active PDIP measurement 累计 `trainingEvents=1,119,663`、`pfIssued=574,232,897`、`tableLookups=1,610,371,774`、`tableInsertions=12,499`、`tableReplacements=2,569`。`pfUseful=0`、`pfLate=0` 仍不足以判断 PDIP 是否有效，因为当前计数没有完整的 issue -> arrival -> demand 生命周期。
- B2 的 [`figure5-active-training-coverage.png`](06_running/insight1-matrix-v1/B2/A-25P-COVERAGE/analysis/figure5-active-training-coverage.png) 也已改为百分比，所有柱子的分母均为全部 FEC stall；`17+` line 占 `97.79%` observed stall、`71.43%` eligible stall、`17.82%` sampled stall 和 `17.34%` trained stall。该图表示覆盖范围，不是预取收益。
- 研究含义：B2 与 Insight 1 的 trigger 研究存在明显重叠，不能作为独立的 Insight 2。建议将 Insight 2 降级为“resource-constrained learnability/coverage baseline”，只有在 FPST 定义和 T1 replay 通过后，才研究 pattern generalization、replacement 和 cost-aware training。

### 11 个正式 workload 的边界检查

下面的表按正式 `quick-points.csv` 的 11 个 workload 展开。B1 的 `17+ stall` 是该 workload 内由复现至少 17 次的 physical line 贡献的 stall 比例；`dominant cause` 后的百分比按 stall cycles 计算。B2 的两个百分比都以该 workload 的 eligible events 为分母。`dominant cause` 仍是 monitor 的分类，不是路径因果标签。

| workload | B1 FEC events | B1 stall cycles | B1 17+ stall | B1 dominant cause | B2 sampled/eligible | B2 trained/eligible |
|---|---:|---:|---:|---|---:|---:|
| `benchbase-noop` | 882,212 | 17.759M | 99.19% | btb_target_miss 79.3% | 24.95% | 24.10% |
| `benchbase-sibench` | 1,488,335 | 16.171M | 99.79% | btb_target_miss 57.3% | 24.96% | 23.98% |
| `benchbase-smallbank` | 1,533,425 | 20.167M | 99.47% | btb_target_miss 65.6% | 24.94% | 24.03% |
| `benchbase-tatp` | 1,447,788 | 17.187M | 98.50% | btb_target_miss 60.9% | 24.96% | 24.35% |
| `benchbase-tpcc2.no_security_features` | 146,764 | 2.334M | 53.53% | btb_target_miss 54.9% | 24.68% | 23.84% |
| `benchbase-twitter` | 1,360,731 | 14.709M | 99.39% | btb_target_miss 61.7% | 24.96% | 24.02% |
| `benchbase-voter` | 1,412,179 | 16.244M | 99.58% | btb_target_miss 60.8% | 24.97% | 23.82% |
| `benchbase-ycsb` | 1,237,716 | 13.378M | 99.56% | btb_target_miss 59.4% | 24.97% | 24.03% |
| `kafka.final` | 135,789 | 2.102M | 59.93% | btb_target_miss 41.3% | 24.90% | 24.11% |
| `tomcat.dacapo-new` | 182,856 | 1.981M | 88.55% | last_taken 53.1% | 24.76% | 23.90% |
| `verilator` | 260,073 | 3.132M | 91.97% | btb_target_miss 59.7% | 24.68% | 23.45% |

这张表改变了结果的解释方式：总体加权的 `17+` stall 占比是 `97.47%`，但按 11 个 workload 等权平均是 `89.95%`，范围为 `53.53%~99.79%`。因此可以稳健地说“总成本主要由 recurrent physical line 贡献，且这一现象在大多数 workload 中成立”，不能说“所有 workload 都由同一种 recurrent line 模式主导”。`btb_target_miss` 在 10/11 个 workload 中是最大 cause，但占比从 `41.3%` 到 `79.3%`；`tomcat.dacapo-new` 由 `last_taken` 占 `53.1%` 主导，说明 trigger 定义至少需要允许 workload/路径类型差异，不能直接把 `btb_target_miss` 固定成新 trigger。

B2 的 `sampled/eligible` 在 11 个 workload 中为 `24.68%~24.97%`，`trained/eligible` 为 `23.45%~24.35%`，说明 25% sampler 没有出现明显的 workload-specific 失真，且抽中后进入训练的比例为 `95.04%~97.57%`。现有数据更支持“训练样本已基本进入表项学习，主要未知量转移到 trigger/key、target 稳定性、replacement 和时序 outcome”，而不是继续把 sampling probability 作为 Insight 1 的核心问题。

这里的 11 个 workload 是当前正式 quick workload 套件的完整范围，不是足以支持总体统计推断的随机样本；没有据此计算显著性或宣称跨程序普遍规律。后续论文结果应同时报告 workload-level 数值、等权 workload 汇总和事件/ stall 加权汇总，并明确 B1 与 B2 是两次独立运行，不能逐事件配对。当前数据支持提出 FPST 的候选定义，但仍不能证明因果性、在线 lead time 或预取收益；这些必须由 T1 的 dynamic-path capture/replay 验证。

## 进行中：PDIP current usefulness feedback 100% training（10/11，smallbank timeout）

实验名：`pdip-nru-usefulness-gated-100-v1`，目录：`06_running/pdip-nru-usefulness-gated-100-v1/`。配置为当前 `source-relative-targets`、NRU replacement、当前 usefulness feedback 和 100% training；对照为已完成的 25% training 版本。使用 11 个 quick SimPoint、10M warmup + 100M measurement、最多 16 并发。完成标准是每个 workload 的 `gem5.log` 含 `end of SimPoint interval`，且 `stats.txt` 非空。

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets-nru-usefulness-gated-100 \
  --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-nru-usefulness-gated-100-v1
```

当前门禁为 `10/11`：10 个 `gem5.log` 含 `end of SimPoint interval`，
`benchbase-smallbank/simpoint-1` 只有 `end of warmup, starting to simulate SimPoint`，
没有完成标志；因此十项结果只能作为 partial 分析，不能作为完整 11-workload 结论。
已有十项的逐 workload 结果见 [`ten-workload-comparison-per-workload.csv`](06_running/pdip-nru-usefulness-gated-100-v1/ten-workload-comparison-per-workload.csv)、
汇总见 [`ten-workload-comparison-summary.csv`](06_running/pdip-nru-usefulness-gated-100-v1/ten-workload-comparison-summary.csv)
和 [`ten-workload-comparison.png`](06_running/pdip-nru-usefulness-gated-100-v1/ten-workload-comparison.png)：
相对 matched bare PDIP，十项 IPC GeoMean 为 `0.995095x`，FEC stall GeoMean 为
`0.969132x`；translation requests `461,421,286`，success `451,335,265`，failures
`10,086,019`，victim evictions `158,810`。这些数值不含 smallbank，待其补跑后再更新完整汇总。

更新时间：2026-09-24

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

## 已完成：FDIP 物理 FEC-line 相邻发生间隔

输出目录：[`03_diagnostics/fdip-fec-line-gap-v1/`](03_diagnostics/fdip-fec-line-gap-v1/)。运行命令为：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --fec-monitor --jobs 16 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/fdip-fec-line-gap-v1

find results/prefetch_reproduction/fdip-fec-line-gap-v1 -name gem5.log -print0 \
  | xargs -0 -r rg -l 'end of SimPoint interval' | wc -l
```

首次运行中 `benchbase-smallbank` 在默认 7,200 秒 timeout 处停止，随后仅补跑该 workload，使用 `--timeout 0`，没有重跑其余 10 项：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --fec-monitor --jobs 1 --timeout 0 --workload benchbase-smallbank \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/fdip-fec-line-gap-v1
```

最终 `11/11` 个 `gem5.log` 均含 `end of SimPoint interval`，`stats.txt` 非空且无
fatal/panic/assert/timeout。读取 core1 monitor 的
`fecLineRepeatPairs`、`fecLineRepeatEpochs` 和六个 epoch-gap bucket；每个 workload
均满足六个 bucket 之和等于 `fecLineRepeatPairs`。

完成后的汇总与绘图命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fdip_fec_line_gaps.py \
  --root results/prefetch_reproduction/03_diagnostics/fdip-fec-line-gap-v1 \
  --expected-workloads 11
```

该命令生成 [`fec-line-epoch-gap.csv`](03_diagnostics/fdip-fec-line-gap-v1/fec-line-epoch-gap.csv)、
[`fec-line-epoch-gap.png`](03_diagnostics/fdip-fec-line-gap-v1/fec-line-epoch-gap.png) 和 PDF。
全 workload 合计 `7,638,090` 个相邻重复 line pair，平均 epoch gap 为 `58.992`。
其中 same-epoch `0.981%`、after-1 `3.766%`、after-2--3 `5.537%`、after-4--7
`42.889%`、after-8--15 `17.518%`、after-16+ `29.310%`。这是 FDIP 原始
physical-line recurrence 观察，不是 `(trigger,target)` relation recurrence，也不证明
预取收益或 replacement 因果。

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
3. 对 FEC line 两次出现间隔的结论，使用已完成的
   `03_diagnostics/fdip-fec-line-gap-v1/fec-line-epoch-gap.csv/.png/.pdf`；不要复用
   PDIP compact-gap 图。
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
## 已完成：PDIP target demand-use 窗口内外 FDIP 质量统计

实验名：`pdip-fdip-window-demand-v3`，正式输出目录为
[`03_diagnostics/pdip-fdip-window-demand-v3/`](03_diagnostics/pdip-fdip-window-demand-v3/)。目的：在同一次
FDIP+PDIP 运行中，以 PDIP predictor hit 打开窗口，以该 hit 绑定的首个 PDIP target
被 demand 访问结束窗口，比较窗口内外 FDIP 的 issued、useful、late、unused、
dropped、unresolved、accuracy 和 timely rate。若 target 被取消、丢弃或填充后驱逐，
窗口也关闭以保持生命周期闭合。计数器位于配置识别出的活动 L1I 的
`prefetchers0`（FDIP）和 `prefetchers1`（PDIP）；解析器读取 `stats.txt` 最后一个完整
统计块，并从连接到 processor icache port 的 L1I 中按 FDIP issued 和 PDIP predictor
activity 选活动 cache；11 项均为 `l1icaches1` / `cores1`。

accuracy 为 `useful/issued`；timely rate 为“预取行被 demand 命中且之前没有 demand
miss”除以 issued；resolved accuracy 为 `useful/(useful+unused+dropped)`。late 是
demand miss 先于 FDIP fill 的事件，可与最终 unused 重叠。unresolved 是 measurement
结束仍在途或已填入但未发生 demand use/eviction 的请求，不进入 resolved accuracy。
对每一侧检查 `useful + unused + dropped + unresolved == issued`。fill 归因查看 MSHR 本
次实际 serviceable targets，避免仅按 response packet requestor ID 漏掉合并请求；同一
物理行的多请求逐条保存，不互相覆盖。

实现已完成：`Base` 提供 demand outcome hook，`Multi` 向 children 传递共享 PDIP window
tracker，FDIP 跟踪每条 issued request 的 fill/use/late/eviction/drop 生命周期，PDIP 为
每个 predictor hit 分配 token，并将 token 从 pending request 传递到 issued/resident
line，在 demand 访问 target 时关闭。同一物理行保留多个 token，drop 通过请求身份
只关闭对应 token。窗口守恒统计为 `pdipWindowHits`、
`pdipWindowsClosed` 和 `pdipWindowsUnclosed`。

旧的 `pdip-fdip-window-v1` 使用“target 发出即关闭”的短窗口定义。
[`pdip-fdip-window-demand-v2/`](03_diagnostics/pdip-fdip-window-demand-v2/) 虽然
11/11 完成，但对同一物理行仅保存一个窗口 token，后续 PDIP 发往该行会覆盖旧
token；其窗口外仅 2,239 个 FDIP issued、未闭合窗口 218,238 个，因此该结果
**归因失效，不用于结论**。v1/v2 的原始文件均保留。

修复后的功能 smoke：[`pdip-fdip-window-demand-smoke-v5/`](05_smoke_setup/pdip-fdip-window-demand-smoke-v5/)，
benchbase-noop，100K warmup + 500K measurement，已完成 `1/1` 且 `gem5.log` 含
`end of SimPoint interval`。FDIP issued 为窗口内 `78,877`、窗口外 `6,103`，
accuracy/timely rate 为 `0.209846/0.129445`，PDIP hits/closed/unclosed 为
`57,476/57,475/1`；两侧 outcome 守恒。修复前同配置 smoke 的窗口外 issued 仅
`439`，未闭合窗口 `77`。这只验证 token 生命周期和计数，不作为正式 workload 结论。

v3 正式实验采用 11 个 baseline quick-point、PDIP baseline、8192-entry BTB、
10M warmup + 100M measurement。完成判据为每项 `gem5.log` 含
`end of SimPoint interval` 且 `stats.txt` 非空；随后分析活动 L1I 的 FDIP 计数，
检查每项窗口内外 `useful + unused + dropped + unresolved == issued`，并生成
逐 workload CSV、PNG、PDF。由于窗口可以重叠，完成后必须先检查窗口外 FDIP
issued 样本量，再评价窗口内外准确率；timely useful 与 useful 相同时，late 仍需
单独解释。

正式实验命令（11 个 baseline quick-point workload/SimPoint，PDIP baseline，8192-entry
BTB，10M warmup + 100M measurement，16 并发）：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip --jobs 16 --timeout 12000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/pdip-fdip-window-demand-v3
```

完成检查：

```bash
find results/prefetch_reproduction/03_diagnostics/pdip-fdip-window-demand-v3 \
  -path '*/pdip/simpoint-*/gem5.log' -print0 | \
  xargs -0 -r rg -l 'end of SimPoint interval' | wc -l
```

分析与 PNG/PDF 图：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fdip_pdip_window.py \
  results/prefetch_reproduction/03_diagnostics/pdip-fdip-window-demand-v3 \
  --csv results/prefetch_reproduction/03_diagnostics/pdip-fdip-window-demand-v3/fdip-pdip-window.csv \
  --expected-workloads 11
```

最终 `11/11` 个 workload 通过完成门禁，逐 workload 的窗口内外
`useful + unused + dropped + unresolved == issued`，最大绝对 balance delta 为 0。
合计 FDIP issued 为窗口内 `130,107,389`、窗口外 `3,883,002`，即 `97.102%` 位于
PDIP-hit 窗口内；窗口内/外 useful 分别为 `50,053,148` 和 `1,340,312`，对应
加权 accuracy `38.471%` 和 `34.517%`。窗口内/外 timely useful 与 useful 完全相同，
因此该实现的 timely rate 在这组数据中没有增加区分信息；late 仍分别有
`9,905,736` 和 `237,849`，unused 分别为 `48,740,310` 和 `1,599,706`，dropped
分别为 `31,311,426` 和 `942,902`。PDIP hit/window closed/unclosed 合计为
`414,497,656 / 414,497,638 / 18`。

产物：[`fdip-pdip-window.csv`](03_diagnostics/pdip-fdip-window-demand-v3/fdip-pdip-window.csv)、
[`fdip-pdip-window.png`](03_diagnostics/pdip-fdip-window-demand-v3/fdip-pdip-window.png) 和 PDF。
该实验只说明 PDIP-hit 窗口与 FDIP outcome 的相关分布；窗口由 predictor hit 定义，
不能作为 PDIP 带来 IPC/FEC 收益的因果证明，且 18 个未闭合窗口不纳入 resolved accuracy。

### 当前可用诊断：`pdip-fdip-window-demand-formal-v4-20261004-143100`

v4 使用同一套已验证 instrumentation 和 11 个 quick SimPoint。`benchbase-smallbank`
在 12,000 秒超时；其后续 retry 按用户要求于 `2026-10-04T21:18:03+08:00`
手动停止，未出现完成标记。因此 v4 保持 **rejected/incomplete**，本节只分析已经同时满足
`gem5.log` 含 `end of SimPoint interval`、`stats.txt` 非空的 **10/11** workload；smallbank
及 retry 的 partial `stats.txt` 均排除，不发布 11-workload aggregate。

离线分析产物：[`10-workload CSV`](06_running/pdip-fdip-window-demand-formal-v4-20261004-143100/fdip-pdip-window-10.csv)、
[`PNG`](06_running/pdip-fdip-window-demand-formal-v4-20261004-143100/fdip-pdip-window-10.png)、
[`PDF`](06_running/pdip-fdip-window-demand-formal-v4-20261004-143100/fdip-pdip-window-10.pdf)。

10 个已完成 workload 的 FDIP 结果如下。`accuracy` 为 `useful/issued`；当前实现中每个
workload 的 `timely rate` 都与 accuracy 相同，因此表中以 accuracy 代表两者；`delta` 为
窗口内减窗口外的百分点。

| workload | window issued | outside issued | window accuracy/timely | outside accuracy/timely | delta |
|---|---:|---:|---:|---:|---:|
| benchbase-noop | 16,169,153 | 458,343 | 23.166% | 16.337% | +6.829 pp |
| benchbase-sibench | 20,934,063 | 503,746 | 39.646% | 32.910% | +6.737 pp |
| benchbase-tatp | 20,926,479 | 661,796 | 34.362% | 23.255% | +11.108 pp |
| benchbase-tpcc2.no_security_features | 2,706,815 | 53,541 | 29.085% | 23.210% | +5.874 pp |
| benchbase-twitter | 9,114,999 | 169,493 | 45.911% | 33.866% | +12.045 pp |
| benchbase-voter | 8,772,761 | 125,855 | 44.530% | 29.966% | +14.564 pp |
| benchbase-ycsb | 9,453,747 | 151,910 | 44.813% | 36.130% | +8.683 pp |
| kafka.final | 3,619,210 | 83,950 | 51.358% | 45.626% | +5.732 pp |
| tomcat.dacapo-new | 2,356,577 | 86,396 | 53.691% | 47.095% | +6.596 pp |
| verilator | 11,675,327 | 943,193 | 58.769% | 63.468% | -4.698 pp |

按原始请求数加总，窗口内为 `105,729,131 issued / 42,336,793 useful`，accuracy 和
timely rate 均为 **40.043%**；窗口外为 `3,238,223 / 1,234,600`，均为 **38.126%**。
窗口内相对窗口外高 **1.917 个百分点**；排除 unresolved 后的 resolved accuracy 为
**40.043% vs 38.127%**，结论几乎相同。窗口内 issued 占两类总请求 **97.028%**，所以
加权 aggregate 主要由窗口内样本决定；窗口外仍有 3.24M 个请求，样本量不是零。

原始 outcome 计数也闭合：窗口内 `unused=38,174,537`、`dropped=25,215,868`、
`unresolved=1,933`，窗口外分别为 `1,185,423`、`818,086`、`114`，两侧每个 workload
均满足 `issued = useful + unused + dropped + unresolved`。`late` 是重叠诊断标签，窗口内
为 `7,823,079`、窗口外为 `180,878`，不能与上述 outcome 再相加。

因此，现有 10 个 workload 支持的观察是：PDIP hit→首个 target demand-use 窗口内，FDIP
准确率没有大幅下降，aggregate 反而略高，9/10 workload 为正差值；`verilator` 是唯一反例。
这不能证明 PDIP hit 导致控制流改变，也不能证明窗口内 FDIP 预取带来性能收益。当前 timely
定义为“use 前没有 demand miss”，而本批数据中 timely useful 与 useful 完全相同；若要让
及时性区分“命中但来晚”和“及时命中”，需要后续运行产生可观察的 late-use 样本或增加更细的
需求/填充时间戳统计。

可复现的离线命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fdip_pdip_window.py \
  results/prefetch_reproduction/06_running/pdip-fdip-window-demand-formal-v4-20261004-143100 \
  --csv results/prefetch_reproduction/06_running/pdip-fdip-window-demand-formal-v4-20261004-143100/fdip-pdip-window-10.csv \
  --plot-prefix results/prefetch_reproduction/06_running/pdip-fdip-window-demand-formal-v4-20261004-143100/fdip-pdip-window-10 \
  --expected-workloads 10
```

## 已完成：FEC call/return control-region attribution v1

实验名：`fec-call-region-v1`。类别：`06_running`。目的：在 FDIP + monitor-only
PDIP 的正式 quick SimPoint 运行中，按动态提交的 call/return 栈状态归类 FEC，区分
`before_first_call`、`call_to_return`、`return_to_next_call` 和 `unknown`，同时统计
FEC event 数与 decode stall cycles。归类快照取第一次 decode starvation；trigger cause
和 branch type 作为独立字段保留，不能替代调用区间。

输出目录：[`06_running/fec-call-region-v1/formal-v2/`](06_running/fec-call-region-v1/formal-v2/)。旧的
`formal/` 目录是字段扩展前被中断的运行，不纳入正式统计。
范围为 `01_baseline/eval-pdip-baseline/quick-points.csv` 选出的 11 个 workload/SimPoint，
10M warmup + 100M measurement，8192-entry BTB，`build/X86/gem5.fast`，16 并发，开启
PDIP debug SQLite。正式启动命令：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip-monitor \
  --pdip-profile baseline --pdip-debug-db --jobs 16 --timeout 24000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v2
```

每个 workload 的完成条件是对应 `gem5.log` 含 `end of SimPoint interval`、`stats.txt`
非空、无 fatal/panic/assert/timeout，且 `pdip-debug.sqlite.core1` 非空并通过
`PRAGMA integrity_check`。分析脚本从活动 core1 monitor 的 SQLite 与 stats 最后完整块
读取 event/cycle/commit 计数，检查 region accounting 闭合，并生成：

```bash
python3 util/prefetch_reproduction/analyze_fec_control_region.py \
  --root results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v2 \
  --output-dir results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v2/analysis \
  --core 1
```

正式结果已达到 `11/11`：所有 `gem5.log` 含 `end of SimPoint interval`，`stats.txt`
非空，core1 SQLite 非空且通过完整性检查，未发现 fatal/panic/assert/timeout。总 FEC 为
`7,692,954 events`、`96,544,197 decode stall cycles`。其中 `call_to_return` 为
`7,544,433 events`、`94,222,974 cycles`，分别占 `98.069%` 和 `97.596%`；逐 workload
stall-share 的 GeoMean 为 `96.974%`，event-share 的 GeoMean 为 `97.322%`。

`call_to_return` 的 trigger cause 交叉统计如下：`btb_target_miss` 为 `4,079,751`
events/`56,383,974` cycles（该区间 stall cycles 的 `59.841%`），`last_taken` 为
`2,237,048`/`23,727,030`（`25.182%`），`resteer` 为 `706,014`/`8,310,706`
（`8.820%`），`direction_mispredict` 为 `521,620`/`5,801,264`（`6.157%`）。单事件
stall 长度中，`11--50 cycles` 占 `51.797%` events 和 `70.544%` cycles；`51 cycles`
以上只占 `2.518%` events，但贡献 `15.306%` cycles。

逐 workload 的 `call_to_return` event/stall share 和 stall 密度为：

| workload | event share | stall share | stall cycles / 1K commits |
|---|---:|---:|---:|
| benchbase-noop | 99.995% | 99.997% | 94.327 |
| benchbase-sibench | 99.847% | 99.826% | 80.462 |
| benchbase-smallbank | 95.509% | 93.865% | 98.272 |
| benchbase-tatp | 99.994% | 99.994% | 86.887 |
| benchbase-tpcc2 | 87.362% | 89.970% | 16.686 |
| benchbase-twitter | 94.571% | 91.822% | 27.542 |
| benchbase-voter | 97.397% | 97.093% | 33.619 |
| benchbase-ycsb | 97.450% | 96.333% | 24.834 |
| kafka | 99.490% | 99.144% | 11.324 |
| tomcat | 99.865% | 99.683% | 8.247 |
| verilator | 99.861% | 99.683% | 18.754 |

`call_to_return` 的 call→首次 decode stall 指令距离为 `0--10`、`11--100`、
`101--1000`、`1001--10000`、`10001+` 五档，event 数分别为 `1,486,355`、
`2,470,038`、`1,413,268`、`932,817`、`1,241,955`。因此 `52.44%` 的 event 在 call
后 100 条提交指令内发生，剩余 `47.56%` 位于更远的函数体位置；这支持“函数调用区间相关”，
但不支持“call 指令本身导致 L1-I miss”。

为获得更细的 breakdown，基于同一份逐事件 CSV 新增了流式分析（不重新运行 gem5）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_call_distance.py \
  --events results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v2/analysis/fec-control-region-events.csv \
  --output-dir results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v2/analysis/fec-call-distance
```

细分结果的分母仍是 `call_to_return` 的 `7,544,433 events` 和 `94,222,974 stall
cycles`，且指令距离、周期距离两套 bin 都分别闭合到 100%：

| call→首次 stall 的提交指令距离 | FEC events | event share | stall cycles | stall share |
|---|---:|---:|---:|---:|
| 0 | 983,935 | 13.042% | 7,588,525 | 8.054% |
| 1--10 | 502,420 | 6.659% | 6,229,145 | 6.611% |
| 11--50 | 1,687,741 | 22.371% | 22,398,665 | 23.772% |
| 51--100 | 782,297 | 10.369% | 9,878,367 | 10.484% |
| 101--1000 | 1,413,268 | 18.733% | 19,278,423 | 20.460% |
| 1001--10000 | 932,817 | 12.364% | 12,447,451 | 13.211% |
| 10001+ | 1,241,955 | 16.462% | 16,402,398 | 17.408% |

因此 `0--100` 条提交指令内为 `52.441% events / 48.921% stall cycles`，而 `10001+`
条仍有 `16.462% events / 17.408% stall cycles`。按首次 stall 的周期距离，`0--10`
cycles 为 `10.927% events / 8.785% stall cycles`，`101--250` cycles 为
`12.680% / 13.296%`，`10001+` cycles 为 `16.535% / 18.118%`。这说明部分事件
紧跟 call 发生，但也有显著比例是在函数体执行较深处才首次产生 decode starvation。

同时生成 cause/workload 交叉表。按 trigger cause，`btb_target_miss` 占该区间
`59.841%` stall cycles，其中 `0--100` 条指令内的比例为 `57.797%`；`last_taken`、
`resteer`、`direction_mispredict` 的对应比例分别为 `40.285%`、`26.093%`、`30.676%`。
这些 cause 是触发上下文，不能单独证明 call 或 branch 指令直接造成 L1-I cache miss。

`return_to_next_call` 为 `75,822 events`/`1,108,740 cycles`，`unknown` 为
`72,698`/`1,212,465`；`before_first_call` 只有 1 个 event。smallbank 的 unknown
为 `57,596 events`/`1,025,704 cycles`，tpcc2 为 `13,570`/`160,765`，这两个 workload
需要优先检查 syscall/异常控制流和 unmatched return。`stall_cycles_per_1k_commits`
用于区分执行时间长短，不能据此把控制流区间归因成 L1-I cache 根因；cause 也只是 trigger
上下文，不是 L1-I、prefetch 或 memory hierarchy 的物理根因。

逐事件结果和图表：
[`fec-control-region-events.csv`](06_running/fec-call-region-v1/formal-v2/analysis/fec-control-region-events.csv)、
[`fec-control-region-by-workload.csv`](06_running/fec-call-region-v1/formal-v2/analysis/fec-control-region-by-workload.csv)、
[`fec-control-region-by-cause.csv`](06_running/fec-call-region-v1/formal-v2/analysis/fec-control-region-by-cause.csv)、
[`fec-control-region-stall-cycles.png`](06_running/fec-call-region-v1/formal-v2/analysis/fec-control-region-stall-cycles.png)、
[`fec-control-region-stall-cycles.pdf`](06_running/fec-call-region-v1/formal-v2/analysis/fec-control-region-stall-cycles.pdf)。

Call 距离 breakdown 产物：
[`fec-call-distance-summary.csv`](06_running/fec-call-region-v1/formal-v2/analysis/fec-call-distance/fec-call-distance-summary.csv)、
[`fec-call-distance-by-cause.csv`](06_running/fec-call-region-v1/formal-v2/analysis/fec-call-distance/fec-call-distance-by-cause.csv)、
[`fec-call-distance-by-workload.csv`](06_running/fec-call-region-v1/formal-v2/analysis/fec-call-distance/fec-call-distance-by-workload.csv)、
[`fec-call-distance-breakdown.png`](06_running/fec-call-region-v1/formal-v2/analysis/fec-call-distance/fec-call-distance-breakdown.png)、
[`fec-call-distance-breakdown.pdf`](06_running/fec-call-region-v1/formal-v2/analysis/fec-call-distance/fec-call-distance-breakdown.pdf)。

## 已完成：FEC 动态函数体长度与 stall 相对位置 formal-v3

实验名：`fec-call-region-v1/function-body-formal-v3`。类别：`06_running`。目的：
在嵌套和递归调用下，以每次动态 call 的 frame ID 匹配 return，记录 inclusive
函数体长度、扣除直接子 frame 后的 exclusive 函数体长度，以及首次 decode stall
距 call 的两种提交指令距离。未匹配 return 和测量结束时仍打开的 frame 单独记录，
不纳入可归一化函数体比例。沿用 FDIP + monitor-only PDIP、8192-entry BTB、
10M warmup + 100M measurement 和 11 个 quick SimPoint；每个任务超时 24000 秒，
最多 16 个并发任务，使用重新编译的 `build/X86/gem5.fast`。

输出目录：[`06_running/fec-call-region-v1/formal-v3/`](06_running/fec-call-region-v1/formal-v3/)。
旧 `formal-v2` 数据没有动态函数体长度，不能用于本次比例结论。独立 smoke
[`function-body-smoke-v2/`](06_running/fec-call-region-v1/function-body-smoke-v2/)
已完成 smoke 的 inclusive/exclusive 父子守恒检查通过，stall-cycle accounting 闭合。

启动命令（从 `/data1/GB/gem5` 执行）：

```bash
python3 util/prefetch_reproduction/run_prefetchers.py \
  --checkpoint-kind simpoint --config pdip-monitor \
  --pdip-profile baseline --pdip-debug-db --jobs 16 --timeout 24000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv \
  --out results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v3
```

完成门禁已通过：11/11 个 `gem5.log` 含 `end of SimPoint interval`，各自 `stats.txt`
和 core1 的 `pdip-debug.sqlite` 非空，日志无 fatal/panic/assert/timeout，
SQLite `PRAGMA integrity_check=ok`，数据库 stall-cycle 总数与 stats 闭合，
已完成 frame 的 inclusive/exclusive 长度满足父子守恒。检查完成标记的命令：

```bash
find results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v3 \
  -path '*/pdip-monitor/simpoint-*/gem5.log' -print0 | \
  xargs -0 -r rg -l 'end of SimPoint interval' | wc -l
```

分析和绘图命令：

```bash
python3 util/prefetch_reproduction/analyze_fec_control_region.py \
  --root results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v3 \
  --output-dir results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v3/analysis \
  --core 1
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_function_body.py \
  --events results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v3/analysis/fec-control-region-events.csv \
  --output-dir results/prefetch_reproduction/06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body
```

上述脚本从 core1 monitor 的 SQLite `passive_fec_events` 和
`passive_call_frames`、以及 `stats.txt` 最后完整测量块读取数据；原始记录用于审计，
本节只展示 stall-cycle share、提交距离和动态函数体长度。

正式结果为 `11/11` workload，FEC stall 总计 `96,544,197 cycles`。
`call_to_return` 为 `94,222,974 cycles`，占 `97.596%`；逐 workload GeoMean 为
`96.974%`。其余区间为 `return_to_next_call` `1,108,740 cycles`（`1.148%`）、
`unknown` `1,212,465 cycles`（`1.256%`）和 `before_first_call` `18 cycles`。
这些是动态控制流区间相关性，不等价于 call 或 return 指令直接造成 L1-I miss。

每个 workload 的 `call_to_return` 结果如下；`stall/1K` 是该区间 stall cycles
除以该 workload 的 committed instructions 后乘 1000，call/return/unmatched 是
动态调用栈计数：

| workload | stall cycles | stall share | stall/1K | calls | returns | unmatched returns |
|---|---:|---:|---:|---:|---:|---:|
| benchbase-noop | 17,758,189 | 99.997% | 94.327 | 2,763,684 | 2,761,000 | 23 |
| benchbase-sibench | 16,142,644 | 99.826% | 80.462 | 3,501,002 | 3,500,997 | 28 |
| benchbase-smallbank | 19,148,779 | 93.865% | 98.272 | 3,446,104 | 3,465,412 | 19,319 |
| benchbase-tatp | 17,185,704 | 99.994% | 86.887 | 3,305,197 | 3,304,646 | 58 |
| benchbase-tpcc2.no_security_features | 1,949,688 | 89.970% | 16.686 | 1,361,914 | 1,425,646 | 63,732 |
| benchbase-twitter | 4,955,446 | 91.822% | 27.542 | 2,465,136 | 2,465,130 | 1 |
| benchbase-voter | 5,968,023 | 97.093% | 33.619 | 2,429,558 | 2,446,798 | 17,240 |
| benchbase-ycsb | 4,468,846 | 96.333% | 24.834 | 2,470,446 | 2,470,434 | 0 |
| kafka.final | 2,074,760 | 99.144% | 11.324 | 1,748,889 | 1,748,994 | 116 |
| tomcat.dacapo-new | 1,449,266 | 99.683% | 8.247 | 1,540,014 | 1,539,970 | 37 |
| verilator | 3,121,629 | 99.683% | 18.754 | 124,305 | 124,305 | 3 |

函数体长度只对已经匹配 return 的 frame 做归一化，覆盖 `93,986,103` stall cycles；
仍未返回的 frame 对应 `236,871` stall cycles，单独列在 coverage CSV。inclusive 定义为
`return_commit_inst - call_commit_inst`，包含嵌套子调用；exclusive 在此基础上扣除
直接子 frame 的 call 指令和 inclusive 指令。inclusive 的 stall-cycle share
在 `0%/0--10%/10--25%/25--50%/50--75%/75--100%` 分别为
`8.060%/34.678%/11.938%/11.813%/10.904%/30.667%`；exclusive 分别为
`8.060%/14.814%/14.663%/26.990%/27.262%/16.271%`。11-workload GeoMean
的 `0--10%` stall-cycle share 为 inclusive `32.348%`、exclusive `15.011%`。
这说明嵌套调用会显著改变 stall 在当前 frame 函数体中的相对位置，不能只用
inclusive 长度代替 exclusive 长度。

匹配 frame 共 `25,152,775` 个，未匹配 frame `3,474` 个；11 个 workload 的
inclusive/exclusive 父子守恒错误数均为 0。按 `call_target` 聚合的动态函数体长度
在 `fec-function-length-by-target.csv` 中给出每个 workload/target 的调用次数、
inclusive/exclusive mean、min 和 max；这是一组动态调用样本统计，不是静态符号表。

逐 workload 的动态函数体平均指令数如下；inclusive 和 exclusive 的差异直接体现
嵌套调用的影响：

| workload | inclusive mean instructions | exclusive mean instructions |
|---|---:|---:|
| benchbase-noop | 1,805.53 | 67.08 |
| benchbase-sibench | 1,605.18 | 56.30 |
| benchbase-smallbank | 1,397.14 | 55.55 |
| benchbase-tatp | 1,602.65 | 58.69 |
| tpcc2 | 1,841.02 | 84.80 |
| twitter | 787.59 | 72.01 |
| voter | 1,045.14 | 72.08 |
| ycsb | 786.38 | 71.86 |
| kafka | 1,220.96 | 101.09 |
| tomcat | 990.49 | 110.55 |
| verilator | 4,091.94 | 1,338.04 |
| **GeoMean** | **1,392.82** | **95.20** |

正式 CSV 和图表：
[`fec-control-region-summary.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-control-region-summary.csv)、
[`fec-control-region-by-workload.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-control-region-by-workload.csv)、
[`fec-control-region-by-cause.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-control-region-by-cause.csv)、
[`fec-control-region-stall-cycles.png`](06_running/fec-call-region-v1/formal-v3/analysis/fec-control-region-stall-cycles.png)、
[`fec-control-region-stall-cycles.pdf`](06_running/fec-call-region-v1/formal-v3/analysis/fec-control-region-stall-cycles.pdf)。

函数体结果（本节不展示 event share）：
[`fec-function-body-coverage.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-body-coverage.csv)、
[`fec-function-frame-length-by-workload.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-frame-length-by-workload.csv)、
[`fec-function-frame-length-geomean.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-frame-length-geomean.csv)、
[`fec-function-frame-length-stats.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-frame-length-stats.csv)、
[`fec-function-length-by-target.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-length-by-target.csv)。

动态指令数 breakdown：
[`fec-function-body-dynamic-instructions.png`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-body-dynamic-instructions.png)、
[`fec-function-body-dynamic-instructions.pdf`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-body-dynamic-instructions.pdf)。

函数体 stall-cycle breakdown：
[`fec-function-body-stall-cycles.png`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-body-stall-cycles.png)、
[`fec-function-body-stall-cycles.pdf`](06_running/fec-call-region-v1/formal-v3/analysis/fec-function-body/fec-function-body-stall-cycles.pdf)。
图中的 GeoMean breakdown 栏将各 bin 的逐 workload 几何平均归一化到 100% 以便显示，
未归一化的几何平均值保留在 `fec-function-frame-length-geomean.csv`。

formal-v3 的 call 距离 breakdown 只报告 stall-cycle share：指令距离 `0--100`
占 `48.921%`，`0--500` 占 `66.191%`，`10001+` 占 `17.408%`；周期距离
`0--100` 占 `36.602%`，`0--500` 占 `58.260%`，`10001+` 占 `18.118%`。
这些数字说明部分 stall 紧随 call，但相当比例发生在较深的函数体位置。

在同一批 `call_to_return` event 上进一步使用不重叠的提交指令距离区间
`0--10`、`11--30`、`31--60`、`61--100` 和 `101+`。这里的距离是从已提交
call 到该 FEC 第一次观察到 decode stall 的 committed-instruction 数，分母是
该区间的全部 `94,222,974` stall cycles，不重复统计 event：

| call 到首次 stall 的提交指令距离 | stall cycles | stall-cycle share |
|---|---:|---:|
| `0--10` | 13,817,670 | 14.665% |
| `11--30` | 15,831,461 | 16.802% |
| `31--60` | 8,865,223 | 9.409% |
| `61--100` | 7,580,348 | 8.045% |
| `101+` | 48,128,272 | 51.079% |
| **合计** | **94,222,974** | **100.000%** |

因此 `0--100` 合计为 `48.921%`，`101+` 为 `51.079%`。这比原来的
`0--100` 单一 bin 能更清楚地区分 call 后早期、中段和函数体较深处的 stall；其中
`101+` 仍是最大部分，不能把该结果表述为 stall 主要集中在 call 的前 100 条指令内。

逐 workload 的 stall-cycle share 如下：

| workload | `0--10` | `11--30` | `31--60` | `61--100` | `101+` |
|---|---:|---:|---:|---:|---:|
| benchbase-noop | 19.873% | 18.812% | 10.207% | 7.113% | 43.995% |
| benchbase-sibench | 12.059% | 15.879% | 9.357% | 7.911% | 54.794% |
| benchbase-smallbank | 15.160% | 17.619% | 10.318% | 7.343% | 49.560% |
| benchbase-tatp | 14.015% | 16.035% | 9.912% | 7.521% | 52.517% |
| benchbase-tpcc2.no_security_features | 25.692% | 12.769% | 10.964% | 7.438% | 43.137% |
| benchbase-twitter | 13.155% | 18.385% | 5.174% | 13.027% | 50.259% |
| benchbase-voter | 14.144% | 23.710% | 9.781% | 11.897% | 40.468% |
| benchbase-ycsb | 13.040% | 17.056% | 8.975% | 7.586% | 53.343% |
| kafka.final | 10.808% | 11.336% | 10.559% | 12.493% | 54.804% |
| tomcat.dacapo-new | 10.155% | 11.326% | 8.740% | 12.118% | 57.661% |
| verilator | 2.538% | 1.961% | 1.996% | 2.156% | 91.350% |

逐 workload share 的几何平均（先按 workload 求几何平均，再归一化到 100%）为
`12.975% / 13.986% / 8.547% / 8.539% / 55.952%`。未归一化的几何平均值保留在
`fec-call-distance-detailed-geomean.csv`；几何平均只用于比例，不用于原始 stall
cycle 数。该 breakdown 仍是 call/return 控制流位置的描述，不证明 call 指令本身、
branch 或某一种 cache/memory 机制造成了 FEC。

Call 距离产物：
[`fec-call-distance-summary.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-summary.csv)、
[`fec-call-distance-by-cause.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-by-cause.csv)、
[`fec-call-distance-by-workload.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-by-workload.csv)、
[`fec-call-distance-breakdown.png`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-breakdown.png)、
[`fec-call-distance-breakdown.pdf`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-breakdown.pdf)、
逐 workload 综合图 [`fec-call-workload-breakdown.png`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-workload-breakdown.png)、
[`fec-call-workload-breakdown.pdf`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-workload-breakdown.pdf)。

细分距离产物：
[`fec-call-distance-detailed-summary.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-detailed-summary.csv)、
[`fec-call-distance-detailed-by-workload.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-detailed-by-workload.csv)、
[`fec-call-distance-detailed-geomean.csv`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-detailed-geomean.csv)、
[`fec-call-distance-detailed-stall-cycles.png`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-detailed-stall-cycles.png)、
[`fec-call-distance-detailed-stall-cycles.pdf`](06_running/fec-call-region-v1/formal-v3/analysis/fec-call-distance/fec-call-distance-detailed-stall-cycles.pdf)。


## fec-control-line-window-v1-20261002-144930：以动态 cache line 衡量控制流目标窗口

实验输出：[原始及派生数据](06_running/fec-control-line-window-v1-20261002-144930/)。两组 matched arm 为 passive（FDIP + monitor-only PDIP）和 active（FDIP + baseline PDIP）。统一使用当前 quick-points 的 11 个 workload：verilator、kafka.final、benchbase-tpcc2.no_security_features、tomcat.dacapo-new、benchbase-ycsb、benchbase-twitter、benchbase-voter、benchbase-smallbank、benchbase-tatp、benchbase-sibench、benchbase-noop。两组同时运行，各 jobs=16，每 workload timeout=24000 秒；BTB=8192，正式 warmup=10M、measurement=100M。

binary 由 `build/X86/gem5.fast` 编译后复制到本实验 `binary/gem5.fast`，避免后续构建改变正在运行的输入；本轮 SHA256 `70656ab089b5e8ae5ffd611743f6ea42c370819fda699a3c8fe5164bbed96c20`（旧二进制及数据保留在 attempts/pre-request-lifetime-fix）。二进制和 workload/SimPoint 输入 hash 记录在 experiment.json/run-status.json。

全局窗口包括正确路径的 call 和 return；局部窗口包括其他 taken branch/直接或间接跳转，以及误预测恢复到 fall-through。正确预测也纳入。目标所在的动态 byte-line 访问段为第 1 段，沿实际正确路径推进；连续同 line 取指合并，离开后回访或控制转移重新进入同 line 算新段。hit、miss、frontend buffer reuse 均推进窗口；retry 不新增请求。一个 FTQ 可覆盖不同数量的 line，保留 FTQ ID 作辅助。N=1/2/4/8/16/32 同时分析；32 之后记录为位置 33。新全局切换替换全局窗口并清除局部窗口，新局部切换只替换局部窗口，另外记录测量边界/系统调用导致的截断。

取指阶段为真实 demand request 分配稳定 ID，把宏指令的两侧字节请求保留到 retire。提交确认字节来源属于正确路径，距离按被确认的动态 line 访问段计数，提交指令数量和提交时间不参与距离/时间门禁。目标 miss 可以早于分支提交。miss/refill/stall 的独立生命周期由真实 request 持有，FTQ 只作上下文；来源 FTQ 被 squash 后撤销其 trigger/redirect 证据，仍保留真实请求记录。每个正确路径确认的 miss 都必须产生退休结果，独立 decode 回调计数与 canonical stall 计数逐请求核对；warmup 跨界请求单列，stall 在 ROI 边界清零，不混入 ROI 请求分母。miss/refill/stall 通过同一个 request 关联；跨行指令可确认两侧 miss。FEC 的窗口归属固定为该请求第一次被正确路径使用的位置。MSHR 服务实例用 fill_id 记录，多个需求 target 可以共享 fill。buffer reuse 不记为 L1 hit。

五类为 global_only、local_only、global_and_local、outside_windows、association_unknown；outside 表示关联完整且在两窗口外，unknown 表示无法关联，两者分开。窗口归属与 L1-I/prefetch/ITLB/service_path 是交叉维度，不强制成为互斥根因。unknown 保留在所有 FEC 的分母中。主汇总 Aggregate=各 workload 分组 stall cycles 加总/全部 FEC stall cycles 加总。GeoMean 独立报告各比例和 rate，包含零值；有无效分母时记 undefined，不堆成或重新归一化为 100%。N=8 图仅作主展示，同时给完整 N 曲线。

`line_window_counts` 的 requests/hits/misses 是 measurement 中实际访问 L1-I、并被正确路径确认的唯一请求；visits 是正确路径 byte-line 访问段，含 buffer reuse。`line_window_lines` 的 requests/hits/misses 是所有实际 L1-I demand 请求，含未确认投机请求；visits 仍是正确路径访问段。`line_window_requests` 保存所有 measurement demand miss，未确认行只称 unconfirmed，不能直接称为错路径。历史从 warmup 保留；初始 measurement 的访问段片段单列 boundary。reuse_distance 是所有实际需求请求之间不同 physical line 的精确数量；resident uses 是前一次驻留期间实际需求服务次数，含投机访问。首次观测或缺历史不声称严格 cold miss。检查低使用频率→eviction→控制流回访→miss→stall 的链；窗口覆盖、eviction、ITLB miss 或 memory service 单独均不能证明上游根因。active 预取结论需实际 issue/arrival/use/eviction，passive 的机会不能充当实际 coverage。

完成门禁：每组 11/11 日志有 end of SimPoint interval，stats 非空，无 fatal/panic/assert/timeout；smoke callEntries/returnEntries 非零，66 个 core DB integrity=ok；五类 event/cycle 与 finalizedFECs/fecDecodeStallCycles 闭合，请求 hits+misses=requests，正确路径请求不超过全部实际请求，目标第 1 行与控制目标吻合，一个 demand request 不重复 finalize；所有正确路径确认 miss 与 retiredMisses 闭合，无 stall 的请求与 filteredNoDecodeStall 闭合，有 stall 的请求/独立周期逐项与 FEC event/stall 闭合；检查残留进程。完成后自动分析、出图、更新本条目并归档 03_diagnostics；不对部分正式 workload 生成 Aggregate/GeoMean。

实现与分析脚本：[分析](../../util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py)、[双 arm 流程](../../util/prefetch_reproduction/plots/03_diagnostics/run_fec_control_line_window.py)。源码快照在 source-before/，不回退此前未提交修改。

编译及语义测试（工作目录 /data1/GB/gem5）：

```bash
scons build/X86/gem5.fast -j16
python3 util/prefetch_reproduction/plots/03_diagnostics/test_fec_control_line_window.py
```

smoke 命令（100K warmup + 500K measurement，两组同时启动）：

```bash
PDIP_GEM5_BIN=results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/binary/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind simpoint --config pdip-monitor --pdip-profile baseline --pdip-debug-db --jobs 1 --timeout 24000 --warmup-insts 100000 --measurement-insts 500000 --workload benchbase-noop --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/smoke/passive
PDIP_GEM5_BIN=results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/binary/gem5.fast python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind simpoint --config pdip --pdip-profile baseline --pdip-debug-db --jobs 1 --timeout 24000 --warmup-insts 100000 --measurement-insts 500000 --workload benchbase-noop --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/smoke/active
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py --root results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/smoke --smoke
```

可控小程序覆盖同 line 目标、跨 line x86 指令、跨 page call、嵌套 call/return 和超出 L1-I 的跳转链；源码及符号在 [microbench](06_running/fec-control-line-window-v1-20261002-144930/microbench/)。使用 4KiB L1-I 强制替换，L2 预取关闭，独立于正式实验参数。小程序最初的 active 测试配置使用了 stdlib 默认 L2 prefetcher，触发旧物理 PDIP 请求的 physical-address 检查；失败日志留在 attempt1/attempt2，最终配置与正式层级一致关闭该额外 L2 预取器。

```bash
gcc -nostdlib -static -no-pie -Wl,--build-id=none -o results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/program results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/program.S
results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/binary/gem5.fast --outdir=results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/passive util/prefetch_reproduction/plots/03_diagnostics/fec_control_line_microbench.py --binary results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/program --db results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/passive/pdip-debug.sqlite
results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/binary/gem5.fast --outdir=results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/active util/prefetch_reproduction/plots/03_diagnostics/fec_control_line_microbench.py --binary results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/program --db results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/microbench/active/pdip-debug.sqlite --active
```

修复后验收：smoke 2/2、所有 6 个 core DB integrity=ok，正确路径 miss 无遗漏。passive 6,132 个确认 miss = 6,122 FEC + 10 个无 decode stall，FEC 周期 151,160；active 6,140 = 6,124 + 16，周期 150,929。两组 callEntries=13,461、returnEntries=13,483，关联 unknown=0。可控小程序 4/4 完成，独立请求 stall 与 FEC 全闭合（详见 microbench/verification.csv）。请求级 FEC 检测修复使 active 的训练输入也更完整，PDIP baseline 表结构、训练规则及参数保持原配置；新正式结果只在本轮相同二进制两 arm 间比较，不与旧遗漏版逐事件匹配。

正式两组启动（流程内部显式传入每组 jobs=16、timeout=24000、10M/100M）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/run_fec_control_line_window.py --out results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930 --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv --binary results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930/binary/gem5.fast --jobs 16
```

完成检查与 CSV/PNG/PDF 生成（两者共用分析入口；--check-only 只检查，不出图）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py --root results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930 --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv --check-only
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_control_line_window.py --root results/prefetch_reproduction/06_running/fec-control-line-window-v1-20261002-144930 --quick-points results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv
```

正式产物：

- [by-workload CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-by-workload.csv)
- [by-position CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-by-position.csv)
- [by-evidence CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-by-evidence.csv)
- [by-reuse-distance CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-by-reuse-distance.csv)
- [physical-lines CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-physical-lines.csv)
- [window-truncation CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-window-truncation.csv)
- [geomean CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-geomean.csv)
- [verification CSV](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-verification.csv)
- [N=1 breakdown PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n1.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n1.pdf)
- [N=2 breakdown PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n2.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n2.pdf)
- [N=4 breakdown PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n4.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n4.pdf)
- [N=8 breakdown PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n8.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n8.pdf)
- [N=16 breakdown PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n16.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n16.pdf)
- [N=32 breakdown PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n32.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-breakdown-n32.pdf)
- [n-coverage PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-n-coverage.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-n-coverage.pdf)
- [position-miss-rate PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-position-miss-rate.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-position-miss-rate.pdf)
- [position-stall-cycles-per-line-visit PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-position-stall-cycles-per-line-visit.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-position-stall-cycles-per-line-visit.pdf)
- [geomean PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-geomean.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-geomean.pdf)

- [evicted-reuse-distance-fec-rate PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-evicted-reuse-distance-fec-rate.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-evicted-reuse-distance-fec-rate.pdf)
- [evicted-resident-demand-uses-fec-rate PNG](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-evicted-resident-demand-uses-fec-rate.png) / [PDF](06_running/fec-control-line-window-v1-20261002-144930/fec-control-line-evicted-resident-demand-uses-fec-rate.pdf)

<!-- fec-control-line-window-v1-20261002-144930:status-start -->

状态 `2026-10-02T21:06:56.703178+08:00`：**验收或分析失败**。

查看 analysis.log 和 verification CSV；正式汇总结论尚未形成。

<!-- fec-control-line-window-v1-20261002-144930:status-end -->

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

## fec-exclusive-control-n248-v1-20261003-144148：按最近控制事件重建互斥窗口

状态：**完成，离线分析，passive/active 各 11/11 输入通过，22/22**。开始 `2026-10-03T14:41:48+08:00`，完成 `2026-10-03T14:54:25.543423+08:00`。输出 [实验记录](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/EXPERIMENT.md)。以已完成的 `fec-control-line-window-v2-20261002-222600` 为最新原始输入，不启动 gem5，不修改原始 DB 或预取器。父配置为 11 quick SimPoint、10M warmup + 100M measurement、BTB=8192；父冻结二进制 SHA256 freshly matched `5a465e0e1320adfb2511bb8365f4f9f6db76642def85f6bbcd54dd580c628e23`。

**重建规则：local 建立后立即关闭旧 global；优先使用最新 local 的 position，即使 local 超过 N 也不能落回旧 global。** 位置继续使用正确路径动态 64-byte line segments，target segment=1，同 line target 的新边界保留。逐请求 anchor ID 顺序、旧 G position>=L position、独立 ROI miss/event/cycle 和 canonical retirement 均核验。

**现有数据的真实边界：** 旧 schema v4 的 local `prediction=2` 合并了实际 taken 与实际 not-taken 的方向恢复，没有逐 control `actual_taken/predicted_taken`。`strict` 把此类区间单列 `window_association_unknown`，不猜测实际方向；`recorded` 则表示所有已记录控制事件的精确互斥投影，明确作为诊断对照，包含方向恢复锚点。两套口径都零 overlap，但不能将 recorded 的完整三类数值称为严格实际 taken 口径的最终数据。window unknown 与根因 `unknown_or_overlap` 完全不同。

以下是 **Aggregate stall-cycle share**，分母分别为 passive `148,497,404`、active `148,387,762` cycles；FEC event 总数分别为 `11,150,374 / 11,091,481`。原始计数求和，独立 GeoMean 另列。

| 口径 | Arm | N | call/return | local | outside | window unknown |
|---|---|---:|---:|---:|---:|---:|
| strict | passive | 2 | 48.703% | 27.509% | 3.467% | 20.321% |
| strict | passive | 4 | 49.946% | 28.911% | 0.822% | 20.321% |
| strict | passive | 8 | 50.148% | 29.135% | 0.396% | 20.321% |
| strict | active | 2 | 48.557% | 27.180% | 3.559% | 20.704% |
| strict | active | 4 | 49.784% | 28.612% | 0.900% | 20.704% |
| strict | active | 8 | 50.033% | 28.837% | 0.426% | 20.704% |
| recorded | passive | 2 | 48.703% | 45.032% | 6.265% | 0.000% |
| recorded | passive | 4 | 49.946% | 47.275% | 2.779% | 0.000% |
| recorded | passive | 8 | 50.148% | 47.818% | 2.034% | 0.000% |
| recorded | active | 2 | 48.557% | 45.116% | 6.327% | 0.000% |
| recorded | active | 4 | 49.784% | 47.347% | 2.869% | 0.000% |
| recorded | active | 8 | 50.033% | 47.861% | 2.106% | 0.000% |

N=8 strict 的 raw event/cycle 闭合为 passive `(5,298,973 / 74,468,416)+(4,007,252 / 43,264,134)+(51,157 / 588,395)+(1,792,992 / 30,176,459)`，active `(5,217,963 / 74,242,735)+(4,014,444 / 42,791,024)+(50,390 / 631,824)+(1,808,684 / 30,722,179)`，四项依次是 call/return、local、outside、window unknown。

逐 workload N=8 strict stall-cycle share（P=passive，A=active）：

| Workload | P call/return | P local | P outside | P unknown | A call/return | A local | A outside | A unknown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| verilator | 8.452% | 9.335% | 9.800% | 72.412% | 8.087% | 10.212% | 10.159% | 71.543% |
| kafka.final | 51.353% | 38.400% | 0.181% | 10.065% | 52.449% | 38.379% | 0.145% | 9.027% |
| benchbase-tpcc2.no_security_features | 48.266% | 27.948% | 0.055% | 23.732% | 47.753% | 28.254% | 0.051% | 23.941% |
| tomcat.dacapo-new | 50.662% | 41.778% | 0.000% | 7.560% | 48.367% | 42.354% | 0.000% | 9.278% |
| benchbase-ycsb | 46.067% | 35.427% | 0.000% | 18.507% | 46.071% | 35.116% | 0.000% | 18.813% |
| benchbase-twitter | 52.242% | 33.009% | 0.000% | 14.749% | 52.146% | 33.795% | 0.000% | 14.059% |
| benchbase-voter | 46.311% | 40.374% | 0.000% | 13.315% | 44.512% | 42.859% | 0.000% | 12.629% |
| benchbase-smallbank | 51.306% | 29.063% | 0.006% | 19.625% | 51.456% | 28.516% | 0.005% | 20.023% |
| benchbase-tatp | 51.958% | 32.467% | 0.002% | 15.573% | 51.626% | 31.718% | 0.001% | 16.654% |
| benchbase-sibench | 52.445% | 31.608% | 0.000% | 15.947% | 52.461% | 30.832% | 0.000% | 16.707% |
| benchbase-noop | 55.615% | 20.412% | 0.000% | 23.973% | 56.190% | 19.862% | 0.000% | 23.948% |
| Aggregate | 50.148% | 29.135% | 0.396% | 20.321% | 50.033% | 28.837% | 0.426% | 20.704% |
| GeoMean | 42.960% | 28.963% | 0.000% | 17.762% | 42.515% | 29.211% | 0.000% | 17.992% |

GeoMean 独立计算、包含零、不能把各 scope 的 GeoMean 相加。N=8 strict 的 control-window union GeoMean 为 passive `72.564%`、active `72.592%`；其 Aggregate 为 `79.283% / 78.870%`。旧并行窗口 passive global N8 `92.967%` 不能作为新的 call/return 覆盖率；新的 recorded exclusive call/return 是 `50.148% / 50.033%`。仅改变重叠归属时 recorded union 与父数据保持一致，这是 G position>=L position 导致的集合关系，不表示根因或性能改善。

新统计源是 config.json 识别出的 core1 monitor 的最后一个 measurement stats block、`line_window_counts` 与 `line_window_requests` 的独立 observed/canonical stall 周期。22/22 当前日志 marker、配置、stats、逐分组 ROI miss、retirement、event/cycle 和 anchor ID 门禁通过；scope partition、position、Aggregate=sum11、完整独立 GeoMean、N 单调性、unknown population 跨 N 不变均通过。父 66 DB integrity 门禁沿用，不声称本轮重新扫描全部 131 GiB SQLite。新脚本 30,000 次独立状态机对照、Python compile、git diff --check 通过；9 PNG 解码和 9 PDF 签名检查通过，代表图已目视检查。输入 main/WAL descriptors 与 provenance/config/stats/log hashes 前后相同，无残留 runner/gem5。

精确的新窗口长度/截断直方图无法完整恢复：旧 global 的 `lines` 包含后续 local，聚合 hit/visit 表没有 control ID，方向恢复又存在实际方向缺失。此字段在 reconstruction audit 明确标为 unavailable，不沿用旧 histogram 充作新结果。known-window 的逐 position visits/requests/hits/misses/events/cycles 完整保存在 CSV，unknown 留在逐 workload 总体分母。原始 coarse root-cause、预取和驻留字段保持原有定义，本轮只回答窗口关联，不给 IPC、根因或预取收益结论。

可复现命令（离线，无 gem5 launch，build/simulator smoke 不适用）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --self-test
python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out results/prefetch_reproduction/03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148 --n 1 2 4 8 16 32 --workers 3 --check-only
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_fec_exclusive_control.py --root results/prefetch_reproduction/03_diagnostics/fec-control-line-window-v2-20261002-222600 --out results/prefetch_reproduction/03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148 --n 1 2 4 8 16 32 --workers 3
```

- [逐 workload / Aggregate / GeoMean 原始数与比例](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/scope-by-workload.csv)
- [互斥 position 数据](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/scope-by-position.csv) / [重建能力审计](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/reconstruction-audit.csv) / [闭合及输入证据](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/validation.json)
- Strict N=2：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-scope-n2.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-scope-n2.pdf)；N=4：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-scope-n4.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-scope-n4.pdf)；N=8：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-scope-n8.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-scope-n8.pdf)
- Recorded N=8 诊断：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/recorded-scope-n8.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/recorded-scope-n8.pdf)
- Known-window 各 position miss rate：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-position-miss-rate.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-position-miss-rate.pdf)；stall 周期份额：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-position-stall-share.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/strict-position-stall-share.pdf)
- 所有 workload / Aggregate / GeoMean 的 N 覆盖曲线：[PNG](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/n-coverage.png) / [PDF](03_diagnostics/fec-exclusive-control-n248-v1-20261003-144148/n-coverage.pdf)


<!-- call-cond-altpath-smoke-v1-20261003-165400:start -->

## call-cond-altpath-smoke-v1-20261003-165400：rejected

SE 配置类名 Cache 与已有 SimObject 重名，初始化阶段失败；未产生可用统计、未启动正式 workload。更名为 CallCondCacheHierarchy 后使用新时间命名目录重试；旧失败产物已按 AGENTS.md 删除。诊断摘要保存在 implementation 目录的 rejected-smoke-config.json。

<!-- call-cond-altpath-smoke-v1-20261003-165400:end -->


<!-- call-cond-altpath-smoke-v1-20261003-165430:start -->

## call-cond-altpath-smoke-v1-20261003-165430：call 内首个实际 taken cond 的 L1-I miss / FEC

状态 `2026-10-03T16:57:03.492820+08:00`：**failed**。micro trace perturbed simulation: {'board.cache_hierarchy.l1dcaches.avgBlocked::no_mshrs': [nan, nan], 'board.cache_hierarchy.l1dcaches.avgBlocked::no_wbuffers': [nan, nan], 'board.cache_hierarchy.l1dcaches.avgBlocked::no_targets': [nan, nan], 'board.cache_hierarchy.l1dcaches.prefetcher.accuracy': [nan, nan], 'board.cache_hierarchy.l1dcaches.tags.avgRefs': [nan, nan], 'board.cache_hierarchy.l1icaches.avgBlocked::no_mshrs': [nan, nan], 'board.cache_hierarchy.l1icaches.avgBlocked::no_wbuffers': [nan, nan], 'board.cache_hierarchy.l1icaches.avgBlocked::no_targets': [nan, nan], 'board.cache_hierarchy.l1icaches.prefetcher.coverage': [nan, nan], 'board.cache_hierarchy.l1icaches.prefetcher.prefetchers0.pdipWindowAccuracy': [nan, nan], 'board.cache_hierarchy.l1icaches.prefetcher.prefetchers0.pdipWindowTimelyRate': [nan, nan], 'board.cache_hierarchy.l1icaches.prefetcher.prefetchers0.pdipWindowResolvedAccuracy': [nan, nan], 'board.cache_hierarchy.l1icaches.prefetcher.prefetchers1.accuracy': [nan, nan], 'board.cache_hierarchy.l2cache.avgBlocked::no_mshrs': [nan, nan], 'board.cache_hierarchy.l2cache.avgBlocked::no_wbuffers': [nan, nan], 'board.cache_hierarchy.l2cache.avgBlocked::no_targets': [nan, nan], 'board.cache_hierarchy.l2cache.tags.avgRefs': [nan, nan], 'board.memory.mem_ctrl.dram.writeRowHitRate': [nan, nan], 'board.processor.cores.core.branchPred.fecBtbHitRatio': [nan, nan]}；未发布部分汇总。

实验文档：[EXPERIMENT.md](06_running/call-cond-altpath-smoke-v1-20261003-165430/EXPERIMENT.md)。

<!-- call-cond-altpath-smoke-v1-20261003-165430:end -->


<!-- call-cond-altpath-smoke-v1-20261003-170000:start -->

## call-cond-altpath-smoke-v1-20261003-170000：call 内首个实际 taken cond 的 L1-I miss / FEC

状态 `2026-10-03T16:59:31.545843+08:00`：**failed**。command failed rc=2: /data1/GB/gem5/results/prefetch_reproduction/06_running/call-cond-altpath-smoke-v1-20261003-170000/passive-runner.log；未发布部分汇总。

实验文档：[EXPERIMENT.md](06_running/call-cond-altpath-smoke-v1-20261003-170000/EXPERIMENT.md)。

<!-- call-cond-altpath-smoke-v1-20261003-170000:end -->


<!-- call-cond-altpath-smoke-v1-20261003-170139:start -->

## call-cond-altpath-smoke-v1-20261003-170139：call 内首个实际 taken cond 的 L1-I miss / FEC

状态 `2026-10-03T17:05:42.078845+08:00`：**complete**。所有本阶段完成 marker、DB integrity、首个 taken / request / FEC 闭合通过。数据图与 CSV 见 analysis/；模拟未实现真实预取，不能作为性能收益。

实验文档：[EXPERIMENT.md](06_running/call-cond-altpath-smoke-v1-20261003-170139/EXPERIMENT.md)。

<!-- call-cond-altpath-smoke-v1-20261003-170139:end -->


<!-- call-cond-altpath-passive-v1-20261003-172844:start -->

## call-cond-altpath-passive-v1-20261003-172844：call 内首个实际 taken cond 的 L1-I miss / FEC

状态 `2026-10-04T00:08:56+08:00`：**rejected/incomplete**。11 个 workload 中 8 个完成，`benchbase-sibench`、`benchbase-smallbank`、`benchbase-tatp` 均达到原定 24000 秒 timeout；它们没有 SimPoint completion marker，因此该目录不参与任何 aggregate。无统计修正，runner 已清理且无残留本实验进程。

实验文档：[EXPERIMENT.md](06_running/call-cond-altpath-passive-v1-20261003-172844/EXPERIMENT.md)。替代重跑：[retry-manifest.json](06_running/call-cond-altpath-passive-retry-v2-20261004-111106/retry-manifest.json)。

<!-- call-cond-altpath-passive-v1-20261003-172844:end -->


<!-- call-cond-altpath-passive-retry-v2-20261004-111106:start -->

## call-cond-altpath-passive-retry-v2-20261004-111106：call 内首个实际 taken cond 的 L1-I miss / FEC

状态 `2026-10-04T13:59:38.393004+08:00`：**stopped_by_user / incomplete**。用户要求停止补测；runner、3 个 gem5 子进程组及自动监控已终止，残留相关进程为 0。完成标记为 **8/11**（复用已完成的 8 个 workload），3 个 retry workload 在完成前被停止。保留八点逐 workload 核心分析；全量 integrity/history/request 验证未完成，不生成 11 点 aggregate，不作为完整正式实验结论。其他实验未收到停止信号。

实验文档：[EXPERIMENT.md](06_running/call-cond-altpath-passive-retry-v2-20261004-111106/EXPERIMENT.md)。运行状态：[run-status.json](06_running/call-cond-altpath-passive-retry-v2-20261004-111106/run-status.json)。停止证据：[stop-record.json](06_running/call-cond-altpath-passive-retry-v2-20261004-111106/stop-record.json)。八点结果：[altpath-icache-miss-by-workload.csv](06_running/call-cond-altpath-passive-retry-v2-20261004-111106/analysis-completed-8-core/altpath-icache-miss-by-workload.csv)。

<!-- call-cond-altpath-passive-retry-v2-20261004-111106:end -->

## 实施中：在线 ideal FEC-BTB v1

- 授权范围：复用 `01_baseline/eval-pdip-baseline` 的 11 个指定 SimPoint；只新增 ideal arm，不重跑 baseline，不读取 baseline 动态分支序列。
- 实施记录：`06_running/ideal-fec-btb-implementation-v1-20261004-160822/`。主 BTB/victim miss 后恢复 direct metadata，条件方向始终使用原预测器，方向历史仅由提交更新。
- 统计门禁：同一动态 source-VA line/FTQ visit 去重，BTB branch miss event 单列；SQLite 与最终 ROI 统计必须闭合。源码、binary SHA 和配置在运行前冻结；短 FS smoke 通过且提交验证后的 instrumentation，才允许正式 11-workload。
- 当前状态：instrumentation 与 workflow 已验证并提交（a1d65eb709、b56d78428e）；directed passed、8/8 验收测试 passed、FS smoke 1/1 passed。正式 ideal-only 11-workload 已直接启动（ideal-fec-btb-v1-20261004-174341，本组 11 并发）；尚无正式 ideal 性能结果。未知 x86 instruction boundary、间接分支/return 和未关联 demand 均显式保留。
- Smoke 归档：`05_smoke_setup/ideal-fec-btb-smoke-v1-20261004-164218`。directed fixture 两次初始配置分别缺少 ISA/interrupt controller，在 instantiate 前或初始化阶段 rejected；无有效统计结果，replacement directed-v3 在相同 binary 上全部 assertions passed。已记录原因并删除两次 rejected setup artifacts。
- 脚本：`util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py`；启动/校验/分析命令见相应 `EXPERIMENT.md`。

<!-- ideal-fec-btb:ideal-fec-btb-v1-20261004-170030:begin -->
## 已替换的空队列：ideal-fec-btb-v1-20261004-170030

- 全局 gem5 admission 导致未启动任何 workload；0/11，own runner/supervisor 已停止，无 gem5 子进程。按用户“直接运行”，替换为 `ideal-fec-btb-v1-20261004-174341`，本组最多 11 并发。旧目录仅保留排队记录，无正式统计结果。
<!-- ideal-fec-btb:ideal-fec-btb-v1-20261004-170030:end -->

<!-- ideal-fec-btb:ideal-fec-btb-v1-20261004-174341:begin -->
## 未完成：ideal-fec-btb-v1-20261004-174341

- 运行或验收失败；保留在 `06_running/ideal-fec-btb-v1-20261004-174341`。见 runner.log、failure.json、analysis.log。未发布性能聚合；修复后须新实验 ID，重新 smoke 和正式矩阵。
<!-- ideal-fec-btb:ideal-fec-btb-v1-20261004-174341:end -->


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

<!-- ideal-fec-btb:ideal-fec-btb-c-20261005-202404:begin -->
## 已拒绝：ideal-fec-btb-c-20261005-202404

- 原因：initial smoke used physical PDIP addresses as virtual addresses; second smoke retained broken hit lifecycle: squashed also unresolved, undecoded wrong-path hits lost。旧组无 runner/gem5 残留，所有数据排除聚合；按统计修复流程删除 rejected 目录。
- 替换：[C v4 EXPERIMENT.md](06_running/ideal-fec-btb-c-v4-20261005-213020/EXPERIMENT.md)。最小拒绝证据保存在 replacement 的 rejected-evidence/。
<!-- ideal-fec-btb:ideal-fec-btb-c-20261005-202404:end -->

<!-- ideal-fec-btb:ideal-fec-btb-c-20261005-211709:begin -->
## 已拒绝：ideal-fec-btb-c-20261005-211709

- 原因：FTQ removal counted unresolved before commit; metadata lifecycle not mutually exclusive; superseded by per-hit commit/squash/pending gauge。旧组无 runner/gem5 残留，所有数据排除聚合；按统计修复流程删除 rejected 目录。
- 替换：[C v4 EXPERIMENT.md](06_running/ideal-fec-btb-c-v4-20261005-213020/EXPERIMENT.md)。最小拒绝证据保存在 replacement 的 rejected-evidence/。
<!-- ideal-fec-btb:ideal-fec-btb-c-20261005-211709:end -->

<!-- ideal-fec-btb:ideal-fec-btb-c-v4-20261005-213020:begin -->
## 未完成：ideal-fec-btb-c-v4-20261005-213020

- C-only 运行/验收失败，保留在 `06_running/ideal-fec-btb-c-v4-20261005-213020`。`benchbase-tatp` 在 `0x7f3ba8b73dbf` 触发 online metadata/live-predecode mismatch；仅 verilator、tomcat、ycsb、twitter 完成。见 `formal/failure.json`、`pipeline-failure.json` 和 `analysis-partial-completed/`。
- 四个完成 workload 的原始 C 数据可用于诊断：metadata hit 23,164,540、actual taken recovery 398,138、coalesced not-taken 19,367,895、FEC stall 7,707,135 cycles、I-cache demand miss 3,004,149。由于 C 与注册 T0 binary SHA256 不同，未发布 speedup、cycle reduction 或 GeoMean；历史 T0 对照仅保存在 partial CSV。统计修复后须新 ID 和新 smoke。
<!-- ideal-fec-btb:ideal-fec-btb-c-v4-20261005-213020:end -->

<!-- crft:crft-independent-functional-v1-20261006-184949:begin -->
## 未完成：独立 CRFT 功能测试（crft-independent-functional-v1-20261006-184949）

- 状态：incomplete；仿真完成但未通过有效功能验收。3999 次 lookup 正常，training/issuance 全为 0；诊断确认首个 callee miss 在 call 提交前发生，旧实现无法关联上下文。
- 实验记录：[EXPERIMENT.md](06_running/crft-independent-functional-v1-20261006-184949/EXPERIMENT.md)；配置、微基准和启动命令均保存在同一目录。
- 替代实验：`crft-independent-functional-v2-20261006-190517`，修复 speculative FTQ call trigger 关联后重新构建。
- 目标指标：CRFT lookup/train/data-prefetch/target-prefetch/BTB-update/translation 统计及闭合关系；不是性能实验，不生成 speedup 或 GeoMean。

<!-- crft:crft-independent-functional-v1-20261006-184949:end -->

<!-- crft:crft-independent-functional-v2-20261006-190517:begin -->
## 计划中：独立 CRFT 功能测试修正版（crft-independent-functional-v2-20261006-190517）

- 状态：planned；在 v1 诊断后加入 speculative FTQ call trigger 关联，重新构建并运行同一个本地静态 X86 控制流微基准。
- 实验记录：[EXPERIMENT.md](06_running/crft-independent-functional-v2-20261006-190517/EXPERIMENT.md)；配置、微基准、binary 和启动命令均保存在同一目录。
- 目标指标：CRFT lookup/train/data-prefetch/target-prefetch/BTB-update/translation 统计及闭合关系；完成标记为 `Simulation done.`，不是性能实验，不生成 speedup 或 GeoMean。

<!-- crft:crft-independent-functional-v2-20261006-190517:end -->

<!-- crft:crft-independent-functional-v8-20261006-2000:begin -->
## 已完成：独立 CRFT 功能测试（crft-independent-functional-v8-20261006-2000）

- 状态：complete，1/1 本地静态 X86 O3 控制流微基准完成；CRFT 直接挂载到 L1I，显式连接 `Miss/Fill` probe，不实例化 PDIP。
- 实验记录：[EXPERIMENT.md](06_running/crft-independent-functional-v8-20261006-2000/EXPERIMENT.md)，原始证据包括 `gem5.out`、`stats.txt`、`config.ini` 和 `config.json`。
- 关键结果：`lookups=3999`、`hits=3999`、`trainEvents=3`、`trainAccepted=3`、`dataPrefetches=3999`、`translationRequests=3999`、`translationSuccess=3999`、`icacheMissesObserved=6`、`decodeStallEvents=95`、`backendStallEvents=79`、`commitMatches=6`；`Simulation done.` 正常出现且无残留进程。
- `targetPrefetches=0`、`btbUpdates=0` 的原因是该微基准没有形成与训练 data line 对应的 recorded conditional position；这不否定数据 line/训练链路，仍需专门的跨 line taken conditional directed test 验证目标预取和 BTB 子路径。
- 本实验只证明独立 CRFT 的功能和生命周期，不发布性能、speedup、coverage 或 GeoMean 结论。

<!-- crft:crft-independent-functional-v8-20261006-2000:end -->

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

<!-- crft:crft-fdip-tpcc2-1m1m-20261006-2236:begin -->
## 已拒绝：CRFT+FDIP TPCC2 直接 current-fast 运行（crft-fdip-tpcc2-1m1m-20261006-2236）

- 用户授权使用现有 `build/X86/gem5.fast` 直接运行 TPCC2 SimPoint 2：1M warmup + 1M measurement；输出保存在 `06_running/crft-fdip-tpcc2-1m1m-20261006-2236/formal-current-fast/`。
- 执行层面完成 1/1：退出码 0，耗时 2:10.16，存在 warmup reset 和 `end of SimPoint interval`；但不通过统计验收，不能作为正式结果或归一化对照。
- 拒绝原因：当前 binary SHA256 为 `74a2c86ea641e3675963636fe8264f49fae87cf6ebe1cd4a7458fbd7a37fe750`，仍包含旧的 CRFT probe/useful 统计问题；测量块 `icacheMissesObserved=45668` 而 L1I demand misses=`22834`，CRFT `pfUseful=0`。分析器另因 gem5 结束标记空格数差异先报 truncated stats，但宽松解析确认最终块存在；这不改变上述统计门禁失败。
- 原始指标仅作诊断证据：instructions=`1000000`、cycles=`1933562`、IPC=`0.517180`、CRFT accepted=`14340`、FDIP accepted=`100465`、FDIP `pfUseful=46988`。不发布 CRFT usefulness、speedup、GeoMean 或因果结论。
- 替代 binary 已在同一目录冻结，SHA256=`33c5dfe4d9a470c9bd588f19c27fe78fa53adb0e36d6a0165ec49cfa7f2d664f`。100K smoke 通过：CRFT `icacheMissesObserved=4763` 与 L1I demand misses=`4763`，CRFT `pfIssued=658`、`pfUseful=55`，训练事件=`796`，所有闭合检查通过。
- 仍未启动正式 1M+1M：`FetchDirectedPrefetcher::regProbeListeners()` 以及 UDP/PDIP 派生 listener 在 `MultiPrefetcher` 和 Python SimObject 两次调用下仍会追加，需先修复并以新 binary/smoke 重验；因此当前没有可发布的 CRFT+FDIP 性能或与 PDIP 的归一化比较。
<!-- crft:crft-fdip-tpcc2-1m1m-20261006-2236:end -->

<!-- crft-probe:crft-pdip-probe-idempotence-tpcc2-100k-20261007-083334:begin -->
## 已完成 smoke：CRFT/FDIP/PDIP probe 注册幂等修复（crft-pdip-probe-idempotence-tpcc2-100k-20261007-083334）

- 状态：2/2 smoke 通过；这是生命周期和统计修复验证，不是正式性能比较。
- 修复：`FetchDirectedPrefetcher`、`PriorityDirectedPrefetcher`、`UtilityDirectedPrefetcher` 和 CRFT 的第二次 `regProbeListeners()` 调用不再追加重复 listener；CRFT 保留显式 cache Miss/Fill/Hit probe 路径，避免 generic listener 转换造成 miss 回调丢失。
- 前一 replacement smoke `crft-pdip-probe-idempotence-tpcc2-100k-20261007-082705` 已拒绝：generic Base-listener 尝试使 CRFT `icacheMissesObserved=0`，替代目录为本实验；其输出不进入任何聚合。
- Binary SHA256：`fa6d7503ee91ee4e787673ef2c8e0f6f00cf2a89e447e3d8ac4df6325ba37b65`。
- CRFT+FDIP smoke：L1I demand/CRFT observed misses=`4745/4745`，CRFT accepted=`615`，CRFT `pfUseful=46`，training=`770`；FDIP candidate history 为 `oneShot=17983`、`balanced=17586`、`biased=399981`，不再出现修复前的 `oneShot=balanced=18090` 重复注册特征。
- FDIP+PDIP smoke：core1 FTQ inserts=`255487`，PDIP `ftqInsertions=255487`、`tableLookups=255487`，说明 PDIP FTQ callback 已一对一；短测内 `trainingEvents=0`、`issued=0`，不作性能结论。
- 证据：[实验记录](06_running/crft-pdip-probe-idempotence-tpcc2-100k-20261007-083334/EXPERIMENT.md)、[CRFT validation](06_running/crft-pdip-probe-idempotence-tpcc2-100k-20261007-083334/validation-crft/validation.json)。正式 1M+1M 仍需新 binary 下重新运行 CRFT+FDIP 与 canonical FDIP+PDIP。
<!-- crft-probe:crft-pdip-probe-idempotence-tpcc2-100k-20261007-083334:end -->

<!-- fec-btb-bim-formal:ideal-fec-btb-bim-v1-20261006-233111:begin -->
## 已拒绝、方案废弃：FEC BTB+BIM 正式11-workload组（ideal-fec-btb-bim-v1-20261006-233111）

- 类别：04_btb_fec_btb；运行输出：[EXPERIMENT.md](06_running/ideal-fec-btb-bim-v1-20261006-233111/EXPERIMENT.md)。
- 该轮因 `benchbase-voter: metadata mismatch fatal` 在 formal 启动后被 runner 拒绝，0/11 完成；随后整个 Ideal FEC-BTB+BIM 方案废弃，不再继续该轮或其变体。
- 配置：FDIP+PDIP unified-trigger512x8/tag10/train25%，BTB8192，2bases/4mask；两个ideal开关；TAGE_SC_L_64KB。
- Binary SHA256：05593d3e681fa7b0560ac85998c212254e989ce900e70a77503969caebc753a9；冻结独立build，same-binary BIM smoke1/1、directed6/6、acceptance19/19已通过。
- 指标：实际生成core/PDIP实例的cycles、IPC、FEC stall cycles、L1-I demand misses；全部metadata/BIM stats与schema3 SQL闭合。
- 启动：2026-10-06T23:39:57+08:00；最终 0/11，owned 进程已清理，failure/run-status 证据保留，不参与分析。
- 大体积原始任务数据放在/home/gb515897968/gem5-experiment-artifacts/ideal-fec-btb-bim-v1-20261006-233111，从标准实验路径的workload symlink访问；manifest/命令使用原输出路径。
- Launch：nohup bash /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/launch.sh > /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111/runner.log 2>&1 &；check/CSV/plot：frozen runner的validate/raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111；完整命令和source fields见EXPERIMENT。
- 当前 baseline binary 不同，且该轮已拒绝；不发布 speedup、IPC 增长或 GeoMean。
- 启动核对：2026-10-06T23:41:20+08:00，11/11任务活跃、queued0、completed0/11；实际配置INI+JSON全部通过，两个ideal开关均在目标core开启，无启动fatal。证据：[launch-validation.json](06_running/ideal-fec-btb-bim-v1-20261006-233111/launch-validation.json)。
<!-- fec-btb-bim-formal:ideal-fec-btb-bim-v1-20261006-233111:end -->

<!-- fec-btb-bim-fix:ideal-fec-btb-bim-fix-v2-20261007-1045:begin -->
## 计划中：FEC BTB+BIM x86 micro-op 校验修正版（ideal-fec-btb-bim-fix-v2-20261007-1045）

- 类别：04_btb_fec_btb；实验记录：[EXPERIMENT.md](06_running/ideal-fec-btb-bim-fix-v2-20261007-1045/EXPERIMENT.md)。
- 原因：v1 在 voter 的 x86 宏指令内部控制 micro-op 上将微 PC 目标误报为架构 direct target；v2 只放宽该 live-predecode 校验，不改变 oracle target、BTB 优先级、方向预测或 BIM 训练。
- Binary SHA256：`ac3b778aaa7ac7f8de55f9ed780e404bb6bacf3262f3adbcdc3c5005eab9b7d0`；scope 先为 benchbase-noop SID0 smoke（100K/500K），新 binary 与新目录，旧 v1 输出不复用。
- 预期门禁：`metadataMismatch=0`、SQLite schema3/integrity、全部访问/生命周期/BIM closure；通过后才允许创建新的 11-workload formal 目录。性能和 GeoMean 在 11/11 完成且匹配 baseline binary 前不发布。
- 启动命令：`IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-fix-v2-20261007-1045`。
<!-- fec-btb-bim-fix:ideal-fec-btb-bim-fix-v2-20261007-1045:end -->

<!-- fec-btb-bim-formal-fix:ideal-fec-btb-bim-fix-v2-formal-20261007-1050:begin -->
## 计划中：FEC BTB+BIM 修正版正式 11-workload 组（ideal-fec-btb-bim-fix-v2-formal-20261007-1050）

- 类别：04_btb_fec_btb；实验记录：[EXPERIMENT.md](06_running/ideal-fec-btb-bim-fix-v2-formal-20261007-1050/EXPERIMENT.md)。
- 范围：verilator/0、kafka.final/2、tpcc2/2、tomcat/1、ycsb/3、twitter/3、voter/3、smallbank/1、tatp/0、sibench/0、noop/0；10M warmup + 100M measurement，jobs11，timeout86400，admission_scope=experiment。
- Binary SHA256：`ac3b778aaa7ac7f8de55f9ed780e404bb6bacf3262f3adbcdc3c5005eab9b7d0`；v2 BIM smoke 1/1 已通过，使用同 binary 和同配置。
- 验收：每项 `end of SimPoint interval`、实际 core/PDIP 配置、SQLite schema3/integrity、metadata/BIM/lifecycle closure、无残留 owned 进程；任何 mismatch、配置错误或缺失 counter 都使本组无效。
- 性能：在 11/11 完成前不发布 speedup、IPC 增长或 GeoMean；当前 binary 与注册 T0 binary 不同，formal 先保留 measured raw C arm，不能对旧 baseline 做归一化比较。
- 启动命令：`IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-fix-v2-formal-20261007-1050`。
<!-- fec-btb-bim-formal-fix:ideal-fec-btb-bim-fix-v2-formal-20261007-1050:end -->

<!-- fec-btb-bim-formal-fix:ideal-fec-btb-bim-fix-v2-formal-20261007-1050-rejected:begin -->
## 未完成：FEC BTB+BIM 修正版 formal 启动尝试（ideal-fec-btb-bim-fix-v2-formal-20261007-1050）

- supervisor 在启动 `verilator` 和 `kafka.final` 两个 gem5 后退出，未产生完成 workload 或 simulator fatal；两个 owned PID 已终止，目录保留失败证据，不参与任何分析。
- 替换：创建新的 timestamped formal 目录，并用独立 session 保持 supervisor 存活。详见该目录的 `failure.json` 和 `EXPERIMENT.md`。
<!-- fec-btb-bim-formal-fix:ideal-fec-btb-bim-fix-v2-formal-20261007-1050-rejected:end -->

<!-- fec-btb-bim-formal-fix:ideal-fec-btb-bim-fix-v2-formal-20261007-1055:begin -->
## 已停止、排除分析：FEC BTB+BIM 修正版正式替换组（ideal-fec-btb-bim-fix-v2-formal-20261007-1055）

- 类别：04_btb_fec_btb；实验记录：[EXPERIMENT.md](06_running/ideal-fec-btb-bim-fix-v2-formal-20261007-1055/EXPERIMENT.md)。
- 这是 1050 supervisor 启动故障后的新目录；11 个固定 workload/SimPoint、10M/100M、jobs11、timeout86400、experiment-scoped admission 已重新冻结。
- Binary SHA256：`ac3b778aaa7ac7f8de55f9ed780e404bb6bacf3262f3adbcdc3c5005eab9b7d0`；同 binary BIM smoke certificate：[validation.json](06_running/ideal-fec-btb-bim-fix-v2-20261007-1045/validation.json)。
- 通过 11/11 completion/config/SQLite/metadata/BIM/lifecycle/process gates 后才生成 raw analysis；binary 与注册 T0 不同，不发布旧 baseline 的 speedup/IPC/GeoMean。
- 启动命令：`IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-fix-v2-formal-20261007-1055`。
<!-- fec-btb-bim-formal-fix:ideal-fec-btb-bim-fix-v2-formal-20261007-1055:end -->
- 用户要求关闭 SQL 重跑；旧组 0/11 正式完成，owned runner/11 个 gem5 均已停止。完整数据保留作停止证据，不参与分析。
- 替换实验：[ideal-fec-btb-bim-nosql-v1-20261007-115307](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/EXPERIMENT.md)。


<!-- fec-btb-bim-nosql:ideal-fec-btb-bim-nosql-v1-20261007-115307:begin -->
## 已废弃：在线 FEC BTB+BIM 无 SQL 重跑（ideal-fec-btb-bim-nosql-v1-20261007-115307）

- 类别：04_btb_fec_btb；记录：[EXPERIMENT.md](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/EXPERIMENT.md)。
- 状态：方案已废弃。11/11 formal 曾完成，`validate` 和 `raw` 均通过；无失败、无残留 owned 进程、无 SQLite 文件。原始数据仅保留作历史诊断，不纳入任何后续性能 aggregate。
- 目的：保留在线 FEC metadata/BIM/计数和执行路径，关闭逐事件 SQLite 持久化以减小输出。
- 参数：BTB8192、PDIP unified-trigger 512x8/tag10/train25%/2 base/4 mask，11 workload/固定 SID，10M warmup+100M measurement，timeout86400，jobs11，admission_scope=experiment。
- Source：`f0a4069333e139ef2ab18faeac57c90235553956`；binary 为实验目录 `binary/gem5.fast`，SHA/build/smoke 证据已记录。
- 预期统计：目标 board.processor.cores1.core.branchPred.idealFecBtb.*，FEC stall 来自 board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.fecDecodeStallCycles；同一 final stats block；metadata lifecycle/coverage/source/history/BIM closures，metadataMismatch/bimUnsupported=0。
- SQL 关闭：生成 INI/JSON 必须 idealFecBtbSql=false，无 ideal-fec-btb.sqlite/WAL/SHM；逐事件时间戳和 DB integrity/row joins 不适用。
- Smoke：同 binary SQL-on/off benchbase-noop/0，100K+500K；要求执行/统计逐项相同，SQL-on 保留 DB/训练语义验收。
- Formal 完成门槛：11/11 `end of SimPoint interval`、正确 ROI/config/counters、无 owned 残留进程，已全部满足。raw 输出：[per-workload-raw.csv](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal/analysis/per-workload-raw.csv)、[raw-sums.json](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal/analysis/raw-sums.json)、[cycles-fec-stall.png](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal/analysis/cycles-fec-stall.png)、[hit-lifecycle.png](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal/analysis/hit-lifecycle.png)。
- 历史 baseline 仅供配置/输入参考，binary 不同，不跑 baseline，不发布 normalized speedup/IPC 增长。
- 废弃原因与交接规则：[DEPRECATED_HANDOFF.md](06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/DEPRECATED_HANDOFF.md)。不要继续启动本方案，不要将 metadata hit、counterfactual taken 或 raw cycles 解读为 PDIP 性能提升。

```bash
cd /data1/GB/gem5
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal
IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py raw --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-nosql-v1-20261007-115307/formal
```

- raw 在全部验收后生成 per-workload CSV、cycles-fec-stall.png/pdf、hit-lifecycle.png/pdf；其数值都为实际 no-SQL arm 原始测量。
- 原始汇总：cycles=`1940747925`，FEC stall cycles=`86676344`，L1-I misses=`15827448`，BTB miss visits=`118371375`，metadata hits=`152445094`，taken recovered=`5011913`。BTB miss visits/branch visits=`40.54%`，metadata hits/BTB miss events=`98.62%`，taken recovered/metadata hits=`3.29%`，cold conditional/conditional miss visits=`13.48%`。
- 解释限制：registered baseline SHA256 与本次 binary 不同，因此不发布 speedup、IPC 增长或 GeoMean；这些是已完成 no-SQL ideal arm 的 raw diagnostic 结果。
<!-- fec-btb-bim-nosql:ideal-fec-btb-bim-nosql-v1-20261007-115307:end -->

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

<!-- pdip-branch-mispredict:pdip-prefetch-branch-mispredict-v1-20261007-211946:begin -->
## Formal 数据完成：PDIP FEC 行 branch mispred 与 IPC 诊断（pdip-prefetch-branch-mispredict-v1-20261007-211946）

- 类别：06_running；记录：[EXPERIMENT.md](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/EXPERIMENT.md)。
- 目的：只对真实 PDIP refill residency 中被正确路径取指并最终提交的动态 branch 统计 mispred，按 base/mask offset、branch type 和 direction/BTB/other cause 闭环；PDIP 选择但 L1I 已命中的行不进入该集合。
- 源码/build：branch `pdip`，HEAD `9a32dc367c29bcc74da706bdec00c2667c9b4aa3` 加本实验 instrumentation；`build/X86/gem5.fast` SHA256 `95d39620f0bbf0a645d92cbf086ca30f61fd1a7c361b031ea3bacaab4f95f054`。
- 配置实证：生成的 `config.json` 中实际实例为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`，`unified-trigger`、512x8、train25%、target_mask_bits=4、BTB8192，source-relative/timely/FEC-BTB/ideal-FEC-BTB/victim-BTB 关闭。
- Smoke：benchbase-noop SID0，100K warmup + 500K measurement，SQL-on/off 各 1/1 完成；SQL-on fills=749、commits=2656、correct=1788、mispredicts=868、rate=0.326807，SQL event=2656 且 `(tid,seq_num)` 唯一、offset 0..3、`fetch_tick>=fill_tick`；SQL-off fills=577、commits=1675、correct=1112、mispredicts=563。两 arm 只作 instrumentation/closure 验证，不作性能比较。
- 原始 CSV/validation/图：[CSV](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis/pdip-prefetch-branch-mispredict.csv)、[validation](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis/validation.json)、[offset PNG](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis/mispredict-by-offset.png)、[rate PNG](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis/mispredict-rate.png)。
- Formal FEC branch mispred 汇总：11 个 workload 共 `18,885,032` 个 FEC 行 control commits、`4,067,071` 个 mispred，pooled rate `21.536%`；BaseFec 为 `21.635%`，mask successor 合计为 `21.352%`。`Return`/`DirectCond` 占 mispred 的 `61.424%`/`26.101%`，cause 以 `Resteer` `55.577%` 和 `BtbTargetMiss` `38.200%` 为主。逐 workload 最高 `tomcat.dacapo-new` `31.943%`，最低 `benchbase-tpcc2.no_security_features` `11.763%`。
- 覆盖与收益边界：总提交指令为 `1,100,000,029`；FEC 行 control commits 占 `1.717%`，FEC 行 mispred 占 `0.370%`，后者占 core 总 branch mispred 的 `10.65%`。因此 branch-prediction 侧直接覆盖范围较小；但 `pdipPrefetchFilledLines` 是 line residency 数量，不能作为指令覆盖率，也不能单独否定 L1I 预热对普通指令或 frontend stall 的潜在收益。若反事实地把所有 FEC mispred 消除并假设每次代价 10 cycles， pooled speedup 上限约 `2.119%`；这是敏感性模型，不是实测结果。
- 预热收益限制：formal 只有 PDIP treatment，没有 matched PDIP-disabled baseline；必须进一步比较 L1I demand miss/refill、frontend stall cycles、总 cycles 和 IPC，才能判断真实预热收益，当前不发布 speedup 或因果结论。
- FEC branch mispred 分析：[报告](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/FEC_BRANCH_MISPRED_ANALYSIS.md)、[summary CSV](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/fec-branch-mispred-summary.csv)、[summary JSON](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/fec-branch-mispred-summary.json)。重跑命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_fec_branch_mispred.py --branch-csv results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/pdip-prefetch-branch-mispredict.csv --ipc-csv results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/ipc-analysis.csv --out results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal`。
- Formal raw IPC：11/11 固定 workload/SimPoint，10M warmup + 100M measurement，SQL-off，所有日志各有一个 `end of SimPoint interval`，stats/config 非空。core1 IPC：benchbase-noop `0.359289`、smallbank `0.364894`、tatp `0.392812`、sibench `0.419597`、voter `0.604272`、kafka `0.730906`、twitter `0.741421`、ycsb `0.788377`、tomcat `0.802586`、tpcc2 `0.820038`、verilator `0.962929`。
- IPC 证据：[IPC 分析](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/IPC_ANALYSIS.md)、[CSV](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/ipc-analysis.csv)、[PNG](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/ipc-by-workload.png)、[PDF](06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/ipc-by-workload.pdf)。IPC 用最终 stats block 的 committed instructions/cycles 重算，与 stats IPC 最大误差 `4.21e-7`。
- IPC 复核命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_formal_ipc.py --root results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/formal --out results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal`。
- 解释边界：只有 PDIP treatment，没有同 binary、同 SimPoint、同 warmup/measurement 的 PDIP-disabled baseline，因此不发布 IPC speedup、差值或 GeoMean。该轮是直接 runner 完成，没有统一 `run-status.json`，所以 per-workload IPC 作为 raw diagnostic，不注册 reusable formal version。
<!-- pdip-branch-mispredict:pdip-prefetch-branch-mispredict-v1-20261007-211946:end -->

<!-- fdip-pdip-crft-idempotent:fdip-pdip-crft-idempotent-tpcc2-20261007-212544:begin -->
## 已完成：FDIP listener 幂等修复后三结构对照（fdip-pdip-crft-idempotent-tpcc2-20261007-212544）

- 类别：06_running；记录：[EXPERIMENT.md](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/EXPERIMENT.md)。`CART` 在当前仓库没有对应实现，按确认使用 `CRFT`（`CallRegionPrefetcher`）。
- 源码/build：`99948df2b3`，修复 `FetchDirectedPrefetcher::regProbeListeners()` 的 CPU FTQ listener 幂等注册；`scons build/X86/gem5.fast -j8` 通过；冻结 binary SHA256 为 `55fd9225e8fded677b889f18fe6c2e24e509830eb69a8b88c1556b8b5a5527b5`。
- 结构：同一 TPCC2 SID2、measurement core1、BTB8192、同一 kernel/disk/checkpoint/SimPoint；FDIP、FDIP+PDIP（unified-trigger 512x8/tag10/train25%/2 targets）和 FDIP+CRFT（`[FDIP,CRFT]`，CRFT 512x8）均使用同一修复后 binary。
- Smoke：3/3，100K instructions，exit0，均有 `end of short instruction test`；配置实例、FDIP 参数、cache accepted/requestor、Multi dequeue/drop、PDIP lifecycle 和 CRFT lookup/request/acceptance closures 全部通过。原始比较：[CSV](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/validation-smoke/comparison.csv)、[validation](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/validation-smoke/validation.json)。
- Formal：3/3，TPCC2 SID2，1M warmup + 1M measurement，三臂并行，均 exit0；每臂各有唯一 `end of warmup, starting to simulate SimPoint` 和 `end of SimPoint interval`，所有 required files 非空，无本实验残留进程。正式分析：[CSV](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/analysis/comparison.csv)、[validation](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/analysis/validation.json)、[PNG](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/analysis/comparison.png)、[PDF](06_running/fdip-pdip-crft-idempotent-tpcc2-20261007-212544/analysis/comparison.pdf)。
- 正式结果：FDIP `IPC=0.469887`、`cycles=2,128,169`、L1I misses=`11,702`；FDIP+PDIP `IPC=0.430181`、`cycles=2,324,607`、L1I misses=`12,863`，相对 FDIP 为 `-8.450% IPC / +9.230% cycles / +9.921% misses`；FDIP+CRFT `IPC=0.507526`、`cycles=1,970,342`、L1I misses=`10,190`，相对 FDIP 为 `+8.010% IPC / -7.416% cycles / -12.921% misses`。
- 事件闭合：PDIP `queue-issued=1,016=accepted 974+dropped 42`，fills=`974`；CRFT `lookups=108,581=hits 37,820+misses 70,761`，translation requests `43,998=data 43,996+targets 2`。FDIP/Multi/accepted requestor 闭合和三臂 FDIP 参数一致性全部通过。
- 解释边界：这是修复后二进制、单一 TPCC2 SimPoint 的结果；`pfUseful` 是 measurement-window 局部观察，不是严格准确率。实际 CRFT 配置为 `on_miss=true`、decoder-backed `fec_btb`、virtual-address mode、4-entry request budget；PDIP 为 `on_miss=false`、无 FEC Bloom filter、physical-target encoding、unified-trigger table，因此两臂不是单一算法变量的隔离实验，不能把本轮差值当作跨 workload speedup 或 GeoMean。当前仓库没有 CART 实现，CRFT（`CallRegionPrefetcher`）是对应比较臂。
<!-- fdip-pdip-crft-idempotent:fdip-pdip-crft-idempotent-tpcc2-20261007-212544:end -->

<!-- fdip-pdip-timeliness:fdip-pdip-unified-nosql-11workload-20261008-160802:begin -->
## FDIP / FDIP+PDIP 11-workload及时性代理指标

- 实验：[fdip-pdip-unified-nosql-11workload-20261008-160802](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/EXPERIMENT.md)，正式组 22/22 完成，SQL-off；已按用户要求归档为最新 baseline measurement。
- gem5 没有在该组中记录每个预取请求的 request-to-fill 延迟。这里报告 L1I `MultiPrefetcher` wrapper 的 `pfLate / pfIssued`：`pfLate=pfHitInCache+pfHitInMSHR+pfHitInWB`，表示预取包出队时目标已在 cache、MSHR 或 write buffer，属于晚到/重复请求代理。
- FDIP-only：issued=`132,873,588`，late=`32,280,758`（`24.294%`）；FDIP+PDIP：issued=`137,890,862`，late=`32,621,636`（`23.658%`）。late 比率降低 `0.637` 个百分点，但 late 绝对数增加 `340,878`，且总 issued 增加约 `3.78%`，不能据此声称组合整体及时性改善。
- late 来源中，MSHR 命中占 FDIP-only 的 `98.49%`、组合的 `97.93%`；cache 命中分别为 `1.49%`、`2.02%`，write buffer 均低于 `0.05%`。
- Per-workload late rate（FDIP-only -> FDIP+PDIP）：noop `27.57% -> 26.87%`；sibench `19.02% -> 18.47%`；smallbank `25.51% -> 24.46%`；tatp `21.91% -> 21.14%`；tpcc2 `35.70% -> 33.61%`；twitter `24.81% -> 25.19%`；voter `24.80% -> 24.66%`；ycsb `25.50% -> 24.85%`；kafka `13.34% -> 14.47%`；tomcat `8.54% -> 8.09%`；verilator `32.87% -> 32.56%`。
- wrapper 的 `pfHit*` 统计不能分配给 FDIP/PDIP 子对象，因此没有 PDIP-only late rate。late proxy 也不代表非 late 请求一定在需求前完成填充。逐 workload 数据：[CSV](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/per-workload.csv)；图：[PNG](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/late-rate.png)、[PDF](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/late-rate.pdf)。
<!-- fdip-pdip-timeliness:fdip-pdip-unified-nosql-11workload-20261008-160802:end -->

<!-- baseline:fdip-pdip-unified-nosql-11workload-20261008-160802:begin -->
## 最新 baseline：FDIP 与 FDIP+PDIP T0（2026-10-08）

- 用户指定本组作为当前最新 baseline。两组各 11/11，共 22/22 完成；失败/重试 0、SQL 文件 0、残留 runner/gem5 0，所有 final stats、实际配置、ROI 与生命周期闭合通过。
- 正式运行时间：`2026-10-08T16:15:56+08:00` 至 `2026-10-08T18:41:06+08:00`；按用户请求于当日归档。保留全部 raw run、冻结 binary、launcher 证据、smoke、CSV/JSON/图。
- 目录：[完整归档](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/)、[最新入口](01_baseline/latest-fdip-pdip/)、[版本登记](01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json)。`formal/<workload>/fdip/` 为 FDIP-only，`formal/<workload>/pdip/` 为 FDIP+PDIP。
- baseline 定义仍为 `fdip-pdip-unified-trigger-v1`：unified-trigger、512x8、tag10、训练25%、2 targets、BTB8192；source-relative/timely/FEC-BTB/ideal-FEC-BTB/victim-BTB 关闭。10M warmup / 100M measurement，目标 core1，jobs16，timeout86400。
- Binary SHA256：`1e179dae77ea62eb1144fa5ed01235f738875dbdf175bb8d6a81c7d8fe598503`。70 个外部 workload/checkpoint/SimPoint 输入已独立重算 SHA256 并与历史冻结指纹一致，registry 另记录 22 个 raw run 的配置、统计和日志指纹；不复用旧性能数据。历史 quick-points 的其他列不代表本轮性能或本轮 SimPoint 权重。
- 最新入口替代的是测量版本，旧 baseline 原始数据和旧 registry 保留。源码/二进制、workload/SimPoint、配置或区间变化后必须重测。构建时的 dirty patch 未保存，重现应保留归档 executable，不能仅靠 source commit 重建。
- 汇总和全部逐 workload 数值：[CSV](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/per-workload.csv)、[JSON](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/aggregate.json)、[IPC 图](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/ipc-speedup.png)、[late 图](01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802/formal/analysis/late-rate.png)。前述 useful/accuracy/late 统计口径不变。
- 历史 launch 命令保存在归档 `launch-formal.sh`、`launch-command.sh` 和 `EXPERIMENT.md`；原 `06_running/` 路径为兼容链接，不保存重复数据。重新运行必须另建 ID/目录并由用户执行 wrapper；本次仅归档，不启动实验。

归档复核和分析（从 `/data1/GB/gem5` 执行，输出到临时目录以保留已归档的派生文件）：

```bash
python3 -m json.tool results/prefetch_reproduction/01_baseline/latest-fdip-pdip/run-status.json
python3 util/prefetch_reproduction/plots/01_baseline/analyze_fdip_pdip_unified_formal.py --root results/prefetch_reproduction/01_baseline/latest-fdip-pdip/formal --out /tmp/fdip-pdip-baseline-analysis-verification-20261008
```

分析命令同时生成逐 workload CSV、aggregate JSON 以及 IPC/late PNG/PDF。复核应与归档的 CSV/JSON 一致。
<!-- baseline:fdip-pdip-unified-nosql-11workload-20261008-160802:end -->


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


## pdip-redirect-margin-smoke-20261012-175836：rejected development smoke

- 状态：rejected；仅本轮开发短测试，无性能/aggregate复用。
- 原因：入队前未清理已失效事件，可能在容量替换时挤掉更老有效trigger。
- 替代：`pdip-redirect-margin-final-smoke-20261012-183023`；已修复、重建并在新目录重新验证；开发测试artifact按仓库规则清理。


## pdip-redirect-margin-100k-smoke-20261012-182103：rejected development smoke

- 状态：rejected；仅本轮开发短测试，无性能/aggregate复用。
- 原因：入队前未清理已失效事件，可能在容量替换时挤掉更老有效trigger。
- 替代：`pdip-redirect-margin-final-smoke-20261012-183023`；已修复、重建并在新目录重新验证；开发测试artifact按仓库规则清理。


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


## pdip-redirect-margin-pair-v1-20261012-185345：未启动的paired计划已被替代

- 状态：superseded without execution，0/22；用户明确只运行buf trigger。
- 替代：[pdip-redirect-margin-buf-v1-20261012-191723](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/EXPERIMENT.md)，单臂11任务；旧launch-user.sh已停用。旧预检、冻结文件及dry-run记录保留，无T0/正式gem5运行。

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
#### 追问复核：旧 buf 的约4.22%下降原因（2026-10-13，Asia/Shanghai）

本次复核不启动模拟、不修改simulator/统计。既有三臂诊断的36个raw/provenance/binary/script hash均经归档路径映射重新读取并匹配；250个原始计数直接从三个run最终stats block核对，三份CSV与独立Decimal验收hash一致。旧paired Kafka actual PDIP config只有`buffered_trigger_training=false→true`不同，故它是同binary buffer开关对照；后来的redirect+10和当前源FTQ修正版均属不同binary历史参考。

两次约−4.22%必须区分：Oct11 FTQ snapshot buf IPC0.700038231188（T0=0.730906096028，−4.223233%）；Oct12 redirect+10 buf IPC0.700054476839（−4.221010%）。前者没有当前redirect缺失则跳过lookup的逻辑，不能用后者75.521%的no-source查询门控解释前者。

**旧snapshot版的明确机制限制**：每个FTQ push一次，6项不等于6个独立branch，held resteer/last-taken会重复占槽；refill时才选此刻剩余历史，满足`miss−snapshot>=refill−miss`的snapshot到refill时年龄至少2倍miss服务时长，可能已经被新FTQ挤掉。同地址较早snapshot只改变timing标签，不改变unified-trigger地址key，不能保证未来issue提前；更早的不同地址又可能降低target路径条件性。Kafka selected222,853=timely160,324+fallback62,529，noEligible158,267，即71.942%的selected被判timely、41.527%的选择事件无eligible；fallback仍可训练，noEligible仍回退state.trigger。上述都是源码限制/选择观察，不是最终训练分类或IPC因果证明。

| Kafka SID2，最终ROI | T0 | 旧snapshot buf |
| --- | ---: | ---: |
| tableLookups | 89,197,675 | 95,280,687 |
| trainingEvents | 6,242 | 6,038 |
| candidates | 50,400,621 | 57,657,204 |
| PFQ enqueued | 301,014 | 398,636 |
| accepted | 206,934 | 284,102 |
| timelyUseful | 88,652 | 98,191 |
| lateUseful | 12,440 | 13,117 |
| unused | 105,825 | 172,772 |
| PDIP mean PQ wait cycles | 5.252456 | 4.019073 |
| PDIP mean acceptance→fill cycles | 18.135247 | 16.961323 |
| FDIP+PDIP accepted | 3,732,549 | 4,332,654 |
| L1I replacements | 3,899,967 | 4,513,813 |
| PDIP row replacements | 7 | 10 |

旧buf新增accepted77,168，unused净增66,947，其差分比86.7549%；这是两个run的计数差分，不能把它解读为逐一配对后“新增请求中86.75%无用”。accuracy48.852%→39.179%，timelyRate87.694%→88.216%；请求精度降低、total accepted增加16.078%、L1I替换增加15.742%，符合额外请求/替换压力候选。然而平均PDIP PQ和fill均缩短、总Multi及时覆盖77.546%→79.643%上升，不能认定平均queue拥堵、整体及时覆盖下降或table容量是主因。

**最强的执行侧线索是固定100M全系统ROI中执行内容改变。** 旧buf比T0多6,032,860cycles（+4.409%）；用户态指令69,381,096→65,210,302，减少4,170,794，非用户态相应增加。Return1,752,894→1,937,191（+184,297），Return错误1,713,036→1,896,164（+183,128），typed committed总分支错误2,299,760→2,484,354（+184,594）；其他类型分支错误净增仅1,466，DirectCond错误497,643→487,643反而减少。Return错误率97.726160%→97.882140%，按`baseline_error_rate*delta_count + new_count*delta_error_rate`分解，新增Return错误180,106.38（98.3500%）来自数量项，3,021.62来自错误率项。因此不能把它解释为buf破坏RAS预测；原测量本来已有接近98%的Return错误率。

同期icache stall增加2,544,026cycles、SerializeStall增加2,400,741cycles、commitSquashedInsts增加6,887,806，L1D demand misses增加10.906%、平均demand miss84.752→97.423cycles。这些观察与更多系统/恢复/数据侧开销一致，但停顿可重叠，不能相加分摊6.03Mcycles。固定100M macro instructions包含用户和非用户态，不能保证相同Kafka用户工作量；更慢引发更多中断/调度，或相位/线程执行改变引发变慢，两种方向当前都缺事件证据。尚无法认定具体调度、GC、系统调用或cache污染根因。

当前Oct13源FTQ修正Kafka IPC0.730993261646，user instructions69,359,864、Return1,754,103、Return错误1,714,252、SerializeStall15,714,616，均接近T0；相对T0 total accepted反而下降0.618%，PDIP accepted636,164高于两版旧buf。这个跨binary观察支持优先调查lookup/关联及guest执行流，不能用“PDIP请求越多则IPC必然越低”解释旧回退，也不能据此隔离具体修复的贡献。

原有[三臂CSV](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/kafka-metrics.csv)、[诊断图](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/kafka-diagnosis.png)与[原始路径/计数](03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/kafka-diagnosis-20261013-124100/selected-raw-stats.csv)保留。本追问不新增measurement或总体汇总；重算命令沿用上面的诊断脚本、使用新的out。最终根因未闭合；下一步需同binary控制实验及按user/kernel/线程/PC的区间计数，把训练selected key、未来query、prefetch生命周期和关键miss连接起来。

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
### 已完成：源分支行/源FTQ时间修正后的 buf-trigger 单臂正式测量（2026-10-13）

状态：complete，已最终验收。用户 wrapper 于 `2026-10-13T16:03:18+08:00` 启动，`2026-10-13T18:31:58+08:00` 完成，wall time 2h28m40s；state=complete、exit0、11/11、failed0、timeout0、retry0。Sibench 于18:01:10、Smallbank 于18:31:48结束，均为北京时间。冻结分析器于 `2026-10-13T19:39:28.583727+08:00` 验收通过：27个冻结artifact hash、70个外部输入identity、actual config、每条run唯一SimPoint marker、exit0、10M/100M ROI、两stats块、FTQ/source/admission/selector-histogram/V2闭合、无SQL artifact及无本实验wrapper/runner/gem5残留。 原始输出保留当前路径，归档03_diagnostics待后续处理。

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
python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/analysis-recheck-20261013-1950
~~~

产物：[验收JSON](06_running/pdip-source-line-buf-v1-20261013-155021/analysis/validation.json)、[逐workload CSV](06_running/pdip-source-line-buf-v1-20261013-155021/analysis/per-workload.csv)、[PNG](06_running/pdip-source-line-buf-v1-20261013-155021/analysis/buffer-on.png)、[PDF](06_running/pdip-source-line-buf-v1-20261013-155021/analysis/buffer-on.pdf)。分析器要求新的--out；复查时若示例复查输出目录已存在，换成新时间戳，不覆盖当前analysis。原launch仅为执行记录，不重复启动。

| workload | SID | 原始 IPC | accuracy | timelyRate | source mismatch / observed |
| --- | ---: | ---: | ---: | ---: | ---: |
| `verilator` | 0 | 0.967685 | 82.13% | 98.37% | 36.80% |
| `kafka.final` | 2 | 0.730993 | 60.77% | 98.77% | 3.42% |
| `benchbase-tpcc2.no_security_features` | 2 | 0.798063 | 36.14% | 96.85% | 7.98% |
| `tomcat.dacapo-new` | 1 | 0.798204 | 64.26% | 98.13% | 2.82% |
| `benchbase-ycsb` | 3 | 0.801636 | 86.21% | 98.06% | 9.81% |
| `benchbase-twitter` | 3 | 0.733800 | 88.39% | 98.98% | 10.30% |
| `benchbase-voter` | 3 | 0.606981 | 88.76% | 98.48% | 12.67% |
| `benchbase-smallbank` | 1 | 0.377680 | 69.23% | 96.43% | 22.14% |
| `benchbase-tatp` | 0 | 0.398265 | 71.26% | 97.23% | 20.85% |
| `benchbase-sibench` | 0 | 0.417845 | 74.91% | 97.67% | 18.82% |
| `benchbase-noop` | 0 | 0.381699 | 63.87% | 95.55% | 25.26% |

| workload | observed | source bound | source mismatch | selected | timely selected | fallback | trainingEvents | pending |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `verilator` | 4,536,684 | 2,867,175 | 1,669,509 | 486,110 | 482,879 | 3,231 | 6,794 | 3 |
| `kafka.final` | 957,720 | 924,961 | 32,759 | 363,005 | 362,137 | 868 | 3,260 | 41 |
| `benchbase-tpcc2.no_security_features` | 1,230,291 | 1,132,155 | 98,136 | 291,563 | 289,146 | 2,417 | 11,547 | 62 |
| `tomcat.dacapo-new` | 682,516 | 663,268 | 19,248 | 229,730 | 229,351 | 379 | 2,799 | 27 |
| `benchbase-ycsb` | 898,568 | 810,416 | 88,152 | 758,676 | 758,612 | 64 | 4,688 | 11 |
| `benchbase-twitter` | 976,444 | 875,864 | 100,580 | 786,784 | 786,749 | 35 | 8,363 | 6 |
| `benchbase-voter` | 1,057,223 | 923,259 | 133,964 | 903,832 | 900,066 | 3,766 | 11,264 | 34 |
| `benchbase-smallbank` | 4,612,229 | 3,591,267 | 1,020,962 | 2,076,985 | 2,068,715 | 8,270 | 27,064 | 72 |
| `benchbase-tatp` | 3,637,015 | 2,878,606 | 758,409 | 1,979,893 | 1,976,486 | 3,407 | 18,687 | 33 |
| `benchbase-sibench` | 3,293,163 | 2,673,455 | 619,708 | 2,234,839 | 2,233,904 | 935 | 20,164 | 27 |
| `benchbase-noop` | 3,398,979 | 2,540,413 | 858,566 | 1,222,030 | 1,205,586 | 16,444 | 20,995 | 33 |

数据口径：core1最终measurement块；IPC=commitStats0.numInsts/numCycles，accuracy=(V2 timelyUseful+lateUseful)/accepted，timelyRate=timelyUseful/(timelyUseful+lateUseful)。

完整11点原始事件合计：source observed25,280,832=bound19,880,839+missing0+mismatch5,399,993；mismatch/observed=21.3600%。选择11,333,447=timely11,293,631+fallback39,816，timely/selected=99.6487%；选择发生在FEC与最终训练gate前，不能当作最终训练及时率或实际请求及时率。noEligibleHistory35,082、noSourceTraining2,098、originalRedirect0，criticalBlocks548,055、trainingEvents135,625。

请求合计：queueIssued21,020,827=accepted20,713,428+dropped307,399；accepted20,713,428=acceptedRefills20,713,426+outstandingInflight2。V2 accepted20,713,428=timelyUseful14,293,909+lateUseful416,527+unused6,002,643+pending349；otherClosed0、unknown0。Pending是ROI结束尚未决的生命周期结果，不等于仍有gem5进程；其中inflight2，其余已fill但尚未终结。原始分子分母相加的pooled accuracy=71.0188%、timelyRate=97.1685%、timely/accepted=69.0079%，均非GeoMean或baseline提升。完整逐workload值见CSV。

解读：当前有用请求的及时比例较高（95.55%–98.98%），但TPCC2 accuracy仅36.14%，其366,643/574,210=63.85% accepted请求判为unused；timelyRate高不能替代accuracy。Verilator source mismatch为1,669,509/4,536,684=36.80%，值得优先追踪源FTQ key/time不匹配的事件。Mismatch计数混合key/time不兼容，本轮SQL关闭且没有逐事件归因，不能断言是BTB错误或将其等同于被跳过的训练。

范围与限制：仅buffer-on、11个固定代表SimPoint；6条refill时历史、固定+10cycles，未验证候选冻结/cache-ready/动态PQ/context/source-relative方案。当前没有同binary的buffer-off/T0测量，不计算相对IPC/speedup/GeoMean，不复用旧binary或rejected组，不登记reusable baseline。

#### 用户请求：当前 IPC 与历史共同 T0 baseline 的区别（2026-10-13）

已对比登记baseline `fdip-pdip-unified-nosql-11workload-20261008-160802`（PDIP arm）与当前源行buf。两组均11/11验收通过，所有SimPoint SID、core1最终stats块及10M/100M ROI一致；70个外部输入内容SHA256的multiset一致（输入路径曾从data1迁到data2），本次沿用accepted输入指纹，没有重新读取全部大文件。基准11条run共55个登记raw文件hash复核通过。Binary不同：baseline `1e179dae77ea62eb1144fa5ed01235f738875dbdf175bb8d6a81c7d8fe598503`，current `d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`；因此是用户请求的跨binary历史逐workload参考，不注册为新baseline，不作为受控buf因果收益，不生成GeoMean。

IPC从原始`commitStats0.numInsts/numCycles`重算，差值=`100*(IPC_current/IPC_historical_T0-1)`。

| workload | T0 IPC | 当前buf IPC | 历史差值 |
| --- | ---: | ---: | ---: |
| `verilator` | 0.962929 | 0.967685 | +0.494% |
| `kafka.final` | 0.730906 | 0.730993 | +0.012% |
| `benchbase-tpcc2.no_security_features` | 0.820038 | 0.798063 | -2.680% |
| `tomcat.dacapo-new` | 0.802586 | 0.798204 | -0.546% |
| `benchbase-ycsb` | 0.788377 | 0.801636 | +1.682% |
| `benchbase-twitter` | 0.741421 | 0.733800 | -1.028% |
| `benchbase-voter` | 0.604272 | 0.606981 | +0.448% |
| `benchbase-smallbank` | 0.364894 | 0.377680 | +3.504% |
| `benchbase-tatp` | 0.392812 | 0.398265 | +1.388% |
| `benchbase-sibench` | 0.419597 | 0.417845 | -0.418% |
| `benchbase-noop` | 0.359289 | 0.381699 | +6.237% |

7项增加、4项下降。历史T0另一次已验收测量 `pdip-buffered-refill-pair-v1-20261011-233254/t0` 的原始instructions/cycles在11项上均精确等于登记baseline，同时具有V2请求统计；以下辅助计数取自这版T0，对照当前buf，88个stats/config/log/exit原始hash均与两组accepted证据匹配。旧T0 wrapper的orphaned状态仍保留，其子任务恢复验收沿用既有completion-reconciliation，不伪造wrapper exit。

| workload | Δtotal cycles | Δfetch icache stall cycles | ΔFEC decode stall cycles | ΔL1I replacements | Δcommit branch mispredicts |
| --- | ---: | ---: | ---: | ---: | ---: |
| `verilator` | -0.492% | -1.513% | -32.260% | -0.137% | +0.370% |
| `kafka.final` | -0.012% | +0.291% | -17.569% | -0.648% | -0.375% |
| `benchbase-tpcc2.no_security_features` | +2.754% | +2.133% | -4.016% | +22.816% | +1.249% |
| `tomcat.dacapo-new` | +0.549% | +1.094% | -21.953% | +4.709% | +0.955% |
| `benchbase-ycsb` | -1.654% | -1.418% | -56.114% | -1.397% | -0.426% |
| `benchbase-twitter` | +1.039% | -0.610% | -25.768% | -0.905% | +0.858% |
| `benchbase-voter` | -0.446% | -0.580% | -27.969% | -1.013% | +0.377% |
| `benchbase-smallbank` | -3.385% | -7.585% | -65.325% | -0.037% | -0.719% |
| `benchbase-tatp` | -1.369% | -4.585% | -62.416% | +0.077% | -0.170% |
| `benchbase-sibench` | +0.419% | -3.208% | -57.850% | -0.786% | -0.039% |
| `benchbase-noop` | -5.871% | -11.055% | -66.812% | +0.006% | -0.122% |

解读：

- Noop IPC历史差值+6.237%，total cycles278,327,483→261,986,410，减少16,341,073；fetchStats0.icacheStallCycles减少11.055%、FEC decode stall减少66.812%；commit branch mispredicts变化仅-0.122%。Smallbank IPC+3.504%，total cycles减少9,277,441，取指cache stall减少7.585%、FEC stall减少65.325%。这些观察符合前端等待缓解方向，但跨binary对照不能隔离是哪项修改产生收益。
- TPCC2 IPC-2.680%，total cycles增加3,357,832；取指cache stall+2.133%、L1I replacements+22.816%、commit branch mispredicts+1.249%。Accepted169,810→574,210，unused105,709→366,643；V2 accuracy37.743%→36.137%，尽管timelyRate88.023%→96.852%。预取流量/替换压力是需要验证的候选，尚未证明污染是回退根因；单靠FEC减少4.016%解释不了total cycles增长。
- Twitter IPC-1.028%、Sibench-0.418%，各自fetch icache stall仍减少0.610%/3.208%，FEC stall减少25.768%/57.850%；说明局部停顿指标与总执行cycles不能等同，计数器存在重叠，也未覆盖全部后端等待。KafkaIPC差值仅+0.011926%，可表述为几乎持平，不能单次测量宣称显著改善。
- 历史T0的unified-trigger查询/训练使用FTQ插入时保存的resteer/last-taken `state.trigger`；这不同于当前FTQ自身的出口分支行或start/NIP key。当前源码把unified-trigger lookup改为当前FTQ自身key，并由6条实际redirect源分支行/源FTQ查询时间历史在refill时选择训练key，固定+10cycles提前量、无有效源则跳过。因此本次历史比较同时包含lookup语义变化和训练选择变化。25% sampling仍保持，但实际trainingEvents397,281→135,625，accepted9,898,382→20,713,428；训练gate覆盖、关联、lookup hit与请求过滤一起变化，“训练减少/及时率提高”都不能单独证明IPC改善。

证据：[IPC逐workload CSV](06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/per-workload.csv)、[IPC图PNG](06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/ipc-comparison.png)、[PDF](06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/ipc-comparison.pdf)、[历史比较验收](06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/validation.json)、[辅助逐workload计数](06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/diagnostic-counts.csv)、[辅助raw hash](06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/diagnostic-provenance.json)。计数路径：core1 `fetchStats0.icacheStallCycles`、`commit.branchMispredicts`、L1I `replacements`、core1 PDIP `fecDecodeStallCycles`及V2。

此次为只读结果分析/绘图，不适用launch/build/smoke，没有启动模拟。复查IPC/CSV/figure命令（新out，已有目录拒绝覆盖）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_redirect_margin_ipc.py \
  --registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json \
  --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 \
  --buf-root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 \
  --buf-analysis results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/analysis \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-recheck-20261013-2020
```

要确认当前buf的受控IPC效果，须同当前binary重测buffer-off/T0、保持相同config/input/ROI，只改变buffer开关；本次没有准备或启动新正式组。

#### 用户请求：只换 trigger 为什么 PDIP 请求增加（2026-10-13 20:23，Asia/Shanghai）

这是同一11点测量的只读诊断，没有启动gem5或更改模拟源码/统计。输入仍为accepted Oct11 T0与当前Oct13 buf；88个stats/config/log/exit raw hash再次匹配accepted证据，两冻结binary hash匹配，70个外部输入内容指纹一致。每个workload均检查core1最终measurement块、actual config、ROI、唯一completion marker，以及candidate/PFQ/admission/outcome/Multi闭合。完整逐workload每级计数见CSV；无GeoMean、受控因果归因或baseline登记。旧T0 wrapper的orphaned状态及恢复验收依据不变。

**源码定位：此次历史比较不只改变训练trigger。** 根据Oct11 `source/commit.txt`的`cb16ed33417ddac06c6c26e6a60bbefa27df58fd`和`source/working-source.patch`在内存中重建pdip.cc，preimage逐行匹配、postimage git blob=`daf13946b5b51a48603eaac941743991fb57b80f`，SHA256=`32ccf66934b8e6f12c4e45d97523b82d693d9960c7e080a4dd81dab3a725e1da`。当前pdip.cc hash与本次冻结source hash一致。两版`predictorKey`、`issueTargets`和`enqueue`完全相同，但`lookupKey`、`trainingKey`、redirect来源及buffer选择不同。

- 旧T0 `lookupKey(unified-trigger)`返回`predictorKey(state.trigger,...)`，而predictorKey直接返回trigger；`state.trigger`在resteer后24个FTQ使用同一源，之后使用last-taken。训练也使用这个插入快照。
- 当前`lookupKey(unified-trigger)`返回FTQ自身的lookup：有出口分支时为出口分支行，否则start/NIP行。训练从最多6条实际redirect中选源分支行，按真实源FTQ query tick选择提前量。**旧版反复查询同一held trigger和新版按每个FTQ自身行查询不能视为同一查询流。** 新binary即使buffer-off也采用新lookupKey实现；同binary off/on对照可隔离buffer开关，但不能单独归因新旧lookup实现的历史差异。
- `resteerPath`没有改变direct模式发出置信度门限。当前direct模式会发出存储的base target及mask successor，confidence过滤和usefulness feedback只在source-relative模式生效；本次该模式关闭。新target的confidence=0并不阻止本次direct模式发出。两slots、mask4、PFQ40、latency1cycle、cacheSnoop及MSHR门限配置未放宽。

**已观测的放大位置是过滤后的PFQ入队和cache admission，不是更多查表/候选。** 完整11点原始计数之和：lookups1,348,939,254→1,352,258,912，hits661,657,918→301,062,945，candidates1,236,529,190→527,584,332；PFQ enqueued15,572,239→28,008,022，dequeued11,672,458→21,020,827，accepted9,898,382→20,713,428，admission duplicateDropped1,774,076→307,399。旧T0有3次ROI dequeued属于PFQ-stage carry-in，stage计数`pfqDequeued`=11,672,455；不能要求ROI enqueued与lifecycle dequeued直接相减闭合。当前PFQ pending7，request outcome pending349，二者语义不同。

TPCC2流水线提供更直接的例子：

| core1 PDIP指标 | 历史T0 | 当前buf |
| --- | ---: | ---: |
| tableLookups | 84,636,733 | 86,923,703 |
| predictorHits | 37,199,389 | 30,733,974 |
| candidates | 63,390,010 | 50,443,287 |
| cache/MSHR snoop filtered | 62,603,668 | 49,412,912 |
| PFQ merged | 567,561 | 330,477 |
| PFQ enqueued | 218,781 | 699,898 |
| enqueued / candidates | 0.3451% | 1.3875% |
| PFQ canceled | 38,967 | 120,218 |
| dequeued | 179,814 | 579,680 |
| admission duplicateDropped | 10,004 | 5,470 |
| accepted | 169,810 | 574,210 |
| timelyUseful | 56,415 | 200,972 |
| lateUseful | 7,676 | 6,533 |
| unused | 105,709 | 366,643 |

两组candidate均严格等于filtered+merged+enqueued；入队概率提高约4倍，故candidate减少20.42%仍可产生3.20倍enqueue和3.38倍accepted。不是candidate减少本身产生流量，而是候选地址、发出时刻及cache/inflight状态组成改变了通过率。源码`enqueue`在目标已经inCache或inMissQueue时过滤；更早/不同的关联可能在目标仍不存在时通过，旧的晚查询或重复查询则更容易被过滤。该机制与统计方向一致，但本次没有逐事件配对，不能量化提前量、目标集合、cache替换、wrong-path、tag alias各自的贡献。

**PDIP增加还包含对FDIP的替代。** 两者共享L1I和MSHR，一个更早的PDIP请求可使后来的FDIP请求被合并或过滤。完整逐workloadaccepted如下，total为Multi V2 accepted，均已验证total=FDIP+PDIP：

| workload | T0 PDIP | 当前PDIP | T0 FDIP | 当前FDIP | T0 total | 当前total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 120,294 | 530,952 | 8,439,859 | 8,033,206 | 8,560,153 | 8,564,158 |
| kafka | 206,934 | 636,164 | 3,525,615 | 3,073,319 | 3,732,549 | 3,709,483 |
| tpcc2 | 169,810 | 574,210 | 1,697,253 | 1,745,974 | 1,867,063 | 2,320,184 |
| tomcat | 142,833 | 468,913 | 2,136,779 | 1,926,664 | 2,279,612 | 2,395,577 |
| ycsb | 324,009 | 744,390 | 6,898,914 | 6,418,106 | 7,222,923 | 7,162,496 |
| twitter | 414,628 | 734,615 | 6,657,297 | 6,282,132 | 7,071,925 | 7,016,747 |
| voter | 507,640 | 844,993 | 6,454,791 | 6,037,135 | 6,962,431 | 6,882,128 |
| smallbank | 2,480,875 | 5,296,430 | 16,730,141 | 14,156,001 | 19,211,016 | 19,452,431 |
| tatp | 2,239,042 | 4,674,862 | 15,603,349 | 13,346,778 | 17,842,391 | 18,021,640 |
| sibench | 2,059,236 | 3,394,621 | 16,073,660 | 14,729,427 | 18,132,896 | 18,124,048 |
| noop | 1,233,081 | 2,813,278 | 11,153,186 | 9,695,645 | 12,386,267 | 12,508,923 |

11点原始accepted合计：PDIP9,898,382→20,713,428，FDIP95,370,844→85,444,387，total105,269,226→106,157,815。这个加和仅用于核对请求组成，不能当作平均workload流量或performance speedup。Noop total只增加0.990%，Smallbank1.257%，Verilator0.047%；TPCC2 total则增加24.269%，Tomcat5.087%。因此“所有workload都出现翻倍的总预取流量”与观测不符。

更早trigger也可能跨越更多条件分支，其target被查询时尚不一定会执行；相同物理target可在多个trigger下存储，direct模式也没有unused触发的confidence衰减/无效化。代码允许这些机制，而不是证明本轮发生了哪一种。TPCC2 unused净增260,934、accepted净增404,400，accuracy37.743%→36.137%；同时L1I替换增加22.816%。这些是多余预取/替换压力的线索，尚未证明IPC回退的因果链。此处accepted指L1I检查cache/MSHR/WB后分配MSHR的请求，不能直接等同L2/LLC/DRAM访问或字节带宽。

产物：[逐workload流水线CSV](06_running/pdip-source-line-buf-v1-20261013-155021/trigger-traffic-diagnosis-20261013-2023/per-workload.csv)、[验收与源码证据](06_running/pdip-source-line-buf-v1-20261013-155021/trigger-traffic-diagnosis-20261013-2023/validation.json)、[函数差异](06_running/pdip-source-line-buf-v1-20261013-155021/trigger-traffic-diagnosis-20261013-2023/source-functions.diff)、[图PNG](06_running/pdip-source-line-buf-v1-20261013-155021/trigger-traffic-diagnosis-20261013-2023/trigger-traffic.png)、[PDF](06_running/pdip-source-line-buf-v1-20261013-155021/trigger-traffic-diagnosis-20261013-2023/trigger-traffic.pdf)。脚本AST检查、真实11点分析和图像目视检查通过；模拟launch/build/smoke不适用，未新增统计或运行实验。复查/CSV/figure使用同一命令，必须换成新的out：

```bash
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_trigger_traffic.py \
  --t0-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 \
  --buf-root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 \
  --accepted-diagnostic results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/ipc-baseline-comparison-20261013-2012/diagnostic-provenance.json \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/trigger-traffic-recheck-new
```

#### 用户请求：最新 buf 对历史 PDIP baseline 的全指标及 GeoMean（2026-10-13）

分析完成时间：`2026-10-13T22:04:16+08:00`。用户明确要求baseline对比及GeoMean，本节补充完整11点的**描述性历史汇总**，替代此前未计算GeoMean的报告范围；不把跨binary比值解释为buf开关的独立因果收益。模拟launch/build/smoke不适用于本次只读数据分析，未启动任何gem5。

最新buf为源分支行/源FTQ查询时间版本，buffer6、margin10cycles；accepted11/11、wrapper complete/exit0。Baseline IPC使用登记Oct8 T0；V2请求数/准确率/及时率使用accepted Oct11 T0，逐项验证其原始instructions、cycles和IPC与登记版本精确一致。三冻结binary分别为`1e179dae...`（登记T0）、`5661bb6e...`（T0 V2）、`d485ba83...`（最新buf）；full SHA256见validation.json。均core1最终第二stats块、10M warmup/100M measurement、相同11个SID、70外部输入内容指纹一致。224个artifact、binary、分析依赖文件hash重新读取，其中accepted原始文件逐个与登记hash匹配；22个V2任务两stats块生命周期、Multi/shared-demand/requestor闭合重新检查。无本实验残留进程；无SQL。旧T0 wrapper orphaned保留，22子任务的既有恢复验收策略不变。

口径：accuracy=100×(timelyUseful+lateUseful)/accepted；timelyRate=100×timelyUseful/(timelyUseful+lateUseful)。及时率分母是有用请求，排除unused；不是buffer选择及时比例。queueIssued=V2.dequeued=pdipQueueIssued，含最终duplicateDropped；accepted=V2.accepted=pdipAccepted，是L1I分配MSHR的真实接受请求，不能等同DRAM请求。

以下均为baseline → 最新buf；workload简写映射和SID保留于CSV。

| workload | IPC | IPC变化 | PDIP准确率 | PDIP及时率 | PDIP accepted |
| --- | ---: | ---: | ---: | ---: | ---: |
| verilator | 0.962929 → 0.967685 | +0.494% | 68.74% → 82.13% | 77.33% → 98.37% | 120,294 → 530,952 |
| kafka | 0.730906 → 0.730993 | +0.012% | 48.85% → 60.77% | 87.69% → 98.77% | 206,934 → 636,164 |
| tpcc2 | 0.820038 → 0.798063 | -2.680% | 37.74% → 36.14% | 88.02% → 96.85% | 169,810 → 574,210 |
| tomcat | 0.802586 → 0.798204 | -0.546% | 58.08% → 64.26% | 86.37% → 98.13% | 142,833 → 468,913 |
| ycsb | 0.788377 → 0.801636 | +1.682% | 87.07% → 86.21% | 75.21% → 98.06% | 324,009 → 744,390 |
| twitter | 0.741421 → 0.733800 | -1.028% | 86.91% → 88.39% | 83.13% → 98.98% | 414,628 → 734,615 |
| voter | 0.604272 → 0.606981 | +0.448% | 87.88% → 88.76% | 84.67% → 98.48% | 507,640 → 844,993 |
| smallbank | 0.364894 → 0.377680 | +3.504% | 62.72% → 69.23% | 78.07% → 96.43% | 2,480,875 → 5,296,430 |
| tatp | 0.392812 → 0.398265 | +1.388% | 66.82% → 71.26% | 79.93% → 97.23% | 2,239,042 → 4,674,862 |
| sibench | 0.419597 → 0.417845 | -0.418% | 66.43% → 74.91% | 78.36% → 97.67% | 2,059,236 → 3,394,621 |
| noop | 0.359289 → 0.381699 | +6.237% | 65.83% → 63.87% | 75.38% → 95.55% | 1,233,081 → 2,813,278 |

| workload | PDIP queueIssued：T0 → buf | FDIP accepted：T0 → buf | FDIP+PDIP accepted：T0 → buf |
| --- | ---: | ---: | ---: |
| verilator | 139,728 → 533,669 | 8,439,859 → 8,033,206 | 8,560,153 → 8,564,158 |
| kafka | 229,483 → 641,636 | 3,525,615 → 3,073,319 | 3,732,549 → 3,709,483 |
| tpcc2 | 179,814 → 579,680 | 1,697,253 → 1,745,974 | 1,867,063 → 2,320,184 |
| tomcat | 155,678 → 472,653 | 2,136,779 → 1,926,664 | 2,279,612 → 2,395,577 |
| ycsb | 417,461 → 750,239 | 6,898,914 → 6,418,106 | 7,222,923 → 7,162,496 |
| twitter | 500,199 → 739,199 | 6,657,297 → 6,282,132 | 7,071,925 → 7,016,747 |
| voter | 583,811 → 854,098 | 6,454,791 → 6,037,135 | 6,962,431 → 6,882,128 |
| smallbank | 2,947,083 → 5,401,554 | 16,730,141 → 14,156,001 | 19,211,016 → 19,452,431 |
| tatp | 2,623,243 → 4,754,091 | 15,603,349 → 13,346,778 | 17,842,391 → 18,021,640 |
| sibench | 2,423,267 → 3,436,931 | 16,073,660 → 14,729,427 | 18,132,896 → 18,124,048 |
| noop | 1,472,691 → 2,857,077 | 11,153,186 → 9,695,645 | 12,386,267 → 12,508,923 |

| 汇总定义/指标 | T0 | 最新buf | 变化 |
| --- | ---: | ---: | ---: |
| IPC比值GeoMean | 1.000000 | 1.008011 | +0.801% |
| PDIP accuracy：合计分子/合计分母 | 67.1935% | 71.0188% | +3.8253pp |
| PDIP timelyRate：合计分子/合计分母 | 79.1509% | 97.1685% | +18.0176pp |
| PDIP queueIssued：原始计数合计 | 11,672,458 | 21,020,827 | +80.089% |
| PDIP accepted：原始计数合计 | 9,898,382 | 20,713,428 | +109.261% |
| FDIP accepted：原始计数合计 | 95,370,844 | 85,444,387 | -10.408% |
| FDIP+PDIP accepted：原始计数合计 | 105,269,226 | 106,157,815 | +0.844% |
| PDIP accepted比值GeoMean | 1.000000 | 2.425723 | +142.572% |
| PDIP queueIssued比值GeoMean | 1.000000 | 2.111092 | +111.109% |
| FDIP+PDIP accepted比值GeoMean | 1.000000 | 1.024400 | +2.440% |
| PDIP accuracy比值GeoMean | 1.000000 | 1.068040 | +6.804% |
| PDIP timelyRate比值GeoMean | 1.000000 | 1.203587 | +20.359% |

GeoMean=exp(sum(log(buf/T0))/11)，11个固定代表SimPoint各workload等权，没有使用quick-points历史weight，不代表完整程序加权结果。IPC原始值不作算术平均；准确率/及时率主汇总使用分子分母相加，额外提供它们的归一化比值GeoMean（百分比变化，不是pp）。原始计数相加与归一化计数比值GeoMean是不同统计量。独立60位Decimal从instructions/cycles、outcome整数重算全部逐项比值及6种GeoMean，均与CSV/summary一致。

观察：7项IPC上升、4项下降，IPC GeoMean+0.801%；Noop+6.237%、Smallbank+3.504%，TPCC2−2.680%、Twitter−1.028%；Kafka+0.012%，几乎持平。PDIP accepted合计+109.261%，FDIP−10.408%，total仅+0.844%；不能把PDIP翻倍解释为总流量翻倍。PDIP pooled准确率+3.8253pp、及时率+18.0176pp，但Noop/TPCC2/YCSB准确率仍下降；及时率高不保证性能更高。历史对照包含新旧lookup语义和训练选择变化，尚无当前binary下的T0开关对照，不登记新reusable baseline。

产物：[逐workload CSV](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/per-workload.csv)、[汇总CSV](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/summary.csv)、[summary JSON](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/summary.json)、[raw hash/闭合验收](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/validation.json)、[独立Decimal验收](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/independent-validation.json)、[PNG](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/buf-baseline-comparison.png)、[PDF](06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205/buf-baseline-comparison.pdf)。图目视检查通过；脚本AST及diff检查通过。

复现验收/CSV/GeoMean/绘图同一命令（从仓库根目录执行，out必须新建；不启动模拟）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_buf_metrics.py \
  --registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json \
  --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 \
  --baseline-v2-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 \
  --buf-root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-recheck-new
```

#### 用户请求：准确率、及时率和 IPC speedup 三栏最新图（2026-10-13）

使用已验收的`baseline-metrics-20261013-2205`逐workload CSV/summary，重新检查其224个来源hash及独立Decimal验收中的CSV/summary hash；11/11完整点。图上两栏为T0/最新buf的PDIP准确率、及时率（百分数，最后一组为原始分子分母相加的Pooled），底栏为逐workload`100×(IPC_buf/IPC_T0−1)`及等权GeoMean+0.801%。所有bar标数值，正负speedup颜色区分；保留不同binary历史对照说明，不归因单独buf开关。

产物：[PNG](06_running/pdip-source-line-buf-v1-20261013-155021/latest-figure-20261013-2220/accuracy-timeliness-ipc-speedup.png)、[PDF](06_running/pdip-source-line-buf-v1-20261013-155021/latest-figure-20261013-2220/accuracy-timeliness-ipc-speedup.pdf)、[SVG](06_running/pdip-source-line-buf-v1-20261013-155021/latest-figure-20261013-2220/accuracy-timeliness-ipc-speedup.svg)、[图来源记录](06_running/pdip-source-line-buf-v1-20261013-155021/latest-figure-20261013-2220/figure-provenance.json)。目视无重叠/截断，脚本AST检查通过；未改模拟器、未启动实验。复现命令（out需为新路径）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_buf_summary.py \
  --input results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205 \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/latest-figure-recheck-new
```

#### 用户请求：当前四个性能下降点的机制分析（2026-10-13）

分析范围仍为已验收的11个固定SimPoint、core1最终第二stats块、10M/100M。最新source-line buf与历史T0跨binary，lookup和training选择均有变化；本节定位实际代价路径，不把相关计数写成buf独立因果结论。重新核对既有224个accepted来源hash，新增完整11点counter CSV，全部IPC使用独立60位Decimal复算；没有启动模拟或修改统计代码。CPU idle/rename/FDIP/walker的已冻结源码与两个版本一致，当前fetch/PDIP源码与本轮configured-source hash一致。

下表是buf−T0原始周期差，不是互斥的损失分解。`active tick=core.numCycles−core.idleCycles`由CPU源码的加法关系直接得到；Icache wait包含hit响应等待。ITLBwait是fetch状态计数，ITLB.exMisses和itb.walker流量则混合FDIP与demand，不得叫作纯demand TLB miss。

| workload | ΔCPU cycles | Δactive tick | Δidle | ΔIcache wait | ΔITLB wait | ΔSerializeStall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | -510,493 | -126,735 | -383,758 | -551,102 | +416,462 | -3,727 |
| kafka | -16,313 | +103,490 | -119,803 | +102,911 | -76,347 | +34,155 |
| tpcc2 | +3,357,832 | +2,699,593 | +658,239 | +768,885 | +730,278 | +356,729 |
| tomcat | +684,091 | +687,970 | -3,879 | +333,003 | +36,784 | +100,038 |
| ycsb | -2,097,941 | -1,444,567 | -653,374 | -596,970 | -1,001,769 | +149,216 |
| twitter | +1,400,840 | +3,037,978 | -1,637,138 | -257,877 | +3,224,728 | -7,514 |
| voter | -738,486 | -174,115 | -564,371 | -252,352 | -155,812 | -569,339 |
| smallbank | -9,277,441 | -5,339,911 | -3,937,530 | -6,589,398 | +1,671,642 | +85,296 |
| tatp | -3,485,407 | -2,373,821 | -1,111,586 | -3,425,256 | +1,038,204 | +228,979 |
| sibench | +999,602 | -83,542 | +1,083,144 | -2,388,612 | +1,152,600 | +1,575,830 |
| noop | -16,341,073 | -7,589,120 | -8,751,953 | -8,511,698 | +2,845,974 | +59,976 |

**TPCC2（IPC−2.680%）：四项中，额外无用填充和实际memory压力证据最强。** FDIP+PDIP accepted1,867,063→2,320,184（+453,121），unused860,433→1,179,458（+319,025），timelyUseful只增加120,656。PDIP自身新增accepted404,400、unused260,934，accuracy37.743%→36.137%；96.852%的timelyRate仅说明有用子集中大多数提前到达，不限制unused成本。L1I replacement+463,541，demand misses376,004→406,276（+30,272），新demand MSHR miss+10,409；共享demandMissEpisodes402,620→426,586，表明更多及时填充与更多未覆盖miss同时存在。memory controller readReqs674,368→748,989（+74,621），其中FDIP+PDIP读请求441,532→497,707（+56,175）；这次不仅是PDIP替代FDIP，确有下层请求增加。取指cache wait+768,885、ITLB wait+730,278、序列化+356,729、idle+658,239。静态路径是direct PDIP多目标无confidence发出门限，unused反馈不适用于direct；进入L1I后参与正常替换，增加不需要的目标可以挤出后续demand line。观测支持这条候选链，但未记录逐地址“prefetch插入→驱逐demand victim→victim再次miss”的证据，故不能宣布污染贡献已被量化。L1I noMSHR/noTargets仅增加4,406/701cycles，不能以“MSHR持续满”解释335.8万cycles回退；PDIP tableReplacements2,941→2,349也不支持表容量压力恶化。

**Twitter（IPC−1.028%）：新增代价主要定位在取指翻译路径，流量/缓存污染说法与本点观测不符。** total accepted−55,178、unused−42,493，L1I demand misses−75,807、新MSHR miss−12,602、replacement−67,787，cache wait−257,877，memory readReqs−122；而fetch ITLBwait10,984,077→14,208,805（+3,224,728）。idle减少1,637,138，实际active tick增加3,037,978，新增zero-commit样本2,678,147。Committed user instructions只少3,491，uops只多1,585，SerializeStall−7,514，执行混合变化很小。

更深机制：本轮PDIP物理目标不翻译，V2.translationStarted=0；FDIP仍在FTQInsert对虚拟行执行`translateTiming(...Execute)`，与demand fetch共享core1 ITLB/page walker。FDIP要在translation完成以后才用物理地址cache-snoop，因此cache已经被PDIP暖好、FDIP最终accepted减少，不代表其此前的translation消失。x86 walker存在在途walk时将新请求排到currStates尾部，前一walk完成以后才启动下一个，没有同页walk合并或demand优先逻辑。Twitter FDIP translationStarted136,499,675→135,672,222（数量少827,453），平均完成latency5.270→6.284cycles（+19.243%，包括hit、miss、成功、失败），共享ITLB exMisses2,812,717→3,056,610，ITB walker页表访问9,266,036→10,200,871。MMU-cache ITB新MSHR miss114,699→121,045，但每次下层miss平均服务只17.059→17.244cycles；ITB walker DRAM读仅157→163。这些把怀疑重点放到TLB命中/页集合与串行walker队列时序，而非DRAM带宽饱和。尚缺demand/FDIP分别的miss、walker入队深度/排队时间/服务时间及地址对照，不能证明多出的322万fetch等待中哪一部分由FDIP排在前面造成。FDIP取消FTQ translation只标canceled，未重写BaseMMU::Translation.squashed()，会继续walk后才丢弃结果；这是可放大队列竞争的已有机制，并非本轮新代码或已证实根因。

**Sibench（IPC−0.418%）：缓存收益被idle、翻译服务及序列化等待的变化抵消。** total accepted−8,848、unused−70,909，timelyUseful+226,366；L1I demand misses−210,048、cache wait−2,388,612，FEC stall−4,784,246。CPU cycles+999,602，而idle+1,083,144，扣除idle的active tick−83,542。这是严格的CPU计数加法关系，表明IPC回退净额来自更多计入分母的idle；idle是O3停止tick后wakeCPU补记的空档，不是OS睡眠计数，也不能直接叫cache miss停顿。仍需定位每段空档是等fetch translation、cache response、其他事件还是线程激活。

活动周期内，SerializeStall17,423,078→18,998,908（+1,575,830），serializing+tempSerializing遇到次数1,730,489→1,792,756（+62,267，3.598%）；rename在serialize-before遇到时停止新指令，等ROB空且instsInProgress=0才恢复，故这是实际ROB排空等待，不能直接当作“syscall变多”。ITLBwait+1,152,600，尽管共享ITLB misses−261,143，ITB MMU-cache新MSHR miss+20,043，DTB+38,666，L1D demand miss+25,144。FDIP平均translation10.280→10.817cycles。候选是页表/数据访问服务和串行边界导致更长无活动区间，现有计数无法把每个idle区间和ROB老指令/translation request关联起来。该点不支持“额外L1I预取冲垮缓存”或“更多TLB miss”作为统一解释。

**Tomcat（IPC−0.546%）：小幅取指响应和ROB排空代价，尚不能归结为缓存miss恶化。** total accepted+115,965、unused+93,347，timelyUseful只增加43,994；cache wait+333,003，SerializeStall+100,038，ITLBwait仅+36,784。L1I access+270,922，但demand miss只+1,191、新MSHR miss−3,294、MSHR服务latency总和−6,589,498ticks、MSHR blocked也下降；memory readReqs−486。fetch每次发起cache请求就可以进入IcacheWaitResponse，hit也会等待，所以cache stall增加不能推出更多长延迟miss。本点取指请求数及ICache squash+35,368、typed branch mispred+7,696的变化值得追踪；同时user instructions少453,922、uops多210,794，固定100M并非逐指令相同的执行流。静态机制/计数只支持响应时序、控制流/执行混合、ROB排空的候选组合，目前没有足够证据指定单一根因。

统计说明：这里的branch合计明确为`branchPred.mispredicted_0::total`；它与前节`commit.branchMispredicts`是不同口径，不能互换或把Return子项变化直接解释成RAS根因。V2 useful由L1I demand fetch访问判定，没有commit路径过滤，可能包括随后被squash的取指；不能把所有timelyUseful视为关键路径收益。多个stage wait互相重叠，idle期间又不执行stage tick，不能把所有差值相加当作完整CPU损失。上述11点所有新增原始计数及衍生量均见CSV；已有完整IPC GeoMean图不变。

后续最小因果验证顺序：先用同一binary跑精确T0/当前lookup-training对照；TPCC2记录带owner的L1I victim与重访miss，检查direct模式unused target限流是否回收周期；Twitter记录demand/FDIP walker的queue/service/取消，干预demand优先或取消walk；Sibench记录CPU deschedule/wake原因及serialize指令/ROB头，分离空档来源；Tomcat记录取指hit/miss response与取消重发。这里只给出验证目标，不启动或将上述建议称为已验证修复。

产物：[完整11点宽表](06_running/pdip-source-line-buf-v1-20261013-155021/regression-bottlenecks-20261013-2245/per-workload.csv)、[带原始stat路径的计数证据](06_running/pdip-source-line-buf-v1-20261013-155021/regression-bottlenecks-20261013-2245/counter-evidence.csv)、[hash/源码口径验收](06_running/pdip-source-line-buf-v1-20261013-155021/regression-bottlenecks-20261013-2245/validation.json)。源码位置：`cpu.cc:413/1351`idle补记、`rename.cc:704/1295`序列化、`fetch.cc:1186/1697`响应和翻译等待、`fdp.cc:491/213`共享翻译及翻译后cache-snoop、`pagetable_walker.cc:80/128`串行队列、`pdip.cc:2249/2311`direct物理发出；使用本轮冻结configuration/util/cache_configs.py:471确认MMU注册。

可复现分析与验收命令（out需为新目录；读取全部11点，不启动gem5；figure沿用上一节三栏图，launch/build/smoke不适用）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buf_regressions.py \
  --accepted-metrics results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/baseline-metrics-20261013-2205 \
  --baseline-v2-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 \
  --buf-root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 \
  --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/regression-bottlenecks-recheck-new
```

<!-- pdip-source-line-buf-v1-20261013-155021:end -->


## 2026-10-14：按用户要求撤回 TLB / PTW translation cache 修改

- 状态：用户要求停止并回退 TLB 修改；已撤回此前 v1 cache 接入及未完成的 v2 合并、demand 优先、失效重试和一级 ITLB 回填改造，移除对应 cache 配置接线与启动 profile。TLB/page walker 恢复添加该 cache 之前的快照，原有 FEC 插桩、buf trigger 和 VA encoding 保留。
- 回退记录及撤回源码备份：[rollback.json](06_running/pdip-buf-va-ptw-cache-v2-20261014-105640/rollback/rollback.json)。未构建、未测试、未启动正式实验。现有 build binary 未重建，不能当作回退源码的构建产物。
- [v1 历史目录](06_running/pdip-buf-va-ptw-cache-v1-20261014-100638/) 及其冻结 binary、smoke 数据保留，仅对应撤回前原型；不代表当前源码，不作为 4K cache 或 v2 的验证证据。旧实验专用 runner/analyzer 保留用于冻结历史版本。


## 2026-10-14：配置现有 PTW 页表数据缓存（不改 TLB）

- 状态：仅配置修改与静态检查通过，未构建、未测试、未启动实验。记录：[EXPERIMENT.md](06_running/pdip-buf-va-walk-cache-config-v1-20261014-111858/EXPERIMENT.md)。
- 新增 `--pdip-profile buffered-va-walk-cache`：buf + VA encoding + 每核 32KiB 页表数据缓存，按此前 4K 个 8 字节页表项解释；实际按 cache line 混合缓存各级 PDE/PTE，不是完整翻译缓存。`--ptw-cache-size` 可选 `8KiB` / `32KiB` / `256KiB`，显式参数覆盖 profile 容量。
- 沿用现有 instruction/data walker 共享 MMUCache 的连线、4-way、1/1/1 latency 和 20 MSHRs；仅容量参数化。T0 与其他 profile 默认仍为 8KiB。未恢复任何撤回的 TLB/walker 改造，相关源码哈希保持一致。
- 源码/配置/输入变化后的结果必须重新验收，不混用旧 final-translation-cache binary 或数据。launch、completion、analysis、plot 目前不适用：没有运行授权、冻结二进制和测量结果。静态证据：[static-validation.json](06_running/pdip-buf-va-walk-cache-config-v1-20261014-111858/static-validation.json)。


## 2026-10-14：未编码 VA + 32KiB PTW 的后续 PDIP baseline，构建与短验证已通过

- 新实验：`pdip-raw-va-ptw-baseline-v2-20261014-183655`，[EXPERIMENT.md](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/EXPERIMENT.md)。用户确认开始实现：保留 VA 预取，关闭 source-relative encoding；新增独立 `virtual_targets` 参数，存完整 VA 行并先翻译再发物理请求。标准 runner 的 `baseline` profile 使用新版本 `fdip-pdip-unified-raw-va-ptw32-v2`；旧 PA 定义保留给历史分析和 `physical-targets-legacy` profile。
- 配置：FDIP+PDIP unified-trigger、512×8/tag10/train25%、两个 base targets、max-confidence、BTB8192、32KiB/4-way 物理页表数据缓存。Source-relative encoding、encoded usefulness feedback、buffered/timely-trigger、dictionary/Bloom/FEC-BTB/ideal/victim/额外prefetcher/SQLite关闭。TLB/walker不改；基本PDIP训练门限和cache snoop保留。
- 使用隔离 `pdip-raw-va-ptw-baseline-v2-20261014-183655/build/X86` 构建，保留正在使用共享binary的无关进程。验收分别记录源码/构建、Twitter 1M smoke、100K/100K ROI-reset、100K VA/PA地址证据短测试。地址短测试单独开启SQLite以检查完整VA与PA不同；formal禁止SQLite。
- Formal范围：冻结11个quick SimPoint，10M/100M、jobs16、单点timeout24000、wall-timeout86400。用户在短验证通过后运行 `bash results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/launch.sh`；监控 `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/formal --follow`。当前formal未启动，无性能结果；与旧encoded+buf binary不同，不能当作buffered-trigger单因素对照。
- 完成检查/CSV/制图：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis-runtime-v2/util/prefetch_reproduction/plots/01_baseline/analyze_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --mode formal --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis`。只在11/11、exit0、唯一markers、实际config、PDIP/V2/MMU闭合、无残留进程后输出完整逐点CSV及PNG/PDF；本baseline单臂无speedup/GeoMean。旧baseline registry保持历史状态，新的可复用测量记录须完整验收后登记。

- 短验证完成时间：2026-10-14T18:58:15.780962+08:00。隔离build通过、helper tests48/48、Twitter三个短测试exit0、0重试，配置/V2/PDIP/MMU闭合通过，无本实验runner/gem5残留。binary SHA256=`b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32`；统计验证见[validation.json](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/smoke-validation/validation.json)、[逐短测试CSV](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/smoke-validation/per-workload.csv)、[PNG](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/smoke-validation/metrics.png)、[PDF](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/smoke-validation/metrics.pdf)。1M test翻译14953=14887成功+66失败、accepted677/dequeued1398；reset最终translation1218/accepted48；两项bufferSelected=0、unknown/pending=0。诊断VA `0xffffffff813c2f40` 与PA `0x13c2f40` 不同，SQLite integrity通过。分析器WAL/SHM枚举修正单独冻结在analysis-runtime-v2；原runtime保留，未改二进制/统计口径。短测试IPC及usefulness只验证实现，不代表正式性能结果。


## 2026-10-14：VA target + 32KiB PTW 的 PDIP baseline，待用户执行

- 用户修订：后续 baseline 必须关闭 `source_relative_target_encoding`，保留 32KiB PTW 数据缓存。原 HANDOFF 启动命令开启该特性，现已标记不可执行；该臂尚未启动。当前实现将 VA 编码与 VA 翻译路径绑定，关闭后为 PA 目标预取；“新增未编码 VA 模式”或“接受 PA profile”待确认。确认后按新配置创建新实验 ID 和输出目录，以下为原准备记录。

- 状态：`planned`，尚未运行 smoke 或 formal。该臂是已完成 `buf trigger + VA target + 32KiB MMUCache` 的匹配控制，只关闭 buffered-trigger training；VA source-relative encoding、`unified-trigger`、512×8/tag10/train25%、BTB8192 和 32KiB/4-way MMUCache 均保持一致。
- 实验记录：[EXPERIMENT.md](06_running/pdip-va-ptw-baseline-v1-20261014-165338/formal/EXPERIMENT.md)，交接说明：[HANDOFF.md](06_running/pdip-va-ptw-baseline-v1-20261014-165338/HANDOFF.md)。复用冻结 binary `15508a13d8cee7837250565698f39b9167e9d137c40088ccf80a873d8fa7ed29`，不重建、不改 TLB/walker/final translation cache。
- 固定范围为 11 个 quick SimPoint，10M warmup + 100M measurement，formal 最多 16 并发、单点 timeout 24000s。必须先完成 HANDOFF 中的 1M smoke 和 100K/100K ROI-reset，确认实际 `config.json`、VA translation、PDIP/V2 lifecycle、MMUCache `accesses=hits+misses` 闭合后才可启动 formal。
- 仅在 smoke 通过后，由用户执行 HANDOFF 中的 wrapper 命令；formal 接受标准为 11/11、每点唯一 `end of SimPoint interval`、exit 0、非空 `stats.txt/config.json`、无 SQLite、无 fatal/panic/assert/timeout 和无残留进程。完成前不发布聚合、speedup 或 baseline registry 更新。


## 2026-10-14：buf trigger + VA target encoding + 32KiB MMUCache，11/11 已验收

- 状态：build/helper、smoke/reset 2/2、用户 wrapper 启动的 formal 11/11 均已通过。formal 开始 `2026-10-14T13:38:20+08:00`，结束 `2026-10-14T16:06:00+08:00`，exit0、0失败、0 workload重试；无残留 runner/gem5。已逐点检查唯一完成 marker、实际 config、两块 ROI stats、V2/FTQ/source/buf/MMUCache闭合；无SQLite。[实验记录](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/EXPERIMENT.md)、[formal验收](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis/validation.json)。实际冻结 binary SHA256：`15508a13d8cee7837250565698f39b9167e9d137c40088ccf80a873d8fa7ed29`。
- 配置：FDIP+PDIP unified-trigger，512×8/tag10/train25%，BTB8192，buf6/margin10，VA source-relative payload60/confidence2，现有共享页表数据 MMUCache32KiB。11个既定 quick SimPoint，10M/100M，jobs16、单点 timeout24000；本次单臂完成。历史IPC比值另列，受控speedup仍需相同binary的新T0。
- 已执行阶段命令：`bash results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/01-build-freeze.sh` 编译/helper验证并冻结binary/config/runtime/input；`bash results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/02-smoke-user.sh` 执行Twitter1M短验证和100K/100K ROI-reset并验收；用户执行 `bash results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/03-launch-user.sh` 通过wrapper启动11点。formal runner检查冻结artifact、短验证ready与active wrapper。更早 preflight-failed wrapper没有产出gem5测量结果，不纳入统计。
- 监控：`util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/formal --follow`；完成后分析与制图：`bash results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/04-analyze.sh`，11/11/config/ROI/V2/buf/MMUCache闭合全部通过后输出逐workload CSV、validation.json、PNG/PDF。
- 现有70个input的dev/inode/size/mtime/ctime只读检查全部匹配；build-freeze再次检查后才能复用其文件hash。单臂不能隔离encoding与扩容影响；受控speedup需另准备相同版本T0，不混用历史baseline。

- 本次最终请求量使用core1最后 measurement stats块：PDIP `pfIssued = prefetchMetricsV2.dequeued = pdipQueueIssued`；L1I `accepted` 为MSHR准入计数，与 `HardPFReq.mshrMisses::<requestor>` 一致。`pfIssued` 包含出队后被cache/MSHR/write buffer拒绝的请求；accepted并不等于DRAM读请求。11个100M ROI原始计数直接求和，无SimPoint加权、无GeoMean。
- PDIP发出总数：历史T0 **11,672,458**，当前 **16,230,331**；PDIP接受：历史 **9,898,382**，当前 **11,409,832**；FDIP接受：历史 **95,370,844**，当前 **88,989,666**；FDIP+PDIP接受：历史 **105,269,226**，当前 **100,399,498**。当前PDIP出队但未准入 **4,820,499** 次，满足issued=accepted+dropped。
- 历史T0的11点精确committed-instruction/cycle/IPC与登记baseline完全相同，70个输入内容hash multiset一致，V2计数器源码语义一致；三者binary不同，因此下表为历史观测，不用于受控IPC归一化或单因素因果结论。

| workload | 历史PDIP发出 / 接受 | 当前PDIP发出 / 接受 | 历史FDIP+PDIP接受 | 当前FDIP+PDIP接受 |
| --- | ---: | ---: | ---: | ---: |
| verilator | 139,728 / 120,294 | 466,181 / 407,146 | 8,560,153 | 8,509,216 |
| kafka | 229,483 / 206,934 | 383,582 / 270,397 | 3,732,549 | 3,648,478 |
| tpcc2 | 179,814 / 169,810 | 99,513 / 72,794 | 1,867,063 | 1,631,106 |
| tomcat | 155,678 / 142,833 | 262,131 / 178,557 | 2,279,612 | 2,295,929 |
| ycsb | 417,461 / 324,009 | 706,763 / 532,589 | 7,222,923 | 7,209,089 |
| twitter | 500,199 / 414,628 | 734,522 / 561,614 | 7,071,925 | 6,926,524 |
| voter | 583,811 / 507,640 | 774,069 / 560,616 | 6,962,431 | 6,793,823 |
| smallbank | 2,947,083 / 2,480,875 | 4,194,102 / 2,820,912 | 19,211,016 | 17,820,711 |
| tatp | 2,623,243 / 2,239,042 | 3,676,356 / 2,543,517 | 17,842,391 | 16,799,650 |
| sibench | 2,423,267 / 2,059,236 | 3,012,746 / 2,055,938 | 18,132,896 | 17,057,067 |
| noop | 1,472,691 / 1,233,081 | 1,920,366 / 1,405,752 | 12,386,267 | 11,707,905 |
| 原始计数合计 | 11,672,458 / 9,898,382 | 16,230,331 / 11,409,832 | 105,269,226 | 100,399,498 |

- 产物：[当前逐workload IPC/准确率/及时率/翻译/请求CSV](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis/per-workload.csv)、[当前图PNG](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis/metrics.png)、[PDF](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis/metrics.pdf)；[完整历史原始对比CSV](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic/per-workload.csv)、[原始counter证据](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic/counter-evidence.csv)、[对比验收](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic/validation.json)、[对比图PNG](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic/comparison.png)、[PDF](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic/comparison.pdf)。
- 历史逐点对比/CSV/制图：从 `/data1/GB/gem5` 运行下列命令；重做时指定新 `--out`，脚本拒绝覆盖已有快照：

```bash
PDIP_REPO_ROOT=/data1/GB/gem5 python3 util/prefetch_reproduction/plots/03_diagnostics/snapshot_pdip_buf_va_walk.py \
  --root results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514 \
  --registry results/prefetch_reproduction/01_baseline/registry/latest.json \
  --baseline-v2-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254 \
  --out results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic
```


历史 IPC speedup、准确率和及时率（分析 ID `analysis-historical-metrics-v1-20261014-162306`）：11/11 完整历史对照；binary 不同，以下为历史观测比值，不是单因素受控收益。IPC speedup=current IPC/historical T0 IPC；准确率=(timelyUseful+lateUseful)/accepted，及时率=timelyUseful/(timelyUseful+lateUseful)。

| workload | IPC speedup | IPC变化 | 历史准确率 | 当前准确率 | 历史及时率 | 当前及时率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 1.0251× | +2.51% | 68.74% | 98.72% | 77.33% | 97.97% |
| kafka | 0.9746× | -2.54% | 48.85% | 98.32% | 87.69% | 99.11% |
| tpcc2 | 1.0438× | +4.38% | 37.74% | 82.14% | 88.02% | 95.66% |
| tomcat | 1.0033× | +0.33% | 58.08% | 97.48% | 86.37% | 98.40% |
| ycsb | 1.0440× | +4.40% | 87.07% | 98.04% | 75.21% | 98.46% |
| twitter | 1.0470× | +4.70% | 86.91% | 96.46% | 83.13% | 98.21% |
| voter | 1.1380× | +13.80% | 87.88% | 98.67% | 84.67% | 98.08% |
| smallbank | 1.1029× | +10.29% | 62.72% | 93.43% | 78.07% | 95.88% |
| tatp | 1.1368× | +13.68% | 66.82% | 94.90% | 79.93% | 96.47% |
| sibench | 1.1088× | +10.88% | 66.43% | 94.72% | 78.36% | 97.38% |
| noop | 1.1494× | +14.94% | 65.83% | 93.28% | 75.38% | 93.18% |
| 汇总：IPC GeoMean；率按请求计数汇总 | 1.0688× | +6.88% | 67.19% | 94.89% | 79.15% | 96.50% |

- 准确率与及时率不做GeoMean；汇总先加原始事件数再除。历史/current unknown=0/0，pending=167/54，pending留在accepted分母且不视作unused。IPC GeoMean等权覆盖11个选定点，没有全SimPoint权重。
- 验证：脚本syntax check和11点真实分析通过；所有已验收原始文件与快照输出hash重新匹配，从final ROI stats独立复算全部IPC与率并核对CSV，无runner/gem5残留，已检查图。
- [逐workload CSV](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis-historical-metrics-v1-20261014-162306/per-workload.csv)、[汇总JSON](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis-historical-metrics-v1-20261014-162306/summary.json)、[验收](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis-historical-metrics-v1-20261014-162306/validation.json)、[PNG](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis-historical-metrics-v1-20261014-162306/comparison.png)、[PDF](06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis-historical-metrics-v1-20261014-162306/comparison.pdf)。
- 历史比值/CSV/制图命令；从 `/data1/GB/gem5` 运行，重做使用新 `--out`：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/report_pdip_historical_metrics.py \
  --snapshot results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/snapshot-baseline-20261014-final-traffic \
  --out results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis-historical-metrics-v1-20261014-162306
```


## 2026-10-14 21:26 +08:00：raw VA baseline 与 buf + target encode 全开 IPC 运行中快照

- 状态：新 baseline 用户于 `2026-10-14T19:14:28+08:00` 通过 wrapper 启动；本次快照 `2026-10-14T21:26:25+08:00` 为 **10/11，0 failed**，Smallbank:1 尚在运行。全开组为已验收 11/11。不是新 baseline 的整组验收，不更新 registry，不计算 speedup/GeoMean/其他汇总。
- 实际配置已核对：baseline 为 `virtual_targets=true`、`source_relative_target_encoding=false`、`buffered_trigger_training=false`、`target_encoding_usefulness_feedback=false`；全开组后三项为 true、buf6/margin10、payload60/confidence2。两组均 FDIP+PDIP unified-trigger、512×8/tag10/train25%、BTB8192、每核心32KiB/4-way物理页表数据 MMUCache；FEC/ideal/victim/dictionary 关闭。全开旧 binary 无独立 virtual_targets 字段，由 source-relative flag 启用 VA 路径。
- 比较边界：baseline binary `b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32`，全开 binary `15508a13d8cee7837250565698f39b9167e9d137c40088ccf80a873d8fa7ed29`。冻结 quick-points 内容、external input hashes/identities 相同。除 buf 外，encoding/encoded feedback/可存 target 容量也变化，因此只能报告两个实现的逐点观测，不能归因于单独 buf 或 encoding。
- 验证：完整核验 baseline frozen manifest/外部输入 identity、全开组已验收 raw 文件 hashes；10 个已完成 baseline 点逐一通过唯一完成/warmup markers、exit0、两块 ROI stats、配置、V2/PDIP/MMU 闭合；core1 最终 `commitStats0.numInsts/numCycles` 用 Decimal 复算。Smallbank 没有最终 exit-status/完成 marker，排除其 warmup stats。baseline wrapper/runner/Smallbank child 仍运行；全开组无残留进程。未启动模拟或修改模拟器。

| workload | sid | raw VA baseline IPC | buf + encode 全开 IPC |
| --- | --- | ---: | ---: |
| verilator | 0 | 0.953443 | 0.987115 |
| kafka.final | 2 | 0.710622 | 0.712311 |
| tpcc2 | 2 | 0.834219 | 0.855967 |
| tomcat.dacapo-new | 1 | 0.803869 | 0.805214 |
| ycsb | 3 | 0.826369 | 0.823035 |
| twitter | 3 | 0.739871 | 0.776294 |
| voter | 3 | 0.613825 | 0.687656 |
| smallbank | 1 | 运行中，不读取 warmup IPC | 0.402443 |
| tatp | 0 | 0.400001 | 0.446535 |
| sibench | 0 | 0.413866 | 0.465262 |
| noop | 0 | 0.362677 | 0.412969 |

- 逐点观察：Noop/Sibench/TATP/Voter 的全开 IPC 明显高于 raw VA；Kafka/Tomcat 接近；YCSB 为 0.826369→0.823035，略低。不存在“全开必然使所有点更快”的证据；目前不做单因素因果解释。
- 产物：[逐点 IPC CSV](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-snapshot-20261014-2127/per-workload-ipc.csv)、[已完成 baseline 点检查/原始指标](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-snapshot-20261014-2127/baseline-point-metrics.csv)、[快照验证](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-snapshot-20261014-2127/snapshot-validation.json)、[PNG](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-snapshot-20261014-2127/ipc.png)、[PDF](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-snapshot-20261014-2127/ipc.pdf)。图无汇总条，Smallbank 明确标记 pending，已目视检查。完整验收仍使用原 EXPERIMENT.md 中 formal analyzer，待11/11且无残留时执行。
- 本阶段仅分析已有结果，launch 不适用；原用户 wrapper 命令见该实验 EXPERIMENT.md。监控与复现 CSV/图命令（复现需新 out）：

```bash
util/prefetch_reproduction/run_experiment.sh status \
  --out results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/formal
python3 util/prefetch_reproduction/plots/03_diagnostics/snapshot_raw_va_vs_buf_encode.py \
  --baseline results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 \
  --treatment results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514 \
  --out results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-snapshot-recheck-new
```


## 2026-10-14：raw VA + PTW32 baseline 11/11 最终验收及 buf + encode 全开 IPC 对比

- 最终状态：baseline 用户 wrapper 从 `2026-10-14T19:14:28+08:00` 至 `2026-10-14T21:42:08+08:00`，11/11 completed，0 failed、exit0，无 runner/gem5 残留；全开组此前已验收11/11。此次只分析已有数据，未启动实验。11个实际 config/最终ROI/唯一warmup+completion markers/PDIP+V2+MMU闭合均通过；formal无SQLite。冻结输入、quick-point文件相同；两组均10M warmup/100M measurement。core1最终committed instructions/cycles独立60位Decimal复算全部22个IPC和11个ratio/GeoMean通过，图已目视检查。
- 配置：新 baseline 完整VA + PTW32，buf/source-relative encoding/encoded usefulness feedback 关闭；全开组上述三个开关开启。共有 unified-trigger、PDIP512×8/tag10/train25%、BTB8192、每核心32KiB/4-way页表数据 MMUCache，FEC/ideal/victim/dictionary关闭。baseline二进制`b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32`；全开`15508a13d8cee7837250565698f39b9167e9d137c40088ccf80a873d8fa7ed29`。
- 完整11点等权GeoMean **1.063072×，+6.307208%**，10点提升/1点回退。变化定义`100×(全开IPC/raw VA baseline IPC−1)`；仅描述两个完整实现的观测比值，binary、buf、encoding、feedback和目标容量不同，不能归因于某个单开关；不是全SimPoint加权结果，也不是77点矩阵结果。

| workload | raw VA baseline IPC | buf + encode 全开 IPC | IPC变化 |
| --- | ---: | ---: | ---: |
| verilator | 0.953443 | 0.987115 | +3.53% |
| kafka.final | 0.710622 | 0.712311 | +0.24% |
| benchbase-tpcc2.no_security_features | 0.834219 | 0.855967 | +2.61% |
| tomcat.dacapo-new | 0.803869 | 0.805214 | +0.17% |
| benchbase-ycsb | 0.826369 | 0.823035 | -0.40% |
| benchbase-twitter | 0.739871 | 0.776294 | +4.92% |
| benchbase-voter | 0.613825 | 0.687656 | +12.03% |
| benchbase-smallbank | 0.366433 | 0.402443 | +9.83% |
| benchbase-tatp | 0.400001 | 0.446535 | +11.63% |
| benchbase-sibench | 0.413866 | 0.465262 | +12.42% |
| benchbase-noop | 0.362677 | 0.412969 | +13.87% |
| GeoMean（11点等权比值） | — | — | +6.31% |

- 最大提升Noop +13.87%，其次Sibench +12.42%、Voter +12.03%、TATP +11.63%；Smallbank最终0.366433→0.402443（+9.83%）。Kafka/Tomcat分别+0.24%/+0.17%，YCSB−0.40%。无需用warmup代替任何最终ROI。
- baseline完整验收：[validation](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis/validation.json)、[完整单臂CSV](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis/per-workload.csv)、[单臂PNG](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis/metrics.png)。对比：[逐点CSV](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-20261014-2215/per-workload-ipc.csv)、[summary](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-20261014-2215/summary.json)、[验收及来源hash](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-20261014-2215/snapshot-validation.json)、[归一化PNG](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-20261014-2215/ipc-ratio.png)、[PDF](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-20261014-2215/ipc-ratio.pdf)、[原始IPC图](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-20261014-2215/ipc.png)。目录暂保留原路径以维持冻结manifest/argv可解析；本次只完成结果验收和对比，未更新baseline registry。
- 启动命令保留在原EXPERIMENT.md，本阶段launch不适用。复现验收、CSV及图（out需新目录）：

```bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/formal
python3 results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis-runtime-v2/util/prefetch_reproduction/plots/01_baseline/analyze_pdip_raw_va.py --root results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --mode formal --out results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis-final-recheck-new
python3 util/prefetch_reproduction/plots/03_diagnostics/snapshot_raw_va_vs_buf_encode.py --final --baseline results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --treatment results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514 --out results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/ipc-final-recheck-new
```


## 2026-10-14：PTW8三臂预检v1拒绝

状态rejected：`fdip-pdip-pdipopt-ptw8-v1-20261014-2202`的OPT短验证因同时启用`--pdip-virtual-targets`和`--pdip-source-relative-target-encoding`触发布局互斥fatal；正式矩阵未启动，所有v1短验证排除。修正OPT仅用编码开关（内部仍走VA翻译），binary/统计不变；新ID`fdip-pdip-pdipopt-ptw8-v2-20261014-2210`从头验证。已确认v1无活跃子进程；按结果生命周期规则删除本轮创建的拒绝目录。


## 2026-10-14：FDIP / PDIP / PDIP-OPT，同binary PTW8KiB三臂计划

- ID `fdip-pdip-pdipopt-ptw8-v2-20261014-2210`，分类预定03_diagnostics；当前planned/ready，**正式0/33，尚未启动**；静态33条唯一命令、wrapper preflight、Twitter短验证6/6通过。实验记录：[EXPERIMENT.md](06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/EXPERIMENT.md)，[formal预检](06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/formal/EXPERIMENT.md)。本轮用户指定8KiB，原32KiB结果保留，不能混合复用。
- 三臂：FDIP仅FDIP；PDIP为FDIP+PDIP unified-trigger、512×8/tag10/train25%、完整VA（virtual_targets=true），buf/source-relative encoding/encoded usefulness feedback全关；PDIP-OPT为FDIP+PDIP，buf6/margin10 + source-relative payload60/confidence2 + usefulness feedback全开。OPT的raw-layout flag为false，encoded flag内部启用VA；两个布局开关互斥。三臂MMUCache均每核心8192bytes/4-way/64B/1-1-1/20MSHR/12targets，TLB64及walker路径不变，BTB8192，无FEC/ideal/victim/monitor/dictionary/Bloom/SQLite。
- 同冻结binary `/data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/binary/gem5.fast`，SHA256 `b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32`，复用已build/helper验证的raw-VA-v2二进制；新runner/配置/runtime/input独立冻结，`provenance.json`校验SHA与外部input identity。未增加或修改统计实现。
- 输入沿用11固定quick SimPoint，每臂11，共33；warmup10M/measurement100M，单点timeout24000s，wrapper wall86400s；单ThreadPool全局jobs16，按workload交错三臂，最多16个gem5合计。SQLite关闭。期望输出formal/results/<workload>/<arm>/simpoint-N。
- 短验证：三臂Twitter1M +100K/100K reset，共6/6，exit0无重试；唯一marker、实际8KiB config、ROI block、child/Multi V2全生命周期、PDIP translation/buffer/FTQ/source/cohort及MMU闭合均通过，disabled counters0、OPT selected>0；MMU hits/misses均非零，无残留。见[验收](06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/smoke-validation/validation.json)、[逐测试CSV](06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/smoke-validation/per-workload.csv)、[PNG](06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/smoke-validation/metrics.png)、[PDF](06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/smoke-validation/metrics.pdf)。短测试只验证实现，不报告正式IPC收益。
- 正式完成条件33/33、逐点唯一end of SimPoint interval、exit0、两stats块最后core1 measurement、配置/计数闭合、无DB/无残留、wrapper complete。完成后报告逐workload IPC、PDIP/FDIP、OPT/FDIP、OPT/PDIP及11点等权GeoMean；准确率/及时率由对应child原始计数计算，汇总先加事件再除。OPT是buf+encoding+feedback+容量的组合效果；不是全SimPoint加权结果，不混入原32KiB或77点矩阵。
- 已运行静态/短验证命令：

```bash
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action verify
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action dry-run
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action smoke --jobs 3
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action smoke-reset --jobs 3
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action validate-smoke --jobs 3
```

- 用户正式启动、监控、完成分析和制图（agent没有执行formal）：

```bash
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/formal --expected-runs 33 --jobs 16 --interval 30 --wall-timeout 86400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action formal --jobs 16
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/formal --follow
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210 --action analyze --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-v2-20261014-2210/analysis
```

同一分析命令输出analysis/per-workload.csv、ipc-ratios.csv（含GeoMean）、summary.json、validation.json、metrics.png/pdf；任何缺点/错配置/未闭合则停止，不输出部分汇总。


## 2026-10-14：PTW8三臂用户启动中断与重启准备

`fdip-pdip-pdipopt-ptw8-v2-20261014-2210`于22:17:07启动，22:17:37 stopped；launcher.log明确receivedSIGTERM，16子进程exit-15/cancelled、17未启动，完成0/33，无残留。没有数据验收结果，不汇总。原结果完整保留；`--resume`只监控不能重启stopped。新目录`fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105`准备同binary/config/input的33点重新执行，提供launch-detached.sh使用nohup隔离终端退出；仍由用户启动wrapper。配置PTW8KiB、jobs16、10M/100M、timeout24000/wall86400不变；preflight/smoke待本次复核。

重启目录已于本轮完成fresh6/6短验证，config/ROI/V2/PDIP/buf/MMU检查通过，无残留，33命令唯一且preflight/shell语法通过。Agent未启动formal。用户后台启动：`sh /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/launch-detached.sh`；监控`util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/formal --follow`；分析/CSV/图`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105 --action analyze --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis`。短验证见新目录smoke-validation/validation.json、per-workload.csv、metrics.png/pdf。


## 2026-10-14：已验收raw-VA/PTW32 PDIP baseline重复请求和无用预取审计

- 范围：`pdip-raw-va-ptw-baseline-v2-20261014-183655`完整11/11，core1最终100M measurement stats块，rawVA/32KiB、buf/encoding/feedback全关。binary `b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32`。本次只分析已验收结果，没有启动模拟、修改源码或统计定义；不是新8KiB正在运行矩阵。验收原始55文件hash、实际binary SHA核对通过；PDIP/metrics_v2/cache/base/Multi五个源码hash与built-source一致。逐点counter用独立Decimal读取最终stats块复核，V2闭合/请求归属/原始汇总通过。
- 结论：存在明显重复预测/翻译和出队后MSHR重复；MSHR命中丢弃不产生新的下层预取请求。实际accepted中19.912%未使用就驱逐，80.086%被使用；不同workload差异较大，有无用填充但不等于已经证明“过度预取导致污染或IPC下降”。需要同binary减量对照和逐地址驱逐/再次demand miss证据才能量化代价。
- 阶段1：候选120,930,410=merged2,863,284+translationStarted118,067,126（filtered/physical均0）；translatedSuccess116,404,689，failed1,662,436，pending1。`droppedCacheSnoop104,236,325/translationStarted118,067,126=88.286%`，多数请求在translationComplete之后、PFQ之前被早期拒绝。但该counter源码合并了ICache/MSHR并可能包含uncacheable成功翻译；缺少各自细分，不可称为精确cache-hit数或精确MSHR-hit数，更不能归为纯错误地址预测。preQueueDropped106,839,520=success+failed−pfqEnqueued，另包含取消、failed、PFQ full等；不能全叫cache hit。translation requests不是page walks。
- 阶段2：PFQ enqueued11,227,605=dequeued9,516,566+canceled1,711,038+pending1。最终出队9,516,566=accepted5,563,268+Cache duplicate166,712+MSHR duplicate3,786,055+WB duplicate531；以出队为分母分别58.459%、1.752%、39.784%、0.00558%。重复总计41.541%，重复中95.77%是MSHR。Cache在getPacket之后按Cache→MSHR→WB顺序查找，命中立即delete pkt；MSHR命中是丢弃而非新增MSHR target。无法从计数判断已有MSHR是demand、FDIP还是先前PDIP发起。
- 阶段3：accepted5,563,268=timelyUseful3,814,170+lateUseful641,232+unused1,107,781+pending85；other/unknown0，fillSamples=accepted。因此19.912%的accepted确实填入后未用就驱逐；useful/dequeued46.817%与useful/accepted80.086%分母不同。pending不视为unused。sum事件再除，未取GeoMean率；11个固定点不做全SimPoint加权。

| workload | PDIP出队 | 新MSHR准入 | Cache重复/出队 | MSHR重复/出队 | 未用驱逐 | 未用驱逐/准入 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 454,816 | 367,587 | 0.34% | 18.84% | 21,125 | 5.75% |
| kafka.final | 232,651 | 135,849 | 0.30% | 41.31% | 35,268 | 25.96% |
| tpcc2 | 122,015 | 76,141 | 0.46% | 37.10% | 27,015 | 35.48% |
| tomcat.dacapo-new | 150,276 | 85,960 | 0.61% | 42.18% | 17,454 | 20.30% |
| ycsb | 204,072 | 108,213 | 0.54% | 46.43% | 12,652 | 11.69% |
| twitter | 316,229 | 172,853 | 0.96% | 44.38% | 13,340 | 7.72% |
| voter | 337,945 | 203,311 | 0.76% | 39.08% | 26,024 | 12.80% |
| smallbank | 2,535,226 | 1,468,439 | 1.86% | 40.22% | 328,859 | 22.40% |
| tatp | 2,319,742 | 1,307,124 | 2.40% | 41.25% | 274,881 | 21.03% |
| sibench | 1,672,120 | 921,371 | 2.16% | 42.74% | 180,928 | 19.64% |
| noop | 1,171,474 | 716,420 | 1.50% | 37.33% | 170,235 | 23.76% |
| 原始计数汇总 | 9,516,566 | 5,563,268 | 1.75% | 39.78% | 1,107,781 | 19.91% |

- 配置cache_snoop=true，VA enqueue先检查translationq同VA/tid合并，必须翻译得PA后才检查ICache/MSHR；之后到实际PFQ出队又有新请求竞争和状态变化，所以“早期snoop过滤很多”和“出队又有MSHR hit”可以同时存在。raw目标不使用encoded usefulness feedback/额外target confidence门限，不能靠encoded门限自动抑制所有无用预取。
- 旧统计陷阱：child `pfHitInCache/pfHitInMSHR`均0不代表无重复，BaseCache调用的是Multi对象旧计数；V2通过packet requestorId归属子prefetcher。child legacy `pfUnused39,947,160`也不是PDIP专属unused，Multi::prefetchUnused向所有children广播；仅用V2.unused1,107,781。`droppedMSHR1,714,036`是在lookup时freeMSHR不足的保护事件，不是same-line MSHR-hit，不要与duplicateMshr混用。`pfIssued9,516,566`仅packet出队，不是accepted/DRAM请求数。
- 源码语义：src/mem/cache/prefetch/pdip.cc:2277、4641（VA enqueue/翻译后的snoop）；src/mem/cache/base.cc:999（出队后的查cache/MSHR/WB与丢弃）；src/mem/cache/prefetch/metrics_v2.hh:217（eviction→unused）；src/mem/cache/prefetch/multi.cc:128（legacyunused广播）。这些源码已与冻结built hash匹配。
- 产物：[逐workload完整原始CSV](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/redundancy-20261014-2301/per-workload.csv)、[原始汇总JSON](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/redundancy-20261014-2301/summary.json)、[验证](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/redundancy-20261014-2301/validation.json)、[PNG](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/redundancy-20261014-2301/stages.png)、[PDF](06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/redundancy-20261014-2301/stages.pdf)。三栏阶段分母明示，Pooled为sum raw events，图已目视检查。启动不适用；完成检查使用原analysis/validation.json+formal/run-status.json；复现分析/CSV/图命令（out需新路径）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redundancy.py --root results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --out results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/redundancy-recheck-new
```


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


## 2026-10-15：PTW8 FDIP / FDIP+PDIP / FDIP+PDIP-OPT 三臂33/33完成

- 实验：`fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105`；用途为同binary同输入下的8KiB PTW数据缓存三臂性能比较；类别03_diagnostics；状态complete。保留[用户指定原路径](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/EXPERIMENT.md)及冻结绝对命令，本轮不移动。
- 用户wrapper开始2026-10-14T22:35:23+08:00，结束2026-10-15T01:38:38+08:00；33/33通过，每臂11/11，0失败/0重试，33次START/33次DONE；exit0且无timeout/cancel。每点恰好一个warmup及`end of SimPoint interval`，两个stats块，取`board.processor.cores1.core`最后100M ROI；IPC以commitStats0.numInsts/numCycles精确计算。冻结文件hash、外部输入identity、实际配置、V2/PDIP/VA/buffer/MMU闭合、请求归属与Multi和关系通过；无SQLite（禁用DB），无实验残留进程。验收时间2026-10-15T11:44:19+08:00。
- 同一binary SHA256 `b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32`；11个固定quick SimPoint，warmup10M、measurement100M，BTB8192、MMUCache8KiB/4-way/64B，不修改TLB/walker。PDIP为raw-VA unified-trigger512×8/tag10/train25%，buf/encoding/feedback关闭；OPT打开buf6/margin10、source-relative60bit payload/2bit confidence及encoded usefulness feedback。正式并行总上限16，单点timeout24000秒，wrapper86400秒。
- 等权GeoMean：PDIP/FDIP=0.9943658762（−0.563%），OPT/FDIP=1.0514831714（+5.148%），OPT/PDIP=1.0574409245（+5.744%）。OPT对PDIP为11/11点提升，对FDIP为8/11点提升。这里只报告性能；OPT为多因素联合变化，不能归因给单个机制。此8KiB数据不替代32KiB标准baseline，不混入历史77-run矩阵。每workload仅一个点，非全SimPoint加权结果。

| workload / SimPoint | FDIP IPC | FDIP+PDIP IPC | FDIP+PDIP-OPT IPC | PDIP / FDIP变化 | OPT / FDIP变化 | OPT / PDIP变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | 0.957214 | 0.953706 | 0.982632 | -0.366% | +2.655% | +3.033% |
| kafka.final/2 | 0.731389 | 0.698786 | 0.731267 | -4.458% | -0.017% | +4.648% |
| benchbase-tpcc2.no_security_features/2 | 0.816990 | 0.806438 | 0.832067 | -1.292% | +1.845% | +3.178% |
| tomcat.dacapo-new/1 | 0.802975 | 0.798190 | 0.798781 | -0.596% | -0.522% | +0.074% |
| benchbase-ycsb/3 | 0.798501 | 0.810064 | 0.820839 | +1.448% | +2.797% | +1.330% |
| benchbase-twitter/3 | 0.740198 | 0.734741 | 0.738936 | -0.737% | -0.170% | +0.571% |
| benchbase-voter/3 | 0.603863 | 0.609498 | 0.661048 | +0.933% | +9.470% | +8.458% |
| benchbase-smallbank/1 | 0.353101 | 0.350313 | 0.386772 | -0.789% | +9.536% | +10.408% |
| benchbase-tatp/0 | 0.385989 | 0.384188 | 0.419050 | -0.467% | +8.565% | +9.074% |
| benchbase-sibench/0 | 0.402272 | 0.404488 | 0.441921 | +0.551% | +9.856% | +9.254% |
| benchbase-noop/0 | 0.344038 | 0.342987 | 0.391604 | -0.306% | +13.826% | +14.174% |
| GeoMean | — | — | — | -0.563% | +5.148% | +5.744% |

- 原始数值与证据：[逐点CSV](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis/per-workload.csv)、[归一化与GeoMean CSV](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis/ipc-ratios.csv)、[汇总JSON](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis/summary.json)、[验收与原始hash](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis/validation.json)、[PNG](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis/metrics.png)、[PDF](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis/metrics.pdf)。图已目视检查；逐点CSV中的accuracy/timelyRate在FDIP臂指FDIP子对象，在另两臂指PDIP子对象，不能当作系统整体率横向比较。
- 启动：已由用户执行，完整copyable wrapper命令见[EXPERIMENT.md](06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/EXPERIMENT.md)；本次只分析，未启动新模拟。完成检查、分析/CSV/绘图（同一analyze命令生成全部产物，复核需新out路径）：

```bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/formal
python3 results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105 --action analyze --out results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/analysis-recheck-new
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

## 2026-10-15：Twitter同FTQ demand-owned MSHR的空间/时序分析

- 对Twitter最终epoch2的4,962个同core/tid/FTQ、且由demand最初创建的PDIP admission MSHR hit做独立分析。4,962个FTQ和allocation均唯一；4,793个target位于PDIP lookup key前一条64B line（96.594%），169个在后一条（3.406%），不是动态控制流距离或FTQ序号距离。
- 3,428个（69.085%）PDIP与demand同tick创建，1,534个（30.915%）PDIP早创建；PDIP创建领先的中位数为0、p90为4、最大38 cycles。PDIP translation在1,977个（39.843%）早于demand MSHR allocation、2,985个（60.157%）同tick，晚于allocation为0。demand allocation与demand translation completion在4,962个中全部相同。
- 因此主要现象是同一个64B FTQ fetch segment内的相邻line并发竞争，叠加PDIP translation完成后进入cache admission的调度延迟；不是PDIP translation普遍晚于demand。translation完成到PDIP admission hit的总体中位数1.002、p90 27.002、最大84.004 cycles。`+1`子组虽然PDIP平均早20 cycles且translation观测为0 latency，仍约27 cycles后才在admission hit，表明不能只用空间距离解释。
- 源码对应：`src/mem/cache/prefetch/pdip.cc:2585-2587`按FTQ start（exit branch时end）确定unified-trigger lookup，`pdip.cc:3133-3135`从demand miss PC训练raw-VA target，`pdip.cc:4618-4633`把FTQ/trigger复制到PDIP请求，`src/cpu/o3/fetch.cc:575-590`给demand请求记录当前FTQ。当前fetch buffer和target width均为64B。
- 分析产物：[timing summary](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/same-ftq-timing/summary.json)、[timing CSV](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/same-ftq-timing/timing.csv)、[distance CSV](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/same-ftq-timing/distance.csv)、[图](06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/same-ftq-timing/distance-and-timing.png)。same-tick不能确定tick内回调先后；MSHR immutable owner和event顺序只证明demand先拥有MSHR、随后PDIP命中。


## 2026-10-15：PDIP event-trigger training v3 短程验证

- 状态：旧 smoke `pdip-event-trigger-smoke-20261015-172634` **rejected**，2/2正常退出但DB on/off模拟计数不一致。原因：已有 full DB 额外启用了 request-owned FEC 生命周期；旧数据排除全部聚合。修复 event mode 的请求生命周期，使其不依赖 DB。替代验证 `pdip-event-trigger-fixed-smoke-20261015-175628`。旧 smoke DB/stats 删除，保留拒绝原因和counter差异清单、源码备份与构建记录。
- 语义：FTQ start/end lookup；最近已提交taken或实际applied redirect的源分支line训练；24 FTQ redirect窗口、raw VA、512x8/tag10/train25%、BTB8192、PTW32KiB。DB lookup和event字段分离。
- 目录：[验证记录](06_running/pdip-event-trigger-smoke-20261015-172634/EXPERIMENT.md)。精确argv见同目录smoke-commands.json；timeout600s、并发1，on/off依次执行。构建binary SHA256 `b702e9899beb5f91196a35090f99b03fca47a83deffd8e5949456c334b66549b`。
- 验收：唯一end of short instruction test、SQLite integrity/FK、动态FTQ绑定、DB/FEC/lookup/training计数闭合、DB on/off模拟计数一致。分析和绘图：`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_event_trigger.py --job /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-smoke-20261015-172634/twitter-on --control /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-smoke-20261015-172634/twitter-off --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-trigger-smoke-20261015-172634/analysis`。正式launch不适用：仅smoke。

- 替代smoke `pdip-event-trigger-fixed-smoke-20261015-175628`：最终独立build通过，SHA256 `136b3260a02ac5aeb6a9e6142bc021ca551f79188da1bb1c3e15914abc03eca3`，2组依次执行，timeout600s/组、jobs1；只验证语义与observer等价。完整命令与statistic validation plan见[EXPERIMENT.md](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/EXPERIMENT.md)。

- 最终验收：替代验证 **2/2 PASS**，0失败/0重试、无残留；2026-10-15T18:04:49.231604+08:00结束。6项单元检查、隔离构建、实际3核配置、6个SQLite integrity/FK、core1 MSHR生命周期及DB/stat闭合通过；8,957个非host模拟数值统计on/off完全相同。仅core1启用FTQ预测，core0/2确认FEC但没有PDIP训练，不混用实例。

| workload/SP（DB on语义观测） | lookup | finalized FEC | eligible | sampled | trained | key不同于下游FTQ的eligible | source查询key不匹配的valid FEC | training后再次同key查询的事件 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Twitter/3，1M short test | 1079666 | 6389 | 1619 | 408 | 408 | 1542 | 951 | 353 |

- `lookup=tableLookups=hits+misses`；`FEC=finalizedFECs`；`eligible=criticalBlocks`；`trained=trainingEvents`。141,554个PDIP请求的lookup/event context按core/tid/FTQ逐条一致，都存在先前同key/base-target训练观测；不代表因果row provenance，10-bit tag alias仍存在。source不匹配明确保留，不声称每个trigger稳定可查询。
- 原始结果：[记录](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/EXPERIMENT.md)、[验收JSON](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/analysis/validation.json)、[逐核计数CSV](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/analysis/per-core.csv)、[逐workload状态CSV](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/analysis/per-workload.csv)、[状态PNG](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/analysis/status.png)、[PDF](05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/analysis/status.pdf)。完成后移入05_smoke_setup；06_running原路径保留symlink以兼容冻结config/argv。
- 完成检查、CSV和绘图同一命令：`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_event_trigger.py --job /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-on --control /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/twitter-off --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-event-trigger-fixed-smoke-20261015-175628/analysis`。没有正式实验、IPC比较、speedup或GeoMean；后续正式实验仍必须由用户执行wrapper。


## 2026-10-15：v3 MSHR-only 11-workload诊断，用户取消并删除

- 实验 `pdip-event-v3-mshr-only-11workload-20261015-182152`，类别03_diagnostics；状态 **cancelled/deleted**，按用户“kill掉 并删除这个”指示终止并删除该实验目录，全部数据排除聚合。开始2026-10-15T19:07:16+08:00；取消/清理时间 2026-10-15T19:43:50.944553+08:00。
- 范围：11个固定quick SimPoint，10M warmup+100M measurement，jobs16，timeout24000s，event-trigger v3/rawVA/PTW32KiB/BTB8192；MSHR SQL开启，其他PDIP debug SQL关闭；binary SHA256 `136b3260a02ac5aeb6a9e6142bc021ca551f79188da1bb1c3e15914abc03eca3`。
- 取消原因：用户取消长程全量MSHR SQL诊断；追踪包含大量FDIP/PDIP translation-snoop cache-hit和MSHR事件，产生显著运行开销及数据体量。取消时完成 0/11，全部已过warmup但未取得完整formal验收；不发布性能、GeoMean、预取效果或因果结论。
- 停止检查：通过SIGTERM通知标准wrapper，runner及11个gem5子任务全部退出；原有13个相关进程组与实验路径进程均无存活残留。wrapper最终状态 `stopped`，exit_code `1`。删除前目录磁盘占用约 179.21 GiB。
- 删除范围：仅 `06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/`（含binary/config/runtime、smoke及formal SQL/日志、启动与分析脚本）。之前通过验收的event-trigger smoke、共享源码和其他实验保留。无替代实验启动；已取消实验不再提供launch/analysis/figure命令。


## X86 L2 TLB 实现验证（2026-10-15，完成）

- 类别：05_smoke_setup；最终状态 complete，**10/10** 短时正确性测试通过，无残留 runner/gem5；无 SQLite。时间、源码、SHA256、配置与逐例命令见 [EXPERIMENT.md](05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/EXPERIMENT.md)。未启动正式性能矩阵。
- 实现：默认关闭，每核 L1 ITLB/DTLB 共享全相联 LRU、non-inclusive L2；容量与时延可配。L2 hit 回填 L1，miss 使用原有 L1 walker/PTW cache。补全共享命中 NX 检查、PCID 大页标签、层次失效、pending cancellation/drain、旧 checkpoint 转换。
- 验证配置：FS 定向 L1 I/D 各2项、L2 16项、0/8cycle，真实四级页表；SE hello 的 Timing/Atomic/O3，L2 32项或关闭；O3+FDIP/raw-VA event-trigger PDIP。并发1，单例timeout120s。构建 `scons build/X86/gem5.fast -j24 PYTHON_CONFIG=/usr/bin/python3.12-config` exit0，Python编译/CLI参数/通用TLB隔离语法检查/git diff --check通过。测试二进制保留了工作区原有 cache/prefetch/FEC 改动；它们不属于此次提交，补丁和源快照保存在测试目录。
- 完成证据：FS marker `X86 L2 TLB tests passed`；非零延迟增加 pending drain marker；SE `Hello world!` + last active thread退出 code0；读取每例最终完整stats block，实际config确认共享对象与无L2 walker。两种预取器均有非零pfIssued，仅证明执行路径。
- 统计：各L1 `l2Lookups=l2Hits+l2Misses`、`l2Hits=l2Refills`；L2总mode accesses/misses等于两L1 next-level查询/miss总数；FS walker数ITLB=1、DTLB=2，SE=0。

| 用例 | L2查询 | 命中 | Miss | ITLB walks | DTLB walks | 状态 |
| --- | --- | --- | --- | --- | --- | --- |
| timing8 | 13 | 10 | 3 | 1 | 2 | PASS |
| timing0 | 12 | 9 | 3 | 1 | 2 | PASS |
| restore | 13 | 10 | 3 | 1 | 2 | PASS |
| legacy | 13 | 10 | 3 | 1 | 2 | PASS |
| se-timing-on | 479 | 423 | 56 | 0 | 0 | PASS |
| se-o3-on | 626 | 530 | 96 | 0 | 0 | PASS |
| se-atomic-on | 479 | 423 | 56 | 0 | 0 | PASS |
| se-timing-off | 0 | 0 | 0 | 0 | 0 | PASS |
| se-o3-off | 0 | 0 | 0 | 0 | 0 | PASS |
| se-o3-prefetch | 1322 | 773 | 549 | 0 | 0 | PASS |

- 数据：[逐例CSV](05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/cases.csv)、[JSON闭合检查](05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/validation.json)、[完成图PNG](05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/completion.png)、[PDF](05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/completion.pdf)。正确性指标不做归一化/GeoMean。
- 复现：先在新的 timestamped `06_running/ID/` 填好 EXPERIMENT.md，再 `bash /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/commands.sh /data1/GB/gem5/results/prefetch_reproduction/06_running/ID`。脚本包含六组SE命令，防止覆盖旧结果。原始launch argv保存在 launch-commands-original.sh / 各gem5.log。
- 完成检查、CSV与绘图：`python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_x86_l2_tlb.py --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102`。脚本同时输出CSV、JSON、PNG/PDF。
- 拒绝记录：v1 `x86-l2-tlb-smoke-20261015-2050` 三组定向通过，但附加O3配置默认预测器不支持decoupled frontend，报branchPlaceholder panic；v2 `x86-l2-tlb-smoke-v2-20261015-2101` 新增drain测试遗漏恢复PCID0，错误地址空间导致预期外fault。已修正测试、旧产物删除并排除全部聚合；v3二进制重新编译、10/10从头验证，无旧数据复用。
- 限制：这是全相联STLB抽象，无lookup端口带宽/队列争用模型，Atomic不计L2延迟，functional保持旁路；现有CR3语义未扩展为完整INVPCID，INVLPG保守清所有PCID同VA。旧L1 accesses仍包含walker完成replay。未实现demand/prefetch隔离统计，不能据此判断FDIP/PDIP污染或性能收益。

## 2026-10-15：Twitter SP3 compact-MSHR，1M+10M 完成验收

- 实验 `pdip-mshr-compact-twitter-1m10m-20261015-213902`；类别03_diagnostics；**complete，1/1，失败0、重试0、所属残留进程0**。用户最新明确授权“你直接运行就行”，由agent通过标准wrapper执行。测量开始 `2026-10-15T22:02:20+08:00`，结束 `2026-10-15T22:06:33+08:00`；单点墙钟 **253.10s**（约4分13秒）。wrapper于2026-10-15T22:06:35+08:00完成。
- 配置：冻结binary SHA256 `547094fb40ab63e22bc3b66eba014e2c280bff5ca2c380f5562395828f2c9dd7`；FDIP+PDIP event-trigger-v3/rawVA/unified-trigger，512x8/tag10/train25%，BTB8192，PTW32KiB；原64-entry L1 ITLB/DTLB和walker。仅 `mshr_trace_mode=pdip-mshr`，每核六张MSHR表；其他PDIP debug SQL关闭。实际config、binary和输入核验通过；未使用并行工作的L2 TLB新binary或历史PTW8数据。
- ROI：仅最终 **epoch2**，测量指令 **10,000,007**（停止超出7条，在<=12门槛内），cycles **12,812,023**，IPC **0.780517**。warmup独立1M，不混入下表。无匹配control，因此IPC只作单点背景，不计算speedup或GeoMean。
- 验收：唯一warmup/SimPoint完成marker、两份完整stats、实际三核配置、三库integrity/FK/schema/六表/ROI边界、core1 SQL/scalar/lifecycle、FDIP/PDIP/Multi V2闭合均通过。全记录core1分配 **809,382=809,380 retired+2 pending**，含预热，退出时允许真实在途项。原路径保留兼容symlink，完成后归档。

| Stage | Initial owner | Count | Share of stage MSHR hits |
| --- | --- | ---: | ---: |
| admission | demand | 2,461 | 6.72% |
| admission | fdip | 978 | 2.67% |
| admission | pdip | 33,196 | 90.61% |
| translation_snoop | demand | 745 | 1.05% |
| translation_snoop | fdip | 1,923 | 2.71% |
| translation_snoop | pdip | 68,309 | 96.24% |

- PDIP admission总出队 **159,410 = 115,709 accepted + 36,635 duplicateMshr + 7,066 duplicateCache**；WB0。**MSHR重复占出队22.98%**；cache重复4.43%，全部重复27.41%。SQL与scalar MSHR计数一致；cache-hit SQL明细未记录，7,066来自scalar。
- PDIP自身创建的MSHR占admission重复 **90.61%**、translation_snoop重复 **96.24%**。这两类PDIP→PDIP事件全部同core/tid、**不同FTQ且同target VA line**；其中同 `table_lookup_key` 为 **32,864/33,196=99.00%** 与 **67,304/68,309=98.53%**。核对了两侧persisted key context；不把lookup key当作event_trigger_line。
- 全owner的FTQ关系：admission同FTQ677、不同35,957、unknown1；translation_snoop不同70,977。PDIP-owned hit前已有demand merge为60与108，只描述命中时状态，不推导最终有用性。两阶段均出现的request ID为0；仍按阶段报告，不构造共同命中率。
- 独立usefulness计数（最终V2）：PDIP accepted115,709=timely98,414+late4,750+unused12,534+pending11，unknown/other0；accuracy=(98,414+4,750)/115,709=89.16%。这是已准入请求生命周期，与重复请求来源分开解释。FDIP同范围逐项见metrics-v2.csv。
- 解释：本点主要是**相同静态lookup key/相同目标行在不同动态FTQ上重复请求仍在途的PDIP MSHR**，FDIP交叠占比较小。优先候选是目标行在途去重，并正确释放取消/失败/完成状态；尚未实现或验证该候选，不能据此承诺IPC收益，也不能推断训练本身错误。
- 限制：只代表Twitter SP3这一点；不发布可复用baseline或全workload结论；cache-hit和非PDIP MSHR-hit SQL明细为not_recorded而非0；MSHR age单位ticks；owner/FTQ是上下文关系，不是因果证明。
- 证据：[EXPERIMENT.md](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/EXPERIMENT.md)、[验收](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/acceptance.json)、[完整完成记录](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/completion-record.json)、[逐点CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/per-workload.csv)、[V2 CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/metrics-v2.csv)、[owner CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/roi/pdip-owners-roi.csv)、[FTQ关系](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/roi/pdip-ftq-relations-roi.csv)、[lookup重复CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/repeat-context.csv)、[PNG](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/roi/pdip-owners-roi.png)、[PDF](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/roi/pdip-owners-roi.pdf)。
- 历史启动命令：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/launch.sh`；完整wrapper argv和scope保存在实验记录、launch-argv.json及formal/launch-command.sh。本测量已结束，不在原目录重复启动；新测量必须新ID。
- 完成检查：`util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/formal`。验收/CSV/绘图：`/bin/sh /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analyze.sh`。lookup重复补充分析：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_repeat_context.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902`。主分析在归档后重跑通过；补充分析Python编译及本次已验收数据库检查通过。


### 重复产生路径与逐事件例子（2026-10-15T22:24:27.084839+08:00）

- 仅只读重分析已验收epoch2；新分析ID `timing-examples-v1-20261015-2220`，未重跑gem5、未修改PDIP实现。分析脚本 `util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_timing_examples.py` Python编译、真实DB对账、唯一分配/释放和源码对应检查通过。
- 已定位队列覆盖缺口：virtual-target enqueue只扫描translationq，提前return；physical路径中的PFQ排重未执行。translationComplete做cache/MSHR snoop后直接push PFQ，无PFQ同目标检查，然后删除translationq项。目标处于PFQ但尚未分配MSHR时，后续同VA/tid候选可再次进入PFQ。每个新FTQ都独立查表、发候选，25%训练采样不限制已学目标的重复发射。
- 全部 **33,196** 次PDIP→PDIP admission重复的 `translated<owner.allocated`，且 `created==translated`。全部 **68,309** 次PDIP→PDIP translation_snoop重复则 `created==translated==hit.tick`；其中66,469在owner分配后创建、1,840同tick创建，命中已存在的allocation。前一类是PFQ等待窗口中的候选，后一类由现有早期MSHR检查拦截；不把它们解释为相同行重复分配MSHR。
- 真实例子 **allocation699281**：core1/tid0、owner request15032104/FTQ9485528；lookup key `0x7f162cd606c0`、target VA `0x7f162cb52080`、PA `0x30152080`。以owner.created=364603374581000为0：owner在0创建/翻译，三个候选FTQ9485529/30/31在+500/+1000/+1500完成翻译；owner于+1501分配MSHR；三个候选最后在+8501/+8502/+8503出队并命中MSHR丢弃。FTQ9485532起的14个候选于+2000到+8500直接在translation_snoop命中丢弃；MSHR于+9000释放。本生命周期1 allocate、17 hits、1 retire。
- 该例后续FTQ反复使用start `0x7f162cd606a8`、end `0x7f162cd606c1`，相同end-line形成同一lookup key；这是预测FTQ重复，不证明最终提交的真实循环。event_trigger_line另为 `0x7f162cb1bfc0`，不可与lookup key混淆。SQL没有negative snoop、PFQ入队或仲裁事件，PFQ路径由已留时间戳和源码推导；SQL也没有逐请求TLB-hit标记，created==translated只直接证明零tick翻译。
- 六个关键PDIP函数与binary build source commit `f1aeeb1cfe94b5d31580a25d0f9ddea89b277380`逐函数匹配；未拿当前新增L2 TLB代码解释旧binary。legacy issued++发生在getPacket/admission前，实际MSHR准入应看accepted/allocation。
- 修正候选：virtual路径扩大translationq+PFQ的同context/VA行排重，翻译后补PFQ同PA/security排重；若延伸至MSHR生命周期，必须正确处理取消、失败、出队、填充与释放。尚未实现或做对照测量，不声称收益。
- 证据：[时间分类CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/timing-by-stage-owner.csv)、[逐事件CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/example-events.csv)、[请求与地址CSV](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/example-requests.csv)、[summary与输入DB hash](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/summary.json)、[源码参考](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/source-reference.txt)、[时间线PNG](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/example-timeline.png)、[PDF](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220/example-timeline.pdf)。
- 分析/CSV/绘图同一命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_timing_examples.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902 --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220`；脚本拒绝覆盖已有分析，复现时请换新的输出ID，无需启动模拟。


### 五类重复来源核查与真实例子（2026-10-15，analysis scenario-examples-v1-20261015-225302）

- 范围：仅重分析已验收Twitter SP3、1M warmup+10M measurement的最终epoch2；没有启动新仿真或修改PDIP功能。按前一解释的前五类核查；“驱逐后正常重新获取”不作为本次在途重复归因。分析输出使用独立新目录，不覆盖前次结果。
- 结论：第2/3/4类有真实事件证据；第1“函数反复调用”和第5“squash后重新取指”在compact DB中无法独立识别，计数为unknown而非0。重复FTQ不能证明函数调用、提交循环或redirect/refetch；这些类别并非互斥，不能相加作为完整原因分解。

| 类别 | 状态 | admission | translation_snoop | 证据边界 |
| --- | --- | ---: | ---: | --- |
| 1 函数/公共入口反复调用 | not_identifiable | unknown | unknown | 无调用栈或提交路径，不提供伪造真实例子 |
| 2 同一行内不同FTQ片段共用key | observed strict subset | 9,646 | 13,181 | 两侧start/end均在共同key行内且端点集合不相交；严格可证子集，不是全部key共用事件 |
| 3 不同key、同目标VA行 | observed | 332 | 1,005 | 两侧均PDIP，persisted lookup key不同、目标VA行相同 |
| 4a FDIP先分配、PDIP重复 | observed | 978 | 1,923 | MSHR初始owner为FDIP |
| 4b demand先分配、PDIP重复 | observed | 2,461 | 745 | MSHR初始owner为demand |
| 5 squash后重新取指 | not_identifiable | unknown | unknown | 无squash/redirect事件；event_trigger元数据不能证明重取因果 |

- 所有时间均为相对owner请求创建的**周期数**，实际时钟500 ticks/cycle；小数周期保留调度事件精度。所有示例同core1/tid0，验证目标PA/security相同，且每个示例有唯一allocate、选定hit和retire，hit位于对应MSHR生命周期内。
- 第2类allocation83943：owner request1667288/FTQ1081588区间`0x7f162cbdb040..0x7f162cbdb058`，重复request1667290/FTQ1081589区间`0x7f162cbdb05f..0x7f162cbdb062`；均使用key`0x7f162cbdb040`，目标VA`0x7f162caeb1c0`/PA`0x300eb1c0`。0周期owner创建并翻译；1周期重复请求创建并翻译；2.004周期owner分配MSHR；5.002周期重复请求在admission命中丢弃；24周期释放。说明不同FTQ片段共用行key就可重复，不需要先证明循环；PFQ等待窗口由时间戳和已核对源码推导，不伪称有PFQ入队事件。
- 第3类allocation85189：owner request1685577/FTQ1093736的key`0x7f162cd8a8c0`，重复request1685627/FTQ1093768的key`0x7f162cb10980`；共同目标VA`0x7f162ccf1000`/PA`0x32e4f000`。owner于0周期创建、36周期完成翻译、39.004周期分配；重复请求在49周期创建/翻译并在translation_snoop命中丢弃；58周期释放。这是不同key预测重叠目标的直接证据，不称为相同key循环。
- 第4a类allocation84137：FDIP owner request1670585/FTQ1083656，PDIP重复request1670603/FTQ1083666，共同目标VA`0x7f163150e680`/PA`0x1cd6680`。FDIP在0周期创建、1周期分配；PDIP在6周期创建/翻译并snoop命中丢弃；13周期释放。FDIP trigger字段属于自身域，不当作PDIP lookup key比较。
- 第4b类allocation84146：demand owner request1670662/FTQ1083711，PDIP重复request1670689/FTQ1083724，共同目标VA`0x7f16315105c0`/PA`0x1cd45c0`。demand在0周期创建并分配；PDIP在9周期创建/翻译并snoop命中丢弃；14周期释放。
- 验证：分析脚本Python编译通过；真实DB查询通过；不同key/FDIP/demand计数与既有验收CSV逐项一致；第2类严格子集不超过同key总数；4个示例MSHR生命周期闭合；数据库SHA256与前次已验收时间线分析完全一致；8个输出文件非空，PNG已视觉检查。未据此发布IPC收益或五类因果占比。
- 证据：[分类状态](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/scenario-status.csv)、[逐类计数](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/scenario-counts.csv)、[真实例子](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/examples.csv)、[原始事件](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/example-events.csv)、[查询谓词](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/selection-predicates.json)、[汇总与DB哈希](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/summary.json)、[周期图PNG](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/example-timelines.png)、[周期图PDF](03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-20261015-225302/example-timelines.pdf)。
- 复现分析/CSV/绘图（在`/data1/GB/gem5`执行）：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_scenario_examples.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902 --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/scenario-examples-v1-replay-20261015-225302`。脚本拒绝覆盖已有输出，再次复现须换新out；无需新launch。静态检查：`python3 -m py_compile util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_scenario_examples.py`。


## pdip-buffered-canonical-fec-10m-smoke-20261016-1534

状态：**拒绝并清理无效仿真产物**；类别 `05_smoke_setup`。此轮漏接 request confirmation，已由下述 v2 smoke 替代。输出 [`06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534`](06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534/EXPERIMENT.md)。范围 benchbase-twitter / SimPoint 3，两臂各 10M short test，无单独 warmup；并发 2，单臂 600s。实际参数及统计验证计划见 EXPERIMENT.md，目标 2/2 exit 0 和 short-test marker；分析只限该 workload。

启动：`sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534/launch.sh`。检查与绘图命令见实验文档。


### 1534 smoke 验证拒绝

`pdip-buffered-canonical-fec-10m-smoke-20261016-1534`：gem5 2/2 正常退出，但 buffered commit confirmation 漏接，finalizedFECs/accepted 为 0，runner 非零退出。结果无效，不纳入任何性能或覆盖率比较。替代：`pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541`；失败记录保留 rejection.json，已确认无残余进程并清理该拒绝版本的 binary/smoke/analysis/input-links；保留拒绝原因与源代码记录。


## pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541

状态：**完成并通过验证，2/2**；开始 2026-10-16 15:41:50 +08:00，结束 2026-10-16T15:46:27.395845+08:00，失败/重试 0/0，无残余进程。类别 `05_smoke_setup`；[实验文档](05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/EXPERIMENT.md)、[原始结果](05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/smoke/)、[逐臂 CSV](05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/analysis/metrics.csv)、[验证](05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/analysis/validation.json)、[PNG 图](05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/analysis/comparison.png)、[PDF 图](05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/analysis/comparison.pdf)。

范围：benchbase-twitter SimPoint 3；PDIP/event 与 PDIP/committed buffer，各 10M short test，无独立 warmup；并发 2，600s/臂。两臂同 binary SHA256 `01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574`，PDIP512x8/tag10/train25%、BTB8192、raw-VA、L2TLB1536/8、PTW off。这是匹配此前诊断条件的 smoke，不注册为标准 PTW32 baseline。

| Metric | PDIP | PDIP + committed buffer |
| --- | ---: | ---: |
| instructions | 10,000,000 | 10,000,001 |
| cycles | 12,012,666 | 12,095,466 |
| ipc | 0.832455 | 0.826756 |
| finalizedFECs | 38,880 | 44,857 |
| criticalBlocks | 7,129 | 12,247 |
| trainingEvents | 1,781 | 3,107 |
| predictorHits | 1,181,745 | 1,590,739 |
| targetTranslationRequests | 1,944,803 | 2,568,168 |
| droppedCacheSnoop | 1,699,501 | 2,379,525 |
| pfqEnqueued | 198,092 | 156,174 |
| pfqDequeued | 144,741 | 127,998 |
| pfqCanceled | 53,351 | 28,175 |
| duplicateDropped | 35,997 | 29,474 |
| accepted | 108,744 | 98,524 |
| timelyUseful | 95,535 | 87,573 |
| lateUseful | 5,164 | 882 |
| unused | 8,035 | 10,061 |
| pending | 10 | 8 |

本次修复：commit 才将 resteer 入 buffer；取消 source lookup eligibility；无 buffer 时 last-taken fallback；保持每次 FTQ insert 的当前 cache-line 查询；两臂共用 canonical miss 关联、commit confirmation 和 finalize；fallback training key 明确取 trigger。训练量已经恢复且超过 PDIP，accepted 的差距缩小到 -9.398%，IPC -0.685%。翻译候选增多但 cache snoop 过滤明显增加，进入 PFQ 的请求反而减少。timelyUseful 减少、unused 增加；只能说明本 workload 的结果，尚不能分解准确周期因果。

统计来自唯一完整 stats block 的 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`；IPC 为 `board.processor.cores1.core.commitStats0.numInsts / numCycles`。所有已配置闭合检查通过；注意 bufferedTriggerObserved 是 speculative candidate 观测数，buffered selection 是 refill 分配数，均不等于 committed FEC 训练数。每 FEC 只选一个 trigger，并非同时训练所有历史候选，因此 buffer 不保证最终 predictor 是 baseline 的超集。

复现命令（从 `/data1/GB/gem5` 执行）：

- 历史启动完整 wrapper argv：见实验文档 Scope and launch，以及 `smoke/launch-command.sh`；新运行必须用新时间戳目录。
- 完成检查：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541 # archive completion and closure checks`。
- 分析/CSV/绘图：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541`。
- build/static：`scons build/X86/gem5.fast -j16` 成功，`git diff --check` 和 analyzer py_compile 成功。

未启动正式矩阵；单 workload smoke 不发布 suite GeoMean 或一般性能结论。


## pdip-return-inclusive-10m-smoke-20261016-162852

状态：**完成并通过验证，2/2**；类别 `05_smoke_setup`。按用户要求纳入 Return：新增 `--pdip-include-returns`，贯通 runner/config/hierarchy 到现有 `ignore_returns=false`，同时作用于 event、buffered committed resteer 和 last-taken。保留历史默认和结果以冻结旧基线。Twitter/SP3，两臂各10M、无独立warmup、jobs2、timeout600s；复用同SHA binary，其他配置与1541 smoke匹配。

- 实验文档：[pdip-return-inclusive-10m-smoke-20261016-162852](05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852/EXPERIMENT.md)。
- 启动：`util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/smoke --expected-runs 2 --jobs 2 --marker "end of short instruction test" --interval 10 --wall-timeout 1800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/run_smoke.py`。
- 完成检查：`util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/smoke`。
- 分析/CSV/PNG/PDF：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852 --include-returns`。
- 验证：actual config ignore_returns=false，两臂 Return context FEC>0，bufferedRedirectIgnored=0，候选分类/selection/accepted/translation/PFQ闭合；只报告单工作负载 smoke 结果。


## Validated completion

- End time: 2026-10-16T16:33:00+08:00. Complete 2/2, failures0, simulation retries0; wrapper and gem5 exit0, exactly one short-test marker per arm and one complete stats block. No DB or matching residual runner/gem5 process.
- Initial wrapper invocation rejected before gem5 launch because the preflight completion-marker label lacked the exact required field name. Corrected the document and launched; no rejected simulation artifacts or mixed measurements.
- py_compile (five changed Python files), gem5 config --help, runner --dry-run argument propagation, diff check and analyzer all passed. No C++ change/new statistics; reused the same frozen binary deliberately.
- Actual measurement PDIP differs from matching historical arm only by ignore_returns true to false. Both new arms validate false, positive Return context FECs, bufferedRedirectIgnored=0, and all documented lifecycle/classification/selection/sample closures.

| Twitter/SP3/10M metric | PDIP incl Return | Buffered incl Return |
| --- | ---: | ---: |
| instructions | 10000007 | 10000001 |
| cycles | 12017794 | 11933584 |
| IPC | 0.8321000509744134 | 0.837971308535642 |
| Return context FECs (FTQ metadata) | 21619 | 22538 |
| ignored Return redirects | 0 | 0 |
| redirect candidates before commit | 0 | 363876 |
| squashed candidates | 0 | 55850 |
| refill assignments | 0 | 95007 |
| finalizedFECs | 42347 | 34127 |
| criticalBlocks | 6475 | 4295 |
| trainingEvents | 1599 | 1060 |
| accepted | 117344 | 133536 |
| timelyUseful | 97540 | 112324 |
| lateUseful | 8236 | 3466 |
| unused evicted | 11560 | 17727 |
| targetTranslationRequests | 1977299 | 2760705 |
| droppedCacheSnoop | 1726938 | 2497812 |
| PFQ enqueued | 200828 | 236788 |

| Buffered age metric, same workload/binary | Return excluded (1541 smoke) | Return included |
| --- | ---: | ---: |
| median cycles | 156 | 35 |
| mean cycles | 472.9887069911037 | 51.438925552854 |
| assignments | 98468 | 95007 |
| over1000 count | 13849 | 165 |
| over1000 fraction | 0.1406446764431084 | 0.0017367141368530739 |

新两臂 buffered/PDIP IPC = 1.007055951（+0.705595%）；cycles减少84,210（约0.701%）。历史不含Return时对应比值约0.993155。Return纳入后年龄长尾显著缩短，支持此前ignore_returns使更新稀疏的诊断。注意同时改变resteer和last-taken资格；没有拆分二者的贡献。unused从历史buffered的10,061增至17,727，不能宣称早期驱逐问题已消除或以年龄缩短解释全部性能变化。仅为Twitter/SP3的10M短测，无独立warmup，无suite结论或可复用基线注册。

历史默认保留以冻结现有baseline；当前及后续本对照显式使用 --pdip-include-returns。

原始输出：`/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852/smoke`；[逐臂CSV](05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852/analysis/metrics.csv)、[验证](05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852/analysis/validation.json)、[PNG](05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852/analysis/comparison.png)、[PDF](05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852/analysis/comparison.pdf)。当前完成检查/分析/绘图命令：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-return-inclusive-10m-smoke-20261016-162852 --include-returns`。


## pdip-buffered-return-11point-1m10m-20261016-164642

状态：**完成并通过验证，22/22；失败0、重试0**，已归档至 `03_diagnostics`。用户启动wrapper，2026-10-16T16:53:36+08:00 开始、2026-10-16T17:09:38+08:00 结束。固定11点，两臂各1M warmup+10M ROI；PDIP base忽略Return，buffered纳入Return。两臂同一SHA binary `01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574`、raw VA、512x8/tag10/25%、BTB8192、L2TLB1536/8、PTWoff；buffer6/margin10；jobs16。全部任务唯一SimPoint完成marker、warmup marker、两完整stats block、exit0；配置、冻结argv/input/hash、MetricsV2/FTQ/FEC闭合通过；无DB、无匹配残留runner/gem5。

- [实验文档](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/EXPERIMENT.md)、[归档记录](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/archive-record.json)、[验收](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/validation.json)。
- 原始运行目录已从06_running移至[完整原始输出](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/formal/)；manifest/command.json/launch.sh/run-status保留启动时原路径，未改写provenance。不得在旧launch.sh上复跑，新测量须新ID。
- 历史完整wrapper命令见EXPERIMENT.md Scope and launch、launch.sh（expected22/jobs16/marker/3600s单任务/14400s总超时）。
- 当前完成检查/CSV/性能绘图：`python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642`。
- 诊断CSV/绘图：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642`。
- 统计来自 `board.processor.cores1.core.commitStats0.numInsts/numCycles`，最终reset后的10M block；PDIP为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`。新脚本只读取已有统计，无C++/计数定义变化，无新模拟。静态解析和22臂/11点派生计数、闭合/汇总验证通过。

| Workload/SP | PDIP base IPC | Buffered IPC | IPC变化 | cycles变化 |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 0.996038 | 0.997979 | +0.195% | -0.194% |
| kafka.final/2 | 0.548339 | 0.548884 | +0.099% | -0.099% |
| tpcc2/2 | 0.592076 | 0.596682 | +0.778% | -0.772% |
| tomcat.dacapo-new/1 | 0.619278 | 0.618480 | -0.129% | +0.129% |
| ycsb/3 | 0.854132 | 0.861148 | +0.821% | -0.815% |
| twitter/3 | 0.852541 | 0.859256 | +0.788% | -0.781% |
| voter/3 | 0.850846 | 0.851748 | +0.106% | -0.106% |
| smallbank/1 | 0.496823 | 0.515982 | +3.856% | -3.713% |
| tatp/0 | 0.553888 | 0.561271 | +1.333% | -1.315% |
| sibench/0 | 0.573208 | 0.581924 | +1.521% | -1.498% |
| noop/0 | 0.521759 | 0.554278 | +6.232% | -5.867% |
| GeoMean（11固定点等权） | — | — | +1.402% | — |

GeoMean=1.014016860（+1.401686%），10点提升、1点小幅回退。raw cycles合计171,298,371→168,581,121（−2,717,250，−1.586267%）；raw求和不能代替等权IPC GeoMean。

| Workload/SP | accepted变化 | timely useful变化 | late useful变化 | unused变化 | accuracy base→buf | I-cache等待变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | +2.23% | +9.50% | -70.71% | -21.16% | 83.67%→87.41% | -0.62% |
| kafka.final/2 | +40.75% | +22.41% | -64.60% | +91.65% | 69.41%→58.41% | +0.71% |
| tpcc2/2 | +24.13% | -3.74% | -75.75% | +50.80% | 43.81%→31.75% | +0.10% |
| tomcat.dacapo-new/1 | +33.45% | +10.49% | -93.62% | +103.93% | 70.96%→55.62% | +0.56% |
| ycsb/3 | +21.33% | +24.56% | -80.66% | +53.44% | 89.58%→86.82% | -1.92% |
| twitter/3 | +22.63% | +17.31% | -34.99% | +125.10% | 92.68%→86.56% | -1.72% |
| voter/3 | +19.55% | +19.89% | -71.42% | +55.79% | 89.49%→86.31% | -1.01% |
| smallbank/1 | +18.79% | +16.42% | -71.71% | +50.70% | 72.10%→64.61% | -5.46% |
| tatp/0 | +15.69% | +10.09% | -80.04% | +65.86% | 77.37%→67.56% | -2.84% |
| sibench/0 | +15.55% | +12.20% | -79.49% | +63.61% | 80.02%→71.71% | -2.65% |
| noop/0 | +21.80% | +21.50% | -68.36% | +51.02% | 67.02%→59.11% | -7.25% |

| 11点原始计数求和或计数比率 | PDIP base | Buffered | 变化 |
| --- | ---: | ---: | ---: |
| accepted | 2,245,458 | 2,668,736 | +18.85% |
| timelyUseful | 1,542,204 | 1,772,411 | +14.93% |
| lateUseful | 165,041 | 43,098 | -73.89% |
| unused | 537,944 | 852,853 | +58.54% |
| trainingEvents | 47,141 | 37,239 | -21.01% |
| criticalBlocks | 191,719 | 151,578 | -20.94% |
| targetTranslationRequests | 52,051,995 | 60,295,288 | +15.84% |
| l1iDemandMisses | 1,660,158 | 1,542,690 | -7.08% |
| fetchIcacheWaitCycles | 58,378,243 | 56,865,644 | -2.59% |
| fetchItlbWaitCycles | 2,630,053 | 2,495,886 | -5.10% |
| decodeIdleCycles | 65,655,090 | 63,978,425 | -2.55% |
| pdipAccuracyPct | 76.0310% | 68.0288% | -8.0022 pp |
| pdipUnusedPct | 23.9570% | 31.9572% | +8.0002 pp |
| combinedTimelyCoveragePct | 73.8092% | 76.0627% | +2.2535 pp |

| Workload/SP | commit→miss median cycles | mean cycles | >1000 samples / total | >1000比例 |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 129 | 528.48 | 10543/61224 | 17.220% |
| kafka.final/2 | 43 | 157.57 | 1087/42090 | 2.583% |
| tpcc2/2 | 67 | 180.98 | 2204/92835 | 2.374% |
| tomcat.dacapo-new/1 | 42 | 162.31 | 1141/48503 | 2.352% |
| ycsb/3 | 35 | 47.12 | 13/98578 | 0.013% |
| twitter/3 | 35 | 45.67 | 50/91638 | 0.055% |
| voter/3 | 37 | 52.16 | 48/86649 | 0.055% |
| smallbank/1 | 42 | 60.24 | 25/293992 | 0.009% |
| tatp/0 | 41 | 61.13 | 378/251394 | 0.150% |
| sibench/0 | 40 | 52.70 | 86/246756 | 0.035% |
| noop/0 | 49 | 89.03 | 227/213026 | 0.107% |

收益集中在 Noop、Smallbank：Noop IPC+6.232%，cycles少1,124,426，fetch I-cache等待7,394,196→6,857,776（−7.25%），L1I demand misses239,681→220,732（−7.91%）；Smallbank IPC+3.856%，cycles少747,371，I-cache等待8,141,688→7,696,773（−5.46%），L1I demand misses324,909→297,808（−8.34%）。这些测量与指令供应改善一致，但各等待/空闲周期重叠，不能相加当作严格的cycle归因。两点合计减少1,871,797 cycles，占所有点净减少2,717,250 cycles的68.89%；该占比是raw cycles之和，不是GeoMean贡献拆分。

Tomcat只有−0.129%的小幅回退：accepted45,637→60,901（+33.45%），timelyUseful30,551→33,756，但unused13,238→26,996（+103.93%），accuracy70.96%→55.62%；target translations+65.12%，fetch I-cache等待+0.56%、ITLB等待+3.58%、decode Idle+1.02%。更多预取没有改善此点的等待时间；额外流量、污染或关键路径覆盖差是候选解释，现有计数不足以验证哪项主导。没有多次重复，不能将±0.1%量级当成稳定普遍收益/退化。

TPCC2也不支持“性能提升必定来自更高I-cache覆盖率”：IPC+0.778%，但PDIP及时有用数−3.74%、combined timely coverage−0.404pp、L1I demand misses+1.21%、I-cache等待+0.10%；ITLB等待−9.25%。这是同时发生的供应/翻译时序变化，不能从aggregate统计证明某单一因果链。

总体PDIP accepted+18.85%、timelyUseful+14.93%、lateUseful−73.89%，但unused+58.54%、accuracy76.03%→68.03%。FDIP timelyUseful3,680,760→3,606,174（−2.03%），说明部分PDIP owner收益会伴随原有FDIP供应减少；不能把PDIP全部增量当作系统净增量。FDIP+PDIP combined timely episode coverage（及时供应首次demand episodes /全部首次demand episodes）73.81%→76.06%，实际L1I demand miss计数−7.08%、fetch I-cache等待−2.59%，与净性能改善一致。该coverage不是全部I-cache访问hit rate。PDIP criticalBlocks与trainingEvents都下降约21%，不能据训练数减少判定退化，因为它们与剩余critical miss和25%训练抽样相关，且TPCC/Kafka/Tomcat反而上升。

纳入Return后，YCSB/Twitter/Voter/Smallbank/TATP/Sibench/Noop所选event的median为35–49cycles；但Verilator仍median129、mean528.48cycles，>1000占17.220%，Kafka/TPCC/Tomcat仍约2.35–2.58%。这证明长滞留并未在所有workload消失。该年龄是event commit→miss分配间隔；不能直接据此断定预取cache line在使用前被踢出，unused也未区分提前驱逐和永不需求。

本比较同时改变buffer与Return资格，不能隔离buffer本身或Return本身的贡献。范围仅11个固定点和10M ROI，不作全SimPoint权重suite结论；历史quick-points.csv中的weight仅作选择记录，真实权重以日志/冻结SimPoint输入为准，diagnostic-per-arm.csv已保存actualSimpointWeight，未用于本次等权GeoMean。

[逐点性能CSV](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/per-point.csv)、[逐臂完整计数CSV](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/per-arm.csv)、[诊断逐点CSV](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/diagnostic-per-point.csv)、[诊断逐臂CSV](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/diagnostic-per-arm.csv)、[性能PNG](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/performance.png)/[PDF](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/performance.pdf)、[诊断PNG](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/diagnostics.png)/[PDF](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/analysis/diagnostics.pdf)。


## pdip-buffered-encode-return-smoke-20261016-172421

状态：**组合功能smoke完成，1/1**；已归档[EXPERIMENT.md](05_smoke_setup/pdip-buffered-encode-return-smoke-20261016-172421/EXPERIMENT.md)。Twitter/SP3，10M short test，无独立warmup、jobs1、timeout600s；同一SHA `01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574`。候选buffer6/margin10+Return+source-relative target encoding(payload60/confidence2)，usefulness feedback关闭。

- 历史测试启动：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-smoke-20261016-172421/run_smoke.py`；是短功能smoke，未启动正式矩阵。
- 验证：actual config及PDIP/FDIP/wrapper MetricsV2、FTQ/FEC、buffer诊断/年龄hist闭合；编码live rows>0且<=4096，confidence increment/decrement/invalidation=0；无SQL。统计来自唯一stats block的测量core1/PDIP prefetchers1。
- 完成检查：analysis/validation.json；CSV/绘图由run_smoke.py在测试结束后生成analysis/metrics.csv、smoke.png/pdf。单臂功能测试不发布比较或GeoMean。

## pdip-buffered-encode-return-11point-1m10m-20261016-172331

状态：**准备阶段被用户改为candidate-only，未启动0/22**；由下方 pdip-buffered-encode-return-candidate-1m10m-20261016-173033 替代，旧准备目录保留。此前待执行[EXPERIMENT.md](06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331/EXPERIMENT.md)。固定11点，每臂1M warmup+10M measurement，jobs16，单任务3600s、总14400s；与上轮相同binary/runtime/inputs。PDIP base保持raw VA/event training/忽略Return；candidate为buffer6/margin10+Return+source-relative target encoding(payload60/confidence2)。encoding feedback/issue-all关闭。两臂统一PDIP512x8/tag10/25%、BTB8192、L2TLB1536/8、PTWoff；raw VA flag与encoding flag互斥。

- 用户启动（完整wrapper→22/22验收→CSV/PNG/PDF→诊断）：`bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331/launch.sh`。完整外层wrapper argv见EXPERIMENT.md，完整22条gem5 argv见manifest.json。
- 完成监控：`util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331 --follow`。
- 完成检查/分析/CSV/性能图：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331`。
- 诊断CSV/图：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331`。
- smoke证据重验：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331 --smoke-evidence`；候选新组合smoke见上一条。准备阶段验证了22条argv、59个输入fingerprints、互斥标志、原22次raw运行的默认兼容性、脚本语法和wrapper预检。
- 指标：测量core1最终reset后10M block的commitStats0.numInsts/numCycles；PDIP prefetchers1原始计数及FDIP/wrapper MetricsV2；新增分析encoded live rows/encoded victim evictions/feedback counters，未修改C++统计定义。正式须22/22唯一SimPoint marker、两块统计、exit0、全部配置/闭合/manifest通过且无残留进程。
- 输出：analysis/per-point.csv、per-arm.csv、summary.json、validation.json、performance.png/pdf、diagnostic-per-point.csv及diagnostics.png/pdf；全22任务通过后才生成性能汇总。该比较同时改变buffer/Return/encoding，不能独立归因；不是PTW32标准基线注册，不混用旧base测量。


## pdip-buffered-encode-return-candidate-1m10m-20261016-173033

状态：**完成并验收，11/11新candidate + 11/11复用baseline；失败0、重试0**。已归档[EXPERIMENT.md](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/EXPERIMENT.md)；开始2026-10-16T17:31:43+08:00，结束2026-10-16T17:46:14+08:00。按用户明确授权，代理只启动11个候选，未重跑base；正式外层run_experiment.sh expected11/jobs16/单任务3600s/总7200s，wrapper与runner/gem5 exit0。所有新任务唯一SimPoint marker、warmup marker、两完整stats块、无SQL/残留进程；22条比较数据全部配置/闭合通过。

固定11点、1M warmup+10M ROI；候选buffer6/margin10+Return+source-relative encode target(payload60/confidence2)，usefulness feedback与issue-all关闭。Base继续raw VA/event training/忽略Return。统一PDIP512x8/tag10/25%、BTB8192、L2TLB1536/8、PTWoff。Baseline来自先前完整22/22矩阵的11个base点，复用前核对同SHA binary、全部runtime文件、59个输入fingerprints、相同SID/区间/除artifact路径外全部模拟argv；55个base命令/配置/stats/log/exit-status文件SHA已冻结在manifest。

- 历史启动完整wrapper命令见EXPERIMENT.md Scope and launch与launch.sh（启动路径保留06_running），实际11条gem5 argv见manifest。当前目录已归档，历史启动脚本仅作provenance，新模拟需新ID。
- 完成检查/分析/CSV/性能绘图：`python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`。
- 诊断CSV/图：`python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`。
- 与此前raw buffered逐点比较及CSV/图：`python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_encoded_buffered.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`。
- [验收](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/validation.json)、[逐臂计数及来源CSV](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/per-arm.csv)、[逐点性能CSV](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/per-point.csv)、[编码对照CSV](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-comparison.csv)、[诊断逐点CSV](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/diagnostic-per-point.csv)。统计来自core1最终10M reset block与PDIP prefetchers1/FDIP/wrapper；无新C++统计或build。
- [性能PNG](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/performance.png)/[PDF](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/performance.pdf)、[诊断PNG](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/diagnostics.png)/[PDF](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/diagnostics.pdf)、[encode/raw比较PNG](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-comparison.png)/[PDF](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-comparison.pdf)。各图/表包含所有11点，normalized图含GeoMean。

| Workload/SP | Base IPC | Buffered raw vs base | Buffered encode vs base | encode vs raw buffered |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 0.996038 | +0.195% | +0.148% | -0.047% |
| kafka.final/2 | 0.548339 | +0.099% | -0.454% | -0.553% |
| tpcc2/2 | 0.592076 | +0.778% | -0.141% | -0.911% |
| tomcat.dacapo-new/1 | 0.619278 | -0.129% | +0.210% | +0.339% |
| ycsb/3 | 0.854132 | +0.821% | +0.566% | -0.253% |
| twitter/3 | 0.852541 | +0.788% | +0.061% | -0.721% |
| voter/3 | 0.850846 | +0.106% | +0.002% | -0.104% |
| smallbank/1 | 0.496823 | +3.856% | +2.783% | -1.034% |
| tatp/0 | 0.553888 | +1.333% | +1.247% | -0.085% |
| sibench/0 | 0.573208 | +1.521% | +1.153% | -0.362% |
| noop/0 | 0.521759 | +6.232% | +5.597% | -0.598% |
| GeoMean（11固定点等权） | — | +1.402% | +1.002% | −0.394% |

| Workload/SP | encoded live rows | encoded victim evictions | feedback inc/dec/invalidation |
| --- | ---: | ---: | --- |
| verilator/0 | 888 | 356 | 0/0/0 |
| kafka.final/2 | 1056 | 274 | 0/0/0 |
| tpcc2/2 | 3213 | 1193 | 0/0/0 |
| tomcat.dacapo-new/1 | 1109 | 257 | 0/0/0 |
| ycsb/3 | 327 | 168 | 0/0/0 |
| twitter/3 | 332 | 219 | 0/0/0 |
| voter/3 | 331 | 334 | 0/0/0 |
| smallbank/1 | 1873 | 2748 | 0/0/0 |
| tatp/0 | 1738 | 1806 | 0/0/0 |
| sibench/0 | 875 | 2056 | 0/0/0 |
| noop/0 | 2265 | 2191 | 0/0/0 |

| 原始计数求和 / 比率 | 先前raw buffered | 新encoded buffered | 变化 |
| --- | ---: | ---: | ---: |
| accepted | 2,668,736 | 2,488,924 | -6.74% |
| timelyUseful | 1,772,411 | 1,696,297 | -4.29% |
| lateUseful | 43,098 | 44,562 | +3.40% |
| unused | 852,853 | 747,700 | -12.33% |
| targetTranslationRequests | 60,295,288 | 53,625,020 | -11.06% |
| criticalBlocks | 151,578 | 163,630 | +7.95% |
| trainingEvents | 37,239 | 36,192 | -2.81% |
| l1iDemandMisses | 1,542,690 | 1,587,806 | +2.92% |
| fetchIcacheWaitCycles | 56,865,644 | 57,131,125 | +0.47% |
| pdipAccuracyPct | 68.0288% | 69.9442% | +1.9154 pp |
| combinedTimelyCoveragePct | 76.0627% | 75.2494% | -0.8133 pp |

相对PDIP base，encoded候选9点正向、2点负向；Noop+5.597%、Smallbank+2.783%，Kafka−0.454%、TPCC2−0.141%。原始cycles合计171,298,371→169,301,459（−1,996,912 cycles）；GeoMean按11点IPC比值等权，不能由raw cycles求和代替。

与此前raw buffered相比，encoded的IPC GeoMean低0.394361%，10点下降、Tomcat上升。新旧候选的实际PDIP配置逐点比对，仅source_relative_target_encoding与virtual_targets两字段变化；编码路径仍以VA工作。这给出本次加入编码后的直接测量差别，但每点仅一次运行，无显著性/稳定性检验，不能把很小变化当普遍结论。

编码减少了accepted、翻译请求和unused，但timelyUseful也减少，combined timely episode coverage由76.06%降到75.25%，仍高于PDIP base73.81%。I-cache demand misses与fetch I-cache等待比raw buffered增加；因此节省预取流量没有转化成更高性能。配置/统计证明编码路径被执行，所有confidence feedback计数为0；victim eviction计数只描述编码payload满后的target替换，不能单凭它确定哪个关键target丢失或完整解释性能差距。需要target级证据才能分离编码容量、跨度、替换和关键路径覆盖的具体贡献。

与PDIP base的比较同时含buffer/Return/encoding差异；与先前raw buffered的逐点比较保持相同Return和buffer设置，用于观察新增encoding。仅11固定点、1M+10M，不是全SimPoint加权suite或标准PTW32归一化注册。Baseline实际复用且未重跑，source_run/reused字段明确标记来源；原始命令、binary/runtime/输入及baseline测量证据hash均保留。


### 编码后性能回退的机制分析（11/11 已验收点，离线重读最终 ROI）

本节比较 **encoded buffered + Return 与 raw buffered + Return**，两者buffer/Return策略相同；11点IPC GeoMean变化−0.394361%。encoded相对忽略Return的PDIP base仍为+1.001797%。没有新启动gem5、修改C++或改变原始测量。

复现：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_encoding_mechanisms.py --root results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033`。脚本先核验冻结manifest和两矩阵22/22验收，读取core1/PDIP prefetchers1的最后完整reset ROI块，检查训练mutation/target/confidence与live row闭合。当前pdip.cc Git blob `5d22f6e008067e8e8d05f5e2c0463cad0842bf48` 与构建证据patch的目标blob一致，源码机制与实际binary来源对应。

证据：[逐点机制CSV](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-mechanisms.csv)、[语义闭合与原始stats SHA256](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-mechanisms-validation.json)、[容量/confidence/流量图PNG](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-mechanisms.png)/[PDF](03_diagnostics/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/analysis/encoding-mechanisms.pdf)。图中容量/confidence是最终快照，不作GeoMean；IPC的11点与GeoMean沿用encoding-comparison.csv/PNG。

**源码确认的行为变化：**

1. `pdip.cc:2516–2541`：encoding开启且issue_all=false时，confidence=0的target不发出；按confidence排序后的第3/4个target还需饱和confidence=3。raw没有该筛选。`pdip.cc:2288`：已建立trigger中新插入target的confidence初始化0，后续命中训练/邻接mask训练才增加。比如已学到A后新增B，raw能马上使用B，encoded必须等B再次通过训练；训练概率25%时，该确认可能错过后续需要它的时机。这里的25%是候选训练抽样，不是每次lookup25%，也不能把平均等待直接换成cycles。关闭usefulness feedback只让运行时usefulness增减/失效为0（1818行），不会关闭训练confidence或发出门槛。

2. `pdip.cc:1949–1953`：XOR码宽无法在60bit payload放下一个target时，直接拒绝训练。11点raw `targetAddressOverflows=0`，encoded **11,840**，占encoded criticalBlocks 163,630的7.24%。此计数发生在sample结果判断之前，不能说损失了11,840次原本会成功的抽样训练。payload公式为 `min(4, floor(60/(XOR_width+4mask+2confidence)))`；XOR_width≥55即容量0。常规x86高/低canonical半区之间bit63不同，line地址XOR宽度58，单target需要64bit而放不进60bit，因此跨用户/内核半区的相关性必然被拒绝。该机制由源码证明；本轮无地址级日志，不能把全部11,840次实测拒绝都归因为用户/内核切换。

3. `pdip.cc:2239–2261`：encoded用共同最大XOR码宽决定行容量，满时淘汰最低confidence target；raw固定2个target、满时淘汰最早插入target。两者保留集合不保证包含关系。encoded victim eviction合计11,602次，但raw也有替换且此专属counter为0，不能把11,602直接当成相对raw新增淘汰。最终capacity=1行仅67/14,007=0.48%，所以现有快照不支持“多数行被压成单target”解释；快照也不能排除ROI中短暂容量收缩。

4. `pdip.cc:1932–1944`：encoding还将已知、精确匹配且confidence=3目标的训练抽样从25%降为整数6%。这会改变刷新和抽样序列，意味着本次开关同时改变表示、发出、训练及target替换；不能称为纯表示压缩实验，也不能把训练Events下降全归因于capacity。新目标仍按25%候选抽样。两臂latency相同，targetAddress仅同步XOR还原，没有增加模拟decode cycle的路径。

**快照与测量分别说明什么：**11点最终live target引用求和raw18,859→encoded19,770（+4.83%），但encoded其中3,523个confidence=0（17.82%）不能发出，扣除此门槛后最多16,247个可用，之后第3/4目标门槛可能继续减少。以上是跨11个独立最终快照求和，不是一张表的占用，也不是ROI lookup加权拒绝率。最终实际含3/4个target的行仅671/14,007（4.79%），平均1.411个target/非空行；capacity提升未充分转为可发出的target覆盖。

训练mutation采样中，raw/encoded记录target样本62,397/65,103，其中confidence0样本35,119/18,810；这些样本按训练更新时刻采样且ROI reset，既非cycle占比也非lookup占比。它们验证低confidence状态存在，不能据此量化整段ROI门槛抑制的请求数。

| Workload/SP | IPC encode/raw | PDIP accepted变化 | PDIP timelyUseful变化 | 最终confidence0 target占比 | 编码范围拒绝 | L1I demand miss变化 | fetch I-cache等待变化 |

| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |

| verilator/0 | -0.047% | -1.07% | -2.79% | 17.44% | 29 | +2.42% | +0.12% |

| kafka.final/2 | -0.553% | -14.08% | -9.36% | 15.40% | 532 | +0.44% | -0.11% |

| tpcc2/2 | -0.911% | -27.08% | -19.58% | 19.13% | 283 | -0.45% | -0.36% |

| tomcat.dacapo-new/1 | +0.339% | -13.93% | -9.20% | 14.48% | 654 | -0.56% | -0.55% |

| ycsb/3 | -0.253% | -1.59% | -2.41% | 7.40% | 691 | +4.91% | +0.62% |

| twitter/3 | -0.721% | -5.72% | -3.33% | 10.34% | 682 | -0.41% | +1.17% |

| voter/3 | -0.104% | -3.46% | -2.20% | 9.79% | 700 | +4.75% | +0.18% |

| smallbank/1 | -1.034% | -7.09% | -5.04% | 18.96% | 2,641 | +2.41% | +1.21% |

| tatp/0 | -0.085% | -5.67% | -2.45% | 19.75% | 2,036 | +2.91% | +0.45% |

| sibench/0 | -0.362% | -4.16% | -4.03% | 13.22% | 1,889 | +7.19% | +0.45% |

| noop/0 | -0.598% | -7.39% | -5.75% | 20.97% | 1,703 | +1.49% | +1.11% |

| GeoMean（仅IPC比值） | −0.394% | — | — | — | — | — | — |

整体原始计数：candidates60,494,998→53,837,113（−11.01%）；accepted2,668,736→2,488,924（−6.74%），timelyUseful1,772,411→1,696,297（−4.29%），unused852,853→747,700（−12.33%）。准确率68.03%→69.94%，combined timely episode coverage76.0627%→75.2494%，combined demandMissEpisodes1,692,723→1,750,825。L1I demand misses增加45,116，fetch I-cache等待增加265,481cycles，fetch ITLB等待增加72,232cycles；总cycles增加720,338。等待计数不可简单相加归因于总cycles。

**实测结论与因果边界：**encoded整体节省了较多无用流量，同时也减少及时供应，并伴随更多demand miss与等待；这与整体IPC回退一致。Smallbank增加202,394cycles/I-cache等待92,917cycles；Noop增加108,624/76,071，支持关键供应受损的方向。但TPCC2增加154,130cycles时L1I miss反而少426、I-cache等待少19,723，ITLB等待多34,075；这些粗粒度计数无法完整解释其损失。Tomcat即使及时PDIP预取减少9.20%，IPC仍提升0.339%，说明不能用PDIP数量单独判定性能。尚无逐lookup门槛拒绝、目标地址/关键路径对应证据，不能给confidence门槛、地址范围、替换各分配损失比例，也不能据此把buffer滞留认定为本次新增回退原因。

若做最小干预验证，先保持encoding、buffer、Return、payload与替换不变，仅开启`--pdip-target-encoding-issue-all`以移除confidence发出门槛；该消融仍保留地址范围拒绝和6%稳定目标刷新，需要后续独立干预才能拆分这些贡献。本轮只完成离线诊断，未启动该新实验。


## pdip-buffered-encode-issueall-11point-1m10m-20261016-192429

状态：**完成并验收，11/11新issue-all candidate＋11/11复用base；仿真失败0、重试0、无残留进程**。开始2026-10-16T11:27:20+00:00，结束2026-10-16T11:42:37+00:00（UTC；北京时间19:27:20至19:42:37）。已归档[EXPERIMENT.md](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/EXPERIMENT.md)、[归档检查](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/archive-record.json)。

用户要求关闭confidence发出并重跑，范围沿用原11固定workload/SP，1M warmup＋10M ROI。只新增`--pdip-target-encoding-issue-all`，11份actual PDIP配置唯一变化为`target_encoding_issue_all=false→true`。该已有开关同时跳过confidence筛选与同块confidence排序，恢复表内顺序；训练confidence、替换、60bit payload、范围拒绝、饱和目标6%刷新保留。buffer6/margin10/Return纳入、BTB8192、PDIP512x8/tag10/train25%、L2TLB1536/8/PTWoff、无SQL保持。PDIP base继续忽略Return。使用相同binary SHA `01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574`，没有C++改动或重编译。

Baseline和旧candidate复用：相同binary/runtime/59输入fingerprints/argv已核验，55个base文件SHA、另120个raw/gated对照文件SHA固定。[预检](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/preflight-validation.json)、[实际配置](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/live-config-validation.json)、[主验收](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/validation.json)、[逐臂语义](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/details-validation.json)、[单参数对照](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-comparison-validation.json)、[hist闭合](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/encoding-mechanisms-validation.json)。各新任务唯一SimPoint与warmup结束marker、两完整stats块、exit0；core1/L1I prefetchers1取最终reset ROI，FDIP/wrapper生命周期及共享episode闭合通过。

启动历史：`bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/launch.sh`，外层run_experiment.sh完整命令保留于文档和launch-command.sh，expected11/jobs16/单任务3600s/总7200s。用户明确授权代理运行，已有baseline未重跑；新仿真必须新建时间戳目录。本次分析/完成检查/CSV/PNG/PDF重放命令：

- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/analyze_pdip_buffered_return_details.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis-code/compare_pdip_issue_all.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/code/compare_pdip_encoded_buffered.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`
- `python3 /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis-code/analyze_pdip_encoding_mechanisms.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`

后处理修正：冻结初版比较器依赖旧分析器未生成的额外details回执及旧raw CSV未有的可选列，机制图标题还缺少字符串连接符。已修复离线兼容/绘图，不改变指标定义、配置或测量数据，未重新仿真。原code/manifest保留，已验证修正版冻结于analysis-code/，SHA与说明见[后处理校验](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/postprocess-validation.json)。归档后全部5个命令已重放通过。

[四臂逐点原始计数CSV（44行）](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-four-arm.csv)、[逐点对照CSV](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-comparison.csv)、[对照PNG](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-comparison.png)/[PDF](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-comparison.pdf)、[机制CSV](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/encoding-mechanisms.csv)、[机制图PNG](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/encoding-mechanisms.png)/[PDF](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/encoding-mechanisms.pdf)。每项报告指标族的全部11点均在CSV中，归一化IPC图含GeoMean；还保留per-arm/per-point、diagnostic-per-arm/per-point及对应图。

| Workload/SP | raw/base | gated/base | issue-all/base | issue-all/gated | issue-all/raw |
| --- | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | +0.195% | +0.148% | +0.347% | +0.199% | +0.151% |
| kafka.final/2 | +0.099% | -0.454% | -0.387% | +0.067% | -0.486% |
| tpcc2/2 | +0.778% | -0.141% | +0.187% | +0.328% | -0.586% |
| tomcat.dacapo-new/1 | -0.129% | +0.210% | -0.287% | -0.495% | -0.158% |
| ycsb/3 | +0.821% | +0.566% | +0.785% | +0.217% | -0.036% |
| twitter/3 | +0.788% | +0.061% | +0.196% | +0.135% | -0.587% |
| voter/3 | +0.106% | +0.002% | -0.077% | -0.079% | -0.183% |
| smallbank/1 | +3.856% | +2.783% | +4.332% | +1.507% | +0.458% |
| tatp/0 | +1.333% | +1.247% | +1.666% | +0.414% | +0.329% |
| sibench/0 | +1.521% | +1.153% | +1.600% | +0.442% | +0.078% |
| noop/0 | +6.232% | +5.597% | +7.750% | +2.039% | +1.428% |
| GeoMean（11点等权） | +1.401686% | +1.001797% | +1.437702% | +0.431581% | +0.035518% |

| 原始计数求和或按原始分母计算的比率 | gated | issue-all | 变化 |
| --- | ---: | ---: | ---: |
| cycles | 169,301,459 | 168,459,671 | -0.497% |
| accepted | 2,488,924 | 2,792,492 | +12.197% |
| timelyUseful | 1,696,297 | 1,840,269 | +8.487% |
| lateUseful | 44,562 | 51,177 | +14.844% |
| unused | 747,700 | 900,561 | +20.444% |
| trainingEvents | 36,192 | 31,901 | -11.856% |
| criticalBlocks | 163,630 | 145,668 | -10.977% |
| targetTranslationRequests | 53,625,020 | 65,530,783 | +22.202% |
| combined_demandMissEpisodes | 1,750,825 | 1,685,459 | -3.733% |
| l1iDemandMisses | 1,587,806 | 1,535,889 | -3.270% |
| fetchIcacheWaitCycles | 57,131,125 | 56,698,687 | -0.757% |
| fetchItlbWaitCycles | 2,568,118 | 2,509,423 | -2.286% |
| decodeIdleCycles | 64,364,156 | 63,821,660 | -0.843% |
| itlbWalks | 1,418,109 | 1,492,763 | +5.264% |
| pdipAccuracyPct | 69.944241% | 67.733265% | -2.210976 pp |
| combined_timelyCoveragePct | 75.249379% | 76.228349% | +0.978970 pp |

| Workload/SP | accepted变化 | timelyUseful变化 | unused变化 | L1I demand miss变化 | I-cache等待变化 | combined及时覆盖 gated→issue-all |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | +14.39% | +12.57% | +24.68% | -2.23% | -0.32% | 91.951%→92.066% |
| kafka.final/2 | +27.23% | +20.69% | +38.17% | +4.45% | +0.13% | 75.213%→75.357% |
| tpcc2/2 | +36.43% | +29.41% | +40.18% | -0.29% | +0.57% | 63.773%→64.489% |
| tomcat.dacapo-new/1 | +20.56% | +11.72% | +32.91% | -1.71% | +0.73% | 72.655%→73.554% |
| ycsb/3 | +1.59% | +2.14% | -0.86% | -4.94% | -0.49% | 77.404%→78.369% |
| twitter/3 | +4.44% | +2.08% | +17.36% | +4.97% | -0.21% | 79.257%→78.487% |
| voter/3 | +4.31% | +4.92% | -0.22% | -4.83% | +0.07% | 79.681%→80.814% |
| smallbank/1 | +14.86% | +10.38% | +23.14% | -4.65% | -2.07% | 70.870%→72.333% |
| tatp/0 | +11.81% | +8.70% | +18.53% | -3.06% | -0.92% | 73.095%→74.231% |
| sibench/0 | +7.59% | +6.93% | +8.98% | -7.30% | -1.34% | 73.711%→75.550% |
| noop/0 | +16.76% | +11.53% | +24.89% | -2.18% | -2.13% | 64.871%→66.078% |

| Workload/SP | issue-all live rows | confidence0 targets（现在可发出） | 编码范围拒绝 | encoded victim evictions |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 870 | 211 | 28 | 330 |
| kafka.final/2 | 989 | 228 | 538 | 323 |
| tpcc2/2 | 3,206 | 871 | 256 | 1,078 |
| tomcat.dacapo-new/1 | 1,155 | 221 | 670 | 285 |
| ycsb/3 | 332 | 80 | 689 | 330 |
| twitter/3 | 306 | 76 | 678 | 551 |
| voter/3 | 327 | 78 | 704 | 728 |
| smallbank/1 | 1,802 | 765 | 2,695 | 2,646 |
| tatp/0 | 1,665 | 615 | 2,342 | 1,810 |
| sibench/0 | 858 | 334 | 1,862 | 1,859 |
| noop/0 | 2,207 | 913 | 1,678 | 2,172 |

**实测判断：移除confidence发出选择/排序后，上一轮encoding的整体IPC回退被收回。** 相对gated，9点提升、Tomcat/Voter下降；IPC GeoMean+0.431581%，从相对base+1.001797%恢复至+1.437702%。相对raw buffered仅+0.035518%，应解读为本轮基本相当，不能据微小差异宣称encoding独立性能收益。

这次是单配置字段干预证据：accepted+12.20%、timelyUseful+8.49%、combined及时覆盖率75.2494%→76.2283%，L1I demand miss−3.27%、I-cache等待−0.76%，支持原confidence发出策略损害整体及时供应。代价为unused+20.44%、target翻译请求+22.20%、ITLB walks+5.26%，准确率69.94%→67.73%；更多流量带回及时供应，因此准确率不足以决定性能。frontend等待计数有重叠，不能相加归因为总cycles。

Noop+2.039%、Smallbank+1.507%改善较明显；Tomcat−0.495%、Voter−0.079%，说明全发出并非每点更优。Tomcat L1I demand miss减少1.71%而I-cache等待增加0.73%，仅靠总miss或unused数不能确认其回退机制；排序/目标关键时序及竞争仍需更细证据。

保留的编码范围拒绝12,140次、victim eviction12,112次，最终confidence0 target4,392个现在可发出。计数也受预取改变miss/训练输入的反馈影响；拒绝发生在sample判定之前，不能当成成功抽样训练损失。live直方图是最终快照，mutation按训练更新采样，都不是lookup加权比例。

限制：仅11固定点、1M+10M、每点单次，没有重复显著性或完整SimPoint权重结论。开关同时移除confidence排序/筛选，未拆分两者贡献；confidence训练/替换保留。base忽略Return，而三组buffered都纳入Return。不作为标准PTW32归一化baseline注册，不推断所有workload都该永久全发出。


### 为什么issue-all相对raw buffered收益小：容量利用、共同覆盖和逐点抵消

只读重查已验收11点，未启动新实验或更改源码。命令：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_issueall_vs_raw.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429`，同时生成[逐点诊断CSV](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-vs-raw-diagnostics.csv)、[原始stats SHA与闭合校验](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-vs-raw-validation.json)、[逐点IPC/覆盖/实际多目标行PNG](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-vs-raw-diagnostics.png)/[PDF](03_diagnostics/pdip-buffered-encode-issueall-11point-1m10m-20261016-192429/analysis/issueall-vs-raw-diagnostics.pdf)。对照双方均buffer+Return，issue-all无confidence发出筛选；逐点IPC GeoMean+0.035518%，每点单次，不能据此判定稳定优于raw。

1. **未将压缩空间换成更多trigger行/更短latency。** 两臂512sets×8ways、相同模拟latency。编码只让部分行允许更多destination，不自动扩大trigger表。raw每target已有4bit邻接mask，一个基target最多覆盖自身+4条后继line，因此raw两个target也非仅能覆盖2条line。相关源码pdip.cc:118–148、2158–2174、2543–2558；编码容量公式pdip_target_encoding.hh:8。硬件存储压缩价值并不等于当前固定行数、固定延迟模型中的IPC收益，本次非等bit预算下最大容量设计比较。

2. **可容纳3/4目标不等于实际存到3/4目标。** 11点最终非空行快照求和13,717，capacity3/4行7,016（51.15%），实际只存1/2/3/4目标的行为8,859/4,272/549/37；仅586行（4.27%）存到第3/4目标，平均1.400个target/非空行。第3/4槽共623个引用，但行集合/目标替换也变，不能把623当成与raw的严格集合增量。最终target引用18,859→19,198（+1.80%），唯一target15,490→15,666（+1.14%），远低于理想2→4翻倍。ROI训练mutation采样中仅2,865/31,901（8.98%）处于3/4目标状态；此为训练时刻采样，非lookup或cycle权重。数字表明当前实际多target需求/积累未充分吃到额外槽位；无法仅由这些直方图分离关联本身稀疏、训练抽样、row替换和编码范围拒绝各自贡献。

3. **PDIP增加不等于前端新增同样多及时供应。** timelyUseful raw1,772,411→issue-all1,840,269（+3.83%）。共享episode归属闭合更准确：PDIP timelyEpisodes+67,860，FDIP timelyEpisodes−41,864，合计仅+25,996（+0.483%）。这与部分供应归属从FDIP转向PDIP相容，但不同运行没有逐需求事件对齐，不能断言−41,864全部是同一批FDIP收益被替代。combined denominator也改变，及时覆盖76.0627%→76.2283%（仅+0.1657pp），demandMissEpisodes−0.429%，L1I demand miss−0.441%，I-cache等待−0.294%。真正新增的共同及时覆盖远小于PDIP自身计数涨幅。

4. **新增流量和仍存在的行为差异限制收益。** accepted+4.64%、unused+5.59%、target翻译请求+8.68%、ITLB walks+8.09%，ITLB等待仅+0.542%；这些是已测到的代价，尚不能定量归因于性能损失。candidates净增5,302,779，cache-snoop丢弃净增4,851,120；两差值比91.48%，只说明额外候选流量很大部分体现在cache已存在过滤，不能当作逐请求新增样本的精确过滤率。MSHR丢弃464,445→454,991反而下降，不支持把整体损失直接说成MSHR拥塞。仍有12,140次pre-sampling编码范围拒绝，训练抽样和按confidence替换仍不同于raw（pdip.cc:1932、1949、2239），所以encoded保存集合并不保证包含raw。没有测到新增XOR解码模拟周期。

5. **正负点抵消。** 5点比raw上升、6点下降。Noop+1.428%、Smallbank+0.458%、TATP+0.329%，被Kafka−0.486%、TPCC2−0.586%、Twitter−0.587%等抵消。TPCC2共同及时覆盖提高0.449pp但IPC仍回退，不能仅靠coverage或miss计数解释每点周期；Twitter覆盖与I-cache/ITLB等待方向更吻合。小GeoMean不是每点都只有微小变化。

| Workload/SP | issue-all/raw IPC | 共同及时覆盖变化pp | PDIP timelyEpisodes变化 | FDIP timelyEpisodes变化 | 实际3/4目标行占比 | 最终target引用raw→issue-all |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | +0.151% | -0.0118 | +2,957 | -3,305 | 4.60% | 1,017→1,125 |
| kafka.final/2 | -0.486% | -0.0930 | +2,882 | +3,174 | 1.92% | 1,272→1,232 |
| tpcc2/2 | -0.586% | +0.4494 | +1,322 | -159 | 2.81% | 4,029→4,144 |
| tomcat.dacapo-new/1 | -0.158% | +0.2192 | +487 | -74 | 1.65% | 1,333→1,394 |
| ycsb/3 | -0.036% | -0.0137 | -372 | +1,172 | 1.51% | 410→424 |
| twitter/3 | -0.587% | -0.6701 | -1,552 | -271 | 1.63% | 428→405 |
| voter/3 | -0.183% | +0.2940 | +3,222 | -970 | 3.06% | 412→427 |
| smallbank/1 | +0.458% | +0.5394 | +19,035 | -14,129 | 6.22% | 2,848→2,826 |
| tatp/0 | +0.329% | +0.0962 | +21,129 | -16,306 | 5.23% | 2,444→2,457 |
| sibench/0 | +0.078% | +0.2533 | +9,409 | -2,168 | 6.18% | 1,277→1,289 |
| noop/0 | +1.428% | +0.3398 | +9,341 | -8,828 | 6.62% | 3,389→3,475 |
| GeoMean（仅IPC比值） | +0.035518% | — | — | — | — | — |

当前最有证据支持的解释是：额外槽位大多未实际填满，新增PDIP供应中一部分对应FDIP归属减少，共同及时覆盖只小幅改善，且逐点收益与损失抵消。编码后的存储节省仍可能有硬件价值；本次模型没有将其转换为更多行/更短延迟，不能由IPC接近就判定编码无价值。若进一步拆原因，优先统计lookup加权的实际target数与每个第3/4目标的及时收益，并单独控制range拒绝、训练概率和target替换；本轮未启动这些新消融。

## 2026-10-16: 可配置PDIP/FDIP最近发出trigger-line过滤，三组1M+10M

实验`pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914`，类别03_diagnostics，**完成33/33，失败0、超时0、重试0、残留进程0**；正式运行2026-10-16 21:20:41–21:35:28 +08:00。用户明确授权agent直接运行、并发33。固定11点×buf/encode/buf-encode，1M warmup+10M ROI；三组纳入Return、PDIP/FDIP过滤均开启，编码issue-all。仅encode组为event-trigger训练，两组buf为committed buffer6/margin10。通用配置PDIP512×8/tag10/train25%、BTB8192、L2TLB1536/8、PTW cache off，无SQL/FEC/ideal/victim BTB；不是标准PTW32 baseline。

实现已提交`c3d3757200d2ec6fdba7135e5804fb365a26c227`。新增`--pdip-repeat-trigger-filter`和`--fdip-repeat-trigger-filter`，默认均关闭。每路、每线程分别记录最近真正getPacket发出的虚拟line；后续相同line跳过候选生成，其他line发出替换，FetchSquash清空。PDIP比较FTQ实际查询line，训练buf不充当查询line；一次允许查询的全部target仍可发出。FDIP按每条候选line判断，跨line FTQ分别处理。squash epoch阻止旧队列请求发出时重新恢复记录。空闲周期及stats reset不清除记录；getPacket发出不保证cache接受，未增加硬件模拟延迟。

构建通过，3/3单测、Twitter/SP3四组1M短测4/4通过。33正式运行均完成唯一`end of SimPoint interval`标记，实际config、两段stats及最终10M ROI正确，所有filter/epoch/FTQ/FEC/metricsV2闭合通过。disabled smoke两路新增六项计数全零；enabled suppress/update/flush非零。新统计来源core1 L1I prefetchers0=FDIP、prefetchers1=PDIP；IPC来自`board.processor.cores1.core`。二进制SHA256=`a0d2402e5a6f02550652d56f3f77d22b13430459c4ed4263916f5874f4711c7f`，配置、命令、输入指纹及脏源码快照已冻结。归档后完整离线验收再次通过。

证据：[实验与命令](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/EXPERIMENT.md)、[wrapper完成状态](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/formal/run-status.json)、[正式验收及原始证据SHA](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/validation.json)、[进程验收](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/completion-process-validation.json)、[smoke验收](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/smoke-validation.json)、[逐臂33行CSV](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/per-arm.csv)、[逐点11行CSV](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/per-point.csv)、[求和计数与比例](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pooled.json)、[PNG](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/comparison.png)/[PDF](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/comparison.pdf)。

以下IPC相对**本轮开启过滤的buf**。准确率=(timelyUseful+lateUseful)/accepted；共同及时覆盖=FDIP+PDIP timelyEpisodes/shared demandEpisodes。比例分别从原始分子分母计算，不平均逐点百分数。

| Workload/SP | buf IPC | encode IPC变化 | buf+encode IPC变化 | PDIP准确率 buf/encode/组合 % | 共同及时覆盖 buf/encode/组合 % |
| --- | ---: | ---: | ---: | ---: | ---: |
| verilator/0 | 1.001457 | -0.598% | -0.025% | 86.983 / 81.330 / 86.331 | 92.093 / 91.744 / 92.020 |
| kafka.final/2 | 0.548664 | -11.740% | -0.419% | 57.838 / 70.084 / 57.702 | 75.306 / 74.196 / 75.011 |
| tpcc2/2 | 0.594766 | +0.949% | -0.136% | 33.513 / 43.444 / 32.239 | 64.141 / 64.204 / 64.229 |
| tomcat.dacapo-new/1 | 0.618034 | +0.028% | +0.228% | 56.533 / 71.984 / 53.957 | 73.290 / 73.214 / 72.999 |
| ycsb/3 | 0.862239 | -0.597% | -0.223% | 85.283 / 88.086 / 86.409 | 78.484 / 76.629 / 77.906 |
| twitter/3 | 0.855930 | -0.437% | +0.213% | 85.984 / 90.503 / 85.172 | 78.582 / 77.764 / 79.279 |
| voter/3 | 0.852476 | +0.285% | -0.086% | 87.624 / 89.424 / 86.803 | 80.152 / 79.703 / 80.954 |
| smallbank/1 | 0.516740 | -3.477% | +0.403% | 64.820 / 70.729 / 63.669 | 71.942 / 67.639 / 72.402 |
| tatp/0 | 0.561093 | -0.729% | +0.396% | 67.463 / 76.063 / 68.011 | 73.843 / 70.735 / 74.326 |
| sibench/0 | 0.582356 | -1.170% | -0.144% | 71.396 / 77.612 / 71.289 | 74.783 / 72.459 / 74.589 |
| noop/0 | 0.557257 | -5.697% | +0.748% | 59.247 / 65.633 / 58.626 | 65.579 / 62.574 / 66.208 |
| GeoMean（仅IPC比值） | 1.000000x参照 | -2.174299% | +0.086308% | — | — |

| Workload/SP | PDIP过滤率 buf/encode/组合 % | FDIP过滤率 buf/encode/组合 % |
| --- | ---: | ---: |
| verilator/0 | 0.042 / 0.098 / 0.049 | 1.208 / 1.199 / 1.211 |
| kafka.final/2 | 0.315 / 0.202 / 0.707 | 0.467 / 0.778 / 0.969 |
| tpcc2/2 | 0.253 / 0.179 / 0.269 | 0.434 / 0.432 / 0.429 |
| tomcat.dacapo-new/1 | 0.397 / 0.299 / 0.459 | 0.563 / 0.632 / 0.875 |
| ycsb/3 | 0.501 / 0.281 / 0.498 | 1.105 / 1.060 / 1.094 |
| twitter/3 | 0.607 / 0.298 / 0.647 | 1.020 / 1.090 / 0.987 |
| voter/3 | 0.406 / 0.290 / 0.443 | 1.017 / 1.079 / 1.007 |
| smallbank/1 | 0.659 / 0.586 / 0.728 | 0.797 / 0.857 / 0.811 |
| tatp/0 | 0.632 / 0.584 / 0.654 | 0.855 / 0.898 / 0.822 |
| sibench/0 | 0.694 / 0.534 / 0.675 | 0.946 / 0.970 / 0.888 |
| noop/0 | 0.496 / 0.370 / 0.462 | 0.592 / 0.617 / 0.558 |
| 原始计数求和后的过滤率 | 0.479 / 0.370 / 0.524 | 0.831 / 0.879 / 0.865 |

**三组共同开启过滤时，buf+encode与buf整体接近，encode(event)明显落后。** IPC GeoMean分别0%、−2.174299%、+0.086308%；buf+encode为5点上升、6点下降，每点单次不能宣称0.086%是稳定收益。encode为3点上升、8点下降，Kafka−11.740%、Noop−5.697%、Smallbank−3.477%较明显；该比较同时包含训练trigger与encoding的变化，不能将其全归因于encoding或新过滤。

原始分子分母求和后，PDIP准确率buf/encode/组合=68.165945/74.681325/67.580690%，共同及时覆盖=75.888243/73.767971/76.095170%。encode准确率较高但及时供应减少：PDIP timelyUseful1,774,556→1,598,248，合计timelyEpisodes5,371,297→5,233,991；共同覆盖降低2.120272pp，与性能下降相容，不能将准确率提高等同于性能提高。buf+encode的PDIP timelyUseful为1,848,186，较buf增加4.149%，但共同timelyEpisodes仅到5,384,495（+0.246%）、覆盖增加0.206927pp；新增PDIP计数没有等比例变成共同及时覆盖。逐点全部指标及原始分母见CSV；这些计数不构成逐事件因果匹配。

新增过滤本身已生效：三组PDIP suppressed/checks分别651,372/135,946,298、504,412/136,171,812、710,140/135,540,205；FDIP为1,687,210/203,076,760、1,789,942/203,615,987、1,754,526/202,875,822。所观察的过滤比例均不足1%，其中FDIP按candidate line而PDIP按FTQ查询计数，不能直接比较为相同机会。**本轮没有11点filter-off对照，不能据此给出过滤器独立speedup**，也不与历史不同SHA的base/buf拼接归一化。单次短ROI诊断，未做显著性、完整SimPoint权重或硬件PPA评估。

从`/data1/GB/gem5`执行（完成目录禁止覆盖；新的测量须新ID）：

```sh
# 原始可复制launch argv，包含wrapper、33并发、11点三臂、3600秒/job与7200秒总上限
cat results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/formal/launch-command.sh
# 归档后的完整完成检查（wrapper status仅支持06_running）
python3 results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py analyze --root results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914
# 全部验收、CSV和PNG/PDF重生成
python3 results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py analyze --root results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914
# 汇总原始计数、比例及逐点表
python3 util/prefetch_reproduction/plots/03_diagnostics/summarize_repeat_trigger_matrix.py --root results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914
```

拒绝的前置尝试`pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-210917`：四个短测均在配置启动阶段失败，新CLI位于parse_args之后；无测量数据。已修复顺序，由本实验替代；确认进程退出后删除旧拒绝目录。C++统计与binary未变。

## 2026-10-16: 三组repeat过滤直接对比已有PDIP base逐点分析

状态：**离线分析完成，已有11个PDIP base+33个候选全部重新验收44/44**。按用户明确要求直接复用已有PDIP数据，不新增测量；base为FDIP+PDIP event-trigger/raw VA、忽略Return，buf/encoding/重复过滤关闭；三候选纳入Return并开启PDIP/FDIP重复过滤，encode为issue-all。11固定点、1M+10M、输入fingerprints完全一致。base来自[03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642](03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642/EXPERIMENT.md)，binary SHA01cfefce35b8c1bdd36129c12bc1a90d1430c10cadf1ac2bb54980eed2900574；候选SHAa0d2402e5a6f02550652d56f3f77d22b13430459c4ed4263916f5874f4711c7f。**用户指定的跨版本现有数据对比，不用于隔离过滤器/Return/编码的独立因果收益，也不注册为新的同二进制baseline。**

刚补跑的同二进制baseline已按用户纠正停止：7/11完成，4/11取消，全部相关进程退出；整批补充数据排除于本次对比。取消记录保留于[EXPERIMENT.md](06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/EXPERIMENT.md)与[进程验收](06_running/pdip-repeat-trigger-vs-pdip-base-1m10m-20261016-214920/cancellation-validation.json)，不删除已有有效数据。

证据：[44行逐臂诊断CSV](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference/workload-diagnostics.csv)、[原始stats/config/argv/退出文件SHA及输入一致性](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference/workload-diagnostics-validation.json)、[原始计数求和与比例](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference/pooled-pdip.json)、[PNG](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference/comparison-pdip.png)/[PDF](03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference/comparison-pdip.pdf)。全用core1最终完整reset ROI；两段stats、exit0、唯一结束标记、actual config、FEC/metricsV2/共享episode闭合逐个重查，未使用被取消补跑任务。

| Workload/SP | PDIP IPC | buf/PDIP | encode/PDIP | buf+encode/PDIP |
| --- | ---: | ---: | ---: | ---: |
| verilator/0 | 0.996038 | +0.544% | -0.057% | +0.519% |
| kafka.final/2 | 0.548339 | +0.059% | -11.688% | -0.360% |
| tpcc2/2 | 0.592076 | +0.454% | +1.407% | +0.317% |
| tomcat.dacapo-new/1 | 0.619278 | -0.201% | -0.173% | +0.026% |
| ycsb/3 | 0.854132 | +0.949% | +0.346% | +0.724% |
| twitter/3 | 0.852541 | +0.397% | -0.041% | +0.611% |
| voter/3 | 0.850846 | +0.192% | +0.477% | +0.105% |
| smallbank/1 | 0.496823 | +4.009% | +0.392% | +4.428% |
| tatp/0 | 0.553888 | +1.301% | +0.562% | +1.702% |
| sibench/0 | 0.573208 | +1.596% | +0.407% | +1.450% |
| noop/0 | 0.521759 | +6.803% | +0.719% | +7.602% |
| GeoMean | 1x参照 | +1.444421% | -0.761284% | +1.531976% |

| Workload/SP | 准确率 PDIP/buf/encode/组合 % | 共同及时覆盖 PDIP/buf/encode/组合 % |
| --- | ---: | ---: |
| verilator/0 | 83.668 / 86.983 / 81.330 / 86.331 | 91.799 / 92.093 / 91.744 / 92.020 |
| kafka.final/2 | 69.405 / 57.838 / 70.084 / 57.702 | 74.082 / 75.306 / 74.196 / 75.011 |
| tpcc2/2 | 43.813 / 33.513 / 43.444 / 32.239 | 64.443 / 64.141 / 64.204 / 64.229 |
| tomcat.dacapo-new/1 | 70.962 / 56.533 / 71.984 / 53.957 | 72.240 / 73.290 / 73.214 / 72.999 |
| ycsb/3 | 89.575 / 85.283 / 88.086 / 86.409 | 77.307 / 78.484 / 76.629 / 77.906 |
| twitter/3 | 92.680 / 85.984 / 90.503 / 85.172 | 78.529 / 78.582 / 77.764 / 79.279 |
| voter/3 | 89.495 / 87.624 / 89.424 / 86.803 | 78.763 / 80.152 / 79.703 / 80.954 |
| smallbank/1 | 72.098 / 64.820 / 70.729 / 63.669 | 68.252 / 71.942 / 67.639 / 72.402 |
| tatp/0 | 77.374 / 67.463 / 76.063 / 68.011 | 71.053 / 73.843 / 70.735 / 74.326 |
| sibench/0 | 80.023 / 71.396 / 77.612 / 71.289 | 71.826 / 74.783 / 72.459 / 74.589 |
| noop/0 | 67.020 / 59.247 / 65.633 / 58.626 | 62.379 / 65.579 / 62.574 / 66.208 |

| Workload/SP/arm | 覆盖变化pp | PDIP及时预取变化 | 无用预取变化 | L1I miss变化 | I-cache等待变化 | ITLB等待变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator/0/buf | +0.294 | +10.91% | -16.84% | -4.78% | -0.95% | -7.06% |
| verilator/0/encode | -0.054 | +8.18% | +27.50% | +0.37% | +0.04% | -9.75% |
| verilator/0/buf-encode | +0.221 | +20.99% | -4.34% | -3.71% | -0.95% | -12.35% |
| kafka.final/2/buf | +1.224 | +17.65% | +87.55% | -4.20% | +0.62% | -2.40% |
| kafka.final/2/encode | +0.114 | +16.62% | +13.49% | +1.90% | +1.44% | -5.87% |
| kafka.final/2/buf-encode | +0.929 | +18.48% | +90.77% | -1.79% | +0.95% | -7.88% |
| tpcc2/2/buf | -0.302 | -6.75% | +34.74% | -0.14% | -0.38% | -12.86% |
| tpcc2/2/encode | -0.239 | +0.55% | +2.25% | -0.81% | -1.55% | -1.12% |
| tpcc2/2/buf-encode | -0.214 | +2.44% | +57.52% | +2.30% | +0.40% | -11.96% |
| tomcat.dacapo-new/1/buf | +1.050 | +12.86% | +101.63% | -1.52% | +0.59% | +1.54% |
| tomcat.dacapo-new/1/encode | +0.974 | -0.00% | -4.96% | -3.81% | +0.69% | -2.61% |
| tomcat.dacapo-new/1/buf-encode | +0.759 | +8.25% | +116.03% | -1.40% | +0.37% | +6.02% |
| ycsb/3/buf | +1.177 | +19.81% | +68.83% | -5.94% | -1.85% | -1.93% |
| ycsb/3/encode | -0.678 | +0.58% | +20.87% | +4.00% | -0.87% | +1.52% |
| ycsb/3/buf-encode | +0.599 | +23.82% | +59.37% | -2.23% | -1.72% | +1.13% |
| twitter/3/buf | +0.053 | +19.18% | +140.09% | +2.00% | -1.09% | -3.25% |
| twitter/3/encode | -0.766 | +5.57% | +44.01% | +5.91% | +0.15% | -6.06% |
| twitter/3/buf-encode | +0.750 | +19.71% | +154.96% | -0.87% | -1.06% | -0.34% |
| voter/3/buf | +1.389 | +22.36% | +41.03% | -8.04% | -1.16% | -2.70% |
| voter/3/encode | +0.940 | +12.98% | +12.19% | -6.59% | -0.97% | +1.26% |
| voter/3/buf-encode | +2.191 | +28.26% | +59.48% | -10.03% | -1.57% | +3.00% |
| smallbank/1/buf | +3.690 | +18.51% | +52.15% | -8.52% | -5.69% | +10.59% |
| smallbank/1/encode | -0.613 | +3.76% | +13.89% | +2.73% | -0.58% | +10.68% |
| smallbank/1/buf-encode | +4.150 | +22.02% | +64.91% | -11.24% | -6.24% | +22.38% |
| tatp/0/buf | +2.790 | +11.17% | +68.54% | -7.05% | -2.36% | +3.38% |
| tatp/0/encode | -0.318 | +1.16% | +10.59% | +0.42% | -0.96% | +3.84% |
| tatp/0/buf-encode | +3.273 | +17.28% | +73.79% | -9.17% | -3.23% | +12.85% |
| sibench/0/buf | +2.957 | +10.03% | +63.46% | -10.05% | -2.50% | -10.01% |
| sibench/0/encode | +0.633 | +2.13% | +19.56% | -2.71% | -0.40% | -4.15% |
| sibench/0/buf-encode | +2.763 | +14.88% | +71.76% | -9.13% | -2.93% | -12.12% |
| noop/0/buf | +3.200 | +21.29% | +49.82% | -7.83% | -7.16% | -2.97% |
| noop/0/encode | +0.195 | +4.40% | +12.49% | -1.54% | -1.35% | +6.46% |
| noop/0/buf-encode | +3.829 | +29.02% | +64.08% | -8.91% | -8.10% | -3.09% |

准确率=(PDIP及时+迟到useful)/accepted；共同及时覆盖=(FDIP+PDIP timelyEpisodes)/shared demandEpisodes。11点分子分母求和后，PDIP/base、buf、encode、组合准确率76.031037/68.165945/74.681325/67.580690%，共同及时覆盖73.809158/75.888243/73.767971/76.095170%。GeoMean仅用于IPC比值，未对准确率或覆盖率取几何平均。

逐点解读（均相对已有PDIP；以下是计数支持的方向，不是独立消融因果证明）：

1. **Verilator**：buf+0.544%、组合+0.519%；原共同覆盖已91.799%，新增空间较小。buf覆盖+0.294pp、I-cache等待−0.95%；组合PDIP timelyUseful增加20.99%，但共同覆盖仅+0.221pp，未比buf再增加整体收益。encode覆盖−0.054pp、IPC−0.057%，近似持平。
2. **Kafka**：encode−11.688%是主要异常；共同覆盖反而+0.114pp，不能用覆盖下降解释。总cycles增加2,413,635，I-cache等待只增加59,262、ITLB等待减少17,666；rename Blocked增加2,518,486、decode Blocked增加2,361,286，冲突load计数+53.79%、ROBFullEvents+285.50%。主要增量体现在后端阻塞，尚无事件轨迹证明预取如何触发，且这些计数互相重叠不可相加。buf接近持平；组合−0.360%伴随I-cache等待+0.95%、unused+90.77%，并非覆盖增加就必然加速。
3. **TPCC2**：encode+1.407%最佳，I-cache等待−1.55%、commit分支误预测−1.09%；即使共同覆盖−0.239pp仍加速，表明覆盖比例不能表达关键miss时序。buf/组合仅+0.454/+0.317%；组合unused+57.52%，I-cache等待反而+0.40%，部分同时伴随ITLB等待−11.96%。不能用单一计数解释净周期。
4. **Tomcat**：buf−0.201%、encode−0.173%、组合+0.026%，幅度很小。共同覆盖均增加0.759–1.050pp，但I-cache等待均上升0.37–0.69%。两组buf unused超过翻倍；覆盖提升没有直接改善关键等待，单次结果不宜判定稳定胜负。
5. **YCSB**：buf+0.949%最佳，覆盖+1.177pp、L1I miss−5.94%、I-cache等待−1.85%；组合+0.724%，覆盖改善较buf少，且ITLB等待相对PDIP从buf的−1.93%变为+1.13%。encode仅+0.346%，共同覆盖反而−0.678pp，I-cache等待仍减少0.87%，说明时序/需求构成也有影响。
6. **Twitter**：组合+0.611%最佳，覆盖+0.750pp、I-cache等待−1.06%；buf+0.397%，覆盖仅+0.053pp。encode−0.041%接近持平，覆盖−0.766pp、I-cache等待+0.15%，方向相容。PDIP own timely计数不能替代两路共同覆盖。
7. **Voter**：encode+0.477%最佳；组合共同覆盖增加最多（+2.191pp）、L1I miss−10.03%，IPC却仅+0.105%。组合decode Blocked增加50,538cycles、ITLB等待增加1,995cycles，是收益受限的上下文，不能把两者加成性能损失或认定仅由encoding引起。
8. **Smallbank**：buf+4.009%、组合+4.428%，收益明显。组合覆盖68.252%→72.402%，L1I miss−11.24%、I-cache等待减少507,917cycles；ITLB等待增加42,835cycles（+22.38%）。前端供应改善方向清楚，但准确率降至63.669%，体现更多流量换取及时覆盖，而非靠准确率提高。
9. **TATP**：buf+1.301%、组合+1.702%；组合覆盖+3.273pp，L1I miss−9.17%、I-cache等待减少226,626cycles，同时ITLB等待增加39,309cycles。encode仅+0.562%，未取得两组buf的共同覆盖增量。
10. **Sibench**：buf+1.596%、组合+1.450%，buf略好。组合相对PDIP仍有覆盖+2.763pp、I-cache等待−2.93%、ITLB等待−12.12%的改善；但覆盖比buf低0.194pp，decode Blocked比buf多25,550cycles。该轻微回退不能仅由L1I miss或等待总数完整分解。
11. **Noop**：buf+6.803%、组合+7.602%，是最大收益点。组合覆盖62.379%→66.208%，PDIP timelyUseful+29.02%、I-cache等待−8.10%，总cycles减少1,354,136。准确率却67.020%→58.626%、unused+64.08%；本点更充分及时供应比单独降低无用率更有利。encode只有+0.719%，共同覆盖仅+0.195pp。

本轮数值上组合GeoMean最高，但与buf仅差0.086%（组间比较），不据单次运行宣称稳定优势。Noop/Smallbank贡献主要收益，Kafka的event+encode是主要回退点。当前仍不能区分filter、Return纳入、trigger策略与编码训练/替换变化的独立贡献；硬件PPA与重复显著性未测。

从`/data1/GB/gem5`重放全部44验收、CSV、PNG/PDF：

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_repeat_trigger_workloads.py --candidate-root results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914 --baseline-root results/prefetch_reproduction/03_diagnostics/pdip-buffered-return-11point-1m10m-20261016-164642 --out results/prefetch_reproduction/03_diagnostics/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/analysis/pdip-reference
```

此步骤仅离线分析完整数据，启动命令不适用；现有结果及冻结命令不改写。

<!-- five-arm-unused-20261021-1311:begin -->

## 2026-10-21：五配置 unused 率与归属分解

状态：离线分析完成，55/55 原始 run 复核；无新模拟、无统计代码或配置修改。分析于 2026-10-21 13:11 +08:00 开始，完成时间保留在产物 validation.json 的 checked_at。沿用用户指定的 `01_baseline/latest-fdip-pdip/` FDIP/PDIP 归档与三 feature 组，固定 11 点，10M warmup + 100M ROI；源归档哈希、feature 验收、完成标记及最终 ROI 块均通过。

口径：`unused_rate = unused / accepted`。配置合计取 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchMetricsV2`，owner 分解按实际 config.json 的 FDIP/PDIP 子对象读取。`metrics_v2.hh:211-225` 在 line eviction 时将尚未结算的预取记为 unused；已及时/迟到有用的记录不会再次计入（finish 的 finished guard）。因此 unused 是未使用即被替换的 accepted 预取，不包含队列取消、cache/MSHR 重复拒绝；invalidated/noFill/error、unknown、ROI 末尾 pending 另列。不是 `unused/candidates`，也不等于严格的 `100%-accuracy`。

逐 workload 配置合计 unused 率（%）；Pooled 先加原始计数再相除，不是各点比例的平均或 GeoMean：

| workload | FDIP | PDIP | PDIP+BUF | PDIP+ENCODE | PDIP+BUF+ENCODE |
|---|---:|---:|---:|---:|---:|
| verilator | 6.092 | 6.389 | 6.228 | 6.819 | 6.657 |
| kafka | 33.425 | 34.902 | 38.912 | 38.920 | 40.315 |
| tpcc2 | 45.973 | 49.940 | 52.890 | 52.993 | 54.748 |
| tomcat | 34.665 | 37.933 | 41.126 | 38.708 | 41.771 |
| ycsb | 31.611 | 30.897 | 31.400 | 31.736 | 31.481 |
| twitter | 27.665 | 26.484 | 28.130 | 27.413 | 27.618 |
| voter | 31.963 | 31.613 | 31.849 | 31.761 | 32.598 |
| smallbank | 47.811 | 46.608 | 48.373 | 47.411 | 48.912 |
| tatp | 45.145 | 44.839 | 45.989 | 44.319 | 46.759 |
| sibench | 38.667 | 38.264 | 38.540 | 38.766 | 39.108 |
| noop | 58.893 | 56.232 | 55.892 | 56.670 | 56.414 |
| Pooled | 39.324 | 38.854 | 39.862 | 39.503 | 40.526 |

各 owner Pooled（分母分别为本 owner 的 accepted，不能相加）：

| 配置 | FDIP owner unused率 | PDIP owner unused率 |
|---|---:|---:|
| FDIP | 39.324% | 不适用 |
| PDIP | 44.552% | 24.727% |
| PDIP+BUF | 43.771% | 31.964% |
| PDIP+ENCODE | 44.999% | 27.140% |
| PDIP+BUF+ENCODE | 44.037% | 34.168% |

PDIP->组合合计 unused 率 +1.671pp、unused 数量 +3,211,668，其中 PDIP owner +5,861,146、FDIP owner -2,649,478。PDIP owner accepted 从 30,934,817 到 39,541,166（+27.821%），useful 从 23,285,147 到 26,030,108（+11.788%），unused 从 7,649,275 到 13,510,421（+76.624%）。所以不能用合计仅 +1.671pp 掩盖 PDIP 自身 +9.441pp；owner 份额变化会稀释合计变化。每个 workload 的 PDIP owner unused 率在三 feature 组均高于 PDIP base，详见 per-owner.csv 和图下半部。

机制解释与界限：

- BUF 选择 committed resteer 的训练 key，按历史 miss-to-refill+margin 筛选足够早的事件（冻结 pdip.cc:2871-2904），不验证未来每次命中该 trigger 都会到达历史 target。更早的 trigger 与 target 之间可能存在更多控制流分歧；这是可能降低路径选择性的机制，并非已有逐请求因果证据。训练合并 target/mask（2155 起）、查询逐 target/mask 发出（2523-2569），历史 target 的集合不保证本次路径都执行。
- 仅 BUF 的 PDIP owner accepted +17.670%，useful +6.357%，unused +3,985,765；这与“更多提前覆盖，同时增加低收益供给”相符。PDIP owner 及时率从 90.294% 到 97.484% 只考察已 useful 的请求，不能拿它证明 unused 请求没有过早。
- ENCODE 还改变可存 target 数及容量不足时的替换（冻结 pdip.cc:2240-2257），本轮 issue-all 跳过 confidence 发出门槛（2527），usefulness feedback 关闭（1819）。BUF->组合 PDIP accepted 36,401,001->39,541,166，unused 11,635,040->13,510,421；说明实际供给扩大，并非仅地址表示变化。没有 confidence-gated 同配置对照，不能单独量化 issue-all 的贡献。
- unused 只证明 tracked demand 使用前发生 eviction，不能区分从未走到 target、太早填入后被踢、替换压力。缺少 unused 请求的 issue/fill/eviction/下一次 demand 配对，不能据此断言主要由 cache 污染或提前量过大造成。已有 useful 请求的提前量不能代表 unused 样本。
- 全部 unknown=0，合计 otherClosed+pending 仅占 accepted 的 0.014%-0.021%；不是 ROI 末尾 pending 堆积解释。baseline 与 feature binary、Return 和重复过滤策略不同，本次是指定历史数据的描述性比较，不隔离 buf/encode 的单一因果效应。

验证：55 行配置合计、154 行 owner 数据，逐行 `accepted=T+L+unused+otherClosed+unknown+pending`，Multi-child 原始计数闭合，`accuracy+unused_rate+other_unresolved_rate=100%`；已独立重算每项 unused/accepted、owner Pooled 求和与输出 SHA256。PNG 已目视检查。

产物：[PNG](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/unused-rate.png)、[PDF](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/unused-rate.pdf)、[逐点宽表 CSV](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/unused-wide.csv)、[逐点原始计数 CSV](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/unused-rate.csv)、[所有 owner CSV](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/per-owner.csv)、[Pooled CSV](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/pooled.csv)、[验收及哈希](06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311/validation.json)。

启动不适用：仅复核已完成数据。完成核查、CSV 和 PNG/PDF 生成命令（从 /data1/GB/gem5）：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_five_arm_accuracy.py --baseline-root results/prefetch_reproduction/01_baseline/latest-fdip-pdip --feature-root results/prefetch_reproduction/06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533 --out results/prefetch_reproduction/06_running/pdip-buf-encode-three-arm-10m100m-20261016-224533/analysis/five-arm-unused-20261021-1311
```

<!-- five-arm-unused-20261021-1311:end -->

## 2026-10-21：三种 PHR trigger 稳定性采集（1M+10M，固定11点）

<!-- pdip-phr-stability-11point-1m10m-20261021-150400:start -->
状态 `2026-10-21T07:06:47.834881+00:00`：**已准备，正式采集0/11，尚未启动**。按用户选择，同一次执行同时观察 DJOLT global、global+cond path、call-frozen 三种23-bit历史；固定11点、1M warmup/10M ROI；并行上限16，实际最多11任务。基础预取策略为PDIP event/rawVA（ignore Return，BUF/ENCODE/repeat关闭），观察器独立记录已提交的Return。
<!-- pdip-phr-stability-11point-1m10m-20261021-150400:end -->

类别：诊断 `03_diagnostics`；未完成目录 [`pdip-phr-stability-11point-1m10m-20261021-150400`](06_running/pdip-phr-stability-11point-1m10m-20261021-150400/)。功能PDIP trigger尚未替换。实际更新在commit，FTQ insert冻结；不是TAGE内部PHR，也不声称完整复现D-JOLT的fetch更新阶段/延迟队列。global的FIFO_RETCNT折叠方式与现有D-JOLT一致（call FIFO7）；local为最近call/return以来最多16条conditional PC+direction；call-frozen在call时冻结global更新后的值与滚动cond path快照，到下次call前不被return更新。

验证独立完成：构建PASS，C++历史2/2、分析重放2/2；[定向smoke](06_running/pdip-phr-stability-smoke-20261021-143918/EXPERIMENT.md)3/3通过，2220项off/on功能计数精确相同；[全系统smoke](06_running/pdip-phr-fs-smoke-20261021-145809/EXPERIMENT.md)1/1通过，verilator:0预热10000/ROI50002指令，core1两个epoch的FEC数及stall cycles与DB闭合，3个core DB integrity=ok，无残留gem5。正式输入预检PASS11条命令、26个冻结文件、59个外部输入身份；wrapper前置文档检查PASS。原始DB和binary保留本地，SHA256见各artifact-SHA256SUMS及formal manifest。编译包含原先dirty源代码，完整源差异已冻结，不能把历史baseline当作同binary性能对照。

每个workload输出三种历史的同行相邻重复率、查询之前已训练的(key,target)关联率、每行distinct/top1/top4/entropy、FEC-only目标集中度、查询提前量；missing/跨epoch/无有效历史分别报告。core1实例为`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`，以最终stats block对照`phr.core1.sqlite`；验证每个epoch FEC事件和周期闭合。相邻同行稳定性是观察值；无限容量且所有FEC均训练的关联重放不等于真实PDIP命中，FEC目标集中度不等于预取准确率；不报告IPC收益/GeoMean。正式11/11未完成前不发布聚合或因果结论。

产物：[冻结manifest](06_running/pdip-phr-stability-11point-1m10m-20261021-150400/manifest.json)、[正式EXPERIMENT.md](06_running/pdip-phr-stability-11point-1m10m-20261021-150400/formal/EXPERIMENT.md)、[启动脚本](06_running/pdip-phr-stability-11point-1m10m-20261021-150400/launch.sh)、[定向CSV](06_running/pdip-phr-stability-smoke-20261021-143918/analysis/on/summary.csv)、[定向PNG](06_running/pdip-phr-stability-smoke-20261021-143918/analysis/on/stability.png)、[全系统smoke CSV](06_running/pdip-phr-fs-smoke-20261021-145809/analysis/summary.csv)、[全系统smoke PNG](06_running/pdip-phr-fs-smoke-20261021-145809/analysis/stability.png)。smoke图仅用于验证采集与分析，并非正式稳定性结论。

从 `/data1/GB/gem5` 执行（正式实验依据AGENTS.md必须由用户启动；launch.sh内部以run_experiment.sh run为最外层）：

```bash
bash results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/launch.sh
bash util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/formal --follow
python3 results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/runtime/run_phr_stability.py --root results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400 --action analyze
```

最后一条先验收11/11 marker/exit0/实际config/两段指令数/DB闭合/残留进程，再生成`analysis/summary.csv`（33行）及`stability.png/pdf`；runner完成后也自动执行。每个job timeout24000秒、外层28800秒，无覆盖输出和隐式重试。

准备记录：首次prepare输出`pdip-phr-stability-11point-1m10m-20261021-150135`在输入检查阶段发现归档command.json的展示名与实际执行名不同，未启动任何gem5；已拒绝并删除该空准备目录。当前命令从归档gem5.log的真实argv恢复canonical名称，11点及SimPoint不变，保留两类源记录的SHA256。

### pdip-cleanup-commit-verification-20261024-123455

- 分类：05_smoke_setup；状态：提交验证完成。仅提交两轮 PDIP 清理及示例调用修复；独立源代码净减 1597 行，未提交虚拟化/诊断改动。
- [验证记录](05_smoke_setup/pdip-cleanup-commit-verification-20261024-123455/EXPERIMENT.md)、[源代码与验证边界](05_smoke_setup/pdip-cleanup-commit-verification-20261024-123455/verification.json)。
- 两个隔离版本均编译通过，使用相同且明确记录的既有依赖 overlay；原始 HEAD 已缺失若干头文件、MSHR/DynInst 接口，不能声称干净 checkout 可独立构建。Python 语法与 runner/example CLI 检查通过。
- 新隔离 SE 设置缺少既有 Fetch 观测接线，3 次运行训练/发射均为零，判为 rejected，原始输出已删除，不作为验收依据。
- 运行时依据为此前两轮四模式前后对照，各 8/8 完成。最新一轮的 8 个源文件快照与当前代码逐字节相同，重新通过分析和 SQLite 完整性检查，并核验 3 个 sanitizer fixture 的既有通过记录；无残留测试进程。
- 最新逐模式 retained counters：buffered 714、event 701、encoded 714、virtualized 714，前后差异均为 0；training/issued 分别 259/7944、258/7944、259/7944、259/7942。
- [逐模式CSV](05_smoke_setup/pdip-cleanup-commit-verification-20261024-123455/accepted-stage2/counters.csv)、[验证JSON](05_smoke_setup/pdip-cleanup-commit-verification-20261024-123455/accepted-stage2/validation.json)、[PNG](05_smoke_setup/pdip-cleanup-commit-verification-20261024-123455/accepted-stage2/counter-validation.png)、[PDF](05_smoke_setup/pdip-cleanup-commit-verification-20261024-123455/accepted-stage2/counter-validation.pdf)。
- 复核/CSV/作图：`python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_cleanup_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-cleanup2-smoke-20261023-231921`；原始 smoke 命令与 binary SHA256 见对应 EXPERIMENT.md。无正式实验、性能或因果结论。


## 2026-10-25 直接L2虚拟化：关闭本地表、buf-off、压缩地址（已授权正式运行）

- 分类：03_diagnostics；目录：[实验](06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/)，[EXPERIMENT.md](06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/EXPERIMENT.md)。构建、ASan/UBSan记录/lookup/35项restore回归、direct-L2与同binary512本地项两次TPCC2SP2的1M FS smoke全部通过；正式11点10M+100M由用户明确授权代理启动。
- 配置：source_virtualization=true,local_entries=0；真实table向量0sets，本地容量/驻留项0。L2数据40KiB、10B/4096项=256x16，LRU；event-trigger、XOR压缩开启，buf/feedback关闭；BTB8192、TLB1536/8、PTW32KiB、配置训练概率25%及饱和target刷新规则保持。新模式训练先读L2后抽样，实际更新读改写L2；负缓存/写回lookup旁路/source residency均关闭。同key在途合并可保留；写完成后的新lookup仍实际读L2。
- 新模式短测：三组本地容量/驻留项0，localReplacements/dirtyEvictions/negativeHits/writebackBypasses均0；core1 predictorHits=directIssued=84806,dequeued=directPackets=7789,directFills3448；reads823471=60948+762523,writes1126,bytes8245970=10*(reads+writes)，retry28=28；metadata/direct/retry/prefetch闭合。仅正确性证据，不发布短测性能结论。
- 正式范围：原11个固定workload/SimPoint、每项10M warmup+100M ROI，jobs16(11任务)、单项24000秒、wrapper28800秒。必须11/11唯一end of SimPoint interval、exit0、非空stats、真实config/hash/闭合/DB完整性及无残留进程，之后才可汇总。
- 启动：`bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/start-virtual.sh`，内部为完整标准run_experiment.sh wrapper。监测：`bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053 --follow`。分析/CSV/PNG/PDF：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/runtime/pdip_virtual_only_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053`。
- 解释边界：本次先隔离本地表移除，压缩地址遵循此前用户要求保留；旧off/off含512本地项，不能标为直接L2。内部L2 timing/port模型未改；metadata目录与在途队列另计。归档base binary/PTW/raw地址差异必须披露；不以旧版本比较声称单因素因果。
