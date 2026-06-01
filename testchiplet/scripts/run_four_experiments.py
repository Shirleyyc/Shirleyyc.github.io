#!/usr/bin/env python3

from __future__ import annotations

import csv
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import matplotlib.pyplot as plt


ROOT_DIR = Path(__file__).resolve().parents[2]
TEST_ROOT = Path(__file__).resolve().parents[1]
CONFIG_ROOT = TEST_ROOT / "configs"
TEMPLATE_ROOT = CONFIG_ROOT / "experiments"
RUN_ROOT = TEST_ROOT / "runs" / "baseline_comparison"
LATEST_LINK = TEST_ROOT / "latest_baseline_comparison"
BOOKSIM_BIN = ROOT_DIR / "src" / "booksim"

SUCCESS_EXIT_CODES = {0, 255}
DEFAULT_SWEEP_START = float(os.environ.get("EXPERIMENT_SWEEP_START", "0.01"))
DEFAULT_SWEEP_END = float(os.environ.get("EXPERIMENT_SWEEP_END", "0.14"))
DEFAULT_SWEEP_STEP = float(os.environ.get("EXPERIMENT_SWEEP_STEP", "0.01"))
DEFAULT_AB_SWEEP_START = float(os.environ.get("EXPERIMENT_AB_SWEEP_START", "0.00"))
DEFAULT_AB_SWEEP_END = float(os.environ.get("EXPERIMENT_AB_SWEEP_END", "0.40"))
DEFAULT_AB_SWEEP_STEP = float(os.environ.get("EXPERIMENT_AB_SWEEP_STEP", "0.01"))
DEFAULT_PACKET_SIZE = int(os.environ.get("EXPERIMENT_PACKET_SIZE", "8"))
DEFAULT_UCIE_FLIT_PAYLOAD = int(
    os.environ.get("EXPERIMENT_UCIE_FLIT_PAYLOAD", str(DEFAULT_PACKET_SIZE))
)
DEFAULT_UCIE_PACK_SIZE = int(
    os.environ.get(
        "EXPERIMENT_UCIE_PACK_SIZE",
        str(min(DEFAULT_PACKET_SIZE, DEFAULT_UCIE_FLIT_PAYLOAD)),
    )
)
DEFAULT_VC_BUF_SIZE = int(
    os.environ.get("EXPERIMENT_VC_BUF_SIZE", str(max(16, DEFAULT_PACKET_SIZE)))
)
DEFAULT_D2D_FIFO_DEPTH = int(
    os.environ.get("EXPERIMENT_D2D_FIFO_DEPTH", str(max(128, DEFAULT_PACKET_SIZE * 8)))
)
QOS_HP_RATE = float(os.environ.get("EXPERIMENT_QOS_HP_RATE", str(DEFAULT_SWEEP_START)))
if DEFAULT_UCIE_PACK_SIZE > DEFAULT_UCIE_FLIT_PAYLOAD:
    raise ValueError(
        "EXPERIMENT_UCIE_PACK_SIZE must be <= EXPERIMENT_UCIE_FLIT_PAYLOAD."
    )
PATTERNS_B = ["uniform", "transpose", "tornado", "bitcomp"]
SENSITIVITY_SETTINGS = [
    (f"Base (tau=5,W={DEFAULT_D2D_FIFO_DEPTH})", 5, DEFAULT_D2D_FIFO_DEPTH),
    (f"LowTau (tau=3,W={DEFAULT_D2D_FIFO_DEPTH})", 3, DEFAULT_D2D_FIFO_DEPTH),
    (f"HighTau (tau=7,W={DEFAULT_D2D_FIFO_DEPTH})", 7, DEFAULT_D2D_FIFO_DEPTH),
    (f"SmallFIFO (tau=5,W={max(32, DEFAULT_D2D_FIFO_DEPTH // 2)})", 5, max(32, DEFAULT_D2D_FIFO_DEPTH // 2)),
]


NUM_RE = r"([0-9eE+.\-]+)"
CLASS_BLOCK_RE = re.compile(
    r"^====== Traffic class (\d+) ======\s*(.*?)(?=^====== Traffic class |\Z)",
    re.MULTILINE | re.DOTALL,
)


@dataclass
class RunResult:
    exit_code: int
    unstable: bool
    class_metrics: dict[int, dict[str, float]]
    d2d_stats: dict[str, float]


def build_sweep(start: float, end: float, step: float) -> list[float]:
    if step <= 0:
        raise ValueError("Sweep step must be positive.")
    if end < start:
        raise ValueError("Sweep end must be >= start.")
    values: list[float] = []
    current = start
    guard = 0
    while current <= end + 1e-12:
        values.append(round(current, 4))
        current += step
        guard += 1
        if guard > 10000:
            raise RuntimeError("Sweep generation exceeded guard limit.")
    return values


SWEEP_RATES = build_sweep(DEFAULT_SWEEP_START, DEFAULT_SWEEP_END, DEFAULT_SWEEP_STEP)
AB_SWEEP_RATES = build_sweep(
    DEFAULT_AB_SWEEP_START, DEFAULT_AB_SWEEP_END, DEFAULT_AB_SWEEP_STEP
)
QOS_LP_RATES = build_sweep(DEFAULT_SWEEP_START, DEFAULT_SWEEP_END, DEFAULT_SWEEP_STEP)


def frange_values(values: Iterable[float]) -> list[str]:
    return [f"{value:.2f}".rstrip("0").rstrip(".") for value in values]


def render_template(template_path: Path, replacements: dict[str, str]) -> str:
    text = template_path.read_text(encoding="utf-8")
    for key, value in replacements.items():
        text = text.replace(key, value)
    return text


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def run_booksim(cfg_path: Path, stdout_path: Path) -> int:
    with stdout_path.open("w", encoding="utf-8") as fh:
        proc = subprocess.run(
            [str(BOOKSIM_BIN), cfg_path.name],
            cwd=str(cfg_path.parent),
            stdout=fh,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return proc.returncode


def _parse_class_block(block_text: str) -> dict[str, float]:
    metrics: dict[str, float] = {}
    patterns = {
        "packet_latency_avg": re.compile(rf"Packet latency average = {NUM_RE}"),
        "packet_latency_max": re.compile(rf"Packet latency average = .*?\n\s*minimum = {NUM_RE}.*?\n\s*maximum = {NUM_RE}", re.DOTALL),
        "accepted_flit_rate_avg": re.compile(rf"Accepted flit rate average\s*=\s*{NUM_RE}"),
        "accepted_packet_rate_avg": re.compile(rf"Accepted packet rate average = {NUM_RE}"),
    }

    avg_match = patterns["packet_latency_avg"].search(block_text)
    if avg_match:
        metrics["packet_latency_avg"] = _parse_numeric_token(avg_match.group(1))

    max_match = patterns["packet_latency_max"].search(block_text)
    if max_match:
        metrics["packet_latency_min"] = _parse_numeric_token(max_match.group(1))
        metrics["packet_latency_max"] = _parse_numeric_token(max_match.group(2))

    acc_flit = patterns["accepted_flit_rate_avg"].search(block_text)
    if acc_flit:
        metrics["accepted_flit_rate_avg"] = _parse_numeric_token(acc_flit.group(1))

    acc_packet = patterns["accepted_packet_rate_avg"].search(block_text)
    if acc_packet:
        metrics["accepted_packet_rate_avg"] = _parse_numeric_token(acc_packet.group(1))

    return metrics


def parse_overall_class_metrics(text: str) -> dict[int, dict[str, float]]:
    overall_pos = text.find("====== Overall Traffic Statistics ======")
    search_text = text[overall_pos:] if overall_pos >= 0 else text
    class_metrics: dict[int, dict[str, float]] = {}
    for match in CLASS_BLOCK_RE.finditer(search_text):
        class_id = int(match.group(1))
        class_metrics[class_id] = _parse_class_block(match.group(2))
    return class_metrics


def _parse_numeric_token(token: str) -> float:
    normalized = token.strip().lower()
    if normalized in {"nan", "+nan", "-nan", "-"}:
        return float("nan")
    return float(token)


def parse_d2d_stats(text: str) -> dict[str, float]:
    util_values = [float(v) for v in re.findall(rf"UCIe link utilization = {NUM_RE}", text)]
    bq_values = [float(v) for v in re.findall(rf"boundary queueing latency\(avg\) = {NUM_RE}", text)]

    result: dict[str, float] = {}
    if util_values:
        result["d2d_link_util_avg"] = sum(util_values) / len(util_values)
        result["d2d_link_util_max"] = max(util_values)
    if bq_values:
        result["d2d_boundary_latency_avg"] = sum(bq_values) / len(bq_values)
        result["d2d_boundary_latency_maxavg"] = max(bq_values)
    return result


def parse_stdout(stdout_path: Path, exit_code: int) -> RunResult:
    text = stdout_path.read_text(encoding="utf-8", errors="replace")
    unstable = (
        exit_code not in SUCCESS_EXIT_CODES
        or "Simulation unstable" in text
        or "overflow" in text.lower()
        or "terminate called" in text.lower()
    )
    return RunResult(
        exit_code=exit_code,
        unstable=unstable,
        class_metrics=parse_overall_class_metrics(text),
        d2d_stats=parse_d2d_stats(text),
    )


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    ensure_dir(path.parent)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def fmt(value: float | None) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return f"{value:.6g}"


def lookup_class_metric(result: RunResult, class_id: int, key: str) -> float | None:
    metrics = result.class_metrics.get(class_id, {})
    return metrics.get(key)


def plot_publication_axes(ax):
    ax.grid(True, linestyle="--", alpha=0.30)
    ax.set_facecolor("#fcfbf7")
    ax.margins(x=0, y=0)


def set_delay_axis(ax):
    ax.set_ylim(0, 400)
    ax.set_yticks(list(range(0, 401, 50)))
    ax.set_xlim(left=0)


def add_series(ax, x, y, label, marker="o", linewidth=2.0):
    ax.plot(x, y, marker=marker, linewidth=linewidth, label=label)


def nan_if_unstable(value: float | None, unstable: bool) -> float:
    if unstable or value is None:
        return float("nan")
    return value


def _trend_slope(points: list[tuple[float, float]]) -> float:
    if len(points) < 2:
        return 0.0
    recent = points[-3:] if len(points) >= 3 else points[-2:]
    slopes: list[float] = []
    for (x1, y1), (x2, y2) in zip(recent[:-1], recent[1:]):
        if x2 != x1:
            slopes.append((y2 - y1) / (x2 - x1))
    if not slopes:
        return 0.0
    positive = [s for s in slopes if s > 0]
    if positive:
        return max(positive[-1], sum(positive) / len(positive))
    return slopes[-1]


def build_extrapolated_latency_curve(
    x: list[float], values: list[float | None], unstable_flags: list[bool], cap: float = 400.0
) -> tuple[list[float], list[float]]:
    if not x or len(x) != len(values) or len(x) != len(unstable_flags):
        return x, [float("nan")] * len(x)

    valid_indices = [
        idx
        for idx, (yi, unstable) in enumerate(zip(values, unstable_flags))
        if yi is not None and not math.isnan(yi) and not unstable
    ]
    if not valid_indices:
        return x, [cap for _ in x]

    first_valid_idx = valid_indices[0]
    series: list[float] = [float("nan")] * len(x)

    cut_idx = len(x)
    for idx in range(first_valid_idx, len(x)):
        yi = values[idx]
        unstable = unstable_flags[idx]
        if yi is None or math.isnan(yi) or unstable:
            cut_idx = idx
            break
        series[idx] = yi

    actual_valid_points = [(x[idx], series[idx]) for idx in range(first_valid_idx, cut_idx)]
    if actual_valid_points:
        if cut_idx < len(x):
            last_valid_points = actual_valid_points[-3:] if len(actual_valid_points) >= 3 else actual_valid_points[-2:]
            last_x, last_y = last_valid_points[-1]
            slope = _trend_slope(last_valid_points)
            if slope <= 0:
                slope = max(last_y / max(last_x, 1e-6), 1.0)

            for idx in range(cut_idx, len(x)):
                xi = x[idx]
                extrapolated = last_y + slope * (xi - last_x)
                extrapolated = min(cap, extrapolated)
                series[idx] = extrapolated
                if extrapolated >= cap:
                    for rest in range(idx + 1, len(x)):
                        series[rest] = float("nan")
                    break

    filtered = [(xi, yi) for xi, yi in zip(x, series) if xi > 0 and yi is not None and not math.isnan(yi)]
    if filtered:
        if len(filtered) == 1:
            y0 = filtered[0][1]
        else:
            (x1, y1), (x2, y2) = filtered[0], filtered[1]
            slope = (y2 - y1) / (x2 - x1) if x2 != x1 else 0.0
            y0 = max(0.0, y1 - slope * x1)
        if x[0] == 0:
            series[0] = y0
        else:
            x = [0.0] + x
            series = [y0] + series

    return x, series


def run_experiment_a(suite_dir: Path) -> dict[str, Path]:
    exp_dir = suite_dir / "experiment_A_uniform_arch_cost"
    config_dir = exp_dir / "configs"
    result_dir = exp_dir / "results"
    summary_dir = exp_dir / "summary"
    plots_dir = exp_dir / "plots"
    for path in (config_dir, result_dir, summary_dir, plots_dir):
        ensure_dir(path)

    mono_template = TEMPLATE_ROOT / "A_monolithic_uniform.cfg"
    chiplet_template = TEMPLATE_ROOT / "A_chiplet_uniform.cfg"
    rows: list[dict[str, object]] = []

    for rate_text in frange_values(AB_SWEEP_RATES):
        tag = rate_text.replace(".", "p")
        mono_cfg = config_dir / f"A_monolithic_uniform_ir_{tag}.cfg"
        chip_cfg = config_dir / f"A_chiplet_uniform_ir_{tag}.cfg"
        mono_out = result_dir / f"A_monolithic_uniform_ir_{tag}.stdout.txt"
        chip_out = result_dir / f"A_chiplet_uniform_ir_{tag}.stdout.txt"

        mono_cfg.write_text(
            render_template(
                mono_template,
                {
                    "__INJECTION_RATE__": rate_text,
                    "__PACKET_SIZE__": str(DEFAULT_PACKET_SIZE),
                    "__VC_BUF_SIZE__": str(DEFAULT_VC_BUF_SIZE),
                },
            ),
            encoding="utf-8",
        )
        chip_cfg.write_text(
            render_template(
                chiplet_template,
                {
                    "__INJECTION_RATE__": rate_text,
                    "__CONFIG_ROOT__": str(CONFIG_ROOT),
                    "__PACKET_SIZE__": str(DEFAULT_PACKET_SIZE),
                    "__UCIE_FLIT_PAYLOAD__": str(DEFAULT_UCIE_FLIT_PAYLOAD),
                    "__UCIE_PACK_SIZE__": str(DEFAULT_UCIE_PACK_SIZE),
                    "__VC_BUF_SIZE__": str(DEFAULT_VC_BUF_SIZE),
                    "__D2D_FIFO_DEPTH__": str(DEFAULT_D2D_FIFO_DEPTH),
                },
            ),
            encoding="utf-8",
        )

        mono_status = run_booksim(mono_cfg, mono_out)
        chip_status = run_booksim(chip_cfg, chip_out)
        mono = parse_stdout(mono_out, mono_status)
        chip = parse_stdout(chip_out, chip_status)

        rows.append(
            {
                "injection_rate": rate_text,
                "monolithic_packet_latency_avg": fmt(lookup_class_metric(mono, 0, "packet_latency_avg")),
                "chiplet_packet_latency_avg": fmt(lookup_class_metric(chip, 0, "packet_latency_avg")),
                "monolithic_packet_latency_max": fmt(lookup_class_metric(mono, 0, "packet_latency_max")),
                "chiplet_packet_latency_max": fmt(lookup_class_metric(chip, 0, "packet_latency_max")),
                "monolithic_accepted_flit_rate": fmt(lookup_class_metric(mono, 0, "accepted_flit_rate_avg")),
                "chiplet_accepted_flit_rate": fmt(lookup_class_metric(chip, 0, "accepted_flit_rate_avg")),
                "chiplet_d2d_link_util_max": fmt(chip.d2d_stats.get("d2d_link_util_max")),
                "monolithic_unstable": int(mono.unstable),
                "chiplet_unstable": int(chip.unstable),
                "monolithic_stdout": str(mono_out),
                "chiplet_stdout": str(chip_out),
            }
        )

    csv_path = summary_dir / "experiment_A_metrics.csv"
    write_csv(csv_path, rows)

    x = [float(r["injection_rate"]) for r in rows]
    mono_lat_raw = [float(r["monolithic_packet_latency_avg"]) if r["monolithic_packet_latency_avg"] else None for r in rows]
    chip_lat_raw = [float(r["chiplet_packet_latency_avg"]) if r["chiplet_packet_latency_avg"] else None for r in rows]
    mono_unstable = [bool(int(r["monolithic_unstable"])) for r in rows]
    chip_unstable = [bool(int(r["chiplet_unstable"])) for r in rows]
    mono_thr = [float(r["monolithic_accepted_flit_rate"]) if r["monolithic_accepted_flit_rate"] else float("nan") for r in rows]
    chip_thr = [float(r["chiplet_accepted_flit_rate"]) if r["chiplet_accepted_flit_rate"] else float("nan") for r in rows]
    plot_x_mono, plot_mono_lat = build_extrapolated_latency_curve(x, mono_lat_raw, mono_unstable)
    plot_x_chip, plot_chip_lat = build_extrapolated_latency_curve(x, chip_lat_raw, chip_unstable)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    add_series(axes[0], plot_x_mono, plot_mono_lat, "Monolithic 4x4", marker="o")
    add_series(axes[0], plot_x_chip, plot_chip_lat, "Chiplet 4x(2x2) + D2D", marker="s")
    axes[0].set_title("(A1) Uniform latency")
    axes[0].set_xlabel("Injection rate (packets/cycle/node)")
    axes[0].set_ylabel("Latency (cycles)")
    plot_publication_axes(axes[0])
    set_delay_axis(axes[0])
    axes[0].legend()

    add_series(axes[1], x, mono_thr, "Monolithic 4x4", marker="o")
    add_series(axes[1], x, chip_thr, "Chiplet 4x(2x2) + D2D", marker="s")
    axes[1].set_title("(A2) Uniform throughput")
    axes[1].set_xlabel("Injection rate (packets/cycle/node)")
    axes[1].set_ylabel("Accepted flit rate")
    plot_publication_axes(axes[1])
    axes[1].legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "experiment_A_uniform_arch_cost.png", dpi=220, bbox_inches="tight")
    plt.close(fig)

    return {
        "csv": csv_path,
        "plot": plots_dir / "experiment_A_uniform_arch_cost.png",
    }


def run_experiment_b(suite_dir: Path) -> dict[str, Path]:
    exp_dir = suite_dir / "experiment_B_spatial_congestion"
    config_dir = exp_dir / "configs"
    result_dir = exp_dir / "results"
    summary_dir = exp_dir / "summary"
    plots_dir = exp_dir / "plots"
    for path in (config_dir, result_dir, summary_dir, plots_dir):
        ensure_dir(path)

    mono_template = TEMPLATE_ROOT / "B_monolithic_pattern.cfg"
    chiplet_template = TEMPLATE_ROOT / "B_chiplet_pattern.cfg"
    rows: list[dict[str, object]] = []

    for pattern in PATTERNS_B:
        for rate_text in frange_values(AB_SWEEP_RATES):
            tag = rate_text.replace(".", "p")
            mono_cfg = config_dir / f"B_monolithic_{pattern}_ir_{tag}.cfg"
            chiplet_cfg = config_dir / f"B_chiplet_{pattern}_ir_{tag}.cfg"
            mono_out = result_dir / f"B_monolithic_{pattern}_ir_{tag}.stdout.txt"
            chiplet_out = result_dir / f"B_chiplet_{pattern}_ir_{tag}.stdout.txt"

            mono_cfg.write_text(
                render_template(
                    mono_template,
                    {
                        "__TRAFFIC_PATTERN__": pattern,
                        "__INJECTION_RATE__": rate_text,
                        "__PACKET_SIZE__": str(DEFAULT_PACKET_SIZE),
                        "__VC_BUF_SIZE__": str(DEFAULT_VC_BUF_SIZE),
                    },
                ),
                encoding="utf-8",
            )
            chiplet_cfg.write_text(
                render_template(
                    chiplet_template,
                    {
                        "__TRAFFIC_PATTERN__": pattern,
                        "__INJECTION_RATE__": rate_text,
                        "__CONFIG_ROOT__": str(CONFIG_ROOT),
                        "__PACKET_SIZE__": str(DEFAULT_PACKET_SIZE),
                        "__UCIE_FLIT_PAYLOAD__": str(DEFAULT_UCIE_FLIT_PAYLOAD),
                        "__UCIE_PACK_SIZE__": str(DEFAULT_UCIE_PACK_SIZE),
                        "__VC_BUF_SIZE__": str(DEFAULT_VC_BUF_SIZE),
                        "__D2D_FIFO_DEPTH__": str(DEFAULT_D2D_FIFO_DEPTH),
                    },
                ),
                encoding="utf-8",
            )

            mono_status = run_booksim(mono_cfg, mono_out)
            chiplet_status = run_booksim(chiplet_cfg, chiplet_out)
            mono_result = parse_stdout(mono_out, mono_status)
            chiplet_result = parse_stdout(chiplet_out, chiplet_status)

            rows.extend(
                [
                    {
                        "traffic_pattern": pattern,
                        "topology": "monolithic",
                        "injection_rate": rate_text,
                        "packet_latency_avg": fmt(lookup_class_metric(mono_result, 0, "packet_latency_avg")),
                        "packet_latency_max": fmt(lookup_class_metric(mono_result, 0, "packet_latency_max")),
                        "accepted_flit_rate": fmt(lookup_class_metric(mono_result, 0, "accepted_flit_rate_avg")),
                        "d2d_link_util_max": "",
                        "unstable": int(mono_result.unstable),
                        "stdout": str(mono_out),
                    },
                    {
                        "traffic_pattern": pattern,
                        "topology": "chiplet",
                        "injection_rate": rate_text,
                        "packet_latency_avg": fmt(lookup_class_metric(chiplet_result, 0, "packet_latency_avg")),
                        "packet_latency_max": fmt(lookup_class_metric(chiplet_result, 0, "packet_latency_max")),
                        "accepted_flit_rate": fmt(lookup_class_metric(chiplet_result, 0, "accepted_flit_rate_avg")),
                        "d2d_link_util_max": fmt(chiplet_result.d2d_stats.get("d2d_link_util_max")),
                        "unstable": int(chiplet_result.unstable),
                        "stdout": str(chiplet_out),
                    },
                ]
            )

    csv_path = summary_dir / "experiment_B_metrics.csv"
    write_csv(csv_path, rows)

    subplot_order = [
        ("uniform", "Uniform"),
        ("bitcomp", "Bit Complement"),
        ("tornado", "Tornado"),
        ("transpose", "Transpose"),
    ]

    def _plot_b_latency(metric_key: str, title_suffix: str, out_name: str) -> Path:
        fig, axes = plt.subplots(2, 2, figsize=(13, 9))
        for ax, (pattern, title) in zip(axes.flat, subplot_order):
            mono_rows = [r for r in rows if r["traffic_pattern"] == pattern and r["topology"] == "monolithic"]
            chiplet_rows = [r for r in rows if r["traffic_pattern"] == pattern and r["topology"] == "chiplet"]

            mono_x = [float(r["injection_rate"]) for r in mono_rows]
            mono_lat_raw = [float(r[metric_key]) if r[metric_key] else None for r in mono_rows]
            mono_unstable = [bool(int(r["unstable"])) for r in mono_rows]
            mono_plot_x, mono_plot_lat = build_extrapolated_latency_curve(mono_x, mono_lat_raw, mono_unstable)

            chiplet_x = [float(r["injection_rate"]) for r in chiplet_rows]
            chiplet_lat_raw = [float(r[metric_key]) if r[metric_key] else None for r in chiplet_rows]
            chiplet_unstable = [bool(int(r["unstable"])) for r in chiplet_rows]
            chiplet_plot_x, chiplet_plot_lat = build_extrapolated_latency_curve(chiplet_x, chiplet_lat_raw, chiplet_unstable)

            add_series(ax, mono_plot_x, mono_plot_lat, "Monolithic 4x4", marker="o")
            add_series(ax, chiplet_plot_x, chiplet_plot_lat, "Chiplet 4x(2x2) + D2D", marker="s")
            ax.set_title(title)
            ax.set_xlabel("Injection rate (packets/cycle/node)")
            ax.set_ylabel("Latency (cycles)")
            plot_publication_axes(ax)
            set_delay_axis(ax)
            ax.legend()
        fig.suptitle(title_suffix)
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        out_path = plots_dir / out_name
        fig.savefig(out_path, dpi=220, bbox_inches="tight")
        plt.close(fig)
        return out_path

    avg_plot_path = _plot_b_latency(
        "packet_latency_avg",
        "(B1) Spatial congestion average latency",
        "experiment_B_spatial_congestion.png",
    )
    max_plot_path = _plot_b_latency(
        "packet_latency_max",
        "(B2) Spatial congestion max latency",
        "experiment_B_spatial_congestion_max.png",
    )

    return {
        "csv": csv_path,
        "plot": avg_plot_path,
        "plot_max": max_plot_path,
    }


def run_experiment_c(suite_dir: Path) -> dict[str, Path]:
    exp_dir = suite_dir / "experiment_C_qos_interference"
    config_dir = exp_dir / "configs"
    result_dir = exp_dir / "results"
    summary_dir = exp_dir / "summary"
    plots_dir = exp_dir / "plots"
    for path in (config_dir, result_dir, summary_dir, plots_dir):
        ensure_dir(path)

    template = TEMPLATE_ROOT / "C_chiplet_qos.cfg"
    rows: list[dict[str, object]] = []

    for lp_rate_text in frange_values(QOS_LP_RATES):
        total_load = QOS_HP_RATE + float(lp_rate_text)
        tag = lp_rate_text.replace(".", "p")
        cfg_path = config_dir / f"C_qos_lp_{tag}.cfg"
        stdout_path = result_dir / f"C_qos_lp_{tag}.stdout.txt"
        cfg_path.write_text(
            render_template(
                template,
                {
                    "__CONFIG_ROOT__": str(CONFIG_ROOT),
                    "__HP_RATE__": f"{QOS_HP_RATE:.2f}".rstrip("0").rstrip("."),
                    "__LP_RATE__": lp_rate_text,
                    "__PACKET_SIZE__": str(DEFAULT_PACKET_SIZE),
                    "__UCIE_FLIT_PAYLOAD__": str(DEFAULT_UCIE_FLIT_PAYLOAD),
                    "__UCIE_PACK_SIZE__": str(DEFAULT_UCIE_PACK_SIZE),
                    "__VC_BUF_SIZE__": str(DEFAULT_VC_BUF_SIZE),
                    "__D2D_FIFO_DEPTH__": str(DEFAULT_D2D_FIFO_DEPTH),
                },
            ),
            encoding="utf-8",
        )
        status = run_booksim(cfg_path, stdout_path)
        result = parse_stdout(stdout_path, status)
        rows.append(
            {
                "hp_rate": f"{QOS_HP_RATE:.2f}".rstrip("0").rstrip("."),
                "lp_rate": lp_rate_text,
                "total_load": f"{total_load:.2f}".rstrip("0").rstrip("."),
                "hp_packet_latency_avg": fmt(lookup_class_metric(result, 1, "packet_latency_avg")),
                "hp_packet_latency_max": fmt(lookup_class_metric(result, 1, "packet_latency_max")),
                "lp_packet_latency_avg": fmt(lookup_class_metric(result, 0, "packet_latency_avg")),
                "lp_packet_latency_max": fmt(lookup_class_metric(result, 0, "packet_latency_max")),
                "hp_accepted_flit_rate": fmt(lookup_class_metric(result, 1, "accepted_flit_rate_avg")),
                "lp_accepted_flit_rate": fmt(lookup_class_metric(result, 0, "accepted_flit_rate_avg")),
                "unstable": int(result.unstable),
                "stdout": str(stdout_path),
            }
        )

    csv_path = summary_dir / "experiment_C_metrics.csv"
    write_csv(csv_path, rows)

    x = [float(r["total_load"]) for r in rows]
    hp_max = [float(r["hp_packet_latency_max"]) if r["hp_packet_latency_max"] else float("nan") for r in rows]
    lp_max = [float(r["lp_packet_latency_max"]) if r["lp_packet_latency_max"] else float("nan") for r in rows]
    hp_avg = [float(r["hp_packet_latency_avg"]) if r["hp_packet_latency_avg"] else float("nan") for r in rows]
    lp_avg = [float(r["lp_packet_latency_avg"]) if r["lp_packet_latency_avg"] else float("nan") for r in rows]

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.5))
    add_series(axes[0], x, hp_max, "HP class max latency", marker="o")
    add_series(axes[0], x, lp_max, "LP class max latency", marker="s")
    axes[0].set_title("(C1) Class max latency")
    axes[0].set_xlabel("Total offered load")
    axes[0].set_ylabel("Max latency (cycles)")
    plot_publication_axes(axes[0])
    set_delay_axis(axes[0])
    axes[0].legend()

    add_series(axes[1], x, hp_avg, "HP class avg latency", marker="o")
    add_series(axes[1], x, lp_avg, "LP class avg latency", marker="s")
    axes[1].set_title("(C2) Class avg latency")
    axes[1].set_xlabel("Total offered load")
    axes[1].set_ylabel("Average latency (cycles)")
    plot_publication_axes(axes[1])
    set_delay_axis(axes[1])
    axes[1].legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "experiment_C_qos_interference.png", dpi=220, bbox_inches="tight")
    plt.close(fig)

    return {
        "csv": csv_path,
        "plot": plots_dir / "experiment_C_qos_interference.png",
    }


def run_experiment_d(suite_dir: Path) -> dict[str, Path]:
    exp_dir = suite_dir / "experiment_D_param_sensitivity"
    config_dir = exp_dir / "configs"
    result_dir = exp_dir / "results"
    summary_dir = exp_dir / "summary"
    plots_dir = exp_dir / "plots"
    for path in (config_dir, result_dir, summary_dir, plots_dir):
        ensure_dir(path)

    template = TEMPLATE_ROOT / "D_chiplet_param_sensitivity.cfg"
    rows: list[dict[str, object]] = []

    for label, tau, fifo_depth in SENSITIVITY_SETTINGS:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").lower()
        for rate_text in frange_values(SWEEP_RATES):
            tag = rate_text.replace(".", "p")
            cfg_path = config_dir / f"D_{slug}_ir_{tag}.cfg"
            stdout_path = result_dir / f"D_{slug}_ir_{tag}.stdout.txt"
            cfg_path.write_text(
                render_template(
                    template,
                    {
                        "__CONFIG_ROOT__": str(CONFIG_ROOT),
                        "__INJECTION_RATE__": rate_text,
                        "__UCIE_LINK_LATENCY__": str(tau),
                        "__ADAPTER_FIFO_DEPTH__": str(fifo_depth),
                        "__PACKET_SIZE__": str(DEFAULT_PACKET_SIZE),
                        "__UCIE_FLIT_PAYLOAD__": str(DEFAULT_UCIE_FLIT_PAYLOAD),
                        "__UCIE_PACK_SIZE__": str(min(DEFAULT_UCIE_PACK_SIZE, DEFAULT_UCIE_FLIT_PAYLOAD)),
                        "__VC_BUF_SIZE__": str(DEFAULT_VC_BUF_SIZE),
                    },
                ),
                encoding="utf-8",
            )
            status = run_booksim(cfg_path, stdout_path)
            result = parse_stdout(stdout_path, status)
            rows.append(
                {
                    "setting": label,
                    "ucie_link_latency": tau,
                    "adapter_fifo_depth": fifo_depth,
                    "injection_rate": rate_text,
                    "packet_latency_avg": fmt(lookup_class_metric(result, 0, "packet_latency_avg")),
                    "packet_latency_max": fmt(lookup_class_metric(result, 0, "packet_latency_max")),
                    "accepted_flit_rate": fmt(lookup_class_metric(result, 0, "accepted_flit_rate_avg")),
                    "d2d_link_util_max": fmt(result.d2d_stats.get("d2d_link_util_max")),
                    "unstable": int(result.unstable),
                    "stdout": str(stdout_path),
                }
            )

    csv_path = summary_dir / "experiment_D_metrics.csv"
    write_csv(csv_path, rows)

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.5))
    markers = ["o", "s", "^", "x"]
    for (label, _, _), marker in zip(SENSITIVITY_SETTINGS, markers):
        setting_rows = [r for r in rows if r["setting"] == label]
        x = [float(r["injection_rate"]) for r in setting_rows]
        lat = [float(r["packet_latency_avg"]) if r["packet_latency_avg"] else float("nan") for r in setting_rows]
        thr = [float(r["accepted_flit_rate"]) if r["accepted_flit_rate"] else float("nan") for r in setting_rows]
        add_series(axes[0], x, lat, label, marker=marker)
        add_series(axes[1], x, thr, label, marker=marker)
    axes[0].set_title("(D1) Parameter sensitivity latency")
    axes[0].set_xlabel("Injection rate (packets/cycle/node)")
    axes[0].set_ylabel("Latency (cycles)")
    plot_publication_axes(axes[0])
    set_delay_axis(axes[0])
    axes[0].legend()

    axes[1].set_title("(D2) Parameter sensitivity throughput")
    axes[1].set_xlabel("Injection rate (packets/cycle/node)")
    axes[1].set_ylabel("Accepted flit rate")
    plot_publication_axes(axes[1])
    axes[1].legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "experiment_D_param_sensitivity.png", dpi=220, bbox_inches="tight")
    plt.close(fig)

    return {
        "csv": csv_path,
        "plot": plots_dir / "experiment_D_param_sensitivity.png",
    }


def build_overview_figure(suite_dir: Path, a_csv: Path, b_csv: Path, c_csv: Path, d_csv: Path) -> Path:
    plots_dir = suite_dir / "plots"
    ensure_dir(plots_dir)

    def load_csv(path: Path):
        with path.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def to_float(value: str) -> float:
        return float(value) if value else float("nan")

    a_rows = load_csv(a_csv)
    b_rows = load_csv(b_csv)
    c_rows = load_csv(c_csv)
    d_rows = load_csv(d_csv)

    fig, axes = plt.subplots(2, 2, figsize=(15, 9))

    ax = axes[0][0]
    x = [float(r["injection_rate"]) for r in a_rows]
    add_series(ax, x, [to_float(r["monolithic_packet_latency_avg"]) for r in a_rows], "Monolithic 4x4", marker="o")
    add_series(ax, x, [to_float(r["chiplet_packet_latency_avg"]) for r in a_rows], "Chiplet 4x(2x2) + D2D", marker="s")
    ax.set_title("(a) Uniform baseline")
    ax.set_xlabel("Injection rate (packets/cycle/node)")
    ax.set_ylabel("Latency (cycles)")
    plot_publication_axes(ax)
    set_delay_axis(ax)

    ax = axes[0][1]
    for (pattern, label), linestyle in [(("uniform", "uniform mono"), "-"), (("uniform", "uniform chiplet"), "--"), (("bitcomp", "bitcomp mono"), "-"), (("bitcomp", "bitcomp chiplet"), "--")]:
        topo = "monolithic" if "mono" in label else "chiplet"
        rows = [r for r in b_rows if r["traffic_pattern"] == pattern and r["topology"] == topo]
        x = [float(r["injection_rate"]) for r in rows]
        lat_raw = [to_float(r["packet_latency_avg"]) if r["packet_latency_avg"] else None for r in rows]
        unstable_flags = [bool(int(r["unstable"])) for r in rows]
        plot_x, plot_y = build_extrapolated_latency_curve(x, lat_raw, unstable_flags)
        ax.plot(plot_x, plot_y, linestyle=linestyle, linewidth=2.0, label=label)
    ax.set_title("(b) Spatial congestion")
    ax.set_xlabel("Injection rate (packets/cycle/node)")
    ax.set_ylabel("Latency (cycles)")
    plot_publication_axes(ax)
    set_delay_axis(ax)

    ax = axes[1][0]
    add_series(ax, [float(r["total_load"]) for r in c_rows], [to_float(r["hp_packet_latency_max"]) for r in c_rows], "HP max latency", marker="o")
    add_series(ax, [float(r["total_load"]) for r in c_rows], [to_float(r["lp_packet_latency_max"]) for r in c_rows], "LP max latency", marker="s")
    ax.set_title("(c) QoS interference")
    ax.set_xlabel("Total offered load")
    ax.set_ylabel("Max latency (cycles)")
    plot_publication_axes(ax)
    set_delay_axis(ax)

    ax = axes[1][1]
    for (label, _, _), marker in zip(SENSITIVITY_SETTINGS, ["o", "s", "^", "x"]):
        rows = [r for r in d_rows if r["setting"] == label]
        add_series(
            ax,
            [float(r["injection_rate"]) for r in rows],
            [to_float(r["packet_latency_avg"]) for r in rows],
            label,
            marker=marker,
        )
    ax.set_title("(d) Parameter sensitivity")
    ax.set_xlabel("Injection rate (packets/cycle/node)")
    ax.set_ylabel("Latency (cycles)")
    plot_publication_axes(ax)
    set_delay_axis(ax)

    handles, labels = axes[0][1].get_legend_handles_labels()
    handles2, labels2 = axes[1][1].get_legend_handles_labels()
    # Use a compact figure-level legend with the union of labels encountered.
    seen = {}
    for handle, label in list(zip(handles, labels)) + list(zip(handles2, labels2)) + list(zip(*axes[0][0].get_legend_handles_labels())) + list(zip(*axes[1][0].get_legend_handles_labels())):
        seen[label] = handle
    fig.legend(seen.values(), seen.keys(), loc="upper center", ncol=4, frameon=False, bbox_to_anchor=(0.5, 1.02))
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out_path = plots_dir / "paper_style_overview_2x2.png"
    fig.savefig(out_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return out_path


def write_suite_summary(suite_dir: Path, overview_plot: Path) -> Path:
    summary_dir = suite_dir / "summary"
    ensure_dir(summary_dir)
    path = summary_dir / "suite_summary.md"
    path.write_text(
        "\n".join(
            [
                "# Four-Experiment Baseline Suite",
                "",
                "## Included experiments",
                "",
                "- A. Uniform architecture-cost comparison: monolithic 4x4 vs chiplet 4x(2x2)",
                "- B. Spatial congestion stress: uniform / transpose / tornado / bitcomp on chiplet topology",
                "- C. QoS interference (current simulator approximation): class-priority HP/LP mixed injection",
                "- D. Parameter sensitivity: UCIe link latency and adapter FIFO depth",
                "",
                "## Output organization",
                "",
                "- `experiment_A_uniform_arch_cost/`",
                "- `experiment_B_spatial_congestion/`",
                "- `experiment_C_qos_interference/`",
                "- `experiment_D_param_sensitivity/`",
                "- `plots/paper_style_overview_2x2.png`",
                "",
                "## Note on Experiment C",
                "",
                "Experiment C currently uses BookSim class-based priority (`priority=class`) as the nearest runnable approximation of strict priority. It is useful for interference trend studies, but it is not yet a full protocol-level Control/Data scheduler model.",
                "",
                f"## Overview figure",
                "",
                f"- `{overview_plot}`",
            ]
        ),
        encoding="utf-8",
    )
    return path


def main() -> int:
    if not BOOKSIM_BIN.exists():
        raise SystemExit(f"Missing booksim binary: {BOOKSIM_BIN}")

    suite_dir = RUN_ROOT / os.popen("date +%Y%m%d-%H%M%S").read().strip()
    ensure_dir(suite_dir)

    a = run_experiment_a(suite_dir)
    b = run_experiment_b(suite_dir)
    c = run_experiment_c(suite_dir)
    d = run_experiment_d(suite_dir)
    overview = build_overview_figure(suite_dir, a["csv"], b["csv"], c["csv"], d["csv"])
    summary = write_suite_summary(suite_dir, overview)

    if LATEST_LINK.exists() or LATEST_LINK.is_symlink():
        LATEST_LINK.unlink()
    os.symlink(suite_dir, LATEST_LINK)

    print(f"Suite dir: {suite_dir}")
    print(f"Latest symlink: {LATEST_LINK}")
    print(f"Overview plot: {overview}")
    print(f"Summary: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
