#!/usr/bin/env python3
"""Draw the current confidence-free shared-base record and four target slots."""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    font_path = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
    font_manager.fontManager.addfont(font_path)
    font_name = font_manager.FontProperties(fname=font_path).get_name()
    plt.rcParams.update({'font.family': ['DejaVu Sans', font_name], 'font.size': 12,
                         'svg.fonttype': 'none', 'pdf.fonttype': 42})
    fig, ax = plt.subplots(figsize=(16, 10), facecolor='white')
    ax.set(xlim=(0, 100), ylim=(0, 100))
    ax.axis('off')
    blue, green, orange, gray = '#dbeafa', '#dcefe3', '#ffedc9', '#edf0f3'
    ink = '#20354b'

    def text(x, y, s, size=12, **kw):
        ax.text(x, y, s, fontsize=size, color=ink, va='center', **kw)

    def box(x, y, width, height, label, color, size=12):
        ax.add_patch(Rectangle((x, y), width, height, facecolor=color,
                               edgecolor='#7790a6', linewidth=1.2))
        text(x + width/2, y + height/2, label, size, ha='center')

    text(50, 96, 'Shared-base 槽位结构', 24, ha='center', weight='bold')
    text(50, 91, '当前 H2DV：80-bit 后备记录 · 60-bit payload · 无 confidence',
         14, ha='center')
    text(3, 84, '① 整行物理布局（按 bit 编号从小到大）', 15, weight='bold')
    # Actual serialized fields; count is split across the record ends.
    x, scale = 3, 94/80
    for width, label, color in [(1, '', blue), (1, '', gray),
            (10, 'tag\n10 bits', gray), (6, 'b\n6 bits', orange),
            (60, 'payload：60 bits', green), (2, '', blue)]:
        box(x, 71, width*scale, 8, label, color)
        x += width*scale
    text(3, 68, 'bit 0：count[2]；bit 1：NRU', 11)
    text(97, 68, 'bits 78–79：count[1:0]', 11, ha='right')
    text(3, 63, 'count：目标槽数量（0–4）；b：基准 B 的有符号编码位宽。两者独立。', 13)

    text(3, 56, '② 展开 payload：以 4 个目标槽、b = 22 为例', 15, weight='bold')
    fields = [(22, '基准 B\n22 bits', orange), (4, 'M₀\n4', orange),
              (7, 'offset₁\n7 bits', blue), (4, 'M₁\n4', blue),
              (7, 'offset₂\n7 bits', green), (4, 'M₂\n4', green),
              (7, 'offset₃\n7 bits', '#eee3f6'), (4, 'M₃\n4', '#eee3f6'),
              (1, '', gray)]
    x, scale = 3, 94/60
    for width, label, color in fields:
        box(x, 43, width*scale, 8, label, color, 11)
        x += width*scale
    # Four logical groups: anchor slot and three relative slots.
    x = 3
    for n, width in enumerate([26, 11, 11, 11]):
        left, right = x, x + width*scale
        ax.plot([left+.4, right-.4], [41.5, 41.5], color=ink, lw=1.4)
        text((left+right)/2, 38.5, f'槽 {n}' + ('（基准槽）' if n == 0 else ''),
             12, ha='center')
        x = right
    text(97, 54, '最后 1 bit 未使用', 10, ha='right')
    text(3, 33, 'w = ⌊(60 − b − 4×count) ÷ (count − 1)⌋ = 7 bits（count > 1）', 13)
    text(3, 28, '不保存 offset 位宽或 anchor 索引：w 由头部推导，基准槽始终先存。', 12)

    text(3, 21, '③ 查询还原（位移单位均为 64B 缓存行）', 15, weight='bold')
    for i, (label, formula, color) in enumerate([
        ('槽 0', 'd₀ = B', orange),
        ('槽 1', 'd₁ = B + offset₁', blue),
        ('槽 2', 'd₂ = B + offset₂', green),
        ('槽 3', 'd₃ = B + offset₃', '#eee3f6')]):
        box(3 + i*24, 11, 22, 7, label + '\n' + formula, color, 11)
    text(50, 7, '目标行号 = 当前 trigger 行号 + dᵢ；再按 Mᵢ 展开后续第 1–4 条相邻行。',
         12, ha='center')
    text(50, 2, 'Mᵢ 是 mask4，目标本身隐含存在；count = 0 表示整行无效。'
         '槽边界随 count、b 改变，图示并非固定分槽。', 10, ha='center')

    assert sum(f[0] for f in fields) == 60
    assert (60 - 22 - 4*4)//3 == 7
    fig.subplots_adjust(left=.015, right=.985, bottom=.015, top=.985)
    for ext in ('png', 'svg', 'pdf'):
        fig.savefig(args.out / ('shared-base-slots.' + ext), dpi=160)
    svg = args.out / 'shared-base-slots.svg'
    svg.write_text('\n'.join(line.rstrip() for line in svg.read_text().splitlines()) + '\n')
    plt.close(fig)
    print(args.out.resolve())


if __name__ == '__main__':
    main()
