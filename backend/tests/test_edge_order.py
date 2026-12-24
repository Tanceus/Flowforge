"""Outgoing edges run in the order they were saved, not in the order the database returns them."""

from sqlalchemy import create_engine, inspect, text

from app import database
from app.database import engine
from app.redis_client import invalidate_workflow
from tests.conftest import auth
from tests.test_engine import _fan_out, _run, _save


def _reverse_stored_rows(workflow_id):
    """Rewrite the same rows in reverse, as a database may do when it reuses space."""
    with engine.begin() as connection:
        query = text("SELECT * FROM workflow_edges WHERE workflow_id = :id")
        rows = [dict(row) for row in connection.execute(query, {"id": workflow_id}).mappings()]
        connection.execute(text("DELETE FROM workflow_edges WHERE workflow_id = :id"), {"id": workflow_id})
        columns = ", ".join(rows[0])
        values = ", ".join(f":{name}" for name in rows[0])
        for row in reversed(rows):
            connection.execute(text(f"INSERT INTO workflow_edges ({columns}) VALUES ({values})"), row)


def test_saved_order_survives_a_different_row_order(client, user_a):
    names = ["one", "two", "three"]
    workflow = _save(client, user_a, _fan_out(*[(name, "transform") for name in names]))
    saved = [edge["id"] for edge in workflow["edges"]]
    _reverse_stored_rows(workflow["id"])
    invalidate_workflow(workflow["id"])

    # The editor saves back what it loads, so the API must keep the order too.
    loaded = client.get(f"/workflows/{workflow['id']}", headers=auth(user_a)).json()
    assert [edge["id"] for edge in loaded["edges"]] == saved
    execution = _run(client, user_a, workflow["id"], {})
    assert [row["node_name"] for row in execution["node_executions"]] == ["Webhook", *names]


def test_startup_adds_the_column_to_an_existing_database(tmp_path, monkeypatch):
    old = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with old.begin() as connection:
        connection.execute(text("CREATE TABLE workflow_edges (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("INSERT INTO workflow_edges (id) VALUES ('kept')"))
    monkeypatch.setattr(database, "engine", old)
    database.init_db()
    database.init_db()
    assert "sort_order" in {column["name"] for column in inspect(old).get_columns("workflow_edges")}
    with old.connect() as connection:
        assert connection.execute(text("SELECT id, sort_order FROM workflow_edges")).all() == [("kept", 0)]
    old.dispose()
