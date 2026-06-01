#!/usr/bin/env python3
"""Run a small Layer-1 configuration sweep and report delay sources.

The goal is not a broad design-space sweep. It tries a few controlled
variants of the single-boundary three-flow case so we can decide which one
is suitable for the paper's main figure:

  base:          clean safety/composition baseline
  hp55_mid:      moderate HP aggregate load
  hp70_high:     high HP aggregate load
  release_slow:  slower BE-side release
  feedback_long: longer ready feedback delay
  rxq_tight:     smaller RXQ/high-watermark slack
"""

from __future__ import annotations

import argparse
import csv
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any


FLOW_SPECS = (
    {"flow": "f1", "cl": 0, "src": 0, "dest": 7, "sigma": 4.0},
    {"flow": "f2", "cl": 1, "src": 2, "dest": 5, "sigma": 2.0},
    {"flow": "f3", "cl": 2, "src": 3, "dest": 4, "sigma": 1.0},
)

T_SRC = {"f1": 20.0, "f2": 16.0, "f3": 12.0}
T_DEST = {"f1": 16.0, "f2": 18.0, "f3": 14.0}

VARIANTS = {
    "base": {
        "rho": {"f1": 0.20, "f2": 0.15, "f3": 0.05},
        "onoff": {"f1": (0.050, 0.200), "f2": (0.075, 0.425)},
        "unpack": (1, 2, 4), "rxq": (16, 12, 4), "tfb": 8, "tpipe": 8,
    },
    "hp55_mid": {
        "rho": {"f1": 0.30, "f2": 0.25, "f3": 0.05},
        "onoff": {"f1": (0.075, 0.175), "f2": (0.075, 0.225)},
        "unpack": (1, 2, 4), "rxq": (16, 12, 4), "tfb": 8, "tpipe": 8,
    },
    "hp70_high": {
        "rho": {"f1": 0.40, "f2": 0.30, "f3": 0.05},
        "onoff": {"f1": (0.100, 0.150), "f2": (0.150, 0.350)},
        "unpack": (1, 2, 4), "rxq": (16, 12, 4), "tfb": 8, "tpipe": 8,
    },
    "release_slow": {
        "rho": {"f1": 0.20, "f2": 0.15, "f3": 0.05},
        "onoff": {"f1": (0.050, 0.200), "f2": (0.075, 0.425)},
        "unpack": (1, 4, 8), "rxq": (16, 12, 4), "tfb": 8, "tpipe": 8,
    },
    "feedback_long": {
        "rho": {"f1": 0.20, "f2": 0.15, "f3": 0.05},
        "onoff": {"f1": (0.050, 0.200), "f2": (0.075, 0.425)},
        "unpack": (1, 2, 4), "rxq": (16, 12, 4), "tfb": 16, "tpipe": 8,
    },
    "rxq_tight": {
        "rho": {"f1": 0.20, "f2": 0.15, "f3": 0.05},
        "onoff": {"f1": (0.050, 0.200), "f2": (0.075, 0.425)},
        "unpack": (1, 4, 8), "rxq": (8, 6, 2), "tfb": 16, "tpipe": 8,
    },
    "be_rxq_pressure": {
        "rho": {"f1": 0.20, "f2": 0.15, "f3": 0.20},
        "onoff": {"f1": (0.050, 0.200), "f2": (0.075, 0.425)},
        "f3_rate": 0.20,
        "unpack": (1, 4, 8), "rxq": (8, 6, 2), "tfb": 16, "tpipe": 8,
    },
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


def scheduler_delay(flow: str, rho: dict[str, float], *, r_phy: float = 1.0,
                    t_phy: float = 5.0, b_np: float = 1.0) -> float:
    idx = int(flow[1]) - 1
    higher = [f"f{i+1}" for i in range(idx)]
    sigma_hp = sum(FLOW_SPECS[i]["sigma"] for i in range(idx))
    rho_hp = sum(rho[h] for h in higher)
    return (r_phy * t_phy + sigma_hp + b_np) / max(1e-9, r_phy - rho_hp)


def compute_bounds(variant: dict[str, Any]) -> list[dict[str, Any]]:
    rho = variant["rho"]
    unpack = variant["unpack"]
    _, h, l = variant["rxq"]
    tfb = float(variant["tfb"])
    tpipe = float(variant["tpipe"])
    rows: list[dict[str, Any]] = []
    for fs in FLOW_SPECS:
        flow = fs["flow"]
        cl = int(fs["cl"])
        t_pkt = 5.0
        t_sch = scheduler_delay(flow, rho)
        t_rxfe = 1.0
        t_unp = float(unpack[cl])
        r_rel = min(1.0 / t_unp, 0.8)
        t_rel = t_unp + 1.0
        rho_hp = sum(rho[f"f{i+1}"] for i in range(cl))
        r_open = max(1e-9, 1.0 - rho_hp)
        delta_ov = r_open * (tfb + tpipe) + 1.0
        if cl == 0:
            t_gate = tfb
        else:
            t_gate = (h + delta_ov - l) / r_rel + tfb
        sigma_inh = float(fs["sigma"]) + rho[flow] * 11.0
        r_cd = min(r_open, r_rel)
        burst = sigma_inh / max(1e-9, r_cd)
        d = T_SRC[flow] + t_pkt + t_sch + t_rxfe + t_rel + t_gate + burst + T_DEST[flow]
        rows.append({
            "flow": flow, "class": cl, "src": fs["src"], "dest": fs["dest"],
            "T_src": round(T_SRC[flow], 4), "T_pkt": round(t_pkt, 4),
            "T_sch": round(t_sch, 4), "T_rxfe": round(t_rxfe, 4),
            "T_rel": round(t_rel, 4), "T_gate": round(t_gate, 4),
            "burst_term": round(burst, 4), "T_dest": round(T_DEST[flow], 4),
            "D_bound": int(round(d)),
        })
    return rows


def render_cfg(template: str, name: str, variant: dict[str, Any]) -> str:
    a1, b1 = variant["onoff"]["f1"]
    a2, b2 = variant["onoff"]["f2"]
    c, h, l = variant["rxq"]
    u0, u1, u2 = variant["unpack"]
    cfg = template
    cfg = replace_line(cfg, "injection_process =",
                       f"injection_process = {{single_source_on_off(0,{a1:.3f},{b1:.3f},1.0),single_source_on_off(2,{a2:.3f},{b2:.3f},1.0),single_source(3)}};")
    f3_rate = safe_float(variant.get("f3_rate", 0.05), 0.05)
    cfg = replace_line(cfg, "injection_rate =", f"injection_rate = {{1.0,1.0,{f3_rate:.3f}}};")
    cfg = replace_line(cfg, "ucie_rx_buffer_size =", f"ucie_rx_buffer_size = {c};")
    cfg = replace_line(cfg, "ucie_rxq_high_watermark =", f"ucie_rxq_high_watermark = {h};")
    cfg = replace_line(cfg, "ucie_rxq_low_watermark =", f"ucie_rxq_low_watermark = {l};")
    cfg = replace_line(cfg, "ucie_ready_feedback_delay =", f"ucie_ready_feedback_delay = {variant['tfb']};")
    cfg = replace_line(cfg, "ucie_unpack_delay_by_class =", f"ucie_unpack_delay_by_class = {{{u0},{u1},{u2}}};")
    cfg = replace_line(cfg, "ucie_tightness_scenario =", f"ucie_tightness_scenario = l1_sweep_{name};")
    cfg = replace_line(cfg, "ucie_trace_dir =", f"ucie_trace_dir = ucie_l1_sweep_{name};")
    return cfg


def replace_line(text: str, prefix: str, new_line: str) -> str:
    out = []
    replaced = False
    for line in text.splitlines():
        if line.strip().startswith(prefix):
            out.append(new_line)
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(new_line)
    return "\n".join(out) + "\n"


def run_variant(repo: Path, work_cfg_dir: Path, out_root: Path, name: str,
                variant: dict[str, Any]) -> None:
    template = (repo / "testchiplet/configs/ucie_l1_threeflow_single_boundary.cfg").read_text()
    cfg_path = work_cfg_dir / f"ucie_l1_sweep_{name}.cfg"
    bounds_path = out_root / f"{name}_bounds.csv"
    cfg_path.write_text(render_cfg(template, name, variant))
    write_csv(bounds_path, compute_bounds(variant))
    subprocess.run([
        "python3", str(repo / "scripts/run_l1_threeflow_validation.py"),
        "--repo", str(repo),
        "--out-root", str(out_root / name),
        "--cfg", cfg_path.name,
        "--bounds", str(bounds_path),
    ], check=True)


def summarize_variant(root: Path, name: str) -> list[dict[str, Any]]:
    summary = {r["flow"]: r for r in read_rows(root / name / "l1_threeflow_summary.csv")}
    rows: list[dict[str, Any]] = []
    for flow in ("f1", "f2", "f3"):
        trace = read_rows(root / name / flow / "tagged_flow_trace.csv")
        if not trace:
            continue
        max_row = max(trace, key=lambda r: safe_int(r.get("end_to_end_delay")))
        s = summary.get(flow, {})
        rows.append({
            "variant": name,
            "flow": flow,
            "D_bound": s.get("D_bound", ""),
            "D_sim_max": s.get("D_sim_max", ""),
            "tightness_ratio": s.get("tightness_ratio", ""),
            "violation_count": s.get("violation_count", ""),
            "tagged_packet_count": s.get("tagged_packet_count", ""),
            "max_source_noc": max_row.get("source_noc_delay", ""),
            "max_packetization": max_row.get("packetization_delay", ""),
            "max_scheduler": max_row.get("scheduler_delay", ""),
            "max_link_rx": max_row.get("link_rx_front_delay", ""),
            "max_rxq_release": max_row.get("rxq_release_delay", ""),
            "max_dest_noc": max_row.get("destination_noc_delay", ""),
            "max_e2e": max_row.get("end_to_end_delay", ""),
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="runs/layer1_config_sweep")
    parser.add_argument("--only", default="", help="Comma-separated variants")
    parser.add_argument("--skip-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    work_cfg_dir = repo / "testchiplet/configs"
    wanted = [x.strip() for x in args.only.split(",") if x.strip()] or list(VARIANTS)

    if not args.skip_run:
        for name in wanted:
            if name not in VARIANTS:
                raise SystemExit(f"unknown variant {name}")
            print(f"== running {name} ==")
            run_variant(repo, work_cfg_dir, out_root, name, VARIANTS[name])

    rows: list[dict[str, Any]] = []
    for name in wanted:
        rows.extend(summarize_variant(out_root, name))
    write_csv(out_root / "l1_config_sweep_summary.csv", rows)
    print(f"Wrote {out_root / 'l1_config_sweep_summary.csv'}")


if __name__ == "__main__":
    main()
