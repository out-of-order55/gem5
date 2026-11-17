# 实验结果目录分类

- `01_baseline/`：共同 baseline 与 workload/SimPoint 清单。
- `02_final_pdip_bloom/`：已完成且用于当前 PDIP 容量、tiered Bloom 单例抑制、replacement 结论的原始结果和汇总图表。
- `03_diagnostics/`：历史 PDIP/FDIP/FEC 诊断和中间版本；保留追溯价值，但不作为最终结论。
- `04_btb_fec_btb/`：BTB、victim-BTB、FEC-BTB 的独立探索，不能与 PDIP Bloom 结果合并归因。
- `05_smoke_setup/`：smoke 与 workload 配置验证，不计入性能结论。
- `06_running/`：运行中实验的归档位置。当前 `fdip-fec-line-gap-v1/` 尚在根目录，因为活跃 runner 使用该路径；完成后再移动进来。

绘图脚本按同一主题放在 `util/prefetch_reproduction/plots/02_final_pdip_bloom/`、`03_diagnostics/`、`04_btb_fec_btb/`；新增实验的分析与绘图脚本必须落入对应子目录，不能放回 `util/prefetch_reproduction/` 根目录。

根目录保留 `PDIP_BLOOM_HANDOFF.md`、`PDIP_CONTEXT.md`、`EXPERIMENT_RESULTS.md` 与本文件作为入口文档。`eval-pdip-baseline` 是指向 `01_baseline/eval-pdip-baseline` 的兼容符号链接，仅在正在运行的 FDIP runner 结束前保留；它不保存重复数据。

当前固定配置与 PDIP 默认数据由用户于 2026-11-17 指定为 [`h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150`](01_baseline/h2dv-fixed31-pdip-core1only-ptwoff-10m100m-20261117-052150/README.md)。固定配置入口为 [`latest-h2dv-fixed`](01_baseline/latest-h2dv-fixed/)，PDIP 入口为 [`latest-pdip`](01_baseline/latest-pdip/)，分别登记于 [`latest-h2dv-fixed.json`](01_baseline/registry/latest-h2dv-fixed.json) 和 [`latest-pdip.json`](01_baseline/registry/latest-pdip.json)。本批 31 个固定配置覆盖全部 11 个 workload，固定点 341/341、同二进制 Base PDIP 11/11，合计 352/352 通过验收；仅 core1 开启 PDIP，其他核仅 FDIP，DB/PTW cache 关闭，10M warmup / 100M ROI。固定表 sets 64/128/256/512/1024、ways 4/6/8/12/16/18，加 L1-only；本地表 256 entries / 8 ways，bit-reverse、shared-tail。Sibench S256W12 异常点保留并附注，原因尚未定位。

原始结果、旧固定配置和旧 PDIP 版本保留。匹配 PTW32 比较使用 [`latest-pdip-ptw32`](01_baseline/latest-pdip-ptw32/)。历史纯 FDIP 参考仍在 [`latest-fdip-pdip`](01_baseline/latest-fdip-pdip/)，登记 [`registry/latest.json`](01_baseline/registry/latest.json) 不变；其 binary 不同，仅作描述性比较。复用新 baseline 须匹配 binary、实际配置、冻结输入、workload/SimPoint 和测量区间；归档校验工具为 `util/prefetch_reproduction/plots/01_baseline/archive_h2dv_core1_baselines.py --verify-only`。
