

## 2026-10-25 直接L2虚拟化：关闭本地表、buf-off、压缩地址（已授权正式运行）

- 分类：03_diagnostics；目录：[实验](06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/)，[EXPERIMENT.md](06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/EXPERIMENT.md)。构建、ASan/UBSan记录/lookup/35项restore回归、direct-L2与同binary512本地项两次TPCC2SP2的1M FS smoke全部通过；正式11点10M+100M由用户明确授权代理启动。
- 配置：source_virtualization=true,local_entries=0；真实table向量0sets，本地容量/驻留项0。L2数据40KiB、10B/4096项=256x16，LRU；event-trigger、XOR压缩开启，buf/feedback关闭；BTB8192、TLB1536/8、PTW32KiB、配置训练概率25%及饱和target刷新规则保持。新模式训练先读L2后抽样，实际更新读改写L2；负缓存/写回lookup旁路/source residency均关闭。同key在途合并可保留；写完成后的新lookup仍实际读L2。
- 新模式短测：三组本地容量/驻留项0，localReplacements/dirtyEvictions/negativeHits/writebackBypasses均0；core1 predictorHits=directIssued=84806,dequeued=directPackets=7789,directFills3448；reads823471=60948+762523,writes1126,bytes8245970=10*(reads+writes)，retry28=28；metadata/direct/retry/prefetch闭合。仅正确性证据，不发布短测性能结论。
- 正式范围：原11个固定workload/SimPoint、每项10M warmup+100M ROI，jobs16(11任务)、单项24000秒、wrapper28800秒。必须11/11唯一end of SimPoint interval、exit0、非空stats、真实config/hash/闭合/DB完整性及无残留进程，之后才可汇总。
- 启动：`bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/start-virtual.sh`，内部为完整标准run_experiment.sh wrapper。监测：`bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053 --follow`。分析/CSV/PNG/PDF：`python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/runtime/pdip_virtual_only_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053`。
- 解释边界：本次先隔离本地表移除，压缩地址遵循此前用户要求保留；旧off/off含512本地项，不能标为直接L2。内部L2 timing/port模型未改；metadata目录与在途队列另计。归档base binary/PTW/raw地址差异必须披露；不以旧版本比较声称单因素因果。
