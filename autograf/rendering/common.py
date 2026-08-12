"""Geometry shared by all renderers."""

from dataclasses import dataclass

from autograf.layout import resolve_positions
from autograf.schema import FigureDocument, Point, Size


@dataclass(frozen=True)
class NodeGeometry:
    position: Point
    size: Size

    @property
    def center(self) -> Point:
        return Point(x=self.position.x + self.size.width / 2,
                     y=self.position.y + self.size.height / 2)


def resolve_geometry(document: FigureDocument) -> dict[str, NodeGeometry]:
    positions = resolve_positions(document)
    return {node.id: NodeGeometry(position=positions[node.id], size=node.size)
            for node in document.nodes}


def group_bounds(
    document: FigureDocument,
    geometry: dict[str, NodeGeometry],
    group_id: str,
    padding: float = 28,
) -> tuple[float, float, float, float] | None:
    members = [geometry[node.id] for node in document.nodes if node.group_id == group_id]
    if not members:
        return None
    left = min(item.position.x for item in members) - padding
    top = min(item.position.y for item in members) - padding - 18
    right = max(item.position.x + item.size.width for item in members) + padding
    bottom = max(item.position.y + item.size.height for item in members) + padding
    return left, top, right - left, bottom - top


def edge_endpoints(source: NodeGeometry, target: NodeGeometry) -> tuple[Point, Point]:
    """Intersect the center-to-center line with both node rectangles."""
    source_center = source.center
    target_center = target.center
    dx = target_center.x - source_center.x
    dy = target_center.y - source_center.y
    if dx == 0 and dy == 0:
        return source_center, target_center

    def boundary(center: Point, size: Size, vx: float, vy: float) -> Point:
        scales: list[float] = []
        if vx:
            scales.append((size.width / 2) / abs(vx))
        if vy:
            scales.append((size.height / 2) / abs(vy))
        scale = min(scales)
        return Point(x=center.x + vx * scale, y=center.y + vy * scale)

    return (
        boundary(source_center, source.size, dx, dy),
        boundary(target_center, target.size, -dx, -dy),
    )


def orthogonal_edge_route(
    source: NodeGeometry, target: NodeGeometry, offset: float = 0,
    source_port_offset: float = 0, target_port_offset: float = 0,
) -> list[Point]:
    """Route an edge with orthogonal segments and an exterior path for back edges."""
    sc, tc = source.center, target.center
    dx, dy = tc.x - sc.x, tc.y - sc.y
    if abs(dx) >= abs(dy):
        if dx >= 0:
            start = Point(x=source.position.x + source.size.width, y=sc.y + source_port_offset)
            end = Point(x=target.position.x, y=tc.y + target_port_offset)
            middle = (start.x + end.x) / 2 + offset
        else:
            start = Point(x=source.position.x + source.size.width, y=sc.y + source_port_offset)
            end = Point(x=target.position.x + target.size.width, y=tc.y + target_port_offset)
            middle = max(start.x, end.x) + 56 + abs(offset)
        points = [start, Point(x=middle, y=start.y), Point(x=middle, y=end.y), end]
    else:
        if dy >= 0:
            start = Point(x=sc.x + source_port_offset, y=source.position.y + source.size.height)
            end = Point(x=tc.x + target_port_offset, y=target.position.y)
            middle = (start.y + end.y) / 2 + offset
        else:
            start = Point(x=sc.x + source_port_offset, y=source.position.y + source.size.height)
            end = Point(x=tc.x + target_port_offset, y=target.position.y + target.size.height)
            middle = max(start.y, end.y) + 48 + abs(offset)
        points = [start, Point(x=start.x, y=middle), Point(x=end.x, y=middle), end]
    compact: list[Point] = []
    for point in points:
        if not compact or point != compact[-1]:
            compact.append(point)
    return compact
