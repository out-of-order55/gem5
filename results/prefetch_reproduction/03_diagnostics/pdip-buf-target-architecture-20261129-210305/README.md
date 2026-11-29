# Buffered trigger 与 target encode 架构图

基于当前源码绘制；PNG 用于预览，SVG/PDF 用于放大、编辑和导出，DOT 保留图源。

- Buffered trigger：redirect 先进入待提交集合，分支 Commit 后加入 6 项历史；refill 后按 commitTick 与实际 miss 服务时间选择，FEC 提交后通过训练条件更新相关表。
- Target encode：当前 H2DV shared-base HBE 主格式，signed VA cache-line delta、60-bit payload、80-bit record、mask4、最多 4 槽、无 confidence。
- 正常查询与训练是两条独立路径；不能把 commit-time 训练选择画成查询前置条件。
- 图中的 pending、时间戳和请求引用反映模拟器行为，不等价于已综合硬件面积；无新增时序建模声明。
- 不包含可选 PHR、overflow-extra、PGO、DUCB；旧 fixed delta34 与普通等宽 encode 仅作格式对照。

源码证据：`pdip.cc` 的 `selectBufferedTrigger`、`notifyAppliedRedirect`、`notifyCommit`、`train`、`issueEntryTargets`；
`pdip_buffered_trigger.hh`、`pdip_target_encoding.hh`；`pdip_virtual.cc` 的 `packMetadata/unpackMetadata`。
精确版本与哈希见 `source-provenance.json`。
