#!/usr/bin/env python3

import collections
import pathlib
import re
import sys


LINE_RE = re.compile(r"^\s*(\d+)\s+\|\s+([^|]+)\|\s+(.+)$")
FLIT_RE = re.compile(r"flit=(\d+)\s+pid=(\d+)\s+vc=(\d+)\s+src=(\d+)\s+dst=(-?\d+)")
PAYLOAD_RE = re.compile(r"payload_flits=\[([^\]]*)\]")
PAYLOAD_ITEM_RE = re.compile(r"f(\d+):p(\d+)")
FLOW_RE = re.compile(r"valid_window=(\w+)\s+free_slots=(\d+)")
RESULT_RE = re.compile(r"Traffic manager run completed, result = (\d+)")


def load_stdout(stdout_path: pathlib.Path) -> tuple[bool, list[str]]:
    lines = stdout_path.read_text().splitlines()
    ok = any("traffic = axi4_remote_uniform;" in line for line in lines)
    ok = ok and any("use_read_write = 1;" in line for line in lines)
    ok = ok and any(RESULT_RE.search(line) for line in lines)
    return ok, lines


def parse_watch(watch_path: pathlib.Path, nodes_per_chiplet: int) -> tuple[dict, list, list]:
    packets = collections.defaultdict(lambda: {
        "flits": set(),
        "src": None,
        "dst": None,
        "vc_set": set(),
        "stages": collections.Counter(),
        "events": [],
    })
    wrappers = []
    flow_updates = []

    for raw in watch_path.read_text().splitlines():
        match = LINE_RE.match(raw)
        if not match:
            continue
        cycle = int(match.group(1))
        module = match.group(2).strip()
        detail = match.group(3).strip()

        if "flow_control_update" in detail:
            m = FLOW_RE.search(detail)
            if m:
                flow_updates.append({
                    "cycle": cycle,
                    "module": module,
                    "valid_window": m.group(1),
                    "free_slots": int(m.group(2)),
                })
            continue

        flit_match = FLIT_RE.search(detail)
        if flit_match:
            flit_id = int(flit_match.group(1))
            pid = int(flit_match.group(2))
            vc = int(flit_match.group(3))
            src = int(flit_match.group(4))
            dst = int(flit_match.group(5))
            action = detail.split()[0]

            info = packets[pid]
            info["flits"].add(flit_id)
            info["vc_set"].add(vc)
            if info["src"] is None:
                info["src"] = src
            if info["dst"] is None and dst >= 0:
                info["dst"] = dst
            if dst >= 0:
                info["dst"] = dst
            info["stages"][action] += 1
            info["events"].append((cycle, module, action, raw))
            continue

        if any(tag in detail for tag in ("pack_ucie", "send_ucie", "receive_ucie")):
            action = detail.split()[0]
            payload_match = PAYLOAD_RE.search(detail)
            payload_items = []
            if payload_match:
                payload_items = [
                    {"flit_id": int(fm.group(1)), "pid": int(fm.group(2))}
                    for fm in PAYLOAD_ITEM_RE.finditer(payload_match.group(1))
                ]

            wrappers.append({
                "cycle": cycle,
                "module": module,
                "action": action,
                "payload_items": payload_items,
                "raw": raw,
            })
            for item in payload_items:
                info = packets[item["pid"]]
                info["flits"].add(item["flit_id"])
                info["stages"][action] += 1
                info["events"].append((cycle, module, action, raw))

    for info in packets.values():
        if info["src"] is not None:
            info["src_chiplet"] = info["src"] // nodes_per_chiplet
        else:
            info["src_chiplet"] = None
        if info["dst"] is not None and info["dst"] >= 0:
            info["dst_chiplet"] = info["dst"] // nodes_per_chiplet
        else:
            info["dst_chiplet"] = None

    return packets, wrappers, flow_updates


def build_summary(stdout_ok: bool, packets: dict, wrappers: list, flow_updates: list) -> str:
    lines = []
    lines.append("D2D Adapter Stage-Trace Analysis")
    lines.append("")
    lines.append(f"stdout_configuration_ok: {'yes' if stdout_ok else 'no'}")
    lines.append(f"watched_packets_seen: {len(packets)}")
    lines.append(f"ucie_wrapper_events: {len(wrappers)}")
    lines.append(f"flow_control_updates: {len(flow_updates)}")
    lines.append("")

    required = ("ingress", "pack_ucie", "send_ucie", "receive_ucie", "deliver_local")
    complete = []
    cross_die = []
    incomplete = []

    for pid in sorted(packets):
        info = packets[pid]
        stages = info["stages"]
        missing = [stage for stage in required if stages.get(stage, 0) == 0]
        is_cross_die = (
            info["src_chiplet"] is not None
            and info["dst_chiplet"] is not None
            and info["src_chiplet"] != info["dst_chiplet"]
        )
        if is_cross_die:
            cross_die.append(pid)
        if not missing:
            complete.append(pid)
        else:
            incomplete.append((pid, missing))

    lines.append(f"cross_die_packets_seen: {len(cross_die)}")
    lines.append(f"packets_with_full_stage_chain: {len(complete)}")
    lines.append("")

    lines.append("Per-Packet Summary")
    for pid in sorted(packets):
        info = packets[pid]
        stage_str = ", ".join(
            f"{stage}={info['stages'].get(stage, 0)}"
            for stage in required
        )
        lines.append(
            f"pid={pid} src={info['src']} (C{info['src_chiplet']}) "
            f"dst={info['dst']} (C{info['dst_chiplet']}) "
            f"vcs={sorted(info['vc_set'])} stages[{stage_str}]"
        )

    lines.append("")
    lines.append("Packets Missing Stages")
    if incomplete:
        for pid, missing in incomplete:
            lines.append(f"pid={pid} missing={','.join(missing)}")
    else:
        lines.append("none")

    lines.append("")
    lines.append("Flow-Control Samples")
    if flow_updates:
        for item in flow_updates[:12]:
            lines.append(
                f"cycle={item['cycle']} module={item['module']} "
                f"valid_window={item['valid_window']} free_slots={item['free_slots']}"
            )
    else:
        lines.append("none")

    return "\n".join(lines) + "\n"


def build_filtered_log(packets: dict) -> str:
    selected = []
    for pid in sorted(packets):
      for event in sorted(packets[pid]["events"], key=lambda item: (item[0], item[1], item[2])):
        selected.append(event[3])
    return "\n".join(selected) + ("\n" if selected else "")


def main() -> int:
    if len(sys.argv) != 6:
        print(
            "Usage: analyze_d2d_adapter_stage_trace.py "
            "<stdout> <watch_log> <nodes_per_chiplet> <summary_out> <filtered_out>",
            file=sys.stderr,
        )
        return 2

    stdout_path = pathlib.Path(sys.argv[1])
    watch_path = pathlib.Path(sys.argv[2])
    nodes_per_chiplet = int(sys.argv[3])
    summary_path = pathlib.Path(sys.argv[4])
    filtered_path = pathlib.Path(sys.argv[5])

    stdout_ok, _ = load_stdout(stdout_path)
    packets, wrappers, flow_updates = parse_watch(watch_path, nodes_per_chiplet)

    summary_path.write_text(build_summary(stdout_ok, packets, wrappers, flow_updates))
    filtered_path.write_text(build_filtered_log(packets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
