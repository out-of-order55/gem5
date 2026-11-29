#!/usr/bin/env python3
"""Draw the implemented buffered-trigger and shared-base target encoding paths."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[4]

STYLE = '''
  graph [bgcolor="white", fontname="Noto Sans CJK SC", fontsize=21,
         labelloc=t, pad=.25, nodesep=.32, ranksep=.60, splines=polyline];
  node [shape=box, style="rounded,filled", fontname="Noto Sans CJK SC",
        fontsize=12, color="#8ba2b6", fillcolor="#eef5fb", margin=".18,.12"];
  edge [fontname="Noto Sans CJK SC", fontsize=10, color="#506b82", arrowsize=.75];
'''

BUFFER = r'''
digraph BufferedTrigger {
  rankdir=TB;
  label="Buffered trigger 架构｜当前 H2DV 的已提交 redirect 历史\n6 项历史 · 同线程筛选 · refill 后选择 · commit 后训练";
  subgraph cluster_lookup {
    label="正常查询路径：每次 FTQ 插入都可查询，不等待历史选择";
    color="#b6cddd"; style=rounded; fontsize=15;
    ftq [label="FTQ 插入\n有 exit branch：取结束块\n否则：取起始块 / NIP"];
    table [label="PDIP / H2DV 相关表\nkey：当前 FTQ 查询地址\n本地表，必要时访问后备表", fillcolor="#dcefe4", color="#75a18a"];
    issue [label="Target 解码与 mask 展开\nVA → TQ / ITLB → PQ\n共享预取发射路径"];
    {rank=same; ftq; table; issue;}
    ftq -> table [label="lookup"];
    table -> issue [label="hit / targets"];
  }
  subgraph cluster_history {
    label="历史捕获：先待提交，再进入有界 buffer";
    color="#b6cddd"; style=rounded; fontsize=15;
    redirect [label="实际生效的 branch redirect\n过滤非控制指令 / 已 squash\n按 ignore_returns 策略过滤 Return"];
    pending [label="待提交候选\nbranchSeq、tid、源分支 VA 行\nredirectTick、源 FTQ 查询证据"];
    commit [label="该 redirect 分支实际 Commit\n记录 commitTick\n去重后 admission", fillcolor="#fff2d6", color="#c4a05b"];
    history [label="Committed Redirect Buffer（6 项）\n保存源 key + commitTick + tid\n满时淘汰最早插入项\n查询时排除 squash / 其他线程", fillcolor="#dcefe4", color="#75a18a"];
    squash [label="Squash：失效年轻分支候选\n已被 FTQ / miss 引用的候选\n即使移出 buffer 仍受失效约束", fillcolor="#f9e7e7", color="#bc8888"];
    {rank=same; redirect; pending; commit; history;}
    redirect -> pending;
    pending -> commit [label="同一动态分支"];
    commit -> history;
    squash -> pending [style=dashed, color="#b36b6b", label="invalidate", constraint=false];
    squash -> history [style=dashed, color="#b36b6b", constraint=false];
  }
  subgraph cluster_training {
    label="训练路径：用实际 miss 服务时间选择提前出现的已提交 trigger";
    color="#b6cddd"; style=rounded; fontsize=15;
    miss [label="Demand I-cache miss\n记录 t_miss\nrefill 时记录 t_refill"];
    lead [label="所需提前量\nR = t_refill − t_miss + PQ margin\n当前 PQ margin = 10 cycles", fillcolor="#fff2d6", color="#c4a05b"];
    choose [label="Trigger selector：检查全部合格历史\n优先：t_miss − t_commit ≥ R 中\ncommit 时间最近的一项\n无及时项：选最早的合格 commit", fillcolor="#fff2d6", color="#c4a05b"];
    saved [label="MissState 保存选择结果\ntrigger key + timely 标记\n不立即训练，不修改当前 lookup"];
    fec [label="该 miss 对应的指令实际 Commit\n确认 FEC → stall >10 cycles\n后端停顿条件 → 25% 训练采样"];
    update [label="训练 pair\n所选源分支 key → FEC target VA\nTarget encode / 行更新", fillcolor="#dcefe4", color="#75a18a"];
    fallback [label="若没有合格 buffer 候选\n使用该 miss / FTQ 保存的\n已提交 resteer 或 last-taken 源\n源无效则跳过训练"];
    {rank=same; miss; lead; choose; saved;}
    {rank=same; fec; update; fallback;}
    miss -> lead;
    lead -> choose;
    choose -> saved [label="refill 时绑定"];
    saved -> fec;
    fec -> update [label="门禁通过"];
    fallback -> saved [label="无历史候选时", style=dashed];
  }
  ftq -> pending [label="源 FTQ key / lookupTick\n仅用于绑定诊断", style=dashed];
  history -> choose [label="有效、同线程、已提交\nt_commit ≤ t_miss"];
  update -> table [label="写回关联", color="#267654", penwidth=1.6, constraint=false];
  note [shape=note, fillcolor="#fffdf3", color="#c7bd91", fontsize=11,
        label="实现边界\n① 时间比较实际用 commitTick；不是 lookupTick。\n② buffer 选择改变训练源，正常预测仍由 FTQ lookup 触发。\n③ pending / miss 引用是模拟器状态，图不宣称硬件寄存器面积或精确流水级。\n④ 普通 source 编码路径；PHR / sampled-pairs / DUCB 不在本图范围。"];
  {rank=same; squash; note;}
  update -> note [style=invis];
}
'''

ENCODE = r'''
digraph TargetEncode {
  rankdir=TB;
  label="Target encode 架构｜当前 H2DV shared-base HBE\n有符号 VA 行位移 · 60-bit payload · 80-bit 编码行 · 最多 4 个 target 槽";
  subgraph cluster_write {
    label="训练 / 更新路径（通过训练采样的 pair）";
    color="#b6cddd"; style=rounded; fontsize=15;
    pair [label="输入：trigger VA S、target VA T\n64B cache line\n来自 buffered trigger / FEC 训练"];
    delta [label="有符号位移编码\nd = (T >> 6) − (S >> 6)\n内存中保留符号扩展\n自指目标 d=0 不训练", fillcolor="#fff2d6", color="#c4a05b"];
    merge [label="行更新 / mask 合并\n精确重复：更新已有目标\n相邻 +1…+4 行：合并 mask4\n向低地址重基后重新检查容量"];
    layout [label="Shared-base 布局选择\n枚举已有目标作为 anchor a\nB = d_a，b = signedWidth(B)\n其余槽保存 o_i = d_i − B\nn>1：w = floor((60 − b − 4n)/(n−1))\nn=1：仅保存 B 和 mask4", fillcolor="#fff2d6", color="#c4a05b"];
    fit [label="容量 / 可表示性检查\nn ≤ 4；offset 有符号宽度 ≤ w\nb + (n−1)w + 4n ≤ 60\n放不下：淘汰旧槽后重试\n单个目标仍不可表示：拒绝 / 计数"];
    {rank=same; pair; delta; merge;}
    {rank=same; layout; fit;}
    pair -> delta -> merge;
    merge -> layout;
    layout -> fit;
  }
  row [shape=plain, label=<
    <TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="9" COLOR="#678294">
      <TR><TD COLSPAN="6" BGCOLOR="#dcefe4"><B>编码后的单行：80 bits = 10 bytes</B></TD></TR>
      <TR><TD BGCOLOR="#edf3f8">n[2]<BR/>1 bit</TD><TD BGCOLOR="#edf3f8">NRU<BR/>1 bit</TD><TD BGCOLOR="#edf3f8">tag<BR/>10 bits</TD><TD BGCOLOR="#fff2d6">anchor width b<BR/>6 bits</TD><TD BGCOLOR="#dcefe4">payload<BR/>60 bits</TD><TD BGCOLOR="#edf3f8">n[1:0]<BR/>2 bits</TD></TR>
      <TR><TD COLSPAN="6" ALIGN="LEFT">payload：B + anchor mask4 + (o_i + mask4) …；anchor 先存；未用位填零<BR/>count=0 表示无效；w 从 n、b 和预算推导；无 offset-width / anchor-index 字段<BR/>当前 shared-base 无 per-target confidence；本地运行时对象不等于这 80-bit 后备记录</TD></TR>
    </TABLE>>];
  fit -> row [label="packSharedTargets / 后备表序列化"];
  subgraph cluster_read {
    label="查询 / 解码 / 预取路径";
    color="#b6cddd"; style=rounded; fontsize=15;
    lookup [label="FTQ 当前查询 key\n查本地相关表\n必要时读 H2DV 后备记录"];
    unpack [label="行命中：检查 tag / count\n读取 n、b，推导 w\nsign-extend B、o_i"];
    reconstruct [label="重建目标位移与 VA\nanchor：d_a = B\n其余：d_i = B + o_i\nT_i = ((S >> 6) + d_i) << 6", fillcolor="#fff2d6", color="#c4a05b"];
    mask [label="mask4 展开\n每槽 base target 进入候选\nmask[k] → T_i + 64(k+1)\n共享 TQ / PQ / MSHR 资源门禁"];
    issue [label="目标仍是 VA\nTQ → 正常地址翻译 / ITLB\nPQ → 物理预取请求"];
    {rank=same; lookup; unpack; reconstruct;}
    {rank=same; mask; issue;}
    lookup -> unpack -> reconstruct;
    reconstruct -> mask -> issue;
  }
  row -> unpack [label="unpackSharedTargets", style=dashed];
  example [shape=note, fillcolor="#fffdf3", color="#c7bd91", fontsize=11,
    label="位宽示例（不代表实测分布）\nd = [1048576, 1048579, 1048583, 1048587] 行\nB = 1048576，b = 22，offset = [3, 7, 11]\nn = 4，推导 w = 7；22 + 3×7 + 4×4 = 59 ≤ 60 bits\n普通等宽编码每槽要 22+4+c bits，无法在 60 bits 中容纳 4 槽。"];
  note [shape=note, fillcolor="#fffdf3", color="#c7bd91", fontsize=11,
    label="机制范围与边界\n① 当前 shared-base：confidence=0，无置信度发射筛选；发射仍受队列 / MSHR 限制。\n② 另有等宽 target encode 分支：每槽 w+mask4+confidence；不是本图主格式。\n③ 普通 Base PDIP 的 fixed delta34 行是 88 bits，不要与此 80-bit 编码行混淆。\n④ overflow-extra、PGO、元数据容量动态调整均为独立机制，未画入。\n⑤ 这是算法 / 数据通路架构，不承诺新增编码器的门级面积或流水延迟。"];
  {rank=same; example; note;}
  issue -> example [style=invis];
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, body in (('buffered-trigger-architecture', BUFFER), ('target-encode-architecture', ENCODE)):
        source = body.replace('  rankdir=TB;', STYLE + '\n  rankdir=TB;', 1)
        dot = out / (name + '.dot')
        dot.write_text(source)
        for extension in ('svg', 'png', 'pdf'):
            subprocess.run(['dot', '-T' + extension, '-Gdpi=150', str(dot),
                            '-o', str(out / (name + '.' + extension))], check=True)
    evidence = [
        'src/mem/cache/prefetch/pdip_buffered_trigger.hh',
        'src/mem/cache/prefetch/pdip_target_encoding.hh',
        'src/mem/cache/prefetch/pdip.cc',
        'src/mem/cache/prefetch/pdip.hh',
        'src/mem/cache/prefetch/pdip_virtual.cc',
        'src/mem/cache/prefetch/Prefetcher.py',
        'src/mem/cache/pdip_metadata.hh',
    ]
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    report = dict(created_at=datetime.now().astimezone().isoformat(), source_commit=revision,
                  source_sha256={name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in evidence},
                  scope='Current source architecture, ordinary VA trigger and shared-base target encoding; not a timing or area validation.',
                  implementation_notes=['Buffered selector compares commitTick, not source lookupTick.',
                                        'Encoded row is 80 bits; variable payload is 60 bits; confidence is zero in shared-base mode.',
                                        'No simulator source changed and no new experiment launched.'])
    (out / 'source-provenance.json').write_text(json.dumps(report, indent=2) + '\n')
    (out / 'README.md').write_text('''# Buffered trigger 与 target encode 架构图

基于当前源码绘制；PNG 用于预览，SVG/PDF 用于放大、编辑和导出，DOT 保留图源。

- Buffered trigger：redirect 先进入待提交集合，分支 Commit 后加入 6 项历史；refill 后按 commitTick 与实际 miss 服务时间选择，FEC 提交后通过训练条件更新相关表。
- Target encode：当前 H2DV shared-base HBE 主格式，signed VA cache-line delta、60-bit payload、80-bit record、mask4、最多 4 槽、无 confidence。
- 正常查询与训练是两条独立路径；不能把 commit-time 训练选择画成查询前置条件。
- 图中的 pending、时间戳和请求引用反映模拟器行为，不等价于已综合硬件面积；无新增时序建模声明。
- 不包含可选 PHR、overflow-extra、PGO、DUCB；旧 fixed delta34 与普通等宽 encode 仅作格式对照。

源码证据：`pdip.cc` 的 `selectBufferedTrigger`、`notifyAppliedRedirect`、`notifyCommit`、`train`、`issueEntryTargets`；
`pdip_buffered_trigger.hh`、`pdip_target_encoding.hh`；`pdip_virtual.cc` 的 `packMetadata/unpackMetadata`。
精确版本与哈希见 `source-provenance.json`。
''')
    print(out)


if __name__ == '__main__':
    main()
