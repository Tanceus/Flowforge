"""A run lives in a thread, so it dies with the server. The next start must close it."""

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import NodeExecution, WorkflowExecution, utcnow
from app.redis_client import get_execution_state, set_execution_state
from tests.conftest import auth
from tests.test_engine import _run, _save
from tests.test_failure_recording import _two_nodes


@pytest.fixture
def restart(monkeypatch):
    def start_again():
        monkeypatch.setattr(settings, "testing", False)
        with TestClient(app):
            pass

    return start_again


def _leave_unfinished(user, workflow, status, node_statuses=()):
    """Store what a killed server leaves behind."""
    with SessionLocal() as db:
        execution = WorkflowExecution(
            workflow_id=workflow["id"],
            user_id=user["user"]["id"],
            status=status,
            started_at=utcnow() if status == "running" else None,
        )
        db.add(execution)
        db.flush()
        for index, node_status in enumerate(node_statuses, start=1):
            db.add(
                NodeExecution(
                    execution_id=execution.id,
                    node_id=str(index),
                    node_type="delay",
                    node_name="Wait",
                    step_index=index,
                    status=node_status,
                )
            )
        db.commit()
        set_execution_state(execution.id, {"status": status})
        return execution.id


def _get(client, user, execution_id):
    return client.get(f"/executions/{execution_id}", headers=auth(user)).json()


def test_restart_fails_a_run_that_was_cut_off(client, user_a, restart):
    workflow = _save(client, user_a, _two_nodes("response"))
    execution_id = _leave_unfinished(user_a, workflow, "running", ["success", "running"])
    restart()
    execution = _get(client, user_a, execution_id)
    assert execution["status"] == "failed"
    assert "server stopped" in execution["error"]
    assert execution["finished_at"]
    done, cut_off = execution["node_executions"]
    assert (done["status"], done["error"]) == ("success", None)
    assert (cut_off["status"], cut_off["error"]) == ("failed", execution["error"])
    assert cut_off["finished_at"]
    assert get_execution_state(execution_id)["status"] == "failed"


def test_restart_fails_a_run_that_never_began(client, user_a, restart):
    workflow = _save(client, user_a, _two_nodes("response"))
    execution_id = _leave_unfinished(user_a, workflow, "pending")
    restart()
    execution = _get(client, user_a, execution_id)
    assert execution["status"] == "failed"
    assert "server stopped" in execution["error"]


def test_restart_leaves_finished_runs_alone(client, user_a, restart):
    good = _save(client, user_a, _two_nodes("response"))
    bad = _save(client, user_a, _two_nodes("delay", {"seconds": "nan"}))
    before = [_run(client, user_a, workflow["id"], {"ok": True}) for workflow in (good, bad)]
    assert [execution["status"] for execution in before] == ["success", "failed"]
    restart()
    assert [_get(client, user_a, execution["id"]) for execution in before] == before
