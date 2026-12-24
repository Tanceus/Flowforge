"""Values PostgreSQL or a JSON response cannot hold are refused at the edge."""

import uuid

import pytest

from tests.conftest import auth


@pytest.fixture
def workflow(client, user_a):
    return client.post("/workflows", headers=auth(user_a), json={"name": "Flow"}).json()


def _send(client, user, method, path, raw):
    return client.request(method, path, headers={**auth(user), "Content-Type": "application/json"}, content=raw)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1e999", '"\\ud800"', '{"deep": [NaN]}'])
def test_execution_input(client, user_a, workflow, value):
    response = _send(client, user_a, "POST", f"/workflows/{workflow['id']}/execute", '{"input": {"x": %s}}' % value)
    assert response.status_code == 422
    assert client.get(f"/workflows/{workflow['id']}/executions", headers=auth(user_a)).json() == []


@pytest.mark.parametrize("field", ['"config": {"x": NaN}', '"position_x": NaN', '"name": "a\\u0000b"'])
def test_node_fields(client, user_a, workflow, field):
    parts = {"name": '"name": "N"', "config": '"config": {}'}
    parts[field.split('"')[1]] = field
    node = '{"id": "%s", "type": "webhook", %s}' % (uuid.uuid4(), ", ".join(parts.values()))
    response = _send(client, user_a, "PUT", f"/workflows/{workflow['id']}", '{"nodes": [%s], "edges": []}' % node)
    assert response.status_code == 422


@pytest.mark.parametrize("field", ["name", "description"])
def test_workflow_text(client, user_a, workflow, field):
    body = {"name": "Flow", field: "a\x00b"}
    assert client.post("/workflows", headers=auth(user_a), json=body).status_code == 422
    assert client.put(f"/workflows/{workflow['id']}", headers=auth(user_a), json=body).status_code == 422


def test_validation_errors_do_not_echo_the_input(client):
    response = client.post("/auth/register", json={"email": "a@example.com", "password": "hunter2"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"]
    assert "hunter2" not in response.text
