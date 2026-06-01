#!/usr/bin/env python3
"""DAC local UCIe boundary service tightness microbenchmarks.

This script is intentionally lightweight: it runs a small set of existing
configs with overrides and summarizes the largest observed delay component for
packetization, strict-priority scheduler contention, and RXQ release.
"""

from __future__ import annotations

import argparse
import csv
import html
import subprocess
from pathlib import Path
from typing import Any


CASES: dict[str, dict[str, Any]] = {
    "packet_sparse_timeout": {
        "cfg": "ucie_trace_sparse_timeout.cfg",
        "component": "packetization_delay",
        "overrides": {
            "ucie_trace_enable": "1",
            "ucie_flit_payload": "8",
            "ucie_pack_size": "8",
            "ucie_pack_timeout": "4",
        },
    },
    "packet_full_payload": {
        "cfg": "ucie_ready_gate_correctness.cfg",
        "component": "packetization_delay",
        "overrides": {
            "ucie_flit_payload": "4",
            "ucie_pack_size": "4",
            "ucie_pack_timeout": "64",
            "ucie_ready_feedback_delay": "0",
            "ucie_unpack_delay_by_class": "{1,1}",
        },
    },
    "scheduler_hp_burst": {
        "cfg": "ucie_e2e_tightness_adversarial_tx.cfg",
        "component": "scheduler_delay",
        "overrides": {},
    },
    "rxq_release_slow": {
        "cfg": "ucie_e2e_tightness_adversarial_full.cfg",
        "component": "rxq_release_delay",
        "overrides": {"ucie_unpack_delay_by_class": "{1,32}"},
    },
}


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def read_bounds(path: Path | None) -> dict[str, float]:
    if path is None or not path.exists():
        return {}
    out: dict[str, float] = {}
    for row in read_rows(path):
        key = row.get("experiment", "") or row.get("scenario", "")
        if not key:
            continue
        for col in ("bound", "D_bound", "component_bound"):
            try:
                out[key] = float(row.get(col, ""))
                break
            except ValueError:
                pass
    return out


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


def run_case(booksim: Path, cfg: Path, out_dir: Path, log_path: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1"]
    cmd.extend(f"{key}={value}" for key, value in overrides.items())
    with log_path.open("w") as log:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=log, stderr=subprocess.STDOUT)


def max_component(trace_dir: Path, component: str) -> int:
    candidates: list[int] = []
    for csv_name in ("tagged_flow_trace.csv", "per_packet_trace.csv"):
        for row in read_rows(trace_dir / csv_name):
            value = safe_int(row.get(component, ""), -1)
            if value >= 0:
                candidates.append(value)
    return max(candidates) if candidates else -1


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
    width, height = 920, 430
    x0, x1 = 82, 880
    y0, y1 = 54, 340
    ymax = max([1.0] + [safe_float(r["observed_max_delay"]) for r in rows] +
               [safe_float(r["component_bound"]) for r in rows]) * 1.15
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        txt(width / 2, 28, "Local UCIe boundary service tightness", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    group_w = (x1 - x0) / max(1, len(rows))
    bar_w = min(44, group_w * 0.25)
    for i, row in enumerate(rows):
        cx = x0 + group_w * (i + 0.5)
        obs = max(0.0, safe_float(row["observed_max_delay"]))
        bound = max(0.0, safe_float(row["component_bound"]))
        for x, val, color in ((cx - bar_w * 0.65, obs, "#1f77b4"),
                              (cx + bar_w * 0.65, bound, "#d95f02")):
            h = (y1 - y0) * (val / ymax)
            parts.append(f'<rect x="{x - bar_w / 2:.1f}" y="{y1 - h:.1f}" width="{bar_w:.1f}" height="{h:.1f}" fill="{color}"/>')
            parts.append(txt(x, y1 - h - 5, f"{val:.0f}", 10))
        parts.append(txt(cx, y1 + 18, row["experiment"], 10))
    parts.append(f'<rect x="{x1 - 166}" y="52" width="148" height="44" fill="white" stroke="#ccc"/>')
    parts.append(f'<rect x="{x1 - 156}" y="64" width="12" height="12" fill="#1f77b4"/>')
    parts.append(txt(x1 - 136, 74, "observed max", 11, anchor="start"))
    parts.append(f'<rect x="{x1 - 156}" y="80" width="12" height="12" fill="#d95f02"/>')
    parts.append(txt(x1 - 136, 90, "component bound", 11, anchor="start"))
    parts.append(txt((x0 + x1) / 2, height - 20, "microbenchmark", 12))
    parts.append(txt(24, (y0 + y1) / 2, "delay cycles", 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_local_service_tightness")
    parser.add_argument("--bound-csv", default="")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    booksim = repo / "src" / "booksim"
    cfg_dir = repo / "testchiplet" / "configs"
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    bounds = read_bounds(Path(args.bound_csv) if args.bound_csv else None)

    rows: list[dict[str, Any]] = []
    for name, case in CASES.items():
        trace_dir = out_root / name
        if not args.no_run:
            run_case(booksim, cfg_dir / str(case["cfg"]), trace_dir,
                     out_root / f"{name}.log", dict(case["overrides"]))
        observed = max_component(trace_dir, str(case["component"]))
        bound = bounds.get(name, -1.0)
        rows.append({
            "experiment": name,
            "component": case["component"],
            "observed_max_delay": observed,
            "component_bound": bound,
            "tightness_ratio": (observed / bound) if bound > 0 and observed >= 0 else "",
            "violation": int(bound >= 0 and observed > bound),
            "trace_dir": str(trace_dir),
        })

    write_csv(out_root / "local_service_tightness_summary.csv", rows)
    write_svg(out_root / "fig_local_service_tightness.svg", rows)
    print(f"Wrote {out_root / 'local_service_tightness_summary.csv'}")
    print("Figure: fig_local_service_tightness.svg")


if __name__ == "__main__":
    main()
