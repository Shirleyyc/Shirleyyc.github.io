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
    return rect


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
        ax.text(mx, my + 0.18, text, ha="center", va="bottom", fontsize=fontsize, color=color)


def draw_flow():
    fig, ax = plt.subplots(figsize=(15, 7))
    ax.set_xlim(0, 15)
    ax.set_ylim(0, 8)
    ax.axis("off")

    add_box(ax, 0.6, 5.8, 2.0, 1.0, "Source Router\noutput VC", fc="#e8f1ff")
    add_box(ax, 3.1, 5.8, 2.3, 1.0, "D2D TX ingress\nper-VC packet queue", fc="#fff3d6")
    add_box(ax, 5.9, 5.8, 2.0, 1.0, "Pack logic\nwait for closed packet", fc="#ffe3c7")
    add_box(ax, 8.3, 5.8, 2.0, 1.0, "TX buffer /\nUcieFlit ready", fc="#ffe3c7")
    add_box(ax, 10.8, 5.8, 1.8, 1.0, "UCIe link", fc="#f2e8ff")
    add_box(ax, 13.0, 5.8, 1.4, 1.0, "Remote\nRX buffer", fc="#e8ffe8")

    add_box(ax, 13.0, 3.9, 1.4, 1.0, "Unpack +\nlocal deliver", fc="#e8ffe8")
    add_box(ax, 10.6, 2.0, 2.2, 1.0, "Remote window view\nvalid/free_slots", fc="#edf7ed")
    add_box(ax, 3.0, 2.0, 2.5, 1.0, "Local credit return\nto source router", fc="#edf7ed")

    add_arrow(ax, 2.6, 6.3, 3.1, 6.3, "network flits")
    add_arrow(ax, 5.4, 6.3, 5.9, 6.3, "head..tail enters")
    add_arrow(ax, 7.9, 6.3, 8.3, 6.3, "build 1 UcieFlit")
    add_arrow(ax, 10.3, 6.3, 10.8, 6.3, "send if remote window > 0")
    add_arrow(ax, 12.6, 6.3, 13.0, 6.3, "receive_ucie")
    add_arrow(ax, 13.7, 5.8, 13.7, 4.9, "after unpack delay")
    add_arrow(ax, 13.0, 4.4, 5.5, 4.4, "remote flow-control update", color="#2d7d46", rad=0.0)
    add_arrow(ax, 10.6, 2.5, 10.6, 5.8, "gate send_ucie", color="#2d7d46")
    add_arrow(ax, 13.0, 4.4, 13.0, 3.0, "deliver flits to router\nwhen local RX credits exist", color="#2d7d46")
    add_arrow(ax, 13.0, 2.5, 5.5, 2.5, "remote free_slots advertised back", color="#2d7d46")
    add_arrow(ax, 5.5, 2.5, 5.5, 5.7, "TX can send next UcieFlit", color="#2d7d46")
    add_arrow(ax, 5.0, 5.8, 4.3, 3.0, "local credit only after pack\n(current implementation)", color="#b03030", rad=0.12)
    add_arrow(ax, 4.3, 3.0, 2.6, 3.0, "credit to router VC", color="#b03030")
    add_arrow(ax, 2.6, 3.0, 2.6, 5.8, "source can inject more flits", color="#b03030")

    ax.text(
        0.6,
        7.35,
        "Current D2D Backpressure / Credit Flow",
        fontsize=16,
        fontweight="bold",
        ha="left",
    )
    ax.text(
        0.6,
        0.65,
        "Key point: local router credit is returned when the TX engine packs flits into one UcieFlit.\n"
        "If a full packet cannot fully enter the adapter, pack never happens and local credit never returns.",
        fontsize=10,
        ha="left",
        color="#444444",
    )

    fig.tight_layout()
    out = OUT_DIR / "d2d_backpressure_flow.png"
    fig.savefig(out, dpi=220, bbox_inches="tight")
    fig.savefig(out.with_suffix(".svg"), bbox_inches="tight")
    plt.close(fig)


def draw_timeline():
    fig, axes = plt.subplots(2, 1, figsize=(15, 8), sharex=True)

    for ax in axes:
        ax.set_xlim(0, 12)
        ax.set_ylim(-0.5, 4.8)
        ax.set_yticks([4, 3, 2, 1, 0])
        ax.set_yticklabels(
            [
                "Source router\ncredit state",
                "Into TX ingress",
                "Pack state",
                "TX/RX UcieFlit",
                "Remote deliver",
            ]
        )
        ax.grid(axis="x", linestyle=":", alpha=0.4)

    # bad case
    ax = axes[0]
    ax.set_title("Case 1: old unstable setup (packet_size=10, vc_buf_size=4)", fontsize=13)
    ax.hlines(4, 0, 4, colors="#2b6cb0", linewidth=4)
    ax.text(2, 4.2, "router has only 4 downstream credits", ha="center", fontsize=9)
    for i in range(4):
        ax.text(i + 0.2, 3.1, f"f{i}", fontsize=10, color="#8a5a00")
    ax.hlines(3, 0, 4, colors="#c98a00", linewidth=6)
    ax.text(2, 2.15, "waiting for tail / closed packet", ha="center", fontsize=9, color="#b03030")
    ax.hlines(2, 0, 10, colors="#b03030", linewidth=4, linestyle="--")
    ax.text(2, 1.15, "no UcieFlit created", ha="center", fontsize=9, color="#b03030")
    ax.hlines(1, 0, 10, colors="#b03030", linewidth=4, linestyle="--")
    ax.text(2, 0.15, "nothing delivered", ha="center", fontsize=9, color="#b03030")
    ax.hlines(0, 0, 10, colors="#b03030", linewidth=4, linestyle="--")
    ax.text(
        7.2,
        3.35,
        "Only first 4 flits enter.\nTail never reaches adapter.\nNo pack => no local credit return.",
        fontsize=10,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#fff1f1", edgecolor="#b03030"),
    )

    # good case
    ax = axes[1]
    ax.set_title("Case 2: current converged debug setup (vc_buf_size>=packet_size)", fontsize=13)
    ax.hlines(4, 0, 10, colors="#2b6cb0", linewidth=4)
    ax.text(5, 4.2, "enough downstream credits for full packet", ha="center", fontsize=9)
    ax.hlines(3, 0, 10, colors="#c98a00", linewidth=6)
    for i in range(10):
        ax.text(i + 0.08, 3.1, f"f{i}", fontsize=8, color="#8a5a00")
    ax.text(10.25, 3.1, "tail", fontsize=8, color="#8a5a00")
    ax.hlines(2, 10, 11, colors="#d97706", linewidth=8)
    ax.text(10.5, 2.18, "pack 10 flits\n-> 1 UcieFlit", ha="center", fontsize=9)
    ax.hlines(1, 11, 12, colors="#7c3aed", linewidth=8)
    ax.text(11.5, 1.18, "send_ucie", ha="center", fontsize=9)
    ax.hlines(0, 11.2, 12, colors="#2d7d46", linewidth=8)
    ax.text(11.55, 0.18, "remote deliver", ha="center", fontsize=9)
    ax.annotate(
        "At pack time the TX engine\nreturns local VC credits",
        xy=(10.1, 2.2),
        xytext=(6.5, 1.35),
        arrowprops=dict(arrowstyle="->", color="#b03030"),
        fontsize=10,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#fff8ea", edgecolor="#d97706"),
    )
    ax.set_xlabel("cycle / relative progress")

    fig.tight_layout()
    out = OUT_DIR / "d2d_flit_credit_timeline.png"
    fig.savefig(out, dpi=220, bbox_inches="tight")
    fig.savefig(out.with_suffix(".svg"), bbox_inches="tight")
    plt.close(fig)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    draw_flow()
    draw_timeline()
    print(OUT_DIR / "d2d_backpressure_flow.png")
    print(OUT_DIR / "d2d_flit_credit_timeline.png")


if __name__ == "__main__":
    main()
