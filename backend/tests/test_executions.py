"""Execution history, webhooks, health, and authorization."""

import uuid

from app.redis_client import get_execution_state
from tests.conftest import auth
from tests.test_engine import _paid_graph, _run, _save


def test_execute_records_history(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 5, "email": "a@b.com"})
    listing = client.get(f"/workflows/{workflow['id']}/executions", headers=auth(user_a))
    assert listing.status_code == 200
    assert listing.json()[0]["id"] == execution["id"]
    assert listing.json()[0]["status"] == "success"
    assert listing.json()[0]["trigger"] == "manual"


def test_execution_detail_includes_node_rows(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 5, "email": "a@b.com"})
    assert execution["input_data"]["amount"] == 5
    assert len(execution["node_executions"]) == 5
    assert execution["node_executions"][0]["step_index"] == 1
    assert execution["node_executions"][0]["status"] == "success"


def test_cannot_read_another_users_execution(client, user_a, user_b):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 5, "email": "a@b.com"})
    response = client.get(f"/executions/{execution['id']}", headers=auth(user_b))
    assert response.status_code == 404


def test_cannot_list_another_users_history(client, user_a, user_b):
    workflow = _save(client, user_a, _paid_graph())
    _run(client, user_a, workflow["id"], {"status": "paid", "amount": 5, "email": "a@b.com"})
    response = client.get(f"/workflows/{workflow['id']}/executions", headers=auth(user_b))
    assert response.status_code == 404


def test_cannot_execute_another_users_workflow(client, user_a, user_b):
    workflow = _save(client, user_a, _paid_graph())
    response = client.post(
        f"/workflows/{workflow['id']}/execute",
        headers=auth(user_b),
        json={"input": {"status": "paid"}},
    )
    assert response.status_code == 404


def test_execute_requires_an_object_payload(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    response = client.post(
        f"/workflows/{workflow['id']}/execute",
        headers=auth(user_a),
        json={"input": ["not", "an", "object"]},
    )
    assert response.status_code == 422


def test_missing_execution_is_404(client, user_a):
    response = client.get(f"/executions/{uuid.uuid4()}", headers=auth(user_a))
    assert response.status_code == 404


def test_deleting_a_workflow_removes_its_history(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 5, "email": "a@b.com"})
    assert client.delete(f"/workflows/{workflow['id']}", headers=auth(user_a)).status_code == 204
    assert client.get(f"/executions/{execution['id']}", headers=auth(user_a)).status_code == 404


def test_webhook_trigger_with_secret(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    response = client.post(
        f"/webhooks/{workflow['id']}",
        headers={"X-Webhook-Token": workflow["webhook_secret"]},
        json={"input": {"status": "paid", "amount": 9, "email": "a@b.com"}},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["trigger"] == "webhook"
    assert body["status"] == "success"
    detail = client.get(f"/executions/{body['id']}", headers=auth(user_a))
    assert detail.json()["output_data"]["total"] == 9


def test_webhook_rejects_a_bad_secret(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    response = client.post(
        f"/webhooks/{workflow['id']}",
        headers={"X-Webhook-Token": "nope"},
        json={"input": {"status": "paid"}},
    )
    assert response.status_code == 401


def test_webhook_answers_the_same_for_a_missing_workflow_and_a_bad_token(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    headers = {"X-Webhook-Token": "nope"}
    existing = client.post(f"/webhooks/{workflow['id']}", headers=headers, json={"input": {}})
    missing = client.post(f"/webhooks/{uuid.uuid4()}", headers=headers, json={"input": {}})
    assert existing.status_code == missing.status_code == 401
    assert existing.json() == missing.json()


def test_webhook_rejects_a_non_ascii_token(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    response = client.post(
        f"/webhooks/{workflow['id']}",
        headers={"X-Webhook-Token": "caf\u00e9".encode("latin-1")},
        json={"input": {}},
    )
    assert response.status_code == 401


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}


def test_root_names_the_service(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["name"] == "FlowForge"


def test_execution_state_is_written_to_redis(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 5, "email": "a@b.com"})
    state = get_execution_state(execution["id"])
    assert state["status"] == "success"
    assert state["error"] is None


def test_async_execute_returns_before_the_worker_finishes(client, user_a, monkeypatch):
    monkeypatch.setattr("app.routers.workflows.settings.sync_execution", False)
    monkeypatch.setattr("app.routers.webhooks.settings.sync_execution", False)
    workflow = _save(client, user_a, _paid_graph())
    response = client.post(
        f"/workflows/{workflow['id']}/execute",
        headers=auth(user_a),
        json={"input": {"status": "paid", "amount": 5, "email": "a@b.com"}},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "pending"
    execution_id = response.json()["id"]
    detail = None
    for _ in range(50):
        detail = client.get(f"/executions/{execution_id}", headers=auth(user_a)).json()
        if detail["status"] in {"success", "failed"}:
            break
    assert detail["status"] == "success"
