#!/usr/bin/env python3

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle


SCRIPT_DIR = Path(__file__).resolve().parent
TEST_ROOT = SCRIPT_DIR.parent
CONFIG_DIR = TEST_ROOT / "configs"
OUT_DIR = TEST_ROOT / "docs" / "generated"
PNG_PATH = OUT_DIR / "4chiplet_2x2_router_level_topology.png"
SVG_PATH = OUT_DIR / "4chiplet_2x2_router_level_topology.svg"

CHIPLET_CONFIG_GLOB = "chiplet_*.cfg"
CHIPLET_LINK_FILE = CONFIG_DIR / "chiplet_links_4chiplet_2x2.txt"


@dataclass
class ChipletDesc:
    chiplet_id: int
    name: str
    coord_x: int
    coord_y: int
    mesh_size_x: int
    mesh_size_y: int
    nodes_per_router: int
    router_base: int = 0


@dataclass
class ChipletLink:
    src_chiplet: int
    src_x: int
    src_y: int
    dst_chiplet: int
    dst_x: int
    dst_y: int
    latency: int


ASSIGNMENT_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*;\s*$")


def strip_comments(line: str) -> str:
    return line.split("#", 1)[0].split("//", 1)[0].strip()


def parse_assignment(line: str) -> tuple[str, str] | None:
    cleaned = strip_comments(line)
    if not cleaned:
        return None
    match = ASSIGNMENT_RE.match(cleaned)
    if not match:
        return None
    key = match.group(1).strip()
    value = match.group(2).strip().strip('"')
    return key, value


def load_chiplet_descs() -> list[ChipletDesc]:
    descs: list[ChipletDesc] = []
    for path in sorted(CONFIG_DIR.glob(CHIPLET_CONFIG_GLOB)):
        data = {
            "chiplet_id": None,
            "name": path.stem,
            "coord_x": 0,
            "coord_y": 0,
            "mesh_size_x": 0,
            "mesh_size_y": 0,
            "nodes_per_router": 1,
        }
        for line in path.read_text(encoding="utf-8").splitlines():
            parsed = parse_assignment(line)
            if not parsed:
                continue
            key, value = parsed
            if key in {"chiplet_id", "coord_x", "coord_y", "mesh_size_x", "mesh_size_y", "nodes_per_router"}:
                data[key] = int(value)
            elif key == "name":
                data[key] = value
        if data["chiplet_id"] is None:
            raise ValueError(f"Missing chiplet_id in {path}")
        if data["mesh_size_x"] <= 0 or data["mesh_size_y"] <= 0:
            raise ValueError(f"Invalid mesh size in {path}")
        descs.append(
            ChipletDesc(
                chiplet_id=data["chiplet_id"],
                name=str(data["name"]),
                coord_x=int(data["coord_x"]),
                coord_y=int(data["coord_y"]),
                mesh_size_x=int(data["mesh_size_x"]),
                mesh_size_y=int(data["mesh_size_y"]),
                nodes_per_router=int(data["nodes_per_router"]),
            )
        )

    descs.sort(key=lambda d: d.chiplet_id)
    router_base = 0
    for desc in descs:
        desc.router_base = router_base
        router_base += desc.mesh_size_x * desc.mesh_size_y
    return descs


def load_chiplet_links() -> list[ChipletLink]:
    links: list[ChipletLink] = []
    for line in CHIPLET_LINK_FILE.read_text(encoding="utf-8").splitlines():
        cleaned = strip_comments(line)
        if not cleaned:
            continue
        parts = cleaned.split()
        if parts[0] == "link":
            parts = parts[1:]
        if len(parts) != 7:
            raise ValueError(f"Invalid chiplet link line: {line}")
        src_chiplet, src_x, src_y, dst_chiplet, dst_x, dst_y, latency = map(int, parts)
        links.append(
            ChipletLink(
                src_chiplet=src_chiplet,
                src_x=src_x,
                src_y=src_y,
                dst_chiplet=dst_chiplet,
                dst_x=dst_x,
                dst_y=dst_y,
                latency=latency,
            )
        )
    return links


def router_id(desc: ChipletDesc, x: int, y: int) -> int:
    return desc.router_base + y * desc.mesh_size_x + x


def build_layout():
    descs = load_chiplet_descs()
    links = load_chiplet_links()
    desc_by_id = {desc.chiplet_id: desc for desc in descs}

    max_coord_x = max(desc.coord_x for desc in descs)
    max_coord_y = max(desc.coord_y for desc in descs)
    max_mesh_x = max(desc.mesh_size_x for desc in descs)
    max_mesh_y = max(desc.mesh_size_y for desc in descs)

    chiplet_width = 2.0 * max_mesh_x
    chiplet_height = 2.0 * max_mesh_y
    chiplet_gap_x = 4.0
    chiplet_gap_y = 4.0

    chiplet_origins = {}
    for desc in descs:
        origin_x = desc.coord_x * (chiplet_width + chiplet_gap_x)
        # Invert Y so higher coord_y appears lower in the figure, matching previous diagram.
        origin_y = (max_coord_y - desc.coord_y) * (chiplet_height + chiplet_gap_y)
        chiplet_origins[desc.chiplet_id] = (origin_x, origin_y)

    router_pos = {}
    gateway = set()
    intra_edges = []
    inter_edges = []

    for desc in descs:
        ox, oy = chiplet_origins[desc.chiplet_id]
        for y in range(desc.mesh_size_y):
            for x in range(desc.mesh_size_x):
                rid = router_id(desc, x, y)
                plot_x = ox + 1.0 + 2.0 * x
                plot_y = oy + 1.0 + 2.0 * (desc.mesh_size_y - 1 - y)
                router_pos[rid] = (plot_x, plot_y)

                if x + 1 < desc.mesh_size_x:
                    intra_edges.append((rid, router_id(desc, x + 1, y)))
                if y + 1 < desc.mesh_size_y:
                    intra_edges.append((rid, router_id(desc, x, y + 1)))

    for link in links:
        src_desc = desc_by_id[link.src_chiplet]
        dst_desc = desc_by_id[link.dst_chiplet]
        src_router = router_id(src_desc, link.src_x, link.src_y)
        dst_router = router_id(dst_desc, link.dst_x, link.dst_y)
        gateway.add(src_router)
        gateway.add(dst_router)
        inter_edges.append((src_router, dst_router, f"C{link.src_chiplet}<->C{link.dst_chiplet}"))

    return descs, chiplet_origins, router_pos, gateway, intra_edges, inter_edges


def draw():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    descs, chiplet_origins, router_pos, gateway, intra_edges, inter_edges = build_layout()

    fig, ax = plt.subplots(figsize=(13, 10))
    ax.set_facecolor("#fcfbf7")

    chiplet_style = {
        "facecolor": "#f3efe4",
        "edgecolor": "#7f6a4a",
        "linewidth": 2.2,
    }

    for desc in descs:
        ox, oy = chiplet_origins[desc.chiplet_id]
        width = 2.0 * desc.mesh_size_x
        height = 2.0 * desc.mesh_size_y
        rect = Rectangle((ox, oy), width, height, **chiplet_style)
        ax.add_patch(rect)
        ax.text(
            ox + width / 2.0,
            oy + height + 0.35,
            f"C{desc.chiplet_id}",
            ha="center",
            va="bottom",
            fontsize=16,
            fontweight="bold",
            color="#47331a",
        )

    for left, right in intra_edges:
        x1, y1 = router_pos[left]
        x2, y2 = router_pos[right]
        ax.plot([x1, x2], [y1, y2], color="#766b5f", linewidth=2.0, zorder=1)

    for left, right, label in inter_edges:
        x1, y1 = router_pos[left]
        x2, y2 = router_pos[right]
        ax.plot([x1, x2], [y1, y2], color="#006d77", linewidth=3.4, linestyle=(0, (7, 4)), zorder=1)
        mx = (x1 + x2) / 2.0
        my = (y1 + y2) / 2.0
        ax.text(mx, my + 0.35, label, ha="center", va="bottom", fontsize=10, color="#00515a", fontweight="bold")

    for rid, (x, y) in router_pos.items():
        if rid in gateway:
            face = "#ffcc80"
            edge = "#b85c00"
            size = 850
            lw = 2.0
        else:
            face = "#d8e2dc"
            edge = "#4d5c57"
            size = 650
            lw = 1.5
        ax.scatter([x], [y], s=size, c=face, edgecolors=edge, linewidths=lw, zorder=3)
        ax.text(x, y, f"R{rid}", ha="center", va="center", fontsize=12, fontweight="bold", color="#1f1f1f", zorder=4)

    xs = [pos[0] for pos in router_pos.values()]
    ys = [pos[1] for pos in router_pos.values()]
    mid_x = (min(xs) + max(xs)) / 2.0
    ax.text(mid_x, max(ys) + 1.8, "Gateway routers are highlighted in orange", ha="center", fontsize=11, color="#6a4e23")
    ax.text(
        mid_x,
        min(ys) - 1.6,
        "Dashed teal links are inter-chiplet links parsed from chiplet_links_4chiplet_2x2.txt",
        ha="center",
        fontsize=11,
        color="#00515a",
    )

    ax.set_xlim(min(xs) - 1.5, max(xs) + 1.5)
    ax.set_ylim(min(ys) - 2.2, max(ys) + 2.2)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.tight_layout()

    fig.savefig(PNG_PATH, dpi=220, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(SVG_PATH, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    draw()
    print(PNG_PATH)
    print(SVG_PATH)
