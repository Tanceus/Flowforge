"""HTTP node safety and failure behavior."""

import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app.database import engine
from app.engine.nodes import NodeError, _http_request, assert_safe_url
from tests.conftest import auth
from tests.test_engine import _run, _save
from tests.test_workflows import _node


class _FakeResponse:
    def __init__(self, status_code, body, content_type="application/json", chunks=None):
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        self._chunks = chunks if chunks is not None else [body if isinstance(body, bytes) else body.encode()]

    async def aiter_bytes(self):
        for chunk in self._chunks:
            yield chunk

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class _FakeClient:
    response = _FakeResponse(200, b'{"ok": true}')
    calls = []

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def stream(self, method, url, headers=None, json=None):
        _FakeClient.calls.append({"method": method, "url": url, "headers": headers, "json": json, "timeout": self.kwargs.get("timeout")})
        response = _FakeClient.response
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def public_dns(monkeypatch):
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        # The PostgreSQL driver resolves its host here too, so leave that one alone.
        if host == engine.url.host:
            return real_getaddrinfo(host, port, *args, **kwargs)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 80))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


@pytest.fixture
def fake_http(monkeypatch, public_dns):
    _FakeClient.calls = []
    _FakeClient.response = _FakeResponse(200, b'{"ok": true}')
    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    return _FakeClient


def test_http_get_success(client, user_a, fake_http):
    workflow = _save(client, user_a, _http_graph())
    execution = _run(client, user_a, workflow["id"], {"id": "42"})
    assert execution["status"] == "success"
    assert execution["output_data"] == {"status_code": 200, "body": {"ok": True}}
    call = fake_http.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://example.com/orders/42"
    assert call["headers"]["X-Request-Id"] == "42"


def test_http_post_sends_json_body(client, user_a, fake_http):
    nodes, edges = _http_graph(method="POST", body={"order": "{{id}}"})
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"id": "7"})
    assert execution["status"] == "success"
    assert fake_http.calls[0]["json"] == {"order": "7"}


def test_http_non_2xx_fails_the_workflow_and_stops(client, user_a, fake_http):
    fake_http.response = _FakeResponse(502, b'{"error": "bad gateway"}')
    nodes, edges = _http_graph(with_response=True)
    workflow = _save(client, user_a, (nodes, edges))
    execution = _run(client, user_a, workflow["id"], {"id": "1"})
    assert execution["status"] == "failed"
    assert "502" in execution["error"]
    assert [row["node_name"] for row in execution["node_executions"]] == ["Webhook", "Call API"]
    assert execution["node_executions"][-1]["status"] == "failed"


def test_http_timeout_is_stored(client, user_a, fake_http):
    fake_http.response = httpx.TimeoutException("timed out")
    workflow = _save(client, user_a, _http_graph())
    execution = _run(client, user_a, workflow["id"], {"id": "1"})
    assert execution["status"] == "failed"
    assert execution["error"] == "HTTP request timed out"


def test_http_response_too_large(client, user_a, fake_http):
    fake_http.response = _FakeResponse(200, b"", chunks=[b"x" * 600_000, b"y" * 600_000])
    workflow = _save(client, user_a, _http_graph())
    execution = _run(client, user_a, workflow["id"], {"id": "1"})
    assert execution["status"] == "failed"
    assert "1MB" in execution["error"]


def test_http_blocks_localhost(client, user_a):
    workflow = _save(client, user_a, _http_graph(url="http://localhost/secret"))
    execution = _run(client, user_a, workflow["id"], {})
    assert execution["status"] == "failed"
    assert "not allowed" in execution["error"]


def test_http_blocks_loopback_ip():
    with pytest.raises(NodeError, match="blocked"):
        assert_safe_url("http://127.0.0.1/admin")


def test_http_blocks_private_ip():
    with pytest.raises(NodeError, match="blocked"):
        assert_safe_url("http://10.1.2.3/admin")


def test_http_blocks_metadata_address():
    with pytest.raises(NodeError, match="blocked"):
        assert_safe_url("http://169.254.169.254/latest/meta-data")


@pytest.mark.parametrize("address", ["100.64.0.1", "100.100.100.200", "100.127.255.254"])
def test_http_blocks_shared_address_space(address):
    with pytest.raises(NodeError, match="blocked"):
        assert_safe_url(f"http://{address}/")


def test_http_allows_public_addresses():
    assert_safe_url("http://93.184.216.34/")
    assert_safe_url("http://100.128.0.1/")


def test_http_ignores_proxy_environment_variables(monkeypatch):
    # A proxy would resolve the host itself, so our address check would mean nothing.
    seen = []

    class Proxy(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr("app.engine.nodes.assert_safe_url", lambda _url: None)
    try:
        with pytest.raises(NodeError):
            _http_request({"url": "http://flowforge.invalid/", "timeout_seconds": 5}, {})
    finally:
        server.shutdown()
    assert seen == []


def test_http_blocks_private_dns(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.20", port or 80))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(NodeError, match="blocked"):
        assert_safe_url("http://evil.example/internal")


def test_http_blocks_file_scheme():
    with pytest.raises(NodeError, match="http and https"):
        assert_safe_url("file:///etc/passwd")


def test_http_rejects_bad_method(client, user_a):
    workflow = _save(client, user_a, _http_graph(method="TRACE"))
    execution = _run(client, user_a, workflow["id"], {})
    assert execution["status"] == "failed"
    assert "method" in execution["error"].lower()


def test_redirects_are_not_followed(client, user_a, fake_http):
    fake_http.response = _FakeResponse(302, b"")
    workflow = _save(client, user_a, _http_graph())
    execution = _run(client, user_a, workflow["id"], {"id": "1"})
    assert execution["status"] == "failed"
    assert "302" in execution["error"]
    assert fake_http.calls[0]["timeout"] == 5


def _http_graph(method="GET", url="https://example.com/orders/{{id}}", body=None, with_response=False):
    webhook = str(uuid.uuid4())
    http_node = str(uuid.uuid4())
    config = {
        "method": method,
        "url": url,
        "headers": [{"key": "X-Request-Id", "value": "{{id}}"}],
        "body": body,
        "timeout_seconds": 5,
    }
    nodes = [
        _node(webhook, "webhook", "Webhook"),
        _node(http_node, "http_request", "Call API", config, y=120),
    ]
    edges = [{"source_node_id": webhook, "target_node_id": http_node, "source_handle": ""}]
    if with_response:
        response = str(uuid.uuid4())
        nodes.append(_node(response, "response", "Done", y=240))
        edges.append({"source_node_id": http_node, "target_node_id": response, "source_handle": ""})
    return nodes, edges


@pytest.mark.parametrize("prefix", [b"HTTP/1.1 200 OK\r\n\r\n", b"HTTP/1.1 200 OK\r\nX-Slow: "], ids=["body", "headers"])
def test_http_timeout_limits_the_whole_request(monkeypatch, prefix):
    # Each byte arrives well inside the timeout. Only a total limit stops this.
    class Drip(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                self.wfile.write(prefix)
                for _ in range(15):
                    self.wfile.write(b"x")
                    time.sleep(0.2)
                self.wfile.write(b"\r\n\r\n")
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Drip)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr("app.engine.nodes.assert_safe_url", lambda _url: None)
    try:
        with pytest.raises(NodeError, match="timed out"):
            _http_request({"url": f"http://127.0.0.1:{server.server_port}/", "timeout_seconds": 1}, {})
    finally:
        server.shutdown()
