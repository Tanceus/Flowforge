"""Workflow CRUD and ownership."""

import uuid

from tests.conftest import auth


def test_create_workflow(client, user_a):
    response = client.post("/workflows", headers=auth(user_a), json={"name": "Orders", "description": "Paid orders"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Orders"
    assert body["webhook_secret"]
    assert body["nodes"] == []
    assert body["edges"] == []


def test_create_requires_auth(client):
    response = client.post("/workflows", json={"name": "Orders"})
    assert response.status_code == 401


def test_create_rejects_blank_name(client, user_a):
    response = client.post("/workflows", headers=auth(user_a), json={"name": "  "})
    assert response.status_code == 422


def test_list_workflows_is_isolated_per_user(client, user_a, user_b):
    client.post("/workflows", headers=auth(user_a), json={"name": "Ada flow"})
    client.post("/workflows", headers=auth(user_b), json={"name": "Grace flow"})
    ada = client.get("/workflows", headers=auth(user_a))
    grace = client.get("/workflows", headers=auth(user_b))
    assert [item["name"] for item in ada.json()] == ["Ada flow"]
    assert [item["name"] for item in grace.json()] == ["Grace flow"]
    assert "webhook_secret" not in ada.text


def test_get_workflow(client, user_a):
    created = client.post("/workflows", headers=auth(user_a), json={"name": "Orders"}).json()
    response = client.get(f"/workflows/{created['id']}", headers=auth(user_a))
    assert response.status_code == 200
    assert response.json()["webhook_secret"] == created["webhook_secret"]


def test_get_missing_workflow(client, user_a):
    response = client.get(f"/workflows/{uuid.uuid4()}", headers=auth(user_a))
    assert response.status_code == 404


def test_update_workflow_graph(client, user_a):
    created = client.post("/workflows", headers=auth(user_a), json={"name": "Draft"}).json()
    webhook, response_node, nodes, edges = linear_pair()
    response = client.put(
        f"/workflows/{created['id']}",
        headers=auth(user_a),
        json={"name": "Orders", "description": "Ready", "nodes": nodes, "edges": edges},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Orders"
    assert body["node_count"] == 2
    assert {node["id"] for node in body["nodes"]} == {webhook, response_node}
    assert body["edges"][0]["source_node_id"] == webhook


def test_update_rejects_self_loop(client, user_a):
    created = _create(client, user_a)
    node_id = str(uuid.uuid4())
    response = client.put(
        f"/workflows/{created['id']}",
        headers=auth(user_a),
        json={
            "nodes": [_node(node_id, "webhook", "Webhook")],
            "edges": [{"source_node_id": node_id, "target_node_id": node_id, "source_handle": ""}],
        },
    )
    assert response.status_code == 400
    assert "itself" in response.json()["detail"]


def test_update_rejects_edge_to_unknown_node(client, user_a):
    created = _create(client, user_a)
    response = client.put(
        f"/workflows/{created['id']}",
        headers=auth(user_a),
        json={
            "nodes": [_node(str(uuid.uuid4()), "webhook", "Webhook")],
            "edges": [{"source_node_id": str(uuid.uuid4()), "target_node_id": str(uuid.uuid4())}],
        },
    )
    assert response.status_code == 400


def test_update_requires_nodes_and_edges_together(client, user_a):
    created = _create(client, user_a)
    response = client.put(
        f"/workflows/{created['id']}",
        headers=auth(user_a),
        json={"nodes": [_node(str(uuid.uuid4()), "webhook", "Webhook")]},
    )
    assert response.status_code == 400


def test_update_rejects_unknown_node_type(client, user_a):
    created = _create(client, user_a)
    node = _node(str(uuid.uuid4()), "webhook", "Webhook")
    node["type"] = "python"
    response = client.put(
        f"/workflows/{created['id']}",
        headers=auth(user_a),
        json={"nodes": [node], "edges": []},
    )
    assert response.status_code == 422


def test_delete_workflow(client, user_a):
    created = _create(client, user_a)
    response = client.delete(f"/workflows/{created['id']}", headers=auth(user_a))
    assert response.status_code == 204
    assert client.get(f"/workflows/{created['id']}", headers=auth(user_a)).status_code == 404


def test_cannot_get_other_users_workflow(client, user_a, user_b):
    created = _create(client, user_a)
    response = client.get(f"/workflows/{created['id']}", headers=auth(user_b))
    assert response.status_code == 404


def test_cannot_update_other_users_workflow(client, user_a, user_b):
    created = _create(client, user_a)
    response = client.put(f"/workflows/{created['id']}", headers=auth(user_b), json={"name": "Stolen"})
    assert response.status_code == 404
    assert client.get(f"/workflows/{created['id']}", headers=auth(user_a)).json()["name"] == "Orders"


def test_cannot_delete_other_users_workflow(client, user_a, user_b):
    created = _create(client, user_a)
    response = client.delete(f"/workflows/{created['id']}", headers=auth(user_b))
    assert response.status_code == 404
    assert client.get(f"/workflows/{created['id']}", headers=auth(user_a)).status_code == 200


def _create(client, user):
    response = client.post("/workflows", headers=auth(user), json={"name": "Orders", "description": "Demo"})
    assert response.status_code == 201
    return response.json()


def _node(node_id, node_type, name, config=None, x=0, y=0):
    return {
        "id": node_id,
        "type": node_type,
        "name": name,
        "config": config or {},
        "position_x": x,
        "position_y": y,
    }


def linear_pair():
    webhook = str(uuid.uuid4())
    response_node = str(uuid.uuid4())
    nodes = [_node(webhook, "webhook", "Webhook"), _node(response_node, "response", "Response", y=200)]
    edges = [{"source_node_id": webhook, "target_node_id": response_node, "source_handle": ""}]
    return webhook, response_node, nodes, edges


def _webhook_to_response():
    webhook, response = str(uuid.uuid4()), str(uuid.uuid4())
    nodes = [_node(webhook, "webhook", "Webhook"), _node(response, "response", "Response")]
    return nodes, [{"source_node_id": webhook, "target_node_id": response, "source_handle": ""}]


def test_update_rejects_a_duplicate_connection(client, user_a):
    workflow = client.post("/workflows", headers=auth(user_a), json={"name": "Flow"}).json()
    nodes, edges = _webhook_to_response()
    response = client.put(f"/workflows/{workflow['id']}", headers=auth(user_a), json={"nodes": nodes, "edges": edges * 2})
    assert response.status_code == 400
    assert response.json()["detail"] == "Duplicate connection"


def test_update_rejects_node_ids_from_another_workflow(client, user_a, user_b):
    nodes, edges = _webhook_to_response()
    first = client.post("/workflows", headers=auth(user_a), json={"name": "First"}).json()
    second = client.post("/workflows", headers=auth(user_b), json={"name": "Second"}).json()
    graph = {"nodes": nodes, "edges": edges}
    assert client.put(f"/workflows/{first['id']}", headers=auth(user_a), json=graph).status_code == 200
    response = client.put(f"/workflows/{second['id']}", headers=auth(user_b), json={"name": "Changed", **graph})
    assert response.status_code == 409
    # The failed save changed neither workflow.
    unchanged = client.get(f"/workflows/{second['id']}", headers=auth(user_b)).json()
    assert (unchanged["name"], unchanged["nodes"]) == ("Second", [])
    assert len(client.get(f"/workflows/{first['id']}", headers=auth(user_a)).json()["nodes"]) == 2
