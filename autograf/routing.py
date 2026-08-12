"""Semantic, obstacle-aware orthogonal routing shared by visual renderers."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import count
from typing import Iterable, Protocol

from autograf.schema import Point


class BoxLike(Protocol):
    position: Point
    size: object


@dataclass(frozen=True)
class RouteEdge:
    id: str
    source: str
    target: str
    role: str = "data_flow"


@dataclass(frozen=True)
class RoutingMetrics:
    crossings: int = 0
    node_intersections: int = 0
    overlapping_segments: int = 0


@dataclass(frozen=True)
class RoutingResult:
    routes: dict[str, list[Point]]
    metrics: RoutingMetrics


@dataclass(frozen=True)
class _Rect:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def center(self) -> Point:
        return Point(x=(self.left + self.right) / 2, y=(self.top + self.bottom) / 2)


_FEEDBACK_ROLES = {"feedback"}
_SECONDARY_ROLES = {"dependency", "supports", "conditional"}


def route_edges(
    boxes: dict[str, tuple[float, float, float, float]],
    edges: Iterable[RouteEdge],
    *,
    canvas_width: float,
    canvas_height: float,
    grid: float = 12.0,
    clearance: float = 10.0,
) -> RoutingResult:
    """Route edges on a sparse grid while avoiding nodes and existing routes.

    Main-path edges are routed first. Edges with a shared source or target may
    reuse a trunk; unrelated edges pay a strong overlap/crossing penalty.
    Feedback edges are placed in dedicated exterior lanes.
    """
    edge_list = list(edges)
    rects = {node_id: _Rect(x, y, x + width, y + height)
             for node_id, (x, y, width, height) in boxes.items()}
    side_choices = {edge.id: _choose_sides(edge, rects) for edge in edge_list}
    offsets = _port_offsets(edge_list, rects, side_choices)
    ordered = sorted(edge_list, key=lambda edge: (
        edge.role in _FEEDBACK_ROLES,
        edge.role in _SECONDARY_ROLES,
        edge.id,
    ))
    routes: dict[str, list[Point]] = {}
    occupied: dict[tuple[int, int], list[RouteEdge]] = defaultdict(list)
    feedback_index = 0
    for edge in ordered:
        if edge.source not in rects or edge.target not in rects:
            continue
        source_side, target_side = side_choices[edge.id]
        start = _port(rects[edge.source], source_side, offsets[(edge.id, "source")])
        end = _port(rects[edge.target], target_side, offsets[(edge.id, "target")])
        if edge.role in _FEEDBACK_ROLES:
            route = _feedback_route(
                start, end, source_side, target_side, rects.values(), feedback_index,
                canvas_width, canvas_height,
            )
            feedback_index += 1
        else:
            route = _grid_route(
                start, end, source_side, target_side, edge, rects, occupied,
                canvas_width, canvas_height, grid, clearance,
            )
        route = _compact(route)
        routes[edge.id] = route
        for cell in _route_cells(route, grid):
            occupied[cell].append(edge)
    return RoutingResult(routes=routes, metrics=measure_routes(routes, rects))


def measure_routes(
    routes: dict[str, list[Point]],
    boxes: dict[str, _Rect] | dict[str, tuple[float, float, float, float]],
) -> RoutingMetrics:
    rects = {
        key: value if isinstance(value, _Rect) else _Rect(value[0], value[1], value[0] + value[2], value[1] + value[3])
        for key, value in boxes.items()
    }
    crossings = overlaps = intersections = 0
    items = list(routes.items())
    for index, (_, route_a) in enumerate(items):
        for _, route_b in items[index + 1:]:
            for a1, a2 in zip(route_a, route_a[1:]):
                for b1, b2 in zip(route_b, route_b[1:]):
                    kind = _segment_intersection(a1, a2, b1, b2)
                    crossings += kind == "cross"
                    overlaps += kind == "overlap"
        for start, end in zip(route_a, route_a[1:]):
            for rect in rects.values():
                if _segment_enters_rect(start, end, rect):
                    intersections += 1
    return RoutingMetrics(crossings=crossings, node_intersections=intersections,
                          overlapping_segments=overlaps)


def _choose_sides(edge: RouteEdge, rects: dict[str, _Rect]) -> tuple[str, str]:
    source, target = rects[edge.source], rects[edge.target]
    dx = target.center.x - source.center.x
    dy = target.center.y - source.center.y
    if edge.role in _FEEDBACK_ROLES:
        return "bottom", "bottom"
    if abs(dx) >= abs(dy) * 0.65:
        return ("right", "left") if dx >= 0 else ("left", "right")
    return ("bottom", "top") if dy >= 0 else ("top", "bottom")


def _port_offsets(
    edges: list[RouteEdge], rects: dict[str, _Rect],
    side_choices: dict[str, tuple[str, str]],
) -> dict[tuple[str, str], float]:
    groups: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for edge in edges:
        source_side, target_side = side_choices[edge.id]
        groups[(edge.source, source_side)].append((edge.id, "source"))
        groups[(edge.target, target_side)].append((edge.id, "target"))
    result: dict[tuple[str, str], float] = {}
    for (node_id, side), members in groups.items():
        rect = rects[node_id]
        span = rect.bottom - rect.top if side in {"left", "right"} else rect.right - rect.left
        spacing = min(18.0, max(7.0, (span - 24.0) / max(1, len(members) - 1)))
        for index, key in enumerate(sorted(members)):
            result[key] = (index - (len(members) - 1) / 2) * spacing
    return result


def _port(rect: _Rect, side: str, offset: float) -> Point:
    center = rect.center
    if side == "left":
        return Point(x=rect.left, y=center.y + offset)
    if side == "right":
        return Point(x=rect.right, y=center.y + offset)
    if side == "top":
        return Point(x=center.x + offset, y=rect.top)
    return Point(x=center.x + offset, y=rect.bottom)


def _grid_route(
    start: Point, end: Point, source_side: str, target_side: str, edge: RouteEdge,
    rects: dict[str, _Rect], occupied: dict[tuple[int, int], list[RouteEdge]],
    width: float, height: float, grid: float, clearance: float,
) -> list[Point]:
    source_stub = _move(start, source_side, grid)
    target_stub = _move(end, target_side, grid)
    start_cell = _cell(source_stub, grid)
    target_cell = _cell(target_stub, grid)
    max_x, max_y = int(width // grid), int(height // grid)
    blocked: set[tuple[int, int]] = set()
    for rect in rects.values():
        left = max(0, int((rect.left - clearance) // grid))
        right = min(max_x, int((rect.right + clearance) // grid))
        top = max(0, int((rect.top - clearance) // grid))
        bottom = min(max_y, int((rect.bottom + clearance) // grid))
        blocked.update((x, y) for x in range(left, right + 1) for y in range(top, bottom + 1))
    # Only the small port corridors are open; the rest of source and target
    # remain obstacles so a route cannot take a shortcut through either node.
    for cell in _route_cells([start, source_stub], grid):
        blocked.discard(cell)
    for cell in _route_cells([target_stub, end], grid):
        blocked.discard(cell)
    blocked.discard(start_cell)
    blocked.discard(target_cell)
    serial = count()
    queue: list[tuple[float, int, tuple[int, int], tuple[int, int] | None]] = []
    heappush(queue, (0.0, next(serial), start_cell, None))
    best = {(start_cell, None): 0.0}
    parent: dict[tuple[tuple[int, int], tuple[int, int] | None], tuple[tuple[int, int], tuple[int, int] | None]] = {}
    final_state = None
    while queue:
        _, _, cell, direction = heappop(queue)
        state = (cell, direction)
        cost = best[state]
        if cell == target_cell:
            final_state = state
            break
        for step in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            neighbor = (cell[0] + step[0], cell[1] + step[1])
            if not (0 <= neighbor[0] <= max_x and 0 <= neighbor[1] <= max_y) or neighbor in blocked:
                continue
            move_cost = 1.0 + (1.8 if direction is not None and direction != step else 0.0)
            users = occupied.get(neighbor, [])
            if users:
                shared = any(item.source == edge.source or item.target == edge.target for item in users)
                move_cost += -0.35 if shared else 9.0
            next_state = (neighbor, step)
            next_cost = cost + move_cost
            if next_cost >= best.get(next_state, float("inf")):
                continue
            best[next_state] = next_cost
            parent[next_state] = state
            heuristic = abs(neighbor[0] - target_cell[0]) + abs(neighbor[1] - target_cell[1])
            heappush(queue, (next_cost + heuristic, next(serial), neighbor, step))
    if final_state is None:
        return _obstacle_fallback(
            start, end, source_stub, target_stub, rects.values(),
            occupied, edge, width, height, clearance, grid,
        )
    cells = []
    state = final_state
    while True:
        cells.append(state[0])
        if state not in parent:
            break
        state = parent[state]
    cells.reverse()
    start_grid = Point(x=cells[0][0] * grid, y=cells[0][1] * grid)
    end_grid = Point(x=cells[-1][0] * grid, y=cells[-1][1] * grid)
    points = [start, source_stub]
    points.extend(_orthogonal_bridge(source_stub, start_grid, source_side))
    points.extend(Point(x=cell[0] * grid, y=cell[1] * grid) for cell in cells[1:-1])
    points.extend(_orthogonal_bridge(end_grid, target_stub, target_side))
    points.extend([target_stub, end])
    return points


def _obstacle_fallback(
    start: Point, end: Point, source_stub: Point, target_stub: Point,
    rects: Iterable[_Rect], occupied: dict[tuple[int, int], list[RouteEdge]], edge: RouteEdge,
    width: float, height: float, clearance: float, grid: float,
) -> list[Point]:
    """Choose an empty channel when the grid search is boxed in by dense nodes."""
    rect_list = list(rects)
    xs = [8.0, max(8.0, width - 8.0)]
    ys = [8.0, max(8.0, height - 8.0)]
    for rect in rect_list:
        xs.extend((max(8.0, rect.left - clearance - 4), min(width - 8.0, rect.right + clearance + 4)))
        ys.extend((max(8.0, rect.top - clearance - 4), min(height - 8.0, rect.bottom + clearance + 4)))
    candidates: list[list[Point]] = []
    for x in xs:
        candidates.append([start, source_stub, Point(x=x, y=source_stub.y),
                           Point(x=x, y=target_stub.y), target_stub, end])
    for y in ys:
        candidates.append([start, source_stub, Point(x=source_stub.x, y=y),
                           Point(x=target_stub.x, y=y), target_stub, end])
    def score(route: list[Point]) -> tuple[int, int, float, int]:
        hits = sum(_segment_enters_rect(a, b, rect) for a, b in zip(route, route[1:]) for rect in rect_list)
        conflicts = 0
        for cell in _route_cells(route, grid):
            users = occupied.get(cell, [])
            if users and not any(item.source == edge.source or item.target == edge.target for item in users):
                conflicts += 1
        length = sum(abs(a.x - b.x) + abs(a.y - b.y) for a, b in zip(route, route[1:]))
        return hits, conflicts, length, len(route)
    return min(candidates, key=score)


def _feedback_route(
    start: Point, end: Point, source_side: str, target_side: str,
    rects: Iterable[_Rect], lane: int, width: float, height: float,
) -> list[Point]:
    rect_list = list(rects)
    top = min(rect.top for rect in rect_list)
    bottom = max(rect.bottom for rect in rect_list)
    top_space, bottom_space = top, height - bottom
    use_top = top_space > bottom_space and top_space >= 28
    lane_gap = 14.0
    if use_top:
        y = max(10.0, top - 20.0 - lane * lane_gap)
        return [start, Point(x=start.x, y=y), Point(x=end.x, y=y), end]
    y = min(height - 10.0, bottom + 20.0 + lane * lane_gap)
    return [start, Point(x=start.x, y=y), Point(x=end.x, y=y), end]


def _move(point: Point, side: str, distance: float) -> Point:
    dx, dy = {"left": (-distance, 0), "right": (distance, 0),
              "top": (0, -distance), "bottom": (0, distance)}[side]
    return Point(x=point.x + dx, y=point.y + dy)


def _orthogonal_bridge(start: Point, end: Point, side: str) -> list[Point]:
    if start == end:
        return []
    if side in {"left", "right"}:
        return [Point(x=end.x, y=start.y), end]
    return [Point(x=start.x, y=end.y), end]


def _cell(point: Point, grid: float) -> tuple[int, int]:
    return round(point.x / grid), round(point.y / grid)


def _route_cells(route: list[Point], grid: float) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for start, end in zip(route, route[1:]):
        a, b = _cell(start, grid), _cell(end, grid)
        if a[0] == b[0]:
            cells.update((a[0], y) for y in range(min(a[1], b[1]), max(a[1], b[1]) + 1))
        elif a[1] == b[1]:
            cells.update((x, a[1]) for x in range(min(a[0], b[0]), max(a[0], b[0]) + 1))
    return cells


def _compact(points: list[Point]) -> list[Point]:
    compact: list[Point] = []
    for point in points:
        if compact and point == compact[-1]:
            continue
        if len(compact) >= 2:
            a, b = compact[-2], compact[-1]
            if (a.x == b.x == point.x) or (a.y == b.y == point.y):
                compact[-1] = point
                continue
        compact.append(point)
    return compact


def _segment_intersection(a1: Point, a2: Point, b1: Point, b2: Point) -> str | None:
    a_vertical, b_vertical = a1.x == a2.x, b1.x == b2.x
    if a_vertical != b_vertical:
        vertical = (a1, a2) if a_vertical else (b1, b2)
        horizontal = (b1, b2) if a_vertical else (a1, a2)
        x, y = vertical[0].x, horizontal[0].y
        if (min(vertical[0].y, vertical[1].y) < y < max(vertical[0].y, vertical[1].y)
                and min(horizontal[0].x, horizontal[1].x) < x < max(horizontal[0].x, horizontal[1].x)):
            return "cross"
        return None
    if a_vertical and a1.x == b1.x:
        overlap = min(max(a1.y, a2.y), max(b1.y, b2.y)) - max(min(a1.y, a2.y), min(b1.y, b2.y))
        return "overlap" if overlap > 1 else None
    if not a_vertical and a1.y == b1.y:
        overlap = min(max(a1.x, a2.x), max(b1.x, b2.x)) - max(min(a1.x, a2.x), min(b1.x, b2.x))
        return "overlap" if overlap > 1 else None
    return None


def _segment_enters_rect(start: Point, end: Point, rect: _Rect) -> bool:
    if start.x == end.x:
        return rect.left < start.x < rect.right and max(min(start.y, end.y), rect.top) < min(max(start.y, end.y), rect.bottom)
    if start.y == end.y:
        return rect.top < start.y < rect.bottom and max(min(start.x, end.x), rect.left) < min(max(start.x, end.x), rect.right)
    return False
