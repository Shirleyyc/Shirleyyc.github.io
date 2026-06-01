#!/usr/bin/env python3
"""Dump global bit-complement routes for the 4-chiplet Layer3 system.

This is a static route/resource enumerator for the paper-facing Layer3 setup:

  - 4 chiplets arranged as a 2x2 chiplet mesh:
      C0 -- C1
      |     |
      C2 -- C3
  - each chiplet is a 2x2 router mesh with one terminal per router;
  - traffic is global_bitcomp, i.e. src i -> dst 15-i on the logical 4x4 plane;
  - inter-chiplet routing is XY/DOR over chiplet coordinates;
  - intra-chiplet routing is XY over local 2x2 router coordinates.

The output is intentionally independent of BookSim runtime traces. It gives the
resource-level route model used to explain Layer3 global_bitcomp traffic.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


CLASS_NAMES = {0: "HP", 1: "BE"}


@dataclass(frozen=True)
class Chiplet:
    cid: int
    coord: tuple[int, int]
    base_node: int


@dataclass(frozen=True)
class Boundary:
    edge: str
    src_chiplet: int
    src_router: tuple[int, int]
    dst_chiplet: int
    dst_router: tuple[int, int]


CHIPLETS: dict[int, Chiplet] = {
    0: Chiplet(0, (0, 0), 0),
    1: Chiplet(1, (1, 0), 4),
    2: Chiplet(2, (0, 1), 8),
    3: Chiplet(3, (1, 1), 12),
}


# Directed UCIe boundary resources. Coordinates come from
# testchiplet/configs/chiplet_links_4chiplet_2x2.txt; reverse directions use
# the same physical endpoint routers with opposite direction/resource id.
BOUNDARIES: dict[tuple[int, int], Boundary] = {
    (0, 1): Boundary("B01", 0, (1, 1), 1, (0, 1)),
    (1, 0): Boundary("B10", 1, (0, 1), 0, (1, 1)),
    (0, 2): Boundary("B02", 0, (1, 1), 2, (1, 0)),
    (2, 0): Boundary("B20", 2, (1, 0), 0, (1, 1)),
    (1, 3): Boundary("B13", 1, (0, 1), 3, (0, 0)),
    (3, 1): Boundary("B31", 3, (0, 0), 1, (0, 1)),
    (2, 3): Boundary("B23", 2, (1, 0), 3, (0, 0)),
    (3, 2): Boundary("B32", 3, (0, 0), 2, (1, 0)),
}


def chiplet_of(node: int) -> int:
    for c in CHIPLETS.values():
        if c.base_node <= node < c.base_node + 4:
            return c.cid
    raise ValueError(f"node out of range: {node}")


def local_xy(node: int) -> tuple[int, int]:
    c = CHIPLETS[chiplet_of(node)]
    local = node - c.base_node
    return local % 2, local // 2


def global_xy(node: int) -> tuple[int, int]:
    c = CHIPLETS[chiplet_of(node)]
    lx, ly = local_xy(node)
    return c.coord[0] * 2 + lx, c.coord[1] * 2 + ly


def global_id(node: int) -> int:
    gx, gy = global_xy(node)
    return gy * 4 + gx


def node_from_global(gid: int) -> int:
    gx, gy = gid % 4, gid // 4
    chip_x, chip_y = gx // 2, gy // 2
    lx, ly = gx % 2, gy % 2
    for c in CHIPLETS.values():
        if c.coord == (chip_x, chip_y):
            return c.base_node + ly * 2 + lx
    raise ValueError(f"bad global id: {gid}")


def bitcomp_dest(src: int) -> int:
    return node_from_global((~global_id(src)) & 15)


def chiplet_xy_path(src_c: int, dst_c: int) -> list[int]:
    """XY/DOR chiplet path over the 2x2 chiplet grid."""
    path = [src_c]
    x, y = CHIPLETS[src_c].coord
    dx, dy = CHIPLETS[dst_c].coord

    # X dimension first.
    while x != dx:
        x += 1 if dx > x else -1
        path.append(chiplet_at(x, y))
    while y != dy:
        y += 1 if dy > y else -1
        path.append(chiplet_at(x, y))
    return path


def chiplet_at(x: int, y: int) -> int:
    for c in CHIPLETS.values():
        if c.coord == (x, y):
            return c.cid
    raise ValueError(f"no chiplet at {(x, y)}")


def router_xy_path(start: tuple[int, int], end: tuple[int, int]) -> list[tuple[int, int]]:
    """XY path over a local 2x2 router mesh, including start and end."""
    x, y = start
    ex, ey = end
    path = [(x, y)]
    while x != ex:
        x += 1 if ex > x else -1
        path.append((x, y))
    while y != ey:
        y += 1 if ey > y else -1
        path.append((x, y))
    return path


def dir_between(a: tuple[int, int], b: tuple[int, int]) -> str:
    ax, ay = a
    bx, by = b
    if bx == ax + 1 and by == ay:
        return "E"
    if bx == ax - 1 and by == ay:
        return "W"
    if by == ay + 1 and bx == ax:
        return "S"
    if by == ay - 1 and bx == ax:
        return "N"
    raise ValueError(f"non-adjacent routers: {a}->{b}")


def mesh_resource(cid: int, router: tuple[int, int], out_dir: str) -> str:
    return f"C{cid}.R({router[0]},{router[1]}).out_{out_dir}"


def local_eject_resource(cid: int, router: tuple[int, int], dst_node: int) -> str:
    return f"C{cid}.R({router[0]},{router[1]}).out_LOCAL_N{dst_node}"


def format_router_path(cid: int, path: list[tuple[int, int]]) -> str:
    coords = "->".join(f"R({x},{y})" for x, y in path)
    return f"C{cid}:{coords}"


def resources_for_router_path(cid: int, path: list[tuple[int, int]]) -> list[str]:
    resources: list[str] = []
    for a, b in zip(path, path[1:]):
        resources.append(mesh_resource(cid, a, dir_between(a, b)))
    return resources


def route_for(src: int, dst: int) -> dict[str, object]:
    src_c = chiplet_of(src)
    dst_c = chiplet_of(dst)
    cpath = chiplet_xy_path(src_c, dst_c)
    boundaries: list[str] = []
    router_paths: list[str] = []
    resources: list[str] = []

    current_router = local_xy(src)

    for idx, cid in enumerate(cpath):
        if idx < len(cpath) - 1:
            next_c = cpath[idx + 1]
            boundary = BOUNDARIES[(cid, next_c)]
            target_router = boundary.src_router
            rpath = router_xy_path(current_router, target_router)
            router_paths.append(format_router_path(cid, rpath))
            resources.extend(resources_for_router_path(cid, rpath))
            resources.append(boundary.edge)
            boundaries.append(boundary.edge)
            current_router = boundary.dst_router
        else:
            target_router = local_xy(dst)
            rpath = router_xy_path(current_router, target_router)
            router_paths.append(format_router_path(cid, rpath))
            resources.extend(resources_for_router_path(cid, rpath))
            resources.append(local_eject_resource(cid, target_router, dst))

    return {
        "src_chiplet": src_c,
        "dst_chiplet": dst_c,
        "chiplet_path": "->".join(f"C{c}" for c in cpath),
        "boundary_edges": "|".join(boundaries),
        "intra_chiplet_router_path": ";".join(router_paths),
        "resource_ids": "|".join(resources),
        "resources": resources,
    }


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                fields.append(key)
                seen.add(key)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def class_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for src in range(16):
        dst = 15 - src
        route = route_for(src, dst)
        for cls in (0, 1):
            flow_id = f"{CLASS_NAMES[cls]}:{src}->{dst}"
            rows.append({
                "flow_id": flow_id,
                "src": src,
                "dst": dst,
                "traffic_class": cls,
                "class_name": CLASS_NAMES[cls],
                "src_global_id": global_id(src),
                "dst_global_id": global_id(dst),
                "src_global_xy": f"({global_xy(src)[0]},{global_xy(src)[1]})",
                "dst_global_xy": f"({global_xy(dst)[0]},{global_xy(dst)[1]})",
                "src_chiplet": route["src_chiplet"],
                "dst_chiplet": route["dst_chiplet"],
                "chiplet_level_path_xy": route["chiplet_path"],
                "intra_chiplet_router_path_xy": route["intra_chiplet_router_path"],
                "directed_ucie_boundary_edges": route["boundary_edges"],
                "router_output_resources": route["resource_ids"],
                "resource_count": len(route["resources"]),
            })
    return rows


def boundary_rows(flow_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    by_edge: dict[str, list[dict[str, object]]] = {}
    for row in flow_rows:
        for edge in str(row["directed_ucie_boundary_edges"]).split("|"):
            if edge:
                by_edge.setdefault(edge, []).append(row)

    rows: list[dict[str, object]] = []
    for edge in sorted(by_edge):
        users = by_edge[edge]
        node_pairs = sorted({f"{r['src']}->{r['dst']}" for r in users})
        class_flows = sorted(str(r["flow_id"]) for r in users)
        b = next(v for v in BOUNDARIES.values() if v.edge == edge)
        rows.append({
            "boundary_edge": edge,
            "src_chiplet": b.src_chiplet,
            "dst_chiplet": b.dst_chiplet,
            "src_router": f"R({b.src_router[0]},{b.src_router[1]})",
            "dst_router": f"R({b.dst_router[0]},{b.dst_router[1]})",
            "unique_node_flow_count": len(node_pairs),
            "class_aware_flow_count": len(class_flows),
            "node_flows": "|".join(node_pairs),
            "class_aware_flows": "|".join(class_flows),
        })
    return rows


def tagged_resource_rows(flow_rows: list[dict[str, object]],
                         tagged_src: int = 0,
                         tagged_dst: int = 15) -> list[dict[str, object]]:
    tagged_route = route_for(tagged_src, tagged_dst)
    resources = list(tagged_route["resources"])
    by_resource: dict[str, list[dict[str, object]]] = {}
    for row in flow_rows:
        for res in str(row["router_output_resources"]).split("|"):
            if res:
                by_resource.setdefault(res, []).append(row)

    rows: list[dict[str, object]] = []
    tagged_pair = f"{tagged_src}->{tagged_dst}"
    for order, res in enumerate(resources):
        users = by_resource.get(res, [])
        all_class_flows = sorted(str(r["flow_id"]) for r in users)
        other_class_flows = sorted(
            str(r["flow_id"]) for r in users
            if not (int(r["src"]) == tagged_src and int(r["dst"]) == tagged_dst)
        )
        other_node_flows = sorted({
            f"{r['src']}->{r['dst']}" for r in users
            if not (int(r["src"]) == tagged_src and int(r["dst"]) == tagged_dst)
        })
        rows.append({
            "tagged_flow": tagged_pair,
            "resource_order": order,
            "resource_id": res,
            "resource_type": resource_type(res),
            "all_class_aware_flow_count": len(all_class_flows),
            "other_node_flow_count": len(other_node_flows),
            "other_class_aware_flow_count": len(other_class_flows),
            "other_node_flows_sharing": "|".join(other_node_flows),
            "other_class_flows_sharing": "|".join(other_class_flows),
            "all_class_flows_using_resource": "|".join(all_class_flows),
        })
    return rows


def resource_type(res: str) -> str:
    if res.startswith("B"):
        return "ucie_boundary"
    if ".out_LOCAL_" in res:
        return "local_ejection"
    return "intra_chiplet_router_output"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="runs/layer3_bitcomp_twoclass/route_dump")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    flows = class_rows()
    write_csv(out_dir / "flow_routes.csv", flows)
    write_csv(out_dir / "boundary_sharing.csv", boundary_rows(flows))
    write_csv(out_dir / "tagged_resource_sharing.csv",
              tagged_resource_rows(flows, tagged_src=0, tagged_dst=15))

    print(out_dir / "flow_routes.csv")
    print(out_dir / "boundary_sharing.csv")
    print(out_dir / "tagged_resource_sharing.csv")


if __name__ == "__main__":
    main()
