#!/usr/bin/env python3
"""Render the implemented PDIP tiered-Bloom confirmation structure."""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch


OUT = Path("results/prefetch_reproduction/02_final_pdip_bloom/pdip-tiered-bloom-structure.png")


def box(ax, x, y, width, height, title, body, color):
    patch = FancyBboxPatch(
        (x, y), width, height, boxstyle="round,pad=0.012,rounding_size=0.015",
        facecolor=color, edgecolor="#293241", linewidth=1.4,
    )
    ax.add_patch(patch)
    ax.text(x + width / 2, y + height * 0.68, title, ha="center", va="center",
            fontsize=11, fontweight="bold")
    ax.text(x + width / 2, y + height * 0.34, body, ha="center", va="center",
            fontsize=8.5, linespacing=1.35)


def arrow(ax, start, end, label=None, dashed=False):
    ax.annotate("", xy=end, xytext=start,
                arrowprops=dict(arrowstyle="->", lw=1.5, color="#293241",
                                linestyle="--" if dashed else "-"))
    if label:
        ax.text((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 0.018,
                label, ha="center", va="bottom", fontsize=8)


def main():
    fig, ax = plt.subplots(figsize=(15, 8.7))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    box(ax, .035, .59, .16, .17, "FEC correlation", "(trigger, target)\n8-hash key mixer", "#dbe9f4")
    box(ax, .285, .59, .19, .17, "L0 exact candidate queue",
        "128 correlations\nexact tag match + FIFO", "#cdeccf")
    box(ax, .575, .73, .18, .14, "PDIP main table",
        "confirmation succeeds\ntrain predictor entry", "#f8d49d")
    box(ax, .575, .49, .18, .14, "Deferred candidate",
        "first observation\nno PDIP allocation", "#f5c7c3")

    box(ax, .13, .26, .20, .15, "Bloom Bank 0", "16,384 x 8-bit counters\n8 hashes | clear every 16 epochs", "#ead9f7")
    box(ax, .40, .26, .20, .15, "Bloom Bank 1", "16,384 x 8-bit counters\n8 hashes | clear every 64 epochs", "#ead9f7")
    box(ax, .67, .26, .20, .15, "Bloom Bank 2", "16,384 x 8-bit counters\n8 hashes | clear every 256 epochs", "#ead9f7")
    box(ax, .78, .60, .17, .14, "Statistics-only shadow",
        "65,536 exact correlations\nTP/FP + hash collisions\nnot on decision path", "#e5e7eb")

    arrow(ax, (.195, .675), (.285, .675), "first / recurring FEC")
    arrow(ax, (.475, .705), (.575, .80), "L0 exact hit: confirm")
    arrow(ax, (.475, .645), (.575, .56), "L0 miss: query banks")
    arrow(ax, (.575, .56), (.475, .59), "all banks miss: insert L0")
    arrow(ax, (.38, .59), (.23, .41), "L0 full: FIFO promotion")
    arrow(ax, (.33, .335), (.40, .335), "epoch % 16 == 0")
    arrow(ax, (.60, .335), (.67, .335), "epoch % 64 == 0")
    arrow(ax, (.77, .26), (.77, .16), "epoch % 256 == 0: clear")
    arrow(ax, (.195, .63), (.78, .67), "shadow observation", dashed=True)

    ax.text(.50, .94, "Implemented PDIP tiered counting-Bloom confirmation path",
            ha="center", fontsize=17, fontweight="bold")
    ax.text(.50, .055,
            "A Bloom hit means all 8 hashed counters are non-zero in any one bank. "
            "Bank promotion copies counter values; original correlations are not recoverable from Bloom banks.",
            ha="center", fontsize=9)
    fig.tight_layout()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=220, bbox_inches="tight")
    fig.savefig(OUT.with_suffix(".pdf"), bbox_inches="tight")
    print(OUT)


if __name__ == "__main__":
    main()
