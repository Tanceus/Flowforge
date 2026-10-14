"""Liveness for Compose and local checks."""

import redis
from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.redis_client import get_redis
from app.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(response: Response, db: Session = Depends(get_db)):
    database = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        database = "error"
    redis_status = "ok"
    try:
        get_redis().ping()
    except redis.RedisError:
        redis_status = "error"
    status = "ok" if database == "ok" and redis_status == "ok" else "degraded"
    if database == "error":
        response.status_code = 503
    return HealthResponse(status=status, database=database, redis=redis_status)


@router.get("/")
def root():
    return {"name": "FlowForge", "docs": "/docs", "health": "/health"}
