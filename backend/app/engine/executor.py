"""Walk a workflow graph and persist every step.

The walk is deterministic: one start node, condition nodes pick one branch,
and every other node follows its outgoing connections in saved order.
Each node runs at most once. A step ceiling stops a graph that still loops.
"""

import logging
from collections import defaultdict

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.engine.constants import MAX_STEPS
from app.engine.nodes import NodeError, execute_node
from app.engine.validate import GraphError, validate_graph
from app.models import NodeExecution, Workflow, WorkflowEdge, WorkflowExecution, WorkflowNode, utcnow
from app.redis_client import cache_workflow, get_cached_workflow, set_execution_state

logger = logging.getLogger(__name__)

INTERRUPTED = "The server stopped before this run finished. Steps that already ran were not undone."


def load_graph(db: Session, workflow_id: str) -> dict:
    # Read before the graph. If a save lands in between, the entry carries the old version and is ignored.
    updated_at = db.scalar(select(Workflow.updated_at).where(Workflow.id == workflow_id))
    version = updated_at.isoformat() if updated_at else ""
    cached = get_cached_workflow(workflow_id, version)
    if cached is not None:
        return cached
    nodes = db.scalars(select(WorkflowNode).where(WorkflowNode.workflow_id == workflow_id)).all()
    edges = db.scalars(
        select(WorkflowEdge).where(WorkflowEdge.workflow_id == workflow_id).order_by(WorkflowEdge.sort_order)
    ).all()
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
    cache_workflow(workflow_id, version, graph)
    return graph


def run_execution(execution_id: str) -> None:
    """Worker entrypoint. Opens its own session so it can run off the request thread."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        execute_in_session(db, execution_id)
    finally:
        db.close()


def recover_interrupted_runs() -> None:
    """Fail runs left behind by a stopped server. Only call this before serving requests.

    Runs live in this process's threads, so at startup every unfinished run is dead.
    They are not retried, because an HTTP or Save Data step may already have run.
    """
    from app.database import SessionLocal

    closed = {"status": "failed", "error": INTERRUPTED, "finished_at": utcnow()}
    with SessionLocal() as db:
        execution_ids = db.scalars(
            update(WorkflowExecution)
            .where(WorkflowExecution.status.in_(("pending", "running")))
            .values(**closed)
            .returning(WorkflowExecution.id)
        ).all()
        db.execute(update(NodeExecution).where(NodeExecution.status == "running").values(**closed))
        db.commit()
    for execution_id in execution_ids:
        set_execution_state(
            execution_id,
            {"status": "failed", "current_node_id": None, "step": None, "error": INTERRUPTED},
        )
    if execution_ids:
        logger.warning("Marked %s interrupted run(s) as failed", len(execution_ids))


def execute_in_session(db: Session, execution_id: str) -> None:
    execution = db.get(WorkflowExecution, execution_id)
    if execution is None:
        logger.error("Execution %s disappeared before it could run", execution_id)
        return
    execution.status = "running"
    execution.started_at = utcnow()
    db.commit()
    set_execution_state(execution_id, {"status": "running", "current_node_id": None, "step": 0})

    output = None
    error = None
    try:
        workflow = db.get(Workflow, execution.workflow_id)
        if workflow is None:
            raise GraphError("Workflow no longer exists")
        graph = load_graph(db, workflow.id)
        start_id = validate_graph(graph["nodes"], graph["edges"])
        output = _walk(db, execution, graph, start_id, execution.input_data or {})
    except (GraphError, NodeError) as exc:
        error = _error_text(exc)
        logger.info("Execution %s failed: %s", execution_id, error)
    except Exception as exc:
        error = _error_text(exc)
        logger.exception("Execution %s crashed", execution_id)
    _finish(db, execution_id, output, error)


def _finish(db: Session, execution_id: str, output: dict | None, error: str | None) -> None:
    """Write the final status. The rollback clears any failed write so this commit can succeed."""
    db.rollback()
    execution = db.get(WorkflowExecution, execution_id)
    if execution is None:
        logger.warning("Execution %s was deleted while it was running", execution_id)
        return
    execution.status = "failed" if error is not None else "success"
    execution.output_data = output
    execution.error = error
    execution.finished_at = utcnow()
    db.commit()
    set_execution_state(
        execution_id,
        {"status": execution.status, "current_node_id": None, "step": None, "error": error},
    )


def _error_text(exc: Exception) -> str:
    """Return a message that is safe to show and that the database can always store."""
    if isinstance(exc, SQLAlchemyError):
        return "Unexpected error: the data could not be stored"
    text = str(exc) if isinstance(exc, (GraphError, NodeError)) else f"Unexpected error: {exc}"
    return text.encode("utf-8", "replace").decode("utf-8").replace("\x00", "\ufffd")


def _walk(db: Session, execution: WorkflowExecution, graph: dict, start_id: str, data: dict) -> dict:
    nodes = {node["id"]: node for node in graph["nodes"]}
    outgoing: dict[str, list[dict]] = defaultdict(list)
    for edge in graph["edges"]:
        outgoing[edge["source_node_id"]].append(edge)

    steps = {"count": 0}
    ran: set[str] = set()
    stack: set[str] = set()
    final = {"value": data, "from_response": False}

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
            final["from_response"] = True
        next_edges = outgoing.get(node_id, [])
        if node["type"] == "condition":
            handle = "true" if result.get("branch") else "false"
            next_edges = [edge for edge in next_edges if (edge.get("source_handle") or "") == handle]
        if not next_edges and not final["from_response"]:
            final["value"] = forwarded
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
    # Committed before the node runs, so the row survives the rollback below.
    db.commit()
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
        output = result["output"]
        if node["type"] == "condition":
            row.output_data = {"branch": bool(result.get("branch")), "data": output}
        else:
            row.output_data = output
        row.status = "success"
        row.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        row.status = "failed"
        row.output_data = None
        row.error = _error_text(exc)
        row.finished_at = utcnow()
        db.commit()
        raise
    return result
