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
    # One answer for both cases, so a caller cannot learn which workflow ids exist.
    # Bytes, because compare_digest raises TypeError on non-ASCII strings.
    expected = workflow.webhook_secret if workflow else secrets.token_urlsafe(24)
    matches = secrets.compare_digest((x_webhook_token or "").encode(), expected.encode())
    if workflow is None or not matches:
        raise HTTPException(status_code=401, detail="Invalid workflow id or webhook token")
    execution = _queue(db, workflow.id, workflow.user_id, payload.input, "webhook")
    _start(execution.id)
    if settings.sync_execution:
        db.expire_all()
        execution = db.get(WorkflowExecution, execution.id)
    return execution
