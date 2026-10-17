# 默认 FDIP / PDIP baseline 归档

- 测量版本：fdip-pdip-l2tlb1536-ptwoff-10m100m-20261015-215014；用户于2026-10-17指定为后续默认比较数据。
- 状态：完成；本次仅离线归档，无新模拟。原三臂33/33验收，选取FDIP11/11和PDIP11/11；22/22原始数据哈希和IPC复核通过，无所属残留进程。
- 原测量开始/结束：2026-10-15T14:00:09+00:00 / 2026-10-15T17:00:24+00:00。归档验收：2026-10-17T06:12:53.175596+00:00。
- 配置：core1，11固定workload/SimPoint，10M warmup + 100M measurement，BTB8192，L2TLB1536/8 cycles，PTW cache off。PDIP512x8/tag10/train25%，event trigger/raw VA，忽略Return，buf/encode/feedback/repeat-filter关闭。FDIP组仅启用FDIP。
- 源分支pdip，源commit 2a3f528faf9aa4d966a4e79a5b2a514e7421c7f8及原dirty source；binary SHA256 `5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd`。冻结binary/configuration/runtime/source.patch及输入指纹保留。
- 原目录：results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014。原始结果和命令仍保留；本归档中command.json仍忠实记录原启动路径，不改写为归档路径。原EXPERIMENT.md的planned状态已滞后，source-evidence中的run-status/validation为完成依据。
- 来源三臂wrapper并发16，每任务timeout24000s，wall86400s；失败0。本次无新启动或重试。SQLite关闭。
- 入口：baseline-fdip.csv、baseline-pdip.csv；PDIP CSV与用户指定文件字节相同。formal保存22项原始统计/config/log；analysis/per-workload.csv保存计数和性能；analysis/ipc-ratios.csv及comparison.png/pdf为逐点PDIP/FDIP对比。
- 统计：未添加或修改统计；取core1最后完整stats block的commitStats0.numInsts/numCycles；原验收检查ROI、V2/PDIP/MMU/L2TLB闭合。
- 输入内容未在归档时重新哈希；原冻结指纹在source-evidence/provenance.json。本次保留原证据，不声称对新binary或新配置做了同条件重测。
- 后续默认采用此FDIP/PDIP分母；跨binary、Return/filter、输入或区间的差异必须披露，不单独归因于某feature。

验证归档完整性与CSV：

```bash
python3 util/prefetch_reproduction/plots/01_baseline/archive_fdip_pdip_reference.py --verify-only --out results/prefetch_reproduction/01_baseline/fdip-pdip-l2tlb1536-ptwoff-10m100m-20261015-215014
```

归档/CSV/图生成命令（输出必须是新目录；不覆盖本归档）：

```bash
python3 util/prefetch_reproduction/plots/01_baseline/archive_fdip_pdip_reference.py --source results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --pdip-csv results/prefetch_reproduction/06_running/pdip-single-feature-ablation-l2tlb1536-ptwoff-20261016-1016/baseline-pdip.csv --out <new-empty-archive-directory>
```

新launch不适用；原launch.sh和launch-command.sh存于source-evidence，仅作历史命令证据。统一中文结果记录见../../EXPERIMENT_RESULTS.md。
