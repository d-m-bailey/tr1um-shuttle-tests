import sys
from pathlib import Path

import klayout.db as pya
import klayout.rdb as rdb

sys.path.insert(0, str(Path(__file__).parents[1]))

from check_collinear_edges import (
    check_layout,
    clean_path_points,
    find_edge_violations,
    find_path_violations,
    write_lyrdb,
)


def test_lyrdb_round_trip_preserves_cells_markers_and_micron_coordinates(tmp_path):
    layout = pya.Layout()
    layout.dbu = 0.002
    layout.create_cell("TOP")
    findings = [
        {"cell": "TOP", "layer": 13, "datatype": 0, "path": 0,
         "violations": find_path_violations(
             [(0, 0), (100, 0), (100, 40), (20, 40)], 40)},
        {"cell": "TOP", "layer": 177, "datatype": 0, "polygon": 0,
         "violations": find_edge_violations(
             [(0, 0), (10, 0), (10, 5), (5, 5), (15, 0), (15, 5), (0, 5)])},
    ]
    path = tmp_path / "checks.lyrdb"
    write_lyrdb(layout, findings, path)
    report = rdb.ReportDatabase()
    report.load(str(path))
    assert report.num_items() == 2
    assert report.top_cell_name == "TOP"
    assert [cell.name() for cell in report.each_cell()] == ["TOP"]
    item = next(report.each_item())
    values = list(item.each_value())
    edges = [value.edge() for value in values if value.is_edge()]
    assert edges == [pya.DEdge(0, 0, 0.2, 0), pya.DEdge(0.2, 0.08, 0.04, 0.08)]
    assert any(value.is_string() and "double-back-width" in value.string() for value in values)


def test_same_direction_overlap_is_reported():
    points = [(0, 0), (10, 0), (10, 5), (5, 5), (15, 0), (15, 5), (0, 5)]
    assert len(find_edge_violations(points)) == 1


def test_identical_same_direction_edges_are_reported():
    points = [(0, 0), (10, 0), (10, 5), (0, 5), (0, 0), (10, 0)]
    violations = find_edge_violations(points)
    assert len(violations) >= 1


def test_opposite_direction_overlap_is_not_reported():
    points = [(0, 0), (10, 0), (10, 5), (0, 5)]
    assert find_edge_violations(points) == []


def test_endpoint_only_contact_is_not_reported():
    points = [(0, 0), (5, 0), (5, 5), (10, 5), (10, 0), (0, 0)]
    assert find_edge_violations(points) == []


def test_valid_adjacent_edges_are_not_reported():
    points = [(0, 0), (5, 0), (5, 5), (0, 5)]
    assert find_edge_violations(points) == []


def test_arbitrary_angle_overlap_is_reported():
    points = [(0, 0), (6, 3), (6, 8), (4, 2), (10, 5), (10, 10)]
    assert len(find_edge_violations(points)) >= 1


def test_polygons_in_multiple_cells_are_checked_independently():
    layout = pya.Layout()
    first = layout.create_cell("FIRST")
    second = layout.create_cell("SECOND")
    layer = layout.layer(1, 0)
    points = [
        pya.Point(0, 0),
        pya.Point(10, 0),
        pya.Point(10, 5),
        pya.Point(5, 5),
        pya.Point(15, 0),
        pya.Point(15, 5),
        pya.Point(0, 5),
    ]
    first.shapes(layer).insert(pya.Polygon(points))
    second.shapes(layer).insert(pya.Polygon(points))
    findings = check_layout(layout)
    assert {finding["cell"] for finding in findings} == {"FIRST", "SECOND"}


def test_multiple_edge_overlaps_count_as_one_polygon_error():
    layout = pya.Layout()
    cell = layout.create_cell("TOP")
    layer = layout.layer(1, 0)
    points = [
        pya.Point(0, 0),
        pya.Point(20, 0),
        pya.Point(20, 5),
        pya.Point(5, 5),
        pya.Point(15, 0),
        pya.Point(25, 0),
        pya.Point(25, 5),
        pya.Point(0, 5),
    ]
    cell.shapes(layer).insert(pya.Polygon(points))
    findings = check_layout(layout)
    assert len(findings) == 1
    assert len(findings[0]["violations"]) > 1


def test_non_polygon_shapes_are_ignored():
    layout = pya.Layout()
    cell = layout.create_cell("TOP")
    layer = layout.layer(1, 0)
    cell.shapes(layer).insert(pya.Box(0, 0, 10, 10))
    cell.shapes(layer).insert(pya.Path([pya.Point(0, 0), pya.Point(10, 0)], 2))
    assert check_layout(layout) == []


def test_path_double_back_is_reported():
    points = [(0, 0), (10, 0), (10, 5), (3, 5), (3, 0), (-5, 0)]
    violations = find_path_violations(points, width=4)
    assert [violation.kind for violation in violations] == ["double-back"]


def test_path_parallel_double_back_at_exact_width_is_reported():
    points = [(0, 0), (10, 0), (10, 4), (8, 4), (8, 8)]
    violations = find_path_violations(points, width=4)
    assert any(violation.kind == "double-back-width" for violation in violations)


def test_path_parallel_double_back_at_non_width_is_not_reported():
    points = [(0, 0), (10, 0), (10, 5), (8, 5), (8, 8)]
    violations = find_path_violations(points, width=4)
    assert not any(violation.kind == "double-back-width" for violation in violations)


def test_path_short_first_segment_flush_is_reported():
    points = [(0, 0), (10, 0), (10, 5), (2, 5), (2, 0), (5, 0)]
    violations = find_path_violations(points, width=8)
    assert any(violation.kind == "short-flush" for violation in violations)


def test_path_flush_at_half_width_is_valid():
    points = [(0, 0), (10, 0), (10, 5), (2, 5), (2, 0), (5, 0)]
    violations = find_path_violations(points, width=6)
    assert not any(violation.kind == "short-flush" for violation in violations)


def test_path_duplicate_points_are_cleaned_before_analysis():
    points = [(0, 0), (0, 0), (10, 0), (10, 0)]
    assert clean_path_points(points) == [(0, 0), (10, 0)]
    assert find_path_violations(points, width=4) == []


def test_explicit_path_findings_are_reported_by_check_layout():
    layout = pya.Layout()
    cell = layout.create_cell("PATH_CELL")
    layer = layout.layer(1, 0)
    points = [
        pya.Point(0, 0),
        pya.Point(10, 0),
        pya.Point(10, 5),
        pya.Point(3, 5),
        pya.Point(3, 0),
        pya.Point(-5, 0),
    ]
    cell.shapes(layer).insert(pya.Path(points, 4))
    findings = check_layout(layout)
    assert len(findings) == 1
    assert findings[0]["cell"] == "PATH_CELL"
    assert findings[0]["path"] == 0
