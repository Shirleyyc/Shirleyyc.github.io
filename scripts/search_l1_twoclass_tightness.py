#!/usr/bin/env python3
"""Search Layer-1 two-class tightness points.

This is a meta-runner around tune_l1_twoclass.py. It is intentionally
experiment-facing rather than simulator-facing: it sweeps adversarial phase,
load, packetization, and release/ready settings, then ranks cases by HP/BE
tightness under zero violations.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import subprocess
from pathlib import Path
from typing import Any


REPO = Path(__file__).resolve().parents[1]


def csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def fnum(x: object, default: float = 0.0) -> float:
    try:
        return float(str(x))
    except (TypeError, ValueError):
        return default


def inum(x: object, default: int = 0) -> int:
    try:
        return int(float(str(x)))
    except (TypeError, ValueError):
        return default


def metric_map(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in csv_rows(path):
        out[str(row.get("metric", ""))] = fnum(row.get("value", ""))
    return out


def ready_metrics(case_dir: Path) -> dict[str, Any]:
    be_dir = case_dir / "BE"
    ready_rows = csv_rows(be_dir / "ready_events.csv")
    ready_off = [r for r in ready_rows if str(r.get("class", "")) == "1" and str(r.get("ready", "")) == "0"]
    max_overshoot = 0
    for row in ready_rows:
        if str(row.get("class", "")) == "1":
            max_overshoot = max(max_overshoot, inum(row.get("overshoot", "0")))
    metrics = metric_map(be_dir / "summary_metrics.csv")
    return {
        "ready_event_count": len(ready_off),
        "overshoot": max(max_overshoot, inum(metrics.get("max_overshoot_after_ready_off", 0))),
        "max_rxq_occupancy": fnum(metrics.get("max_rxq_occupancy", 0)),
        "hol_blocking_event_count": inum(metrics.get("hol_blocking_event_count", 0)),
        "ready_off_total_duration": fnum(metrics.get("ready_off_total_duration", 0)),
    }


def flow_summary(case_dir: Path) -> dict[str, Any]:
    rows = csv_rows(case_dir / "l1_twoclass_summary.csv")
    by_flow = {r.get("flow", ""): r for r in rows}
    hp = by_flow.get("HP", {})
    be = by_flow.get("BE", {})
    out = {
        "HP_D_bound": fnum(hp.get("D_bound", "")),
        "HP_D_sim": fnum(hp.get("D_sim_max", "")),
        "HP_lambda": fnum(hp.get("tightness_ratio", "")),
        "HP_violations": inum(hp.get("violation_count", "")),
        "BE_D_bound": fnum(be.get("D_bound", "")),
        "BE_D_sim": fnum(be.get("D_sim_max", "")),
        "BE_lambda": fnum(be.get("tightness_ratio", "")),
        "BE_violations": inum(be.get("violation_count", "")),
    }
    out["min_lambda"] = min(out["HP_lambda"], out["BE_lambda"])
    out["violation_total"] = out["HP_violations"] + out["BE_violations"]
    out.update(ready_metrics(case_dir))
    return out


def run_tune(label: str, point: dict[str, Any], out_root: Path) -> dict[str, Any]:
    cmd = [
        "python3", str(REPO / "scripts" / "tune_l1_twoclass.py"),
        "--case-name", label,
        "--out-root", str(out_root),
        "--pack-timeout", str(point["pack_timeout"]),
        "--hp-period", str(point["hp_period"]),
        "--hp-burst", str(point["hp_burst"]),
        "--hp-phase", str(point["hp_phase"]),
        "--be-period", str(point["be_period"]),
        "--be-burst", str(point["be_burst"]),
        "--be-phase", str(point["be_phase"]),
        "--rho-hp", str(point["hp_burst"] / point["hp_period"]),
        "--rho-be", str(point["be_burst"] / point["be_period"]),
        "--sigma-hp", str(point["hp_burst"]),
        "--sigma-be", str(point["be_burst"]),
        "--unpack-hp", str(point["unpack_hp"]),
        "--unpack-be", str(point["unpack_be"]),
        "--rxq-cap", str(point["rxq_cap"]),
        "--h", str(point["h"]),
        "--l", str(point["l"]),
        "--t-fb", str(point["t_fb"]),
        "--payload-flits-per-unit", str(point["payload_flits_per_unit"]),
        "--be-gate-mode", str(point["be_gate_mode"]),
    ]
    subprocess.run(cmd, cwd=REPO, check=True)
    case_dir = out_root / label
    rec = {"label": label, **point, **flow_summary(case_dir), "case_dir": str(case_dir)}
    return rec


def e2e_points(preset: str) -> list[dict[str, Any]]:
    if preset == "smoke":
        packs = [12, 32]
        hp_periods = [10, 12, 14, 16]
        hp_bursts = [1]
        be_periods = [50]
        phases = [0, 8, 16]
        unpack_be = [8, 16]
    elif preset == "medium":
        packs = [8, 12, 24, 32]
        hp_periods = [10, 12, 14, 16, 18, 20]
        # Keep HP burst at 1 packet and raise rate by reducing period. This
        # stresses residual service without inflating sigma_hat as much as
        # multi-packet bursts.
        hp_bursts = [1]
        be_periods = [40, 50, 60]
        phases = [0, 4, 8, 12, 16, 24, 32]
        unpack_be = [4, 8, 12, 16]
    else:
        packs = [8, 12, 16, 24, 32]
        hp_periods = [8, 10, 12, 14, 16, 18, 20]
        hp_bursts = [1]
        be_periods = [40, 50, 60, 80]
        phases = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40]
        unpack_be = [4, 8, 12, 16]
    return [
        {
            "family": "e2e",
            "pack_timeout": pt,
            "hp_period": hp_p, "hp_burst": hp_b, "hp_phase": 0,
            "be_period": be_p, "be_burst": 1, "be_phase": ph,
            "unpack_hp": 1, "unpack_be": ub,
            "rxq_cap": 8, "h": 3, "l": 1, "t_fb": 4,
            "payload_flits_per_unit": 8,
            "be_gate_mode": "observed",
        }
        for pt, hp_p, hp_b, be_p, ph, ub in itertools.product(
            packs, hp_periods, hp_bursts, be_periods, phases, unpack_be)
    ]


def ready_points(preset: str) -> list[dict[str, Any]]:
    if preset == "smoke":
        packs = [32]
        hp_periods = [14, 16]
        # Gate-correctness should be stressed by higher BE arrival rate and
        # realistic RXQ sizing, not by artificial feedback delay or very slow
        # BE consumer. Keep T_fb fixed at the link-like baseline. Use BE
        # burstiness to create transient RXQ pressure without overloading the
        # long-term average rate.
        be_shapes = [(1, 40), (2, 80), (3, 120), (4, 160), (5, 200)]
        phases = [0, 4, 8, 12, 16]
        gates = [(8, 3, 1, 4), (16, 6, 2, 4), (16, 8, 4, 4)]
        unpack_be = [8]
    elif preset == "medium":
        packs = [24, 32]
        hp_periods = [12, 14, 16]
        be_shapes = [(1, 30), (1, 40), (2, 60), (2, 80), (3, 90), (3, 120), (4, 160), (5, 200)]
        phases = [0, 8, 16, 24]
        gates = [(8, 3, 1, 4), (8, 4, 2, 4), (16, 6, 2, 4), (16, 8, 4, 4)]
        unpack_be = [8]
    else:
        packs = [8, 12, 16, 24, 32]
        hp_periods = [10, 12, 14, 16, 18, 20]
        be_shapes = [(1, 25), (1, 30), (1, 40), (2, 50), (2, 60), (2, 80), (3, 75), (3, 90), (3, 120), (4, 160), (5, 200)]
        phases = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40]
        gates = [(8, 3, 1, 4), (8, 4, 2, 4), (16, 6, 2, 4), (16, 8, 4, 4), (16, 10, 5, 4)]
        unpack_be = [8]
    pts = []
    for pt, hp_p, be_shape, ph, gate, ub in itertools.product(packs, hp_periods, be_shapes, phases, gates, unpack_be):
        be_b, be_p = be_shape
        cap, h, l, tfb = gate
        pts.append({
            "family": "ready",
            "pack_timeout": pt,
            "hp_period": hp_p, "hp_burst": 1, "hp_phase": 0,
            "be_period": be_p, "be_burst": be_b, "be_phase": ph,
            "unpack_hp": 1, "unpack_be": ub,
            "rxq_cap": cap, "h": h, "l": l, "t_fb": tfb,
            "payload_flits_per_unit": 8,
            "be_gate_mode": "full",
        })
    return pts


def label_for(i: int, p: dict[str, Any]) -> str:
    return (
        f"{i:04d}_{p['family']}_pt{p['pack_timeout']}_hpP{p['hp_period']}"
        f"B{p['hp_burst']}_beP{p['be_period']}ph{p['be_phase']}"
        f"_ub{p['unpack_be']}_C{p['rxq_cap']}H{p['h']}L{p['l']}fb{p['t_fb']}"
    )


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def choose_best(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    safe = [r for r in rows if inum(r["violation_total"]) == 0]
    out: list[dict[str, Any]] = []
    e2e = [r for r in safe if r["family"] == "e2e" and fnum(r["HP_lambda"]) >= 0.65]
    if e2e:
        out.append({"selection": "best_e2e_case", **max(e2e, key=lambda r: fnum(r["BE_lambda"]))})
    ready = [
        r for r in safe
        if r["family"] == "ready" and inum(r["ready_event_count"]) > 0 and inum(r["overshoot"]) > 0
    ]
    if ready:
        out.append({"selection": "best_ready_gate_case", **max(ready, key=lambda r: fnum(r["BE_lambda"]))})
        out.append({"selection": "strongest_ready_gate_case", **max(
            ready,
            key=lambda r: (
                fnum(r["ready_off_total_duration"]),
                inum(r["ready_event_count"]),
                inum(r["overshoot"]),
                fnum(r["max_rxq_occupancy"]),
            ),
        )})
    if safe:
        out.append({"selection": "best_balanced_case", **max(safe, key=lambda r: fnum(r["min_lambda"]))})
    return out


def write_status(path: Path, rows: list[dict[str, Any]], best: list[dict[str, Any]]) -> None:
    safe = [r for r in rows if inum(r["violation_total"]) == 0]
    lines = [
        "# Layer1 Two-Class Tightness Search Status",
        "",
        f"- total cases: {len(rows)}",
        f"- safe cases: {len(safe)}",
        f"- violation cases: {len(rows) - len(safe)}",
        "",
        "## Best Cases",
        "",
    ]
    for row in best:
        lines.append(
            f"- {row['selection']}: {row['label']} "
            f"HP λ={fnum(row['HP_lambda']):.3f}, BE λ={fnum(row['BE_lambda']):.3f}, "
            f"min λ={fnum(row['min_lambda']):.3f}, ready_events={inum(row['ready_event_count'])}, "
            f"overshoot={inum(row['overshoot'])}"
        )
    if best:
        lines.extend([
            "",
            "## Interpretation",
            "",
            "- Use `best_e2e_case` for the Layer1-A paper delay-record figure.",
            "- Use `best_ready_gate_case` for Layer1-C closed-loop ready-gate evidence.",
            "- If BE λ remains below 0.6, the looseness is from analytical T_arb/T_gate conservatism, not missing phase search.",
        ])
    path.write_text("\n".join(lines) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-root", default="runs/layer1_twoclass_tightness_search")
    ap.add_argument("--preset", choices=("smoke", "medium", "full"), default="smoke")
    ap.add_argument("--families", default="e2e,ready", help="Comma list: e2e,ready")
    ap.add_argument("--max-cases", type=int, default=0, help="0 means no cap.")
    ap.add_argument("--allow-overloaded-hp", action="store_true",
                    help="Do not filter HP points above --max-hp-noc-util.")
    ap.add_argument("--max-hp-noc-util", type=float, default=0.95,
                    help="Filter HP burst*8/period above this unless --allow-overloaded-hp.")
    ap.add_argument("--max-total-noc-util", type=float, default=0.95,
                    help="Filter (HP+BE) offered NoC flit load above this unless --allow-overloaded-hp.")
    args = ap.parse_args()

    out_root = REPO / args.out_root
    out_root.mkdir(parents=True, exist_ok=True)

    families = {x.strip() for x in args.families.split(",") if x.strip()}
    points: list[dict[str, Any]] = []
    if "e2e" in families:
        points.extend(e2e_points(args.preset))
    if "ready" in families:
        points.extend(ready_points(args.preset))
    if not args.allow_overloaded_hp:
        points = [
            p for p in points
            if (p["hp_burst"] * 8.0 / p["hp_period"]) <= args.max_hp_noc_util
            and ((p["hp_burst"] * 8.0 / p["hp_period"]) + (p["be_burst"] * 8.0 / p["be_period"])) <= args.max_total_noc_util
        ]
    if args.max_cases > 0:
        points = points[:args.max_cases]

    rows: list[dict[str, Any]] = []
    for i, point in enumerate(points):
        label = label_for(i, point)
        print(f"\n=== {label} ===")
        rec = run_tune(label, point, out_root)
        rows.append(rec)
        print(
            f"HP λ={fnum(rec['HP_lambda']):.3f}, BE λ={fnum(rec['BE_lambda']):.3f}, "
            f"viol={inum(rec['violation_total'])}, ready={inum(rec['ready_event_count'])}, "
            f"overshoot={inum(rec['overshoot'])}"
        )
        write_csv(out_root / "search_summary.csv", rows)

    best = choose_best(rows)
    write_csv(out_root / "best_cases.csv", best)
    write_status(out_root / "STATUS.md", rows, best)
    print(f"\nWrote {out_root / 'search_summary.csv'}")
    print(f"Wrote {out_root / 'best_cases.csv'}")
    print(f"Wrote {out_root / 'STATUS.md'}")


if __name__ == "__main__":
    main()
