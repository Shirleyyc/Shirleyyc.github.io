#!/usr/bin/env python3

from __future__ import annotations

import csv
import pathlib
import sys

import matplotlib.pyplot as plt


def load_rows(path: pathlib.Path):
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    rows.sort(key=lambda row: float(row["injection_rate"]))
    return rows


def to_float(rows, key):
    values = []
    for row in rows:
        text = row.get(key, "")
        values.append(float(text) if text else float("nan"))
    return values


def plot_lines(x, y1, y2, label1, label2, title, ylabel, out_path):
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.plot(x, y1, marker="o", linewidth=2.0, label=label1)
    ax.plot(x, y2, marker="s", linewidth=2.0, label=label2)
    ax.set_title(title)
    ax.set_xlabel("Injection rate (packets/cycle/node)")
    ax.set_ylabel(ylabel)
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


def main() -> int:
    if len(sys.argv) != 4:
        print(
            "Usage: plot_baseline_comparison.py <monolithic_metrics.csv> <chiplet_metrics.csv> <out_dir>",
            file=sys.stderr,
        )
        return 1

    mono_csv = pathlib.Path(sys.argv[1])
    chiplet_csv = pathlib.Path(sys.argv[2])
    out_dir = pathlib.Path(sys.argv[3])
    out_dir.mkdir(parents=True, exist_ok=True)

    mono_rows = load_rows(mono_csv)
    chiplet_rows = load_rows(chiplet_csv)
    if len(mono_rows) != len(chiplet_rows):
        print("Error: metric CSV files must contain the same number of sweep points.", file=sys.stderr)
        return 1

    x = to_float(mono_rows, "injection_rate")
    mono_latency = to_float(mono_rows, "packet_latency")
    chiplet_latency = to_float(chiplet_rows, "packet_latency")
    mono_flit_rate = to_float(mono_rows, "accepted_flit_rate")
    chiplet_flit_rate = to_float(chiplet_rows, "accepted_flit_rate")
    latency_penalty = [c - m for m, c in zip(mono_latency, chiplet_latency)]

    plot_lines(
        x,
        mono_latency,
        chiplet_latency,
        "Monolithic 4x4",
        "4-chiplet 2x2 + D2DAdapter",
        "Latency vs Injection Rate",
        "Latency (cycles)",
        out_dir / "latency_vs_injection.png",
    )
    plot_lines(
        x,
        mono_flit_rate,
        chiplet_flit_rate,
        "Monolithic 4x4",
        "4-chiplet 2x2 + D2DAdapter",
        "Accepted Flit Rate vs Injection Rate",
        "Accepted flit rate (flits/cycle/node)",
        out_dir / "throughput_vs_injection.png",
    )

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.plot(x, latency_penalty, marker="o", linewidth=2.0, color="#b54708")
    ax.set_title("Chiplet Latency Penalty vs Injection Rate")
    ax.set_xlabel("Injection rate (packets/cycle/node)")
    ax.set_ylabel("Latency penalty (cycles)")
    ax.grid(True, linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(out_dir / "latency_penalty_vs_injection.png", dpi=220)
    plt.close(fig)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
