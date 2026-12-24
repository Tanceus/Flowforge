"""Small Redis helper.

Postgres is the source of truth. Redis holds two ephemeral things:
- a short-lived cache of a workflow graph used by the engine
- the current step of an in-flight execution
"""

import json
import logging

import redis

from app.config import settings

logger = logging.getLogger(__name__)

_client: redis.Redis | None = None

WORKFLOW_TTL_SECONDS = 60
EXECUTION_TTL_SECONDS = 60 * 60


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    return _client


def set_redis(client: redis.Redis | None) -> None:
    global _client
    _client = client


def _quietly(action):
    try:
        return action()
    except redis.RedisError:
        logger.warning("Redis is unavailable; continuing with Postgres only")
        return None


def cache_workflow(workflow_id: str, version: str, graph: dict) -> None:
    payload = json.dumps({"version": version, "graph": graph})

    def write():
        get_redis().setex(f"workflow:{workflow_id}", WORKFLOW_TTL_SECONDS, payload)

    _quietly(write)


def get_cached_workflow(workflow_id: str, version: str) -> dict | None:
    """Return the cached graph only if it was read at this version of the workflow."""

    def read():
        raw = get_redis().get(f"workflow:{workflow_id}")
        entry = json.loads(raw) if raw else {}
        return entry.get("graph") if entry.get("version") == version else None

    return _quietly(read)


def invalidate_workflow(workflow_id: str) -> None:
    def delete():
        get_redis().delete(f"workflow:{workflow_id}")

    _quietly(delete)


def set_execution_state(execution_id: str, state: dict) -> None:
    payload = json.dumps(state)

    def write():
        get_redis().setex(f"execution:{execution_id}", EXECUTION_TTL_SECONDS, payload)

    _quietly(write)


def get_execution_state(execution_id: str) -> dict | None:
    def read():
        raw = get_redis().get(f"execution:{execution_id}")
        return json.loads(raw) if raw else None

    return _quietly(read)
