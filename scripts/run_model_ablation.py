#!/usr/bin/env python3
"""DAC model-ablation experiment for the UCIe boundary model."""

from __future__ import annotations

import argparse
import csv
import html
import subprocess
from pathlib import Path
from typing import Any


MODES = ("link_only", "packetization", "scheduler", "rx_release", "ready_gated", "full")
STAGES = (
    ("source_noc", "source_noc_delay"),
    ("packetization", "packetization_delay"),
    ("scheduler", "scheduler_delay"),
    ("link_rx_front", "link_rx_front_delay"),
    ("rxq_release", "rxq_release_delay"),
    ("destination_noc", "destination_noc_delay"),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def safe_int(value: str, default: int = -1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def read_bounds(path: Path | None) -> dict[str, float]:
    if path is None or not path.exists():
        return {}
    bounds: dict[str, float] = {}
    for row in read_rows(path):
        mode = row.get("mode", "") or row.get("scenario", "")
        if not mode:
            continue
        for col in ("D_bound", "total_bound", "bound"):
            try:
                bounds[mode] = float(row.get(col, ""))
                break
            except ValueError:
                pass
    return bounds


def run_case(booksim: Path, cfg: Path, out_dir: Path, log_path: Path,
             mode: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(booksim),
        cfg.name,
        f"ucie_trace_dir={out_dir}",
        "ucie_trace_enable=1",
        f"ucie_experiment_mode={mode}",
    ]
    with log_path.open("w") as log:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=log, stderr=subprocess.STDOUT)


def summarize_trace(mode: str, trace_dir: Path, d_bound: float) -> dict[str, Any]:
    rows = read_rows(trace_dir / "tagged_flow_trace.csv")
    by_pid: dict[int, dict[str, int]] = {}
    for row in rows:
        pid = safe_int(row.get("pid", ""), -1)
        if pid < 0:
            continue
        rec = by_pid.setdefault(pid, {})
        for _, col in STAGES:
            val = safe_int(row.get(col, ""), -1)
            if val >= 0:
                rec[col] = val
        e2e = safe_int(row.get("end_to_end_delay", ""), -1)
        if e2e >= 0:
            rec["end_to_end_delay"] = e2e

    out: dict[str, Any] = {
        "mode": mode,
        "D_bound": d_bound,
        "D_sim_max": -1,
        "tightness_ratio": "",
        "violation_count": 0,
        "tagged_packet_count": 0,
        "trace_dir": str(trace_dir),
    }
    e2es = [rec["end_to_end_delay"] for rec in by_pid.values() if "end_to_end_delay" in rec]
    if e2es:
        out["D_sim_max"] = max(e2es)
        out["tagged_packet_count"] = len(e2es)
        if d_bound > 0:
            out["tightness_ratio"] = max(e2es) / d_bound
            out["violation_count"] = sum(1 for v in e2es if v > d_bound)
    for name, col in STAGES:
        vals = [rec[col] for rec in by_pid.values() if col in rec]
        out[f"max_{name}_delay"] = max(vals) if vals else -1
    return out


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def txt(x: float, y: float, text: object, size: int = 12,
        anchor: str = "middle", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" '
        f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
        f'{html.escape(str(text))}</text>'
    )


def write_svg(path: Path, rows: list[dict[str, Any]]) -> None:
    labels = ["src NoC", "packet", "sched", "link/RX", "RXQ", "dst NoC"]
    cols = [f"max_{name}_delay" for name, _ in STAGES]
    colors = ["#4c78a8", "#f58518", "#54a24b", "#72b7b2", "#b279a2", "#e45756"]
    width, height = 980, 440
    x0, y0 = 70, 58
    x1, y1 = 910, 346
    ymax = max([1.0] + [sum(max(0.0, safe_float(r.get(c))) for c in cols) for r in rows]) * 1.12
    bar_w = min(78, (x1 - x0) / max(1, len(rows)) * 0.56)
    group_w = (x1 - x0) / max(1, len(rows))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        txt(width / 2, 28, "Model ablation: tagged-flow delay decomposition", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    for i, row in enumerate(rows):
        x = x0 + group_w * (i + 0.5) - bar_w / 2
        top = y1
        for c, color in zip(cols, colors):
            val = max(0.0, safe_float(row.get(c)))
            h = (y1 - y0) * (val / ymax)
            top -= h
            parts.append(f'<rect x="{x:.1f}" y="{top:.1f}" width="{bar_w:.1f}" height="{h:.1f}" fill="{color}" stroke="white"/>')
        total = sum(max(0.0, safe_float(row.get(c))) for c in cols)
        parts.append(txt(x + bar_w / 2, top - 6, f"{total:.0f}", 10))
        parts.append(txt(x + bar_w / 2, y1 + 18, row["mode"], 10))
    lx, ly = 746, 58
    for i, (label, color) in enumerate(zip(labels, colors)):
        yy = ly + i * 22
        parts.append(f'<rect x="{lx}" y="{yy}" width="12" height="12" fill="{color}"/>')
        parts.append(txt(lx + 18, yy + 10, label, 10, anchor="start"))
    parts.append(txt((x0 + x1) / 2, height - 22, "ablation mode", 12))
    parts.append(txt(22, (y0 + y1) / 2, "delay cycles", 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_model_ablation")
    parser.add_argument("--cfg", default="ucie_e2e_tightness_adversarial_tx.cfg")
    parser.add_argument("--bound-csv", default="")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / args.cfg
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    bounds = read_bounds(Path(args.bound_csv) if args.bound_csv else None)

    rows: list[dict[str, Any]] = []
    for mode in MODES:
        trace_dir = out_root / mode
        if not args.no_run:
            run_case(booksim, cfg, trace_dir, out_root / f"{mode}.log", mode)
        rows.append(summarize_trace(mode, trace_dir, bounds.get(mode, -1.0)))

    write_csv(out_root / "model_ablation_summary.csv", rows)
    write_svg(out_root / "fig_model_ablation_decomposition.svg", rows)
    print(f"Wrote {out_root / 'model_ablation_summary.csv'}")
    print("Figure: fig_model_ablation_decomposition.svg")


if __name__ == "__main__":
    main()
