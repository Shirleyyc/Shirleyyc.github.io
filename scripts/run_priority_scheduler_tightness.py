#!/usr/bin/env python3
"""EXP4: Priority-aware TX scheduler tightness.

For class c=BE, the residual rate-latency service after strict-priority HP
traffic is

    R_c^sch = R_phy - rho_>c
    T_c^sch = (R_phy*T_phy + sigma_>c + B_np) / (R_phy - rho_>c)

The probe BE flow's max delay should fall under D_bound = T_c^sch + 1/R_c^sch
(one formatted unit's service). We sweep rho_>c via HP injection_rate.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import subprocess
from pathlib import Path
from typing import Any

CFG_NAME = "ucie_scheduler_isolated.cfg"
HP_RATES = [0.0, 0.2, 0.4, 0.6, 0.8, 0.95]


def run_case(booksim: Path, cfg: Path, out_dir: Path, log: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1"]
    cmd.extend(f"{k}={v}" for k, v in overrides.items())
    with log.open("w") as fh:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=fh, stderr=subprocess.STDOUT)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def safe_int(v: str, default: int = -1) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def safe_float(v: object, default: float = float("nan")) -> float:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def be_max_scheduler_delay(traces: list[dict[str, str]]) -> int:
    delays = [safe_int(r.get("scheduler_delay", ""), -1) for r in traces]
    return max([d for d in delays if d >= 0], default=-1)


def be_max_e2e(traces: list[dict[str, str]]) -> int:
    delays = [safe_int(r.get("end_to_end_delay", ""), -1) for r in traces]
    return max([d for d in delays if d >= 0], default=-1)


def analytical_T_sch(R_phy: float, T_phy: int, sigma_hp: float, rho_hp: float,
                     B_np: float = 1.0) -> float:
    if rho_hp >= R_phy:
        return float("inf")
    return (R_phy * T_phy + sigma_hp + B_np) / (R_phy - rho_hp)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def _txt(x: float, y: float, t: object, size: int = 12,
         anchor: str = "middle", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,sans-serif" '
            f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
            f'{html.escape(str(t))}</text>')


def write_svg(path: Path, rows: list[dict[str, Any]]) -> None:
    width, height = 760, 460
    x0, x1 = 92, 700
    y0, y1 = 60, 360
    xs = [safe_float(r["rho_hp"]) for r in rows]
    obs = [safe_float(r["BE_max_e2e_delay"]) for r in rows]
    ana = [safe_float(r["D_bound_scheduler"]) for r in rows]
    finite_ana = [v for v in ana if not math.isinf(v) and not math.isnan(v)]
    finite_obs = [v for v in obs if not math.isnan(v)]
    ymax = max([1.0] + finite_obs + finite_ana) * 1.15
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 28, "EXP4 Priority scheduler: BE delay vs HP load", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    xmin, xmax = (min(xs), max(xs)) if xs else (0.0, 1.0)
    if xmax <= xmin:
        xmax = xmin + 1.0
    def px(x: float) -> float: return x0 + (x1 - x0) * (x - xmin) / (xmax - xmin)
    def py(y: float) -> float: return y1 - (y1 - y0) * min(y, ymax) / ymax
    for series, color, lbl in ((ana, "#d95f02", "analytical bound"),
                               (obs, "#1f77b4", "observed BE max")):
        prev = None
        for x, y in zip(xs, series):
            if math.isnan(y):
                continue
            cx, cy = px(x), py(y)
            if prev:
                parts.append(f'<line x1="{prev[0]:.1f}" y1="{prev[1]:.1f}" '
                             f'x2="{cx:.1f}" y2="{cy:.1f}" stroke="{color}" stroke-width="2"/>')
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{color}"/>')
            prev = (cx, cy)
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" stroke="#eee"/>')
        parts.append(_txt(x0 - 8, y + 4, f"{ymax * frac:.0f}", 10, anchor="end"))
    for x in xs:
        parts.append(_txt(px(x), y1 + 16, f"{x:g}", 10))
    parts.append(_txt((x0 + x1) / 2, height - 26, "rho_HP / R_phy", 12))
    parts.append(_txt(28, (y0 + y1) / 2, "BE delay (cycles)", 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_priority_scheduler")
    parser.add_argument("--hp-rates", default=",".join(str(x) for x in HP_RATES))
    parser.add_argument("--be-rate", type=float, default=0.05)
    parser.add_argument("--T-phy", type=int, default=5,
                        help="ucie_link_latency from cfg (used as T_phy in bound)")
    parser.add_argument("--R-phy", type=float, default=1.0,
                        help="UcieFlits/cycle (== ucie_lane_width)")
    parser.add_argument("--sigma-hp", type=float, default=2.0,
                        help="leaky-bucket burst term for HP class")
    parser.add_argument("--B-np", type=float, default=1.0,
                        help="non-preemptive blocking bound (formatted units)")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / CFG_NAME
    rates = [float(x) for x in args.hp_rates.split(",") if x.strip()]

    rows: list[dict[str, Any]] = []
    for hp in rates:
        case = out_root / f"hp_{hp:g}"
        if not args.no_run:
            run_case(booksim, cfg, case, out_root / f"hp_{hp:g}.log", {
                "injection_rate": f"{{{hp},{args.be_rate}}}",
            })
        traces = read_rows(case / "tagged_flow_trace.csv")
        be_e2e = be_max_e2e(traces)
        be_sch = be_max_scheduler_delay(traces)
        T_sch = analytical_T_sch(args.R_phy, args.T_phy,
                                 args.sigma_hp, hp * args.R_phy, args.B_np)
        D_bound = T_sch + (1.0 / max(1e-9, args.R_phy - hp * args.R_phy))
        ratio = (be_e2e / D_bound) if (be_e2e >= 0 and math.isfinite(D_bound) and D_bound > 0) else ""
        rows.append({
            "rho_hp": hp,
            "BE_max_scheduler_delay": be_sch,
            "BE_max_e2e_delay": be_e2e,
            "T_sch_analytical": T_sch,
            "D_bound_scheduler": D_bound,
            "tightness_ratio": ratio,
            "violation": int(be_e2e >= 0 and math.isfinite(D_bound) and be_e2e > D_bound),
            "trace_dir": str(case),
        })

    write_csv(out_root / "priority_scheduler_summary.csv", rows)
    write_svg(out_root / "fig_exp4_priority_scheduler.svg", rows)
    print(f"Wrote {out_root / 'priority_scheduler_summary.csv'}")
    for r in rows:
        print(f"  rho_hp={r['rho_hp']:g}  BE_sched={r['BE_max_scheduler_delay']}  "
              f"BE_e2e={r['BE_max_e2e_delay']}  bound={r['D_bound_scheduler']:.1f}  "
              f"ratio={r['tightness_ratio']}  violation={r['violation']}")


if __name__ == "__main__":
    main()
