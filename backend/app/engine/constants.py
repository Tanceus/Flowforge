"""Shared limits for graphs and node executors."""

NODE_TYPES = (
    "webhook",
    "http_request",
    "condition",
    "transform",
    "delay",
    "save_data",
    "response",
)

OPERATORS = ("equals", "not_equals", "contains", "greater_than", "less_than")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

MAX_NODES = 50
MAX_EDGES = 100
MAX_STEPS = 100
MAX_DELAY_SECONDS = 5
MAX_HTTP_TIMEOUT_SECONDS = 10
MAX_HTTP_RESPONSE_BYTES = 1_000_000
MAX_HTTP_HEADERS = 20
