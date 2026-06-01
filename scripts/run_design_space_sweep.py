#!/usr/bin/env python3
"""Layer 2: Cross-die design-space sweep.

For each parameter family (PHY / interface / flow-control / RX / path) sweep
the variable, run BookSim2, AND compute the analytical D_bound + per-stage
component breakdown. The unified CSV feeds plot_dominance_breakdown.py and
plot_pareto.py.

Layer 2 prerequisite: Layer 1 should already have shown D_sim <= D_bound on
the same base config (run_e2e_tightness.py). This script does NOT verify
tightness; it uses both D_sim and D_bound as design-space metrics.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import math
import subprocess
from pathlib import Path
from typing import Any

BASE_CFG = "ucie_e2e_tightness_normal.cfg"


def _load_bound_module(scripts_dir: Path):
    spec = importlib.util.spec_from_file_location(
        "compute_e2e_bound", scripts_dir / "compute_e2e_bound.py")
    if not spec or not spec.loader:
        raise RuntimeError("cannot load compute_e2e_bound.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def safe_int(v: str, default: int = -1) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def tagged_max_e2e(trace_dir: Path) -> int:
    rows = read_rows(trace_dir / "tagged_flow_trace.csv")
    delays = [safe_int(r.get("end_to_end_delay", ""), -1) for r in rows]
    delays = [d for d in delays if d >= 0]
    return max(delays) if delays else -1


def run_case(booksim: Path, cfg: Path, out_dir: Path, log: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1"]
    cmd.extend(f"{k}={v}" for k, v in overrides.items())
    with log.open("w") as fh:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=fh, stderr=subprocess.STDOUT)


# (label, sim-overrides, analytical-bound-param-overrides)
def _phy_points() -> list[tuple[str, dict[str, str], dict[str, float]]]:
    return [
        (f"lane={lw:g}",
         {"ucie_lane_width": str(lw), "ucie_serdes_ratio": "4"},
         {"R_phy": float(lw), "R_open": float(lw), "R_rxfe": float(lw)})
        for lw in (0.25, 0.5, 1.0, 2.0, 4.0, 8.0)
    ]


def _interface_points() -> list[tuple[str, dict[str, str], dict[str, float]]]:
    pts: list[tuple[str, dict[str, str], dict[str, float]]] = []
    for P in (1, 2, 4, 8):
        for F in (0, 4, 16):
            # Approximate eta_eff: full when sustained, 1/P when always timeout-flushed.
            eta_eff = 1.0 if F <= 0 else max(1.0 / P, 0.5)
            pts.append((
                f"P={P},F={F}",
                {"ucie_flit_payload": str(P), "ucie_pack_size": str(P),
                 "ucie_pack_timeout": str(F)},
                {"F_c": float(F if F > 0 else 1), "eta_eff": eta_eff,
                 "B_fmt": float(P)},
            ))
    return pts


def _flow_control_points() -> list[tuple[str, dict[str, str], dict[str, float]]]:
    pts: list[tuple[str, dict[str, str], dict[str, float]]] = []
    for fb in (0, 4, 8, 16, 32):
        for slack in (1, 4, 8):
            H = max(1, 16 - slack)
            pts.append((
                f"fb={fb},slack={slack}",
                {"ucie_ready_feedback_delay": str(fb),
                 "ucie_rxq_high_watermark": str(H),
                 "ucie_rxq_low_watermark": "4",
                 "ucie_rx_buffer_size": "16"},
                {"T_fb_down": float(fb), "T_fb_up": float(fb),
                 "H": float(H), "L": 4.0},
            ))
    return pts


def _rx_release_points() -> list[tuple[str, dict[str, str], dict[str, float]]]:
    pts: list[tuple[str, dict[str, str], dict[str, float]]] = []
    for unp in (1, 2, 4, 8, 16):
        pts.append((
            f"unp={unp}",
            {"ucie_unpack_delay_by_class": f"{{1,{unp}}}"},
            {"R_unp": 1.0 / unp, "T_unp": 1.0},
        ))
    return pts


def _path_points() -> list[tuple[str, dict[str, str], dict[str, float]]]:
    """Cross-die hop count varies with src/dest. In the 4-chiplet 2x2 layout
    chiplet 0 = nodes 0..3, chiplet 3 = nodes 12..15. Pairs:
      (0, 3)   intra-chiplet (no UCIe)
      (0, 7)   adjacent chiplet (1 UCIe hop)
      (0, 11)  diagonal across one UCIe boundary
      (0, 15)  diagonal, 2 UCIe hops
    """
    return [
        ("intra(0->3)",  {"ucie_tagged_flow_src": "0", "ucie_tagged_flow_dest": "3"},
         {"T_src": 4.0, "T_dest": 0.0}),
        ("adjacent(0->7)", {"ucie_tagged_flow_src": "0", "ucie_tagged_flow_dest": "7"},
         {"T_src": 6.0, "T_dest": 4.0}),
        ("diag1(0->11)", {"ucie_tagged_flow_src": "0", "ucie_tagged_flow_dest": "11"},
         {"T_src": 6.0, "T_dest": 6.0}),
        ("diag2(0->15)", {"ucie_tagged_flow_src": "0", "ucie_tagged_flow_dest": "15"},
         {"T_src": 8.0, "T_dest": 8.0}),
    ]


FAMILIES: dict[str, dict[str, Any]] = {
    "A_phy": {"x_label": "ucie_lane_width", "x_key": "lane",
              "points_fn": _phy_points},
    "B_interface": {"x_label": "(P_fmt, F_c)", "x_key": "P_F",
                    "points_fn": _interface_points},
    "C_flow_control": {"x_label": "(feedback, slack)", "x_key": "fb_slack",
                       "points_fn": _flow_control_points},
    "D_rx_release": {"x_label": "unpack delay", "x_key": "unp",
                     "points_fn": _rx_release_points},
    "E_path": {"x_label": "src->dest", "x_key": "pair",
               "points_fn": _path_points},
}


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_design_space")
    parser.add_argument("--cfg", default=BASE_CFG)
    parser.add_argument("--families", default=",".join(FAMILIES.keys()),
                        help="Subset of families to run")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / args.cfg
    bound_mod = _load_bound_module(repo / "scripts")

    selected = [f.strip() for f in args.families.split(",") if f.strip()]
    rows: list[dict[str, Any]] = []
    for family in selected:
        if family not in FAMILIES:
            print(f"WARN unknown family {family}")
            continue
        fam_dir = out_root / family
        fam_dir.mkdir(exist_ok=True)
        for label, sim_over, bound_over in FAMILIES[family]["points_fn"]():
            slug = label.replace("/", "_").replace(" ", "").replace(",", "_")
            case_dir = fam_dir / slug
            if not args.no_run:
                run_case(booksim, cfg, case_dir, fam_dir / f"{slug}.log", sim_over)
            d_sim = tagged_max_e2e(case_dir)

            params = dict(bound_mod.DEFAULTS)
            params.update(bound_over)
            ana = bound_mod.compute_bound(params)
            row = {
                "family": family,
                "label": label,
                "D_sim": d_sim,
                "D_bound": ana["D_bound"],
                "T_src": ana["source_noc_bound"],
                "T_pkt": ana["packetization_bound"],
                "T_sch": ana["scheduler_bound"],
                "T_rxfe": ana["link_rx_bound"],
                "T_rel": ana["rxq_release_bound"],
                "T_gate": ana["T_gate"],
                "T_dest": ana["destination_noc_bound"],
                "R_cd": ana["R_cd"],
                "delta_ov": ana["delta_ov"],
                "tightness_ratio": (d_sim / ana["D_bound"])
                                   if (d_sim >= 0 and ana["D_bound"] > 0) else "",
                "trace_dir": str(case_dir),
            }
            rows.append(row)

    write_csv(out_root / "design_space_summary.csv", rows)
    print(f"Wrote {out_root / 'design_space_summary.csv'}")
    for r in rows:
        ratio = r["tightness_ratio"]
        ratio_str = f"{ratio:.3f}" if isinstance(ratio, float) else str(ratio)
        print(f"  {r['family']:<14s} {r['label']:<22s} "
              f"D_sim={r['D_sim']:<6} D_bound={r['D_bound']:<8.1f} "
              f"R_cd={r['R_cd']:<6.3f} ratio={ratio_str}")


if __name__ == "__main__":
    main()
