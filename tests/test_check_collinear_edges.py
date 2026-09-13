import sys
from pathlib import Path

import klayout.db as pya

sys.path.insert(0, str(Path(__file__).parents[1]))

from check_collinear_edges import check_layout, find_edge_violations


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