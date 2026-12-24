"""Node executors.

Each function receives the upstream JSON object and returns the object that
should be passed downstream. Nothing here evaluates user-supplied code.
"""

import asyncio
import ipaddress
import json
import re
import socket
import time
from copy import deepcopy
from typing import Any
from urllib.parse import urlparse

import httpx

from app.engine.constants import (
    HTTP_METHODS,
    MAX_DELAY_SECONDS,
    MAX_HTTP_HEADERS,
    MAX_HTTP_RESPONSE_BYTES,
    MAX_HTTP_TIMEOUT_SECONDS,
    OPERATORS,
)

TEMPLATE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")
BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata.google"}


class NodeError(Exception):
    pass


def execute_node(node_type: str, config: dict, data: dict, context: dict) -> dict:
    if not isinstance(data, dict):
        raise NodeError("Node input must be a JSON object")
    config = config or {}
    if node_type == "webhook":
        return {"output": data}
    if node_type == "delay":
        return {"output": _delay(config, data)}
    if node_type == "condition":
        return _condition(config, data)
    if node_type == "transform":
        return {"output": _transform(config, data)}
    if node_type == "http_request":
        return {"output": _http_request(config, data)}
    if node_type == "save_data":
        return {"output": _save_data(config, data, context)}
    if node_type == "response":
        return {"output": data}
    raise NodeError(f"Unknown node type: {node_type}")


def _delay(config: dict, data: dict) -> dict:
    seconds = config.get("seconds", 0)
    try:
        seconds = float(seconds)
    except (TypeError, ValueError) as exc:
        raise NodeError("Delay seconds must be a number") from exc
    if seconds < 0 or seconds > MAX_DELAY_SECONDS:
        raise NodeError(f"Delay must be between 0 and {MAX_DELAY_SECONDS} seconds")
    if seconds:
        time.sleep(seconds)
    return data


def _condition(config: dict, data: dict) -> dict:
    field = str(config.get("field") or "").strip()
    operator = config.get("operator")
    expected = config.get("value")
    if not field:
        raise NodeError("Condition field is required")
    if operator not in OPERATORS:
        raise NodeError("Condition operator is not supported")
    actual, found = _dig(data, field)
    if operator in {"greater_than", "less_than"} and not found:
        raise NodeError(f"Field '{field}' is missing and cannot be compared numerically")
    branch = _compare(actual if found else None, operator, expected)
    return {"output": data, "branch": branch}


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "equals":
        return _equal(actual, expected)
    if operator == "not_equals":
        return not _equal(actual, expected)
    if operator == "contains":
        return _contains(actual, expected)
    try:
        left = float(actual)
        right = float(expected)
    except (TypeError, ValueError) as exc:
        raise NodeError(f"Cannot compare non-numeric values with {operator}") from exc
    if operator == "greater_than":
        return left > right
    return left < right


def _equal(actual: Any, expected: Any) -> bool:
    if actual is None:
        return expected is None
    if isinstance(actual, bool) or isinstance(expected, bool):
        return str(actual).lower() == str(expected).lower()
    if isinstance(actual, (int, float)) and not isinstance(actual, bool):
        try:
            return float(actual) == float(expected)
        except (TypeError, ValueError):
            return False
    return str(actual) == str(expected)


def _contains(actual: Any, expected: Any) -> bool:
    if actual is None:
        return False
    if isinstance(actual, list):
        return expected in actual or str(expected) in [str(item) for item in actual]
    if isinstance(actual, dict):
        return str(expected) in actual
    return str(expected) in str(actual)


def _transform(config: dict, data: dict) -> dict:
    result = deepcopy(data)
    mappings = config.get("mappings") or []
    if not isinstance(mappings, list):
        raise NodeError("Transform mappings must be a list")
    for mapping in mappings:
        if not isinstance(mapping, dict):
            raise NodeError("Each transform mapping must be an object")
        op = mapping.get("op")
        if op == "rename":
            source = mapping.get("from")
            target = mapping.get("to")
            if not source or not target:
                raise NodeError("Rename requires from and to")
            if source in result:
                result[str(target)] = result.pop(source)
        elif op == "set":
            field = mapping.get("field")
            if not field:
                raise NodeError("Set requires a field name")
            result[str(field)] = _render_value(mapping.get("value"), result)
        elif op == "remove":
            field = mapping.get("field")
            if not field:
                raise NodeError("Remove requires a field name")
            result.pop(field, None)
        else:
            raise NodeError(f"Unknown transform operation: {op}")
    return result


def _render_value(value: Any, data: dict) -> Any:
    if isinstance(value, str):
        return _render_string(value, data)
    if isinstance(value, list):
        return [_render_value(item, data) for item in value]
    if isinstance(value, dict):
        return {key: _render_value(item, data) for key, item in value.items()}
    return value


def _render_string(value: str, data: dict) -> str:
    def replace(match: re.Match) -> str:
        found, ok = _dig(data, match.group(1))
        if not ok or found is None:
            return ""
        if isinstance(found, (dict, list)):
            return json.dumps(found)
        return str(found)

    return TEMPLATE.sub(replace, value)


def _http_request(config: dict, data: dict) -> dict:
    method = str(config.get("method") or "GET").upper()
    if method not in HTTP_METHODS:
        raise NodeError(f"HTTP method must be one of: {', '.join(HTTP_METHODS)}")
    raw_url = _render_string(str(config.get("url") or ""), data).strip()
    if not raw_url:
        raise NodeError("HTTP URL is required")
    if len(raw_url) > 2000:
        raise NodeError("HTTP URL is too long")
    assert_safe_url(raw_url)

    timeout = config.get("timeout_seconds", 5)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError) as exc:
        raise NodeError("HTTP timeout must be a number") from exc
    if timeout <= 0 or timeout > MAX_HTTP_TIMEOUT_SECONDS:
        raise NodeError(f"HTTP timeout must be between 0 and {MAX_HTTP_TIMEOUT_SECONDS} seconds")

    headers = _headers(config.get("headers"), data)
    body = _render_value(config.get("body"), data) if method != "GET" else None
    if body is not None and len(json.dumps(body)) > 100_000:
        raise NodeError("HTTP body is too large")

    try:
        status_code, content_type, raw = asyncio.run(_fetch(method, raw_url, headers, body, timeout))
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise NodeError("HTTP request timed out") from exc
    except httpx.HTTPError as exc:
        raise NodeError(f"HTTP request failed: {exc.__class__.__name__}") from exc

    parsed = _parse_body(raw, content_type)
    if status_code < 200 or status_code >= 300:
        snippet = parsed if isinstance(parsed, str) else json.dumps(parsed)[:300]
        raise NodeError(f"HTTP request returned {status_code}: {snippet}")
    return {"status_code": status_code, "body": parsed}


async def _fetch(method: str, url: str, headers: dict, body: Any, timeout: float) -> tuple[int, str, bytes]:
    """httpx timeouts apply to each read, so a slow server can reset them. asyncio.timeout caps the total."""
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        async with asyncio.timeout(timeout):
            async with client.stream(method, url, headers=headers, json=body) as response:
                chunks = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_HTTP_RESPONSE_BYTES:
                        raise NodeError("HTTP response exceeded 1MB")
                    chunks.append(chunk)
                return response.status_code, response.headers.get("content-type", ""), b"".join(chunks)


def assert_safe_url(url: str) -> None:
    """Reject obvious SSRF targets. This is a basic guard, not a full sandbox."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise NodeError("Only http and https URLs are allowed")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal"):
        raise NodeError("URL host is not allowed")
    if parsed.username or parsed.password:
        raise NodeError("URL credentials are not allowed")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        except socket.gaierror as exc:
            raise NodeError("HTTP host could not be resolved") from exc
        addresses = []
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0]))
            except ValueError:
                continue
    if not addresses:
        raise NodeError("HTTP host could not be resolved")
    for address in addresses:
        if _blocked_ip(address):
            raise NodeError("URL resolves to a blocked address")


def _blocked_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # is_global is False for 100.64.0.0/10 (carrier NAT, some cloud metadata), which is_private misses.
    return (
        not address.is_global
        or address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def _headers(raw: Any, data: dict) -> dict[str, str]:
    pairs: dict[str, Any]
    if raw in (None, "", []):
        pairs = {}
    elif isinstance(raw, dict):
        pairs = raw
    elif isinstance(raw, list):
        pairs = {}
        for item in raw:
            if not isinstance(item, dict):
                raise NodeError("Each header must be an object")
            key = str(item.get("key") or "").strip()
            if not key:
                continue
            pairs[key] = item.get("value", "")
    else:
        raise NodeError("Headers must be an object or a list")
    if len(pairs) > MAX_HTTP_HEADERS:
        raise NodeError("Too many HTTP headers")
    blocked = {"host", "content-length", "transfer-encoding", "connection"}
    clean: dict[str, str] = {}
    for key, value in pairs.items():
        name = str(key).strip()
        rendered = _render_string(str(value), data).strip()
        if name.lower() in blocked:
            continue
        if len(name) > 100 or len(rendered) > 500:
            raise NodeError("An HTTP header is too long")
        if any(char in name or char in rendered for char in ("\r", "\n")):
            raise NodeError("An HTTP header contains an invalid character")
        clean[name] = rendered
    return clean


def _parse_body(raw: bytes, content_type: str) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    if "application/json" in content_type.lower() or _looks_like_json(text):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return text


def _looks_like_json(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith("{") or stripped.startswith("[")


def _save_data(_config: dict, data: dict, context: dict) -> dict:
    from app.models import SavedRecord

    db = context["db"]
    record = SavedRecord(
        user_id=context["user_id"],
        workflow_id=context["workflow_id"],
        execution_id=context["execution_id"],
        node_id=context["node_id"],
        data=data,
    )
    db.add(record)
    db.flush()
    return data


def _dig(data: Any, path: str) -> tuple[Any, bool]:
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None, False
    return current, True
