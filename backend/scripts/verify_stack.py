import json
import time
import uuid
import urllib.error
import urllib.request

BASE = "http://localhost:8001"


def call(method, path, body=None, token=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    if headers:
        for key, value in headers.items():
            request.add_header(key, value)
    try:
        with urllib.request.urlopen(request) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def wait(execution_id, token):
    for _ in range(30):
        status, detail = call("GET", f"/executions/{execution_id}", token=token)
        if isinstance(detail, dict) and detail.get("status") in {"success", "failed"}:
            return status, detail
        time.sleep(0.3)
    return status, detail


status, auth = call("POST", "/auth/register", {"email": "demo@flowforge.dev", "password": "password123"})
print("register", status)
if status == 409:
    status, auth = call("POST", "/auth/login", {"email": "demo@flowforge.dev", "password": "password123"})
    print("login", status)
token = auth["access_token"]

status, workflow = call("POST", "/workflows", {"name": "Paid orders", "description": "Example workflow"}, token)
print("create", status)
ids = {key: str(uuid.uuid4()) for key in ["w", "c", "t", "s", "a", "r"]}
nodes = [
    {"id": ids["w"], "type": "webhook", "name": "Webhook", "config": {}, "position_x": 80, "position_y": 20},
    {"id": ids["c"], "type": "condition", "name": "Paid?", "config": {"field": "status", "operator": "equals", "value": "paid"}, "position_x": 80, "position_y": 160},
    {"id": ids["t"], "type": "transform", "name": "Map fields", "config": {"mappings": [{"op": "rename", "from": "amount", "to": "total"}, {"op": "set", "field": "tier", "value": "priority"}, {"op": "remove", "field": "email"}]}, "position_x": 80, "position_y": 320},
    {"id": ids["s"], "type": "save_data", "name": "Store", "config": {}, "position_x": 80, "position_y": 480},
    {"id": ids["a"], "type": "response", "name": "Accepted", "config": {}, "position_x": 80, "position_y": 640},
    {"id": ids["r"], "type": "response", "name": "Rejected", "config": {}, "position_x": 360, "position_y": 320},
]
edges = [
    {"source_node_id": ids["w"], "target_node_id": ids["c"], "source_handle": ""},
    {"source_node_id": ids["c"], "target_node_id": ids["t"], "source_handle": "true"},
    {"source_node_id": ids["t"], "target_node_id": ids["s"], "source_handle": ""},
    {"source_node_id": ids["s"], "target_node_id": ids["a"], "source_handle": ""},
    {"source_node_id": ids["c"], "target_node_id": ids["r"], "source_handle": "false"},
]
status, saved = call("PUT", f"/workflows/{workflow['id']}", {"nodes": nodes, "edges": edges}, token)
print("save", status, saved.get("node_count") if isinstance(saved, dict) else saved)

status, execution = call(
    "POST",
    f"/workflows/{workflow['id']}/execute",
    {"input": {"status": "paid", "amount": 42, "email": "ada@example.com"}},
    token,
)
print("execute", status, execution.get("status") if isinstance(execution, dict) else execution)
status, detail = wait(execution["id"], token)
print("detail", detail["status"], detail.get("output_data"), detail.get("error"))
print("steps", [node["node_name"] for node in detail["node_executions"]])

status, history = call("GET", f"/workflows/{workflow['id']}/executions", token=token)
print("history", status, len(history), history[0]["status"])

status, bad = call("POST", "/workflows", {"name": "Blocked HTTP", "description": "Failure demo"}, token)
http_id, hook_id = str(uuid.uuid4()), str(uuid.uuid4())
call(
    "PUT",
    f"/workflows/{bad['id']}",
    {
        "nodes": [
            {"id": hook_id, "type": "webhook", "name": "Webhook", "config": {}, "position_x": 0, "position_y": 0},
            {"id": http_id, "type": "http_request", "name": "Call local", "config": {"method": "GET", "url": "http://127.0.0.1/secret", "headers": [], "timeout_seconds": 5}, "position_x": 0, "position_y": 120},
        ],
        "edges": [{"source_node_id": hook_id, "target_node_id": http_id, "source_handle": ""}],
    },
    token,
)
status, failed = call("POST", f"/workflows/{bad['id']}/execute", {"input": {"ok": True}}, token)
status, failed_detail = wait(failed["id"], token)
print("failure", failed_detail["status"], failed_detail.get("error"))

front = urllib.request.urlopen("http://localhost:18080/api/health")
print("frontend proxy", front.status, front.read().decode())
print("frontend html", urllib.request.urlopen("http://localhost:18080/").status)
