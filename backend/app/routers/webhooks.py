"""Public webhook trigger. The workflow id and its secret are both required."""

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Workflow, WorkflowExecution
from app.routers.workflows import _queue, _start
from app.schemas import ExecuteRequest, ExecutionSummary

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/{workflow_id}", response_model=ExecutionSummary, status_code=202)
def trigger(
    workflow_id: str,
    payload: ExecuteRequest,
    db: Session = Depends(get_db),
    x_webhook_token: str | None = Header(default=None),
):
    workflow = db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    token = x_webhook_token or ""
    if not secrets.compare_digest(token, workflow.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook token")
    execution = _queue(db, workflow.id, workflow.user_id, payload.input, "webhook")
    _start(execution.id)
    if settings.sync_execution:
        db.expire_all()
        execution = db.get(WorkflowExecution, execution.id)
    return execution
