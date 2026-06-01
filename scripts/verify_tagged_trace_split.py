#!/usr/bin/env python3
"""
Verify tagged_flow_trace.csv delay decomposition after injection vs NoC split.

Checks:
  1) source_noc_delay == injection_queue_cycles + noc_to_boundary_cycles (when all >= 0)
  2) On rows where flit_index_in_packet == 0, injection_queue_cycles matches
     source_queue_cycles (ctime->itime for head flit; should match packet-level inject delay)
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path, help="tagged_flow_trace.csv path")
    p.add_argument(
        "--tol",
        type=int,
        default=0,
        help="Allowed absolute mismatch on sum identity (default 0)",
    )
    args = p.parse_args()
    path: Path = args.csv
    if not path.exists():
        print(f"Missing file: {path}", file=sys.stderr)
        return 2

    rows = list(csv.DictReader(path.open(newline="")))
    need = {
        "source_noc_delay",
        "injection_queue_cycles",
        "noc_to_boundary_cycles",
        "source_queue_cycles",
        "flit_index_in_packet",
    }
    if not rows:
        print("Empty CSV")
        return 1
    missing = need - set(rows[0].keys())
    if missing:
        print(f"Missing columns (re-run sim with updated booksim): {sorted(missing)}", file=sys.stderr)
        return 2

    bad_sum = 0
    bad_head = 0
    n_ok_sum = 0
    n_ok_head = 0

    for r in rows:
        def gi(key: str) -> int:
            try:
                v = int(r[key])
                return v
            except (ValueError, KeyError):
                return -999999

        sn = gi("source_noc_delay")
        iq = gi("injection_queue_cycles")
        nb = gi("noc_to_boundary_cycles")
        sq = gi("source_queue_cycles")
        fidx = gi("flit_index_in_packet")

        if sn >= 0 and iq >= 0 and nb >= 0:
            if abs(sn - (iq + nb)) > args.tol:
                bad_sum += 1
                if bad_sum <= 5:
                    print(
                        f"SUM mismatch pid={r.get('pid')} flit_seq={r.get('tagged_flit_seq')}: "
                        f"source_noc={sn} vs inj_q+noc_b={iq}+{nb}={iq + nb}",
                    )
            else:
                n_ok_sum += 1

        if fidx == 0 and iq >= 0 and sq >= 0:
            if iq != sq:
                bad_head += 1
                if bad_head <= 5:
                    print(
                        f"HEAD mismatch pid={r.get('pid')}: injection_queue_cycles={iq} "
                        f"!= source_queue_cycles={sq}",
                    )
            else:
                n_ok_head += 1

    print(f"Rows: {len(rows)}")
    print(f"Sum identity OK: {n_ok_sum}, failed: {bad_sum}")
    print(f"Head flit inj_q == source_queue_cycles OK: {n_ok_head}, failed: {bad_head}")

    if bad_sum or bad_head:
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
