#!/usr/bin/env python3
"""Find invalid collinear edges and path overlaps in explicit GDS shapes."""

from __future__ import annotations

from input_selection import add_input_arguments, selected_input, gds_inputs, protect_inputs, aliases, submission_path, report_destination

import argparse
from dataclasses import dataclass
from math import gcd
from pathlib import Path
from typing import Iterable, Sequence

import klayout.db as pya
import klayout.rdb as rdb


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


@dataclass(frozen=True)
class PathViolation:
    kind: str
    first_index: int
    second_index: int
    first: Edge
    second: Edge
    overlap_start: int
    overlap_end: int
    width: int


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


def clean_path_points(points: Sequence[Point]) -> list[Point]:
    cleaned: list[Point] = []
    for point in points:
        if not cleaned or point != cleaned[-1]:
            cleaned.append(point)
    return cleaned


def path_edges(points: Sequence[Point]) -> list[tuple[int, Edge]]:
    cleaned = clean_path_points(points)
    edges: list[tuple[int, Edge]] = []
    for index in range(len(cleaned) - 1):
        edge = make_edge(cleaned[index], cleaned[index + 1])
        if edge is not None:
            edges.append((index, edge))
    return edges


def find_path_violations(
    points: Sequence[Point], width: int
) -> list[PathViolation]:
    indexed_edges = path_edges(points)
    violations: list[PathViolation] = []

    for first_position, (first_index, first) in enumerate(indexed_edges):
        for second_index, second in indexed_edges[first_position + 1 :]:
            if second_index <= first_index + 1:
                continue
            if first.direction != second.direction:
                continue
            overlap_start = max(first.minimum, second.minimum)
            overlap_end = min(first.maximum, second.maximum)
            if overlap_start >= overlap_end:
                continue
            if first.reversed == second.reversed:
                continue
            kind = "double-back" if first.common == second.common else None
            if kind is None:
                common_delta = abs(first.common - second.common)
                direction_dy, direction_dx = first.direction
                if common_delta**2 == width**2 * (
                    direction_dx**2 + direction_dy**2
                ):
                    kind = "double-back-width"
            if kind is not None:
                violations.append(
                    PathViolation(
                        kind,
                        first_index,
                        second_index,
                        first,
                        second,
                        overlap_start,
                        overlap_end,
                        width,
                    )
                )

    if width > 0:
        endpoint_indices = {0, len(indexed_edges) - 1}
        for endpoint_position in endpoint_indices:
            if endpoint_position < 0 or endpoint_position >= len(indexed_edges):
                continue
            first_index, first = indexed_edges[endpoint_position]
            for second_position, (second_index, second) in enumerate(indexed_edges):
                if second_position == endpoint_position:
                    continue
                if first.direction != second.direction or first.common != second.common:
                    continue
                overlap_start = max(first.minimum, second.minimum)
                overlap_end = min(first.maximum, second.maximum)
                if overlap_start >= overlap_end:
                    continue
                if 2 * (overlap_end - overlap_start) >= width:
                    continue
                violations.append(
                    PathViolation(
                        "short-flush",
                        first_index,
                        second_index,
                        first,
                        second,
                        overlap_start,
                        overlap_end,
                        width,
                    )
                )

    return sorted(
        violations,
        key=lambda violation: (
            violation.kind,
            violation.first_index,
            violation.second_index,
            violation.overlap_start,
            violation.overlap_end,
        ),
    )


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
            path_index = 0
            for shape in cell.shapes(layer_index):
                if shape.is_path():
                    path = shape.path
                    points = [(point.x, point.y) for point in path.each_point()]
                    violations = find_path_violations(points, path.width)
                    if violations:
                        findings.append(
                            {
                                "cell": cell.name,
                                "layer": info.layer,
                                "datatype": info.datatype,
                                "path": path_index,
                                "violations": violations,
                            }
                        )
                    path_index += 1
                    continue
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
    if "path" in finding:
        location = f"path={finding['path']}"
    else:
        location = f"polygon={finding['polygon']}"
    details = []
    for edge_number, violation in enumerate(violations, start=1):
        assert isinstance(violation, (EdgeViolation, PathViolation))
        first, second = violation.first, violation.second
        if isinstance(violation, PathViolation):
            prefix = (
                f"{violation.kind} segments={violation.first_index},"
                f"{violation.second_index} width={violation.width}"
            )
        else:
            prefix = "edge pair"
        details.append(
            f"  {prefix} {edge_number}: "
            f"{first.start}->{first.end}, {second.start}->{second.end} "
            f"direction={first.direction} common={first.common} "
            f"overlap={violation.overlap_start}:{violation.overlap_end}"
        )
    return (
        f"layer={finding['layer']}/{finding['datatype']} "
        f"{location}\n" + "\n".join(details)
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


def write_lyrdb(layout: pya.Layout, findings: list[dict[str, object]], path: Path) -> None:
    """Write one marker per finding, with edges in cell-local micron coordinates."""
    report = rdb.ReportDatabase("Collinear polygon/path checks")
    tops = layout.top_cells()
    if len(tops) == 1:
        report.top_cell_name = tops[0].name
    cells = {}
    categories = {}
    for finding in findings:
        name = str(finding["cell"])
        if name not in cells:
            cells[name] = report.create_cell(name)
        kind = "Path overlaps" if "path" in finding else "Polygon overlaps"
        category = f"{kind} layer {finding['layer']}/{finding['datatype']}"
        if category not in categories:
            categories[category] = report.create_category(category)
        item = report.create_item(cells[name].rdb_id(), categories[category].rdb_id())
        item.add_value(format_finding(finding))
        for violation in finding["violations"]:
            for edge in (violation.first, violation.second):
                item.add_value(pya.DEdge(
                    pya.DPoint(edge.start[0] * layout.dbu, edge.start[1] * layout.dbu),
                    pya.DPoint(edge.end[0] * layout.dbu, edge.end[1] * layout.dbu),
                ))
    path.parent.mkdir(parents=True, exist_ok=True)
    report.save(str(path))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Find overlapping same-direction polygon edges and invalid "
            "explicit GDS path overlaps."
        )
    )
    parser.add_argument('--output-dir', type=Path, help='Report output root')
    add_input_arguments(parser, positional='gds')
    parser.add_argument(
        "--report",
        type=Path,
        help="Report path (default: beside the input GDS with .collinear.txt suffix)",
    )
    parser.add_argument(
        "--lyrdb", type=Path,
        help="KLayout report path (default: beside input with .collinear.lyrdb suffix)",
    )
    args = parser.parse_args()
    args.gds = selected_input(parser, args, positional='gds')
    return args


def check_file(gds: Path, report: Path | None = None, lyrdb: Path | None = None) -> int:
    layout = pya.Layout()
    layout.read(str(gds))
    findings = check_layout(layout)
    report_path = report or gds.with_suffix(".collinear.txt")
    error_blocks = format_error_groups(findings)
    summary = f"Found {len(findings)} polygon/path error(s)."
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        "\n\n".join([*error_blocks, summary]) + "\n", encoding="utf-8"
    )
    lyrdb_path = lyrdb or gds.with_suffix(".collinear.lyrdb")
    write_lyrdb(layout, findings, lyrdb_path)
    if error_blocks:
        print("\n\n".join(error_blocks))
    print(summary)
    print(f"Wrote report: {report_path}")
    print(f"Wrote KLayout report: {lyrdb_path}")
    return 1 if findings else 0


def check_files(input_path: Path, report: Path | None = None, lyrdb: Path | None = None, output_dir: Path | None = None) -> int:
    input_path = Path(input_path).resolve()
    files = gds_inputs(input_path)
    if input_path.is_dir() and (report is not None or lyrdb is not None):
        raise ValueError('--report and --lyrdb require a file input')
    outputs = [p for gds in files for p in (report or report_destination(gds, output_dir).with_suffix('.collinear.txt'), lyrdb or report_destination(gds, output_dir).with_suffix('.collinear.lyrdb'))]
    protect_inputs(outputs, files)
    if len(outputs) == 2 and aliases(*outputs):
        raise ValueError('Text and KLayout reports must have distinct paths')
    failures = 0
    for index, gds in enumerate(files):
        failures += check_file(gds, outputs[2 * index], outputs[2 * index + 1])
    print(f'Checked {len(files)} GDS file(s); {failures} file(s) with violations.')
    return 1 if failures else 0


def main() -> int:
    args = parse_args()
    return check_files(args.gds, args.report, args.lyrdb, args.output_dir)


if __name__ == "__main__":
    raise SystemExit(main())
