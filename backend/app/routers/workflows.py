"""Workflow CRUD and manual execution."""

import threading

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.engine.executor import run_execution
from app.models import User, WorkflowExecution
from app.schemas import (
    ExecuteRequest,
    ExecutionSummary,
    WorkflowCreate,
    WorkflowDetail,
    WorkflowSummary,
    WorkflowUpdate,
)
from app.services.workflows import create_workflow, delete_workflow, get_owned_workflow, list_workflows, update_workflow

router = APIRouter(prefix="/workflows", tags=["workflows"])


def launch_execution(execution_id: str) -> threading.Thread:
    thread = threading.Thread(target=run_execution, args=(execution_id,), name=f"flowforge-{execution_id[:8]}", daemon=True)
    thread.start()
    return thread


@router.post("", response_model=WorkflowDetail, status_code=201)
def create(payload: WorkflowCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    workflow = create_workflow(db, user, payload)
    return _detail(workflow, 0)


@router.get("", response_model=list[WorkflowSummary])
def list_mine(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        WorkflowSummary(
            id=workflow.id,
            name=workflow.name,
            description=workflow.description,
            node_count=count,
            created_at=workflow.created_at,
            updated_at=workflow.updated_at,
        )
        for workflow, count in list_workflows(db, user)
    ]


@router.get("/{workflow_id}", response_model=WorkflowDetail)
def get_one(workflow_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    workflow = get_owned_workflow(db, user, workflow_id)
    return _detail(workflow, len(workflow.nodes))


@router.put("/{workflow_id}", response_model=WorkflowDetail)
def update(
    workflow_id: str,
    payload: WorkflowUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    workflow = get_owned_workflow(db, user, workflow_id)
    workflow = update_workflow(db, workflow, payload)
    return _detail(workflow, len(workflow.nodes))


@router.delete("/{workflow_id}", status_code=204)
def remove(workflow_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    workflow = get_owned_workflow(db, user, workflow_id)
    delete_workflow(db, workflow)
    return Response(status_code=204)


@router.post("/{workflow_id}/execute", response_model=ExecutionSummary, status_code=202)
def execute(
    workflow_id: str,
    payload: ExecuteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    workflow = get_owned_workflow(db, user, workflow_id)
    execution = _queue(db, workflow.id, user.id, payload.input, "manual")
    _start(execution.id)
    if settings.sync_execution:
        db.expire_all()
        execution = db.get(WorkflowExecution, execution.id)
    return execution


@router.get("/{workflow_id}/executions", response_model=list[ExecutionSummary])
def list_executions(workflow_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_owned_workflow(db, user, workflow_id)
    rows = db.scalars(
        select(WorkflowExecution)
        .where(WorkflowExecution.workflow_id == workflow_id)
        .order_by(WorkflowExecution.created_at.desc())
        .limit(50)
    ).all()
    return rows


def _queue(db: Session, workflow_id: str, user_id: str, data: dict, trigger: str) -> WorkflowExecution:
    execution = WorkflowExecution(
        workflow_id=workflow_id,
        user_id=user_id,
        status="pending",
        trigger=trigger,
        input_data=data,
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)
    return execution


def _start(execution_id: str) -> None:
    thread = launch_execution(execution_id)
    if settings.sync_execution:
        thread.join(settings.execution_join_timeout)


def _detail(workflow, node_count: int) -> WorkflowDetail:
    return WorkflowDetail(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        node_count=node_count,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
        webhook_secret=workflow.webhook_secret,
        nodes=[
            {
                "id": node.id,
                "type": node.type,
                "name": node.name,
                "config": node.config or {},
                "position_x": node.position_x,
                "position_y": node.position_y,
            }
            for node in workflow.nodes
        ],
        edges=[
            {
                "id": edge.id,
                "source_node_id": edge.source_node_id,
                "target_node_id": edge.target_node_id,
                "source_handle": edge.source_handle or "",
            }
            for edge in workflow.edges
        ],
    )
