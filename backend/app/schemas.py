"""Request and response models."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, field_validator

from app.engine.constants import MAX_EDGES, MAX_NODES, NODE_TYPES
from app.security import MAX_PASSWORD_BYTES

NodeType = Literal[
    "webhook",
    "http_request",
    "condition",
    "transform",
    "delay",
    "save_data",
    "response",
]


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text cannot contain NUL characters")
    return value


def _storable(value: dict[str, Any]) -> dict[str, Any]:
    """Python parses NaN, Infinity, and lone surrogates. PostgreSQL JSON and UTF-8 do not accept them."""
    try:
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except ValueError as exc:
        raise ValueError("Value must be standard JSON") from exc
    return value


Text = Annotated[str, AfterValidator(_no_nul)]
JsonObject = Annotated[dict[str, Any], AfterValidator(_storable)]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("password")
    @classmethod
    def limit_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class UserResponse(BaseModel):
    id: str
    email: EmailStr
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class NodeInput(BaseModel):
    id: str = Field(min_length=36, max_length=36)
    type: NodeType
    name: Text = Field(min_length=1, max_length=80)
    config: JsonObject = Field(default_factory=dict)
    position_x: float = 0
    position_y: float = 0

    @field_validator("id")
    @classmethod
    def uuid_id(cls, value: str) -> str:
        _require_uuid(value, "Node id")
        return value

    @field_validator("position_x", "position_y")
    @classmethod
    def finite_position(cls, value: float) -> float:
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("Position must be a finite number")
        return value


class EdgeInput(BaseModel):
    source_node_id: str
    target_node_id: str
    source_handle: str | None = None

    @field_validator("source_node_id", "target_node_id")
    @classmethod
    def uuid_id(cls, value: str) -> str:
        _require_uuid(value, "Edge endpoint")
        return value

    @field_validator("source_handle")
    @classmethod
    def handle(cls, value: str | None) -> str | None:
        if value in (None, ""):
            return ""
        if value not in {"true", "false"}:
            raise ValueError("source_handle must be true or false")
        return value


class WorkflowCreate(BaseModel):
    name: Text = Field(min_length=1, max_length=120)
    description: Text = Field(default="", max_length=500)

    @field_validator("name", "description")
    @classmethod
    def strip_text(cls, value: str) -> str:
        stripped = value.strip()
        if value == "" or stripped:
            return stripped
        raise ValueError("Value cannot be blank")


class WorkflowUpdate(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=120)
    description: Text | None = Field(default=None, max_length=500)
    nodes: list[NodeInput] | None = None
    edges: list[EdgeInput] | None = None

    @field_validator("nodes")
    @classmethod
    def node_limit(cls, value: list[NodeInput] | None) -> list[NodeInput] | None:
        if value is not None and len(value) > MAX_NODES:
            raise ValueError(f"A workflow can contain at most {MAX_NODES} nodes")
        return value

    @field_validator("edges")
    @classmethod
    def edge_limit(cls, value: list[EdgeInput] | None) -> list[EdgeInput] | None:
        if value is not None and len(value) > MAX_EDGES:
            raise ValueError(f"A workflow can contain at most {MAX_EDGES} connections")
        return value


class NodeResponse(BaseModel):
    id: str
    type: str
    name: str
    config: dict[str, Any]
    position_x: float
    position_y: float


class EdgeResponse(BaseModel):
    id: str
    source_node_id: str
    target_node_id: str
    source_handle: str


class WorkflowSummary(BaseModel):
    id: str
    name: str
    description: str
    node_count: int
    created_at: datetime
    updated_at: datetime


class WorkflowDetail(WorkflowSummary):
    webhook_secret: str
    nodes: list[NodeResponse]
    edges: list[EdgeResponse]


class ExecuteRequest(BaseModel):
    input: JsonObject = Field(default_factory=dict)

    @field_validator("input")
    @classmethod
    def limit_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value)) > 256_000:
            raise ValueError("Input is too large")
        return value


class NodeExecutionResponse(BaseModel):
    id: str
    node_id: str
    node_type: str
    node_name: str
    step_index: int
    status: str
    input_data: dict[str, Any] | None
    output_data: dict[str, Any] | list[Any] | str | int | float | bool | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class ExecutionSummary(BaseModel):
    id: str
    workflow_id: str
    status: str
    trigger: str
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ExecutionDetail(ExecutionSummary):
    input_data: dict[str, Any]
    output_data: dict[str, Any] | list[Any] | str | int | float | bool | None
    node_executions: list[NodeExecutionResponse]


class HealthResponse(BaseModel):
    status: str
    database: str
    redis: str


def _require_uuid(value: str, label: str) -> None:
    import uuid

    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a UUID") from exc
    if str(parsed) != value:
        raise ValueError(f"{label} must be a canonical UUID")


# Imported for schema docs and to keep the allowed set next to the literal above.
assert set(NodeType.__args__) == set(NODE_TYPES)  # type: ignore[attr-defined]
