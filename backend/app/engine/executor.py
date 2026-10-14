"""Walk a workflow graph and persist every step.

The walk is deterministic: one start node, condition nodes pick one branch,
and every other node follows its outgoing connections in saved order.
Each node runs at most once. A step ceiling stops a graph that still loops.
"""

import logging
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.constants import MAX_STEPS
from app.engine.nodes import NodeError, execute_node
from app.engine.validate import GraphError, validate_graph
from app.models import NodeExecution, Workflow, WorkflowEdge, WorkflowExecution, WorkflowNode, utcnow
from app.redis_client import cache_workflow, get_cached_workflow, set_execution_state

logger = logging.getLogger(__name__)


def load_graph(db: Session, workflow_id: str) -> dict:
    cached = get_cached_workflow(workflow_id)
    if cached is not None:
        return cached
    nodes = db.scalars(select(WorkflowNode).where(WorkflowNode.workflow_id == workflow_id)).all()
    edges = db.scalars(select(WorkflowEdge).where(WorkflowEdge.workflow_id == workflow_id)).all()
    graph = {
        "nodes": [
            {
                "id": node.id,
                "type": node.type,
                "name": node.name,
                "config": node.config or {},
                "position_x": node.position_x,
                "position_y": node.position_y,
            }
            for node in nodes
        ],
        "edges": [
            {
                "id": edge.id,
                "source_node_id": edge.source_node_id,
                "target_node_id": edge.target_node_id,
                "source_handle": edge.source_handle or "",
            }
            for edge in edges
        ],
    }
    cache_workflow(workflow_id, graph)
    return graph


def run_execution(execution_id: str) -> None:
    """Worker entrypoint. Opens its own session so it can run off the request thread."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        execute_in_session(db, execution_id)
    finally:
        db.close()


def execute_in_session(db: Session, execution_id: str) -> None:
    execution = db.get(WorkflowExecution, execution_id)
    if execution is None:
        logger.error("Execution %s disappeared before it could run", execution_id)
        return
    execution.status = "running"
    execution.started_at = utcnow()
    db.commit()
    set_execution_state(execution_id, {"status": "running", "current_node_id": None, "step": 0})

    try:
        workflow = db.get(Workflow, execution.workflow_id)
        if workflow is None:
            raise GraphError("Workflow no longer exists")
        graph = load_graph(db, workflow.id)
        start_id = validate_graph(graph["nodes"], graph["edges"])
        output = _walk(db, execution, graph, start_id, execution.input_data or {})
        execution.status = "success"
        execution.output_data = output
        execution.error = None
    except (GraphError, NodeError) as exc:
        execution.status = "failed"
        execution.error = str(exc)
        logger.info("Execution %s failed: %s", execution_id, exc)
    except Exception as exc:
        execution.status = "failed"
        execution.error = f"Unexpected error: {exc}"
        logger.exception("Execution %s crashed", execution_id)
    finally:
        execution.finished_at = utcnow()
        db.commit()
        set_execution_state(
            execution_id,
            {
                "status": execution.status,
                "current_node_id": None,
                "step": None,
                "error": execution.error,
            },
        )


def _walk(db: Session, execution: WorkflowExecution, graph: dict, start_id: str, data: dict) -> dict:
    nodes = {node["id"]: node for node in graph["nodes"]}
    outgoing: dict[str, list[dict]] = defaultdict(list)
    for edge in graph["edges"]:
        outgoing[edge["source_node_id"]].append(edge)

    steps = {"count": 0}
    ran: set[str] = set()
    stack: set[str] = set()
    final = {"value": data, "set": False}

    def walk(node_id: str, payload: dict) -> None:
        if node_id in ran:
            return
        if node_id in stack:
            raise GraphError("Cycle detected during execution")
        if steps["count"] >= MAX_STEPS:
            raise GraphError(f"Execution exceeded the maximum of {MAX_STEPS} node steps")
        node = nodes[node_id]
        steps["count"] += 1
        set_execution_state(
            execution.id,
            {"status": "running", "current_node_id": node_id, "step": steps["count"]},
        )
        stack.add(node_id)
        ran.add(node_id)
        result = _run_node(db, execution, node, payload, steps["count"])
        forwarded = result["output"]
        if node["type"] == "response":
            final["value"] = forwarded
            final["set"] = True
        next_edges = outgoing.get(node_id, [])
        if node["type"] == "condition":
            handle = "true" if result.get("branch") else "false"
            next_edges = [edge for edge in next_edges if (edge.get("source_handle") or "") == handle]
        if not next_edges and not final["set"]:
            final["value"] = forwarded
            final["set"] = True
        for edge in next_edges:
            walk(edge["target_node_id"], forwarded)
        stack.remove(node_id)

    walk(start_id, data)
    return final["value"]


def _run_node(db: Session, execution: WorkflowExecution, node: dict, payload: dict, step_index: int) -> dict:
    row = NodeExecution(
        execution_id=execution.id,
        node_id=node["id"],
        node_type=node["type"],
        node_name=node["name"],
        step_index=step_index,
        status="running",
        input_data=payload,
        started_at=utcnow(),
    )
    db.add(row)
    db.flush()
    try:
        result = execute_node(
            node["type"],
            node.get("config") or {},
            payload,
            {
                "db": db,
                "user_id": execution.user_id,
                "workflow_id": execution.workflow_id,
                "execution_id": execution.id,
                "node_id": node["id"],
            },
        )
    except NodeError as exc:
        row.status = "failed"
        row.error = str(exc)
        row.finished_at = utcnow()
        db.commit()
        raise
    output = result["output"]
    if node["type"] == "condition":
        row.output_data = {"branch": bool(result.get("branch")), "data": output}
    else:
        row.output_data = output
    row.status = "success"
    row.finished_at = utcnow()
    db.commit()
    return result
