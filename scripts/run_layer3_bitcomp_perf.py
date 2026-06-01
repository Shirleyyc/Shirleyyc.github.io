#!/usr/bin/env python3
"""Layer3 global_bitcomp architecture-performance sweep.

This is a system-level performance experiment, not a network-calculus
tightness experiment. It compares a monolithic 4x4 mesh with a 4-chiplet
2x2x2x2 system under the same global_bitcomp traffic and XY/DOR routing.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import re
import subprocess
from pathlib import Path
from typing import Any


DEFAULT_RATES = [
    0.02, 0.04, 0.06, 0.08, 0.10,
    0.12, 0.14, 0.16, 0.18, 0.20,
    0.22, 0.24, 0.26, 0.28, 0.30,
]

FIELDS = [
    "arch",
    "class",
    "class_name",
    "traffic",
    "injection_rate",
    "offered_packet_rate",
    "packet_latency_avg",
    "packet_latency_min",
    "packet_latency_max",
    "network_latency_avg",
    "flit_latency_avg",
    "accepted_packet_rate_avg",
    "accepted_flit_rate_avg",
    "injected_packet_rate_avg",
    "hops_avg",
    "saturation_flag",
    "saturation_reason",
    "booksim_exit",
    "log_path",
]

ARCH_TEMPLATES = {
    "monolithic_4x4": "layer3_monolithic_global_bitcomp_template.cfg",
    "chiplet_4x2x2": "layer3_chiplet_global_bitcomp_template.cfg",
}


def parse_rates(raw: str) -> list[float]:
    return [float(x.strip()) for x in raw.split(",") if x.strip()]


def rate_slug(rate: float) -> str:
    return f"{rate:.4f}".rstrip("0").rstrip(".").replace(".", "p")


def safe_float(value: Any, default: float = float("nan")) -> float:
    try:
        value = float(str(value))
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def fmt_float(value: Any) -> str:
    v = safe_float(value)
    if not math.isfinite(v):
        return ""
    return f"{v:.6g}"


def render_template(text: str, repo: Path, rate: float, hp_share: float,
                    sample_period: int, max_samples: int,
                    latency_thres: float) -> str:
    config_root = repo / "testchiplet" / "configs"
    hp_rate = rate * hp_share
    be_rate = rate * (1.0 - hp_share)
    rendered = text
    rendered = rendered.replace("__CONFIG_ROOT__", str(config_root))
    rendered = rendered.replace("__INJECTION_RATE__", f"{rate:.6f}")
    rendered = rendered.replace("__HP_INJECTION_RATE__", f"{hp_rate:.6f}")
    rendered = rendered.replace("__BE_INJECTION_RATE__", f"{be_rate:.6f}")
    rendered = rendered.replace("__SAMPLE_PERIOD__", str(sample_period))
    rendered = rendered.replace("__MAX_SAMPLES__", str(max_samples))
    rendered = rendered.replace("__LATENCY_THRES__", f"{latency_thres:.1f}")
    return rendered


def metric_triplet(section: str, label: str) -> tuple[float, float, float]:
    # Example:
    # Packet latency average = 12.3 (5 samples)
    #     minimum = 8 (5 samples)
    #     maximum = 30 (5 samples)
    num = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)"
    pattern = (
        re.escape(label) + r"\s*=\s*" + num +
        r".*?\n\s*minimum\s*=\s*" + num +
        r".*?\n\s*maximum\s*=\s*" + num
    )
    match = re.search(pattern, section, flags=re.DOTALL)
    if not match:
        return (float("nan"), float("nan"), float("nan"))
    return tuple(safe_float(x) for x in match.groups())  # type: ignore[return-value]


def metric_average(section: str, label: str) -> float:
    num = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)"
    match = re.search(re.escape(label) + r"\s*=\s*" + num, section)
    return safe_float(match.group(1)) if match else float("nan")


def parse_class_section(text: str, class_id: int) -> dict[str, Any]:
    marker = f"====== Traffic class {class_id} ======"
    start = text.rfind(marker)
    if start < 0:
        return {
            "packet_latency_avg": float("nan"),
            "packet_latency_min": float("nan"),
            "packet_latency_max": float("nan"),
            "network_latency_avg": float("nan"),
            "flit_latency_avg": float("nan"),
            "accepted_packet_rate_avg": float("nan"),
            "accepted_flit_rate_avg": float("nan"),
            "injected_packet_rate_avg": float("nan"),
            "hops_avg": float("nan"),
            "saturation_flag": 1,
            "saturation_reason": "missing_class_stats",
        }
    next_marker = text.find("====== Traffic class ", start + len(marker))
    section = text[start:] if next_marker < 0 else text[start:next_marker]
    packet_avg, packet_min, packet_max = metric_triplet(
        section, "Packet latency average")
    network_avg, _, _ = metric_triplet(section, "Network latency average")
    flit_avg, _, _ = metric_triplet(section, "Flit latency average")
    injected_packet_avg, _, _ = metric_triplet(
        section, "Injected packet rate average")
    accepted_packet_avg, _, _ = metric_triplet(
        section, "Accepted packet rate average")
    accepted_flit_avg, _, _ = metric_triplet(
        section, "Accepted flit rate average")
    hops_avg = metric_average(section, "Hops average")
    reasons: list[str] = []
    if not math.isfinite(packet_avg) or not math.isfinite(accepted_packet_avg):
        reasons.append("missing_valid_stats")
    return {
        "packet_latency_avg": packet_avg,
        "packet_latency_min": packet_min,
        "packet_latency_max": packet_max,
        "network_latency_avg": network_avg,
        "flit_latency_avg": flit_avg,
        "accepted_packet_rate_avg": accepted_packet_avg,
        "accepted_flit_rate_avg": accepted_flit_avg,
        "injected_packet_rate_avg": injected_packet_avg,
        "hops_avg": hops_avg,
        "saturation_flag": int(bool(reasons)),
        "saturation_reason": ";".join(reasons),
    }


def aggregate_classes(stats_by_class: list[dict[str, Any]]) -> dict[str, Any]:
    weights = [safe_float(s.get("accepted_packet_rate_avg"), 0.0) for s in stats_by_class]
    total_w = sum(w for w in weights if math.isfinite(w) and w > 0)
    def weighted(key: str) -> float:
        if total_w <= 0:
            return float("nan")
        total = 0.0
        for s, w in zip(stats_by_class, weights):
            v = safe_float(s.get(key))
            if math.isfinite(v) and math.isfinite(w) and w > 0:
                total += v * w
        return total / total_w
    reasons = [str(s.get("saturation_reason", "")) for s in stats_by_class
               if int(safe_float(s.get("saturation_flag"), 0))]
    packet_mins = [safe_float(s.get("packet_latency_min")) for s in stats_by_class]
    packet_maxs = [safe_float(s.get("packet_latency_max")) for s in stats_by_class]
    return {
        "packet_latency_avg": weighted("packet_latency_avg"),
        "packet_latency_min": min([v for v in packet_mins if math.isfinite(v)], default=float("nan")),
        "packet_latency_max": max([v for v in packet_maxs if math.isfinite(v)], default=float("nan")),
        "network_latency_avg": weighted("network_latency_avg"),
        "flit_latency_avg": weighted("flit_latency_avg"),
        "accepted_packet_rate_avg": sum(safe_float(s.get("accepted_packet_rate_avg"), 0.0) for s in stats_by_class),
        "accepted_flit_rate_avg": sum(safe_float(s.get("accepted_flit_rate_avg"), 0.0) for s in stats_by_class),
        "injected_packet_rate_avg": sum(safe_float(s.get("injected_packet_rate_avg"), 0.0) for s in stats_by_class),
        "hops_avg": weighted("hops_avg"),
        "saturation_flag": int(bool(reasons)),
        "saturation_reason": ";".join(r for r in reasons if r),
    }


def parse_booksim_log(path: Path, num_classes: int = 2) -> dict[int | str, dict[str, Any]]:
    text = path.read_text(errors="replace") if path.exists() else ""
    unstable_tokens = [
        "Simulation unstable",
        "Average latency for class",
        "Aborting simulation",
        "latency threshold",
        "deadlock",
    ]
    global_reasons: list[str] = []
    if any(token in text for token in unstable_tokens):
        global_reasons.append("booksim_unstable_or_latency_abort")

    out: dict[int | str, dict[str, Any]] = {}
    per_class = []
    for class_id in range(num_classes):
        stats = parse_class_section(text, class_id)
        if global_reasons:
            stats["saturation_flag"] = 1
            reason = str(stats.get("saturation_reason", ""))
            stats["saturation_reason"] = (
                reason + (";" if reason else "") + ";".join(global_reasons)
            )
        out[class_id] = stats
        per_class.append(stats)
    out["all"] = aggregate_classes(per_class)
    if global_reasons:
        out["all"]["saturation_flag"] = 1
        reason = str(out["all"].get("saturation_reason", ""))
        out["all"]["saturation_reason"] = (
            reason + (";" if reason else "") + ";".join(global_reasons)
        )
    return out


def run_booksim(booksim: Path, cfg_path: Path, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as fh:
        proc = subprocess.run(
            [str(booksim), cfg_path.name],
            cwd=cfg_path.parent,
            stdout=fh,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return proc.returncode


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            out = dict(row)
            for key in FIELDS:
                if key not in out:
                    out[key] = ""
            writer.writerow(out)


def apply_saturation_knee(rows: list[dict[str, Any]]) -> None:
    for arch in sorted({r["arch"] for r in rows}):
      for class_name in sorted({r["class_name"] for r in rows if r["arch"] == arch}):
        arch_rows = sorted(
            [r for r in rows if r["arch"] == arch and r["class_name"] == class_name],
            key=lambda r: safe_float(r["injection_rate"]),
        )
        prev: dict[str, Any] | None = None
        for row in arch_rows:
            if prev is None:
                prev = row
                continue
            prev_thr = safe_float(prev.get("accepted_packet_rate_avg"))
            cur_thr = safe_float(row.get("accepted_packet_rate_avg"))
            prev_lat = safe_float(prev.get("packet_latency_avg"))
            cur_lat = safe_float(row.get("packet_latency_avg"))
            if (
                math.isfinite(prev_thr) and math.isfinite(cur_thr)
                and math.isfinite(prev_lat) and math.isfinite(cur_lat)
                and cur_thr <= prev_thr * 1.02
                and cur_lat >= prev_lat * 1.50
            ):
                row["saturation_flag"] = 1
                reason = str(row.get("saturation_reason", ""))
                row["saturation_reason"] = (
                    reason + (";" if reason else "") + "throughput_knee"
                )
            prev = row


def svg_line_plot(path: Path, rows: list[dict[str, Any]], y_key: str,
                  title: str, y_label: str) -> None:
    width, height = 760, 440
    left, right, top, bottom = 72, 24, 42, 64
    plot_w = width - left - right
    plot_h = height - top - bottom
    arch_order = ["monolithic_4x4", "chiplet_4x2x2"]
    colors = {"monolithic_4x4": "#2563eb", "chiplet_4x2x2": "#dc2626"}

    points_by_arch: dict[str, list[tuple[float, float, int]]] = {}
    for arch in arch_order:
        pts = []
        for row in rows:
            if row["arch"] != arch:
                continue
            if row.get("class_name") != "all":
                continue
            x = safe_float(row["injection_rate"])
            y = safe_float(row.get(y_key))
            sat = int(safe_float(row.get("saturation_flag"), 0))
            if math.isfinite(x) and math.isfinite(y):
                pts.append((x, y, sat))
        points_by_arch[arch] = sorted(pts)

    all_x = [x for pts in points_by_arch.values() for x, _, _ in pts]
    all_y = [y for pts in points_by_arch.values() for _, y, _ in pts]
    if not all_x or not all_y:
        path.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>\n")
        return
    x_min, x_max = min(all_x), max(all_x)
    y_min, y_max = 0.0, max(all_y) * 1.10
    if x_max <= x_min:
        x_max = x_min + 1.0
    if y_max <= y_min:
        y_max = y_min + 1.0

    def sx(x: float) -> float:
        return left + (x - x_min) / (x_max - x_min) * plot_w

    def sy(y: float) -> float:
        return top + (y_max - y) / (y_max - y_min) * plot_h

    lines: list[str] = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' viewBox='0 0 {width} {height}'>",
        "<rect width='100%' height='100%' fill='white'/>",
        f"<text x='{width/2:.1f}' y='24' text-anchor='middle' font-family='Arial' font-size='18' font-weight='700'>{html.escape(title)}</text>",
        f"<line x1='{left}' y1='{top+plot_h}' x2='{left+plot_w}' y2='{top+plot_h}' stroke='#111'/>",
        f"<line x1='{left}' y1='{top}' x2='{left}' y2='{top+plot_h}' stroke='#111'/>",
    ]
    for i in range(6):
        y = y_min + (y_max - y_min) * i / 5
        yy = sy(y)
        lines.append(f"<line x1='{left}' y1='{yy:.1f}' x2='{left+plot_w}' y2='{yy:.1f}' stroke='#e5e7eb'/>")
        lines.append(f"<text x='{left-8}' y='{yy+4:.1f}' text-anchor='end' font-family='Arial' font-size='11'>{y:.1f}</text>")
    for i in range(6):
        x = x_min + (x_max - x_min) * i / 5
        xx = sx(x)
        lines.append(f"<text x='{xx:.1f}' y='{top+plot_h+22}' text-anchor='middle' font-family='Arial' font-size='11'>{x:.2f}</text>")
    lines.append(f"<text x='{left+plot_w/2:.1f}' y='{height-18}' text-anchor='middle' font-family='Arial' font-size='13'>Injection rate</text>")
    lines.append(f"<text transform='translate(18 {top+plot_h/2:.1f}) rotate(-90)' text-anchor='middle' font-family='Arial' font-size='13'>{html.escape(y_label)}</text>")

    legend_x = left + 12
    legend_y = top + 16
    for idx, arch in enumerate(arch_order):
        color = colors[arch]
        y = legend_y + idx * 20
        lines.append(f"<line x1='{legend_x}' y1='{y}' x2='{legend_x+24}' y2='{y}' stroke='{color}' stroke-width='2.2'/>")
        lines.append(f"<text x='{legend_x+32}' y='{y+4}' font-family='Arial' font-size='12'>{arch}</text>")

    for arch in arch_order:
        pts = points_by_arch[arch]
        if not pts:
            continue
        color = colors[arch]
        poly = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y, _ in pts)
        lines.append(f"<polyline fill='none' stroke='{color}' stroke-width='2.2' points='{poly}'/>")
        for x, y, sat in pts:
            fill = "white" if sat else color
            stroke = "#111" if sat else color
            r = 4.2 if sat else 3.4
            lines.append(f"<circle cx='{sx(x):.1f}' cy='{sy(y):.1f}' r='{r}' fill='{fill}' stroke='{stroke}' stroke-width='1.5'/>")

    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n")


def write_status(path: Path, rows: list[dict[str, Any]], rates: list[float],
                 sample_period: int, max_samples: int) -> None:
    lines = [
        "# Layer3 Global Bitcomp Performance Status",
        "",
        "Layer3 is an architecture-level performance study, not a bound-tightness experiment.",
        "It compares monolithic 4x4 mesh and 4-chiplet 2x2x2x2 under the same global_bitcomp traffic and XY/DOR routing.",
        "",
        f"- rates: {', '.join(f'{r:g}' for r in rates)}",
        f"- sample_period: {sample_period}",
        f"- max_samples: {max_samples}",
        f"- rows: {len(rows)}",
        f"- saturated/invalid rows: {sum(int(safe_float(r.get('saturation_flag'), 0)) for r in rows)}",
        "",
        "## Outputs",
        "",
        "- layer3_bitcomp_summary.csv",
        "- fig_layer3_latency_vs_load.svg",
        "- fig_layer3_max_latency_vs_load.svg",
        "- fig_layer3_throughput_vs_load.svg",
        "",
        "## First Saturation Point",
        "",
    ]
    for arch in ["monolithic_4x4", "chiplet_4x2x2"]:
        arch_rows = sorted(
            [r for r in rows if r["arch"] == arch and r.get("class_name") == "all"],
            key=lambda r: safe_float(r["injection_rate"]),
        )
        sat = next((r for r in arch_rows if int(safe_float(r.get("saturation_flag"), 0))), None)
        if sat:
            lines.append(f"- {arch}: rate={sat['injection_rate']} ({sat.get('saturation_reason', '')})")
        else:
            lines.append(f"- {arch}: none in this sweep")
    path.write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="runs/layer3_bitcomp_perf")
    parser.add_argument("--rates", default=",".join(f"{r:.2f}" for r in DEFAULT_RATES))
    parser.add_argument("--sample-period", type=int, default=1000)
    parser.add_argument("--max-samples", type=int, default=5)
    parser.add_argument("--latency-thres", type=float, default=5000.0)
    parser.add_argument("--arches", default="monolithic_4x4,chiplet_4x2x2")
    parser.add_argument("--hp-share", type=float, default=0.5,
                        help="Fraction of total offered injection rate assigned to HP class 0.")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = (repo / args.out_root).resolve() if not Path(args.out_root).is_absolute() else Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    cfg_out = out_root / "configs"
    log_out = out_root / "logs"
    cfg_out.mkdir(parents=True, exist_ok=True)
    log_out.mkdir(parents=True, exist_ok=True)

    booksim = repo / "src" / "booksim"
    template_root = repo / "testchiplet" / "configs"
    rates = parse_rates(args.rates)
    arches = [a.strip() for a in args.arches.split(",") if a.strip()]

    rows: list[dict[str, Any]] = []
    for arch in arches:
        if arch not in ARCH_TEMPLATES:
            raise SystemExit(f"unknown arch {arch}; valid: {','.join(ARCH_TEMPLATES)}")
        template = (template_root / ARCH_TEMPLATES[arch]).read_text()
        for rate in rates:
            rs = rate_slug(rate)
            cfg_path = cfg_out / f"{arch}_r{rs}.cfg"
            log_path = log_out / f"{arch}_r{rs}.log"
            cfg_path.write_text(render_template(
                template, repo, rate, args.hp_share,
                args.sample_period, args.max_samples, args.latency_thres))

            exit_code = -999
            if not args.no_run:
                print(f"[run] {arch} rate={rate:.4f}")
                exit_code = run_booksim(booksim, cfg_path, log_path)
            stats_map = parse_booksim_log(log_path, 2) if log_path.exists() else {
                0: {"saturation_flag": 1, "saturation_reason": "not_run"},
                1: {"saturation_flag": 1, "saturation_reason": "not_run"},
                "all": {"saturation_flag": 1, "saturation_reason": "not_run"},
            }
            class_info = {
                0: ("HP", rate * args.hp_share),
                1: ("BE", rate * (1.0 - args.hp_share)),
                "all": ("all", rate),
            }
            for class_id, (class_name, offered) in class_info.items():
                stats = dict(stats_map[class_id])
                row = {
                    "arch": arch,
                    "class": class_id,
                    "class_name": class_name,
                    "traffic": "global_bitcomp",
                    "injection_rate": f"{rate:.6g}",
                    "offered_packet_rate": f"{offered:.6g}",
                    "booksim_exit": exit_code,
                    "log_path": str(log_path),
                }
                row.update(stats)
                accepted = safe_float(row.get("accepted_packet_rate_avg"))
                if math.isfinite(accepted) and accepted < offered * 0.90:
                    row["saturation_flag"] = 1
                    reason = str(row.get("saturation_reason", ""))
                    row["saturation_reason"] = (
                        reason + (";" if reason else "") + "accepted_below_offered"
                    )
                rows.append(row)

    apply_saturation_knee(rows)
    write_csv(out_root / "layer3_bitcomp_summary.csv", rows)
    svg_line_plot(
        out_root / "fig_layer3_latency_vs_load.svg",
        rows,
        "packet_latency_avg",
        "Layer3: Packet Latency vs Injection Rate",
        "Average packet latency (cycles)",
    )
    svg_line_plot(
        out_root / "fig_layer3_max_latency_vs_load.svg",
        rows,
        "packet_latency_max",
        "Layer3: Maximum Packet Latency vs Injection Rate",
        "Maximum packet latency (cycles)",
    )
    svg_line_plot(
        out_root / "fig_layer3_throughput_vs_load.svg",
        rows,
        "accepted_packet_rate_avg",
        "Layer3: Accepted Throughput vs Injection Rate",
        "Accepted packet rate / node / cycle",
    )
    write_status(out_root / "STATUS.md", rows, rates, args.sample_period, args.max_samples)

    print(f"\nWrote {out_root / 'layer3_bitcomp_summary.csv'}")
    print(f"Wrote {out_root / 'fig_layer3_latency_vs_load.svg'}")
    print(f"Wrote {out_root / 'fig_layer3_max_latency_vs_load.svg'}")
    print(f"Wrote {out_root / 'fig_layer3_throughput_vs_load.svg'}")
    print(f"Wrote {out_root / 'STATUS.md'}")


if __name__ == "__main__":
    main()
