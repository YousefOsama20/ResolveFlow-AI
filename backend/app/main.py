"""Build the FastAPI application and translate errors into its JSON response format."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from backend.app.api.v1.endpoints.agent import router as agent_router
from backend.app.api.v1.endpoints.knowledge import router as knowledge_router
from backend.app.api.v1.endpoints.platform import router as platform_router
from backend.app.api.v1.endpoints.retail import router
from backend.app.db.session import connect
from backend.app.services.cache import client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage the database engine and optional Redis client.

    Attach both resources to application state at startup. On shutdown, close
    the configured Redis client and dispose of the database engine.

    Args:
        app: Application whose state receives the resources.

    Yields:
        Control to the application while it serves requests.

    Raises:
        RuntimeError: If DATABASE_URL is unset.
        ArgumentError: If SQLAlchemy cannot parse the database URL.
        ValueError: If Redis rejects the configured URL.
    """
    app.state.engine = connect()
    app.state.redis = client(os.getenv('REDIS_URL'))
    try:
        yield
    finally:
        if app.state.redis is not None:
            app.state.redis.close()
        app.state.engine.dispose()


app = FastAPI(title="ResolveFlow AI", lifespan=lifespan)
app.include_router(router, prefix="/api/v1")
app.include_router(platform_router, prefix="/api/v1")
app.include_router(knowledge_router, prefix="/api/v1")
app.include_router(agent_router, prefix="/api/v1")


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException) -> JSONResponse:
    """Preserve an HTTP exception's status, headers, and detail in the JSON error response."""
    return JSONResponse({"error": {"message": error.detail}}, status_code=error.status_code, headers=error.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """Return a 422 response with validation error locations and messages."""
    detail = [{"location": item["loc"], "message": item["msg"]} for item in error.errors()]
    return JSONResponse({"error": {"message": "Invalid request", "details": detail}}, status_code=422)


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
    """Return a generic 503 response without exposing database error details."""
    return JSONResponse({"error": {"message": "Database operation failed"}}, status_code=503)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    """Return a generic 500 response without exposing exception details."""
    return JSONResponse({"error": {"message": "Internal operation failed"}}, status_code=500)
