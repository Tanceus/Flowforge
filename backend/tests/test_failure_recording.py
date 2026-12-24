"""Every run and every node row must reach a final status, whatever goes wrong."""

import uuid

import pytest

from app.engine.nodes import NodeError
from tests.test_engine import _run, _save
from tests.test_workflows import _node


def _two_nodes(node_type, config=None):
    webhook, target = str(uuid.uuid4()), str(uuid.uuid4())
    nodes = [_node(webhook, "webhook", "Webhook"), _node(target, node_type, "Target", config or {})]
    return nodes, [{"source_node_id": webhook, "target_node_id": target, "source_handle": ""}]


def _assert_failed_and_closed(execution):
    assert execution["status"] == "failed"
    assert execution["finished_at"]
    assert execution["error"]
    row = execution["node_executions"][-1]
    assert row["status"] == "failed"
    assert row["error"] == execution["error"]
    assert row["finished_at"]


@pytest.mark.parametrize(
    ("node_type", "config"),
    [
        ("http_request", {"method": "GET", "url": "http://example.com:99999/"}),
        ("http_request", {"method": "GET", "url": "http://["}),
        ("delay", {"seconds": "nan"}),
    ],
)
def test_unexpected_error_closes_the_node_row(client, user_a, node_type, config):
    workflow = _save(client, user_a, _two_nodes(node_type, config))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    _assert_failed_and_closed(execution)
    assert [row["status"] for row in execution["node_executions"]] == ["success", "failed"]


def test_error_text_the_database_rejects_does_not_leave_the_run_running(client, user_a, monkeypatch):
    # PostgreSQL rejects NUL in text. SQLite accepts NUL but rejects a lone surrogate.
    def fail(*_args):
        raise NodeError("upstream sent \x00 and \ud800")

    monkeypatch.setattr("app.engine.executor.execute_node", fail)
    workflow = _save(client, user_a, _two_nodes("response"))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    _assert_failed_and_closed(execution)
    assert execution["error"].startswith("upstream sent ")
    assert "\x00" not in execution["error"]


def test_output_the_database_rejects_fails_the_node_without_leaking_sql(client, user_a, monkeypatch):
    monkeypatch.setattr("app.engine.executor.execute_node", lambda *_args: {"output": {"bad": object()}})
    workflow = _save(client, user_a, _two_nodes("response"))
    execution = _run(client, user_a, workflow["id"], {"ok": True})
    _assert_failed_and_closed(execution)
    assert "INSERT" not in execution["error"] and "UPDATE" not in execution["error"]
