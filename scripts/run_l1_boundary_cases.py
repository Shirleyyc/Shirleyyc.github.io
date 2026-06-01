#!/usr/bin/env python3
"""Run Layer-1 single-boundary and two-boundary three-flow validations.

This wrapper keeps the two paper arguments separate:

  1. single_boundary: clean one-stage UCIe boundary service validation.
  2. two_boundary: composition validation over two UCIe boundary stages.

It reuses run_l1_threeflow_validation.py for each case, then emits a compact
composition comparison for the two-boundary case:

  D_sim_max vs wrong single-boundary bound vs correct two-boundary bound.
"""

from __future__ import annotations

import argparse
import csv
import html
import subprocess
from pathlib import Path
from typing import Any


CASES = {
    "single_boundary": {
        "cfg": "ucie_l1_threeflow_single_boundary.cfg",
        "bounds": "testchiplet/bounds/l1_threeflow_single_boundary_bounds.csv",
    },
    "two_boundary": {
        "cfg": "ucie_l1_threeflow_two_boundary.cfg",
        "bounds": "testchiplet/bounds/l1_threeflow_two_boundary_bounds.csv",
    },
}


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return default


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def svg_text(x: float, y: float, text: object, size: int = 12,
             anchor: str = "middle", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" '
        f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
        f'{html.escape(str(text))}</text>'
    )


def svg_line(x1: float, y1: float, x2: float, y2: float,
             color: str = "#333", width: float = 1.0) -> str:
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{width}"/>')


def run_validation(repo: Path, out_root: Path, case: str, no_run: bool) -> Path:
    spec = CASES[case]
    out_dir = out_root / case
    cmd = [
        "python3",
        str(repo / "scripts" / "run_l1_threeflow_validation.py"),
        "--repo", str(repo),
        "--out-root", str(out_dir),
        "--cfg", spec["cfg"],
        "--bounds", spec["bounds"],
    ]
    if no_run:
        cmd.append("--no-run")
    subprocess.run(cmd, check=True)
    return out_dir


def write_composition_svg(path: Path, rows: list[dict[str, Any]]) -> None:
    width, height = 880, 420
    x0, y0, y1 = 92, 58, 330
    ymax = max(
        max(safe_float(r["D_sim_max"]), safe_float(r["single_boundary_bound"]),
            safe_float(r["two_boundary_bound"]))
        for r in rows
    ) * 1.18
    colors = {
        "D_sim_max": "#4c78a8",
        "single_boundary_bound": "#f58518",
        "two_boundary_bound": "#54a24b",
    }
    labels = {
        "D_sim_max": "BookSim max",
        "single_boundary_bound": "single-boundary bound",
        "two_boundary_bound": "two-boundary bound",
    }
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        svg_text(width / 2, 28, "Two-boundary composition check", 16, weight="bold"),
        svg_line(x0 - 30, y1, width - 210, y1, "#222", 1.2),
        svg_line(x0 - 30, y0, x0 - 30, y1, "#222", 1.2),
    ]
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(svg_line(x0 - 30, y, width - 210, y, "#ddd", 0.7))
        parts.append(svg_text(x0 - 38, y + 4, f"{ymax * frac:.0f}", 9, anchor="end"))

    group_w = 170
    bar_w = 36
    for i, row in enumerate(rows):
        gx = x0 + i * group_w
        for j, key in enumerate(("D_sim_max", "single_boundary_bound", "two_boundary_bound")):
            val = safe_float(row[key])
            h = (y1 - y0) * val / ymax
            x = gx + j * (bar_w + 6)
            y = y1 - h
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w}" height="{h:.1f}" '
                f'fill="{colors[key]}"/>'
            )
            parts.append(svg_text(x + bar_w / 2, y - 5, f"{val:.0f}", 9))
        parts.append(svg_text(gx + 1.5 * (bar_w + 6), y1 + 20, row["flow"], 12, weight="bold"))
        parts.append(svg_text(gx + 1.5 * (bar_w + 6), y1 + 36,
                              f"viol={row['two_boundary_violation_count']}", 9))

    lx, ly = width - 190, 72
    for i, key in enumerate(("D_sim_max", "single_boundary_bound", "two_boundary_bound")):
        yy = ly + i * 24
        parts.append(f'<rect x="{lx}" y="{yy}" width="12" height="12" fill="{colors[key]}"/>')
        parts.append(svg_text(lx + 18, yy + 10, labels[key], 10, anchor="start"))
    parts.append(svg_text(28, (y0 + y1) / 2, "delay cycles", 11))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="runs/layer1_threeflow")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    case_dirs = {
        case: run_validation(repo, out_root, case, args.no_run)
        for case in ("single_boundary", "two_boundary")
    }

    single_summary = {
        row["flow"]: row
        for row in read_rows(case_dirs["single_boundary"] / "l1_threeflow_summary.csv")
    }
    two_summary = read_rows(case_dirs["two_boundary"] / "l1_threeflow_summary.csv")

    combined: list[dict[str, Any]] = []
    for row in two_summary:
        flow = row["flow"]
        single_bound = safe_float(single_summary.get(flow, {}).get("D_bound", "0"))
        two_bound = safe_float(row.get("D_bound", "0"))
        d_sim = safe_float(row.get("D_sim_max", "0"))
        combined.append({
            "flow": flow,
            "class": row.get("class", ""),
            "two_boundary_src": row.get("src", ""),
            "two_boundary_dest": row.get("dest", ""),
            "D_sim_max": d_sim,
            "single_boundary_bound": single_bound,
            "single_boundary_violation_if_misapplied": int(d_sim > single_bound),
            "two_boundary_bound": two_bound,
            "two_boundary_tightness_ratio": (d_sim / two_bound) if two_bound > 0 else "",
            "two_boundary_violation_count": row.get("violation_count", ""),
            "two_boundary_tagged_packet_count": row.get("tagged_packet_count", ""),
        })

    write_csv(out_root / "l1_boundary_cases_summary.csv", combined)
    write_composition_svg(out_root / "fig_l1_two_boundary_composition.svg", combined)
    print(f"Wrote {out_root / 'l1_boundary_cases_summary.csv'}")
    print("Figures under:")
    print(f"  {case_dirs['single_boundary']}")
    print(f"  {case_dirs['two_boundary']}")
    print(f"  {out_root / 'fig_l1_two_boundary_composition.svg'}")


if __name__ == "__main__":
    main()
