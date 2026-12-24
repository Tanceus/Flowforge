"""Ownership checks and graph persistence."""

import secrets

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import User, Workflow, WorkflowEdge, WorkflowExecution, WorkflowNode, utcnow
from app.redis_client import invalidate_workflow
from app.schemas import EdgeInput, NodeInput, WorkflowCreate, WorkflowUpdate


def create_workflow(db: Session, user: User, payload: WorkflowCreate) -> Workflow:
    workflow = Workflow(
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        webhook_secret=secrets.token_urlsafe(24),
    )
    db.add(workflow)
    db.commit()
    db.refresh(workflow)
    return workflow


def list_workflows(db: Session, user: User) -> list[tuple[Workflow, int]]:
    rows = db.execute(
        select(Workflow, func.count(WorkflowNode.id))
        .outerjoin(WorkflowNode, WorkflowNode.workflow_id == Workflow.id)
        .where(Workflow.user_id == user.id)
        .group_by(Workflow.id)
        .order_by(Workflow.updated_at.desc())
    ).all()
    return [(workflow, count) for workflow, count in rows]


def get_owned_workflow(db: Session, user: User, workflow_id: str) -> Workflow:
    workflow = db.get(Workflow, workflow_id)
    if workflow is None or workflow.user_id != user.id:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow


def update_workflow(db: Session, workflow: Workflow, payload: WorkflowUpdate) -> Workflow:
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Workflow name cannot be blank")
        workflow.name = name
    if payload.description is not None:
        workflow.description = payload.description.strip()
    if payload.nodes is not None or payload.edges is not None:
        if payload.nodes is None or payload.edges is None:
            raise HTTPException(status_code=400, detail="Nodes and connections must be saved together")
    try:
        if payload.nodes is not None and payload.edges is not None:
            _replace_graph(db, workflow, payload.nodes, payload.edges)
        workflow.updated_at = utcnow()
        db.commit()
    except IntegrityError as exc:
        # A node id belongs to another workflow, or two saves of this one overlapped.
        db.rollback()
        raise HTTPException(status_code=409, detail="The graph conflicts with saved data") from exc
    db.refresh(workflow)
    invalidate_workflow(workflow.id)
    return workflow


def delete_workflow(db: Session, workflow: Workflow) -> None:
    workflow_id = workflow.id
    db.delete(workflow)
    db.commit()
    invalidate_workflow(workflow_id)


def _replace_graph(db: Session, workflow: Workflow, nodes: list[NodeInput], edges: list[EdgeInput]) -> None:
    node_ids = [node.id for node in nodes]
    if len(node_ids) != len(set(node_ids)):
        raise HTTPException(status_code=400, detail="Workflow contains duplicate node ids")
    known = set(node_ids)
    seen = set()
    for edge in edges:
        if edge.source_node_id == edge.target_node_id:
            raise HTTPException(status_code=400, detail="A node cannot connect to itself")
        if edge.source_node_id not in known or edge.target_node_id not in known:
            raise HTTPException(status_code=400, detail="A connection points at a node that is not in this workflow")
        key = (edge.source_node_id, edge.target_node_id, edge.source_handle or "")
        if key in seen:
            raise HTTPException(status_code=400, detail="Duplicate connection")
        seen.add(key)

    db.query(WorkflowEdge).filter(WorkflowEdge.workflow_id == workflow.id).delete(synchronize_session=False)
    db.query(WorkflowNode).filter(WorkflowNode.workflow_id == workflow.id).delete(synchronize_session=False)
    db.flush()

    for node in nodes:
        db.add(
            WorkflowNode(
                id=node.id,
                workflow_id=workflow.id,
                type=node.type,
                name=node.name.strip(),
                config=node.config,
                position_x=node.position_x,
                position_y=node.position_y,
            )
        )
    db.flush()
    for index, edge in enumerate(edges):
        db.add(
            WorkflowEdge(
                workflow_id=workflow.id,
                source_node_id=edge.source_node_id,
                target_node_id=edge.target_node_id,
                source_handle=edge.source_handle or "",
                sort_order=index,
            )
        )


def get_owned_execution(db: Session, user: User, execution_id: str) -> WorkflowExecution:
    execution = db.get(WorkflowExecution, execution_id)
    if execution is None or execution.user_id != user.id:
        raise HTTPException(status_code=404, detail="Execution not found")
    return execution


