#!/usr/bin/env python3
"""EXP5: RX-side release service.

beta_c^rel = beta_c^unp (X) beta_c^reinj  =>  R^rel = min(R^unp, R^reinj).
Three cases verify the min-rate composition:
  unpack_bottleneck:  R^unp dominant
  reinj_bottleneck:   R^reinj dominant
  balanced:           R^unp ~ R^reinj
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import subprocess
from pathlib import Path
from typing import Any

CFG_NAME = "ucie_rx_release_reinj_bottleneck.cfg"

CASES: dict[str, dict[str, Any]] = {
    "unpack_bottleneck": {
        # Slow unpack on the tagged class, no interference on dest die.
        "overrides": {
            "ucie_unpack_delay_by_class": "{1,16}",
            "injection_rate": "{0.0,0.5}",
        },
        "expected_bottleneck": "unpack",
        # observed RXQ drain rate ~ 1 unit / 16 cycle.
        "analytical_R_rel": 1.0 / 16.0,
    },
    "reinj_bottleneck": {
        # Fast unpack but local interferer floods boundary router.
        "overrides": {
            "ucie_unpack_delay_by_class": "{1,1}",
            "injection_rate": "{0.95,0.5}",
        },
        "expected_bottleneck": "reinj",
        # Effective reinjection rate = 1 - rho_local (rough leaky-bucket model).
        "analytical_R_rel": 0.05,
    },
    "balanced": {
        "overrides": {
            "ucie_unpack_delay_by_class": "{1,4}",
            "injection_rate": "{0.6,0.5}",
        },
        "expected_bottleneck": "balanced",
        "analytical_R_rel": min(1.0 / 4.0, 0.4),
    },
}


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


def steady_release_rate(rxq_events: list[dict[str, str]], target_class: int = 1,
                        warmup_frac: float = 0.3) -> float:
    """Estimate RXQ drain rate from rxq_events.csv decrements on the target class."""
    drains: list[int] = []
    for row in rxq_events:
        if safe_int(row.get("class", "-1")) != target_class:
            continue
        delta = safe_int(row.get("delta", row.get("event_delta", "0")), 0)
        ev = row.get("event", "")
        t = safe_int(row.get("time", "-1"))
        if t < 0:
            continue
        # Either a numerical drain delta or a "release"/"drain" event tag.
        if delta < 0 or ev in ("release", "drain", "rx_release"):
            drains.append(t)
    if len(drains) < 4:
        return float("nan")
    drains.sort()
    cutoff = drains[0] + (drains[-1] - drains[0]) * warmup_frac
    steady = [t for t in drains if t >= cutoff]
    span = steady[-1] - steady[0]
    if span <= 0:
        return float("nan")
    return (len(steady) - 1) / span


def steady_release_rate_from_traces(traces: list[dict[str, str]],
                                    warmup_frac: float = 0.3) -> float:
    """Fallback: derive release rate from tagged-flow trace timestamps."""
    rel_times: list[int] = []
    for row in traces:
        for col in ("rx_release_time", "rxq_release_time", "delivery_time"):
            t = safe_int(row.get(col, ""), -1)
            if t >= 0:
                rel_times.append(t)
                break
    if len(rel_times) < 4:
        return float("nan")
    rel_times.sort()
    cutoff = rel_times[0] + (rel_times[-1] - rel_times[0]) * warmup_frac
    steady = [t for t in rel_times if t >= cutoff]
    span = steady[-1] - steady[0]
    if span <= 0:
        return float("nan")
    return (len(steady) - 1) / span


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
    x0, x1 = 110, 700
    y0, y1 = 60, 360
    obs = [safe_float(r["observed_R_rel"]) for r in rows]
    ana = [safe_float(r["analytical_R_rel"]) for r in rows]
    finite = [v for v in obs + ana if not math.isnan(v)]
    ymax = max([1e-3] + finite) * 1.18
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 28, "EXP5 RXQ release rate vs analytical min(R_unp, R_reinj)", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    n = max(1, len(rows))
    group_w = (x1 - x0) / n
    for i, row in enumerate(rows):
        cx = x0 + group_w * (i + 0.5)
        for off, val, color, lbl in (
            (-0.25, safe_float(row["observed_R_rel"]), "#1f77b4", "obs"),
            (+0.25, safe_float(row["analytical_R_rel"]), "#d95f02", "ana"),
        ):
            if math.isnan(val):
                continue
            h = (y1 - y0) * (val / ymax)
            x = cx + off * group_w * 0.4 - group_w * 0.12
            parts.append(f'<rect x="{x:.1f}" y="{y1 - h:.1f}" '
                         f'width="{group_w * 0.24:.1f}" height="{h:.1f}" fill="{color}"/>')
            parts.append(_txt(x + group_w * 0.12, y1 - h - 5, f"{val:.3f}", 10))
        parts.append(_txt(cx, y1 + 18, row["case"], 11))
    parts.append(_txt((x0 + x1) / 2, height - 22, "test case", 12))
    parts.append(_txt(28, (y0 + y1) / 2, "RXQ drain rate (UcieFlit / cycle)", 12))
    parts.append(f'<rect x="{x1 - 198}" y="64" width="180" height="50" fill="white" stroke="#ccc"/>')
    parts.append(f'<rect x="{x1 - 188}" y="74" width="12" height="12" fill="#1f77b4"/>')
    parts.append(_txt(x1 - 170, 84, "observed R_rel", 11, anchor="start"))
    parts.append(f'<rect x="{x1 - 188}" y="92" width="12" height="12" fill="#d95f02"/>')
    parts.append(_txt(x1 - 170, 102, "analytical min(R_unp,R_reinj)", 11, anchor="start"))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_rx_release_tightness")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / CFG_NAME

    rows: list[dict[str, Any]] = []
    for name, case in CASES.items():
        case_dir = out_root / name
        if not args.no_run:
            run_case(booksim, cfg, case_dir, out_root / f"{name}.log",
                     dict(case["overrides"]))
        rxq_events = read_rows(case_dir / "rxq_events.csv")
        traces = read_rows(case_dir / "tagged_flow_trace.csv")
        r_obs = steady_release_rate(rxq_events, target_class=1)
        if math.isnan(r_obs):
            r_obs = steady_release_rate_from_traces(traces)
        r_ana = float(case["analytical_R_rel"])
        ratio = (r_obs / r_ana) if r_ana > 0 and not math.isnan(r_obs) else ""
        rows.append({
            "case": name,
            "expected_bottleneck": case["expected_bottleneck"],
            "observed_R_rel": r_obs,
            "analytical_R_rel": r_ana,
            "ratio_obs_over_ana": ratio,
            "abs_error": (abs(r_obs - r_ana) if not math.isnan(r_obs) else ""),
            "trace_dir": str(case_dir),
        })

    write_csv(out_root / "rx_release_summary.csv", rows)
    write_svg(out_root / "fig_exp5_rx_release.svg", rows)
    print(f"Wrote {out_root / 'rx_release_summary.csv'}")
    for r in rows:
        print(f"  case={r['case']:<20s} obs={r['observed_R_rel']}  "
              f"ana={r['analytical_R_rel']:.3f}  ratio={r['ratio_obs_over_ana']}")


if __name__ == "__main__":
    main()
