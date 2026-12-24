"""Graph validation and in-process node execution."""

import uuid

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.engine import executor
from app.engine.constants import MAX_STEPS
from app.engine.executor import execute_in_session, load_graph
from app.engine.validate import GraphError, validate_graph
from app.models import SavedRecord, User, Workflow, WorkflowExecution, WorkflowNode
from app.redis_client import get_redis
from tests.conftest import auth
from tests.test_workflows import _node


def test_validate_requires_a_webhook():
    with pytest.raises(GraphError, match="Webhook"):
        validate_graph([_node(str(uuid.uuid4()), "response", "Response")], [])


def test_validate_rejects_two_start_nodes():
    webhook = str(uuid.uuid4())
    other = str(uuid.uuid4())
    with pytest.raises(GraphError, match="start"):
        validate_graph(
            [_node(webhook, "webhook", "Webhook"), _node(other, "response", "Loose")],
            [],
        )


def test_validate_rejects_a_cycle():
    webhook = str(uuid.uuid4())
    first = str(uuid.uuid4())
    second = str(uuid.uuid4())
    with pytest.raises(GraphError, match="cycle"):
        validate_graph(
            [
                _node(webhook, "webhook", "Webhook"),
                _node(first, "delay", "First", {"seconds": 0}),
                _node(second, "delay", "Second", {"seconds": 0}),
            ],
            [
                {"source_node_id": webhook, "target_node_id": first, "source_handle": ""},
                {"source_node_id": first, "target_node_id": second, "source_handle": ""},
                {"source_node_id": second, "target_node_id": first, "source_handle": ""},
            ],
        )


def test_validate_rejects_outgoing_response():
    webhook = str(uuid.uuid4())
    response = str(uuid.uuid4())
    with pytest.raises(GraphError, match="Response"):
        validate_graph(
            [_node(webhook, "webhook", "Webhook"), _node(response, "response", "Response")],
            [
                {"source_node_id": response, "target_node_id": webhook, "source_handle": ""},
            ],
        )


def test_validate_requires_condition_handles():
    webhook = str(uuid.uuid4())
    condition = str(uuid.uuid4())
    with pytest.raises(GraphError, match="true or false"):
        validate_graph(
            [
                _node(webhook, "webhook", "Webhook"),
                _node(condition, "condition", "Check", {"field": "status", "operator": "equals", "value": "paid"}),
            ],
            [{"source_node_id": webhook, "target_node_id": condition, "source_handle": ""},
             {"source_node_id": condition, "target_node_id": webhook, "source_handle": ""}],
        )


def test_linear_workflow_returns_transformed_payload(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 42, "email": "ada@example.com"})
    assert execution["status"] == "success"
    assert execution["output_data"] == {"status": "paid", "total": 42, "tier": "priority"}
    names = [row["node_name"] for row in execution["node_executions"]]
    assert names == ["Webhook", "Paid?", "Map fields", "Store", "Accepted"]
    condition = execution["node_executions"][1]
    assert condition["output_data"]["branch"] is True


@pytest.mark.parametrize(
    ("operator", "actual", "expected", "taken"),
    [
        ("equals", "paid", "paid", True),
        ("equals", "pending", "paid", False),
        ("not_equals", "pending", "paid", True),
        ("not_equals", "paid", "paid", False),
        ("contains", "paid-in-full", "paid", True),
        ("contains", "open", "paid", False),
        ("greater_than", 10, 5, True),
        ("greater_than", 3, 5, False),
        ("less_than", 3, 5, True),
        ("less_than", 9, 5, False),
    ],
)
def test_condition_branches(client, user_a, operator, actual, expected, taken):
    field = "amount" if operator in {"greater_than", "less_than"} else "status"
    workflow = _save(client, user_a, _branch_graph(field, operator, expected))
    payload = {"status": actual, "amount": actual}
    execution = _run(client, user_a, workflow["id"], payload)
    assert execution["status"] == "success"
    names = [row["node_name"] for row in execution["node_executions"]]
    assert ("Yes" in names) is taken
    assert ("No" in names) is (not taken)


def test_missing_field_equals_is_false(client, user_a):
    workflow = _save(client, user_a, _branch_graph("status", "equals", "paid"))
    execution = _run(client, user_a, workflow["id"], {"amount": 1})
    assert execution["status"] == "success"
    assert execution["node_executions"][1]["output_data"]["branch"] is False
    assert execution["node_executions"][-1]["node_name"] == "No"


def test_greater_than_missing_field_fails(client, user_a):
    workflow = _save(client, user_a, _branch_graph("amount", "greater_than", 5))
    execution = _run(client, user_a, workflow["id"], {"status": "paid"})
    assert execution["status"] == "failed"
    assert "missing" in execution["error"]
    assert all(row["node_name"] != "Yes" for row in execution["node_executions"])


def test_transform_template_and_remove(client, user_a):
    webhook = str(uuid.uuid4())
    transform = str(uuid.uuid4())
    response = str(uuid.uuid4())
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(
            transform,
            "transform",
            "Map",
            {"mappings": [
                {"op": "set", "field": "label", "value": "Order {{amount}}"},
                {"op": "remove", "field": "secret"},
            ]},
            y=120,
        ),
        _node(response, "response", "Response", y=240),
    ]
    edges = [
        {"source_node_id": webhook, "target_node_id": transform, "source_handle": ""},
        {"source_node_id": transform, "target_node_id": response, "source_handle": ""},
    ]
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"amount": 7, "secret": "hide-me"})
    assert execution["output_data"] == {"amount": 7, "label": "Order 7"}


def _fan_out(*targets):
    webhook = str(uuid.uuid4())
    nodes, edges = [_node(webhook, "webhook", "Webhook")], []
    for name, node_type in targets:
        target = str(uuid.uuid4())
        config = {"mappings": [{"op": "set", "field": "leaf", "value": name}]} if node_type == "transform" else {}
        nodes.append(_node(target, node_type, name, config))
        edges.append({"source_node_id": webhook, "target_node_id": target, "source_handle": ""})
    return nodes, edges


def test_output_without_a_response_is_the_last_leaf(client, user_a):
    workflow = _save(client, user_a, _fan_out(("first", "transform"), ("last", "transform")))
    assert _run(client, user_a, workflow["id"], {})["output_data"] == {"leaf": "last"}


def test_response_output_wins_over_a_later_leaf(client, user_a):
    workflow = _save(client, user_a, _fan_out(("answer", "response"), ("last", "transform")))
    assert _run(client, user_a, workflow["id"], {"n": 1})["output_data"] == {"n": 1}


def test_delay_zero_passes_data_through(client, user_a):
    webhook = str(uuid.uuid4())
    delay = str(uuid.uuid4())
    response = str(uuid.uuid4())
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(delay, "delay", "Wait", {"seconds": 0}, y=100),
        _node(response, "response", "Response", y=200),
    ]
    edges = [
        {"source_node_id": webhook, "target_node_id": delay, "source_handle": ""},
        {"source_node_id": delay, "target_node_id": response, "source_handle": ""},
    ]
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    assert execution["status"] == "success"
    assert execution["output_data"] == {"ok": True}


def test_delay_rejects_long_waits(client, user_a):
    webhook = str(uuid.uuid4())
    delay = str(uuid.uuid4())
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(delay, "delay", "Wait", {"seconds": 30}, y=100),
    ]
    edges = [{"source_node_id": webhook, "target_node_id": delay, "source_handle": ""}]
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    assert execution["status"] == "failed"
    assert "Delay" in execution["error"]


def test_save_data_persists_a_row(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    execution = _run(client, user_a, workflow["id"], {"status": "paid", "amount": 42, "email": "ada@example.com"})
    db = SessionLocal()
    try:
        rows = db.scalars(select(SavedRecord).where(SavedRecord.workflow_id == workflow["id"])).all()
        assert len(rows) == 1
        assert rows[0].execution_id == execution["id"]
        assert rows[0].data["tier"] == "priority"
        assert rows[0].user_id == user_a["user"]["id"]
    finally:
        db.close()


def test_empty_workflow_execution_is_recorded_as_failed(client, user_a):
    workflow = _save_empty(client, user_a)
    execution = _run(client, user_a, workflow["id"], {"status": "paid"})
    assert execution["status"] == "failed"
    assert "no nodes" in execution["error"]


def test_cycle_is_rejected_at_execution(client, user_a):
    webhook = str(uuid.uuid4())
    delay = str(uuid.uuid4())
    nodes = [_node(webhook, "webhook", "Webhook"), _node(delay, "delay", "Wait", {"seconds": 0}, y=80)]
    # A cycle through the webhook is rejected on save because the webhook cannot have an incoming edge.
    # This cycle stays legal to save: delay points nowhere illegal, but we connect two delays in a loop
    # only after a webhook feeds the first one. Validation still catches the loop.
    second = str(uuid.uuid4())
    nodes.append(_node(second, "delay", "Again", {"seconds": 0}, y=160))
    edges = [
        {"source_node_id": webhook, "target_node_id": delay, "source_handle": ""},
        {"source_node_id": delay, "target_node_id": second, "source_handle": ""},
        {"source_node_id": second, "target_node_id": delay, "source_handle": ""},
    ]
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    assert execution["status"] == "failed"
    assert "cycle" in execution["error"]


def test_step_limit_stops_a_long_walk(client, user_a, monkeypatch):
    monkeypatch.setattr("app.engine.executor.MAX_STEPS", 2)
    webhook = str(uuid.uuid4())
    first = str(uuid.uuid4())
    second = str(uuid.uuid4())
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(first, "delay", "One", {"seconds": 0}, y=80),
        _node(second, "response", "Two", y=160),
    ]
    edges = [
        {"source_node_id": webhook, "target_node_id": first, "source_handle": ""},
        {"source_node_id": first, "target_node_id": second, "source_handle": ""},
    ]
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    assert execution["status"] == "failed"
    assert "maximum" in execution["error"]
    assert len(execution["node_executions"]) == 2
    assert MAX_STEPS == 100


def test_execution_uses_redis_cache_until_update(client, user_a):
    workflow = _save(client, user_a, _paid_graph())
    db = SessionLocal()
    try:
        first = load_graph(db, workflow["id"])
        cached_name = get_redis().get(f"workflow:{workflow['id']}")
        assert cached_name
        assert first["nodes"][0]["name"] == "Webhook"
        node = db.scalar(select(WorkflowNode).where(WorkflowNode.workflow_id == workflow["id"], WorkflowNode.type == "webhook"))
        node.name = "Changed in database"
        db.commit()
        cached = load_graph(db, workflow["id"])
        assert any(item["name"] == "Webhook" for item in cached["nodes"])
    finally:
        db.close()

    renamed = client.get(f"/workflows/{workflow['id']}", headers=auth(user_a)).json()
    webhook = next(node for node in renamed["nodes"] if node["type"] == "webhook")
    webhook["name"] = "Renamed"
    response = client.put(
        f"/workflows/{workflow['id']}",
        headers=auth(user_a),
        json={"nodes": renamed["nodes"], "edges": renamed["edges"]},
    )
    assert response.status_code == 200
    db = SessionLocal()
    try:
        refreshed = load_graph(db, workflow["id"])
        assert any(item["name"] == "Renamed" for item in refreshed["nodes"])
    finally:
        db.close()


@pytest.mark.parametrize("lost", ["save during load", "failed delete"])
def test_stale_cache_is_not_used_after_a_save(client, user_a, monkeypatch, lost):
    workflow = _save(client, user_a, _paid_graph())
    for node in workflow["nodes"]:
        node["name"] = "New"

    def save():
        body = {"nodes": workflow["nodes"], "edges": workflow["edges"]}
        assert client.put(f"/workflows/{workflow['id']}", headers=auth(user_a), json=body).status_code == 200

    def load():
        with SessionLocal() as db:
            return {node["name"] for node in load_graph(db, workflow["id"])["nodes"]}

    if lost == "save during load":
        # The save commits and clears the key after the engine read the old rows, but before it caches them.
        real = executor.cache_workflow

        def save_then_cache(*args):
            save()
            real(*args)

        with monkeypatch.context() as patch:
            patch.setattr(executor, "cache_workflow", save_then_cache)
            load()
    else:
        load()
        with monkeypatch.context() as patch:
            patch.setattr("app.services.workflows.invalidate_workflow", lambda _id: None)
            save()
    assert load() == {"New"}


def test_worker_entrypoint_runs_outside_the_request_session(user_a):
    db = SessionLocal()
    try:
        owner = db.get(User, user_a["user"]["id"])
        workflow = Workflow(user_id=owner.id, name="Direct", description="", webhook_secret="secret")
        db.add(workflow)
        db.flush()
        webhook = str(uuid.uuid4())
        response = str(uuid.uuid4())
        db.add(WorkflowNode(id=webhook, workflow_id=workflow.id, type="webhook", name="Webhook", config={}, position_x=0, position_y=0))
        db.add(WorkflowNode(id=response, workflow_id=workflow.id, type="response", name="Response", config={}, position_x=0, position_y=80))
        db.flush()
        from app.models import WorkflowEdge

        db.add(WorkflowEdge(workflow_id=workflow.id, source_node_id=webhook, target_node_id=response, source_handle=""))
        execution = WorkflowExecution(workflow_id=workflow.id, user_id=owner.id, status="pending", trigger="manual", input_data={"n": 1})
        db.add(execution)
        db.commit()
        execute_in_session(db, execution.id)
        db.refresh(execution)
        assert execution.status == "success"
        assert execution.output_data == {"n": 1}
    finally:
        db.close()


def _save(client, user, graph):
    nodes, edges = graph
    created = client.post("/workflows", headers=auth(user), json={"name": "Flow"}).json()
    response = client.put(
        f"/workflows/{created['id']}",
        headers=auth(user),
        json={"nodes": nodes, "edges": edges},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _save_empty(client, user):
    response = client.post("/workflows", headers=auth(user), json={"name": "Empty"})
    assert response.status_code == 201
    return response.json()


def _run(client, user, workflow_id, payload):
    created = client.post(f"/workflows/{workflow_id}/execute", headers=auth(user), json={"input": payload})
    assert created.status_code == 202, created.text
    detail = client.get(f"/executions/{created.json()['id']}", headers=auth(user))
    assert detail.status_code == 200
    return detail.json()


def _paid_graph():
    webhook = str(uuid.uuid4())
    condition = str(uuid.uuid4())
    transform = str(uuid.uuid4())
    save = str(uuid.uuid4())
    response = str(uuid.uuid4())
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(condition, "condition", "Paid?", {"field": "status", "operator": "equals", "value": "paid"}, y=100),
        _node(
            transform,
            "transform",
            "Map fields",
            {"mappings": [
                {"op": "rename", "from": "amount", "to": "total"},
                {"op": "set", "field": "tier", "value": "priority"},
                {"op": "remove", "field": "email"},
            ]},
            y=200,
        ),
        _node(save, "save_data", "Store", y=300),
        _node(response, "response", "Accepted", y=400),
    ]
    edges = [
        {"source_node_id": webhook, "target_node_id": condition, "source_handle": ""},
        {"source_node_id": condition, "target_node_id": transform, "source_handle": "true"},
        {"source_node_id": transform, "target_node_id": save, "source_handle": ""},
        {"source_node_id": save, "target_node_id": response, "source_handle": ""},
    ]
    return nodes, edges


def _branch_graph(field, operator, value):
    webhook = str(uuid.uuid4())
    condition = str(uuid.uuid4())
    yes = str(uuid.uuid4())
    no = str(uuid.uuid4())
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(condition, "condition", "Check", {"field": field, "operator": operator, "value": value}, y=100),
        _node(yes, "response", "Yes", y=220),
        _node(no, "response", "No", x=220, y=220),
    ]
    edges = [
        {"source_node_id": webhook, "target_node_id": condition, "source_handle": ""},
        {"source_node_id": condition, "target_node_id": yes, "source_handle": "true"},
        {"source_node_id": condition, "target_node_id": no, "source_handle": "false"},
    ]
    return nodes, edges
