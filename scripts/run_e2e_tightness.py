#!/usr/bin/env python3
"""Tagged-flow end-to-end tightness (Qian-style): run BookSim2 scenarios and summarize vs D_bound."""

from __future__ import annotations

import argparse
import csv
import html
import math
import re
import statistics
import subprocess
from pathlib import Path
from typing import Any


# scenario_id -> booksim config (under testchiplet/configs/)
CASES: dict[str, dict[str, Any]] = {
    "normal": {
        "cfg": "ucie_e2e_tightness_normal.cfg",
        "overrides": {},
        "label": "normal",
    },
    "adversarial_tx": {
        "cfg": "ucie_e2e_tightness_adversarial_tx.cfg",
        "overrides": {},
        "label": "adversarial_tx",
    },
    "adversarial_full": {
        "cfg": "ucie_e2e_tightness_adversarial_full.cfg",
        "overrides": {},
        "label": "adversarial_full",
    },
}


def _safe_int(s: str, default: int = -1) -> int:
    try:
        return int(s)
    except (TypeError, ValueError):
        return default


def _safe_float(s: str, default: float = float("nan")) -> float:
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def parse_cfg_fields(cfg_path: Path) -> dict[str, str]:
    """Parse `key = value;` assignments (BookSim style); strips // comments."""
    out: dict[str, str] = {}
    if not cfg_path.exists():
        return out
    for raw in cfg_path.read_text().splitlines():
        line = raw.split("//")[0].strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^(\w+)\s*=\s*(.+?)\s*;\s*$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def read_bounds(path: Path | None) -> dict[str, dict[str, float]]:
    if path is None or not path.exists():
        return {}
    bounds: dict[str, dict[str, float]] = {}
    for row in read_rows(path):
        scenario = row.get("scenario", "") or row.get("workload", "")
        if not scenario:
            continue
        bounds[scenario] = {}
        for col in (
            "D_bound",
            "source_noc_bound",
            "packetization_bound",
            "scheduler_bound",
            "link_rx_bound",
            "rxq_release_bound",
            "destination_noc_bound",
            "total_bound",
        ):
            try:
                bounds[scenario][col] = float(row.get(col, ""))
            except ValueError:
                pass
    return bounds


def run_case(booksim: Path, cfg: Path, out_dir: Path, log_path: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}"]
    cmd.extend(f"{key}={value}" for key, value in overrides.items())
    with log_path.open("w") as log:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=log, stderr=subprocess.STDOUT)


def packet_e2e_samples(rows: list[dict[str, str]]) -> list[int]:
    """One sample per packet with completed UCIe+NoC trace (end_to_end_delay >= 0)."""
    by_pid: dict[int, int] = {}
    for row in rows:
        if "end_to_end_delay" not in row:
            continue
        e = _safe_int(row.get("end_to_end_delay", ""), -1)
        if e < 0:
            continue
        by_pid[_safe_int(row.get("pid", ""), -1)] = e
    return sorted(by_pid.values())


def packet_plot_points(rows: list[dict[str, str]]) -> tuple[list[int], list[int]]:
    """Qian-style record: one point per completed tagged packet, in trace order."""
    by_pid: dict[int, tuple[int, int]] = {}
    for row in rows:
        pid = _safe_int(row.get("pid", ""), -1)
        seq = _safe_int(row.get("tagged_flit_seq", ""), len(by_pid))
        e2e = _safe_int(row.get("end_to_end_delay", ""), -1)
        if e2e < 0:
            e2e = _safe_int(row.get("packet_end_to_end_delay", ""), -1)
        if pid < 0 or e2e < 0:
            continue
        if pid not in by_pid or seq < by_pid[pid][0]:
            by_pid[pid] = (seq, e2e)
    ordered = [v[1] for _, v in sorted(by_pid.items(), key=lambda item: item[1][0])]
    return list(range(len(ordered))), ordered


def stage_maxes(rows: list[dict[str, str]]) -> dict[str, int]:
    fields = (
        "source_noc_delay",
        "packetization_delay",
        "scheduler_delay",
        "link_rx_front_delay",
        "rxq_release_delay",
        "destination_noc_delay",
        "end_to_end_delay",
    )
    per_pid: dict[int, dict[str, int]] = {}
    for row in rows:
        pid = _safe_int(row.get("pid", ""), -1)
        if pid < 0:
            continue
        rec = per_pid.setdefault(pid, {})
        for field in fields:
            val = _safe_int(row.get(field, ""), -1)
            if val >= 0:
                rec[field] = val
    result: dict[str, int] = {}
    for field in fields:
        vals = [rec[field] for rec in per_pid.values() if field in rec]
        result[field] = max(vals) if vals else -1
    return result


def percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    d0 = sorted_vals[f] * (c - k)
    d1 = sorted_vals[c] * (k - f)
    return d0 + d1


def summarize(
    scenario: str,
    trace_dir: Path,
    cfg_fields: dict[str, str],
    bounds: dict[str, dict[str, float]],
) -> dict[str, Any]:
    rows = read_rows(trace_dir / "tagged_flow_trace.csv")
    packets = packet_e2e_samples(rows)
    d_bound_cfg = _safe_int(cfg_fields.get("ucie_e2e_bound_cycles", ""), -1)
    bound_row = bounds.get(scenario, {})
    d_bound = bound_row.get("D_bound", bound_row.get("total_bound", d_bound_cfg))
    if isinstance(d_bound, float) and math.isnan(d_bound):
        d_bound = d_bound_cfg
    if not bound_row and d_bound_cfg >= 0:
        d_bound = float(d_bound_cfg)

    cls = cfg_fields.get("ucie_tagged_flow_class", "")
    src = cfg_fields.get("ucie_tagged_flow_src", "")
    dst = cfg_fields.get("ucie_tagged_flow_dest", "")
    tagged_flow = f"{src}->{dst}" if src != "" and dst != "" else ""

    d_max = max(packets) if packets else -1
    d_avg = statistics.mean(packets) if packets else float("nan")
    d_p99 = percentile([float(x) for x in packets], 99.0) if packets else float("nan")
    violations = sum(1 for x in packets if isinstance(d_bound, (int, float)) and d_bound >= 0 and x > d_bound)

    tight = ""
    if isinstance(d_bound, (int, float)) and d_bound > 0 and d_max >= 0:
        tight = float(d_max) / float(d_bound)

    stages = stage_maxes(rows)
    summary = {
        "scenario": scenario,
        "tagged_flow": tagged_flow,
        "class": cls,
        "D_bound": d_bound if isinstance(d_bound, (int, float)) else "",
        "D_sim_max": d_max,
        "D_sim_avg": d_avg if d_avg == d_avg else "",
        "D_sim_p99": d_p99 if d_p99 == d_p99 else "",
        "tightness_ratio": tight,
        "violation_count": violations,
        "tagged_packet_count": len(packets),
        "trace_dir": str(trace_dir),
        "label": CASES[scenario]["label"],
    }
    for key, value in stages.items():
        summary[f"max_{key}"] = value
    for key, value in bound_row.items():
        summary[key] = value
    return summary


def _svg_text(x: float, y: float, text: object, size: int = 12,
              anchor: str = "middle", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" '
        f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
        f'{html.escape(str(text))}</text>'
    )


def _svg_line(x1: float, y1: float, x2: float, y2: float,
              color: str = "#333", width: float = 1.0, dash: str = "") -> str:
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{width}"{dash_attr}/>')


def _num(value: Any, default: float = 0.0) -> float:
    try:
        f = float(value)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def write_qian_svg(out_root: Path, scenario_trace: dict[str, tuple[list[int], list[int]]],
                   d_bounds: dict[str, float]) -> None:
    width = 980
    panel_h = 245
    margin_l = 78
    margin_r = 32
    margin_t = 44
    margin_b = 42
    scenarios = list(scenario_trace.keys())
    height = 42 + panel_h * max(1, len(scenarios))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _svg_text(width / 2, 24, "Qian-style tagged-flow delay record", 16, weight="bold"),
    ]
    plot_w = width - margin_l - margin_r
    for i, scenario in enumerate(scenarios):
        top = 42 + i * panel_h
        x0 = margin_l
        y0 = top + margin_t
        x1 = width - margin_r
        y1 = top + panel_h - margin_b
        xs, ys = scenario_trace[scenario]
        bound = d_bounds.get(scenario, float("nan"))
        ymax = max([1] + ys + ([bound] if math.isfinite(bound) and bound > 0 else []))
        xmax = max(1, max(xs) if xs else 1)
        parts.append(_svg_text(x0, top + 22, scenario, 13, anchor="start", weight="bold"))
        parts.append(_svg_line(x0, y1, x1, y1, "#222", 1.2))
        parts.append(_svg_line(x0, y0, x0, y1, "#222", 1.2))
        for frac in (0.25, 0.5, 0.75, 1.0):
            y = y1 - (y1 - y0) * frac
            val = ymax * frac
            parts.append(_svg_line(x0, y, x1, y, "#ddd", 0.8))
            parts.append(_svg_text(x0 - 8, y + 4, f"{val:.0f}", 10, anchor="end"))
        if math.isfinite(bound) and bound > 0:
            yb = y1 - (y1 - y0) * min(bound / ymax, 1.0)
            parts.append(_svg_line(x0, yb, x1, yb, "#d95f02", 1.8, "6 4"))
            parts.append(_svg_text(x1 - 4, yb - 5, f"D_bound={bound:g}", 11, anchor="end"))
        for x, yv in zip(xs, ys):
            px = x0 + plot_w * (x / xmax)
            py = y1 - (y1 - y0) * (yv / ymax)
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2.3" fill="#1f77b4" opacity="0.78"/>')
        parts.append(_svg_text((x0 + x1) / 2, top + panel_h - 10, "tagged packet index", 11))
        parts.append(_svg_text(18, (y0 + y1) / 2, "delay cycles", 11, anchor="middle"))
        if not ys:
            parts.append(_svg_text((x0 + x1) / 2, (y0 + y1) / 2, "no completed tagged packets", 12))
    parts.append("</svg>\n")
    (out_root / "fig_qian_delay_record.svg").write_text("\n".join(parts))


def write_bound_vs_max_svg(out_root: Path, summaries: list[dict[str, Any]]) -> None:
    width = 920
    height = 470
    x0, x1 = 78, 880
    y0, y1 = 56, 374
    vals = []
    for s in summaries:
        vals.extend([_num(s.get("D_sim_max"), 0), _num(s.get("D_bound"), 0)])
    ymax = max([1.0] + vals) * 1.12
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _svg_text(width / 2, 28, "Bound vs max observed tagged-flow delay", 16, weight="bold"),
        _svg_line(x0, y1, x1, y1, "#222", 1.2),
        _svg_line(x0, y0, x0, y1, "#222", 1.2),
    ]
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(_svg_line(x0, y, x1, y, "#ddd", 0.8))
        parts.append(_svg_text(x0 - 8, y + 4, f"{ymax * frac:.0f}", 10, anchor="end"))
    group_w = (x1 - x0) / max(1, len(summaries))
    bar_w = min(48, group_w * 0.28)
    for i, s in enumerate(summaries):
        cx = x0 + group_w * (i + 0.5)
        sim = max(0.0, _num(s.get("D_sim_max"), 0))
        bound = max(0.0, _num(s.get("D_bound"), 0))
        for x, val, color, label in (
            (cx - bar_w * 0.65, sim, "#1f77b4", "sim"),
            (cx + bar_w * 0.65, bound, "#d95f02", "bound"),
        ):
            h = (y1 - y0) * (val / ymax)
            parts.append(f'<rect x="{x - bar_w / 2:.1f}" y="{y1 - h:.1f}" width="{bar_w:.1f}" height="{h:.1f}" fill="{color}"/>')
            parts.append(_svg_text(x, y1 - h - 5, f"{val:.0f}", 10))
        ratio = s.get("tightness_ratio", "")
        if ratio != "":
            parts.append(_svg_text(cx, y0 - 12, f"ratio={float(ratio):.3f}", 10))
        parts.append(_svg_text(cx, y1 + 18, s.get("scenario", ""), 11))
    parts.append(f'<rect x="{x1 - 168}" y="50" width="150" height="44" fill="white" stroke="#ccc"/>')
    parts.append(f'<rect x="{x1 - 158}" y="62" width="12" height="12" fill="#1f77b4"/>')
    parts.append(_svg_text(x1 - 138, 72, "BookSim2 max", 11, anchor="start"))
    parts.append(f'<rect x="{x1 - 158}" y="78" width="12" height="12" fill="#d95f02"/>')
    parts.append(_svg_text(x1 - 138, 88, "Analytical bound", 11, anchor="start"))
    parts.append(_svg_text((x0 + x1) / 2, height - 18, "scenario", 12))
    parts.append(_svg_text(22, (y0 + y1) / 2, "delay cycles", 12))
    parts.append("</svg>\n")
    (out_root / "fig_bound_vs_max_delay.svg").write_text("\n".join(parts))


def write_decomposition_svg(out_root: Path, summaries: list[dict[str, Any]]) -> None:
    with_bounds = [
        s for s in summaries
        if any(str(s.get(col, "")) not in ("", "nan") for col in (
            "source_noc_bound", "packetization_bound", "scheduler_bound",
            "link_rx_bound", "rxq_release_bound", "destination_noc_bound"))
    ]
    if not with_bounds:
        return
    summary = next((s for s in with_bounds if s.get("scenario") == "adversarial_full"), with_bounds[-1])
    labels = ["source NoC", "packetization", "scheduler+link", "RXQ release", "destination NoC"]
    sim = [
        max(0.0, _num(summary.get("max_source_noc_delay"), 0)),
        max(0.0, _num(summary.get("max_packetization_delay"), 0)),
        max(0.0, _num(summary.get("max_scheduler_delay"), 0)) +
        max(0.0, _num(summary.get("max_link_rx_front_delay"), 0)),
        max(0.0, _num(summary.get("max_rxq_release_delay"), 0)),
        max(0.0, _num(summary.get("max_destination_noc_delay"), 0)),
    ]
    bound = [
        max(0.0, _num(summary.get("source_noc_bound"), 0)),
        max(0.0, _num(summary.get("packetization_bound"), 0)),
        max(0.0, _num(summary.get("scheduler_bound"), 0)) +
        max(0.0, _num(summary.get("link_rx_bound"), 0)),
        max(0.0, _num(summary.get("rxq_release_bound"), 0)),
        max(0.0, _num(summary.get("destination_noc_bound"), 0)),
    ]
    colors = ["#4c78a8", "#f58518", "#54a24b", "#b279a2", "#e45756"]
    width, height = 760, 420
    x0, y0 = 130, 64
    bar_w, gap = 105, 54
    scale_h = 260
    ymax = max(1.0, sum(sim), sum(bound)) * 1.08
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _svg_text(width / 2, 28, f"E2E delay decomposition: {summary.get('scenario', '')}", 16, weight="bold"),
        _svg_line(x0 - 40, y0 + scale_h, x0 + 2 * bar_w + gap + 40, y0 + scale_h, "#222", 1.2),
    ]
    for idx, values in enumerate((sim, bound)):
        x = x0 + idx * (bar_w + gap)
        y_top = y0 + scale_h
        for label, val, color in zip(labels, values, colors):
            h = scale_h * (val / ymax)
            y_top -= h
            parts.append(f'<rect x="{x:.1f}" y="{y_top:.1f}" width="{bar_w}" height="{h:.1f}" fill="{color}" stroke="white"/>')
        total = sum(values)
        parts.append(_svg_text(x + bar_w / 2, y_top - 7, f"{total:.0f}", 11))
        parts.append(_svg_text(x + bar_w / 2, y0 + scale_h + 22, "simulation" if idx == 0 else "bound", 12))
    lx = x0 + 2 * (bar_w + gap) + 40
    for i, (label, color) in enumerate(zip(labels, colors)):
        yy = y0 + i * 24
        parts.append(f'<rect x="{lx}" y="{yy}" width="12" height="12" fill="{color}"/>')
        parts.append(_svg_text(lx + 18, yy + 10, label, 11, anchor="start"))
    parts.append(_svg_text(32, y0 + scale_h / 2, "delay cycles", 12))
    parts.append("</svg>\n")
    (out_root / "fig_e2e_delay_decomposition.svg").write_text("\n".join(parts))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def print_table(rows: list[dict[str, Any]]) -> None:
    cols = ("scenario", "tagged_flow", "class", "D_bound", "D_sim_max", "tightness_ratio", "violation_count")
    header = ",".join(cols)
    print(header)
    for r in rows:
        print(",".join(str(r.get(c, "")) for c in cols))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run E2E tightness scenarios and write tagged_flow_trace.csv + e2e_summary.csv",
    )
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_e2e_tightness")
    parser.add_argument("--bound-csv", default="", help="Optional workload/stage bounds (overrides cfg D_bound)")
    parser.add_argument("--no-run", action="store_true")
    parser.add_argument(
        "--scenarios",
        default=",".join(CASES.keys()),
        help="Comma-separated subset of: " + ",".join(CASES.keys()),
    )
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg_dir = repo / "testchiplet" / "configs"
    bounds = read_bounds(Path(args.bound_csv) if args.bound_csv else None)

    want = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    for s in want:
        if s not in CASES:
            raise SystemExit(f"Unknown scenario {s!r}; choose from {list(CASES)}")

    summaries: list[dict[str, Any]] = []
    qian_data: dict[str, tuple[list[int], list[int]]] = {}
    d_bounds: dict[str, float] = {}

    for scenario in want:
        case = CASES[scenario]
        cfg_path = cfg_dir / str(case["cfg"])
        fields = parse_cfg_fields(cfg_path)
        trace_dir = out_root / scenario
        if not args.no_run:
            run_case(
                booksim,
                cfg_path,
                trace_dir,
                out_root / f"{scenario}.log",
                dict(case["overrides"]),
            )
        summaries.append(summarize(scenario, trace_dir, fields, bounds))
        rows = read_rows(trace_dir / "tagged_flow_trace.csv")
        qian_data[scenario] = packet_plot_points(rows)
        db = summaries[-1].get("D_bound", "")
        if db != "":
            d_bounds[scenario] = float(db)

    write_csv(out_root / "e2e_summary.csv", summaries)
    print_table(summaries)
    write_qian_svg(out_root, qian_data, d_bounds)
    write_bound_vs_max_svg(out_root, summaries)
    write_decomposition_svg(out_root, summaries)
    print(f"Wrote {out_root / 'e2e_summary.csv'}")
    print("Figures: fig_qian_delay_record.svg, fig_bound_vs_max_delay.svg")
    if (out_root / "fig_e2e_delay_decomposition.svg").exists():
        print("Optional figure: fig_e2e_delay_decomposition.svg")


if __name__ == "__main__":
    main()
