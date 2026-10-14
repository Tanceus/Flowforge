"""Execution detail."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas import ExecutionDetail
from app.services.workflows import get_owned_execution

router = APIRouter(prefix="/executions", tags=["executions"])


@router.get("/{execution_id}", response_model=ExecutionDetail)
def get_execution(execution_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    execution = get_owned_execution(db, user, execution_id)
    return ExecutionDetail(
        id=execution.id,
        workflow_id=execution.workflow_id,
        status=execution.status,
        trigger=execution.trigger,
        error=execution.error,
        started_at=execution.started_at,
        finished_at=execution.finished_at,
        created_at=execution.created_at,
        input_data=execution.input_data or {},
        output_data=execution.output_data,
        node_executions=[
            {
                "id": row.id,
                "node_id": row.node_id,
                "node_type": row.node_type,
                "node_name": row.node_name,
                "step_index": row.step_index,
                "status": row.status,
                "input_data": row.input_data,
                "output_data": row.output_data,
                "error": row.error,
                "started_at": row.started_at,
                "finished_at": row.finished_at,
            }
            for row in execution.node_runs
        ],
    )
