"""FastAPI application."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.body_limit import BodyLimitMiddleware
from app.config import settings
from app.database import init_db
from app.engine.executor import recover_interrupted_runs
from app.routers import auth, executions, health, webhooks, workflows

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not settings.testing:
        init_db()
        recover_interrupted_runs()
    yield


app = FastAPI(title="FlowForge", version="1.0.0", lifespan=lifespan)
# Added first, so CORS wraps it and a browser can read the 413.
app.add_middleware(BodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(workflows.router)
app.include_router(executions.router)
app.include_router(webhooks.router)


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI echoes the input by default. That exposes passwords and fails on NaN."""
    detail = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)
