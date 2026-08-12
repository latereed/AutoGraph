"""Deterministic, template-aware layouts for scientific Figure IR."""

from collections import defaultdict, deque

from autograf.schema import EdgeRole, FigureDocument, Point, ReadingDirection


def resolve_positions(document: FigureDocument) -> dict[str, Point]:
    positions = {node.id: node.position for node in document.nodes if node.position is not None}
    if len(positions) == len(document.nodes):
        return positions

    template = str(document.metadata.get("template_id", "pipeline-horizontal"))
    if template == "grouped-swimlanes" and document.groups:
        generated = _grouped_swimlane_positions(document)
    else:
        generated = _layered_positions(document, compact=template == "compact-architecture")
    generated.update(positions)
    return generated


def _layered_positions(document: FigureDocument, *, compact: bool = False) -> dict[str, Point]:
    layers = _topological_layers(document)
    margin = document.canvas.margin + 16
    x_gap, y_gap = (82.0, 46.0) if compact else (120.0, 72.0)
    max_width = max(node.size.width for node in document.nodes)
    max_height = max(node.size.height for node in document.nodes)
    node_by_id = {node.id: node for node in document.nodes}
    positions: dict[str, Point] = {}
    for layer_index, layer in enumerate(layers):
        cursor = margin
        for node_id in layer:
            node = node_by_id[node_id]
            if node.position is not None:
                continue
            if document.canvas.reading_direction == ReadingDirection.LEFT_TO_RIGHT:
                point = Point(x=margin + layer_index * (max_width + x_gap), y=cursor)
                cursor += node.size.height + y_gap
            else:
                point = Point(x=cursor, y=margin + layer_index * (max_height + y_gap))
                cursor += node.size.width + x_gap
            positions[node.id] = point
    return positions


def _grouped_swimlane_positions(document: FigureDocument) -> dict[str, Point]:
    margin = document.canvas.margin + 24
    max_width = max(node.size.width for node in document.nodes)
    max_height = max(node.size.height for node in document.nodes)
    x_gap, y_gap, lane_gap = 170.0, 34.0, 42.0
    node_by_id = {node.id: node for node in document.nodes}
    grouped_ids = {node.id for node in document.nodes if node.group_id}
    lanes = [
        [node.id for node in document.nodes if node.group_id == group.id]
        for group in document.groups
    ]
    ungrouped = [node.id for node in document.nodes if node.id not in grouped_ids]
    if ungrouped:
        lanes.append(ungrouped)
    positions: dict[str, Point] = {}
    lane_top = margin
    for lane in [item for item in lanes if item]:
        layers = _layers_for_nodes(document, set(lane))
        max_rows = max((len(layer) for layer in layers), default=1)
        lane_height = 52 + max_rows * max_height + max(0, max_rows - 1) * y_gap + 30
        for layer_index, layer in enumerate(layers):
            block_height = len(layer) * max_height + max(0, len(layer) - 1) * y_gap
            row_top = lane_top + 42 + max(0.0, (lane_height - 72 - block_height) / 2)
            for row_index, node_id in enumerate(layer):
                node = node_by_id[node_id]
                positions[node_id] = Point(
                    x=margin + layer_index * (max_width + x_gap),
                    y=row_top + row_index * (max_height + y_gap),
                )
        lane_top += lane_height + lane_gap
    return positions


def _topological_layers(document: FigureDocument) -> list[list[str]]:
    return _layers_for_nodes(document, {node.id for node in document.nodes})


def _layers_for_nodes(document: FigureDocument, included: set[str]) -> list[list[str]]:
    order = [node.id for node in document.nodes if node.id in included]
    indegree = dict.fromkeys(order, 0)
    outgoing: dict[str, list[str]] = defaultdict(list)
    incoming: dict[str, list[str]] = defaultdict(list)
    rank_roles = {
        EdgeRole.DATA_FLOW, EdgeRole.CONTROL_FLOW, EdgeRole.CONDITIONAL,
        EdgeRole.PARALLEL, EdgeRole.SEQUENTIAL,
    }
    for edge in document.edges:
        if edge.source not in included or edge.target not in included:
            continue
        # Feedback and supporting evidence must not turn the primary method DAG
        # into one large cyclic layer.
        if edge.role not in rank_roles:
            continue
        outgoing[edge.source].append(edge.target)
        incoming[edge.target].append(edge.source)
        indegree[edge.target] += 1
    queue = deque(node_id for node_id in order if indegree[node_id] == 0)
    levels = {node_id: 0 for node_id in queue}
    visited: set[str] = set()
    while queue:
        node_id = queue.popleft()
        visited.add(node_id)
        for target in outgoing[node_id]:
            levels[target] = max(levels.get(target, 0), levels[node_id] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    fallback = max(levels.values(), default=-1) + 1
    for node_id in order:
        if node_id not in visited:
            levels[node_id] = fallback
    layers = [[node_id for node_id in order if levels[node_id] == level]
              for level in range(max(levels.values(), default=0) + 1)]
    positions = {node_id: index for index, node_id in enumerate(order)}
    # Alternating barycentric sweeps reduce crossings in dense branch/merge graphs.
    for _ in range(4):
        for layer_index in range(1, len(layers)):
            layers[layer_index].sort(key=lambda node_id: (
                sum(positions.get(parent, 0) for parent in incoming[node_id])
                / max(1, len(incoming[node_id])), positions[node_id],
            ))
            positions.update({node_id: index for index, node_id in enumerate(layers[layer_index])})
        for layer_index in range(len(layers) - 2, -1, -1):
            layers[layer_index].sort(key=lambda node_id: (
                sum(positions.get(child, 0) for child in outgoing[node_id])
                / max(1, len(outgoing[node_id])), positions[node_id],
            ))
            positions.update({node_id: index for index, node_id in enumerate(layers[layer_index])})
    return layers
