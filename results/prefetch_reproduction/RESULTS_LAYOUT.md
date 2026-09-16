# 实验结果目录分类

- `01_baseline/`：共同 baseline 与 workload/SimPoint 清单。
- `02_final_pdip_bloom/`：已完成且用于当前 PDIP 容量、tiered Bloom 单例抑制、replacement 结论的原始结果和汇总图表。
- `03_diagnostics/`：历史 PDIP/FDIP/FEC 诊断和中间版本；保留追溯价值，但不作为最终结论。
- `04_btb_fec_btb/`：BTB、victim-BTB、FEC-BTB 的独立探索，不能与 PDIP Bloom 结果合并归因。
- `05_smoke_setup/`：smoke 与 workload 配置验证，不计入性能结论。
- `06_running/`：运行中实验的归档位置。当前 `fdip-fec-line-gap-v1/` 尚在根目录，因为活跃 runner 使用该路径；完成后再移动进来。

绘图脚本按同一主题放在 `util/prefetch_reproduction/plots/02_final_pdip_bloom/`、`03_diagnostics/`、`04_btb_fec_btb/`；新增实验的分析与绘图脚本必须落入对应子目录，不能放回 `util/prefetch_reproduction/` 根目录。

根目录保留 `PDIP_BLOOM_HANDOFF.md`、`PDIP_CONTEXT.md`、`EXPERIMENT_RESULTS.md` 与本文件作为入口文档。`eval-pdip-baseline` 是指向 `01_baseline/eval-pdip-baseline` 的兼容符号链接，仅在正在运行的 FDIP runner 结束前保留；它不保存重复数据。
