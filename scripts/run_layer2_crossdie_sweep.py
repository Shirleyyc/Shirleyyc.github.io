#!/usr/bin/env python3
"""Layer 2 cross-die parameter sweep.

This script implements the user's Layer-2 experiment table:

  L2.A ucie_lane_width sweep
  L2.B cross-die boundary-hop sweep
  L2.C ucie_rx_buffer_size sweep
  L2.D HP injection-share sweep

The experiment keeps a medium-load three-flow setup and uses the BE flow as
the tagged flow. Each point reports D_sim,max, D_bound, tightness ratio, and
the delay-source breakdown of the maximum-delay tagged packet.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import subprocess
from pathlib import Path
from typing import Any


FLOWS = {
    "f1": {"cl": 0, "sigma": 4.0, "src1": 0, "dst1": 7,  "src2": 0, "dst2": 15},
    "f2": {"cl": 1, "sigma": 2.0, "src1": 2, "dst1": 5,  "src2": 2, "dst2": 13},
    "f3": {"cl": 2, "sigma": 1.0, "src1": 3, "dst1": 4,  "src2": 3, "dst2": 12},
}

DEFAULT_RHO = {"f1": 0.20, "f2": 0.15, "f3": 0.05}
DEFAULT_ONOFF = {"f1": (0.050, 0.200), "f2": (0.075, 0.425)}


POINTS = {
    "L2A_lane_width": [
        {"label": "0.25", "lane": 0.25},
        {"label": "0.5",  "lane": 0.5},
        {"label": "1",    "lane": 1.0},
        {"label": "2",    "lane": 2.0},
        {"label": "4",    "lane": 4.0},
        {"label": "8",    "lane": 8.0},
    ],
    "L2B_boundary_hops": [
        {"label": "1hop_C0_C1", "boundary_hops": 1},
        {"label": "2hop_C0_C3", "boundary_hops": 2},
    ],
    "L2C_rxq_capacity": [
        {"label": "C8",  "rxq_capacity": 8},
        {"label": "C16", "rxq_capacity": 16},
        {"label": "C32", "rxq_capacity": 32},
        {"label": "C64", "rxq_capacity": 64},
    ],
    "L2D_hp_share": [
        {"label": "hp0.1", "hp_total": 0.10},
        {"label": "hp0.3", "hp_total": 0.30},
        {"label": "hp0.5", "hp_total": 0.50},
        {"label": "hp0.7", "hp_total": 0.70},
        {"label": "hp0.9", "hp_total": 0.90},
    ],
}


def safe_int(value: object, default: int = -1) -> int:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return default


def safe_float(value: object, default: float = 0.0) -> float:
    try:
        v = float(str(value))
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def replace_line(text: str, prefix: str, new_line: str) -> str:
    out: list[str] = []
    done = False
    for line in text.splitlines():
        if line.strip().startswith(prefix):
            out.append(new_line)
            done = True
        else:
            out.append(line)
    if not done:
        out.append(new_line)
    return "\n".join(out) + "\n"


def onoff_for_rho(rho: float) -> tuple[float, float]:
    """Use a stable synthetic on-off pair with alpha/(alpha+beta)=rho."""
    beta = 0.20
    alpha = max(0.001, min(0.95, rho * beta / max(1e-9, 1.0 - rho)))
    return alpha, beta


def point_rhos(point: dict[str, Any]) -> dict[str, float]:
    rho = dict(DEFAULT_RHO)
    if "hp_total" in point:
        total = float(point["hp_total"])
        rho["f1"] = total * 4.0 / 7.0
        rho["f2"] = total * 3.0 / 7.0
    return rho


def render_cfg(template: str, family: str, point: dict[str, Any]) -> tuple[str, dict[str, float], int]:
    rho = point_rhos(point)
    a1, b1 = onoff_for_rho(rho["f1"]) if "hp_total" in point else DEFAULT_ONOFF["f1"]
    a2, b2 = onoff_for_rho(rho["f2"]) if "hp_total" in point else DEFAULT_ONOFF["f2"]
    hops = int(point.get("boundary_hops", 1))
    dst_key = "dst1" if hops == 1 else "dst2"
    cfg = template
    cfg = replace_line(cfg, "traffic =",
                       "traffic = {fixed_pair({%d,%d}),fixed_pair({%d,%d}),fixed_pair({%d,%d})};" %
                       (FLOWS["f1"]["src1"], FLOWS["f1"][dst_key],
                        FLOWS["f2"]["src1"], FLOWS["f2"][dst_key],
                        FLOWS["f3"]["src1"], FLOWS["f3"][dst_key]))
    cfg = replace_line(cfg, "injection_process =",
                       f"injection_process = {{single_source_on_off(0,{a1:.4f},{b1:.4f},1.0),single_source_on_off(2,{a2:.4f},{b2:.4f},1.0),single_source(3)}};")
    cfg = replace_line(cfg, "injection_rate =", f"injection_rate = {{1.0,1.0,{rho['f3']:.4f}}};")
    cfg = replace_line(cfg, "ucie_tagged_flow_dest =", f"ucie_tagged_flow_dest = {FLOWS['f3'][dst_key]};")
    cfg = replace_line(cfg, "ucie_tightness_scenario =", f"ucie_tightness_scenario = {family}_{point['label']};")
    cfg = replace_line(cfg, "ucie_trace_dir =", f"ucie_trace_dir = layer2_{family}_{point['label']};")
    if "lane" in point:
        cfg = replace_line(cfg, "ucie_lane_width =", f"ucie_lane_width = {point['lane']};")
        cfg = replace_line(cfg, "ucie_serdes_ratio =", "ucie_serdes_ratio = 4;")
    if "rxq_capacity" in point:
        c = int(point["rxq_capacity"])
        h = max(1, int(0.75 * c))
        l = max(0, int(0.25 * c))
        cfg = replace_line(cfg, "ucie_rx_buffer_size =", f"ucie_rx_buffer_size = {c};")
        cfg = replace_line(cfg, "ucie_rxq_high_watermark =", f"ucie_rxq_high_watermark = {h};")
        cfg = replace_line(cfg, "ucie_rxq_low_watermark =", f"ucie_rxq_low_watermark = {l};")
    return cfg, rho, hops


def scheduler_delay(flow: str, rho: dict[str, float], r_phy: float,
                    t_phy: float = 5.0, b_np: float = 1.0) -> tuple[float, float]:
    cl = int(FLOWS[flow]["cl"])
    sigma_hp = sum(float(FLOWS[f"f{i+1}"]["sigma"]) for i in range(cl))
    rho_hp = sum(rho[f"f{i+1}"] for i in range(cl))
    r_sch = max(1e-9, r_phy - rho_hp)
    return r_sch, (r_phy * t_phy + sigma_hp + b_np) / r_sch


def boundary_bound(rho: dict[str, float], point: dict[str, Any],
                   *, flow: str = "f3") -> tuple[float, dict[str, float]]:
    lane = float(point.get("lane", 1.0))
    r_phy = lane
    if r_phy <= 0:
        r_phy = 1e-9
    c = int(point.get("rxq_capacity", 16))
    h = max(1, int(0.75 * c))
    l = max(0, int(0.25 * c))
    r_sch, t_sch = scheduler_delay(flow, rho, r_phy)
    t_pkt = 5.0
    t_rxfe = 1.0
    t_unp = 4.0
    t_rel = t_unp + 1.0
    r_rel = min(1.0 / t_unp, 0.8)
    r_open = min(r_sch, r_phy)
    delta_ov = r_open * (8.0 + 8.0) + 1.0
    t_gate = (h + delta_ov - l) / r_rel + 8.0
    sigma_inh = float(FLOWS[flow]["sigma"]) + rho[flow] * 11.0
    r_cd = min(r_open, r_rel)
    burst = sigma_inh / max(1e-9, r_cd)
    total = t_pkt + t_sch + t_rxfe + t_rel + t_gate + burst
    return total, {
        "T_pkt": t_pkt, "T_sch": t_sch, "T_rxfe": t_rxfe,
        "T_rel": t_rel, "T_gate": t_gate, "T_burst": burst,
        "R_cd": r_cd, "delta_ov": delta_ov,
    }


def full_bound(rho: dict[str, float], point: dict[str, Any], hops: int) -> tuple[float, dict[str, float]]:
    b, parts = boundary_bound(rho, point)
    if hops == 1:
        t_src, t_dest, t_transit = 12.0, 14.0, 0.0
        total = t_src + b + t_dest
    else:
        t_src, t_dest, t_transit = 12.0, 16.0, 24.0
        total = t_src + b + t_transit + b + t_dest
    out = dict(parts)
    out.update({"T_src": t_src, "T_dest": t_dest, "T_transit": t_transit,
                "D_boundary": b, "boundary_hops": hops})
    return total, out


def run_case(booksim: Path, cfg: Path, out_dir: Path, log: Path, bound: float) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name,
           f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1",
           f"ucie_e2e_bound_cycles={int(round(bound))}"]
    with log.open("w") as f:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=f, stderr=subprocess.STDOUT)


def max_delay_row(trace_dir: Path) -> dict[str, str]:
    rows = read_rows(trace_dir / "tagged_flow_trace.csv")
    complete = [r for r in rows if safe_int(r.get("end_to_end_delay", "")) >= 0]
    if not complete:
        return {}
    return max(complete, key=lambda r: safe_int(r.get("end_to_end_delay", "")))


def metric_map(trace_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in read_rows(trace_dir / "summary_metrics.csv"):
        if "metric" in r:
            out[r.get("metric", "")] = r.get("value", "")
    return out


def svg_text(x: float, y: float, text: object, size: int = 11,
             anchor: str = "middle", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,sans-serif" '
            f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
            f'{html.escape(str(text))}</text>')


def write_svg(path: Path, rows: list[dict[str, Any]]) -> None:
    width, height = 1120, 760
    panels = [("L2A_lane_width", "L2.A lane width"),
              ("L2B_boundary_hops", "L2.B boundary hops"),
              ("L2C_rxq_capacity", "L2.C RXQ capacity"),
              ("L2D_hp_share", "L2.D HP share")]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             svg_text(width / 2, 28, "Layer 2 cross-die parameter sweep", 16, weight="bold")]
    for pi, (family, title) in enumerate(panels):
        data = [r for r in rows if r["family"] == family]
        if not data:
            continue
        col = pi % 2
        row = pi // 2
        x0 = 78 + col * 540
        y0 = 62 + row * 330
        x1 = x0 + 430
        y1 = y0 + 240
        ymax = max([1.0] + [safe_float(r["D_bound"]) for r in data] +
                   [safe_float(r["D_sim_max"]) for r in data]) * 1.15
        parts.append(svg_text((x0 + x1) / 2, y0 - 12, title, 13, weight="bold"))
        parts.append(f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222"/>')
        parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222"/>')
        bw = min(28, (x1 - x0) / max(1, len(data)) / 3)
        for i, r in enumerate(data):
            cx = x0 + (x1 - x0) * (i + 0.5) / len(data)
            for off, key, color in ((-bw/2, "D_sim_max", "#4c78a8"),
                                    (bw/2, "D_bound", "#f58518")):
                val = safe_float(r[key])
                h = (y1 - y0) * val / ymax
                parts.append(f'<rect x="{cx+off-bw/2:.1f}" y="{y1-h:.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{color}"/>')
            parts.append(svg_text(cx, y1 + 14, r["label"], 8))
        parts.append(svg_text(x0 - 8, y0 + 4, f"{ymax:.0f}", 8, anchor="end"))
        parts.append(svg_text(x0 - 8, y1 + 4, "0", 8, anchor="end"))
    parts.append('<rect x="860" y="38" width="12" height="12" fill="#4c78a8"/>')
    parts.append(svg_text(878, 49, "D_sim,max", 10, anchor="start"))
    parts.append('<rect x="960" y="38" width="12" height="12" fill="#f58518"/>')
    parts.append(svg_text(978, 49, "D_bound", 10, anchor="start"))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_layer2_crossdie_sweep")
    parser.add_argument("--families", default=",".join(POINTS.keys()))
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    cfg_dir = repo / "testchiplet/configs"
    template = (cfg_dir / "ucie_l1_threeflow_single_boundary.cfg").read_text()
    booksim = repo / "src/booksim"
    selected = [x.strip() for x in args.families.split(",") if x.strip()]
    rows: list[dict[str, Any]] = []

    for family in selected:
        for point in POINTS[family]:
            cfg_text, rho, hops = render_cfg(template, family, point)
            d_bound, parts = full_bound(rho, point, hops)
            slug = f"{family}_{point['label']}".replace(".", "p").replace(">", "_").replace("/", "_")
            cfg_path = cfg_dir / f"ucie_{slug}.cfg"
            cfg_path.write_text(cfg_text)
            trace_dir = out_root / slug
            if not args.no_run:
                run_case(booksim, cfg_path, trace_dir, out_root / f"{slug}.log", d_bound)
            maxrow = max_delay_row(trace_dir)
            metrics = metric_map(trace_dir)
            d_sim = safe_int(maxrow.get("end_to_end_delay", ""), -1)
            rows.append({
                "family": family,
                "label": point["label"],
                "boundary_hops": hops,
                "D_bound": round(d_bound, 4),
                "D_sim_max": d_sim,
                "tightness_ratio": (d_sim / d_bound) if d_sim >= 0 and d_bound > 0 else "",
                "violation": int(d_sim > d_bound) if d_sim >= 0 else "",
                "source_noc_delay": maxrow.get("source_noc_delay", ""),
                "packetization_delay": maxrow.get("packetization_delay", ""),
                "scheduler_delay": maxrow.get("scheduler_delay", ""),
                "link_rx_front_delay": maxrow.get("link_rx_front_delay", ""),
                "rxq_release_delay": maxrow.get("rxq_release_delay", ""),
                "destination_noc_delay": maxrow.get("destination_noc_delay", ""),
                "T_src": parts["T_src"],
                "T_pkt": parts["T_pkt"],
                "T_sch": round(parts["T_sch"], 4),
                "T_rxfe": parts["T_rxfe"],
                "T_rel": parts["T_rel"],
                "T_gate": round(parts["T_gate"], 4),
                "T_burst": round(parts["T_burst"], 4),
                "T_dest": parts["T_dest"],
                "R_cd": round(parts["R_cd"], 4),
                "delta_ov": round(parts["delta_ov"], 4),
                "max_rxq_occupancy": metrics.get("max_rxq_occupancy", ""),
                "max_overshoot_after_ready_off": metrics.get("max_overshoot_after_ready_off", ""),
                "hol_blocking_event_count": metrics.get("hol_blocking_event_count", ""),
                "trace_dir": str(trace_dir),
            })

    write_csv(out_root / "layer2_crossdie_sweep_summary.csv", rows)
    write_svg(out_root / "fig_layer2_crossdie_sweep.svg", rows)
    print(f"Wrote {out_root / 'layer2_crossdie_sweep_summary.csv'}")
    print(f"Wrote {out_root / 'fig_layer2_crossdie_sweep.svg'}")
    for r in rows:
        ratio = r["tightness_ratio"]
        ratio_s = f"{ratio:.3f}" if isinstance(ratio, float) else str(ratio)
        print(f"{r['family']:<22s} {r['label']:<12s} D_sim={r['D_sim_max']:<5} D_bound={r['D_bound']:<9.1f} ratio={ratio_s}")


if __name__ == "__main__":
    main()
