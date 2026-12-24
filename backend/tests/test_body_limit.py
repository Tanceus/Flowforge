"""Every request body is capped, not only execution input."""

import json

from app.body_limit import MAX_BODY_BYTES
from tests.conftest import auth


def _big_graph():
    return json.dumps({"name": "x", "padding": "a" * MAX_BODY_BYTES}).encode()


def test_oversized_workflow_save_is_rejected(client, user_a):
    workflow = client.post("/workflows", headers=auth(user_a), json={"name": "Flow"}).json()
    response = client.put(f"/workflows/{workflow['id']}", headers=auth(user_a), content=_big_graph())
    assert response.status_code == 413
    assert response.json()["detail"] == "Request body is too large"


def test_oversized_body_without_content_length_is_rejected(client):
    body = _big_graph()
    chunks = (body[start : start + 50_000] for start in range(0, len(body), 50_000))
    response = client.post("/auth/login", headers={"Content-Type": "application/json"}, content=chunks)
    assert response.status_code == 413


def test_body_at_the_limit_reaches_the_route(client, user_a):
    body = b'{"name": "Flow"}'
    body += b" " * (MAX_BODY_BYTES - len(body))
    headers = {**auth(user_a), "Content-Type": "application/json"}
    assert client.post("/workflows", headers=headers, content=body).status_code == 201


def test_rejection_keeps_cors_headers(client):
    headers = {"Origin": "http://localhost:5173", "Content-Type": "application/json"}
    response = client.post("/auth/login", headers=headers, content=_big_graph())
    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
