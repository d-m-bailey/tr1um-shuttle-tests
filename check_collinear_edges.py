#!/usr/bin/env python3
"""Find overlapping same-direction edges in explicit GDS polygons."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from math import gcd
from pathlib import Path
from typing import Iterable, Sequence

import klayout.db as pya


Point = tuple[int, int]
Direction = tuple[int, int]


@dataclass(frozen=True)
class Edge:
    start: Point
    end: Point
    direction: Direction
    common: int
    minimum: int
    maximum: int
    reversed: bool


@dataclass(frozen=True)
class EdgeViolation:
    first: Edge
    second: Edge
    overlap_start: int
    overlap_end: int


def direction_for_edge(start: Point, end: Point) -> Direction | None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if dx == 0 and dy == 0:
        return None
    divisor = gcd(abs(dx), abs(dy))
    direction_dy, direction_dx = dy // divisor, dx // divisor
    if direction_dx < 0 or (direction_dx == 0 and direction_dy < 0):
        direction_dy = -direction_dy
        direction_dx = -direction_dx
    return direction_dy, direction_dx


def make_edge(start: Point, end: Point) -> Edge | None:
    direction = direction_for_edge(start, end)
    if direction is None:
        return None

    direction_dy, direction_dx = direction
    start_along = direction_dx * start[0] + direction_dy * start[1]
    end_along = direction_dx * end[0] + direction_dy * end[1]
    start_common = direction_dx * start[1] - direction_dy * start[0]
    end_common = direction_dx * end[1] - direction_dy * end[0]
    if start_common != end_common:
        raise ValueError("edge projection is not collinear with its direction")

    return Edge(
        start=start,
        end=end,
        direction=direction,
        common=start_common,
        minimum=min(start_along, end_along),
        maximum=max(start_along, end_along),
        reversed=end_along < start_along,
    )


def polygon_edges(points: Sequence[Point]) -> list[Edge]:
    edges: list[Edge] = []
    for index, start in enumerate(points):
        edge = make_edge(start, points[(index + 1) % len(points)])
        if edge is not None:
            edges.append(edge)
    return edges


def find_edge_violations(points: Sequence[Point]) -> list[EdgeViolation]:
    grouped: dict[tuple[Direction, int, bool], list[Edge]] = {}
    for edge in polygon_edges(points):
        grouped.setdefault((*edge.direction, edge.common, edge.reversed), []).append(edge)

    violations: list[EdgeViolation] = []
    for intervals in grouped.values():
        intervals.sort(key=lambda edge: (edge.minimum, edge.maximum, edge.start, edge.end))
        active: list[Edge] = []
        for edge in intervals:
            active = [candidate for candidate in active if candidate.maximum > edge.minimum]
            for candidate in active:
                overlap_start = max(candidate.minimum, edge.minimum)
                overlap_end = min(candidate.maximum, edge.maximum)
                if overlap_start < overlap_end:
                    violations.append(
                        EdgeViolation(candidate, edge, overlap_start, overlap_end)
                    )
            active.append(edge)

    return sorted(
        violations,
        key=lambda violation: (
            violation.first.direction,
            violation.first.common,
            violation.first.reversed,
            violation.overlap_start,
            violation.overlap_end,
            violation.first.start,
            violation.second.start,
        ),
    )


def polygon_points(polygon: pya.Polygon) -> Iterable[list[Point]]:
    yield [(point.x, point.y) for point in polygon.each_point_hull()]
    for hole_index in range(polygon.holes()):
        yield [
            (point.x, point.y)
            for point in polygon.each_point_hole(hole_index)
        ]


def check_layout(layout: pya.Layout) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    for cell_index in range(layout.cells()):
        cell = layout.cell(cell_index)
        for layer_index in layout.layer_indices():
            info = layout.get_info(layer_index)
            polygon_index = 0
            for shape in cell.shapes(layer_index):
                if not shape.is_polygon():
                    continue
                polygon = shape.polygon
                violations: list[EdgeViolation] = []
                for contour in polygon_points(polygon):
                    violations.extend(find_edge_violations(contour))
                if violations:
                    findings.append(
                        {
                            "cell": cell.name,
                            "layer": info.layer,
                            "datatype": info.datatype,
                            "polygon": polygon_index,
                            "violations": violations,
                        }
                    )
                    polygon_index += 1
    return findings


def format_finding(finding: dict[str, object]) -> str:
    violations = finding["violations"]
    assert isinstance(violations, list)
    details = []
    for edge_number, violation in enumerate(violations, start=1):
        assert isinstance(violation, EdgeViolation)
        first, second = violation.first, violation.second
        details.append(
            f"  edge pair {edge_number}: "
            f"{first.start}->{first.end}, {second.start}->{second.end} "
            f"direction={first.direction} common={first.common} "
            f"overlap={violation.overlap_start}:{violation.overlap_end}"
        )
    return (
        f"layer={finding['layer']}/{finding['datatype']} "
        f"polygon={finding['polygon']}\n" + "\n".join(details)
    )


def format_error_groups(findings: list[dict[str, object]]) -> list[str]:
    groups: dict[str, list[dict[str, object]]] = {}
    for finding in findings:
        cell_name = str(finding["cell"])
        groups.setdefault(cell_name, []).append(finding)

    blocks: list[str] = []
    for cell_name, cell_findings in groups.items():
        errors: list[str] = []
        for error_number, finding in enumerate(cell_findings, start=1):
            lines = format_finding(finding).splitlines()
            error_lines = [f"  ERROR {error_number}: {lines[0]}"]
            error_lines.extend(f"    {line}" for line in lines[1:])
            errors.append("\n".join(error_lines))
        blocks.append(
            f"CELL {cell_name} ({len(cell_findings)} error(s))\n"
            + "\n\n".join(errors)
        )
    return blocks


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Find overlapping same-direction edges in explicit GDS polygons."
    )
    parser.add_argument("gds", type=Path, help="Input GDS file")
    parser.add_argument(
        "--report",
        type=Path,
        help="Report path (default: beside the input GDS with .collinear.txt suffix)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.gds.is_file():
        raise FileNotFoundError(f"GDS file not found: {args.gds}")

    layout = pya.Layout()
    layout.read(str(args.gds))
    findings = check_layout(layout)
    report_path = args.report or args.gds.with_suffix(".collinear.txt")
    error_blocks = format_error_groups(findings)
    summary = f"Found {len(findings)} polygon error(s)."
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        "\n\n".join([*error_blocks, summary]) + "\n", encoding="utf-8"
    )
    if error_blocks:
        print("\n\n".join(error_blocks))
    print(summary)
    print(f"Wrote report: {report_path}")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())