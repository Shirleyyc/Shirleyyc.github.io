#!/usr/bin/env python3
"""Run the closed-loop ready-gated correctness sweeps.

The script keeps the simulator invocation simple and validates the CSV traces
that define this experiment: BE ready transitions, delayed feedback timing,
TX scheduler masking, overshoot, and HOL/occupancy summaries.
"""

from __future__ import annotations

import argparse
import csv
import html
import subprocess
from pathlib import Path


BE_CLASS = 1


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def read_summary(path: Path) -> dict[str, float]:
    result: dict[str, float] = {}
    if not path.exists():
        return result
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            try:
                result[row["metric"]] = float(row["value"])
            except (KeyError, ValueError):
                pass
    return result


def run_case(repo: Path, booksim: Path, cfg: Path, out_dir: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}"]
    cmd.extend(f"{key}={value}" for key, value in overrides.items())
    subprocess.run(cmd, cwd=cfg.parent, check=True)


def validate_case(out_dir: Path, high: int, low: int, feedback_delay: int) -> dict[str, object]:
    ready = [
        r for r in read_rows(out_dir / "ready_events.csv")
        if int(r["class"]) == BE_CLASS
    ]
    units = [
        r for r in read_rows(out_dir / "formatted_unit_trace.csv")
        if int(r["class"]) == BE_CLASS
    ]
    summary = read_summary(out_dir / "summary_metrics.csv")

    ready_off = [r for r in ready if int(r["ready"]) == 0]
    ready_on = [r for r in ready if int(r["ready"]) == 1]
    off_trigger_ok = all(int(r["occupancy"]) >= high for r in ready_off)
    on_trigger_ok = all(int(r["occupancy"]) <= low for r in ready_on)
    delay_ok = all(
        int(r["feedback_arrival_time"]) - int(r["feedback_send_time"]) == feedback_delay
        for r in ready
    )

    gating_violations = 0
    for off in ready_off:
        adapter = off["adapter"]
        # A flow-control update generated in one cycle is consumed by the peer
        # scheduler on the next Evaluate pass, even with zero channel latency.
        tx_observe_time = int(off["feedback_arrival_time"]) + 1
        following_on = [
            int(r["feedback_arrival_time"]) for r in ready_on
            if r["adapter"] == adapter and int(r["time"]) > int(off["time"])
        ]
        on_arrival = min(following_on) if following_on else None
        for unit in units:
            grant = int(unit["scheduler_grant_time"])
            if unit["adapter"] != adapter:
                continue
            if grant <= tx_observe_time:
                continue
            if on_arrival is not None and grant >= on_arrival:
                continue
            gating_violations += 1

    return {
        "ready_off_events": len(ready_off),
        "ready_on_events": len(ready_on),
        "ready_trigger_ok": int(off_trigger_ok and on_trigger_ok),
        "feedback_delay_ok": int(delay_ok),
        "scheduler_gating_violations": gating_violations,
        "max_rxq_occupancy": summary.get("max_rxq_occupancy", -1),
        "max_overshoot_after_ready_off": summary.get("max_overshoot_after_ready_off", -1),
        "hol_blocking_event_count": summary.get("hol_blocking_event_count", -1),
        "ready_off_total_duration": summary.get("ready_off_total_duration", -1),
    }


def write_summary(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _num(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _txt(x: float, y: float, text: object, size: int = 12,
         anchor: str = "middle", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" '
        f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
        f'{html.escape(str(text))}</text>'
    )


def _line(x1: float, y1: float, x2: float, y2: float,
          color: str = "#333", width: float = 1.0, dash: str = "") -> str:
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{width}"{dash_attr}/>')


def write_line_svg(path: Path, title: str, x_label: str, y_label: str,
                   points: list[tuple[float, float]], color: str = "#1f77b4") -> None:
    width, height = 720, 420
    x0, x1 = 76, 680
    y0, y1 = 54, 350
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    xmin, xmax = min(xs) if xs else 0.0, max(xs) if xs else 1.0
    ymin, ymax = 0.0, max([1.0] + ys) * 1.12
    if xmax == xmin:
      xmax = xmin + 1.0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 28, title, 16, weight="bold"),
        _line(x0, y1, x1, y1, "#222", 1.2),
        _line(x0, y0, x0, y1, "#222", 1.2),
    ]
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(_line(x0, y, x1, y, "#ddd", 0.8))
        parts.append(_txt(x0 - 8, y + 4, f"{ymax * frac:.0f}", 10, anchor="end"))
    prev = None
    for x, yv in points:
        px = x0 + (x1 - x0) * ((x - xmin) / (xmax - xmin))
        py = y1 - (y1 - y0) * ((yv - ymin) / (ymax - ymin))
        if prev:
            parts.append(_line(prev[0], prev[1], px, py, color, 1.8))
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{color}"/>')
        parts.append(_txt(px, y1 + 18, f"{x:g}", 10))
        prev = (px, py)
    parts.append(_txt((x0 + x1) / 2, height - 22, x_label, 12))
    parts.append(_txt(24, (y0 + y1) / 2, y_label, 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def write_waveform_svg(path: Path, case_dir: Path, target_class: int, high: int, low: int) -> None:
    rows = [
        r for r in read_rows(case_dir / "per_class_timeseries.csv")
        if int(r.get("class", -1)) == target_class
    ]
    if not rows:
        return
    width, height = 880, 420
    x0, x1 = 76, 836
    y0, y1 = 54, 330
    tmin = _num(rows[0]["time"])
    tmax = max(tmin + 1.0, _num(rows[-1]["time"]))
    qmax = max(high + 1.0, max(_num(r["rxq_occupancy"]) for r in rows) + 1.0)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 28, "Ready-gate waveform: BE RXQ occupancy and ready", 16, weight="bold"),
        _line(x0, y1, x1, y1, "#222", 1.2),
        _line(x0, y0, x0, y1, "#222", 1.2),
    ]
    for value, color, label in ((high, "#d95f02", "H"), (low, "#7570b3", "L")):
        y = y1 - (y1 - y0) * (value / qmax)
        parts.append(_line(x0, y, x1, y, color, 1.4, "6 4"))
        parts.append(_txt(x1 - 4, y - 5, f"{label}={value}", 11, anchor="end"))
    prev_q = None
    prev_r = None
    ready_y0 = y1 + 54
    ready_amp = 34
    for r in rows:
        t = _num(r["time"])
        px = x0 + (x1 - x0) * ((t - tmin) / (tmax - tmin))
        q = _num(r["rxq_occupancy"])
        py = y1 - (y1 - y0) * (q / qmax)
        ready = _num(r["ready"])
        ry = ready_y0 - ready_amp * ready
        if prev_q:
            parts.append(_line(prev_q[0], prev_q[1], px, py, "#1f77b4", 1.4))
        if prev_r:
            parts.append(_line(prev_r[0], prev_r[1], px, prev_r[1], "#2ca02c", 1.2))
            parts.append(_line(px, prev_r[1], px, ry, "#2ca02c", 1.2))
        prev_q = (px, py)
        prev_r = (px, ry)
    parts.append(_txt(x0, y0 - 12, "RXQ occupancy", 11, anchor="start"))
    parts.append(_txt(x0, ready_y0 - ready_amp - 6, "ready", 11, anchor="start"))
    parts.append(_txt((x0 + x1) / 2, height - 24, "cycle", 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def write_svg_figures(out_root: Path, rows: list[dict[str, object]]) -> None:
    fb_rows = sorted([r for r in rows if r["sweep"] == "feedback_delay"],
                     key=lambda r: int(r["feedback_delay"]))
    slack_rows = sorted([r for r in rows if r["sweep"] == "watermark_slack"],
                        key=lambda r: int(r["slack"]))
    if fb_rows:
        write_line_svg(
            out_root / "fig_1b_overshoot_vs_feedback_delay.svg",
            "Overshoot after ready-off vs feedback delay",
            "feedback delay cycles",
            "overshoot UCIe units",
            [(float(r["feedback_delay"]), _num(r["max_overshoot_after_ready_off"])) for r in fb_rows],
        )
        baseline = next((r for r in fb_rows if int(r["feedback_delay"]) == 16), fb_rows[len(fb_rows) // 2])
        write_waveform_svg(out_root / "fig_1a_ready_gate_waveform.svg",
                           Path(str(baseline["out_dir"])), BE_CLASS,
                           int(baseline["high"]), int(baseline["low"]))
    if slack_rows:
        write_line_svg(
            out_root / "fig_1c_hol_vs_watermark_slack.svg",
            "HOL blocking vs watermark slack",
            "slack C-H UCIe units",
            "HOL blocking events",
            [(float(r["slack"]), _num(r["hol_blocking_event_count"])) for r in slack_rows],
            "#d62728",
        )


def maybe_plot(out_root: Path, rows: list[dict[str, object]]) -> None:
    try:
        import matplotlib.pyplot as plt  # type: ignore
    except Exception:
        return

    fb_rows = [r for r in rows if r["sweep"] == "feedback_delay"]
    slack_rows = [r for r in rows if r["sweep"] == "watermark_slack"]
    if fb_rows:
        fb_rows.sort(key=lambda r: int(r["feedback_delay"]))
        plt.figure()
        plt.plot([int(r["feedback_delay"]) for r in fb_rows],
                 [float(r["max_overshoot_after_ready_off"]) for r in fb_rows],
                 marker="o")
        plt.xlabel("feedback delay (cycles)")
        plt.ylabel("measured overshoot (UCIe units)")
        plt.grid(True)
        plt.tight_layout()
        plt.savefig(out_root / "fig_b_overshoot_vs_feedback_delay.png")
        plt.close()
    if slack_rows:
        slack_rows.sort(key=lambda r: int(r["slack"]))
        plt.figure()
        plt.plot([int(r["slack"]) for r in slack_rows],
                 [float(r["hol_blocking_event_count"]) for r in slack_rows],
                 marker="o")
        plt.xlabel("watermark slack C-H (UCIe units)")
        plt.ylabel("HOL blocking events")
        plt.grid(True)
        plt.tight_layout()
        plt.savefig(out_root / "fig_c_hol_vs_slack.png")
        plt.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_ready_gate_correctness")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / "ucie_ready_gate_correctness.cfg"
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, object]] = []
    capacity = 16
    low = 4

    for delay in [0, 4, 8, 16, 32]:
        case = out_root / f"ready_gate_fb_{delay}"
        overrides = {
            "ucie_ready_feedback_delay": str(delay),
            "ucie_rx_buffer_size": str(capacity),
            "ucie_rxq_high_watermark": "12",
            "ucie_rxq_low_watermark": str(low),
        }
        run_case(repo, booksim, cfg, case, overrides)
        row = validate_case(case, high=12, low=low, feedback_delay=delay)
        row.update({"sweep": "feedback_delay", "feedback_delay": delay,
                    "capacity": capacity, "high": 12, "low": low,
                    "slack": capacity - 12, "be_unpack_delay": 12,
                    "out_dir": str(case)})
        rows.append(row)

    for high in [15, 12, 8]:
        case = out_root / f"ready_gate_slack_{capacity - high}"
        be_unpack_delay = 32 if high == 15 else 12
        overrides = {
            "ucie_ready_feedback_delay": "16",
            "ucie_rx_buffer_size": str(capacity),
            "ucie_rxq_high_watermark": str(high),
            "ucie_rxq_low_watermark": str(low),
            "ucie_unpack_delay_by_class": f"{{1,{be_unpack_delay}}}",
        }
        run_case(repo, booksim, cfg, case, overrides)
        row = validate_case(case, high=high, low=low, feedback_delay=16)
        row.update({"sweep": "watermark_slack", "feedback_delay": 16,
                    "capacity": capacity, "high": high, "low": low,
                    "slack": capacity - high, "be_unpack_delay": be_unpack_delay,
                    "out_dir": str(case)})
        rows.append(row)

    write_summary(out_root / "ready_gate_correctness_summary.csv", rows)
    write_svg_figures(out_root, rows)
    maybe_plot(out_root, rows)
    print(f"Wrote {out_root / 'ready_gate_correctness_summary.csv'}")
    print("Figures: fig_1a_ready_gate_waveform.svg, fig_1b_overshoot_vs_feedback_delay.svg, fig_1c_hol_vs_watermark_slack.svg")


if __name__ == "__main__":
    main()
