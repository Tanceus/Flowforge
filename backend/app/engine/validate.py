"""Graph checks run before any node executes.

A workflow must be an acyclic graph that starts at exactly one Webhook.
Any node except Response may have several outgoing connections. Only a
Condition chooses between them, using its true and false handles.
"""

from collections import defaultdict

from app.engine.constants import NODE_TYPES


class GraphError(Exception):
    pass


def validate_graph(nodes: list[dict], edges: list[dict]) -> str:
    """Return the start node id, or raise GraphError with a message safe to show users."""
    if not nodes:
        raise GraphError("Workflow has no nodes")

    ids = [node["id"] for node in nodes]
    if len(ids) != len(set(ids)):
        raise GraphError("Workflow contains duplicate node ids")

    by_id = {}
    for node in nodes:
        if node["type"] not in NODE_TYPES:
            raise GraphError(f"Unknown node type: {node['type']}")
        by_id[node["id"]] = node

    webhooks = [node for node in nodes if node["type"] == "webhook"]
    if len(webhooks) != 1:
        raise GraphError("Workflow must contain exactly one Webhook node")

    adjacency: dict[str, list[str]] = defaultdict(list)
    incoming = set()
    seen_edges = set()

    for edge in edges:
        source = edge["source_node_id"]
        target = edge["target_node_id"]
        handle = edge.get("source_handle") or ""
        if source not in by_id or target not in by_id:
            raise GraphError("A connection points at a node that is not in this workflow")
        if source == target:
            raise GraphError("A node cannot connect to itself")

        source_node = by_id[source]
        if source_node["type"] == "response":
            raise GraphError("Response nodes cannot have outgoing connections")
        if source_node["type"] == "condition":
            if handle not in {"true", "false"}:
                raise GraphError("Condition connections must use the true or false branch")
        elif handle:
            raise GraphError("Only condition nodes can use branch handles")
        if by_id[target]["type"] == "webhook":
            raise GraphError("The Webhook node cannot have an incoming connection")

        key = (source, target, handle)
        if key in seen_edges:
            raise GraphError("Duplicate connection")
        seen_edges.add(key)
        adjacency[source].append(target)
        incoming.add(target)

    starts = [node for node in nodes if node["id"] not in incoming]
    if len(starts) != 1 or starts[0]["type"] != "webhook":
        raise GraphError("The Webhook must be the only start node")

    color = {node_id: 0 for node_id in by_id}

    def visit(node_id: str) -> None:
        color[node_id] = 1
        for nxt in adjacency.get(node_id, []):
            if color[nxt] == 1:
                raise GraphError("Workflow contains a cycle")
            if color[nxt] == 0:
                visit(nxt)
        color[node_id] = 2

    for node_id in by_id:
        if color[node_id] == 0:
            visit(node_id)

    return webhooks[0]["id"]
