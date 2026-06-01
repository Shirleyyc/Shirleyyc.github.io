#!/usr/bin/env python3

from __future__ import annotations

import csv
import pathlib
import re
import sys


PATTERNS = {
    "packet_latency": re.compile(r"Packet latency average\s*=\s*([0-9eE+.\-]+)"),
    "accepted_flit_rate": re.compile(r"Accepted flit rate average\s*=\s*([0-9eE+.\-]+)"),
    "accepted_packet_rate": re.compile(r"Accepted packet rate average\s*=\s*([0-9eE+.\-]+)"),
    "hops_average": re.compile(r"Hops average\s*=\s*([0-9eE+.\-]+)"),
}


def parse_metric(text: str, name: str) -> str:
    matches = PATTERNS[name].findall(text)
    return matches[-1] if matches else ""


def main() -> int:
    if len(sys.argv) not in (5, 6):
      print(
          "Usage: parse_baseline_stdout.py <stdout> <injection_rate> <topology_label> <csv_out> [exit_code]",
          file=sys.stderr,
      )
      return 1

    stdout_path = pathlib.Path(sys.argv[1])
    injection_rate = sys.argv[2]
    topology_label = sys.argv[3]
    csv_out = pathlib.Path(sys.argv[4])
    exit_code = int(sys.argv[5]) if len(sys.argv) == 6 else 0

    text = stdout_path.read_text(encoding="utf-8", errors="replace")
    unstable = (
        exit_code not in (0, 255)
        or "Simulation unstable" in text
        or "overflow" in text.lower()
        or "terminate called" in text.lower()
    )

    row = {
        "injection_rate": injection_rate,
        "topology": topology_label,
        "packet_latency": "" if unstable else parse_metric(text, "packet_latency"),
        "accepted_flit_rate": "" if unstable else parse_metric(text, "accepted_flit_rate"),
        "accepted_packet_rate": "" if unstable else parse_metric(text, "accepted_packet_rate"),
        "hops_average": "" if unstable else parse_metric(text, "hops_average"),
        "unstable": "1" if unstable else "0",
        "exit_code": str(exit_code),
        "stdout_path": str(stdout_path),
    }

    csv_out.parent.mkdir(parents=True, exist_ok=True)
    write_header = not csv_out.exists()
    with csv_out.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(row.keys()))
        if write_header:
            writer.writeheader()
        writer.writerow(row)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
