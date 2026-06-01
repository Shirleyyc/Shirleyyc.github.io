#!/usr/bin/env python3

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "docs" / "generated"


def add_box(ax, x, y, w, h, text, fc="#f7f7f7", ec="#333333", fontsize=10, lw=1.5):
    rect = Rectangle((x, y), w, h, facecolor=fc, edgecolor=ec, linewidth=lw)
    ax.add_patch(rect)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fontsize)


def add_arrow(ax, x1, y1, x2, y2, text="", color="#333333", fontsize=9, rad=0.0, ls="-", lw=1.6):
    arrow = FancyArrowPatch(
        (x1, y1),
        (x2, y2),
        arrowstyle="->",
        mutation_scale=12,
        linewidth=lw,
        color=color,
        linestyle=ls,
        connectionstyle=f"arc3,rad={rad}",
    )
    ax.add_patch(arrow)
    if text:
        mx = (x1 + x2) / 2
        my = (y1 + y2) / 2
        ax.text(mx, my + 0.15, text, ha="center", va="bottom", fontsize=fontsize, color=color)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(15, 8))
    ax.set_xlim(0, 15.5)
    ax.set_ylim(0, 9)
    ax.axis("off")

    ax.text(0.4, 8.3, "Proposed TX-side D2DAdapter Structure", fontsize=16, fontweight="bold", ha="left")

    add_box(ax, 0.6, 6.2, 2.1, 1.1, "Source Router\noutput VC", fc="#e8f1ff")
    add_box(ax, 3.1, 6.2, 2.2, 1.1, "Ingress Buffer\n(flits admitted)", fc="#fff4d9")
    add_box(ax, 5.8, 6.2, 2.5, 1.1, "Packet Assembly Buffer\nper VC / per packet", fc="#ffe8c8")
    add_box(ax, 8.8, 6.2, 2.5, 1.1, "Aggregation /\nFormat Transform", fc="#ffe8c8")
    add_box(ax, 11.7, 6.2, 2.0, 1.1, "TX Buffer\nready UcieFlit", fc="#f3e8ff")
    add_box(ax, 14.1, 6.2, 1.0, 1.1, "Link", fc="#efe9ff", fontsize=9)

    add_box(ax, 11.5, 4.0, 2.4, 1.0, "Remote window view\n(valid / free_slots)", fc="#edf7ed")
    add_box(ax, 5.6, 4.0, 2.8, 1.0, "Assembly occupancy /\nfree entries", fc="#edf7ed")
    add_box(ax, 14.0, 4.0, 1.2, 1.0, "RX side", fc="#e8ffe8")

    add_arrow(ax, 2.7, 6.75, 3.1, 6.75, "network flits")
    add_arrow(ax, 5.3, 6.75, 5.8, 6.75, "move into packet context")
    add_arrow(ax, 8.3, 6.75, 8.8, 6.75, "ready packet / segment")
    add_arrow(ax, 11.3, 6.75, 11.7, 6.75, "build UcieFlit")
    add_arrow(ax, 13.7, 6.75, 14.1, 6.75, "send if window valid")

    add_arrow(ax, 5.6, 5.0, 5.6, 6.15, "router credit depends on\nassembly free space", color="#2d7d46")
    add_arrow(ax, 5.6, 4.5, 2.7, 4.5, "local credit return", color="#2d7d46")
    add_arrow(ax, 2.7, 4.5, 2.7, 6.15, "", color="#2d7d46")

    add_arrow(ax, 12.7, 5.0, 12.7, 6.15, "gate UcieFlit send", color="#2d7d46")
    add_arrow(ax, 14.0, 4.5, 13.9, 4.5, "window update", color="#2d7d46")
    add_arrow(ax, 13.9, 4.5, 13.0, 4.5, "", color="#2d7d46")
    add_arrow(ax, 13.0, 4.5, 13.0, 5.0, "", color="#2d7d46")

    add_box(ax, 0.7, 1.0, 6.4, 1.8, "Local credit domain\nRouter only cares whether D2D ingress/assembly can absorb more network flits.", fc="#f6fbff", ec="#5b8bd1")
    add_box(ax, 8.0, 1.0, 6.6, 1.8, "Remote flow-control domain\nUcieFlit transmission only cares whether remote RX has free UCIe-level slots.", fc="#f7fff7", ec="#4f9b5b")

    ax.text(
        0.8,
        3.25,
        "Key redesign idea: decouple network-flit admission from UcieFlit packetization.\n"
        "Do not wait for 'one full UcieFlit' before returning local router credit.",
        fontsize=10,
        ha="left",
        color="#444444",
    )

    fig.tight_layout()
    out = OUT_DIR / "d2d_tx_redesign.png"
    fig.savefig(out, dpi=220, bbox_inches="tight")
    fig.savefig(out.with_suffix(".svg"), bbox_inches="tight")
    plt.close(fig)
    print(out)


if __name__ == "__main__":
    main()
