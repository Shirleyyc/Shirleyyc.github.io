#!/usr/bin/env python3
"""Layer-1 three-flow single-case validation.

Runs the same three-flow UCIe case three times, selecting f1/f2/f3 as the
tagged flow in turn. It compares observed tagged-flow delays against the
hand-derived bounds and emits paper-facing SVG figures.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import statistics
import subprocess
from pathlib import Path
from typing import Any


STAGES = (
    ("T_src", "#4c78a8"),
    ("T_pkt", "#f58518"),
    ("T_sch", "#54a24b"),
    ("T_rxfe", "#72b7b2"),
    ("T_rel", "#b279a2"),
    ("T_gate", "#e45756"),
    ("burst_term", "#9d755d"),
    ("T_dest", "#bab0ac"),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def safe_int(value: object, default: int = -1) -> int:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return default


def safe_float(value: object, default: float = 0.0) -> float:
    try:
        f = float(str(value))
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    if len(values) == 1:
        return values[0]
    k = (len(values) - 1) * p / 100.0
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return values[int(k)]
    return values[f] * (c - k) + values[c] * (k - f)


def read_bounds(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in read_rows(path):
        rec: dict[str, Any] = dict(row)
        for key in ("class", "src", "dest"):
            rec[key] = safe_int(row.get(key, ""))
        for key, _ in STAGES:
            rec[key] = safe_float(row.get(key, ""))
        rec["D_bound"] = safe_float(row.get("D_bound", ""))
        rows.append(rec)
    return rows


def run_case(booksim: Path, cfg: Path, out_dir: Path, log_path: Path,
             flow: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Booksim runs with cwd=cfg.parent so any relative trace path resolves
    # against testchiplet/configs/. Pass an absolute path to keep the trace
    # files where the caller expects them.
    out_dir_abs = out_dir.resolve()
    scenario = f"l1_threeflow_{flow['flow']}"
    cmd = [
        str(booksim),
        cfg.name,
        f"ucie_trace_dir={out_dir_abs}",
        "ucie_trace_enable=1",
        f"ucie_tagged_flow_class={flow['class']}",
        f"ucie_tagged_flow_src={flow['src']}",
        f"ucie_tagged_flow_dest={flow['dest']}",
        f"ucie_tightness_scenario={scenario}",
        f"ucie_e2e_bound_cycles={int(flow['D_bound'])}",
    ]
    # booksim returns -1 (255) on successful completion and 0 on internal
    # failure (e.g. "Simulation unstable, ending..."). Don't rely on the exit
    # code; verify by checking that tagged_flow_trace.csv was produced.
    with log_path.open("w") as log:
        subprocess.run(cmd, cwd=cfg.parent, check=False, stdout=log, stderr=subprocess.STDOUT)
    trace_path = out_dir_abs / "tagged_flow_trace.csv"
    if not trace_path.exists():
        raise SystemExit(f"booksim produced no trace at {trace_path}; see {log_path}")


def tagged_packet_delays(rows: list[dict[str, str]]) -> list[int]:
    by_pid: dict[int, tuple[int, int]] = {}
    for row in rows:
        pid = safe_int(row.get("pid", ""))
        seq = safe_int(row.get("tagged_flit_seq", ""), len(by_pid))
        delay = safe_int(row.get("end_to_end_delay", ""))
        if delay < 0:
            delay = safe_int(row.get("packet_end_to_end_delay", ""))
        if pid < 0 or delay < 0:
            continue
        if pid not in by_pid or seq < by_pid[pid][0]:
            by_pid[pid] = (seq, delay)
    return [delay for _, delay in sorted(by_pid.values(), key=lambda x: x[0])]


def summarize_flow(flow: dict[str, Any], trace_dir: Path) -> dict[str, Any]:
    delays = tagged_packet_delays(read_rows(trace_dir / "tagged_flow_trace.csv"))
    d_bound = safe_float(flow["D_bound"])
    d_max = max(delays) if delays else -1
    d_avg = statistics.mean(delays) if delays else float("nan")
    d_p99 = percentile([float(x) for x in delays], 99.0) if delays else float("nan")
    return {
        "flow": flow["flow"],
        "class": flow["class"],
        "src": flow["src"],
        "dest": flow["dest"],
        "D_bound": d_bound,
        "D_sim_max": d_max,
        "D_sim_avg": d_avg if d_avg == d_avg else "",
        "D_sim_p99": d_p99 if d_p99 == d_p99 else "",
        "tightness_ratio": (float(d_max) / d_bound) if d_bound > 0 and d_max >= 0 else "",
        "violation_count": sum(1 for x in delays if x > d_bound),
        "tagged_packet_count": len(delays),
        "trace_dir": str(trace_dir),
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def txt(x: float, y: float, text: object, size: int = 12,
        anchor: str = "middle", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" '
        f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
        f'{html.escape(str(text))}</text>'
    )


def line(x1: float, y1: float, x2: float, y2: float,
         color: str = "#333", width: float = 1.0, dash: str = "") -> str:
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{width}"{dash_attr}/>')


def write_delay_record_svg(path: Path, bounds: list[dict[str, Any]],
                           summaries: list[dict[str, Any]]) -> None:
    width = 1180
    height = 430
    panel_w = 360
    top = 54
    plot_h = 260
    gap = 24
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        txt(width / 2, 28, "Layer 1 three-flow delay records", 16, weight="bold"),
    ]
    summary_by_flow = {s["flow"]: s for s in summaries}
    for idx, flow in enumerate(bounds):
        x0 = 56 + idx * (panel_w + gap)
        x1 = x0 + panel_w - 42
        y0 = top
        y1 = top + plot_h
        trace_dir = Path(summary_by_flow[flow["flow"]]["trace_dir"])
        delays = tagged_packet_delays(read_rows(trace_dir / "tagged_flow_trace.csv"))
        d_bound = safe_float(flow["D_bound"])
        d_max = max(delays) if delays else 0
        ymax = max(1.0, d_bound, d_max) * 1.12
        xmax = max(1, len(delays) - 1)
        parts.append(txt((x0 + x1) / 2, y0 - 14,
                         f"{flow['flow']} class {flow['class']} {flow['src']}->{flow['dest']}",
                         12, weight="bold"))
        parts.append(line(x0, y1, x1, y1, "#222", 1.2))
        parts.append(line(x0, y0, x0, y1, "#222", 1.2))
        for frac in (0.25, 0.5, 0.75, 1.0):
            y = y1 - plot_h * frac
            parts.append(line(x0, y, x1, y, "#ddd", 0.8))
            parts.append(txt(x0 - 7, y + 4, f"{ymax * frac:.0f}", 9, anchor="end"))
        yb = y1 - plot_h * (d_bound / ymax)
        parts.append(line(x0, yb, x1, yb, "#d62728", 1.8))
        parts.append(txt(x1 - 3, yb - 5, f"D_bound={d_bound:.0f}", 10, anchor="end"))
        prev = None
        for i, delay in enumerate(delays):
            px = x0 + (x1 - x0) * (i / xmax)
            py = y1 - plot_h * (delay / ymax)
            if prev:
                parts.append(line(prev[0], prev[1], px, py, "#1f77b4", 0.7))
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2.1" fill="none" stroke="#1f77b4" stroke-width="1"/>')
            prev = (px, py)
        s = summary_by_flow[flow["flow"]]
        ratio = s["tightness_ratio"]
        ratio_txt = f"{float(ratio):.3f}" if ratio != "" else "n/a"
        parts.append(txt((x0 + x1) / 2, y1 + 20,
                         f"max={s['D_sim_max']}, ratio={ratio_txt}, violations={s['violation_count']}",
                         10))
        parts.append(txt((x0 + x1) / 2, height - 24, "tagged packet index", 10))
    parts.append(txt(18, top + plot_h / 2, "delay cycles", 11))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def write_decomposition_svg(path: Path, bounds: list[dict[str, Any]]) -> None:
    width, height = 900, 430
    x0, y0 = 92, 54
    y1 = 340
    bar_w = 90
    group_gap = 110
    ymax = max(sum(safe_float(flow[k]) for k, _ in STAGES) for flow in bounds) * 1.12
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        txt(width / 2, 28, "Layer 1 analytical delay-bound decomposition", 16, weight="bold"),
        line(x0 - 38, y1, x0 + 3 * (bar_w + group_gap), y1, "#222", 1.2),
    ]
    for idx, flow in enumerate(bounds):
        x = x0 + idx * (bar_w + group_gap)
        top = y1
        for stage, color in STAGES:
            val = safe_float(flow[stage])
            h = (y1 - y0) * (val / ymax)
            top -= h
            parts.append(f'<rect x="{x:.1f}" y="{top:.1f}" width="{bar_w}" height="{h:.1f}" fill="{color}" stroke="white"/>')
        total = safe_float(flow["D_bound"])
        parts.append(txt(x + bar_w / 2, top - 7, f"{total:.0f}", 10))
        parts.append(txt(x + bar_w / 2, y1 + 20, flow["flow"], 12, weight="bold"))
    lx, ly = 650, 62
    for i, (stage, color) in enumerate(STAGES):
        yy = ly + i * 22
        parts.append(f'<rect x="{lx}" y="{yy}" width="12" height="12" fill="{color}"/>')
        parts.append(txt(lx + 18, yy + 10, stage, 10, anchor="start"))
    parts.append(txt(24, (y0 + y1) / 2, "delay cycles", 11))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="runs/layer1_threeflow/single_case")
    parser.add_argument("--cfg", default="ucie_l1_threeflow_case.cfg")
    parser.add_argument("--bounds", default="testchiplet/bounds/l1_threeflow_bounds.csv")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / args.cfg
    bounds_path = (repo / args.bounds).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    bounds = read_bounds(bounds_path)
    summaries: list[dict[str, Any]] = []
    for flow in bounds:
        trace_dir = out_root / str(flow["flow"])
        if not args.no_run:
            run_case(booksim, cfg, trace_dir, out_root / f"{flow['flow']}.log", flow)
        summaries.append(summarize_flow(flow, trace_dir))

    write_csv(out_root / "l1_threeflow_summary.csv", summaries)
    write_delay_record_svg(out_root / "fig_l1_threeflow_delay_record.svg", bounds, summaries)
    write_decomposition_svg(out_root / "fig_l1_threeflow_decomposition.svg", bounds)
    print(f"Wrote {out_root / 'l1_threeflow_summary.csv'}")
    print("Figures: fig_l1_threeflow_delay_record.svg, fig_l1_threeflow_decomposition.svg")


if __name__ == "__main__":
    main()
