#!/usr/bin/env python3

from __future__ import annotations

import csv
import math
import pathlib
import sys


NODE_COUNT = 16
TRACKING_RATIO = 0.95
LATENCY_KNEE_RATIO = 1.30


def load_rows(path: pathlib.Path):
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    rows.sort(key=lambda row: float(row["injection_rate"]))
    return rows


def as_float(text: str) -> float:
    if not text:
        return math.nan
    return float(text)


def estimate_saturation(rows):
    for row in rows:
        inj = as_float(row["injection_rate"])
        acc = as_float(row["accepted_flit_rate"])
        unstable = row.get("unstable", "0") == "1"
        ideal = inj / NODE_COUNT
        if unstable:
            return inj, "first unstable point"
        if not math.isnan(acc) and acc < ideal * TRACKING_RATIO:
            return inj, "accepted rate diverges from offered rate"
    return math.nan, "not reached in current sweep"


def estimate_latency_knee(rows):
    if not rows:
        return math.nan, "not reached in current sweep"

    base_latency = as_float(rows[0]["packet_latency"])
    if math.isnan(base_latency):
        return math.nan, "not reached in current sweep"

    threshold = base_latency * LATENCY_KNEE_RATIO
    for row in rows[1:]:
        latency = as_float(row["packet_latency"])
        if not math.isnan(latency) and latency >= threshold:
            return as_float(row["injection_rate"]), f"packet latency exceeds {LATENCY_KNEE_RATIO:.2f}x zero-load latency"
    return math.nan, "not reached in current sweep"


def main() -> int:
    if len(sys.argv) != 5:
        print(
            "Usage: summarize_baseline_comparison.py <monolithic_metrics.csv> <chiplet_metrics.csv> <summary_md> <comparison_csv>",
            file=sys.stderr,
        )
        return 1

    mono_csv = pathlib.Path(sys.argv[1])
    chiplet_csv = pathlib.Path(sys.argv[2])
    summary_md = pathlib.Path(sys.argv[3])
    comparison_csv = pathlib.Path(sys.argv[4])

    mono_rows = load_rows(mono_csv)
    chiplet_rows = load_rows(chiplet_csv)

    if len(mono_rows) != len(chiplet_rows):
        print("Metric files have different sweep lengths.", file=sys.stderr)
        return 1

    paired = []
    for mono, chiplet in zip(mono_rows, chiplet_rows):
        if mono["injection_rate"] != chiplet["injection_rate"]:
            print("Injection-rate sweep points do not align.", file=sys.stderr)
            return 1
        m_lat = as_float(mono["packet_latency"])
        c_lat = as_float(chiplet["packet_latency"])
        paired.append(
            {
                "injection_rate": mono["injection_rate"],
                "monolithic_latency": mono["packet_latency"],
                "chiplet_latency": chiplet["packet_latency"],
                "latency_penalty": "" if math.isnan(m_lat) or math.isnan(c_lat) else f"{c_lat - m_lat:.6g}",
                "monolithic_accepted_flit_rate": mono["accepted_flit_rate"],
                "chiplet_accepted_flit_rate": chiplet["accepted_flit_rate"],
                "monolithic_unstable": mono["unstable"],
                "chiplet_unstable": chiplet["unstable"],
            }
        )

    comparison_csv.parent.mkdir(parents=True, exist_ok=True)
    with comparison_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(paired[0].keys()))
        writer.writeheader()
        writer.writerows(paired)

    mono_sat, mono_reason = estimate_saturation(mono_rows)
    chiplet_sat, chiplet_reason = estimate_saturation(chiplet_rows)
    mono_knee, mono_knee_reason = estimate_latency_knee(mono_rows)
    chiplet_knee, chiplet_knee_reason = estimate_latency_knee(chiplet_rows)

    first = paired[0]
    summary_md.parent.mkdir(parents=True, exist_ok=True)
    summary_md.write_text(
        "\n".join(
            [
                "# A1 Single-Flow Baseline Summary",
                "",
                "## 实验定义",
                "",
                "- 实验组：单流基线实验",
                "- 具体实验：最远单流，单片 vs chiplet 化",
                "- 目的：校准 UCIe D2D adapter 的基础代价",
                "- 变量：注入率",
                "- 指标：零负载时延、平均时延、饱和点",
                "",
                "## 零负载近似点",
                "",
                f"- 选取 sweep 中最小注入率：`{first['injection_rate']}`",
                f"- 单片 packet latency：`{first['monolithic_latency']}`",
                f"- chiplet packet latency：`{first['chiplet_latency']}`",
                f"- latency penalty：`{first['latency_penalty']}`",
                "",
                "## 明显恶化点 / 饱和点估计",
                "",
                f"- 单片明显恶化点：`{mono_knee if not math.isnan(mono_knee) else 'not reached'}`",
                f"  - 判据：{mono_knee_reason}",
                f"- chiplet 明显恶化点：`{chiplet_knee if not math.isnan(chiplet_knee) else 'not reached'}`",
                f"  - 判据：{chiplet_knee_reason}",
                f"- 单片饱和点粗估（辅助项）：`{mono_sat if not math.isnan(mono_sat) else 'not reached'}`",
                f"  - 判据：{mono_reason}",
                f"  - 说明：对单源单流场景，这个 accepted-rate 判据偏敏感，不建议单独作为主结论。",
                f"- chiplet 饱和点粗估（辅助项）：`{chiplet_sat if not math.isnan(chiplet_sat) else 'not reached'}`",
                f"  - 判据：{chiplet_reason}",
                f"  - 说明：对单源单流场景，这个 accepted-rate 判据偏敏感，不建议单独作为主结论。",
                "",
                "## 数据表",
                "",
                f"- 详见：`{comparison_csv}`",
            ]
        ),
        encoding="utf-8",
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
